'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');
const express = require('express');
const { Server: SocketIOServer } = require('socket.io');

const {
  computeAdminSessionToken,
  timingSafeEqualStr,
  validateVpsTag,
  validateDiscordId,
  validateHttpUrl,
  validateTokenCandidate,
  normalizeHexColor,
  validateExpiryDate,
  computeDaysUntilExpiry,
  redactSecrets,
} = require('../utils/security');

const {
  buildOneClickInstallCommand,
  createShortInstallToken,
  getShortInstallEntry,
  readInstallerScript,
  readAgentSourceBundle,
} = require('../utils/installScript');

const { provisionVpsOverSsh } = require('../utils/sshProvisioner');

function parseCookies(header) {
  const out = {};
  if (!header || typeof header !== 'string') return out;
  for (const part of header.split(';')) {
    const idx = part.indexOf('=');
    if (idx === -1) continue;
    const key = part.slice(0, idx).trim();
    const val = part.slice(idx + 1).trim();
    if (key) {
      try {
        out[key] = decodeURIComponent(val);
      } catch {
        out[key] = val;
      }
    }
  }
  return out;
}

function createWebServer({ config, db }) {
  const app = express();
  const server = http.createServer(app);
  server.requestTimeout = 540000;
  const io = new SocketIOServer(server, {
    cors: { origin: false },
    pingInterval: 15000,
    pingTimeout: 10000,
    maxHttpBufferSize: 10 * 1024 * 1024,
  });

  const expectedSessionToken = computeAdminSessionToken(config.adminKey);
  const portalRestartCooldowns = new Map();
  const portalLoginAttempts = new Map();
  let hubRef = null;
  let botRef = null;

  app.disable('x-powered-by');
  app.use(express.json({ limit: '10mb' }));

  app.use((req, res, next) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('X-Frame-Options', 'DENY');
    res.setHeader('Referrer-Policy', 'no-referrer');
    next();
  });

  function isRequestAuthenticated(req) {
    const headerKey =
      req.headers['x-admin-key'] ||
      (typeof req.headers.authorization === 'string' &&
      req.headers.authorization.startsWith('Bearer ')
        ? req.headers.authorization.slice(7).trim()
        : '');

    if (headerKey && timingSafeEqualStr(String(headerKey), config.adminKey)) {
      return true;
    }

    const cookies = parseCookies(req.headers.cookie);
    const cookieVal = String(cookies.sf_admin_session || '').trim();
    if (cookieVal && timingSafeEqualStr(cookieVal, expectedSessionToken)) {
      return true;
    }

    return false;
  }

  function requireAdmin(req, res, next) {
    if (!isRequestAuthenticated(req)) {
      return res.status(401).json({ ok: false, error: 'Chưa đăng nhập hoặc Admin Key không đúng.' });
    }
    return next();
  }

  function setSessionCookie(res, req) {
    const isSecure =
      req.secure ||
      req.headers['x-forwarded-proto'] === 'https' ||
      config.publicHubUrl.startsWith('https://');
    const cookieParts = [
      `sf_admin_session=${encodeURIComponent(expectedSessionToken)}`,
      'Path=/',
      'HttpOnly',
      'SameSite=Lax',
      'Max-Age=604800',
    ];
    if (isSecure) cookieParts.push('Secure');
    res.setHeader('Set-Cookie', cookieParts.join('; '));
  }

  function setPortalCookie(res, req, rawToken, maxAgeSec = 1800) {
    const isSecure =
      req.secure ||
      req.headers['x-forwarded-proto'] === 'https' ||
      config.publicHubUrl.startsWith('https://');
    const cookieParts = [
      `sf_portal_session=${encodeURIComponent(rawToken)}`,
      'Path=/',
      'HttpOnly',
      'SameSite=Lax',
      `Max-Age=${Math.max(60, Math.floor(maxAgeSec))}`,
    ];
    if (isSecure) cookieParts.push('Secure');
    res.setHeader('Set-Cookie', cookieParts.join('; '));
  }

  function resolvePortalRequest(req) {
    const headerTok = String(req.headers['x-portal-token'] || '').trim();
    const cookies = parseCookies(req.headers.cookie);
    const cookieTok = String(cookies.sf_portal_session || '').trim();
    const raw = headerTok || cookieTok;
    if (!raw) return null;
    return db.resolvePortalSession(raw);
  }

  function requirePortal(req, res, next) {
    const resolved = resolvePortalRequest(req);
    if (!resolved) {
      return res.status(401).json({
        ok: false,
        state: 'PORTAL_EXPIRED',
        error: 'Link đăng nhập web đã hết hạn hoặc không hợp lệ. Hãy bấm lại nút "Đăng Nhập Web" trên Discord để lấy link mới.',
      });
    }
    req.portal = resolved;
    return next();
  }

  function sanitizeNodeForPortal(node, sessionExpiresAt) {
    return {
      vps_tag: node.vps_tag,
      status: node.status,
      connected: hubRef ? hubRef.isAgentOnline(node.vps_tag) : false,
      account_tag: node.account_tag || '',
      stream_enabled: Boolean(node.stream_enabled ?? 1),
      external_ip: node.external_ip || '',
      expires_at: node.expires_at || '',
      days_left: computeDaysUntilExpiry(node.expires_at),
      last_error: node.last_error ? redactSecrets(node.last_error).slice(0, 260) : '',
      notes: node.notes || '',
      portal_expires_at: sessionExpiresAt,
    };
  }

  function checkPortalLoginRateLimit(vpsTag) {
    const key = String(vpsTag || '').toUpperCase();
    const now = Date.now();
    const windowMs = 10 * 60 * 1000;
    const minGapMs = Number(config.portalLoginCooldownMs ?? 10000);
    const maxAttempts = 6;
    const rec = portalLoginAttempts.get(key) || { timestamps: [] };
    rec.timestamps = rec.timestamps.filter((t) => now - t < windowMs);
    const lastTs = rec.timestamps[rec.timestamps.length - 1] || 0;
    if (minGapMs > 0 && lastTs > 0 && now - lastTs < minGapMs) {
      const waitSec = Math.max(1, Math.ceil((minGapMs - (now - lastTs)) / 1000));
      return {
        ok: false,
        error: `Vui lòng đợi thêm ${waitSec} giây rồi thử đăng nhập lại (chống spam Discord).`,
      };
    }
    if (rec.timestamps.length >= maxAttempts) {
      return {
        ok: false,
        error: 'Bạn đã thử đăng nhập quá 6 lần trong 10 phút. Vui lòng tạm nghỉ để bảo vệ IP VPS và tài khoản Discord.',
      };
    }
    rec.timestamps.push(now);
    portalLoginAttempts.set(key, rec);
    return { ok: true };
  }

  function buildPortalUrlForNode(node, { ttlMinutes = 30, createdBy = 'admin', overrideBaseUrl = '' } = {}) {
    const session = db.createPortalSession({
      vpsTag: node.vps_tag,
      customerDiscordId: node.customer_discord_id,
      ttlMinutes,
      createdBy,
    });
    const base = String(overrideBaseUrl || config.publicHubUrl || '')
      .trim()
      .replace(/\/+$/, '');
    const portalUrl = `${base}/portal?t=${encodeURIComponent(session.token)}`;
    return {
      ...session,
      baseUrl: base,
      portalUrl,
      isLocalHub: /localhost|127\.0\.0\.1/i.test(base),
    };
  }

  // ==================== PUBLIC HEALTH & 1-CLICK INSTALLER ====================

  app.get('/health', (_req, res) => {
    res.json({
      ok: true,
      uptimeSec: Math.floor(process.uptime()),
      botReady: botRef ? botRef.isReady() : false,
      onlineAgents: hubRef ? hubRef.getOnlineTags().length : 0,
    });
  });

  app.get('/install/vps.sh', (_req, res) => {
    const script = readInstallerScript(config.vpsAgentDir);
    if (!script) {
      return res.status(404).type('text/plain').send('# install-vps.sh not found\n');
    }
    res.setHeader('Content-Type', 'text/x-shellscript; charset=utf-8');
    res.setHeader('Cache-Control', 'no-store');
    return res.send(script);
  });

  // Lệnh siêu ngắn (mã 6 ký tự hạn 15 phút) dành cho VNC Console khi không paste được
  app.get('/i/:code', (req, res) => {
    const entry = getShortInstallEntry(req.params.code);
    if (!entry) {
      return res
        .status(404)
        .type('text/plain')
        .send('echo "[LOI] Ma cai dat ngan da het han (15 phut) hoac khong ton tai. Hay bam tao lai tren Web Admin."\nexit 1\n');
    }
    const fullCmd = buildOneClickInstallCommand({
      vpsTag: entry.vpsTag,
      agentSecret: entry.agentSecret,
      hubUrl: entry.hubUrl,
      sourceUrl: entry.sourceUrl,
    });
    res.setHeader('Content-Type', 'text/x-shellscript; charset=utf-8');
    res.setHeader('Cache-Control', 'no-store');
    return res.send(`#!/usr/bin/env bash\nset -euo pipefail\n${fullCmd}\n`);
  });

  // Trả bộ source vps-agent siêu nhẹ khi VPS cung cấp đúng VPS_TAG + AGENT_SECRET
  app.get('/install/agent-bundle.json', (req, res) => {
    const vpsTag = String(req.query.tag || '').trim().toUpperCase();
    const secret = String(req.headers['x-agent-secret'] || req.query.secret || '').trim();

    if (!vpsTag || !secret) {
      return res.status(401).json({ ok: false, error: 'Thiếu xác thực tag/secret.' });
    }

    const node = db.getVpsByTag(vpsTag);
    if (!node || !timingSafeEqualStr(node.agent_secret, secret)) {
      return res.status(403).json({ ok: false, error: 'Sai thông tin xác thực VPS Agent.' });
    }

    try {
      const files = readAgentSourceBundle(config.vpsAgentDir);
      res.setHeader('Cache-Control', 'no-store');
      return res.json({ ok: true, vpsTag: node.vps_tag, files });
    } catch (err) {
      return res.status(500).json({ ok: false, error: err.message });
    }
  });

  // Cấp gói source StreamFarming tích hợp sẵn (riêng tư, xác thực bằng X-Agent-Secret) cho VPS mới trắng
  app.get('/install/streambadge.tar.gz', (req, res) => {
    const vpsTag = String(req.query.tag || '').trim().toUpperCase();
    const secret = String(req.headers['x-agent-secret'] || req.query.secret || '').trim();

    if (!vpsTag || !secret) {
      return res.status(401).json({ ok: false, error: 'Thiếu xác thực tag/secret.' });
    }

    const node = db.getVpsByTag(vpsTag);
    if (!node || !timingSafeEqualStr(node.agent_secret, secret)) {
      return res.status(403).json({ ok: false, error: 'Sai thông tin xác thực VPS Agent.' });
    }

    const tarPath = path.resolve(config.vpsAgentDir, '..', 'streambadge-source.tar.gz');
    if (!fs.existsSync(tarPath)) {
      return res
        .status(404)
        .json({ ok: false, error: 'Chưa có gói streambadge-source.tar.gz tích hợp trên Host.' });
    }

    res.setHeader('Content-Type', 'application/gzip');
    res.setHeader('Cache-Control', 'no-store');
    return res.sendFile(tarPath);
  });

  // ==================== AUTH ROUTES ====================

  app.get('/api/auth/status', (req, res) => {
    const authenticated = isRequestAuthenticated(req);
    res.json({
      ok: true,
      authenticated,
      ownerDiscordId: config.ownerDiscordId,
      publicHubUrl: config.publicHubUrl,
      defaultSourceUrl: config.streamFarmingSourceUrl,
      bot: botRef ? botRef.getBotInfo() : { ready: false, tag: '', id: '', guildCount: 0 },
    });
  });

  app.post('/api/auth/login', (req, res) => {
    const submittedKey = String(req.body?.adminKey || '').trim();
    if (!submittedKey || !timingSafeEqualStr(submittedKey, config.adminKey)) {
      return res.status(401).json({ ok: false, error: 'Admin Key không chính xác.' });
    }
    setSessionCookie(res, req);
    return res.json({ ok: true });
  });

  app.post('/api/auth/logout', (_req, res) => {
    res.setHeader('Set-Cookie', 'sf_admin_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0');
    res.json({ ok: true });
  });

  // ==================== VPS FLEET MANAGEMENT (TAB 1) ====================

  app.get('/api/vps', requireAdmin, (req, res) => {
    const onlyErrors = req.query.onlyErrors === '1' || req.query.onlyErrors === 'true';
    const search = String(req.query.search || '').trim();
    const rows = db.listVpsNodes({ onlyErrors, search });
    const nodes = rows.map((n) => (hubRef ? hubRef.sanitizeNodeForAdmin(n) : n));
    res.json({
      ok: true,
      nodes,
      stats: db.getSummaryStats(),
    });
  });

  app.post('/api/vps', requireAdmin, async (req, res) => {
    const tagCheck = validateVpsTag(req.body?.vps_tag);
    if (!tagCheck.ok) {
      return res.status(400).json({ ok: false, error: tagCheck.error });
    }

    const idCheck = validateDiscordId(req.body?.customer_discord_id);
    if (!idCheck.ok) {
      return res.status(400).json({ ok: false, error: idCheck.error });
    }

    const linkCheck = validateHttpUrl(req.body?.vps_panel_link, true);
    if (!linkCheck.ok) {
      return res.status(400).json({ ok: false, error: linkCheck.error });
    }

    const renewLinkCheck = validateHttpUrl(req.body?.vps_renew_link, true);
    if (!renewLinkCheck.ok) {
      return res
        .status(400)
        .json({ ok: false, error: `Link Gia Hạn VPS: ${renewLinkCheck.error}` });
    }

    const expiryCheck = validateExpiryDate(req.body?.expires_at);
    if (!expiryCheck.ok) {
      return res.status(400).json({ ok: false, error: expiryCheck.error });
    }

    if (db.getVpsByTag(tagCheck.value)) {
      return res.status(409).json({
        ok: false,
        error: `Mã VPS [${tagCheck.value}] đã tồn tại. Hãy dùng mã khác (ví dụ: VPS-02).`,
      });
    }

    const notes = String(req.body?.notes || '').trim().slice(0, 240);
    const sourceUrl = String(req.body?.source_url || config.streamFarmingSourceUrl || '').trim();

    let customerUsername = '';
    if (botRef && botRef.isReady()) {
      customerUsername = await botRef.resolveCustomerUsername(idCheck.value);
    }

    const created = db.createVpsNode({
      vps_tag: tagCheck.value,
      customer_discord_id: idCheck.value,
      customer_username: customerUsername,
      vps_panel_link: linkCheck.value,
      vps_renew_link: renewLinkCheck.value,
      expires_at: expiryCheck.value,
      notes,
    });

    const installCommand = buildOneClickInstallCommand({
      vpsTag: created.vps_tag,
      agentSecret: created.agent_secret,
      hubUrl: config.publicHubUrl,
      sourceUrl,
    });

    const inc = db.addIncident({
      vps_tag: created.vps_tag,
      customer_discord_id: created.customer_discord_id,
      level: 'INFO',
      category: 'VPS_CREATED',
      message: `Admin tạo mới hồ sơ ${created.vps_tag} và gán cho khách ID ${created.customer_discord_id}.`,
    });

    if (hubRef) {
      hubRef.broadcastNodeUpdate(created.vps_tag);
      hubRef.broadcastIncident(inc);
    }

    return res.status(201).json({
      ok: true,
      node: hubRef ? hubRef.sanitizeNodeForAdmin(created) : created,
      installCommand,
    });
  });

  app.patch('/api/vps/:tag', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const existing = db.getVpsByTag(tag);
    if (!existing) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    const patch = {};

    if (req.body?.customer_discord_id !== undefined) {
      const idCheck = validateDiscordId(req.body.customer_discord_id);
      if (!idCheck.ok) return res.status(400).json({ ok: false, error: idCheck.error });
      patch.customer_discord_id = idCheck.value;
      if (botRef && botRef.isReady()) {
        patch.customer_username = await botRef.resolveCustomerUsername(idCheck.value);
      }
    }

    if (req.body?.vps_panel_link !== undefined) {
      const linkCheck = validateHttpUrl(req.body.vps_panel_link, true);
      if (!linkCheck.ok) return res.status(400).json({ ok: false, error: linkCheck.error });
      patch.vps_panel_link = linkCheck.value;
    }

    if (req.body?.vps_renew_link !== undefined) {
      const renewCheck = validateHttpUrl(req.body.vps_renew_link, true);
      if (!renewCheck.ok) {
        return res
          .status(400)
          .json({ ok: false, error: `Link Gia Hạn VPS: ${renewCheck.error}` });
      }
      patch.vps_renew_link = renewCheck.value;
    }

    if (req.body?.expires_at !== undefined) {
      const expiryCheck = validateExpiryDate(req.body.expires_at);
      if (!expiryCheck.ok) {
        return res.status(400).json({ ok: false, error: expiryCheck.error });
      }
      patch.expires_at = expiryCheck.value;
    }

    if (req.body?.notes !== undefined) {
      patch.notes = String(req.body.notes || '').trim().slice(0, 240);
    }

    const updated = db.updateVpsNode(tag, patch);
    if (hubRef) {
      hubRef.broadcastNodeUpdate(tag);
    }

    return res.json({
      ok: true,
      node: hubRef ? hubRef.sanitizeNodeForAdmin(updated) : updated,
    });
  });

  app.delete('/api/vps/:tag', requireAdmin, (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const existing = db.getVpsByTag(tag);
    if (!existing) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    if (hubRef) {
      hubRef.disconnectAgent(tag, 'VPS node deleted by admin');
    }

    db.deleteVpsNode(tag);
    const inc = db.addIncident({
      vps_tag: tag,
      customer_discord_id: existing.customer_discord_id,
      level: 'WARN',
      category: 'VPS_DELETED',
      message: `Admin đã xóa hồ sơ ${tag} khỏi hệ thống.`,
    });

    if (hubRef) {
      hubRef.broadcastNodeDeleted(tag);
      hubRef.broadcastIncident(inc);
    }

    return res.json({ ok: true });
  });

  app.get('/api/vps/:tag/setup-command', requireAdmin, (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    const hubUrlOverride = String(req.query.hubUrl || config.publicHubUrl || '')
      .trim()
      .replace(/\/+$/, '');
    const sourceUrl = String(req.query.sourceUrl || config.streamFarmingSourceUrl || '').trim();
    const installCommand = buildOneClickInstallCommand({
      vpsTag: node.vps_tag,
      agentSecret: node.agent_secret,
      hubUrl: hubUrlOverride,
      sourceUrl,
    });
    const shortInfo = createShortInstallToken({
      vpsTag: node.vps_tag,
      agentSecret: node.agent_secret,
      hubUrl: hubUrlOverride,
      sourceUrl,
    });

    return res.json({
      ok: true,
      vps_tag: node.vps_tag,
      hubUrl: hubUrlOverride,
      isLocalHub: /localhost|127\.0\.0\.1/i.test(hubUrlOverride),
      installCommand,
      shortCommand: shortInfo.shortCommand,
      shortExpiresMin: shortInfo.expiresInMinutes,
    });
  });

  // Cài tự động qua SSH trực tiếp từ Web Dashboard (KHÔNG lưu mật khẩu SSH vào SQLite!)
  app.post('/api/vps/:tag/ssh-provision', requireAdmin, async (req, res) => {
    // Cho phép phiên cài SSH trên VPS 512MB chạy tối đa ~9 phút mà không bị Node HTTP timeout (mặc định 5 phút) cắt sớm
    if (typeof req.setTimeout === 'function') req.setTimeout(540000);
    if (typeof res.setTimeout === 'function') res.setTimeout(540000);

    const tag = String(req.params.tag || '').trim().toUpperCase();
    const node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    const rawHubUrl = String(req.body?.hubUrl || config.publicHubUrl || '')
      .trim()
      .replace(/\/+$/, '');
    const hubCheck = validateHttpUrl(rawHubUrl, false);
    if (!hubCheck.ok) {
      return res.status(400).json({ ok: false, error: `Hub URL: ${hubCheck.error}` });
    }

    const sourceUrl = String(req.body?.sourceUrl || config.streamFarmingSourceUrl || '').trim();
    const toolDir = String(req.body?.toolDir || '/root/streambadge').trim();
    const keepExistingTool = req.body?.keepExistingTool !== false;

    const result = await provisionVpsOverSsh({
      hostPort: req.body?.hostPort,
      port: req.body?.port,
      username: req.body?.username || 'root',
      password: req.body?.password,
      vpsTag: node.vps_tag,
      hubUrl: hubCheck.value,
      agentSecret: node.agent_secret,
      vpsAgentDir: config.vpsAgentDir,
      toolDir,
      sourceUrl,
      keepExistingTool,
      getAgentConnectedAt: () => (hubRef ? hubRef.getAgentConnectedAt(node.vps_tag) : 0),
      onLog(line) {
        if (hubRef) hubRef.broadcastSshLog(node.vps_tag, line);
      },
    });

    const inc = db.addIncident({
      vps_tag: node.vps_tag,
      customer_discord_id: node.customer_discord_id,
      level: result.ok ? 'INFO' : 'ERROR',
      category: result.ok ? 'SSH_PROVISION_OK' : 'SSH_PROVISION_FAILED',
      message: result.ok
        ? `Đã cài tự động VPS Agent [${node.vps_tag}] qua SSH thành công.`
        : `Cài tự động SSH cho [${node.vps_tag}] thất bại: ${result.error}`,
    });
    if (hubRef) hubRef.broadcastIncident(inc);

    return res.status(result.ok ? 200 : 400).json(result);
  });

  // Cấu hình Ảnh Treo Stream + ID Phòng Voice + ID Server riêng cho từng VPS
  app.post('/api/vps/:tag/stream-config', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    const guildId = String(req.body?.guildId ?? '').trim();
    if (guildId && !/^\d{17,21}$/.test(guildId)) {
      return res
        .status(400)
        .json({ ok: false, error: 'ID Server (GUILD_ID) phải là số Snowflake 17–21 chữ số hoặc để trống.' });
    }

    const voiceChannelId = String(req.body?.voiceChannelId ?? '').trim();
    if (voiceChannelId && !/^\d{17,21}$/.test(voiceChannelId)) {
      return res
        .status(400)
        .json({ ok: false, error: 'ID Phòng Voice (VOICE_CHANNEL_ID) phải là số Snowflake 17–21 chữ số.' });
    }

    const imageUrl = String(req.body?.imageUrl || '').trim();
    if (imageUrl) {
      const imgCheck = validateHttpUrl(imageUrl, true);
      if (!imgCheck.ok) {
        return res.status(400).json({ ok: false, error: `Link ảnh Stream: ${imgCheck.error}` });
      }
    }

    const imageBase64 = String(req.body?.imageBase64 || '').trim();
    if (imageBase64 && imageBase64.length > 10 * 1024 * 1024) {
      return res.status(400).json({ ok: false, error: 'File ảnh tải lên quá lớn (tối đa ~6MB).' });
    }

    const streamEnabled = req.body?.streamEnabled !== false;
    const gameName = String(req.body?.gameName || '').trim().slice(0, 80);
    const restart = req.body?.restart !== false;

    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });

    const result = await hubRef.updateStreamConfigOnVps(tag, {
      streamEnabled,
      guildId,
      voiceChannelId,
      imageUrl,
      imageBase64,
      gameName,
      restart,
      actor: 'admin:web',
    });

    return res.status(result.ok ? 200 : 400).json({
      ...result,
      node: hubRef.sanitizeNodeForAdmin(db.getVpsByTag(tag)),
    });
  });

  // Xoay IP dân cư an toàn (changeip) cho đúng 1 VPS (dừng tool -> xóa session -> changeip -> bật lại)
  app.post('/api/vps/:tag/rotate-ip', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });

    const ispChoice = String(req.body?.ispChoice || '').trim().slice(0, 20);
    const customCommand = String(req.body?.customCommand || '').trim().slice(0, 80);
    const dryRun = Boolean(req.body?.dryRun);

    const result = await hubRef.rotateIpOnVps(tag, {
      ispChoice,
      customCommand,
      dryRun,
      actor: 'admin:web',
    });

    return res.status(result.ok ? 200 : 400).json({
      ...result,
      node: hubRef.sanitizeNodeForAdmin(db.getVpsByTag(tag)),
    });
  });

  app.post('/api/vps/:tag/rotate-secret', requireAdmin, (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const rotated = db.rotateAgentSecret(tag);
    if (!rotated) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    if (hubRef) {
      hubRef.disconnectAgent(tag, 'Agent secret rotated by admin');
      hubRef.broadcastNodeUpdate(tag);
    }

    const installCommand = buildOneClickInstallCommand({
      vpsTag: rotated.vps_tag,
      agentSecret: rotated.agent_secret,
      hubUrl: config.publicHubUrl,
      sourceUrl: config.streamFarmingSourceUrl,
    });

    return res.json({
      ok: true,
      vps_tag: rotated.vps_tag,
      installCommand,
    });
  });

  app.post('/api/vps/:tag/control', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const action = String(req.body?.action || '').trim().toLowerCase();
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });

    const result = await hubRef.controlVpsProcess(tag, action, 'admin:web');
    return res.status(result.ok ? 200 : 400).json(result);
  });

  app.post('/api/vps/:tag/send-renew-dm', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    let node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    // Cho phép Admin dán/cập nhật Link Gia Hạn & Ngày hết hạn ngay trong lúc bấm gửi DM
    const patch = {};
    if (req.body?.vps_renew_link !== undefined) {
      const renewCheck = validateHttpUrl(req.body.vps_renew_link, false);
      if (!renewCheck.ok) {
        return res
          .status(400)
          .json({ ok: false, error: `Link Gia Hạn VPS: ${renewCheck.error}` });
      }
      patch.vps_renew_link = renewCheck.value;
    }
    if (req.body?.expires_at !== undefined) {
      const expiryCheck = validateExpiryDate(req.body.expires_at);
      if (!expiryCheck.ok) {
        return res.status(400).json({ ok: false, error: expiryCheck.error });
      }
      patch.expires_at = expiryCheck.value;
    }
    if (Object.keys(patch).length > 0) {
      node = db.updateVpsNode(tag, patch);
      if (hubRef) hubRef.broadcastNodeUpdate(tag);
    }

    const currentCheck = validateHttpUrl(node.vps_renew_link, false);
    if (!currentCheck.ok) {
      return res.status(400).json({
        ok: false,
        error: `VPS [${tag}] chưa có Link Gia Hạn VPS. Hãy dán link gia hạn riêng cho khách trước.`,
      });
    }

    if (!botRef || !botRef.notifier) {
      return res.status(503).json({ ok: false, error: 'Discord Bot chưa sẵn sàng để gửi DM.' });
    }

    const note = String(req.body?.note || '').trim().slice(0, 220);
    const result = await botRef.notifier.sendRenewLinkDm(node, { note, sentBy: 'admin' });
    return res.status(result.ok ? 200 : 400).json({
      ...result,
      node: hubRef ? hubRef.sanitizeNodeForAdmin(db.getVpsByTag(tag)) : db.getVpsByTag(tag),
    });
  });

  // ==================== CUSTOMER WEB LOGIN PORTAL ====================

  app.get('/portal', (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const qToken = String(req.query.t || '').trim();
    if (qToken) {
      const resolved = db.resolvePortalSession(qToken);
      if (resolved) {
        const remainSec = Math.max(60, Math.floor((resolved.session.expires_at - Date.now()) / 1000));
        setPortalCookie(res, req, qToken, remainSec);
        return res.redirect(302, '/portal');
      }
    }
    return res.sendFile(path.join(__dirname, 'public', 'portal.html'));
  });

  app.get('/api/portal/status', requirePortal, (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    return res.json({
      ok: true,
      node: sanitizeNodeForPortal(req.portal.node, req.portal.session.expires_at),
    });
  });

  app.post('/api/portal/logout', (_req, res) => {
    res.setHeader('Set-Cookie', 'sf_portal_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0');
    return res.json({ ok: true });
  });

  app.post('/api/portal/qr/start', requirePortal, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const { node, session } = req.portal;
    const accountRole = String(req.body?.accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });

    const result = await hubRef.startQrLoginOnVps(node.vps_tag, {
      accountRole,
      actor: `customer:${session.customer_discord_id}:qr`,
    });
    const freshNode = db.getVpsByTag(node.vps_tag) || node;
    return res.status(result.ok ? 200 : result.offline ? 503 : 400).json({
      ...result,
      node: sanitizeNodeForPortal(freshNode, session.expires_at),
    });
  });

  app.get('/api/portal/qr/status', requirePortal, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const { node, session } = req.portal;
    const qrSessionId = String(req.query.id || '').trim();
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });

    const result = await hubRef.getQrLoginStatusOnVps(node.vps_tag, {
      qrSessionId,
      actor: `customer:${session.customer_discord_id}:qr`,
    });
    const freshNode = db.getVpsByTag(node.vps_tag) || node;
    return res.json({
      ...result,
      node: sanitizeNodeForPortal(freshNode, session.expires_at),
    });
  });

  app.post('/api/portal/qr/cancel', requirePortal, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const { node } = req.portal;
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.cancelQrLoginOnVps(node.vps_tag, {
      qrSessionId: String(req.body?.qrSessionId || '').trim(),
    });
    return res.json(result);
  });

  app.post('/api/portal/login', requirePortal, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const { node, session } = req.portal;
    const login = String(req.body?.login || '').trim();
    const password = String(req.body?.password || '');
    const accountRole = String(req.body?.accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';

    if (!login || !password) {
      return res.status(400).json({
        ok: false,
        state: 'INVALID_INPUT',
        error: 'Vui lòng nhập đầy đủ Email / Số điện thoại và Mật khẩu Discord.',
      });
    }

    const rateCheck = checkPortalLoginRateLimit(node.vps_tag);
    if (!rateCheck.ok) {
      return res.status(429).json({
        ok: false,
        state: 'RATE_LIMITED',
        error: rateCheck.error,
      });
    }

    if (!hubRef) {
      return res.status(503).json({ ok: false, state: 'UNAVAILABLE', error: 'AgentHub chưa sẵn sàng.' });
    }

    const result = await hubRef.loginWithEmailOnVps(node.vps_tag, {
      login,
      password,
      accountRole,
      actor: `customer:${session.customer_discord_id}:portal`,
    });

    const freshNode = db.getVpsByTag(node.vps_tag) || node;
    const httpCode = result.ok
      ? 200
      : result.state === 'MFA_REQUIRED'
      ? 200
      : result.state === 'RATE_LIMITED'
      ? 429
      : result.offline
      ? 503
      : 400;

    return res.status(httpCode).json({
      ...result,
      node: sanitizeNodeForPortal(freshNode, session.expires_at),
    });
  });

  app.post('/api/portal/mfa', requirePortal, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const { node, session } = req.portal;
    const mfaSessionId = String(req.body?.mfaSessionId || '').trim();
    const method = String(req.body?.method || 'totp').trim().toLowerCase();
    const code = String(req.body?.code || '').trim();

    if (!mfaSessionId) {
      return res.status(400).json({
        ok: false,
        state: 'INVALID_INPUT',
        error: 'Thiếu mã phiên xác minh 2FA.',
      });
    }

    if (!hubRef) {
      return res.status(503).json({ ok: false, state: 'UNAVAILABLE', error: 'AgentHub chưa sẵn sàng.' });
    }

    const result = await hubRef.submitMfaOnVps(node.vps_tag, {
      mfaSessionId,
      method,
      code,
      actor: `customer:${session.customer_discord_id}:portal`,
    });

    const freshNode = db.getVpsByTag(node.vps_tag) || node;
    const httpCode = result.ok || result.state === 'MFA_SMS_SENT' ? 200 : result.offline ? 503 : 400;

    return res.status(httpCode).json({
      ...result,
      node: sanitizeNodeForPortal(freshNode, session.expires_at),
    });
  });

  app.post('/api/portal/token', requirePortal, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const { node, session } = req.portal;
    const mainCheck = validateTokenCandidate(req.body?.mainToken);
    if (!mainCheck.ok) {
      return res.status(400).json({ ok: false, error: mainCheck.error });
    }

    let altToken = '';
    if (req.body?.altToken && String(req.body.altToken).trim()) {
      const altCheck = validateTokenCandidate(req.body.altToken);
      if (!altCheck.ok) {
        return res.status(400).json({ ok: false, error: `ALT_TOKEN: ${altCheck.error}` });
      }
      altToken = altCheck.value;
    }

    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.updateTokenOnVps(node.vps_tag, {
      mainToken: mainCheck.value,
      altToken,
      actor: `customer:${session.customer_discord_id}:portal`,
    });

    const freshNode = db.getVpsByTag(node.vps_tag) || node;
    return res.status(result.ok ? 200 : 400).json({
      ...result,
      node: sanitizeNodeForPortal(freshNode, session.expires_at),
    });
  });

  app.post('/api/portal/restart', requirePortal, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const { node, session } = req.portal;
    const cdKey = `${session.customer_discord_id}:${node.vps_tag}`;
    const cdMs = (config.restartCooldownSeconds || 30) * 1000;
    const now = Date.now();
    const lastUsed = portalRestartCooldowns.get(cdKey) || 0;
    if (now - lastUsed < cdMs) {
      const remainSec = Math.ceil((cdMs - (now - lastUsed)) / 1000);
      return res.status(429).json({
        ok: false,
        error: `Bạn vừa khởi động lại VPS ${node.vps_tag}. Vui lòng đợi thêm ${remainSec} giây.`,
      });
    }

    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    portalRestartCooldowns.set(cdKey, now);
    const result = await hubRef.controlVpsProcess(
      node.vps_tag,
      'restart',
      `customer:${session.customer_discord_id}:portal`
    );
    const freshNode = db.getVpsByTag(node.vps_tag) || node;
    return res.status(result.ok ? 200 : 400).json({
      ...result,
      node: sanitizeNodeForPortal(freshNode, session.expires_at),
    });
  });

  // ==================== ADMIN PORTAL LINK & EMAIL/PASS HELPER ====================

  app.post('/api/vps/:tag/portal-link', requireAdmin, (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }
    const ttlMinutes = Math.max(5, Math.min(1440, Number(req.body?.ttlMinutes) || 30));
    const overrideBaseUrl = String(req.body?.hubUrl || '').trim();
    const linkInfo = buildPortalUrlForNode(node, {
      ttlMinutes,
      createdBy: 'admin:web',
      overrideBaseUrl,
    });
    return res.json({
      ok: true,
      vps_tag: node.vps_tag,
      portalUrl: linkInfo.portalUrl,
      expiresAt: linkInfo.expiresAt,
      ttlMinutes: linkInfo.ttlMinutes,
      isLocalHub: linkInfo.isLocalHub,
    });
  });

  app.post('/api/vps/:tag/send-portal-dm', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }
    if (!botRef || !botRef.notifier) {
      return res.status(503).json({ ok: false, error: 'Discord Bot chưa sẵn sàng để gửi DM.' });
    }
    const ttlMinutes = Math.max(5, Math.min(1440, Number(req.body?.ttlMinutes) || 30));
    const linkInfo = buildPortalUrlForNode(node, {
      ttlMinutes,
      createdBy: 'admin:dm',
    });
    const dmRes = await botRef.notifier.sendPortalLinkDm(node, {
      portalUrl: linkInfo.portalUrl,
      ttlMinutes: linkInfo.ttlMinutes,
    });
    return res.status(dmRes.ok ? 200 : 400).json({
      ...dmRes,
      portalUrl: linkInfo.portalUrl,
      expiresAt: linkInfo.expiresAt,
      isLocalHub: linkInfo.isLocalHub,
    });
  });

  app.post('/api/vps/:tag/qr/start', requireAdmin, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const accountRole = String(req.body?.accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.startQrLoginOnVps(tag, { accountRole, actor: 'admin:qr' });
    return res.status(result.ok ? 200 : result.offline ? 503 : 400).json(result);
  });

  app.get('/api/vps/:tag/qr/status', requireAdmin, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const qrSessionId = String(req.query.id || '').trim();
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.getQrLoginStatusOnVps(tag, { qrSessionId, actor: 'admin:qr' });
    return res.json(result);
  });

  app.post('/api/vps/:tag/qr/cancel', requireAdmin, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const tag = String(req.params.tag || '').trim().toUpperCase();
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.cancelQrLoginOnVps(tag, {
      qrSessionId: String(req.body?.qrSessionId || '').trim(),
    });
    return res.json(result);
  });

  app.post('/api/vps/:tag/email-login', requireAdmin, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    const login = String(req.body?.login || '').trim();
    const password = String(req.body?.password || '');
    const accountRole = String(req.body?.accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
    if (!login || !password) {
      return res.status(400).json({
        ok: false,
        state: 'INVALID_INPUT',
        error: 'Vui lòng nhập đầy đủ Email / SĐT và Mật khẩu Discord.',
      });
    }

    const rateCheck = checkPortalLoginRateLimit(node.vps_tag);
    if (!rateCheck.ok) {
      return res.status(429).json({ ok: false, state: 'RATE_LIMITED', error: rateCheck.error });
    }

    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.loginWithEmailOnVps(tag, {
      login,
      password,
      accountRole,
      actor: 'admin:web',
    });
    const httpCode = result.ok || result.state === 'MFA_REQUIRED' ? 200 : result.state === 'RATE_LIMITED' ? 429 : 400;
    return res.status(httpCode).json(result);
  });

  app.post('/api/vps/:tag/email-login-mfa', requireAdmin, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const mfaSessionId = String(req.body?.mfaSessionId || '').trim();
    const method = String(req.body?.method || 'totp').trim().toLowerCase();
    const code = String(req.body?.code || '').trim();
    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.submitMfaOnVps(tag, {
      mfaSessionId,
      method,
      code,
      actor: 'admin:web',
    });
    const httpCode = result.ok || result.state === 'MFA_SMS_SENT' ? 200 : 400;
    return res.status(httpCode).json(result);
  });

  app.post('/api/vps/:tag/token', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const mainCheck = validateTokenCandidate(req.body?.mainToken);
    if (!mainCheck.ok) {
      return res.status(400).json({ ok: false, error: mainCheck.error });
    }

    let altToken = '';
    if (req.body?.altToken && String(req.body.altToken).trim()) {
      const altCheck = validateTokenCandidate(req.body.altToken);
      if (!altCheck.ok) {
        return res.status(400).json({ ok: false, error: `ALT_TOKEN: ${altCheck.error}` });
      }
      altToken = altCheck.value;
    }

    if (!hubRef) return res.status(503).json({ ok: false, error: 'AgentHub chưa sẵn sàng.' });
    const result = await hubRef.updateTokenOnVps(tag, {
      mainToken: mainCheck.value,
      altToken,
      actor: 'admin:web',
    });

    return res.status(result.ok ? 200 : 400).json(result);
  });

  // ==================== LIVE ERROR & LOG CENTER (TAB 2) ====================

  app.get('/api/vps/:tag/logs', requireAdmin, async (req, res) => {
    const tag = String(req.params.tag || '').trim().toUpperCase();
    const node = db.getVpsByTag(tag);
    if (!node) {
      return res.status(404).json({ ok: false, error: `Không tìm thấy VPS [${tag}].` });
    }

    const linesCount = Math.max(10, Math.min(40, Number(req.query.lines) || 35));
    const buffered = hubRef ? hubRef.getBufferedLogs(tag, 120) : [];

    if (!hubRef || !hubRef.isAgentOnline(tag)) {
      return res.json({
        ok: true,
        offline: true,
        status: node.status,
        lines: buffered.map((b) => b.line),
        buffered,
        message: 'VPS hiện đang mất kết nối (OFFLINE). Đang hiển thị log đệm gần nhất.',
      });
    }

    const liveRes = await hubRef.fetchLogsFromVps(tag, linesCount);
    return res.json({
      ok: liveRes.ok,
      offline: Boolean(liveRes.offline),
      status: liveRes.status || node.status,
      lines: liveRes.ok ? liveRes.lines : buffered.map((b) => b.line),
      buffered,
      telemetry: liveRes.telemetry || null,
      error: liveRes.ok ? '' : liveRes.error,
    });
  });

  app.get('/api/incidents', requireAdmin, (req, res) => {
    const vpsTag = String(req.query.vpsTag || '').trim().toUpperCase();
    const onlyErrors = req.query.onlyErrors === '1' || req.query.onlyErrors === 'true';
    const limit = Math.max(10, Math.min(200, Number(req.query.limit) || 80));
    const incidents = db.listIncidents({ vpsTag, onlyErrors, limit });
    res.json({ ok: true, incidents });
  });

  // ==================== DISCORD PANEL V2 CUSTOMIZER (TAB 3) ====================

  app.get('/api/panel', requireAdmin, (_req, res) => {
    res.json({ ok: true, panel: db.getPanelConfig() });
  });

  app.put('/api/panel', requireAdmin, async (req, res) => {
    const body = req.body || {};

    if (body.banner_url !== undefined) {
      const check = validateHttpUrl(body.banner_url, true);
      if (!check.ok) return res.status(400).json({ ok: false, error: `Banner URL: ${check.error}` });
      body.banner_url = check.value;
    }

    if (body.thumbnail_url !== undefined) {
      const check = validateHttpUrl(body.thumbnail_url, true);
      if (!check.ok) {
        return res.status(400).json({ ok: false, error: `Thumbnail URL: ${check.error}` });
      }
      body.thumbnail_url = check.value;
    }

    if (body.accent_color !== undefined) {
      body.accent_color = normalizeHexColor(body.accent_color, '');
    }

    const updated = db.updatePanelConfig(body);
    if (hubRef) hubRef.broadcastPanelUpdated(updated);

    let discordResult = { ok: true, skipped: true };
    if (body.publish !== false && botRef && botRef.isReady() && updated.channel_id) {
      discordResult = await botRef.deployOrUpdatePanel(updated.channel_id, Boolean(body.forceNew));
    }

    return res.json({
      ok: true,
      panel: db.getPanelConfig(),
      discordResult,
    });
  });

  app.post('/api/panel/deploy', requireAdmin, async (req, res) => {
    const channelId = String(req.body?.channel_id || '').trim();
    const forceNew = Boolean(req.body?.forceNew);

    if (channelId) {
      db.updatePanelConfig({ channel_id: channelId });
    }

    if (!botRef) {
      return res.status(503).json({ ok: false, error: 'Discord Bot chưa khởi tạo.' });
    }

    const result = await botRef.deployOrUpdatePanel(channelId, forceNew);
    return res.status(result.ok ? 200 : 400).json({
      ...result,
      panel: db.getPanelConfig(),
    });
  });

  app.get('/api/discord/meta', requireAdmin, async (_req, res) => {
    if (!botRef || !botRef.isReady()) {
      return res.json({
        ok: true,
        bot: { ready: false, tag: '', id: '', guildCount: 0 },
        emojis: [],
        channels: [],
      });
    }

    const [emojis, channels] = await Promise.all([
      botRef.listGuildEmojis(),
      botRef.listGuildTextChannels(),
    ]);

    return res.json({
      ok: true,
      bot: botRef.getBotInfo(),
      emojis,
      channels,
    });
  });

  // ==================== STATIC WEB ADMIN UI ====================

  const publicDir = path.join(__dirname, 'public');
  app.use(express.static(publicDir, { extensions: ['html'] }));

  app.get('*', (_req, res) => {
    res.sendFile(path.join(publicDir, 'index.html'));
  });

  return {
    app,
    server,
    io,
    attachServices({ hub, bot }) {
      hubRef = hub;
      botRef = bot;
    },
    listen() {
      return new Promise((resolve) => {
        server.listen(config.port, config.host, () => {
          resolve(server.address());
        });
      });
    },
    close() {
      return new Promise((resolve) => {
        io.close(() => {
          server.close(() => resolve());
        });
      });
    },
  };
}

module.exports = { createWebServer };
