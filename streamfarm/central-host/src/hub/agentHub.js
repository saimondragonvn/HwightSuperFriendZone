'use strict';

const {
  redactSecrets,
  timingSafeEqualStr,
  computeAdminSessionToken,
  computeDaysUntilExpiry,
} = require('../utils/security');
const { generateQrSvg } = require('../utils/qrSvg');

const MAX_BUFFERED_LINES_PER_VPS = 180;

function parseCookiesFromHeader(cookieHeader) {
  const out = {};
  if (!cookieHeader || typeof cookieHeader !== 'string') return out;
  for (const part of cookieHeader.split(';')) {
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

class AgentHub {
  constructor({ io, db, config }) {
    this.io = io;
    this.db = db;
    this.config = config;

    // Map<vpsTag, Socket> — mỗi VPS chỉ giữ đúng 1 kết nối active cô lập
    this.agentSockets = new Map();
    // Map<vpsTag, number> — mốc thời gian (ms) VPS Agent kết nối online gần nhất
    this.agentConnectedAt = new Map();
    // Map<vpsTag, Array<{ ts, level, line, isError, isTokenDie }>>
    this.logBuffers = new Map();
    // Set<qrSessionId> đảm bảo chỉ ghi incident QR_LOGIN_OK đúng 1 lần duy nhất
    this.completedQrSessions = new Set();
    this.onTokenDieHandler = null;
    this.onNodeStatusHandler = null;

    this.agentsNs = this.io.of('/agents');
    this.adminNs = this.io.of('/admin');

    this._setupAgentNamespace();
    this._setupAdminNamespace();
  }

  setTokenDieHandler(handler) {
    this.onTokenDieHandler = handler;
  }

  setNodeStatusHandler(handler) {
    this.onNodeStatusHandler = handler;
  }

  isAgentOnline(vpsTag) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const sock = this.agentSockets.get(tag);
    return Boolean(sock && sock.connected);
  }

  getAgentConnectedAt(vpsTag) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    if (!this.isAgentOnline(tag)) return 0;
    return this.agentConnectedAt.get(tag) || 0;
  }

  getOnlineTags() {
    const tags = [];
    for (const [tag, sock] of this.agentSockets.entries()) {
      if (sock && sock.connected) tags.push(tag);
    }
    return tags;
  }

  getBufferedLogs(vpsTag, limit = 80) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const arr = this.logBuffers.get(tag) || [];
    const capped = Math.max(1, Math.min(MAX_BUFFERED_LINES_PER_VPS, Number(limit) || 80));
    return arr.slice(-capped);
  }

  _pushBufferedLog(vpsTag, entry) {
    let arr = this.logBuffers.get(vpsTag);
    if (!arr) {
      arr = [];
      this.logBuffers.set(vpsTag, arr);
    }
    arr.push(entry);
    if (arr.length > MAX_BUFFERED_LINES_PER_VPS) {
      arr.splice(0, arr.length - MAX_BUFFERED_LINES_PER_VPS);
    }
  }

  sanitizeNodeForAdmin(node) {
    if (!node) return null;
    return {
      id: node.id,
      vps_tag: node.vps_tag,
      customer_discord_id: node.customer_discord_id,
      customer_username: node.customer_username,
      vps_panel_link: node.vps_panel_link,
      vps_renew_link: node.vps_renew_link || '',
      expires_at: node.expires_at || '',
      days_left: computeDaysUntilExpiry(node.expires_at),
      renew_reminder_sent_for: node.renew_reminder_sent_for || '',
      stream_enabled: Boolean(node.stream_enabled ?? 1),
      stream_guild_id: node.stream_guild_id || '',
      stream_voice_channel_id: node.stream_voice_channel_id || '',
      stream_image_url: node.stream_image_url || '',
      stream_game_name: node.stream_game_name || '',
      notes: node.notes,
      status: node.status,
      connected: this.isAgentOnline(node.vps_tag),
      last_error: node.last_error,
      last_error_at: node.last_error_at,
      last_seen_at: node.last_seen_at,
      account_tag: node.account_tag,
      external_ip: node.external_ip || '',
      cpu_percent: node.cpu_percent,
      ram_used_mb: node.ram_used_mb,
      ram_total_mb: node.ram_total_mb,
      agent_ram_mb: node.agent_ram_mb,
      uptime_sec: node.uptime_sec,
      tool_pid: node.tool_pid,
      token_die_notified: Boolean(node.token_die_notified),
      dm_failed_reason: node.dm_failed_reason,
      created_at: node.created_at,
      updated_at: node.updated_at,
    };
  }

  broadcastNodeUpdate(vpsTag) {
    const node = this.db.getVpsByTag(vpsTag);
    if (!node) return;
    this.adminNs.emit('vps:update', this.sanitizeNodeForAdmin(node));
    this.adminNs.emit('stats:update', this.db.getSummaryStats());
  }

  broadcastNodeDeleted(vpsTag) {
    this.logBuffers.delete(vpsTag);
    this.adminNs.emit('vps:deleted', { vps_tag: vpsTag });
    this.adminNs.emit('stats:update', this.db.getSummaryStats());
  }

  broadcastIncident(incident) {
    if (!incident) return;
    this.adminNs.emit('incident:new', incident);
  }

  broadcastPanelUpdated(panelConfig) {
    this.adminNs.emit('panel:updated', panelConfig);
  }

  broadcastSshLog(vpsTag, line) {
    this.adminNs.emit('ssh:log', {
      vps_tag: String(vpsTag || '').trim().toUpperCase(),
      ts: new Date().toISOString(),
      line: redactSecrets(String(line || '')),
    });
  }

  disconnectAgent(vpsTag, reason = 'Disconnected by administrator') {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const sock = this.agentSockets.get(tag);
    if (sock) {
      try {
        sock.emit('agent:force_disconnect', { reason });
        sock.disconnect(true);
      } catch {
        // ignore
      }
      this.agentSockets.delete(tag);
      this.agentConnectedAt.delete(tag);
    }
  }

  _setupAgentNamespace() {
    this.agentsNs.use((socket, next) => {
      const auth = socket.handshake.auth || {};
      const rawTag = String(auth.vpsTag || '').trim().toUpperCase();
      const secret = String(auth.agentSecret || '').trim();

      if (!rawTag || !secret) {
        return next(new Error('AUTH_MISSING_CREDENTIALS'));
      }

      const node = this.db.getVpsByTag(rawTag);
      if (!node) {
        return next(new Error('AUTH_UNKNOWN_VPS_TAG'));
      }

      if (!timingSafeEqualStr(node.agent_secret, secret)) {
        return next(new Error('AUTH_INVALID_SECRET'));
      }

      socket.data.vpsTag = node.vps_tag;
      return next();
    });

    this.agentsNs.on('connection', (socket) => {
      const vpsTag = socket.data.vpsTag;
      const previous = this.agentSockets.get(vpsTag);
      if (previous && previous.id !== socket.id) {
        try {
          previous.disconnect(true);
        } catch {
          // ignore
        }
      }

      this.agentSockets.set(vpsTag, socket);
      this.agentConnectedAt.set(vpsTag, Date.now());
      const node = this.db.getVpsByTag(vpsTag);
      console.log(`[AgentHub] VPS Agent kết nối: ${vpsTag} (socket=${socket.id})`);

      const initialStatus = node && node.status === 'TOKEN_DIE' ? 'TOKEN_DIE' : 'RUNNING';
      this.db.updateAgentTelemetry(vpsTag, { status: initialStatus });
      const connectIncident = this.db.addIncident({
        vps_tag: vpsTag,
        customer_discord_id: node ? node.customer_discord_id : '',
        level: 'INFO',
        category: 'AGENT_ONLINE',
        message: `VPS Agent ${vpsTag} đã kết nối về Host Trung Tâm.`,
      });
      this.broadcastIncident(connectIncident);
      this.broadcastNodeUpdate(vpsTag);

      socket.on('agent:telemetry', (payload) => {
        if (!payload || typeof payload !== 'object') return;
        const currentNode = this.db.getVpsByTag(vpsTag);
        if (!currentNode) {
          socket.disconnect(true);
          return;
        }

        const prevStatus = currentNode.status;
        const nextStatus = this._normalizeAgentStatus(payload.status);
        const updated = this.db.updateAgentTelemetry(vpsTag, {
          status: nextStatus,
          lastError: payload.lastError,
          accountTag: payload.accountTag,
          externalIp: payload.externalIp,
          cpuPercent: payload.cpuPercent,
          ramUsedMb: payload.ramUsedMb,
          ramTotalMb: payload.ramTotalMb,
          agentRamMb: payload.agentRamMb,
          uptimeSec: payload.uptimeSec,
          toolPid: payload.toolPid ?? null,
        });

        this.broadcastNodeUpdate(vpsTag);

        if (nextStatus === 'TOKEN_DIE' && updated && !updated.token_die_notified) {
          this._handleTokenDie(updated, payload.lastError || 'Phát hiện dấu hiệu Token Die từ telemetry');
        } else if (prevStatus !== nextStatus && this.onNodeStatusHandler) {
          this.onNodeStatusHandler(updated, prevStatus, nextStatus);
        }
      });

      socket.on('agent:status', (payload) => {
        if (!payload || typeof payload !== 'object') return;
        const currentNode = this.db.getVpsByTag(vpsTag);
        if (!currentNode) return;

        const prevStatus = currentNode.status;
        const nextStatus = this._normalizeAgentStatus(payload.status);
        const safeReason = redactSecrets(String(payload.reason || '')).slice(0, 500);

        const updated = this.db.setVpsStatus(
          vpsTag,
          nextStatus,
          safeReason || (nextStatus === 'RUNNING' ? '' : null)
        );

        if (nextStatus === 'TOKEN_DIE' || nextStatus === 'ERROR') {
          const inc = this.db.addIncident({
            vps_tag: vpsTag,
            customer_discord_id: currentNode.customer_discord_id,
            level: nextStatus === 'TOKEN_DIE' ? 'CRITICAL' : 'ERROR',
            category: nextStatus,
            message: safeReason || `Trạng thái chuyển sang ${nextStatus}`,
          });
          this.broadcastIncident(inc);
        } else if (nextStatus === 'RUNNING' && prevStatus !== 'RUNNING') {
          const inc = this.db.addIncident({
            vps_tag: vpsTag,
            customer_discord_id: currentNode.customer_discord_id,
            level: 'INFO',
            category: 'RECOVERED',
            message: safeReason || `Tool StreamFarming trên ${vpsTag} đã hoạt động trở lại.`,
          });
          this.broadcastIncident(inc);
        }

        this.broadcastNodeUpdate(vpsTag);

        if (nextStatus === 'TOKEN_DIE' && updated && !updated.token_die_notified) {
          this._handleTokenDie(updated, safeReason || 'Token không hợp lệ / đã hết hạn (401/4004)');
        }
      });

      socket.on('agent:log', (payload) => {
        if (!payload || typeof payload !== 'object') return;
        const cleanLine = redactSecrets(String(payload.line || '')).slice(0, 1200);
        if (!cleanLine) return;

        const entry = {
          vps_tag: vpsTag,
          ts: payload.ts || new Date().toISOString(),
          level: String(payload.level || 'INFO').toUpperCase(),
          line: cleanLine,
          isError: Boolean(payload.isError),
          isTokenDie: Boolean(payload.isTokenDie),
        };

        this._pushBufferedLog(vpsTag, entry);
        this.adminNs.emit('log:line', entry);

        if (entry.isTokenDie) {
          const currentNode = this.db.getVpsByTag(vpsTag);
          if (currentNode) {
            const updated = this.db.setVpsStatus(vpsTag, 'TOKEN_DIE', cleanLine);
            this.broadcastNodeUpdate(vpsTag);
            if (updated && !updated.token_die_notified) {
              this._handleTokenDie(updated, cleanLine);
            }
          }
        }
      });

      socket.on('disconnect', (reason) => {
        if (this.agentSockets.get(vpsTag) === socket) {
          this.agentSockets.delete(vpsTag);
          this.agentConnectedAt.delete(vpsTag);
          const currentNode = this.db.getVpsByTag(vpsTag);
          if (currentNode) {
            this.db.setVpsStatus(
              vpsTag,
              'OFFLINE',
              `VPS Agent ngắt kết nối (${String(reason || 'transport close')})`
            );
            const inc = this.db.addIncident({
              vps_tag: vpsTag,
              customer_discord_id: currentNode.customer_discord_id,
              level: 'WARN',
              category: 'AGENT_OFFLINE',
              message: `VPS Agent ${vpsTag} bị mất kết nối (${reason}).`,
            });
            this.broadcastIncident(inc);
            this.broadcastNodeUpdate(vpsTag);
          }
          console.warn(`[AgentHub] VPS Agent ngắt kết nối: ${vpsTag} (${reason})`);
        }
      });
    });
  }

  _setupAdminNamespace() {
    const expectedSession = computeAdminSessionToken(this.config.adminKey);

    this.adminNs.use((socket, next) => {
      const authKey = String(socket.handshake.auth?.adminKey || '').trim();
      if (authKey && timingSafeEqualStr(authKey, this.config.adminKey)) {
        return next();
      }

      const cookies = parseCookiesFromHeader(socket.handshake.headers?.cookie);
      const sessionCookie = String(cookies.sf_admin_session || '').trim();
      if (sessionCookie && timingSafeEqualStr(sessionCookie, expectedSession)) {
        return next();
      }

      return next(new Error('UNAUTHORIZED_ADMIN'));
    });

    this.adminNs.on('connection', (socket) => {
      socket.emit('snapshot', {
        nodes: this.db.listVpsNodes().map((n) => this.sanitizeNodeForAdmin(n)),
        stats: this.db.getSummaryStats(),
        incidents: this.db.listIncidents({ limit: 60 }),
      });

      socket.on('admin:request_log_buffer', ({ vpsTag } = {}, cb) => {
        const tag = String(vpsTag || '').trim().toUpperCase();
        const lines = this.getBufferedLogs(tag, 120);
        if (typeof cb === 'function') {
          cb({ ok: true, vps_tag: tag, lines });
        }
      });
    });
  }

  _normalizeAgentStatus(raw) {
    const s = String(raw || '').trim().toUpperCase();
    if (['RUNNING', 'TOKEN_DIE', 'ERROR', 'STOPPED', 'OFFLINE'].includes(s)) {
      return s;
    }
    return 'RUNNING';
  }

  _handleTokenDie(node, reason) {
    if (!node || !this.onTokenDieHandler) return;
    Promise.resolve(this.onTokenDieHandler(node, redactSecrets(reason))).catch((err) => {
      console.error(`[AgentHub] Lỗi xử lý sự kiện TOKEN_DIE cho ${node.vps_tag}:`, err.message);
    });
  }

  sendRpc(vpsTag, eventName, payload = {}, timeoutMs = this.config.agentRpcTimeoutMs) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const sock = this.agentSockets.get(tag);
    if (!sock || !sock.connected) {
      return Promise.resolve({
        ok: false,
        offline: true,
        error: `VPS [${tag}] hiện đang mất kết nối (OFFLINE), vui lòng liên hệ Admin.`,
      });
    }

    return new Promise((resolve) => {
      let settled = false;
      const timer = setTimeout(() => {
        if (settled) return;
        settled = true;
        resolve({
          ok: false,
          timeout: true,
          error: `VPS [${tag}] không phản hồi trong ${Math.round(timeoutMs / 1000)} giây.`,
        });
      }, timeoutMs);

      sock.emit(eventName, payload, (response) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        if (!response || typeof response !== 'object') {
          resolve({ ok: false, error: 'Phản hồi từ VPS Agent không hợp lệ.' });
          return;
        }
        resolve(response);
      });
    });
  }

  async startQrLoginOnVps(vpsTag, { accountRole = 'MAIN', actor = 'customer:portal' } = {}) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const node = this.db.getVpsByTag(tag);
    if (!node) {
      return { ok: false, state: 'NOT_FOUND', error: `Không tìm thấy cấu hình VPS [${tag}].` };
    }
    const role = String(accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
    const res = await this.sendRpc(
      tag,
      'cmd:qr_start',
      { accountRole: role },
      Math.max(this.config.agentRpcTimeoutMs, 20000)
    );
    if (!res.ok || !res.qrUrl) {
      return {
        ok: false,
        offline: Boolean(res.offline),
        state: String(res.state || (res.offline ? 'OFFLINE' : 'FAILED')),
        error: redactSecrets(res.error || 'Không thể tạo mã QR Discord trên VPS lúc này.'),
      };
    }

    let qrSvg = '';
    try {
      qrSvg = await generateQrSvg(res.qrUrl);
    } catch (err) {
      return { ok: false, state: 'FAILED', error: `Không thể dựng ảnh QR cục bộ (${err.message}).` };
    }

    const inc = this.db.addIncident({
      vps_tag: tag,
      customer_discord_id: node.customer_discord_id,
      level: 'INFO',
      category: 'QR_SESSION_STARTED',
      message: `Đã tạo phiên quét QR Discord (${role}) trên ${tag} (${actor}).`,
    });
    this.broadcastIncident(inc);

    return {
      ok: true,
      qrSessionId: res.qrSessionId,
      accountRole: role,
      state: res.state || 'WAITING_SCAN',
      qrSvg,
      expiresAt: res.expiresAt,
      proxyUsed: Boolean(res.proxyUsed),
      message: redactSecrets(
        res.message || 'Mở App Discord trên điện thoại → Cài đặt → Quét mã QR bên dưới.'
      ),
    };
  }

  async getQrLoginStatusOnVps(vpsTag, { qrSessionId, actor = 'customer:portal' } = {}) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const node = this.db.getVpsByTag(tag);
    if (!node) {
      return { ok: false, state: 'NOT_FOUND', error: `Không tìm thấy cấu hình VPS [${tag}].` };
    }
    const sid = String(qrSessionId || '').trim();
    if (!sid) {
      return { ok: false, state: 'EXPIRED', error: 'Thiếu mã phiên QR.' };
    }

    const res = await this.sendRpc(tag, 'cmd:qr_status', { qrSessionId: sid }, 10000);
    if (res.offline) {
      return {
        ok: false,
        offline: true,
        state: 'OFFLINE',
        error: redactSecrets(res.error || 'VPS đang mất kết nối.'),
      };
    }

    const state = String(res.state || 'EXPIRED');
    const role = String(res.accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';

    if (state === 'SUCCESS' && !this.completedQrSessions.has(sid)) {
      this.completedQrSessions.add(sid);
      if (this.completedQrSessions.size > 300) {
        const first = this.completedQrSessions.values().next().value;
        if (first) this.completedQrSessions.delete(first);
      }
      this.db.resetTokenDieNotified(tag);
      this.db.updateAgentTelemetry(tag, {
        status: 'RUNNING',
        lastError: '',
        accountTag: role === 'MAIN' ? res.accountTag || node.account_tag : node.account_tag,
      });
      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'QR_LOGIN_OK',
        message: `Đã đăng nhập ${role} thành công bằng quét mã QR Discord trên ${tag} (${actor}).`,
      });
      this.broadcastIncident(inc);
      this.broadcastNodeUpdate(tag);
    }

    return {
      ok: res.ok !== false && !['FAILED', 'CAPTCHA_REQUIRED', 'RATE_LIMITED'].includes(state),
      qrSessionId: sid,
      accountRole: role,
      state,
      user: res.user || null,
      expiresAt: res.expiresAt || 0,
      accountTag: res.accountTag || '',
      message: res.message ? redactSecrets(res.message) : '',
      error: res.error ? redactSecrets(res.error) : '',
    };
  }

  async cancelQrLoginOnVps(vpsTag, { qrSessionId } = {}) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const sid = String(qrSessionId || '').trim();
    if (!sid) return { ok: true, state: 'CANCELLED' };
    await this.sendRpc(tag, 'cmd:qr_cancel', { qrSessionId: sid }, 6000);
    return { ok: true, state: 'CANCELLED' };
  }

  async loginWithEmailOnVps(vpsTag, { login, password, accountRole = 'MAIN', actor = 'customer:portal' }) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const node = this.db.getVpsByTag(tag);
    if (!node) {
      return { ok: false, state: 'NOT_FOUND', error: `Không tìm thấy cấu hình VPS [${tag}].` };
    }

    const role = String(accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
    // TUYỆT ĐỐI không ghi log email/mật khẩu hoặc token trả về ở bất kỳ nơi nào
    const res = await this.sendRpc(
      tag,
      'cmd:email_login',
      {
        login,
        password,
        accountRole: role,
      },
      Math.max(this.config.agentRpcTimeoutMs, 25000)
    );

    if (res.ok) {
      this.db.resetTokenDieNotified(tag);
      this.db.updateAgentTelemetry(tag, {
        status: res.status || 'RUNNING',
        lastError: '',
        accountTag: role === 'MAIN' ? res.accountTag || node.account_tag : node.account_tag,
      });

      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'EMAIL_LOGIN_OK',
        message: `Đã đăng nhập ${role} trực tiếp qua Web Mail/Pass trên ${tag} (bởi ${actor}, không lưu mật khẩu).`,
      });
      this.broadcastIncident(inc);
      this.broadcastNodeUpdate(tag);
      return {
        ok: true,
        state: 'OK',
        status: res.status || 'RUNNING',
        accountRole: role,
        accountTag: res.accountTag || '',
        message: redactSecrets(
          res.message || `Đã đăng nhập ${role} qua IP VPS và khởi động lại StreamFarming.`
        ),
      };
    }

    const safeErr = redactSecrets(res.error || 'Đăng nhập bằng Email/Mật khẩu thất bại.');
    const state = String(res.state || (res.offline ? 'OFFLINE' : 'AUTH_FAILED'));

    if (state !== 'MFA_REQUIRED') {
      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node.customer_discord_id,
        level: state === 'RATE_LIMITED' || state === 'CAPTCHA_REQUIRED' || state === 'EMAIL_VERIFY_REQUIRED' ? 'WARN' : 'ERROR',
        category: state === 'CAPTCHA_REQUIRED' ? 'AUTH_CAPTCHA' : 'EMAIL_LOGIN_FAILED',
        message: `Đăng nhập Web Mail/Pass (${role}) trên ${tag} chưa hoàn tất (${state}): ${safeErr}`,
      });
      this.broadcastIncident(inc);
    }

    return {
      ok: false,
      offline: Boolean(res.offline),
      state,
      mfaSessionId: state === 'MFA_REQUIRED' ? res.mfaSessionId : undefined,
      accountRole: role,
      methods: state === 'MFA_REQUIRED' ? res.methods : undefined,
      expiresInSec: state === 'MFA_REQUIRED' ? res.expiresInSec : undefined,
      retryAfterSec: res.retryAfterSec,
      message: res.message ? redactSecrets(res.message) : undefined,
      error: res.error ? safeErr : undefined,
    };
  }

  async submitMfaOnVps(vpsTag, { mfaSessionId, method = 'totp', code = '', actor = 'customer:portal' }) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const node = this.db.getVpsByTag(tag);
    if (!node) {
      return { ok: false, state: 'NOT_FOUND', error: `Không tìm thấy cấu hình VPS [${tag}].` };
    }

    const res = await this.sendRpc(
      tag,
      'cmd:email_login_mfa',
      {
        mfaSessionId,
        method,
        code,
      },
      Math.max(this.config.agentRpcTimeoutMs, 25000)
    );

    if (res.ok) {
      const role = String(res.accountRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
      this.db.resetTokenDieNotified(tag);
      this.db.updateAgentTelemetry(tag, {
        status: res.status || 'RUNNING',
        lastError: '',
        accountTag: role === 'MAIN' ? res.accountTag || node.account_tag : node.account_tag,
      });

      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'EMAIL_LOGIN_OK',
        message: `Đã hoàn tất 2FA và đăng nhập ${role} trực tiếp trên ${tag} (bởi ${actor}, không lưu mật khẩu).`,
      });
      this.broadcastIncident(inc);
      this.broadcastNodeUpdate(tag);
      return {
        ok: true,
        state: 'OK',
        status: res.status || 'RUNNING',
        accountRole: role,
        accountTag: res.accountTag || '',
        message: redactSecrets(res.message || 'Xác minh 2FA thành công và đã khởi động lại tool!'),
      };
    }

    return {
      ok: false,
      offline: Boolean(res.offline),
      state: String(res.state || (res.offline ? 'OFFLINE' : 'MFA_FAILED')),
      mfaSessionId: res.mfaSessionId,
      remainingAttempts: res.remainingAttempts,
      retryAfterSec: res.retryAfterSec,
      message: res.message ? redactSecrets(res.message) : undefined,
      error: res.error ? redactSecrets(res.error) : undefined,
    };
  }

  async updateTokenOnVps(vpsTag, { mainToken, altToken = '', actor = 'customer' }) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const node = this.db.getVpsByTag(tag);
    if (!node) {
      return { ok: false, error: `Không tìm thấy cấu hình VPS [${tag}].` };
    }

    // TUYỆT ĐỐI không ghi log raw token ở bất kỳ nơi nào
    const res = await this.sendRpc(
      tag,
      'cmd:update_token',
      {
        mainToken,
        altToken: altToken || '',
      },
      Math.max(this.config.agentRpcTimeoutMs, 20000)
    );

    if (res.ok) {
      this.db.resetTokenDieNotified(tag);
      this.db.updateAgentTelemetry(tag, {
        status: res.status || 'RUNNING',
        lastError: '',
        accountTag: res.accountTag || node.account_tag,
      });

      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'TOKEN_UPDATED',
        message: `Đã cập nhật Token mới và khởi động lại StreamFarming trên ${tag} (bởi ${actor}).`,
      });
      this.broadcastIncident(inc);
      this.broadcastNodeUpdate(tag);
      return {
        ok: true,
        status: res.status || 'RUNNING',
        message: redactSecrets(res.message || 'Đã cập nhật Token mới và khởi động lại thành công.'),
        accountTag: res.accountTag || '',
      };
    }

    const safeErr = redactSecrets(res.error || 'Cập nhật Token thất bại.');
    if (res.status === 'TOKEN_DIE') {
      this.db.setVpsStatus(tag, 'TOKEN_DIE', safeErr);
      this.broadcastNodeUpdate(tag);
    }

    const inc = this.db.addIncident({
      vps_tag: tag,
      customer_discord_id: node.customer_discord_id,
      level: 'ERROR',
      category: 'TOKEN_UPDATE_FAILED',
      message: `Đổi Token trên ${tag} thất bại (${actor}): ${safeErr}`,
    });
    this.broadcastIncident(inc);
    return {
      ok: false,
      offline: Boolean(res.offline),
      error: safeErr,
    };
  }

  async fetchLogsFromVps(vpsTag, lines = 35) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const cappedLines = Math.max(10, Math.min(40, Number(lines) || 35));
    const res = await this.sendRpc(tag, 'cmd:get_logs', { lines: cappedLines });

    if (!res.ok) {
      return {
        ok: false,
        offline: Boolean(res.offline),
        error: redactSecrets(res.error || 'Không thể lấy log từ VPS.'),
      };
    }

    const safeLines = Array.isArray(res.lines)
      ? res.lines.slice(-cappedLines).map((l) => redactSecrets(String(l)))
      : [];

    return {
      ok: true,
      status: this._normalizeAgentStatus(res.status),
      lines: safeLines,
      telemetry: res.telemetry || null,
    };
  }

  async controlVpsProcess(vpsTag, action, actor = 'customer') {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const allowed = ['start', 'stop', 'restart'];
    if (!allowed.includes(action)) {
      return { ok: false, error: 'Hành động điều khiển không hợp lệ.' };
    }

    const node = this.db.getVpsByTag(tag);
    const res = await this.sendRpc(tag, 'cmd:control', { action });
    if (res.ok) {
      if (action === 'restart' || action === 'start') {
        this.db.resetTokenDieNotified(tag);
      }
      this.db.updateAgentTelemetry(tag, {
        status: res.status || (action === 'stop' ? 'STOPPED' : 'RUNNING'),
      });
      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node ? node.customer_discord_id : '',
        level: 'INFO',
        category: `PROCESS_${action.toUpperCase()}`,
        message: `Đã thực hiện lệnh ${action.toUpperCase()} trên ${tag} (bởi ${actor}).`,
      });
      this.broadcastIncident(inc);
      this.broadcastNodeUpdate(tag);
      return {
        ok: true,
        status: res.status || (action === 'stop' ? 'STOPPED' : 'RUNNING'),
        message: redactSecrets(res.message || `Đã ${action} tool thành công.`),
      };
    }

    return {
      ok: false,
      offline: Boolean(res.offline),
      error: redactSecrets(res.error || `Không thể ${action} tool trên VPS.`),
    };
  }

  async updateStreamConfigOnVps(
    vpsTag,
    {
      streamEnabled,
      guildId,
      voiceChannelId,
      imageUrl = '',
      imageBase64 = '',
      gameName = '',
      restart = true,
      actor = 'admin:web',
    }
  ) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const node = this.db.getVpsByTag(tag);
    if (!node) {
      return { ok: false, error: `Không tìm thấy cấu hình VPS [${tag}].` };
    }

    // Luôn lưu hồ sơ cấu hình Stream vào SQLite trước
    this.db.updateVpsStreamConfig(tag, {
      stream_enabled: streamEnabled,
      stream_guild_id: guildId,
      stream_voice_channel_id: voiceChannelId,
      stream_image_url: imageUrl || (imageBase64 ? 'uploaded:custom_stream' : node.stream_image_url),
      stream_game_name: gameName,
    });
    this.broadcastNodeUpdate(tag);

    if (!this.isAgentOnline(tag)) {
      return {
        ok: false,
        savedToDb: true,
        offline: true,
        error: `Đã lưu cấu hình vào hồ sơ [${tag}], nhưng VPS hiện đang OFFLINE nên chưa thể đẩy xuống máy khách.`,
      };
    }

    const res = await this.sendRpc(
      tag,
      'cmd:update_stream_config',
      {
        streamEnabled,
        guildId,
        voiceChannelId,
        imageUrl,
        imageBase64,
        gameName,
        restart,
      },
      Math.max(this.config.agentRpcTimeoutMs, 25000)
    );

    if (res.ok) {
      if (res.savedImageRelPath && !imageUrl) {
        this.db.updateVpsStreamConfig(tag, { stream_image_url: res.savedImageRelPath });
      }
      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'STREAM_CONFIG_UPDATED',
        message: `[${tag}] ${redactSecrets(res.message || 'Đã cập nhật ảnh / phòng / server treo Stream')} (bởi ${actor}).`,
      });
      this.broadcastIncident(inc);
      this.broadcastNodeUpdate(tag);
      return {
        ok: true,
        status: res.status || 'RUNNING',
        savedImageRelPath: res.savedImageRelPath || '',
        message: redactSecrets(res.message || 'Đã cập nhật cấu hình treo Stream thành công.'),
      };
    }

    const safeErr = redactSecrets(res.error || 'Đẩy cấu hình Stream xuống VPS thất bại.');
    return {
      ok: false,
      savedToDb: true,
      offline: Boolean(res.offline),
      error: safeErr,
    };
  }

  async rotateIpOnVps(
    vpsTag,
    { ispChoice = '', customCommand = '', dryRun = false, actor = 'admin:web' } = {}
  ) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const node = this.db.getVpsByTag(tag);
    if (!node) {
      return { ok: false, error: `Không tìm thấy VPS [${tag}].` };
    }

    const res = await this.sendRpc(
      tag,
      'cmd:rotate_ip',
      { ispChoice, customCommand, dryRun },
      90000
    );

    if (res.ok && !dryRun) {
      if (res.newIp && res.newIp !== 'N/A') {
        this.db.updateAgentTelemetry(tag, { externalIp: res.newIp, status: res.status || 'RUNNING' });
      }
      const inc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'IP_ROTATED',
        message: `[${tag}] ${redactSecrets(res.message || 'Đã chạy xoay IP (changeip)')} (${actor}).`,
      });
      this.broadcastIncident(inc);
      this.broadcastNodeUpdate(tag);
    }

    return {
      ...res,
      output: redactSecrets(res.output || ''),
      message: res.message ? redactSecrets(res.message) : undefined,
      error: res.error ? redactSecrets(res.error) : undefined,
    };
  }
}

module.exports = { AgentHub };
