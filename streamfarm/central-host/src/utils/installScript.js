'use strict';

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { shellEscapeSingle } = require('./security');

// Bộ lưu mã ngắn tạm trong RAM (hạn 15 phút) để lỡ gõ tay trên VNC Console chỉ ~35 ký tự
const SHORT_LINK_TTL_MS = 15 * 60 * 1000;
const shortInstallStore = new Map();

function pruneExpiredShortCodes() {
  const now = Date.now();
  for (const [code, entry] of shortInstallStore.entries()) {
    if (now > entry.expiresAt) {
      shortInstallStore.delete(code);
    }
  }
}

function createShortInstallToken({ vpsTag, agentSecret, hubUrl, sourceUrl = '' }) {
  pruneExpiredShortCodes();
  const code = crypto.randomBytes(3).toString('hex'); // 6 ký tự dễ gõ trên VNC Console
  const cleanHub = String(hubUrl || '').replace(/\/+$/, '');
  shortInstallStore.set(code, {
    vpsTag,
    agentSecret,
    hubUrl: cleanHub,
    sourceUrl: String(sourceUrl || '').trim(),
    expiresAt: Date.now() + SHORT_LINK_TTL_MS,
  });
  return {
    code,
    expiresInMinutes: 15,
    shortCommand: `curl -sL ${cleanHub}/i/${code} | bash`,
  };
}

function getShortInstallEntry(code) {
  pruneExpiredShortCodes();
  const clean = String(code || '').trim().toLowerCase();
  const entry = shortInstallStore.get(clean);
  if (!entry) return null;
  if (Date.now() > entry.expiresAt) {
    shortInstallStore.delete(clean);
    return null;
  }
  return entry;
}

function buildOneClickInstallCommand({ vpsTag, agentSecret, hubUrl, sourceUrl }) {
  const cleanHub = String(hubUrl || '').replace(/\/+$/, '');
  const args = [
    `--tag ${shellEscapeSingle(vpsTag)}`,
    `--hub ${shellEscapeSingle(cleanHub)}`,
    `--secret ${shellEscapeSingle(agentSecret)}`,
  ];

  if (sourceUrl && String(sourceUrl).trim()) {
    args.push(`--source ${shellEscapeSingle(String(sourceUrl).trim())}`);
  }

  return `curl -fsSL ${shellEscapeSingle(`${cleanHub}/install/vps.sh`)} | sudo bash -s -- ${args.join(' ')}`;
}

function readInstallerScript(vpsAgentDir) {
  const scriptPath = path.join(vpsAgentDir, 'install-vps.sh');
  if (!fs.existsSync(scriptPath)) {
    return null;
  }
  return fs.readFileSync(scriptPath, 'utf8');
}

function readAgentSourceBundle(vpsAgentDir) {
  const files = [
    'package.json',
    'agent.config.example.json',
    'src/index.js',
    'src/processManager.js',
    'src/tokenDetector.js',
    'src/tokenUpdater.js',
    'src/discordAuth.js',
    'src/discordRemoteAuth.js',
    'src/streamConfigUpdater.js',
    'src/ipRotator.js',
    'src/metrics.js',
    'src/redactor.js',
  ];

  const bundle = {};
  for (const relPath of files) {
    const absPath = path.join(vpsAgentDir, relPath);
    if (!fs.existsSync(absPath)) {
      throw new Error(`Thiếu file vps-agent/${relPath}`);
    }
    bundle[relPath] = fs.readFileSync(absPath, 'utf8');
  }
  return bundle;
}

module.exports = {
  buildOneClickInstallCommand,
  createShortInstallToken,
  getShortInstallEntry,
  readInstallerScript,
  readAgentSourceBundle,
};
