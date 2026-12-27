'use strict';

const ANSI_REGEX = /\x1b\[[0-9;]*m/g;
const DISCORD_TOKEN_REGEX = /[MN][A-Za-z\d_-]{20,30}\.[A-Za-z\d_-]{4,10}\.[A-Za-z\d_-]{24,60}/g;
const DISCORD_MFA_REGEX = /mfa\.[A-Za-z0-9_-]{40,}/g;
const ENV_SECRET_REGEX =
  /\b(MAIN_TOKEN|ALT_TOKEN|DISCORD_BOT_TOKEN|DISCORD_TOKEN|AGENT_SECRET|ADMIN_KEY|WEB_ACCESS_KEY|PASSWORD|PASSWD|EMAIL_PASS|TOKEN)\s*([:=])\s*(['"]?)([^\s'"`]{4,})\3/gi;
const AUTH_HEADER_REGEX =
  /(Authorization["']?\s*[:=]\s*["']?(?:Bot\s+|Bearer\s+)?)([A-Za-z0-9._-]{16,})(["']?)/gi;

class LogRedactor {
  constructor(initialSecrets = []) {
    this.knownSecrets = new Set();
    for (const s of initialSecrets) {
      this.addSecret(s);
    }
  }

  addSecret(secret) {
    if (typeof secret === 'string') {
      const clean = secret.trim();
      if (clean.length >= 8) {
        this.knownSecrets.add(clean);
      }
    }
  }

  redact(rawInput) {
    if (rawInput === null || rawInput === undefined) return '';
    let text = String(rawInput).replace(ANSI_REGEX, '');

    for (const secret of this.knownSecrets) {
      if (text.includes(secret)) {
        text = text.split(secret).join('[REDACTED]');
      }
    }

    text = text.replace(DISCORD_TOKEN_REGEX, '[REDACTED_DISCORD_TOKEN]');
    text = text.replace(DISCORD_MFA_REGEX, '[REDACTED_MFA_TOKEN]');
    text = text.replace(ENV_SECRET_REGEX, '$1$2$3[REDACTED]$3');
    text = text.replace(AUTH_HEADER_REGEX, '$1[REDACTED]$3');
    return text;
  }
}

module.exports = { LogRedactor };
