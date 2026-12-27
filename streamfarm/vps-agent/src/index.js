'use strict';

const fs = require('fs');
const path = require('path');
const { io } = require('socket.io-client');
const { LogRedactor } = require('./redactor');
const { MetricsCollector } = require('./metrics');
const { TokenDetector } = require('./tokenDetector');
const { ToolProcessManager } = require('./processManager');
const { readExistingTokensForRedaction } = require('./tokenUpdater');
const { fetchExternalIp } = require('./ipRotator');

function loadAgentConfig(customPath = '') {
  const cfgPath =
    customPath ||
    process.env.AGENT_CONFIG_PATH ||
    path.resolve(__dirname, '..', 'agent.config.json');

  if (!fs.existsSync(cfgPath)) {
    throw new Error(`Không tìm thấy file cấu hình VPS Agent tại: ${cfgPath}`);
  }

  const raw = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
  const vpsTag = String(process.env.VPS_TAG || raw.vpsTag || '').trim().toUpperCase();
  const hubUrl = String(process.env.HUB_URL || raw.hubUrl || '').trim().replace(/\/+$/, '');
  const agentSecret = String(process.env.AGENT_SECRET || raw.agentSecret || '').trim();

  if (!vpsTag) throw new Error('Thiếu vpsTag trong agent.config.json');
  if (!hubUrl) throw new Error('Thiếu hubUrl trong agent.config.json');
  if (!agentSecret) throw new Error('Thiếu agentSecret trong agent.config.json');

  return {
    ...raw,
    vpsTag,
    hubUrl,
    agentSecret,
    toolDir: path.resolve(String(raw.toolDir || '/root/streambadge')),
    telemetryIntervalMs: Math.max(4000, Number(raw.telemetryIntervalMs) || 10000),
  };
}

function startVpsAgent(configOrPath) {
  const config =
    typeof configOrPath === 'object' && configOrPath !== null
      ? {
          ...configOrPath,
          vpsTag: String(configOrPath.vpsTag).trim().toUpperCase(),
          hubUrl: String(configOrPath.hubUrl).trim().replace(/\/+$/, ''),
          telemetryIntervalMs: Math.max(2000, Number(configOrPath.telemetryIntervalMs) || 10000),
        }
      : loadAgentConfig(configOrPath || '');

  const existingTokens = readExistingTokensForRedaction(config);
  const redactor = new LogRedactor([config.agentSecret, ...existingTokens]);
  const metrics = new MetricsCollector();
  const detector = new TokenDetector(config);

  let socket = null;
  let telemetryTimer = null;
  let cachedExternalIp = '';
  let lastIpCheckMs = 0;

  const refreshExternalIpIfStale = async (force = false) => {
    const now = Date.now();
    if (!force && cachedExternalIp && now - lastIpCheckMs < 120000) return cachedExternalIp;
    lastIpCheckMs = now;
    const ip = await fetchExternalIp(5000);
    if (ip) cachedExternalIp = ip;
    return cachedExternalIp;
  };

  const emitTelemetry = () => {
    if (!socket || !socket.connected) return;
    const snap = pm.getSnapshot();
    const m = metrics.collect(snap.startedAtMs);
    void refreshExternalIpIfStale(false);
    socket.emit('agent:telemetry', {
      status: snap.status,
      lastError: snap.lastError,
      accountTag: snap.accountTag,
      externalIp: cachedExternalIp,
      toolPid: snap.toolPid,
      ...m,
    });
  };

  const pm = new ToolProcessManager({
    config,
    detector,
    redactor,
    onLogLine(entry) {
      if (socket && socket.connected) {
        socket.emit('agent:log', entry);
      }
    },
    onStatusChange({ status, reason, accountTag }) {
      if (socket && socket.connected) {
        socket.emit('agent:status', { status, reason, accountTag });
        emitTelemetry();
      }
    },
    onExternalIpChange(newIp) {
      if (newIp && newIp !== 'N/A') {
        cachedExternalIp = newIp;
        lastIpCheckMs = Date.now();
        emitTelemetry();
      }
    },
  });

  // Khởi chạy StreamFarming độc lập ngay lập tức — kể cả khi Host Trung Tâm đang bảo trì
  const bootRes = pm.start();
  if (!bootRes.ok) {
    console.error(`[VPS-Agent:${config.vpsTag}] Không thể tự bật StreamFarming: ${bootRes.error}`);
  }

  // Kết nối ngược về Host Trung Tâm với Exponential Backoff (phù hợp 100% VPS IP NAT không cần mở port)
  socket = io(`${config.hubUrl}/agents`, {
    auth: {
      vpsTag: config.vpsTag,
      agentSecret: config.agentSecret,
    },
    transports: ['websocket', 'polling'],
    perMessageDeflate: false,
    reconnection: true,
    reconnectionAttempts: Infinity,
    reconnectionDelay: 1500,
    reconnectionDelayMax: 30000,
    randomizationFactor: 0.4,
    timeout: 10000,
  });

  socket.on('connect', () => {
    console.log(`[VPS-Agent:${config.vpsTag}] Đã kết nối tới Host Trung Tâm (${config.hubUrl}).`);
    emitTelemetry();
  });

  socket.on('connect_error', (err) => {
    console.warn(`[VPS-Agent:${config.vpsTag}] Lỗi kết nối Hub (${err.message}) — sẽ tự thử lại...`);
  });

  socket.on('disconnect', (reason) => {
    console.warn(
      `[VPS-Agent:${config.vpsTag}] Mất kết nối Hub (${reason}). StreamFarming vẫn chạy bình thường.`
    );
  });

  socket.on('agent:force_disconnect', ({ reason } = {}) => {
    console.warn(`[VPS-Agent:${config.vpsTag}] Hub yêu cầu ngắt kết nối: ${reason || 'N/A'}`);
  });

  // ==================== CÁC LỆNH ĐIỀU KHIỂN CÔ LẬP TỪ HOST TRUNG TÂM ====================

  socket.on('cmd:get_logs', (payload = {}, cb) => {
    const requestedLines = Math.max(10, Math.min(40, Number(payload.lines) || 35));
    const snap = pm.getSnapshot();
    const m = metrics.collect(snap.startedAtMs);
    const response = {
      ok: true,
      status: snap.status,
      lines: pm.getRecentLines(requestedLines),
      telemetry: {
        ...m,
        accountTag: snap.accountTag,
        toolPid: snap.toolPid,
      },
    };
    if (typeof cb === 'function') cb(response);
  });

  socket.on('cmd:control', async (payload = {}, cb) => {
    const action = String(payload.action || '').trim().toLowerCase();
    let result;
    try {
      if (action === 'start') {
        result = pm.start();
      } else if (action === 'stop') {
        result = await pm.stop();
      } else if (action === 'restart') {
        result = await pm.restart();
      } else {
        result = { ok: false, error: `Lệnh không hỗ trợ: ${action}` };
      }
    } catch (err) {
      result = { ok: false, error: redactor.redact(err.message) };
    }
    emitTelemetry();
    if (typeof cb === 'function') cb(result);
  });

  socket.on('cmd:update_token', async (payload = {}, cb) => {
    let result;
    try {
      result = await pm.updateTokenAndRestart({
        mainToken: payload.mainToken,
        altToken: payload.altToken || '',
      });
    } catch (err) {
      result = { ok: false, error: redactor.redact(err.message) };
    }
    emitTelemetry();
    if (typeof cb === 'function') cb(result);
  });

  socket.on('cmd:qr_start', async (payload = {}, cb) => {
    let result;
    try {
      result = await pm.startQrLogin({ accountRole: payload.accountRole || 'MAIN' });
    } catch (err) {
      result = { ok: false, state: 'FAILED', error: redactor.redact(err.message) };
    }
    if (typeof cb === 'function') cb(result);
  });

  socket.on('cmd:qr_status', (payload = {}, cb) => {
    let result;
    try {
      result = pm.getQrLoginStatus(payload.qrSessionId);
    } catch (err) {
      result = { ok: false, state: 'FAILED', error: redactor.redact(err.message) };
    }
    emitTelemetry();
    if (typeof cb === 'function') cb(result);
  });

  socket.on('cmd:qr_cancel', (payload = {}, cb) => {
    try {
      const result = pm.cancelQrLogin(payload.qrSessionId);
      if (typeof cb === 'function') cb(result);
    } catch (err) {
      if (typeof cb === 'function') cb({ ok: false, error: redactor.redact(err.message) });
    }
  });

  socket.on('cmd:email_login', async (payload = {}, cb) => {
    let result;
    try {
      result = await pm.loginWithEmailAndRestart({
        login: payload.login,
        password: payload.password,
        accountRole: payload.accountRole || 'MAIN',
      });
    } catch (err) {
      result = { ok: false, state: 'AUTH_FAILED', error: redactor.redact(err.message) };
    }
    emitTelemetry();
    if (typeof cb === 'function') cb(result);
  });

  socket.on('cmd:email_login_mfa', async (payload = {}, cb) => {
    let result;
    try {
      result = await pm.submitMfaAndRestart({
        mfaSessionId: payload.mfaSessionId,
        method: payload.method || 'totp',
        code: payload.code || '',
      });
    } catch (err) {
      result = { ok: false, state: 'AUTH_FAILED', error: redactor.redact(err.message) };
    }
    emitTelemetry();
    if (typeof cb === 'function') cb(result);
  });

  socket.on('cmd:update_stream_config', async (payload = {}, cb) => {
    let result;
    try {
      result = await pm.updateStreamConfigAndRestart(payload || {});
    } catch (err) {
      result = { ok: false, error: redactor.redact(err.message) };
    }
    emitTelemetry();
    if (typeof cb === 'function') cb(result);
  });

  socket.on('cmd:rotate_ip', async (payload = {}, cb) => {
    let result;
    try {
      result = await pm.rotateIpSafely(payload || {});
      if (result.newIp && result.newIp !== 'N/A') {
        cachedExternalIp = result.newIp;
        lastIpCheckMs = Date.now();
      }
    } catch (err) {
      result = { ok: false, error: redactor.redact(err.message) };
    }
    emitTelemetry();
    if (typeof cb === 'function') cb(result);
  });

  telemetryTimer = setInterval(emitTelemetry, config.telemetryIntervalMs);
  if (typeof telemetryTimer.unref === 'function') {
    telemetryTimer.unref();
  }

  let shuttingDown = false;
  const shutdown = async (signal = 'SIGTERM') => {
    if (shuttingDown) return;
    shuttingDown = true;
    console.log(`[VPS-Agent:${config.vpsTag}] Nhận tín hiệu ${signal}, đang dừng an toàn...`);
    if (telemetryTimer) clearInterval(telemetryTimer);
    try {
      socket.disconnect();
    } catch {
      // ignore
    }
    if (pm.remoteAuth && typeof pm.remoteAuth.shutdownAll === 'function') {
      pm.remoteAuth.shutdownAll();
    }
    await pm.stop();
  };

  return {
    config,
    socket,
    processManager: pm,
    shutdown,
  };
}

if (require.main === module) {
  let agentCtx;
  try {
    agentCtx = startVpsAgent();
  } catch (err) {
    console.error('[VPS-Agent] Khởi động thất bại:', err.message);
    process.exit(1);
  }

  const onSignal = (sig) => {
    agentCtx
      .shutdown(sig)
      .catch(() => {})
      .finally(() => process.exit(0));
  };
  process.on('SIGINT', () => onSignal('SIGINT'));
  process.on('SIGTERM', () => onSignal('SIGTERM'));
}

module.exports = { startVpsAgent, loadAgentConfig };
