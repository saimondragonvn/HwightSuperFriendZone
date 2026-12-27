'use strict';

const fs = require('fs');
const { spawn } = require('child_process');
const { updateTokenFiles, updateRoleTokenFile, resolveToolFile } = require('./tokenUpdater');
const { applyStreamConfigUpdate } = require('./streamConfigUpdater');
const { DiscordAuthClient } = require('./discordAuth');
const { DiscordRemoteAuthManager } = require('./discordRemoteAuth');
const defaultIpRotator = require('./ipRotator');

class ToolProcessManager {
  constructor({
    config,
    detector,
    redactor,
    onLogLine,
    onStatusChange,
    onExternalIpChange,
    ipRotator = defaultIpRotator,
    discordAuth = null,
    remoteAuth = null,
  }) {
    this.config = config;
    this.detector = detector;
    this.redactor = redactor;
    this.onLogLine = onLogLine;
    this.onStatusChange = onStatusChange;
    this.onExternalIpChange = onExternalIpChange;
    this.ipRotator = ipRotator;
    this.discordAuth = discordAuth || new DiscordAuthClient(config);
    this.remoteAuth =
      remoteAuth ||
      new DiscordRemoteAuthManager(config, {
        onTokenReceived: ({ role, token }) => this.applyRoleTokenAndRestart({ role, token }),
      });

    this.child = null;
    this.status = 'STOPPED';
    this.lastError = '';
    this.accountTag = '';
    this.startedAtMs = 0;
    this.manualStop = false;
    this.restartTimer = null;
    this.ipRotationTimer = null;
    this.crashTimestamps = [];

    this.maxBufferLines = Math.max(40, Math.min(500, Number(config.maxBufferLines) || 200));
    this.ringBuffer = [];
    this.pendingWaiters = new Set();

    // Trạng thái xoay IP tự động chống vòng lặp HTTP 429
    this.lastIpRotateAtMs = 0;
    this.lastIpRotateClean = false;
    this.ipRotating = false;
    this.rateLimitDetected = false;
    this.ispRotateCursor = 0;
    this.autoRotateFailStreak = 0;
    this.bootRotateBursts = [];
  }

  getSnapshot() {
    return {
      status: this.status,
      lastError: this.lastError,
      accountTag: this.accountTag,
      toolPid: this.child && !this.child.killed ? this.child.pid : null,
      startedAtMs: this.startedAtMs,
    };
  }

  getRecentLines(count = 35) {
    const capped = Math.max(10, Math.min(40, Number(count) || 35));
    return this.ringBuffer.slice(-capped).map((entry) => this.redactor.redact(entry.line));
  }

  _clearTimers() {
    if (this.restartTimer) {
      clearTimeout(this.restartTimer);
      this.restartTimer = null;
    }
    if (this.ipRotationTimer) {
      clearTimeout(this.ipRotationTimer);
      this.ipRotationTimer = null;
    }
  }

  _isStackNoiseLine(line) {
    const s = String(line || '').trim();
    if (!s) return true;
    return (
      /^Node\.js v\d+/i.test(s) ||
      /^at\s+/i.test(s) ||
      /^throw\s+err;?/i.test(s) ||
      /^[\^~{}\[\](),;:\s]+$/.test(s) ||
      /^(code|errno|syscall|requireStack)\s*:/i.test(s) ||
      /^node:internal\//i.test(s)
    );
  }

  _getRecentErrorLine() {
    // Ưu tiên 1: Dòng chứa thông báo lỗi thực sự (tránh lấy nhầm dòng footer "Node.js v22.x" ở cuối stderr)
    for (let i = this.ringBuffer.length - 1; i >= 0; i -= 1) {
      const item = this.ringBuffer[i];
      if (!item || !item.line || this._isStackNoiseLine(item.line)) continue;
      if (
        item.isTokenDie ||
        /(\[ERR\b|Error(\s*\[[^\]]+\])?:|TypeError:|SyntaxError:|ReferenceError:|RangeError:|ERR_MODULE_NOT_FOUND|MODULE_NOT_FOUND|ERR_DLOPEN_FAILED|EADDRINUSE|ENOENT|PREFLIGHT|HTTP 429|RATE-GUARD|Lỗi nghiêm trọng|Thiếu MAIN_TOKEN|Thiếu ALT_TOKEN|Thiếu VOICE_CHANNEL_ID)/i.test(
          item.line
        )
      ) {
        return item.line;
      }
    }

    // Ưu tiên 2: Dòng lỗi bất kỳ nhưng bỏ qua stack trace / footer Node.js v22.x
    for (let i = this.ringBuffer.length - 1; i >= 0; i -= 1) {
      const item = this.ringBuffer[i];
      if (!item || !item.line || this._isStackNoiseLine(item.line)) continue;
      if (item.isError) return item.line;
    }

    // Ưu tiên 3: Fallback cuối cùng nếu toàn bộ stderr đều là dòng ngắn
    for (let i = this.ringBuffer.length - 1; i >= 0; i -= 1) {
      const item = this.ringBuffer[i];
      if (item && item.line && item.isError) return item.line;
    }
    return '';
  }

  _setStatus(nextStatus, reason = '') {
    const cleanReason = this.redactor.redact(reason || '').slice(0, 500);
    const changed = this.status !== nextStatus || (cleanReason && cleanReason !== this.lastError);
    this.status = nextStatus;
    if (cleanReason || nextStatus === 'RUNNING') {
      this.lastError = nextStatus === 'RUNNING' ? '' : cleanReason;
    }

    if (changed && this.onStatusChange) {
      this.onStatusChange({
        status: this.status,
        reason: this.lastError || cleanReason,
        accountTag: this.accountTag,
      });
    }

    for (const waiter of this.pendingWaiters) {
      waiter({ status: this.status, reason: this.lastError, accountTag: this.accountTag });
    }
  }

  _pushLine(rawLine, isStderr = false, { fromAgent = false } = {}) {
    const trimmed = String(rawLine || '').replace(/\r$/, '');
    if (!trimmed) return;

    const cleanLine = this.redactor.redact(trimmed).slice(0, 1200);
    const inspected = fromAgent
      ? {
          isTokenDie: false,
          isRecovery: false,
          isError: /\[ERR\]|\[LOI\]/i.test(cleanLine),
          isIpBlock: false,
          accountTag: '',
          level: /\[WARN\]/i.test(cleanLine) ? 'WARN' : /\[ERR\]|\[LOI\]/i.test(cleanLine) ? 'ERROR' : 'INFO',
        }
      : this.detector.inspect(cleanLine);

    if (inspected.accountTag) {
      this.accountTag = inspected.accountTag;
    }

    // Logger.warn() của Node ghi ra stderr: giữ đúng cấp WARN thay vì tô đỏ ERROR
    const isExplicitWarn = inspected.level === 'WARN' && !inspected.isError && !inspected.isTokenDie;
    const level = isStderr && inspected.level === 'INFO' ? 'ERROR' : inspected.level;
    const isError = inspected.isError || (isStderr && !isExplicitWarn);

    const entry = {
      ts: new Date().toISOString(),
      level,
      line: cleanLine,
      isError,
      isTokenDie: inspected.isTokenDie,
    };

    this.ringBuffer.push(entry);
    if (this.ringBuffer.length > this.maxBufferLines) {
      this.ringBuffer.splice(0, this.ringBuffer.length - this.maxBufferLines);
    }

    if (this.onLogLine) {
      this.onLogLine(entry);
    }

    if (fromAgent) {
      return;
    }

    if (inspected.isTokenDie) {
      this._setStatus('TOKEN_DIE', cleanLine);
    } else if (inspected.isRecovery) {
      this.rateLimitDetected = false;
      this.autoRotateFailStreak = 0;
      this._setStatus('RUNNING', '');
    } else if (inspected.isError && this.status !== 'TOKEN_DIE') {
      this.lastError = cleanLine.slice(0, 500);
    }

    // Phát hiện Cloudflare / HTTP 429 / Captcha -> kích hoạt tự xoay IP sạch an toàn (KHÔNG đánh dấu nhầm TOKEN_DIE!)
    if (inspected.isIpBlock) {
      this.rateLimitDetected = true;
      if (this.status !== 'TOKEN_DIE') {
        this.lastError = cleanLine.slice(0, 500);
      }
      this._triggerAutoIpRotateIfEligible('log_429_guard');
    }
  }

  _pushAgentLog(line) {
    this._pushLine(line, false, { fromAgent: true });
  }

  _canAutoRotateNow() {
    if (this.config.autoRotateIpOnBlock === false || this.manualStop || this.ipRotating) {
      return { allow: false, waitMs: 0 };
    }

    const now = Date.now();
    // Nếu lần xoay trước CHƯA kiếm được IP sạch -> chờ ngắn 90s thay vì khóa 30 phút
    if (this.lastIpRotateAtMs > 0 && !this.lastIpRotateClean) {
      const retryMs = Math.min(180000, 90000 * Math.max(1, Math.min(2, this.autoRotateFailStreak)));
      const elapsed = now - this.lastIpRotateAtMs;
      return elapsed >= retryMs ? { allow: true, waitMs: 0 } : { allow: false, waitMs: retryMs - elapsed };
    }

    // Nếu vừa mới bật tool (< 3 phút) mà IP mới vẫn bị 429 ngay lúc Preflight -> cho phép xoay tiếp tối đa 3 nhịp liên tiếp
    const isFreshBootBlock = this.startedAtMs > 0 && now - this.startedAtMs < 180000;
    this.bootRotateBursts = this.bootRotateBursts.filter((ts) => now - ts < 600000);
    if (isFreshBootBlock && this.bootRotateBursts.length < 3) {
      const minGap = 5000;
      const elapsed = now - this.lastIpRotateAtMs;
      if (elapsed >= minGap) {
        return { allow: true, waitMs: 0 };
      }
      return { allow: false, waitMs: minGap - elapsed };
    }

    const cooldownMs = Math.max(10, Number(this.config.rotateIpCooldownMinutes) || 15) * 60 * 1000;
    const elapsed = now - this.lastIpRotateAtMs;
    return elapsed >= cooldownMs ? { allow: true, waitMs: 0 } : { allow: false, waitMs: cooldownMs - elapsed };
  }

  _triggerAutoIpRotateIfEligible(reason = 'auto_429') {
    if (this.config.autoRotateIpOnBlock === false || this.manualStop || this.ipRotating) {
      return false;
    }

    const check = this._canAutoRotateNow();
    if (check.allow) {
      this.bootRotateBursts.push(Date.now());
      this._pushAgentLog(
        `[VPS-Agent] Phát hiện IP bị Discord/Cloudflare giới hạn (HTTP 429) -> Dừng tool an toàn & tự động xoay IP sạch (${reason})...`
      );
      void this.rotateIpSafely({
        ispChoice: this.config.rotateIpChoice || '1',
        customCommand: this.config.rotateIpCommand || '',
        reason,
        autoMode: true,
      });
      return true;
    }

    // Đang trong thời gian nghỉ tránh spam -> hẹn lịch xoay tự động thay vì để tool crash-loop mỗi 4 giây
    if (!this.ipRotationTimer && check.waitMs > 0) {
      const waitMs = Math.max(15000, Math.min(180000, check.waitMs));
      const waitSec = Math.round(waitMs / 1000);
      this._pushAgentLog(
        `[VPS-Agent] Tạm nghỉ ${waitSec}s (chống spam Discord HTTP 429) rồi tự động xoay IP lại...`
      );
      this.ipRotationTimer = setTimeout(() => {
        this.ipRotationTimer = null;
        if (!this.manualStop && !this.ipRotating && this.status !== 'TOKEN_DIE') {
          void this.rotateIpSafely({
            ispChoice: this.config.rotateIpChoice || '1',
            customCommand: this.config.rotateIpCommand || '',
            reason: 'scheduled_429_recovery',
            autoMode: true,
          });
        }
      }, waitMs);
    }
    return false;
  }

  _attachStream(stream, isStderr) {
    let remainder = '';
    stream.setEncoding('utf8');
    stream.on('data', (chunk) => {
      remainder += chunk;
      const lines = remainder.split('\n');
      remainder = lines.pop() || '';
      for (const line of lines) {
        this._pushLine(line, isStderr);
      }
    });
    stream.on('end', () => {
      if (remainder.trim()) {
        this._pushLine(remainder, isStderr);
        remainder = '';
      }
    });
  }

  start() {
    this._clearTimers();

    if (this.child && this.child.exitCode === null && !this.child.killed) {
      return { ok: true, status: this.status, message: 'Tool StreamFarming đang chạy.' };
    }

    if (!fs.existsSync(this.config.toolDir)) {
      const err = `Không tìm thấy thư mục StreamFarming: ${this.config.toolDir}`;
      this._setStatus('ERROR', err);
      return { ok: false, error: err };
    }

    this.manualStop = false;
    this.rateLimitDetected = false;
    const cmd = this.config.toolCommand || 'node';
    const args = Array.isArray(this.config.toolArgs) ? this.config.toolArgs : ['dist/index.js'];

    try {
      // Dùng stdin='pipe' (giống PM2) để process.stdin của child là Socket/Pipe có sẵn .unref()
      const child = spawn(cmd, args, {
        cwd: this.config.toolDir,
        env: { ...process.env },
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
      });

      if (child.stdin) {
        child.stdin.on('error', () => {});
      }

      this.child = child;
      this.startedAtMs = Date.now();
      this._setStatus('RUNNING', '');

      this._attachStream(child.stdout, false);
      this._attachStream(child.stderr, true);

      child.on('error', (err) => {
        if (this.child !== child) return;
        this.child = null;
        this.startedAtMs = 0;
        this._setStatus('ERROR', `Không thể khởi chạy tiến trình tool: ${err.message}`);
      });

      // Nghe 'close' (thay vì 'exit') để đảm bảo 100% stdout/stderr đã flush & phân tích xong trước khi chốt trạng thái
      child.on('close', (code, signal) => {
        if (this.child !== child) return;
        this.child = null;
        this.startedAtMs = 0;

        if (this.manualStop || this.ipRotating) {
          if (this.manualStop && !this.ipRotating) {
            this._setStatus('STOPPED', '');
          }
          return;
        }

        const realErr = this.lastError || this._getRecentErrorLine();

        // Exit code 42 của StreamFarming SafetyGuard = dừng khẩn do 4004 / Token Die -> KHÔNG tự restart vòng lặp
        if (this.status === 'TOKEN_DIE' || code === 42) {
          this._setStatus(
            'TOKEN_DIE',
            realErr || `Tiến trình dừng an toàn (exit=${code}) do Token Die / SafetyGuard.`
          );
          return;
        }

        // Exit code 43 hoặc vừa gặp HTTP 429 Rate Limit -> KHÔNG crash-restart sau 4s (tránh spam Discord!)
        if (code === 43 || this.rateLimitDetected) {
          this._setStatus(
            'ERROR',
            realErr || 'IP hiện tại bị Discord giới hạn (HTTP 429) — đang tự động xoay IP sạch...'
          );
          if (this.config.autoRotateIpOnBlock !== false) {
            this._triggerAutoIpRotateIfEligible('exit_43_rate_limit');
          } else {
            this._scheduleDelayedRateLimitRestart(75000);
          }
          return;
        }

        const exitMsg = realErr
          ? `${realErr.slice(0, 320)} (code=${code ?? 'null'})`
          : `StreamFarming dừng đột ngột (code=${code ?? 'null'}, signal=${signal ?? 'none'}).`;
        this._setStatus('ERROR', exitMsg);
        this._scheduleCrashRestart();
      });

      return { ok: true, status: this.status, message: 'Đã khởi chạy StreamFarming.' };
    } catch (err) {
      this._setStatus('ERROR', `Lỗi spawn tiến trình: ${err.message}`);
      return { ok: false, error: err.message };
    }
  }

  _scheduleDelayedRateLimitRestart(delayMs = 75000) {
    if (this.manualStop || this.status === 'TOKEN_DIE' || this.restartTimer) return;
    const waitSec = Math.round(delayMs / 1000);
    this._pushAgentLog(
      `[VPS-Agent] Tạm chờ ${waitSec}s theo luật Discord RATE-GUARD trước khi khởi động lại...`
    );
    this.restartTimer = setTimeout(() => {
      this.restartTimer = null;
      if (!this.manualStop && !this.ipRotating && this.status !== 'TOKEN_DIE') {
        this.start();
      }
    }, delayMs);
  }

  _scheduleCrashRestart() {
    if (!this.config.autoRestartOnCrash || this.manualStop || this.status === 'TOKEN_DIE') {
      return;
    }

    const now = Date.now();
    const windowMs = Number(this.config.crashWindowMs) || 600000;
    const maxRestarts = Number(this.config.maxCrashRestartsPerWindow) || 5;

    this.crashTimestamps = this.crashTimestamps.filter((ts) => now - ts < windowMs);
    if (this.crashTimestamps.length >= maxRestarts) {
      this._setStatus(
        'ERROR',
        `Tool crash quá ${maxRestarts} lần trong ${Math.round(windowMs / 60000)} phút — tạm ngưng tự khởi động lại để bảo vệ VPS.`
      );
      return;
    }

    this.crashTimestamps.push(now);
    const delayMs = Math.min(30000, 4000 * Math.pow(2, this.crashTimestamps.length - 1));
    this._pushAgentLog(
      `[VPS-Agent] Tự động khởi động lại StreamFarming sau ${Math.round(delayMs / 1000)}s (lần ${this.crashTimestamps.length}/${maxRestarts})...`
    );

    this.restartTimer = setTimeout(() => {
      this.restartTimer = null;
      if (!this.manualStop && this.status !== 'TOKEN_DIE') {
        this.start();
      }
    }, delayMs);
  }

  stop(graceMs = 6000) {
    this._clearTimers();

    this.manualStop = true;
    const child = this.child;
    if (!child || child.exitCode !== null) {
      this.child = null;
      this.startedAtMs = 0;
      if (!this.ipRotating) {
        this._setStatus('STOPPED', '');
      }
      return Promise.resolve({ ok: true, status: 'STOPPED', message: 'Tool đã dừng.' });
    }

    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(killTimer);
        if (this.child === child) {
          this.child = null;
          this.startedAtMs = 0;
        }
        if (!this.ipRotating) {
          this._setStatus('STOPPED', '');
        }
        resolve({ ok: true, status: 'STOPPED', message: 'Đã dừng StreamFarming an toàn.' });
      };

      const killTimer = setTimeout(() => {
        try {
          child.kill('SIGKILL');
        } catch {
          // ignore
        }
        finish();
      }, graceMs);

      child.once('exit', finish);
      try {
        child.kill('SIGTERM');
      } catch {
        finish();
      }
    });
  }

  async restart() {
    this.crashTimestamps = [];
    this.autoRotateFailStreak = 0;
    this.bootRotateBursts = [];
    await this.stop();
    await new Promise((r) => setTimeout(r, 400));
    const res = this.start();
    if (!res.ok) return res;
    return {
      ok: true,
      status: this.status,
      message: 'Đã khởi động lại StreamFarming thành công.',
    };
  }

  async applyRoleTokenAndRestart({ role = 'MAIN', token }) {
    const normRole = String(role || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
    this.redactor.addSecret(token);

    await this.stop();
    await new Promise((r) => setTimeout(r, 400));

    try {
      updateRoleTokenFile(this.config, { role: normRole, token });
    } catch (err) {
      return {
        ok: false,
        status: this.status,
        error: this.redactor.redact(err.message),
      };
    }

    this.lastError = '';
    if (normRole === 'MAIN') {
      this.accountTag = '';
    }
    this.crashTimestamps = [];
    this.autoRotateFailStreak = 0;
    const startRes = this.start();
    if (!startRes.ok) {
      return startRes;
    }

    return await new Promise((resolve) => {
      let settled = false;
      const done = (val) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        this.pendingWaiters.delete(listener);
        resolve(val);
      };

      const listener = (evt) => {
        if (evt.status === 'TOKEN_DIE') {
          done({ ok: false, status: 'TOKEN_DIE', error: evt.reason || 'Token mới bị từ chối (HTTP 401).' });
        } else if (evt.accountTag) {
          done({
            ok: true,
            status: 'RUNNING',
            accountRole: normRole,
            accountTag: evt.accountTag,
            message: `Đăng nhập ${normRole} trực tiếp qua IP VPS thành công! Đã lưu token bảo mật (chmod 600) và khởi động lại tool.`,
          });
        }
      };

      this.pendingWaiters.add(listener);
      const timer = setTimeout(() => {
        if (this.status === 'TOKEN_DIE') {
          done({ ok: false, status: 'TOKEN_DIE', error: this.lastError || 'Token mới bị từ chối.' });
        } else if (this.status === 'ERROR') {
          done({ ok: false, status: 'ERROR', error: this.lastError || 'Tool báo lỗi khi khởi động lại.' });
        } else {
          done({
            ok: true,
            status: this.status,
            accountRole: normRole,
            accountTag: this.accountTag,
            message: `Đã đăng nhập ${normRole} trực tiếp trên VPS, lưu token bảo mật (chmod 600) và khởi động lại StreamFarming.`,
          });
        }
      }, 3500);
    });
  }

  async startQrLogin({ accountRole = 'MAIN' } = {}) {
    return this.remoteAuth.startQrSession({ accountRole });
  }

  getQrLoginStatus(qrSessionId) {
    return this.remoteAuth.getQrStatus(qrSessionId);
  }

  cancelQrLogin(qrSessionId) {
    return this.remoteAuth.cancelQrSession(qrSessionId);
  }

  async loginWithEmailAndRestart({ login, password, accountRole = 'MAIN' }) {
    const authRes = await this.discordAuth.loginWithCredentials({ login, password, accountRole });
    if (!authRes.ok) {
      return authRes;
    }
    const token = authRes.token;
    delete authRes.token;
    return this.applyRoleTokenAndRestart({ role: authRes.accountRole || accountRole, token });
  }

  async submitMfaAndRestart({ mfaSessionId, method = 'totp', code = '' }) {
    const authRes = await this.discordAuth.submitMfa({ mfaSessionId, method, code });
    if (!authRes.ok) {
      return authRes;
    }
    const token = authRes.token;
    delete authRes.token;
    return this.applyRoleTokenAndRestart({ role: authRes.accountRole || 'MAIN', token });
  }

  async updateTokenAndRestart({ mainToken, altToken = '' }) {
    // Đăng ký token mới vào bộ lọc che ẩn trước khi ghi xuống ổ đĩa
    this.redactor.addSecret(mainToken);
    if (altToken) this.redactor.addSecret(altToken);

    await this.stop();
    await new Promise((r) => setTimeout(r, 400));

    try {
      updateTokenFiles(this.config, { mainToken, altToken });
    } catch (err) {
      return {
        ok: false,
        status: this.status,
        error: this.redactor.redact(err.message),
      };
    }

    this.lastError = '';
    this.accountTag = '';
    this.crashTimestamps = [];
    this.autoRotateFailStreak = 0;
    const startRes = this.start();
    if (!startRes.ok) {
      return startRes;
    }

    // Chờ ngắn (tối đa 3.5s) xem Preflight Check của StreamFarming có báo Token Die ngay lập tức không
    const earlyResult = await new Promise((resolve) => {
      let settled = false;
      const done = (val) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        this.pendingWaiters.delete(listener);
        resolve(val);
      };

      const listener = (evt) => {
        if (evt.status === 'TOKEN_DIE') {
          done({ ok: false, status: 'TOKEN_DIE', error: evt.reason || 'Token mới bị từ chối (HTTP 401).' });
        } else if (evt.accountTag) {
          done({
            ok: true,
            status: 'RUNNING',
            accountTag: evt.accountTag,
            message: 'Đã ghi Token mới, xóa session cũ và đăng nhập thành công!',
          });
        }
      };

      this.pendingWaiters.add(listener);
      const timer = setTimeout(() => {
        if (this.status === 'TOKEN_DIE') {
          done({ ok: false, status: 'TOKEN_DIE', error: this.lastError || 'Token mới bị từ chối.' });
        } else if (this.status === 'ERROR') {
          done({ ok: false, status: 'ERROR', error: this.lastError || 'Tool báo lỗi khi khởi động lại.' });
        } else {
          done({
            ok: true,
            status: this.status,
            accountTag: this.accountTag,
            message: 'Đã ghi Token mới, xóa session cũ và khởi động lại StreamFarming.',
          });
        }
      }, 3500);
    });

    return earlyResult;
  }

  async updateStreamConfigAndRestart(payload = {}) {
    const shouldRestart = payload.restart !== false;
    if (shouldRestart) {
      await this.stop();
    }

    let applied;
    try {
      applied = await applyStreamConfigUpdate(this.config, payload);
    } catch (err) {
      if (shouldRestart) {
        this.start();
      }
      return {
        ok: false,
        status: this.status,
        error: this.redactor.redact(err.message),
      };
    }

    if (shouldRestart) {
      this.crashTimestamps = [];
      const startRes = this.start();
      if (!startRes.ok) {
        return startRes;
      }
    }

    return {
      ok: true,
      status: this.status,
      savedImageRelPath: applied.savedImageRelPath || '',
      message: `Đã áp dụng cấu hình Stream (${applied.summary})${shouldRestart ? ' và khởi động lại tool.' : '.'}`,
    };
  }

  async rotateIpSafely({
    ispChoice = '',
    customCommand = '',
    dryRun = false,
    autoMode = false,
  } = {}) {
    if (dryRun) {
      const inspected = await this.ipRotator.inspectChangeIpMenu(
        customCommand || this.config.rotateIpCommand || ''
      );
      return {
        ...inspected,
        output: this.redactor.redact(inspected.output),
      };
    }

    if (this.ipRotating) {
      return { ok: false, error: 'Đang trong tiến trình xoay IP, vui lòng đợi vài giây.' };
    }

    this._clearTimers();
    this.ipRotating = true;
    this.lastIpRotateAtMs = Date.now();
    try {
      // 1. Dừng an toàn StreamFarming trước khi đổi IP để không gây đứt/lặp reconnect Discord (chống Reset Password!)
      await this.stop();
      await new Promise((r) => setTimeout(r, 400));

      // 2. Xóa session cũ vì đổi IP mới sẽ bắt đầu phiên sạch
      const sessionPath = resolveToolFile(
        this.config.toolDir,
        this.config.sessionFileToClear || 'data/sessions.json'
      );
      if (sessionPath && fs.existsSync(sessionPath)) {
        try {
          fs.unlinkSync(sessionPath);
        } catch {
          // ignore
        }
      }

      // 3. Chạy lệnh changeip thông minh: xoay lần lượt các nhà mạng & kiểm tra Discord /api/v9/gateway === 200
      const maxTries = Math.max(1, Math.min(6, Number(this.config.rotateIpMaxTries) || 4));
      const rotRes = await this.ipRotator.rotateIpWithChangeIp({
        ispChoice: ispChoice || this.config.rotateIpChoice || '1',
        customCommand: customCommand || this.config.rotateIpCommand || '',
        requireCleanDiscord: true,
        maxTries,
        startCursor: autoMode ? this.ispRotateCursor : 0,
        onProgress: (line) => this._pushAgentLog(line),
      });

      this.ispRotateCursor = (this.ispRotateCursor + Math.max(1, Number(rotRes.triesUsed) || 1)) % 12;
      this.lastIpRotateAtMs = Date.now();
      this.lastIpRotateClean = Boolean(rotRes.ok && rotRes.discordClean !== false);

      if (rotRes.newIp && rotRes.newIp !== 'N/A' && typeof this.onExternalIpChange === 'function') {
        this.onExternalIpChange(rotRes.newIp);
      }

      this._pushAgentLog(`[VPS-Agent] ${this.redactor.redact(rotRes.message)}`);

      // 4. Nếu đã có IP sạch -> bật lại StreamFarming ngay; nếu vẫn dính 429 -> tạm nghỉ 90s thay vì spam Discord!
      if (this.lastIpRotateClean) {
        this.autoRotateFailStreak = 0;
        this.rateLimitDetected = false;
        this.crashTimestamps = [];
        this.ipRotating = false;
        this.start();
      } else {
        this.autoRotateFailStreak += 1;
        const retrySec = Math.min(180, 90 * Math.min(2, this.autoRotateFailStreak));
        const snippet = rotRes.output
          ? ` | Menu/Output: ${this.redactor.redact(rotRes.output).replace(/\s+/g, ' ').slice(0, 180)}`
          : '';
        this._pushAgentLog(
          `[VPS-Agent] [WARN] Chưa lấy được IP sạch Discord (HTTP ${rotRes.discordStatusCode || '429'}). Tạm dừng tool ${retrySec}s rồi tự động xoay IP lại (không spam Discord)!${snippet}`
        );
        this._setStatus(
          'ERROR',
          `IP ${rotRes.newIp || 'hiện tại'} vẫn bị Discord chặn (HTTP ${rotRes.discordStatusCode || '429'}). Sẽ tự xoay IP lại sau ${retrySec}s.`
        );
        this.ipRotating = false;
        this.manualStop = false;
        this.ipRotationTimer = setTimeout(() => {
          this.ipRotationTimer = null;
          if (!this.manualStop && !this.ipRotating && this.status !== 'TOKEN_DIE') {
            void this.rotateIpSafely({
              ispChoice: this.config.rotateIpChoice || '1',
              customCommand: this.config.rotateIpCommand || '',
              autoMode: true,
            });
          }
        }, retrySec * 1000);
      }

      return {
        ...rotRes,
        status: this.status,
        output: this.redactor.redact(rotRes.output || ''),
      };
    } catch (err) {
      this.ipRotating = false;
      this.start();
      return {
        ok: false,
        status: this.status,
        error: this.redactor.redact(err.message),
      };
    } finally {
      this.ipRotating = false;
    }
  }
}

module.exports = { ToolProcessManager };
