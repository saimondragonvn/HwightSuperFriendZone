'use strict';

const crypto = require('crypto');

const DISCORD_TOKEN_REGEX = /[MN][A-Za-z\d_-]{20,30}\.[A-Za-z\d_-]{4,10}\.[A-Za-z\d_-]{24,60}/g;
const DISCORD_MFA_REGEX = /mfa\.[A-Za-z0-9_-]{40,}/g;
const ENV_SECRET_REGEX =
  /\b(MAIN_TOKEN|ALT_TOKEN|DISCORD_BOT_TOKEN|DISCORD_TOKEN|AGENT_SECRET|ADMIN_KEY|WEB_ACCESS_KEY|PASSWORD|PASSWD|EMAIL_PASS|TOKEN)\s*([:=])\s*(['"]?)([^\s'"`]{4,})\3/gi;
const AUTH_HEADER_REGEX =
  /(Authorization["']?\s*[:=]\s*["']?(?:Bot\s+|Bearer\s+)?)([A-Za-z0-9._-]{16,})(["']?)/gi;

function redactSecrets(input, extraSecrets = []) {
  if (input === null || input === undefined) return '';
  let text = String(input);

  for (const secret of extraSecrets) {
    if (secret && typeof secret === 'string' && secret.length >= 8) {
      text = text.split(secret).join('[REDACTED]');
    }
  }

  text = text.replace(DISCORD_TOKEN_REGEX, '[REDACTED_DISCORD_TOKEN]');
  text = text.replace(DISCORD_MFA_REGEX, '[REDACTED_MFA_TOKEN]');
  text = text.replace(ENV_SECRET_REGEX, '$1$2$3[REDACTED]$3');
  text = text.replace(AUTH_HEADER_REGEX, '$1[REDACTED]$3');
  return text;
}

function timingSafeEqualStr(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const bufA = Buffer.from(a, 'utf8');
  const bufB = Buffer.from(b, 'utf8');
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
}

function generateSecret(byteLength = 32) {
  return crypto.randomBytes(byteLength).toString('hex');
}

function hashOpaqueToken(rawToken) {
  return crypto.createHash('sha256').update(String(rawToken || ''), 'utf8').digest('hex');
}

function computeAdminSessionToken(adminKey) {
  return crypto
    .createHmac('sha256', adminKey)
    .update('streamfarming-control-plane-admin-session-v1')
    .digest('hex');
}

function validateVpsTag(rawTag) {
  const tag = String(rawTag || '').trim().toUpperCase();
  if (!/^[A-Z0-9][A-Z0-9_-]{1,31}$/.test(tag)) {
    return {
      ok: false,
      error: 'VPS_TAG chỉ gồm chữ, số, dấu "-" hoặc "_" (2–32 ký tự, ví dụ: VPS-01).',
    };
  }
  return { ok: true, value: tag };
}

function validateDiscordId(rawId) {
  const id = String(rawId || '').trim();
  if (!/^\d{17,21}$/.test(id)) {
    return {
      ok: false,
      error: 'Discord User ID không hợp lệ (phải là dãy số Snowflake 17–21 chữ số).',
    };
  }
  return { ok: true, value: id };
}

function validateHttpUrl(rawUrl, allowEmpty = true) {
  const val = String(rawUrl || '').trim();
  if (!val) {
    return allowEmpty
      ? { ok: true, value: '' }
      : { ok: false, error: 'Đường dẫn URL không được để trống.' };
  }
  if (val.length > 500) {
    return { ok: false, error: 'Đường dẫn URL quá dài (tối đa 500 ký tự).' };
  }
  try {
    const parsed = new URL(val);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return { ok: false, error: 'URL chỉ hỗ trợ giao thức http:// hoặc https://.' };
    }
    return { ok: true, value: parsed.toString() };
  } catch {
    return { ok: false, error: 'URL không đúng định dạng (ví dụ: https://panel.vps.vn/...).' };
  }
}

function validateTokenCandidate(rawToken) {
  const token = String(rawToken || '')
    .trim()
    .replace(/^["']+|["']+$/g, '');
  if (!token) {
    return { ok: false, error: 'Token không được để trống.' };
  }
  if (/[\r\n\t\s]/.test(token)) {
    return { ok: false, error: 'Token không được chứa khoảng trắng hoặc ký tự xuống dòng.' };
  }
  if (token.length < 30 || token.length > 200) {
    return { ok: false, error: 'Độ dài Token không hợp lệ (cần từ 30 đến 200 ký tự).' };
  }
  return { ok: true, value: token };
}

function parseHexColor(hex, fallback = null) {
  const cleaned = String(hex || '').trim().replace(/^#/, '');
  if (!cleaned || cleaned.toLowerCase() === 'none' || cleaned.toLowerCase() === 'transparent') {
    return null;
  }
  if (!/^[0-9a-fA-F]{6}$/.test(cleaned)) {
    return fallback;
  }
  return Number.parseInt(cleaned, 16);
}

function normalizeHexColor(hex, fallback = '') {
  const raw = String(hex ?? '').trim();
  if (!raw || raw.toLowerCase() === 'none' || raw.toLowerCase() === 'transparent') {
    return '';
  }
  const cleaned = raw.replace(/^#/, '');
  if (!/^[0-9a-fA-F]{6}$/.test(cleaned)) {
    return fallback;
  }
  return `#${cleaned.toUpperCase()}`;
}

function formatVnTimestamp(dateInput = new Date()) {
  const date = dateInput instanceof Date ? dateInput : new Date(dateInput);
  if (Number.isNaN(date.getTime())) return 'N/A';
  return new Intl.DateTimeFormat('vi-VN', {
    timeZone: 'Asia/Ho_Chi_Minh',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date);
}

function validateExpiryDate(raw) {
  const val = String(raw || '').trim();
  if (!val) return { ok: true, value: '' };

  let yyyy;
  let mm;
  let dd;

  const isoMatch = val.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
  const vnMatch = val.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/);

  if (isoMatch) {
    yyyy = Number(isoMatch[1]);
    mm = Number(isoMatch[2]);
    dd = Number(isoMatch[3]);
  } else if (vnMatch) {
    dd = Number(vnMatch[1]);
    mm = Number(vnMatch[2]);
    yyyy = Number(vnMatch[3]);
  } else {
    return {
      ok: false,
      error: 'Ngày hết hạn không hợp lệ (dùng định dạng YYYY-MM-DD hoặc DD/MM/YYYY, ví dụ 21/12/2026).',
    };
  }

  const probe = new Date(Date.UTC(yyyy, mm - 1, dd));
  if (
    probe.getUTCFullYear() !== yyyy ||
    probe.getUTCMonth() !== mm - 1 ||
    probe.getUTCDate() !== dd
  ) {
    return { ok: false, error: 'Ngày hết hạn không tồn tại trên lịch.' };
  }

  const pad = (n) => (n < 10 ? `0${n}` : String(n));
  return { ok: true, value: `${yyyy}-${pad(mm)}-${pad(dd)}` };
}

function computeDaysUntilExpiry(isoDate) {
  if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return null;
  const nowVnParts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Ho_Chi_Minh',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());

  const [ty, tm, td] = nowVnParts.split('-').map(Number);
  const [ey, em, ed] = isoDate.split('-').map(Number);
  const todayUtc = Date.UTC(ty, tm - 1, td);
  const expUtc = Date.UTC(ey, em - 1, ed);
  return Math.round((expUtc - todayUtc) / 86400000);
}

function formatExpiryVn(isoDate) {
  if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return '';
  const [y, m, d] = isoDate.split('-');
  return `${d}/${m}/${y}`;
}

function shellEscapeSingle(value) {
  return `'${String(value || '').replace(/'/g, `'\\''`)}'`;
}

module.exports = {
  redactSecrets,
  timingSafeEqualStr,
  generateSecret,
  hashOpaqueToken,
  computeAdminSessionToken,
  validateVpsTag,
  validateDiscordId,
  validateHttpUrl,
  validateTokenCandidate,
  parseHexColor,
  normalizeHexColor,
  formatVnTimestamp,
  validateExpiryDate,
  computeDaysUntilExpiry,
  formatExpiryVn,
  shellEscapeSingle,
};
