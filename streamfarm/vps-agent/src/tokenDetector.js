'use strict';

const DEFAULT_TOKEN_DIE_KEYWORDS = [
  'HTTP 401',
  'status 401',
  '401: Unauthorized',
  'invalid token',
  'TOKEN_INVALID',
  'Improper token has been passed',
  '[PREFLIGHT BLOCKED]',
  '[ANTI-RESET]',
  '[SAFE STAND-BY]',
  'Token không hợp lệ',
  'Authentication Failed',
  'mã đóng nguy hiểm 4004',
  'Discord từ chối xác thực Token',
  'code=40002',
  'verify your account',
];

const DEFAULT_RECOVERY_KEYWORDS = [
  'Đăng nhập thành công:',
  'Preflight OK!',
  'đã RESUME thành công',
];

const DEFAULT_ERROR_KEYWORDS = [
  '[ERR]',
  '[ERR ]',
  'UncaughtException',
  'UnhandledRejection',
  'Lỗi nghiêm trọng',
  'FATAL',
  'CRASH',
];

const DEFAULT_IP_BLOCK_KEYWORDS = [
  'HTTP 429',
  'Rate Limit',
  '[RATE-GUARD]',
  'Cloudflare',
  'error code: 1015',
  'Discord trả về Captcha',
  'Access denied',
  'Không thể kiểm tra Token qua mạng',
];

class TokenDetector {
  constructor(config = {}) {
    this.dieKeywords = (
      Array.isArray(config.tokenDieKeywords) && config.tokenDieKeywords.length > 0
        ? config.tokenDieKeywords
        : DEFAULT_TOKEN_DIE_KEYWORDS
    ).map((k) => String(k).toLowerCase());

    this.recoveryKeywords = (
      Array.isArray(config.recoveryKeywords) && config.recoveryKeywords.length > 0
        ? config.recoveryKeywords
        : DEFAULT_RECOVERY_KEYWORDS
    ).map((k) => String(k).toLowerCase());

    this.errorKeywords = (
      Array.isArray(config.errorKeywords) && config.errorKeywords.length > 0
        ? config.errorKeywords
        : DEFAULT_ERROR_KEYWORDS
    ).map((k) => String(k).toLowerCase());

    this.ipBlockKeywords = (
      Array.isArray(config.ipBlockKeywords) && config.ipBlockKeywords.length > 0
        ? config.ipBlockKeywords
        : DEFAULT_IP_BLOCK_KEYWORDS
    ).map((k) => String(k).toLowerCase());
  }

  inspect(cleanLine) {
    const text = String(cleanLine || '');
    const lower = text.toLowerCase();

    let isTokenDie = false;
    let matchedKeyword = '';
    for (const kw of this.dieKeywords) {
      if (kw && lower.includes(kw)) {
        isTokenDie = true;
        matchedKeyword = kw;
        break;
      }
    }

    let isRecovery = false;
    if (!isTokenDie) {
      for (const kw of this.recoveryKeywords) {
        if (kw && lower.includes(kw)) {
          isRecovery = true;
          break;
        }
      }
    }

    let isError = isTokenDie;
    if (!isError) {
      for (const kw of this.errorKeywords) {
        if (kw && lower.includes(kw)) {
          isError = true;
          break;
        }
      }
    }

    let isIpBlock = false;
    for (const kw of this.ipBlockKeywords) {
      if (kw && lower.includes(kw)) {
        isIpBlock = true;
        break;
      }
    }

    let accountTag = '';
    const loginMatch = text.match(/Đăng nhập thành công:\s*([^\s(]+)/i);
    if (loginMatch && loginMatch[1]) {
      accountTag = loginMatch[1].trim();
    } else {
      const preflightMatch = text.match(/Xác minh tài khoản hợp lệ:\s*([^\s(]+)/i);
      if (preflightMatch && preflightMatch[1]) {
        accountTag = preflightMatch[1].trim();
      }
    }

    const level = isTokenDie
      ? 'CRITICAL'
      : isError
      ? 'ERROR'
      : lower.includes('[warn]')
      ? 'WARN'
      : 'INFO';

    return {
      isTokenDie,
      isRecovery,
      isError,
      isIpBlock,
      matchedKeyword,
      accountTag,
      level,
    };
  }
}

module.exports = { TokenDetector };
