'use strict';

const fs = require('fs');
const path = require('path');
const http = require('http');
const https = require('https');
const crypto = require('crypto');
const { createRequire } = require('module');
const { resolveToolFile } = require('./tokenUpdater');

const DEFAULT_FALLBACK_BUILD = 693686;
const DEFAULT_CLIENT_VERSION = '1.0.9273';
const DEFAULT_OS_VERSION = '10.0.22631';
const DEFAULT_LOCALE = 'vi-VN';
const MFA_TTL_MS = 5 * 60 * 1000;
const MFA_MAX_ATTEMPTS = 5;
const MFA_MAX_SESSIONS = 10;

function readEnvValueFromFile(envPath, key) {
  if (!envPath || !fs.existsSync(envPath)) return '';
  try {
    const content = fs.readFileSync(envPath, 'utf8');
    const escaped = key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const match = content.match(new RegExp(`^${escaped}=(.*)$`, 'm'));
    if (!match || !match[1]) return '';
    return match[1].trim().replace(/^["']|["']$/g, '');
  } catch {
    return '';
  }
}

function normalizeProxyUrl(rawProxyUrl) {
  if (!rawProxyUrl) return '';
  let raw = String(rawProxyUrl).trim();
  if (!raw) return '';

  let scheme = 'http://';
  const schemeMatch = raw.match(/^(https?|socks5|socks4|socks):\/\//i);
  if (schemeMatch) {
    scheme = `${schemeMatch[1].toLowerCase()}://`;
    raw = raw.slice(schemeMatch[0].length).trim();
  }

  if (raw.includes('@')) {
    return `${scheme}${raw}`;
  }

  const parts = raw.split(':');
  if (parts.length === 2) {
    return `${scheme}${parts[0]}:${parts[1]}`;
  }
  if (parts.length >= 4 && /^\d+$/.test(parts[1])) {
    const host = parts[0];
    const port = parts[1];
    const user = encodeURIComponent(parts[2]);
    const pass = encodeURIComponent(parts.slice(3).join(':'));
    return `${scheme}${user}:${pass}@${host}:${port}`;
  }
  return `${scheme}${raw}`;
}

function loadProxyAgentFromToolDir(toolDir, rawProxyUrl) {
  const normalized = normalizeProxyUrl(rawProxyUrl);
  if (!normalized) return { agent: undefined, proxyUsed: false };

  const isSocks = /^socks(4|5)?:\/\//i.test(normalized);
  const pkgPath = path.join(toolDir, 'package.json');
  const localRequire = fs.existsSync(pkgPath) ? createRequire(pkgPath) : require;

  try {
    if (isSocks) {
      const { SocksProxyAgent } = localRequire('socks-proxy-agent');
      return { agent: new SocksProxyAgent(normalized), proxyUsed: true };
    }
    const { HttpsProxyAgent } = localRequire('https-proxy-agent');
    return { agent: new HttpsProxyAgent(normalized), proxyUsed: true };
  } catch (err) {
    throw new Error(
      `Tool đang cấu hình Proxy nhưng không nạp được thư viện proxy (${err.message}). Hãy kiểm tra node_modules trong thư mục tool.`
    );
  }
}

function loadFingerprintHeaders(config) {
  const toolDir = config.toolDir || process.cwd();
  let clientVersion = DEFAULT_CLIENT_VERSION;
  let osVersion = DEFAULT_OS_VERSION;
  let systemLocale = DEFAULT_LOCALE;
  let buildNumber = DEFAULT_FALLBACK_BUILD;

  const cfgPath = path.join(toolDir, 'config.json');
  let buildCacheRel = 'data/build_cache.json';
  if (fs.existsSync(cfgPath)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      const ad = parsed.antiDetect || {};
      if (ad.clientVersion) clientVersion = String(ad.clientVersion);
      if (ad.osVersion) osVersion = String(ad.osVersion);
      if (ad.systemLocale) systemLocale = String(ad.systemLocale);
      if (Number(ad.fallbackBuildNumber) > 100000) buildNumber = Number(ad.fallbackBuildNumber);
      if (ad.buildCacheFilePath) buildCacheRel = String(ad.buildCacheFilePath);
    } catch {
      // keep defaults
    }
  }

  const cachePath = resolveToolFile(toolDir, buildCacheRel);
  if (cachePath && fs.existsSync(cachePath)) {
    try {
      const cache = JSON.parse(fs.readFileSync(cachePath, 'utf8'));
      if (Number(cache.buildNumber) > 100000) buildNumber = Number(cache.buildNumber);
      if (cache.clientVersion) clientVersion = String(cache.clientVersion);
    } catch {
      // keep defaults
    }
  }

  const userAgent = `Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) discord/${clientVersion} Chrome/142.0.7444.175 Electron/38.4.0 Safari/537.36`;
  const osSdkVersion = osVersion.split('.')[2] || '22631';
  const superProps = {
    os: 'Windows',
    browser: 'Discord Client',
    release_channel: 'stable',
    client_version: clientVersion,
    os_version: osVersion,
    os_arch: 'x64',
    app_arch: 'x64',
    system_locale: systemLocale,
    has_client_mods: false,
    browser_user_agent: userAgent,
    browser_version: '38.4.0',
    os_sdk_version: osSdkVersion,
    client_build_number: buildNumber,
    native_build_number: 70210,
    client_event_source: null,
    design_id: 0,
  };

  return {
    'Content-Type': 'application/json',
    Accept: '*/*',
    'Accept-Language': 'vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7',
    'User-Agent': userAgent,
    'X-Super-Properties': Buffer.from(JSON.stringify(superProps), 'utf8').toString('base64'),
    'X-Discord-Locale': systemLocale,
    'X-Discord-Timezone': 'Asia/Ho_Chi_Minh',
    'X-Debug-Options': 'bugReporterEnabled',
    'Sec-CH-UA': '"Not_A Brand";v="99", "Chromium";v="142"',
    'Sec-CH-UA-Mobile': '?0',
    'Sec-CH-UA-Platform': '"Windows"',
    Origin: 'https://discord.com',
    Referer: 'https://discord.com/login',
  };
}

function httpPostJson(targetUrl, headers, bodyObj, agent, timeoutMs = 15000) {
  return new Promise((resolve, reject) => {
    const parsed = new URL(targetUrl);
    const client = parsed.protocol === 'https:' ? https : http;
    const payload = JSON.stringify(bodyObj);

    const req = client.request(
      parsed,
      {
        method: 'POST',
        headers: {
          ...headers,
          'Content-Length': Buffer.byteLength(payload, 'utf8').toString(),
        },
        agent,
        timeout: timeoutMs,
      },
      (res) => {
        const statusCode = res.statusCode || 0;
        const chunks = [];
        res.on('data', (chunk) => chunks.push(chunk));
        res.on('end', () => {
          const bodyText = Buffer.concat(chunks).toString('utf8');
          let data = null;
          if (bodyText.trim()) {
            try {
              data = JSON.parse(bodyText);
            } catch {
              data = null;
            }
          }
          resolve({ statusCode, bodyText, data });
        });
      }
    );

    req.on('timeout', () => {
      req.destroy(new Error(`Quá thời gian chờ phản hồi từ Discord (${Math.round(timeoutMs / 1000)}s).`));
    });
    req.on('error', (err) => reject(err));
    req.write(payload, 'utf8');
    req.end();
  });
}

function extractDiscordErrorCodes(data) {
  const codes = [];
  const walk = (node) => {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node._errors)) {
      for (const item of node._errors) {
        if (item && item.code) codes.push(String(item.code));
      }
    }
    for (const val of Object.values(node)) {
      if (val && typeof val === 'object') walk(val);
    }
  };
  walk(data?.errors);
  return codes;
}

class DiscordAuthClient {
  constructor(config = {}) {
    this.config = config;
    this.baseUrl = String(config.discordAuthBaseUrl || 'https://discord.com')
      .trim()
      .replace(/\/+$/, '');
    this.cooldownMs = Math.max(0, Number(config.authLoginCooldownMs ?? 10000));
    this.timeoutMs = Math.max(3000, Number(config.authTimeoutMs ?? 15000));
    // Map<mfaSessionId, { ticket, accountRole, methods, attempts, expiresAt }> — RAM only, zero password!
    this.mfaSessions = new Map();
    // Map<role, nextAllowedMs>
    this.nextAllowedLoginAt = new Map();
  }

  _pruneMfaSessions() {
    const now = Date.now();
    for (const [id, entry] of this.mfaSessions.entries()) {
      if (now > entry.expiresAt) {
        this.mfaSessions.delete(id);
      }
    }
    while (this.mfaSessions.size >= MFA_MAX_SESSIONS) {
      const oldestKey = this.mfaSessions.keys().next().value;
      if (oldestKey) this.mfaSessions.delete(oldestKey);
      else break;
    }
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

  _classifyFailure(role, res) {
    const statusCode = res.statusCode || 0;
    const data = res.data || {};
    const bodyText = String(res.bodyText || '');
    const lowerText = bodyText.toLowerCase();
    const errorCodes = extractDiscordErrorCodes(data);
    const numCode = Number(data.code || 0);

    // 1. CAPTCHA: Tuyệt đối KHÔNG tự vượt hoặc bypass anti-bot challenge!
    if (Array.isArray(data.captcha_key) && data.captcha_key.length > 0) {
      return {
        ok: false,
        state: 'CAPTCHA_REQUIRED',
        error:
          'Discord yêu cầu xác minh người thật (CAPTCHA) trên IP này. Hệ thống không tự giải CAPTCHA — bạn có thể chuyển sang tab "Dán Token thủ công", hoặc nhờ Admin kiểm tra/xoay IP sạch (changeip) rồi thử lại.',
      };
    }

    // 2. HTTP 429 hoặc Cloudflare 1015 Rate Limit
    if (
      statusCode === 429 ||
      (statusCode === 403 && /cloudflare|error code:\s*1015|access denied/i.test(lowerText))
    ) {
      const retryAfterSec = Math.max(60, Math.ceil(Number(data.retry_after || 60)));
      this.nextAllowedLoginAt.set(role, Date.now() + retryAfterSec * 1000);
      return {
        ok: false,
        state: 'RATE_LIMITED',
        retryAfterSec,
        error: `IP VPS hiện đang bị Discord/Cloudflare giới hạn (HTTP ${statusCode}). Vui lòng đợi ${retryAfterSec} giây hoặc nhờ Admin xoay IP (changeip) rồi thử lại.`,
      };
    }

    // 3. Vị trí đăng nhập mới -> Discord gửi mail xác minh IP VPS
    if (
      errorCodes.includes('ACCOUNT_LOGIN_VERIFICATION_EMAIL') ||
      lowerText.includes('new login location') ||
      lowerText.includes('check your e-mail') ||
      lowerText.includes('verify your login')
    ) {
      return {
        ok: false,
        state: 'EMAIL_VERIFY_REQUIRED',
        error:
          'Discord phát hiện vị trí đăng nhập mới (IP VPS). Hãy mở hộp thư Email đăng ký tài khoản Discord, bấm nút xác nhận đăng nhập (Verify Login), rồi quay lại đây bấm Đăng Nhập Lại!',
      };
    }

    // 4. Tài khoản bị yêu cầu xác minh SĐT / Email / bị khóa
    if (
      numCode === 40002 ||
      errorCodes.includes('ACCOUNT_DISABLED') ||
      errorCodes.includes('ACCOUNT_SCHEDULED_FOR_DELETION') ||
      lowerText.includes('verify your account') ||
      lowerText.includes('disabled') ||
      lowerText.includes('suspended')
    ) {
      return {
        ok: false,
        state: 'ACCOUNT_LOCKED',
        error:
          'Tài khoản Discord đang yêu cầu xác minh bảo mật (Email/SĐT) hoặc đang bị tạm khóa. Hãy đăng nhập trên ứng dụng Discord chính thức để mở khóa trước.',
      };
    }

    // 5. Sai tài khoản / mật khẩu
    if (
      errorCodes.includes('INVALID_LOGIN') ||
      errorCodes.includes('USERNAME_INVALID') ||
      errorCodes.includes('PASSWORD_INVALID') ||
      lowerText.includes('login or password is invalid')
    ) {
      return {
        ok: false,
        state: 'INVALID_CREDENTIALS',
        error: 'Email / Số điện thoại hoặc mật khẩu Discord không chính xác.',
      };
    }

    // 6. Các lỗi 4xx/5xx còn lại
    const safeApiMsg =
      typeof data.message === 'string'
        ? data.message.replace(/\s+/g, ' ').slice(0, 140)
        : `HTTP ${statusCode}`;
    return {
      ok: false,
      state: 'AUTH_FAILED',
      error: `Discord từ chối đăng nhập (${safeApiMsg}). Hãy kiểm tra lại thông tin hoặc dùng tab Dán Token thủ công.`,
    };
  }

  async loginWithCredentials({ login, password, accountRole = 'MAIN' }) {
    const role = this._normalizeRole(accountRole);
    const cleanLogin = String(login || '').trim();
    const rawPassword = String(password || '');

    if (!cleanLogin || cleanLogin.length < 3 || cleanLogin.length > 254) {
      return { ok: false, state: 'INVALID_INPUT', error: 'Vui lòng nhập Email hoặc Số điện thoại Discord hợp lệ.' };
    }
    if (!rawPassword || rawPassword.length < 1 || rawPassword.length > 256) {
      return { ok: false, state: 'INVALID_INPUT', error: 'Vui lòng nhập mật khẩu Discord.' };
    }

    const now = Date.now();
    const nextAllowed = this.nextAllowedLoginAt.get(role) || 0;
    if (now < nextAllowed) {
      const waitSec = Math.max(1, Math.ceil((nextAllowed - now) / 1000));
      return {
        ok: false,
        state: 'RATE_LIMITED',
        retryAfterSec: waitSec,
        error: `Vui lòng đợi thêm ${waitSec} giây trước khi thử đăng nhập lại (chống spam Discord).`,
      };
    }
    if (this.cooldownMs > 0) {
      this.nextAllowedLoginAt.set(role, now + this.cooldownMs);
    }

    let proxyInfo;
    try {
      proxyInfo = this._resolveProxyAgent(role);
    } catch (err) {
      return { ok: false, state: 'PROXY_ERROR', error: err.message };
    }

    const headers = loadFingerprintHeaders(this.config);
    let res;
    try {
      res = await httpPostJson(
        `${this.baseUrl}/api/v9/auth/login`,
        headers,
        {
          login: cleanLogin,
          password: rawPassword,
          undelete: false,
          login_source: null,
          gift_code_sku_id: null,
        },
        proxyInfo.agent,
        this.timeoutMs
      );
    } catch (err) {
      return {
        ok: false,
        state: 'NETWORK_ERROR',
        error: `Không thể kết nối tới Discord từ VPS (${err.message}).`,
      };
    }

    const data = res.data || {};
    if (res.statusCode >= 200 && res.statusCode < 300) {
      if (typeof data.token === 'string' && data.token.length >= 30) {
        return {
          ok: true,
          state: 'OK',
          accountRole: role,
          token: data.token,
          userId: data.user_id ? String(data.user_id) : '',
          proxyUsed: proxyInfo.proxyUsed,
        };
      }

      if (data.mfa && typeof data.ticket === 'string' && data.ticket.length > 0) {
        this._pruneMfaSessions();
        const mfaSessionId = crypto.randomBytes(16).toString('hex');
        const methods = {
          totp: data.totp !== undefined ? Boolean(data.totp) : true,
          sms: Boolean(data.sms),
          backup: data.backup !== undefined ? Boolean(data.backup) : true,
          webauthn: Boolean(data.webauthn),
        };
        this.mfaSessions.set(mfaSessionId, {
          ticket: data.ticket,
          accountRole: role,
          methods,
          attempts: 0,
          expiresAt: Date.now() + MFA_TTL_MS,
        });
        return {
          ok: false,
          state: 'MFA_REQUIRED',
          mfaSessionId,
          accountRole: role,
          methods,
          expiresInSec: Math.round(MFA_TTL_MS / 1000),
          message:
            'Tài khoản đang bật xác minh 2 bước (2FA). Nhập mã 6 số Authenticator, SMS hoặc mã dự phòng (Backup) để hoàn tất đăng nhập.',
        };
      }
    }

    return this._classifyFailure(role, res);
  }

  async submitMfa({ mfaSessionId, method = 'totp', code = '' }) {
    this._pruneMfaSessions();
    const sid = String(mfaSessionId || '').trim();
    const session = this.mfaSessions.get(sid);
    if (!session) {
      return {
        ok: false,
        state: 'MFA_EXPIRED',
        error: 'Phiên xác minh 2FA đã hết hạn (quá 5 phút). Vui lòng đăng nhập lại bằng Email/Mật khẩu.',
      };
    }

    const normMethod = String(method || 'totp').trim().toLowerCase();
    const headers = loadFingerprintHeaders(this.config);
    let proxyInfo;
    try {
      proxyInfo = this._resolveProxyAgent(session.accountRole);
    } catch (err) {
      return { ok: false, state: 'PROXY_ERROR', error: err.message };
    }

    if (normMethod === 'sms_send') {
      if (!session.methods.sms) {
        return { ok: false, state: 'MFA_METHOD_UNAVAILABLE', error: 'Tài khoản này chưa bật xác minh SMS.' };
      }
      try {
        const res = await httpPostJson(
          `${this.baseUrl}/api/v9/auth/mfa/sms/send`,
          headers,
          { ticket: session.ticket },
          proxyInfo.agent,
          this.timeoutMs
        );
        if (res.statusCode >= 200 && res.statusCode < 300) {
          return {
            ok: false,
            state: 'MFA_SMS_SENT',
            mfaSessionId: sid,
            message: 'Đã gửi mã SMS về số điện thoại đăng ký. Hãy nhập mã vừa nhận.',
          };
        }
        return this._classifyFailure(session.accountRole, res);
      } catch (err) {
        return { ok: false, state: 'NETWORK_ERROR', error: `Không thể yêu cầu gửi SMS (${err.message}).` };
      }
    }

    if (!['totp', 'sms', 'backup'].includes(normMethod)) {
      return { ok: false, state: 'INVALID_INPUT', error: 'Phương thức 2FA không hợp lệ (hỗ trợ totp, sms, backup).' };
    }

    const cleanCode =
      normMethod === 'backup'
        ? String(code || '').replace(/[\s-]/g, '').trim()
        : String(code || '').replace(/\s+/g, '').trim();

    if (normMethod === 'totp' && !/^\d{6}$/.test(cleanCode)) {
      return { ok: false, state: 'INVALID_INPUT', error: 'Mã Authenticator (2FA) phải gồm đúng 6 chữ số.' };
    }
    if (normMethod === 'sms' && !/^\d{4,8}$/.test(cleanCode)) {
      return { ok: false, state: 'INVALID_INPUT', error: 'Mã SMS phải gồm 4–8 chữ số.' };
    }
    if (normMethod === 'backup' && !/^[a-zA-Z0-9]{6,12}$/.test(cleanCode)) {
      return { ok: false, state: 'INVALID_INPUT', error: 'Mã dự phòng (Backup Code) không đúng định dạng.' };
    }

    let res;
    try {
      res = await httpPostJson(
        `${this.baseUrl}/api/v9/auth/mfa/${normMethod}`,
        headers,
        {
          code: cleanCode,
          ticket: session.ticket,
          login_source: null,
          gift_code_sku_id: null,
        },
        proxyInfo.agent,
        this.timeoutMs
      );
    } catch (err) {
      return { ok: false, state: 'NETWORK_ERROR', error: `Không thể kết nối xác minh 2FA (${err.message}).` };
    }

    const data = res.data || {};
    if (res.statusCode >= 200 && res.statusCode < 300 && typeof data.token === 'string' && data.token.length >= 30) {
      this.mfaSessions.delete(sid);
      return {
        ok: true,
        state: 'OK',
        accountRole: session.accountRole,
        token: data.token,
        userId: data.user_id ? String(data.user_id) : '',
        proxyUsed: proxyInfo.proxyUsed,
      };
    }

    if (res.statusCode === 429) {
      return this._classifyFailure(session.accountRole, res);
    }

    const numCode = Number(data.code || 0);
    if (numCode === 60011 || res.statusCode === 401) {
      this.mfaSessions.delete(sid);
      return {
        ok: false,
        state: 'MFA_EXPIRED',
        error: 'Phiên xác minh 2FA đã hết hạn. Vui lòng đăng nhập lại bằng Email/Mật khẩu.',
      };
    }

    session.attempts += 1;
    if (session.attempts >= MFA_MAX_ATTEMPTS) {
      this.mfaSessions.delete(sid);
      return {
        ok: false,
        state: 'MFA_LOCKED',
        error: 'Bạn đã nhập sai mã 2FA quá 5 lần. Vui lòng đăng nhập lại từ đầu.',
      };
    }

    return {
      ok: false,
      state: 'MFA_INVALID_CODE',
      remainingAttempts: MFA_MAX_ATTEMPTS - session.attempts,
      error: `Mã 2FA không chính xác (còn ${MFA_MAX_ATTEMPTS - session.attempts} lần thử).`,
    };
  }
}

module.exports = {
  DiscordAuthClient,
  normalizeProxyUrl,
  readEnvValueFromFile,
  loadProxyAgentFromToolDir,
  loadFingerprintHeaders,
  httpPostJson,
};
