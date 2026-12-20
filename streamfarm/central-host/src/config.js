'use strict';

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const dotenv = require('dotenv');

dotenv.config({ path: path.resolve(__dirname, '..', '.env') });

function parseIntSafe(val, fallback, min, max) {
  const n = Number.parseInt(String(val ?? ''), 10);
  if (Number.isNaN(n)) return fallback;
  return Math.max(min, Math.min(max, n));
}

function resolveAdminKey() {
  const envKey = (process.env.ADMIN_KEY || '').trim();
  if (envKey.length >= 12) {
    return { key: envKey, generated: false };
  }
  return {
    key: crypto.randomBytes(24).toString('hex'),
    generated: true,
  };
}

const adminKeyInfo = resolveAdminKey();
const port = parseIntSafe(process.env.PORT, 3080, 1, 65535);
const host = (process.env.HOST || '0.0.0.0').trim();
const publicHubUrl = (process.env.PUBLIC_HUB_URL || `http://127.0.0.1:${port}`)
  .trim()
  .replace(/\/+$/, '');
const rawDashboardPath = (process.env.DASHBOARD_PATH || '').trim();
const dashboardPath = rawDashboardPath
  ? `/${rawDashboardPath.replace(/^\/+|\/+$/g, '')}/`
  : '';

const dbPath = path.resolve(
  __dirname,
  '..',
  (process.env.DB_PATH || './data/control_plane.sqlite').trim()
);

const dbDir = path.dirname(dbPath);
if (!fs.existsSync(dbDir)) {
  fs.mkdirSync(dbDir, { recursive: true });
}

const config = Object.freeze({
  ownerDiscordId: (process.env.OWNER_DISCORD_ID || '944428607642664972').trim(),
  ownerLogChannelId: (process.env.OWNER_LOG_CHANNEL_ID || '').trim(),
  discordBotToken: (process.env.DISCORD_BOT_TOKEN || '').trim(),
  discordGuildId: (process.env.DISCORD_GUILD_ID || '').trim(),
  port,
  host,
  publicHubUrl,
  dashboardPath,
  adminKey: adminKeyInfo.key,
  adminKeyGenerated: adminKeyInfo.generated,
  streamFarmingSourceUrl: (process.env.STREAMFARMING_SOURCE_URL || '').trim(),
  dbPath,
  restartCooldownSeconds: parseIntSafe(process.env.RESTART_COOLDOWN_SECONDS, 30, 5, 600),
  agentRpcTimeoutMs: parseIntSafe(process.env.AGENT_RPC_TIMEOUT_MS, 15000, 3000, 60000),
  renewRemindDaysBefore: parseIntSafe(process.env.RENEW_REMIND_DAYS_BEFORE, 3, 1, 30),
  vpsAgentDir: path.resolve(__dirname, '..', '..', 'vps-agent'),
});

module.exports = config;
