'use strict';

const crypto = require('crypto');
const dns = require('dns');
const net = require('net');
const zlib = require('zlib');
const { Client: SshClient } = require('ssh2');
const { readAgentSourceBundle } = require('./installScript');
const { redactSecrets, shellEscapeSingle } = require('./security');

function parseSshTarget(rawHostPort, rawPort) {
  const cleaned = String(rawHostPort || '').trim();
  if (!cleaned) {
    throw new Error('Vui lòng nhập IP / Host SSH (ví dụ: remote.io.vn:13459).');
  }

  let host = cleaned;
  let port = Number.parseInt(String(rawPort || ''), 10) || 22;

  const colonMatch = cleaned.match(/^([^:\s]+):(\d{1,5})$/);
  if (colonMatch) {
    host = colonMatch[1];
    port = Number.parseInt(colonMatch[2], 10);
  }

  if (!/^[a-zA-Z0-9._-]+$/.test(host)) {
    throw new Error('Địa chỉ Host SSH chứa ký tự không hợp lệ.');
  }
  if (Number.isNaN(port) || port < 1 || port > 65535) {
    throw new Error('Cổng SSH phải nằm trong khoảng 1–65535.');
  }

  return { host, port };
}

function isLocalHubUrl(hubUrl) {
  const raw = String(hubUrl || '').trim().toLowerCase();
  return /^https?:\/\/(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::|\/|$)/.test(raw);
}

function wrapBase64(b64, lineWidth = 76) {
  const clean = String(b64 || '').replace(/\s+/g, '');
  if (!clean) return '';
  const chunks = [];
  for (let i = 0; i < clean.length; i += lineWidth) {
    chunks.push(clean.slice(i, i + lineWidth));
  }
  return chunks.join('\n');
}

function probeSshEndpoint(ip, port, timeoutMs = 3500) {
  return new Promise((resolve) => {
    const started = Date.now();
    const sock = net.connect({ host: ip, port, family: 4 });
    let finished = false;

    const done = (ok, reason = '') => {
      if (finished) return;
      finished = true;
      sock.destroy();
      resolve({ ip, ok, ms: Date.now() - started, reason });
    };

    sock.setTimeout(timeoutMs);
    sock.once('data', () => done(true));
    sock.on('timeout', () => done(false, 'timeout'));
    sock.on('error', (err) => done(false, err.code || err.message));
  });
}

async function resolveFastSshCandidates(host, port, probeTimeoutMs = 3500) {
  const cleanHost = String(host || '').trim();
  if (!cleanHost) return [];
  if (net.isIP(cleanHost) !== 0 || cleanHost.toLowerCase() === 'localhost') {
    return [{ ip: cleanHost, ok: true, ms: 0 }];
  }

  let ips = [];
  try {
    ips = await dns.promises.resolve4(cleanHost);
  } catch {
    try {
      const looked = await dns.promises.lookup(cleanHost, { family: 4 });
      if (looked && looked.address) ips = [looked.address];
    } catch {
      return [{ ip: cleanHost, ok: true, ms: 0 }];
    }
  }

  const uniqueIps = [...new Set(ips)].slice(0, 8);
  if (uniqueIps.length <= 1) {
    return [{ ip: uniqueIps[0] || cleanHost, ok: true, ms: 0 }];
  }

  const results = await Promise.all(
    uniqueIps.map((ip) => probeSshEndpoint(ip, port, probeTimeoutMs))
  );

  const responsive = results.filter((r) => r.ok).sort((a, b) => a.ms - b.ms);
  const unresponsive = results.filter((r) => !r.ok);
  return [...responsive, ...unresponsive];
}

function isAuthErrorMessage(msg) {
  return /All configured authentication methods failed|Authentication failed|Permission denied|Configured authentication methods/i.test(
    String(msg || '')
  );
}

function isDnsMissingMessage(msg) {
  return /ENOTFOUND|EAI_NONAME/i.test(String(msg || ''));
}

function writeChunked(stream, text, chunkSize = 2048) {
  return new Promise((resolve, reject) => {
    const buf = Buffer.from(String(text || ''), 'utf8');
    let offset = 0;
    let settled = false;

    const onError = (err) => {
      if (settled) return;
      settled = true;
      reject(err);
    };

    stream.once('error', onError);

    const pump = () => {
      if (settled) return;
      while (offset < buf.length) {
        const end = Math.min(offset + chunkSize, buf.length);
        const slice = buf.subarray(offset, end);
        offset = end;
        if (!stream.write(slice)) {
          stream.once('drain', pump);
          return;
        }
      }
      settled = true;
      stream.removeListener('error', onError);
      stream.end();
      resolve();
    };

    pump();
  });
}

function buildAgentBundleStage({ bundleBase64 = '', bundleGzipBase64 = '' }) {
  if (bundleGzipBase64) {
    const wrapped = wrapBase64(bundleGzipBase64, 76);
    return `cat <<'__SF_BUNDLE_GZ_EOF__' > /tmp/sf_agent_bundle_ssh.gz.b64
${wrapped}
__SF_BUNDLE_GZ_EOF__

AGENT_DIR="$AGENT_DIR" node -e '
const fs = require("fs");
const path = require("path");
const zlib = require("zlib");
const b64 = fs.readFileSync("/tmp/sf_agent_bundle_ssh.gz.b64", "utf8").replace(/\\s+/g, "");
const raw = JSON.parse(zlib.gunzipSync(Buffer.from(b64, "base64")).toString("utf8"));
const files = raw && raw.files && typeof raw.files === "object" ? raw.files : raw;
for (const [rel, content] of Object.entries(files)) {
  const dest = path.resolve(process.env.AGENT_DIR, rel);
  if (!dest.startsWith(path.resolve(process.env.AGENT_DIR))) throw new Error("Unsafe path");
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, content, "utf8");
}
'
rm -f /tmp/sf_agent_bundle_ssh.gz.b64`;
  }

  if (bundleBase64) {
    const wrapped = wrapBase64(bundleBase64, 76);
    return `cat <<'__SF_BUNDLE_EOF__' | base64 -d > /tmp/sf_agent_bundle_ssh.json
${wrapped}
__SF_BUNDLE_EOF__

AGENT_DIR="$AGENT_DIR" node -e '
const fs = require("fs");
const path = require("path");
const raw = JSON.parse(fs.readFileSync("/tmp/sf_agent_bundle_ssh.json", "utf8"));
const files = raw && raw.files && typeof raw.files === "object" ? raw.files : raw;
for (const [rel, content] of Object.entries(files)) {
  const dest = path.resolve(process.env.AGENT_DIR, rel);
  if (!dest.startsWith(path.resolve(process.env.AGENT_DIR))) throw new Error("Unsafe path");
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, content, "utf8");
}
'
rm -f /tmp/sf_agent_bundle_ssh.json`;
  }

  // Mặc định cho Hub URL công khai: tải trực tiếp agent-bundle.json từ Central Host
  // Giúp giảm kích thước payload gửi qua SSH từ ~77KB xuống ~5.5KB (tránh nghẽn NAT / Keepalive timeout)
  return `echo "[INFO] Dang tai goi vps-agent tu Hub ($HUB_URL)..."
if ! curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 60 -H "X-Agent-Secret: $AGENT_SECRET" "$HUB_URL/install/agent-bundle.json?tag=$VPS_TAG" -o /tmp/sf_agent_bundle_ssh.json; then
  echo "[LOI] VPS khong the ket noi ve Hub ($HUB_URL/install/agent-bundle.json). Hay kiem tra lai Hub URL cong khai hoac firewall."
  exit 1
fi

AGENT_DIR="$AGENT_DIR" node -e '
const fs = require("fs");
const path = require("path");
const raw = JSON.parse(fs.readFileSync("/tmp/sf_agent_bundle_ssh.json", "utf8"));
const files = raw && raw.files && typeof raw.files === "object" ? raw.files : raw;
if (!files || typeof files !== "object" || !files["src/index.js"]) {
  throw new Error("Agent bundle khong hop le");
}
for (const [rel, content] of Object.entries(files)) {
  const dest = path.resolve(process.env.AGENT_DIR, rel);
  if (!dest.startsWith(path.resolve(process.env.AGENT_DIR))) throw new Error("Unsafe path");
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, content, "utf8");
}
'
rm -f /tmp/sf_agent_bundle_ssh.json`;
}

function buildRemoteProvisionScript({
  vpsTag,
  hubUrl,
  agentSecret,
  toolDir,
  agentDir,
  sourceUrl,
  bundleBase64 = '',
  bundleGzipBase64 = '',
  keepExistingTool = true,
}) {
  const safeTag = shellEscapeSingle(vpsTag);
  const safeHub = shellEscapeSingle(String(hubUrl || '').replace(/\/+$/, ''));
  const safeSecret = shellEscapeSingle(agentSecret);
  const safeToolDir = shellEscapeSingle(toolDir || '/root/streambadge');
  const safeAgentDir = shellEscapeSingle(agentDir || '/opt/streamfarm-agent');
  const safeSource = shellEscapeSingle(sourceUrl || '');
  const keepFlag = keepExistingTool ? '1' : '0';
  const bundleStage = buildAgentBundleStage({ bundleBase64, bundleGzipBase64 });

  return `set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_SUSPEND=1
VPS_TAG=${safeTag}
HUB_URL=${safeHub}
AGENT_SECRET=${safeSecret}
TOOL_DIR=${safeToolDir}
AGENT_DIR=${safeAgentDir}
SOURCE_URL=${safeSource}
KEEP_EXISTING=${keepFlag}

get_ext_ip() {
  local ip=""
  ip="$(curl -fsS --connect-timeout 5 --max-time 8 https://api.ipify.org 2>/dev/null || curl -fsS --connect-timeout 5 --max-time 8 https://ipv4.icanhazip.com 2>/dev/null || curl -fsS --connect-timeout 5 --max-time 8 https://ifconfig.me/ip 2>/dev/null || true)"
  printf '%s' "$ip" | tr -d '[:space:]'
}

check_discord_gateway_http() {
  curl -sS -o /dev/null -w "%{http_code}" --connect-timeout 6 --max-time 10 -H "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64)" https://discord.com/api/v9/gateway 2>/dev/null || echo "000"
}

find_changeip_bin() {
  for p in /usr/local/bin/changeip /usr/bin/changeip /sbin/changeip /bin/changeip /root/changeip; do
    if [ -x "$p" ]; then echo "$p"; return 0; fi
  done
  command -v changeip 2>/dev/null || true
}

run_changeip_choice() {
  local bin="$1"
  local choice="$2"
  if command -v timeout >/dev/null 2>&1; then
    (sleep 1; printf '%s\n\n' "$choice") | timeout 25 "$bin" >/dev/null 2>&1 || true
  else
    (sleep 1; printf '%s\n\n' "$choice") | "$bin" >/dev/null 2>&1 || true
  fi
}

run_changeip_choice_pty() {
  local bin="$1"
  local choice="$2"
  if command -v script >/dev/null 2>&1 && command -v timeout >/dev/null 2>&1; then
    (sleep 1; printf '%s\n\n' "$choice") | timeout 25 script -qec "$bin" /dev/null >/dev/null 2>&1 || true
  fi
}

echo "[1/6] Kiem tra Internet & tu dong changeip tim IP sach Discord (A-Z)..."
if ! command -v curl >/dev/null 2>&1; then
  apt-get update -y >/dev/null 2>&1 || true
  apt-get install -y --no-install-recommends curl ca-certificates >/dev/null 2>&1 || true
fi
CHANGEIP_BIN="$(find_changeip_bin)"
EXT_IP="$(get_ext_ip)"
if [ -z "$EXT_IP" ] && [ -n "$CHANGEIP_BIN" ]; then
  echo "[INFO] VPS moi chua co mang Internet -> Tu dong chay changeip (thu lan luot 1, 2, 3, 4)..."
  for CH in 1 2 3 4; do
    echo "[INFO] Dang thu changeip (#$CH) de bat Internet..."
    run_changeip_choice "$CHANGEIP_BIN" "$CH"
    sleep 4
    EXT_IP="$(get_ext_ip)"
    if [ -z "$EXT_IP" ]; then
      run_changeip_choice_pty "$CHANGEIP_BIN" "$CH"
      sleep 4
      EXT_IP="$(get_ext_ip)"
    fi
    if [ -n "$EXT_IP" ]; then
      echo "[OK] Da tu dong bat mang qua changeip (#$CH) -> IP: $EXT_IP"
      break
    fi
  done
fi
if [ -z "$EXT_IP" ]; then
  echo "[LOI] VPS chua co mang Internet du da thu tu dong changeip! Hay kiem tra lai mang tren VNC Console."
  exit 1
fi
DC_CODE="$(check_discord_gateway_http)"
if [ "$DC_CODE" = "200" ]; then
  echo "[OK] VPS da co Internet (IP: $EXT_IP) & SACH voi Discord API (HTTP 200)!"
elif [ -n "$CHANGEIP_BIN" ]; then
  echo "[WARN] IP hien tai ($EXT_IP) dang bi Discord/Cloudflare chan (HTTP $DC_CODE) -> Tu dong chay changeip tim IP sach..."
  OLD_IP="$EXT_IP"
  for CH in 1 2 3 4; do
    echo "[INFO] Dang thu changeip (#$CH) tim IP sach Discord..."
    run_changeip_choice "$CHANGEIP_BIN" "$CH"
    sleep 4
    NEW_IP="$(get_ext_ip)"
    if [ -z "$NEW_IP" ] || [ "$NEW_IP" = "$OLD_IP" ]; then
      run_changeip_choice_pty "$CHANGEIP_BIN" "$CH"
      sleep 4
      NEW_IP="$(get_ext_ip)"
    fi
    if [ -n "$NEW_IP" ]; then
      EXT_IP="$NEW_IP"
      DC_CODE="$(check_discord_gateway_http)"
      if [ "$DC_CODE" = "200" ]; then
        echo "[OK] Da tu dong xoay sang IP sach Discord: $EXT_IP (chon #$CH, HTTP 200)!"
        break
      else
        echo "[WARN] Chon #$CH -> IP $EXT_IP van dinh Discord HTTP $DC_CODE, thu nha mang tiep theo..."
      fi
    fi
  done
  if [ "$DC_CODE" != "200" ]; then
    echo "[WARN] IP $EXT_IP hien van nhan HTTP $DC_CODE tu Discord — van tiep tuc cai dat, VPS Agent se tu xoay IP tiep khi chay."
  fi
else
  echo "[OK] VPS da co mang Internet (IP: $EXT_IP | Discord HTTP: $DC_CODE)"
fi

echo "[2/6] Kiem tra Swap RAM (an toan cho VPS NAT 512MB / LXC)..."
if [ -z "$(swapon --show 2>/dev/null || true)" ]; then
  if [ ! -f /swapfile ]; then
    (fallocate -l 1536M /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=1536 status=none) && chmod 600 /swapfile && mkswap /swapfile >/dev/null 2>&1 || true
  fi
  if [ -f /swapfile ] && swapon /swapfile 2>/dev/null; then
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    echo "[OK] Da bat 1.5GB Swap RAM."
  else
    rm -f /swapfile 2>/dev/null || true
    echo "[INFO] Container NAT khong ho tro swapfile -> dung che do Ultra-Low-RAM."
  fi
else
  echo "[OK] Da co san Swap RAM."
fi

echo "[3/6] Kiem tra Node.js 20+..."
if ! command -v node >/dev/null 2>&1 || [ "$(node -v | sed 's/v//' | cut -d. -f1)" -lt 20 ]; then
  apt-get update -y
  apt-get install -y --no-install-recommends curl ca-certificates gnupg git unzip tar
  curl -fsSL --connect-timeout 15 --max-time 60 https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y --no-install-recommends nodejs
fi
echo "[OK] Node $(node -v) | npm $(npm -v)"

echo "[4/6] Chuan bi thu muc StreamFarming tai $TOOL_DIR..."
mkdir -p "$TOOL_DIR"
NEED_INSTALL_TOOL=0
BACKUP_ENV="/tmp/sf_env_preserve_$$"
BACKUP_IMG="/tmp/sf_img_preserve_$$"
rm -f "$BACKUP_ENV"
rm -rf "$BACKUP_IMG"
if [ -f "$TOOL_DIR/.env" ]; then
  cp -p "$TOOL_DIR/.env" "$BACKUP_ENV"
fi
if ls "$TOOL_DIR"/assets/custom_stream.* >/dev/null 2>&1; then
  mkdir -p "$BACKUP_IMG"
  cp -p "$TOOL_DIR"/assets/custom_stream.* "$BACKUP_IMG/" 2>/dev/null || true
fi

if [ -n "$SOURCE_URL" ] && [ "$KEEP_EXISTING" != "1" -o ! -f "$TOOL_DIR/package.json" ]; then
  if echo "$SOURCE_URL" | grep -Eq '\\.tar\\.gz(\\?.*)?$|\\.tgz(\\?.*)?$'; then
    curl -fsSL --retry 2 --connect-timeout 15 --max-time 90 "$SOURCE_URL" -o /tmp/sf_src.tar.gz
    tar -xzf /tmp/sf_src.tar.gz -C "$TOOL_DIR"
    rm -f /tmp/sf_src.tar.gz
  else
    if [ -d "$TOOL_DIR/.git" ]; then
      git -C "$TOOL_DIR" pull --ff-only || true
    else
      rm -rf "$TOOL_DIR"
      mkdir -p "$TOOL_DIR"
      git clone --depth 1 "$SOURCE_URL" "$TOOL_DIR"
    fi
  fi
  if [ ! -d "$TOOL_DIR/node_modules/discord.js-selfbot-v13" ] || [ ! -d "$TOOL_DIR/node_modules/@dank074/discord-video-stream" ] || [ ! -d "$TOOL_DIR/node_modules/ffmpeg-static" ]; then
    rm -f "$TOOL_DIR/.sf_deps_ready"
    NEED_INSTALL_TOOL=1
  fi
elif [ ! -f "$TOOL_DIR/package.json" ] || [ "$KEEP_EXISTING" != "1" ]; then
  echo "[INFO] Dang tai goi StreamFarming moi nhat tu Host ($HUB_URL) (giu nguyen .env & Token khach)..."
  if curl -fsSL --retry 2 --connect-timeout 15 --max-time 90 -H "X-Agent-Secret: $AGENT_SECRET" "$HUB_URL/install/streambadge.tar.gz?tag=$VPS_TAG" -o /tmp/sf_builtin_src.tar.gz; then
    tar -xzf /tmp/sf_builtin_src.tar.gz -C "$TOOL_DIR"
    rm -f /tmp/sf_builtin_src.tar.gz
    echo "[OK] Da cap nhat source & dist/index.js moi nhat vao $TOOL_DIR."
    if [ ! -d "$TOOL_DIR/node_modules/discord.js-selfbot-v13" ] || [ ! -d "$TOOL_DIR/node_modules/@dank074/discord-video-stream" ] || [ ! -d "$TOOL_DIR/node_modules/ffmpeg-static" ]; then
      rm -f "$TOOL_DIR/.sf_deps_ready"
      NEED_INSTALL_TOOL=1
    else
      touch "$TOOL_DIR/.sf_deps_ready"
      echo "[OK] Giu nguyen node_modules san co (bo qua npm install -> nang cap sieu nhanh!)."
    fi
  else
    echo "[CANH BAO] Khong tai duoc goi StreamFarming tich hop tu Host. Van tiep tuc cai VPS Agent."
  fi
elif [ ! -f "$TOOL_DIR/.sf_deps_ready" ] && { [ ! -d "$TOOL_DIR/node_modules/discord.js-selfbot-v13" ] || [ ! -d "$TOOL_DIR/node_modules/@dank074/discord-video-stream" ] || [ ! -d "$TOOL_DIR/node_modules/ffmpeg-static" ]; }; then
  echo "[INFO] Phat hien node_modules chua cai xong (do lan cai truoc bi gian doan) -> Tiep tuc cai not..."
  NEED_INSTALL_TOOL=1
else
  echo "[OK] Giu nguyen source & .env StreamFarming san co tai $TOOL_DIR."
fi

if [ -f "$BACKUP_ENV" ]; then
  cp -p "$BACKUP_ENV" "$TOOL_DIR/.env"
  chmod 600 "$TOOL_DIR/.env"
  rm -f "$BACKUP_ENV"
fi
if [ -d "$BACKUP_IMG" ]; then
  mkdir -p "$TOOL_DIR/assets"
  cp -p "$BACKUP_IMG"/* "$TOOL_DIR/assets/" 2>/dev/null || true
  rm -rf "$BACKUP_IMG"
fi

# Tu dong don file rpc_state.json mau cu ("Cung lang nghe VALORANT Custom Studio [?]") de chuyen sang Game That + Huy hieu Cay Kiem
if [ -f "$TOOL_DIR/data/rpc_state.json" ] && grep -q "VALORANT Custom Studio" "$TOOL_DIR/data/rpc_state.json" 2>/dev/null; then
  rm -f "$TOOL_DIR/data/rpc_state.json"
  echo "[OK] Da don cau hinh RPC mau cu -> chuyen sang Game That & Huy hieu Cay Kiem!"
fi

if [ "$NEED_INSTALL_TOOL" = "1" ] && [ -f "$TOOL_DIR/package.json" ]; then
  echo "[INFO] Dang cai thu vien npm cho StreamFarming (bo devDeps, gioi han RAM 512MB, mat ~1-3 phut)..."
  export NODE_OPTIONS="--max-old-space-size=384"
  (
    cd "$TOOL_DIR"
    npm install --omit=dev --no-audit --no-fund --prefer-offline --maxsockets=4
    echo "[OK] Da cai xong thu vien npm co ban."
    if grep -q '"@dank074/discord-video-stream"' package.json; then
      if ! node -e 'import("@lng2004/node-datachannel").then(() => process.exit(0)).catch(() => process.exit(1))' >/dev/null 2>&1; then
        echo "[INFO] Ap dung ban tuong thich @lng2004/node-datachannel cho Ubuntu 22.04..."
        npm install --no-save --no-audit --no-fund --maxsockets=4 @lng2004/node-datachannel@0.32.0-20260202
        rm -rf node_modules/@dank074/discord-video-stream/node_modules/@lng2004/node-datachannel
        MJS="node_modules/@lng2004/node-datachannel/dist/esm/lib/index.mjs"
        if [ -f "$MJS" ] && ! grep -q "VP8RtpPacketizer" "$MJS"; then
          printf '\\nexport { RtpPacketizer as VP8RtpPacketizer, RtpPacketizer as VP9RtpPacketizer };\\n' >> "$MJS"
        fi
      fi
    fi
    if grep -q '"build:vps"' package.json && [ ! -f dist/index.js ]; then
      echo "[INFO] Dang build ban gon dist/index.js (tiet kiem RAM)..."
      npx --yes esbuild src/index.ts --bundle --splitting --platform=node --format=esm --packages=external --outdir=dist || true
    fi
    if [ ! -f .env ] && [ -f .env.example ]; then
      cp .env.example .env
      chmod 600 .env
    fi
    touch .sf_deps_ready
  )
fi

if command -v pm2 >/dev/null 2>&1; then
  pm2 delete streambadge >/dev/null 2>&1 || true
  pm2 save >/dev/null 2>&1 || true
fi

echo "[5/6] Nap bo source VPS Agent sieu nhe (<32MB heap) vao $AGENT_DIR..."
mkdir -p "$AGENT_DIR/src"
${bundleStage}

(cd "$AGENT_DIR" && npm install --omit=dev --no-audit --no-fund --maxsockets=4)

TOTAL_RAM_MB="$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 512)"
TOOL_HEAP_MB="160"
if [ "$TOTAL_RAM_MB" -le 600 ]; then
  TOOL_HEAP_MB="128"
fi
TOOL_ARGS_JSON="[\\"--max-old-space-size=$TOOL_HEAP_MB\\", \\"dist/index.js\\"]"
if [ ! -f "$TOOL_DIR/dist/index.js" ] && [ -f "$TOOL_DIR/src/index.ts" ]; then
  TOOL_ARGS_JSON='["--max-old-space-size=256", "./node_modules/tsx/dist/cli.mjs", "src/index.ts"]'
fi

VPS_TAG="$VPS_TAG" HUB_URL="$HUB_URL" AGENT_SECRET="$AGENT_SECRET" TOOL_DIR="$TOOL_DIR" TOOL_ARGS_JSON="$TOOL_ARGS_JSON" AGENT_DIR="$AGENT_DIR" node -e '
const fs = require("fs");
const path = require("path");
const ex = JSON.parse(fs.readFileSync(path.join(process.env.AGENT_DIR, "agent.config.example.json"), "utf8"));
const cfg = {
  ...ex,
  vpsTag: process.env.VPS_TAG,
  hubUrl: process.env.HUB_URL,
  agentSecret: process.env.AGENT_SECRET,
  toolDir: process.env.TOOL_DIR,
  toolCommand: "node",
  toolArgs: JSON.parse(process.env.TOOL_ARGS_JSON),
};
const out = path.join(process.env.AGENT_DIR, "agent.config.json");
fs.writeFileSync(out, JSON.stringify(cfg, null, 2) + "\\n", { encoding: "utf8", mode: 0o600 });
fs.chmodSync(out, 0o600);
'

echo "[6/6] Dang ky & bat systemd service streamfarm-agent..."
cat > /etc/systemd/system/streamfarm-agent.service <<EOF
[Unit]
Description=StreamFarming Lightweight VPS Agent ($VPS_TAG)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=$AGENT_DIR
ExecStart=$(command -v node) --max-old-space-size=32 $AGENT_DIR/src/index.js
Restart=always
RestartSec=5
Environment=NODE_ENV=production
OOMPolicy=continue

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable streamfarm-agent.service >/dev/null 2>&1 || true
systemctl restart streamfarm-agent.service
sleep 1
systemctl is-active streamfarm-agent.service && echo "[HOAN TAT] VPS Agent [$VPS_TAG] da chay ngam & dang ket noi ve $HUB_URL!"
`;
}

function buildDetachedLaunchCommand(runId) {
  const shFile = `/tmp/sf_prov_${runId}.sh`;
  const logFile = `/tmp/sf_prov_${runId}.log`;
  const rcFile = `/tmp/sf_prov_${runId}.rc`;
  return (
    `umask 077 && cat > ${shFile} && chmod 700 ${shFile} && rm -f ${logFile} ${rcFile} && ` +
    `{ (trap '' HUP; bash ${shFile}; RC=$?; rm -f ${shFile}; echo "$RC" > ${rcFile}) </dev/null >${logFile} 2>&1 & echo "__SF_LAUNCHED__:$!"; }`
  );
}

function buildLogFollowCommand(runId, launchedPid, startLine = 0) {
  const logFile = `/tmp/sf_prov_${runId}.log`;
  const rcFile = `/tmp/sf_prov_${runId}.rc`;
  const safeStart = Math.max(0, Number.parseInt(String(startLine || 0), 10) || 0);
  const safePid = Math.max(0, Number.parseInt(String(launchedPid || 0), 10) || 0);

  return [
    `LOG=${logFile}; RC=${rcFile}; PID=${safePid}; SENT=${safeStart}; IDLE=0;`,
    'while true; do',
    '  if [ -f "$LOG" ]; then',
    '    TOTAL=$(wc -l < "$LOG" 2>/dev/null | tr -d "[:space:]"); TOTAL=${TOTAL:-0};',
    '    if [ "$TOTAL" -gt "$SENT" ]; then',
    '      sed -n "$((SENT+1)),${TOTAL}p" "$LOG"; SENT=$TOTAL; IDLE=0;',
    '    fi;',
    '  fi;',
    '  if [ -f "$RC" ]; then',
    '    if [ -f "$LOG" ]; then tail -n +$((SENT+1)) "$LOG" 2>/dev/null || true; fi;',
    '    CODE=$(tr -d "[:space:]" < "$RC" 2>/dev/null || echo 1); CODE=${CODE:-1};',
    '    printf "\\n__SF_DONE__:%s\\n" "$CODE"; rm -f "$LOG" "$RC"; exit 0;',
    '  fi;',
    '  if [ "$PID" -gt 0 ] && ! kill -0 "$PID" 2>/dev/null; then',
    '    sleep 1;',
    '    if [ ! -f "$RC" ]; then',
    '      if [ -f "$LOG" ]; then tail -n +$((SENT+1)) "$LOG" 2>/dev/null || true; fi;',
    '      printf "\\n__SF_DONE__:137\\n"; rm -f "$LOG" "$RC"; exit 0;',
    '    fi;',
    '  fi;',
    '  IDLE=$((IDLE+1));',
    '  if [ "$IDLE" -ge 15 ]; then echo "__SF_HB__"; IDLE=0; fi;',
    '  sleep 1;',
    'done',
  ].join(' ');
}

function connectSshSession({
  host,
  port,
  username,
  password,
  readyTimeoutMs = 25000,
  keepaliveIntervalMs = 10000,
  keepaliveCountMax = 4,
}) {
  return new Promise((resolve, reject) => {
    const conn = new SshClient();
    let settled = false;

    const onReady = () => {
      if (settled) return;
      settled = true;
      conn.removeListener('error', onError);
      conn.removeListener('close', onCloseBeforeReady);
      resolve(conn);
    };

    const onError = (err) => {
      if (settled) return;
      settled = true;
      try {
        conn.end();
      } catch {
        // ignore
      }
      reject(err);
    };

    const onCloseBeforeReady = () => {
      if (settled) return;
      settled = true;
      reject(new Error('Kết nối SSH bị đóng trước khi hoàn tất đăng nhập.'));
    };

    conn.on('connect', () => {
      if (conn._sock && typeof conn._sock.setKeepAlive === 'function') {
        conn._sock.setKeepAlive(true, 15000);
      }
      if (conn._sock && typeof conn._sock.setNoDelay === 'function') {
        conn._sock.setNoDelay(true);
      }
    });

    conn.once('ready', onReady);
    conn.once('error', onError);
    conn.once('close', onCloseBeforeReady);

    conn.connect({
      host,
      port,
      username,
      password,
      readyTimeout: readyTimeoutMs,
      keepaliveInterval: keepaliveIntervalMs,
      keepaliveCountMax,
      forceIPv4: true,
    });
  });
}

function execDetachedLaunch(conn, runId, script, launchTimeoutMs = 45000) {
  return new Promise((resolve, reject) => {
    let settled = false;
    let launchedPid = 0;
    let stdoutRem = '';
    let stderrBuf = '';

    const launchTimer = setTimeout(() => {
      fail(new Error(`Quá ${Math.round(launchTimeoutMs / 1000)}s khi nạp script qua cổng NAT hiện tại`));
    }, launchTimeoutMs);

    const fail = (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(launchTimer);
      conn.removeListener('error', onConnError);
      conn.removeListener('close', onConnClose);
      reject(err);
    };

    const succeed = (pid) => {
      if (settled) return;
      settled = true;
      clearTimeout(launchTimer);
      conn.removeListener('error', onConnError);
      conn.removeListener('close', onConnClose);
      resolve(pid);
    };

    const onConnError = (err) => fail(err);
    const onConnClose = () => {
      if (launchedPid > 0) return succeed(launchedPid);
      fail(new Error('Kết nối SSH bị ngắt trong lúc đẩy script cài đặt.'));
    };

    conn.once('error', onConnError);
    conn.once('close', onConnClose);

    conn.exec(buildDetachedLaunchCommand(runId), (err, stream) => {
      if (err) return fail(new Error(`Không thể chạy bash trên VPS: ${err.message}`));

      const handleLine = (line) => {
        const m = String(line || '').trim().match(/^__SF_LAUNCHED__:(\d+)$/);
        if (m) {
          launchedPid = Number.parseInt(m[1], 10) || 0;
        }
      };

      stream.on('data', (chunk) => {
        stdoutRem += chunk.toString('utf8');
        const parts = stdoutRem.split('\n');
        stdoutRem = parts.pop() || '';
        for (const p of parts) handleLine(p);
      });

      stream.stderr.on('data', (chunk) => {
        stderrBuf += chunk.toString('utf8');
        if (stderrBuf.length > 1000) stderrBuf = stderrBuf.slice(-1000);
      });

      stream.on('close', (code) => {
        if (stdoutRem.trim()) handleLine(stdoutRem);
        if (launchedPid > 0 && (code === 0 || code === null || code === undefined)) {
          return succeed(launchedPid);
        }
        const detail = stderrBuf.trim() ? `: ${stderrBuf.trim()}` : '';
        fail(new Error(`Không thể khởi chạy tiến trình cài đặt ngầm trên VPS (mã ${code})${detail}`));
      });

      writeChunked(stream, script, 2048).catch(fail);
    });
  });
}

function execFollowLogs(conn, { runId, launchedPid, startLine, onRawLine }) {
  return new Promise((resolve, reject) => {
    let settled = false;
    let doneCode = null;
    let stdoutRem = '';
    let stderrRem = '';

    const fail = (err) => {
      if (settled) return;
      settled = true;
      conn.removeListener('error', onConnError);
      conn.removeListener('close', onConnClose);
      reject(err);
    };

    const succeed = (code) => {
      if (settled) return;
      settled = true;
      conn.removeListener('error', onConnError);
      conn.removeListener('close', onConnClose);
      resolve({ exitCode: code });
    };

    const onConnError = (err) => {
      if (doneCode !== null) return succeed(doneCode);
      fail(err);
    };

    const onConnClose = () => {
      if (doneCode !== null) return succeed(doneCode);
      fail(new Error('Kết nối SSH tạm gián đoạn trong lúc theo dõi log cài đặt.'));
    };

    conn.once('error', onConnError);
    conn.once('close', onConnClose);

    conn.exec(buildLogFollowCommand(runId, launchedPid, startLine), (err, stream) => {
      if (err) return fail(new Error(`Không thể theo dõi log cài đặt trên VPS: ${err.message}`));

      const processLine = (line, isStderr = false) => {
        const cleanRaw = String(line || '').replace(/\r/g, '');
        const trimmed = cleanRaw.trim();
        if (!isStderr && trimmed === '__SF_HB__') {
          return;
        }
        if (!isStderr) {
          const doneMatch = trimmed.match(/^__SF_DONE__:(-?\d+)$/);
          if (doneMatch) {
            doneCode = Number.parseInt(doneMatch[1], 10);
            return;
          }
        }
        onRawLine(cleanRaw, isStderr);
      };

      stream.on('data', (chunk) => {
        stdoutRem += chunk.toString('utf8');
        const parts = stdoutRem.split('\n');
        stdoutRem = parts.pop() || '';
        for (const p of parts) processLine(p, false);
      });

      stream.stderr.on('data', (chunk) => {
        stderrRem += chunk.toString('utf8');
        const parts = stderrRem.split('\n');
        stderrRem = parts.pop() || '';
        for (const p of parts) processLine(p, true);
      });

      stream.on('close', () => {
        if (stdoutRem) processLine(stdoutRem, false);
        if (stderrRem) processLine(stderrRem, true);
        if (doneCode !== null) {
          return succeed(doneCode);
        }
        fail(new Error('Luồng theo dõi log SSH đóng đột ngột trước khi cài đặt hoàn tất.'));
      });
    });
  });
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function provisionVpsOverSsh({
  hostPort,
  port,
  username = 'root',
  password,
  vpsTag,
  hubUrl,
  agentSecret,
  vpsAgentDir,
  toolDir = '/root/streambadge',
  agentDir = '/opt/streamfarm-agent',
  sourceUrl = '',
  keepExistingTool = true,
  timeoutMs = 480000,
  maxAttempts = 4,
  retryDelayMs = 2500,
  readyTimeoutMs = 25000,
  keepaliveIntervalMs = 10000,
  keepaliveCountMax = 4,
  inlineBundle = false,
  getAgentConnectedAt,
  onLog,
}) {
  let target;
  try {
    target = parseSshTarget(hostPort, port);
  } catch (err) {
    return { ok: false, error: err.message, logs: [] };
  }

  const cleanUser = String(username || 'root').trim();
  const cleanPass = String(password || '');
  if (!cleanPass) {
    return { ok: false, error: 'Vui lòng nhập Mật khẩu SSH để kết nối.', logs: [] };
  }

  // Chỉ nhúng gzip bundle vào script khi Hub là localhost/private hoặc được yêu cầu tường minh.
  // Với Hub URL công khai, VPS tự tải agent-bundle.json từ Hub để giảm payload SSH từ ~77KB xuống ~5.5KB.
  let bundleGzipBase64 = '';
  const shouldEmbedBundle = Boolean(inlineBundle || isLocalHubUrl(hubUrl));
  if (shouldEmbedBundle) {
    try {
      const files = readAgentSourceBundle(vpsAgentDir);
      bundleGzipBase64 = zlib
        .gzipSync(Buffer.from(JSON.stringify(files), 'utf8'))
        .toString('base64');
    } catch (err) {
      return { ok: false, error: err.message, logs: [] };
    }
  }

  const script = buildRemoteProvisionScript({
    vpsTag,
    hubUrl,
    agentSecret,
    toolDir,
    agentDir,
    sourceUrl,
    bundleGzipBase64,
    keepExistingTool,
  });

  const logs = [];
  const pushLog = (line) => {
    const clean = redactSecrets(String(line || '').replace(/\r/g, ''), [cleanPass, agentSecret]);
    if (!clean.trim()) return;
    logs.push(clean);
    if (logs.length > 250) logs.shift();
    if (typeof onLog === 'function') onLog(clean);
  };

  const effectiveTimeoutMs = Math.max(60000, Math.min(900000, Number(timeoutMs) || 480000));
  const deadline = Date.now() + effectiveTimeoutMs;
  const timeoutSec = Math.round(effectiveTimeoutMs / 1000);
  const attemptsLimit = Math.max(1, Math.min(6, Number(maxAttempts) || 4));
  const runId = crypto.randomBytes(4).toString('hex');

  const candidates = await resolveFastSshCandidates(target.host, target.port, 3500);
  if (candidates.length > 1) {
    const okCount = candidates.filter((c) => c.ok).length;
    const best = candidates[0];
    if (best && best.ok) {
      pushLog(
        `[SSH] Đã dò ${okCount}/${candidates.length} cổng NAT cho ${target.host}:${target.port} -> chọn IP nhanh nhất ${best.ip} (${best.ms}ms).`
      );
    }
  }

  let launchedPid = 0;
  let launchedAt = 0;
  let linesSeen = 0;
  let activeConn = null;
  let timedOut = false;

  const overallTimer = setTimeout(() => {
    timedOut = true;
    pushLog(`[LOI] Quá thời gian cài đặt SSH (${timeoutSec} giây).`);
    if (activeConn) {
      try {
        activeConn.end();
      } catch {
        // ignore
      }
    }
  }, effectiveTimeoutMs);

  const checkAgentCameOnline = () => {
    if (typeof getAgentConnectedAt !== 'function' || !launchedAt) return false;
    const ts = Number(getAgentConnectedAt() || 0);
    return ts >= launchedAt;
  };

  let lastErrorMsg = 'Lỗi kết nối SSH không xác định.';

  try {
    for (let attempt = 1; attempt <= attemptsLimit; attempt += 1) {
      if (timedOut || Date.now() >= deadline) {
        return {
          ok: false,
          error: `Quá thời gian cài đặt qua SSH (${timeoutSec}s).`,
          logs,
        };
      }

      const cand = candidates[(attempt - 1) % candidates.length] || { ip: target.host };
      const connectHost = cand.ip || target.host;
      const hostLabel =
        connectHost !== target.host
          ? `${target.host}:${target.port} (IP ${connectHost})`
          : `${target.host}:${target.port}`;

      let conn = null;
      try {
        const remainingMs = Math.max(5000, deadline - Date.now());
        conn = await connectSshSession({
          host: connectHost,
          port: target.port,
          username: cleanUser,
          password: cleanPass,
          readyTimeoutMs: Math.min(readyTimeoutMs, remainingMs),
          keepaliveIntervalMs,
          keepaliveCountMax,
        });
        activeConn = conn;

        if (!launchedPid) {
          const kb = (Buffer.byteLength(script, 'utf8') / 1024).toFixed(1);
          pushLog(
            `[SSH] Đã kết nối tới ${hostLabel} (${cleanUser}). Đang nạp script gọn (${kb} KB) & chạy ngầm chống rớt mạng...`
          );
          launchedAt = Date.now();
          launchedPid = await execDetachedLaunch(conn, runId, script);
          pushLog(`[SSH] Đã khởi chạy tiến trình cài đặt ngầm (PID ${launchedPid}). Đang theo dõi log trực tiếp...`);
        } else {
          pushLog(
            `[SSH] Đã nối lại kết nối tới ${hostLabel}. Tiếp tục theo dõi tiến trình cài đặt từ dòng ${linesSeen + 1}...`
          );
        }

        const followRes = await execFollowLogs(conn, {
          runId,
          launchedPid,
          startLine: linesSeen,
          onRawLine(rawLine, isStderr) {
            if (!isStderr) {
              linesSeen += 1;
            }
            pushLog(rawLine);
          },
        });

        try {
          conn.end();
        } catch {
          // ignore
        }
        activeConn = null;

        if (followRes.exitCode === 0) {
          return {
            ok: true,
            message: `Đã cài tự động VPS Agent [${vpsTag}] qua SSH thành công!`,
            logs,
          };
        }

        return {
          ok: false,
          error: `Script cài đặt trên VPS kết thúc với mã lỗi ${followRes.exitCode}. Xem log chi tiết bên dưới.`,
          logs,
        };
      } catch (err) {
        if (conn) {
          try {
            conn.end();
          } catch {
            // ignore
          }
        }
        activeConn = null;

        const cleanErr = redactSecrets(err && err.message ? err.message : 'Lỗi kết nối SSH', [
          cleanPass,
          agentSecret,
        ]);
        lastErrorMsg = cleanErr;

        if (timedOut || Date.now() >= deadline) {
          return {
            ok: false,
            error: `Quá thời gian cài đặt qua SSH (${timeoutSec}s).`,
            logs,
          };
        }

        if (isAuthErrorMessage(cleanErr)) {
          pushLog(`[SSH ERR] ${cleanErr}`);
          return {
            ok: false,
            error: `Đăng nhập SSH thất bại (${target.host}:${target.port}): Sai mật khẩu hoặc username (${cleanUser}).`,
            logs,
          };
        }

        if (isDnsMissingMessage(cleanErr)) {
          pushLog(`[SSH ERR] ${cleanErr}`);
          return {
            ok: false,
            error: `Không tìm thấy máy chủ SSH (${target.host}). Hãy kiểm tra lại IP:Port.`,
            logs,
          };
        }

        // Nếu script đã khởi chạy ngầm và VPS Agent đã tự kết nối ngược về Hub thành công
        if (launchedPid && checkAgentCameOnline()) {
          pushLog(
            `[OK] SSH tạm gián đoạn (${cleanErr}) nhưng VPS Agent [${vpsTag}] đã tự kết nối ONLINE về Host Trung Tâm!`
          );
          return {
            ok: true,
            message: `VPS Agent [${vpsTag}] đã cài xong và kết nối ONLINE về Host Trung Tâm!`,
            logs,
          };
        }

        if (attempt < attemptsLimit) {
          const actionHint = launchedPid
            ? 'Tiến trình trên VPS vẫn đang chạy ngầm — tự động nối lại'
            : 'Đang tự động thử lại qua cổng NAT dự phòng';
          pushLog(
            `[SSH WARN] Kết nối tạm gián đoạn (${cleanErr}). ${actionHint} (lần ${attempt + 1}/${attemptsLimit})...`
          );
          await sleep(Math.min(retryDelayMs, Math.max(200, deadline - Date.now())));
          continue;
        }

        // Lần cuối: đợi thêm 2s kiểm tra xem Agent vừa kịp online sau khi chạy ngầm không
        if (launchedPid && typeof getAgentConnectedAt === 'function') {
          await sleep(2000);
          if (checkAgentCameOnline()) {
            pushLog(
              `[OK] VPS Agent [${vpsTag}] đã hoàn tất chạy ngầm và kết nối ONLINE về Host Trung Tâm!`
            );
            return {
              ok: true,
              message: `VPS Agent [${vpsTag}] đã cài xong và kết nối ONLINE về Host Trung Tâm!`,
              logs,
            };
          }
        }

        pushLog(`[SSH ERR] ${cleanErr}`);
        const extraHint = launchedPid
          ? ' (Lưu ý: script đã chạy ngầm trên VPS — hãy đợi 1–2 phút xem VPS tự chuyển ONLINE, hoặc mở Tab 2 dùng lệnh VNC siêu ngắn).'
          : ' (Gợi ý: cổng NAT SSH có thể đang chập chờn — thử bấm lại hoặc chuyển sang Tab 2 dùng lệnh VNC siêu ngắn).';
        return {
          ok: false,
          error: `Kết nối SSH thất bại (${target.host}:${target.port}): ${cleanErr}${extraHint}`,
          logs,
        };
      }
    }

    return {
      ok: false,
      error: `Kết nối SSH thất bại (${target.host}:${target.port}): ${lastErrorMsg}`,
      logs,
    };
  } finally {
    clearTimeout(overallTimer);
    if (activeConn) {
      try {
        activeConn.end();
      } catch {
        // ignore
      }
    }
  }
}

module.exports = {
  parseSshTarget,
  isLocalHubUrl,
  wrapBase64,
  resolveFastSshCandidates,
  buildRemoteProvisionScript,
  buildDetachedLaunchCommand,
  buildLogFollowCommand,
  provisionVpsOverSsh,
};
