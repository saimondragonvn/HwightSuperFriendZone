'use strict';

const fs = require('fs');
const path = require('path');

function resolveToolFile(toolDir, filePath) {
  if (!filePath) return '';
  return path.isAbsolute(filePath) ? filePath : path.resolve(toolDir, filePath);
}

function escapeRegExp(str) {
  return String(str).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function readExistingTokensForRedaction(config) {
  const envPath = resolveToolFile(config.toolDir, config.tokenEnvFile || '.env');
  const found = [];
  if (!envPath || !fs.existsSync(envPath)) return found;

  try {
    const content = fs.readFileSync(envPath, 'utf8');
    const keys = [config.mainTokenKey || 'MAIN_TOKEN', config.altTokenKey || 'ALT_TOKEN'];
    for (const key of keys) {
      const regex = new RegExp(`^${escapeRegExp(key)}=(.*)$`, 'm');
      const m = content.match(regex);
      if (m && m[1]) {
        const val = m[1].trim().replace(/^["']|["']$/g, '');
        if (val.length >= 8) found.push(val);
      }
    }
  } catch {
    // ignore read failure
  }
  return found;
}

function upsertEnvKey(content, key, value) {
  const line = `${key}=${value}`;
  const regex = new RegExp(`^${escapeRegExp(key)}=.*$`, 'm');
  if (regex.test(content)) {
    return content.replace(regex, () => line);
  }
  const trimmed = content.replace(/\r?\n$/, '');
  return trimmed ? `${trimmed}\n${line}\n` : `${line}\n`;
}

function writeEnvAtomically(envPath, content) {
  const envDir = path.dirname(envPath);
  if (!fs.existsSync(envDir)) {
    fs.mkdirSync(envDir, { recursive: true });
  }
  const tmpPath = `${envPath}.tmp.${process.pid}`;
  fs.writeFileSync(tmpPath, content, { encoding: 'utf8', mode: 0o600 });
  fs.renameSync(tmpPath, envPath);
  try {
    fs.chmodSync(envPath, 0o600);
  } catch {
    // Windows không cần chmod
  }
}

function clearSessionFile(config) {
  const sessionPath = resolveToolFile(config.toolDir, config.sessionFileToClear || 'data/sessions.json');
  if (sessionPath && fs.existsSync(sessionPath)) {
    try {
      fs.unlinkSync(sessionPath);
      return true;
    } catch {
      // ignore if already removed
    }
  }
  return false;
}

function updateTokenFiles(config, { mainToken, altToken = '' }) {
  const cleanMain = String(mainToken || '').trim().replace(/^["']+|["']+$/g, '');
  if (!cleanMain || /[\r\n\s]/.test(cleanMain) || cleanMain.length < 30) {
    throw new Error('MAIN_TOKEN mới không hợp lệ.');
  }

  const envPath = resolveToolFile(config.toolDir, config.tokenEnvFile || '.env');
  let content = fs.existsSync(envPath) ? fs.readFileSync(envPath, 'utf8') : '';
  content = upsertEnvKey(content, config.mainTokenKey || 'MAIN_TOKEN', cleanMain);

  const cleanAlt = String(altToken || '').trim().replace(/^["']+|["']+$/g, '');
  if (cleanAlt) {
    if (/[\r\n\s]/.test(cleanAlt) || cleanAlt.length < 30) {
      throw new Error('ALT_TOKEN mới không hợp lệ.');
    }
    content = upsertEnvKey(content, config.altTokenKey || 'ALT_TOKEN', cleanAlt);
  }

  writeEnvAtomically(envPath, content);
  const clearedSession = clearSessionFile(config);

  return {
    envPath,
    clearedSession,
  };
}

function updateRoleTokenFile(config, { role = 'MAIN', token }) {
  const normRole = String(role || 'MAIN').trim().toUpperCase() === 'ALT' ? 'ALT' : 'MAIN';
  const cleanToken = String(token || '').trim().replace(/^["']+|["']+$/g, '');
  if (!cleanToken || /[\r\n\s]/.test(cleanToken) || cleanToken.length < 30) {
    throw new Error(`${normRole}_TOKEN mới không hợp lệ.`);
  }

  const envPath = resolveToolFile(config.toolDir, config.tokenEnvFile || '.env');
  let content = fs.existsSync(envPath) ? fs.readFileSync(envPath, 'utf8') : '';
  const targetKey = normRole === 'ALT' ? config.altTokenKey || 'ALT_TOKEN' : config.mainTokenKey || 'MAIN_TOKEN';
  content = upsertEnvKey(content, targetKey, cleanToken);

  writeEnvAtomically(envPath, content);
  const clearedSession = clearSessionFile(config);

  return {
    envPath,
    role: normRole,
    clearedSession,
  };
}

module.exports = {
  resolveToolFile,
  readExistingTokensForRedaction,
  updateTokenFiles,
  updateRoleTokenFile,
};
