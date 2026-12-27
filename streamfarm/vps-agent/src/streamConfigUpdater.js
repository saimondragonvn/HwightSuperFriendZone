'use strict';

const fs = require('fs');
const path = require('path');
const { resolveToolFile } = require('./tokenUpdater');

const MAX_IMAGE_BYTES = 7 * 1024 * 1024; // 7 MB

function escapeRegExp(str) {
  return String(str).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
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

function detectImageExtFromBuffer(buf) {
  if (!Buffer.isBuffer(buf) || buf.length < 12) return null;
  // PNG
  if (
    buf[0] === 0x89 &&
    buf[1] === 0x50 &&
    buf[2] === 0x4e &&
    buf[3] === 0x47 &&
    buf[4] === 0x0d &&
    buf[5] === 0x0a &&
    buf[6] === 0x1a &&
    buf[7] === 0x0a
  ) {
    return 'png';
  }
  // JPEG
  if (buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) {
    return 'jpg';
  }
  // GIF
  if (buf[0] === 0x47 && buf[1] === 0x49 && buf[2] === 0x46 && buf[3] === 0x38) {
    return 'gif';
  }
  // WEBP
  if (
    buf[0] === 0x52 &&
    buf[1] === 0x49 &&
    buf[2] === 0x46 &&
    buf[3] === 0x46 &&
    buf[8] === 0x57 &&
    buf[9] === 0x45 &&
    buf[10] === 0x42 &&
    buf[11] === 0x50
  ) {
    return 'webp';
  }
  return null;
}

function decodeBase64Image(dataUrlOrBase64) {
  const raw = String(dataUrlOrBase64 || '').trim();
  if (!raw) return null;
  const commaIdx = raw.indexOf(',');
  const b64 = raw.startsWith('data:') && commaIdx !== -1 ? raw.slice(commaIdx + 1) : raw;
  const buf = Buffer.from(b64, 'base64');
  if (buf.length === 0 || buf.length > MAX_IMAGE_BYTES) {
    throw new Error('Dung lượng ảnh vượt quá giới hạn 7MB hoặc dữ liệu ảnh rỗng.');
  }
  const ext = detectImageExtFromBuffer(buf);
  if (!ext) {
    throw new Error('Định dạng ảnh không hợp lệ (chỉ hỗ trợ PNG, JPG, WEBP, GIF).');
  }
  return { buf, ext };
}

async function downloadImageFromUrl(imageUrl) {
  const parsed = new URL(imageUrl);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error('Link ảnh chỉ hỗ trợ http:// hoặc https://.');
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const res = await fetch(parsed.toString(), {
      signal: controller.signal,
      headers: { 'User-Agent': 'StreamFarming-Agent/1.0' },
    });
    if (!res.ok) {
      throw new Error(`Không thể tải ảnh từ URL (HTTP ${res.status}).`);
    }
    const arrBuf = await res.arrayBuffer();
    const buf = Buffer.from(arrBuf);
    if (buf.length === 0 || buf.length > MAX_IMAGE_BYTES) {
      throw new Error('Ảnh tải về quá lớn (> 7MB) hoặc rỗng.');
    }
    const ext = detectImageExtFromBuffer(buf);
    if (!ext) {
      throw new Error('File tại URL không phải ảnh PNG/JPG/WEBP/GIF hợp lệ.');
    }
    return { buf, ext };
  } finally {
    clearTimeout(timer);
  }
}

function writeCustomStreamAsset(toolDir, { buf, ext }) {
  const assetsDir = path.join(toolDir, 'assets');
  if (!fs.existsSync(assetsDir)) {
    fs.mkdirSync(assetsDir, { recursive: true });
  }

  // Xóa các ảnh custom_stream.* cũ và xóa cache frame của streamFarmer.ts để áp dụng ảnh mới tức thì
  try {
    const existing = fs.readdirSync(assetsDir);
    for (const f of existing) {
      if (/^custom_stream\.(png|jpe?g|webp|gif)$/i.test(f) || f === '.stream_frame_cache.jpg') {
        try {
          fs.unlinkSync(path.join(assetsDir, f));
        } catch {
          // ignore
        }
      }
    }
  } catch {
    // ignore
  }

  const fileName = `custom_stream.${ext}`;
  const targetAbs = path.join(assetsDir, fileName);
  const tmpPath = `${targetAbs}.tmp.${process.pid}`;
  fs.writeFileSync(tmpPath, buf);
  fs.renameSync(tmpPath, targetAbs);

  // Đẩy mtime lên mới nhất để streamFarmer.ts (chọn ảnh mới nhất trong assets/) luôn ưu tiên file này
  const nowSec = Date.now() / 1000 + 2;
  try {
    fs.utimesSync(targetAbs, nowSec, nowSec);
  } catch {
    // ignore
  }

  return `./assets/${fileName}`;
}

async function applyStreamConfigUpdate(config, payload = {}) {
  const toolDir = config.toolDir;
  const envPath = resolveToolFile(toolDir, config.tokenEnvFile || '.env');
  const configJsonPath = path.join(toolDir, 'config.json');

  const envDir = path.dirname(envPath);
  if (!fs.existsSync(envDir)) {
    fs.mkdirSync(envDir, { recursive: true });
  }

  let envContent = fs.existsSync(envPath) ? fs.readFileSync(envPath, 'utf8') : '';
  const summaryParts = [];

  if (payload.streamEnabled !== undefined) {
    const boolVal = Boolean(payload.streamEnabled);
    envContent = upsertEnvKey(envContent, 'STREAM_ENABLED', boolVal ? 'true' : 'false');
    summaryParts.push(`STREAM_ENABLED=${boolVal}`);
  }

  if (payload.guildId !== undefined) {
    const cleanGuild = String(payload.guildId || '').trim();
    if (cleanGuild && !/^\d{17,21}$/.test(cleanGuild)) {
      throw new Error('GUILD_ID (ID Server) phải là dãy số Snowflake 17–21 chữ số hoặc để trống.');
    }
    envContent = upsertEnvKey(envContent, 'GUILD_ID', cleanGuild);
    summaryParts.push(cleanGuild ? `GUILD_ID=${cleanGuild}` : 'GUILD_ID=(auto)');
  }

  if (payload.voiceChannelId !== undefined) {
    const cleanVoice = String(payload.voiceChannelId || '').trim();
    if (cleanVoice && !/^\d{17,21}$/.test(cleanVoice)) {
      throw new Error('VOICE_CHANNEL_ID (ID Phòng Voice) phải là dãy số Snowflake 17–21 chữ số.');
    }
    envContent = upsertEnvKey(envContent, 'VOICE_CHANNEL_ID', cleanVoice);
    summaryParts.push(cleanVoice ? `VOICE_CHANNEL_ID=${cleanVoice}` : 'VOICE_CHANNEL_ID=(empty)');
  }

  // Ghi nguyên tử file .env (giữ nguyên MAIN_TOKEN / ALT_TOKEN hiện có!)
  const tmpEnv = `${envPath}.tmp.${process.pid}`;
  fs.writeFileSync(tmpEnv, envContent, { encoding: 'utf8', mode: 0o600 });
  fs.renameSync(tmpEnv, envPath);
  try {
    fs.chmodSync(envPath, 0o600);
  } catch {
    // Windows
  }

  // Xử lý ảnh treo Stream custom (ưu tiên file base64 upload trực tiếp, sau đó tới URL ảnh)
  let savedImageRelPath = '';
  if (payload.imageBase64 && String(payload.imageBase64).trim()) {
    const decoded = decodeBase64Image(payload.imageBase64);
    savedImageRelPath = writeCustomStreamAsset(toolDir, decoded);
    summaryParts.push(`Ảnh=${savedImageRelPath}`);
  } else if (payload.imageUrl && String(payload.imageUrl).trim()) {
    const downloaded = await downloadImageFromUrl(String(payload.imageUrl).trim());
    savedImageRelPath = writeCustomStreamAsset(toolDir, downloaded);
    summaryParts.push(`Ảnh=${savedImageRelPath}`);
  }

  // Cập nhật config.json nếu tồn tại
  if (fs.existsSync(configJsonPath)) {
    try {
      const cfgObj = JSON.parse(fs.readFileSync(configJsonPath, 'utf8'));
      if (!cfgObj.stream || typeof cfgObj.stream !== 'object') cfgObj.stream = {};
      if (payload.streamEnabled !== undefined) {
        cfgObj.stream.enabled = Boolean(payload.streamEnabled);
      }
      if (savedImageRelPath) {
        cfgObj.stream.customImagePath = savedImageRelPath;
      }
      if (payload.gameName !== undefined) {
        const cleanGame = String(payload.gameName || '').trim().slice(0, 80);
        if (!cfgObj.gameFarmer || typeof cfgObj.gameFarmer !== 'object') cfgObj.gameFarmer = {};
        if (!cfgObj.rpc || typeof cfgObj.rpc !== 'object') cfgObj.rpc = {};
        if (cleanGame) {
          cfgObj.gameFarmer.fixedGameName = cleanGame;
          cfgObj.gameFarmer.fixedGameId = '';
          // Đồng bộ sang chế độ Game Thật (Playing 🎮 + Huy hiệu Game Time Cây Kiếm ⚔️), xóa text mẫu Listening [?]
          cfgObj.rpc.enabled = true;
          cfgObj.rpc.mode = 'real_game';
          cfgObj.rpc.activityType = 0;
          cfgObj.rpc.gameName = cleanGame;
          cfgObj.rpc.gameId = '';
          cfgObj.rpc.text1 = '';
          cfgObj.rpc.text2 = '';
          cfgObj.rpc.text3 = '';
          cfgObj.rpc.text4 = '';
          cfgObj.rpc.valorantGametimeEnabled = true;
          summaryParts.push(`Game=${cleanGame} (Game Thật ⚔️)`);

          // Cập nhật luôn data/rpc_state.json để ghi đè hoàn toàn trạng thái "Cùng lắng nghe [?]" cũ nếu còn lưu trên đĩa
          const rpcStatePath = path.join(toolDir, 'data', 'rpc_state.json');
          try {
            const stateDir = path.dirname(rpcStatePath);
            if (!fs.existsSync(stateDir)) fs.mkdirSync(stateDir, { recursive: true });
            let prevState = {};
            if (fs.existsSync(rpcStatePath)) {
              try {
                prevState = JSON.parse(fs.readFileSync(rpcStatePath, 'utf8')) || {};
              } catch {
                prevState = {};
              }
            }
            const nextState = {
              ...prevState,
              mode: 'real_game',
              status: prevState.status || 'online',
              activityType: 0,
              gameName: cleanGame,
              gameId: '',
              text1: '',
              text2: '',
              text3: '',
              text4: '',
              valorantGametimeEnabled: true,
            };
            const tmpState = `${rpcStatePath}.tmp.${process.pid}`;
            fs.writeFileSync(tmpState, `${JSON.stringify(nextState, null, 2)}\n`, 'utf8');
            fs.renameSync(tmpState, rpcStatePath);
          } catch {
            // ignore state sync error
          }
        }
      }

      const tmpCfg = `${configJsonPath}.tmp.${process.pid}`;
      fs.writeFileSync(tmpCfg, `${JSON.stringify(cfgObj, null, 2)}\n`, 'utf8');
      fs.renameSync(tmpCfg, configJsonPath);
    } catch (err) {
      throw new Error(`Không thể cập nhật config.json: ${err.message}`);
    }
  }

  return {
    savedImageRelPath,
    summary: summaryParts.join(' | ') || 'Đã lưu cấu hình Stream',
  };
}

module.exports = {
  applyStreamConfigUpdate,
  detectImageExtFromBuffer,
};
