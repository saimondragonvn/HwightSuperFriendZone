'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { createRequire } = require('module');
const { resolveToolFile } = require('./tokenUpdater');
const {
  readEnvValueFromFile,
  loadProxyAgentFromToolDir,
  loadFingerprintHeaders,
  httpPostJson,
} = require('./discordAuth');

const DEFAULT_WS_URL = 'wss://remote-auth-gateway.discord.gg/?v=2';
const DEFAULT_API_BASE = 'https://discord.com';
const SESSION_RETENTION_MS = 2 * 60 * 1000;
const DEFAULT_TIMEOUT_MS = 120 * 1000;

function resolveWsConstructor(toolDir) {
  try {
    return require('ws');
  } catch {
    const pkgPath = path.join(toolDir || process.cwd(), 'package.json');
    if (fs.existsSync(pkgPath)) {
      const localReq = createRequire(pkgPath);
      return localReq('ws');
    }
    throw new Error('Không tìm thấy thư viện ws để mở kết nối Discord Remote Auth.');
  }
}

function decryptOaepSha256(privateKeyObj, b64Ciphertext) {
  return crypto.privateDecrypt(
    {
      key: privateKeyObj,
      padding: crypto.constants.RSA_PKCS1_OAEP_PADDING,
      oaepHash: 'sha256',
    },
    Buffer.from(String(b64Ciphertext || ''), 'base64')
  );
}

class DiscordRemoteAuthManager {
  constructor(config = {}, { onTokenReceived } = {}) {
    this.config = config;
    this.onTokenReceived = typeof onTokenReceived === 'function' ? onTokenReceived : null;
    this.wsUrl = String(config.remoteAuthWsUrl || DEFAULT_WS_URL).trim();
    this.apiBaseUrl = String(config.discordAuthBaseUrl || DEFAULT_API_BASE)
      .trim()
      .replace(/\/+$/, '');
    this.timeoutMs = Math.max(5000, Number(config.remoteAuthTimeoutMs ?? DEFAULT_TIMEOUT_MS));
    this.WebSocketImpl = config.WebSocketImpl || null;
    // Map<qrSessionId, session>
    this.sessions = new Map();
  }

  _normalizeRole(rawRole) {
    return String(rawRole || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
  }

  _resolveProxyAgent(role) {
    const envPath = resolveToolFile(this.config.toolDir || process.cwd(), this.config.tokenEnvFile || '.env');
    const proxyKey = role === 'ALT' ? 'ALT_PROXY_URL' : 'MAIN_PROXY_URL';
    const rawProxy = readEnvValueFromFile(envPath, proxyKey);
    if (!rawProxy) return { agent: undefined, proxyUsed: false };
    return loadProxyAgentFromToolDir(this.config.toolDir || process.cwd(), rawProxy);
  }

  _cleanupSessionSockets(session) {
    if (!session) return;
    if (session.heartbeatTimer) {
      clearInterval(session.heartbeatTimer);
      session.heartbeatTimer = null;
    }
    if (session.expiryTimer) {
      clearTimeout(session.expiryTimer);
      session.expiryTimer = null;
    }
    if (session.ws) {
      try {
        session.ws.removeAllListeners();
        session.ws.close(1000, 'Done');
      } catch {
        // ignore
      }
      session.ws = null;
    }
    // Giải phóng private key khỏi tham chiếu phiên ngay khi kết thúc
    session.privateKeyObj = null;
  }

  _pruneSessions() {
    const now = Date.now();
    for (const [id, sess] of this.sessions.entries()) {
      const isTerminal = ['SUCCESS', 'CANCELLED', 'EXPIRED', 'FAILED', 'CAPTCHA_REQUIRED', 'RATE_LIMITED'].includes(
        sess.state
      );
      if (isTerminal && now - sess.updatedAt > SESSION_RETENTION_MS) {
        this._cleanupSessionSockets(sess);
        this.sessions.delete(id);
      } else if (!isTerminal && now > sess.expiresAt + 5000) {
        sess.state = 'EXPIRED';
        sess.error = 'Mã QR đã hết hạn (2 phút). Bấm "Tạo mã QR mới" để quét lại.';
        sess.updatedAt = now;
        this._cleanupSessionSockets(sess);
      }
    }
  }

  _serialize(sess) {
    if (!sess) return null;
    return {
      ok: sess.state !== 'FAILED' && sess.state !== 'CAPTCHA_REQUIRED' && sess.state !== 'RATE_LIMITED',
      qrSessionId: sess.id,
      accountRole: sess.accountRole,
      state: sess.state,
      qrUrl: sess.state === 'WAITING_SCAN' || sess.state === 'INIT' ? sess.qrUrl : '',
      user: sess.user || null,
      expiresAt: sess.expiresAt,
      accountTag: sess.accountTag || '',
      message: sess.message || '',
      error: sess.error || '',
      proxyUsed: Boolean(sess.proxyUsed),
    };
  }

  async startQrSession({ accountRole = 'MAIN', waitReadyMs = 10000 } = {}) {
    this._pruneSessions();
    const role = this._normalizeRole(accountRole);

    // Đảm bảo mỗi lúc chỉ giữ tối đa 1 kết nối QR active trên VPS 512MB RAM
    for (const [, existing] of this.sessions.entries()) {
      if (
        existing.accountRole === role &&
        ['INIT', 'WAITING_SCAN', 'SCANNED', 'CONFIRMING'].includes(existing.state)
      ) {
        existing.state = 'CANCELLED';
        existing.updatedAt = Date.now();
        this._cleanupSessionSockets(existing);
      }
    }

    let proxyInfo;
    try {
      proxyInfo = this._resolveProxyAgent(role);
    } catch (err) {
      return { ok: false, state: 'FAILED', error: err.message };
    }

    let WS;
    try {
      WS = this.WebSocketImpl || resolveWsConstructor(this.config.toolDir);
    } catch (err) {
      return { ok: false, state: 'FAILED', error: err.message };
    }

    const { publicKey, privateKey } = crypto.generateKeyPairSync('rsa', {
      modulusLength: 2048,
      publicKeyEncoding: { type: 'spki', format: 'der' },
      privateKeyEncoding: { type: 'pkcs8', format: 'der' },
    });
    const encodedPublicKey = publicKey.toString('base64');
    const privateKeyObj = crypto.createPrivateKey({ key: privateKey, format: 'der', type: 'pkcs8' });
    const headers = loadFingerprintHeaders(this.config);

    const qrSessionId = crypto.randomBytes(16).toString('hex');
    const now = Date.now();
    const session = {
      id: qrSessionId,
      accountRole: role,
      state: 'INIT',
      qrUrl: '',
      user: null,
      accountTag: '',
      message: 'Đang khởi tạo mã QR từ Discord...',
      error: '',
      expiresAt: now + this.timeoutMs,
      updatedAt: now,
      proxyUsed: proxyInfo.proxyUsed,
      privateKeyObj,
      ws: null,
      heartbeatTimer: null,
      expiryTimer: null,
      readyResolvers: [],
    };
    this.sessions.set(qrSessionId, session);

    const notifyReady = () => {
      const list = session.readyResolvers.splice(0, session.readyResolvers.length);
      for (const fn of list) fn();
    };

    const setTerminal = (state, { message = '', error = '', accountTag = '' } = {}) => {
      session.state = state;
      if (message) session.message = message;
      if (error) session.error = error;
      if (accountTag) session.accountTag = accountTag;
      session.updatedAt = Date.now();
      this._cleanupSessionSockets(session);
      notifyReady();
    };

    session.expiryTimer = setTimeout(() => {
      if (['INIT', 'WAITING_SCAN', 'SCANNED', 'CONFIRMING'].includes(session.state)) {
        setTerminal('EXPIRED', {
          error: 'Mã QR đã hết hạn (2 phút). Bấm "Tạo mã QR mới" để quét lại.',
        });
      }
    }, this.timeoutMs);

    const wsOptions = {
      headers: {
        Origin: 'https://discord.com',
        'User-Agent': headers['User-Agent'],
      },
      handshakeTimeout: 12000,
    };
    if (proxyInfo.agent) {
      wsOptions.agent = proxyInfo.agent;
    }

    let ws;
    try {
      ws = new WS(this.wsUrl, wsOptions);
      session.ws = ws;
    } catch (err) {
      setTerminal('FAILED', { error: `Không thể mở kết nối QR tới Discord (${err.message}).` });
      return this._serialize(session);
    }

    const sendWs = (obj) => {
      if (session.ws && session.ws.readyState === 1) {
        session.ws.send(JSON.stringify(obj));
      }
    };

    const handleTicketExchange = async (ticket) => {
      session.state = 'CONFIRMING';
      session.message = 'Đã xác nhận trên điện thoại — đang hoàn tất đăng nhập trên VPS...';
      session.updatedAt = Date.now();

      let res;
      try {
        res = await httpPostJson(
          `${this.apiBaseUrl}/api/v9/users/@me/remote-auth/login`,
          headers,
          { ticket },
          proxyInfo.agent,
          15000
        );
      } catch (err) {
        setTerminal('FAILED', {
          error: `Lỗi trao đổi vé đăng nhập QR với Discord (${err.message}).`,
        });
        return;
      }

      const data = res.data || {};
      if (Array.isArray(data.captcha_key) && data.captcha_key.length > 0) {
        setTerminal('CAPTCHA_REQUIRED', {
          error:
            'Discord yêu cầu xác minh người thật (CAPTCHA) trên IP VPS này. Hệ thống không tự vượt CAPTCHA — hãy thử xoay IP sạch hoặc dùng tab Dán Token thủ công.',
        });
        return;
      }

      if (res.statusCode === 429) {
        const retrySec = Math.max(60, Math.ceil(Number(data.retry_after || 60)));
        setTerminal('RATE_LIMITED', {
          error: `IP VPS đang bị Discord giới hạn tạm thời (HTTP 429). Vui lòng đợi ${retrySec}s hoặc xoay IP sạch.`,
        });
        return;
      }

      if (res.statusCode < 200 || res.statusCode >= 300 || !data.encrypted_token) {
        const msg = typeof data.message === 'string' ? data.message.slice(0, 120) : `HTTP ${res.statusCode}`;
        setTerminal('FAILED', { error: `Discord từ chối hoàn tất đăng nhập QR (${msg}).` });
        return;
      }

      let freshToken;
      try {
        if (!session.privateKeyObj) throw new Error('Khóa phiên đã bị hủy.');
        freshToken = decryptOaepSha256(session.privateKeyObj, data.encrypted_token).toString('utf8');
      } catch (err) {
        setTerminal('FAILED', { error: `Không thể giải mã Token từ Discord QR (${err.message}).` });
        return;
      }

      // Đóng WebSocket QR & xóa khóa RSA khỏi RAM ngay lập tức trước khi ghi token
      this._cleanupSessionSockets(session);

      if (!freshToken || freshToken.length < 30) {
        setTerminal('FAILED', { error: 'Token nhận từ Discord QR không hợp lệ.' });
        return;
      }

      if (this.onTokenReceived) {
        try {
          const applyRes = await this.onTokenReceived({
            role: session.accountRole,
            token: freshToken,
          });
          freshToken = '';
          if (applyRes && applyRes.ok) {
            setTerminal('SUCCESS', {
              accountTag: applyRes.accountTag || (session.user ? session.user.username : ''),
              message:
                applyRes.message ||
                `Đăng nhập QR (${session.accountRole}) thành công! Đã lưu token bảo mật (chmod 600) và khởi động lại tool.`,
            });
          } else {
            setTerminal('FAILED', {
              error: (applyRes && applyRes.error) || 'Không thể áp dụng token mới vào VPS.',
            });
          }
        } catch (err) {
          freshToken = '';
          setTerminal('FAILED', { error: `Lỗi áp dụng token QR: ${err.message}` });
        }
      } else {
        freshToken = '';
        setTerminal('SUCCESS', { message: 'Xác thực QR thành công.' });
      }
    };

    ws.on('message', (rawBuf) => {
      let msg;
      try {
        msg = JSON.parse(rawBuf.toString('utf8'));
      } catch {
        return;
      }
      if (!msg || !msg.op) return;

      if (msg.op === 'hello') {
        const hbMs = Math.max(5000, Number(msg.heartbeat_interval) || 41250);
        const srvTimeout = Number(msg.timeout_ms) || this.timeoutMs;
        session.expiresAt = Date.now() + Math.min(srvTimeout, this.timeoutMs);
        session.heartbeatTimer = setInterval(() => sendWs({ op: 'heartbeat' }), hbMs);
        if (typeof session.heartbeatTimer.unref === 'function') {
          session.heartbeatTimer.unref();
        }
        sendWs({ op: 'init', encoded_public_key: encodedPublicKey });
        return;
      }

      if (msg.op === 'nonce_proof') {
        try {
          const rawNonce = decryptOaepSha256(session.privateKeyObj, msg.encrypted_nonce);
          const proof = crypto.createHash('sha256').update(rawNonce).digest('base64url');
          sendWs({ op: 'nonce_proof', proof });
        } catch (err) {
          setTerminal('FAILED', { error: `Lỗi bắt tay bảo mật Discord QR (${err.message}).` });
        }
        return;
      }

      if (msg.op === 'pending_remote_init' && msg.fingerprint) {
        session.qrUrl = `https://discord.com/ra/${msg.fingerprint}`;
        session.state = 'WAITING_SCAN';
        session.message = 'Mở App Discord trên điện thoại → Cài đặt → Quét mã QR bên dưới.';
        session.updatedAt = Date.now();
        notifyReady();
        return;
      }

      if (msg.op === 'pending_ticket' && msg.encrypted_user_payload) {
        try {
          const payloadStr = decryptOaepSha256(
            session.privateKeyObj,
            msg.encrypted_user_payload
          ).toString('utf8');
          const parts = payloadStr.split(':');
          const id = parts[0] || '';
          const discriminator = parts[1] || '0';
          const avatarHash = parts[2] || '';
          const username = parts.slice(3).join(':') || id;
          const avatarUrl =
            id && avatarHash && avatarHash !== '0'
              ? `https://cdn.discordapp.com/avatars/${id}/${avatarHash}.png?size=128`
              : '';
          session.user = { id, discriminator, username, avatarUrl };
          session.state = 'SCANNED';
          session.message = `Đã quét tài khoản ${username}! Hãy bấm "Đăng nhập" trên điện thoại của bạn.`;
          session.updatedAt = Date.now();
        } catch {
          session.state = 'SCANNED';
          session.message = 'Đã quét mã QR! Hãy bấm xác nhận đăng nhập trên điện thoại của bạn.';
          session.updatedAt = Date.now();
        }
        return;
      }

      if (msg.op === 'pending_login' && msg.ticket) {
        void handleTicketExchange(msg.ticket);
        return;
      }

      if (msg.op === 'cancel') {
        setTerminal('CANCELLED', {
          error: 'Bạn đã hủy đăng nhập trên điện thoại. Bấm "Tạo mã QR mới" nếu muốn thử lại.',
        });
      }
    });

    ws.on('error', (err) => {
      if (['INIT', 'WAITING_SCAN', 'SCANNED'].includes(session.state)) {
        setTerminal('FAILED', {
          error: `Lỗi kết nối Discord Remote Auth (${err && err.message ? err.message : 'WS error'}).`,
        });
      }
    });

    ws.on('close', () => {
      if (['INIT', 'WAITING_SCAN', 'SCANNED'].includes(session.state)) {
        setTerminal('EXPIRED', {
          error: 'Phiên mã QR đã đóng hoặc hết hạn. Bấm "Tạo mã QR mới" để quét lại.',
        });
      }
    });

    // Đợi đến khi Discord trả `pending_remote_init` (thường < 1s)
    if (session.state === 'INIT') {
      await new Promise((resolve) => {
        const t = setTimeout(resolve, Math.max(1500, waitReadyMs));
        session.readyResolvers.push(() => {
          clearTimeout(t);
          resolve();
        });
      });
    }

    if (session.state === 'INIT') {
      setTerminal('FAILED', {
        error: 'Discord không kịp trả mã QR từ IP VPS này. Vui lòng thử lại sau vài giây.',
      });
    }

    return this._serialize(session);
  }

  getQrStatus(qrSessionId) {
    this._pruneSessions();
    const sess = this.sessions.get(String(qrSessionId || '').trim());
    if (!sess) {
      return {
        ok: false,
        state: 'EXPIRED',
        error: 'Phiên mã QR không tồn tại hoặc đã hết hạn. Bấm "Tạo mã QR mới".',
      };
    }
    return this._serialize(sess);
  }

  cancelQrSession(qrSessionId) {
    const sess = this.sessions.get(String(qrSessionId || '').trim());
    if (sess && ['INIT', 'WAITING_SCAN', 'SCANNED', 'CONFIRMING'].includes(sess.state)) {
      sess.state = 'CANCELLED';
      sess.updatedAt = Date.now();
      this._cleanupSessionSockets(sess);
    }
    return { ok: true, state: 'CANCELLED' };
  }

  shutdownAll() {
    for (const [, sess] of this.sessions.entries()) {
      this._cleanupSessionSockets(sess);
    }
    this.sessions.clear();
  }
}

module.exports = {
  DiscordRemoteAuthManager,
  decryptOaepSha256,
};
