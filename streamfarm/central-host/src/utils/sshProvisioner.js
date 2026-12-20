'use strict';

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

function buildRemoteProvisionScript({
  vpsTag,
  hubUrl,
  agentSecret,
  toolDir,
  agentDir,
  sourceUrl,
  bundleBase64,
  keepExistingTool,
}) {
  const safeTag = shellEscapeSingle(vpsTag);
  const safeHub = shellEscapeSingle(hubUrl.replace(/\/+$/, ''));
  const safeSecret = shellEscapeSingle(agentSecret);
  const safeToolDir = shellEscapeSingle(toolDir || '/root/streambadge');
  const safeAgentDir = shellEscapeSingle(agentDir || '/opt/streamfarm-agent');
  const safeSource = shellEscapeSingle(sourceUrl || '');
  const keepFlag = keepExistingTool ? '1' : '0';

  return `set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
VPS_TAG=${safeTag}
HUB_URL=${safeHub}
AGENT_SECRET=${safeSecret}
TOOL_DIR=${safeToolDir}
AGENT_DIR=${safeAgentDir}
SOURCE_URL=${safeSource}
KEEP_EXISTING=${keepFlag}

echo "[1/6] Kiem tra Internet tren VPS..."
EXT_IP="$(curl -fsS --max-time 8 https://api.ipify.org || true)"
if [ -z "$EXT_IP" ]; then
  echo "[LOI] VPS chua co mang Internet! Hay mo VNC Console va go lenh: changeip truoc khi bam cai."
  exit 1
fi
echo "[OK] VPS da co mang Internet (IP: $EXT_IP)"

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
  apt-get install -y curl ca-certificates gnupg git unzip tar
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y nodejs
fi
echo "[OK] Node $(node -v) | npm $(npm -v)"

echo "[4/6] Chuan bi thu muc StreamFarming tai $TOOL_DIR..."
mkdir -p "$TOOL_DIR"
NEED_INSTALL_TOOL=0
if [ -n "$SOURCE_URL" ] && [ "$KEEP_EXISTING" != "1" -o ! -f "$TOOL_DIR/package.json" ]; then
  if echo "$SOURCE_URL" | grep -Eq '\\.tar\\.gz(\\?.*)?$|\\.tgz(\\?.*)?$'; then
    curl -fsSL "$SOURCE_URL" -o /tmp/sf_src.tar.gz
    tar -xzf /tmp/sf_src.tar.gz -C "$TOOL_DIR"
    rm -f /tmp/sf_src.tar.gz
  else
    if [ -d "$TOOL_DIR/.git" ]; then
      git -C "$TOOL_DIR" pull --ff-only || true
    else
      rm -rf "$TOOL_DIR"
      git clone --depth 1 "$SOURCE_URL" "$TOOL_DIR"
    fi
  fi
  NEED_INSTALL_TOOL=1
elif [ ! -f "$TOOL_DIR/package.json" ]; then
  echo "[INFO] VPS moi trang -> Tu dong tai goi StreamFarming rieng tu tu Host ($HUB_URL)..."
  if curl -fsSL -H "X-Agent-Secret: $AGENT_SECRET" "$HUB_URL/install/streambadge.tar.gz?tag=$VPS_TAG" -o /tmp/sf_builtin_src.tar.gz; then
    tar -xzf /tmp/sf_builtin_src.tar.gz -C "$TOOL_DIR"
    rm -f /tmp/sf_builtin_src.tar.gz
    NEED_INSTALL_TOOL=1
  else
    echo "[CANH BAO] Khong tai duoc goi StreamFarming tich hop tu Host. Van tiep tuc cai VPS Agent."
  fi
else
  echo "[OK] Giu nguyen source & .env StreamFarming san co tai $TOOL_DIR."
fi

if [ "$NEED_INSTALL_TOOL" = "1" ] && [ -f "$TOOL_DIR/package.json" ]; then
  export NODE_OPTIONS="--max-old-space-size=384"
  (
    cd "$TOOL_DIR"
    npm install --no-audit --no-fund --prefer-offline
    if grep -q '"@dank074/discord-video-stream"' package.json; then
      if ! node -e 'import("@lng2004/node-datachannel").then(() => process.exit(0)).catch(() => process.exit(1))' >/dev/null 2>&1; then
        echo "[INFO] Ap dung ban tuong thich @lng2004/node-datachannel cho Ubuntu 22.04..."
        npm install --no-save --no-audit --no-fund @lng2004/node-datachannel@0.32.0-20260202
        rm -rf node_modules/@dank074/discord-video-stream/node_modules/@lng2004/node-datachannel
        MJS="node_modules/@lng2004/node-datachannel/dist/esm/lib/index.mjs"
        if [ -f "$MJS" ] && ! grep -q "VP8RtpPacketizer" "$MJS"; then
          printf '\\nexport { RtpPacketizer as VP8RtpPacketizer, RtpPacketizer as VP9RtpPacketizer };\\n' >> "$MJS"
        fi
      fi
    fi
    if grep -q '"build:vps"' package.json && [ ! -f dist/index.js ]; then
      npx --yes esbuild src/index.ts --bundle --splitting --platform=node --format=esm --packages=external --outdir=dist || true
    fi
    if [ ! -f .env ] && [ -f .env.example ]; then
      cp .env.example .env
      chmod 600 .env
    fi
  )
fi

if command -v pm2 >/dev/null 2>&1; then
  pm2 delete streambadge >/dev/null 2>&1 || true
  pm2 save >/dev/null 2>&1 || true
fi

echo "[5/6] Nap bo source VPS Agent sieu nhe (<32MB heap) vao $AGENT_DIR..."
mkdir -p "$AGENT_DIR/src"
cat <<'__SF_BUNDLE_EOF__' | base64 -d > /tmp/sf_agent_bundle_ssh.json
${bundleBase64}
__SF_BUNDLE_EOF__

AGENT_DIR="$AGENT_DIR" node -e '
const fs = require("fs");
const path = require("path");
const files = JSON.parse(fs.readFileSync("/tmp/sf_agent_bundle_ssh.json", "utf8"));
for (const [rel, content] of Object.entries(files)) {
  const dest = path.resolve(process.env.AGENT_DIR, rel);
  if (!dest.startsWith(path.resolve(process.env.AGENT_DIR))) throw new Error("Unsafe path");
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, content, "utf8");
}
'
rm -f /tmp/sf_agent_bundle_ssh.json

(cd "$AGENT_DIR" && npm install --omit=dev --no-audit --no-fund)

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

function provisionVpsOverSsh({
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
  onLog,
}) {
  return new Promise((resolve) => {
    let target;
    try {
      target = parseSshTarget(hostPort, port);
    } catch (err) {
      return resolve({ ok: false, error: err.message, logs: [] });
    }

    const cleanUser = String(username || 'root').trim();
    const cleanPass = String(password || '');
    if (!cleanPass) {
      return resolve({ ok: false, error: 'Vui lòng nhập Mật khẩu SSH để kết nối.', logs: [] });
    }

    let bundleBase64;
    try {
      const files = readAgentSourceBundle(vpsAgentDir);
      bundleBase64 = Buffer.from(JSON.stringify(files), 'utf8').toString('base64');
    } catch (err) {
      return resolve({ ok: false, error: err.message, logs: [] });
    }

    const script = buildRemoteProvisionScript({
      vpsTag,
      hubUrl,
      agentSecret,
      toolDir,
      agentDir,
      sourceUrl,
      bundleBase64,
      keepExistingTool,
    });

    const conn = new SshClient();
    const logs = [];
    let settled = false;

    const pushLog = (line) => {
      const clean = redactSecrets(String(line || '').replace(/\r/g, ''), [cleanPass, agentSecret]);
      if (!clean.trim()) return;
      logs.push(clean);
      if (logs.length > 250) logs.shift();
      if (typeof onLog === 'function') onLog(clean);
    };

    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(overallTimer);
      try {
        conn.end();
      } catch {
        // ignore
      }
      resolve({ ...result, logs });
    };

    const overallTimer = setTimeout(() => {
      pushLog('[LOI] Quá thời gian cài đặt SSH (180 giây).');
      finish({ ok: false, error: 'Quá thời gian cài đặt qua SSH (180s).' });
    }, 180000);

    conn.on('ready', () => {
      pushLog(`[SSH] Đã kết nối tới ${target.host}:${target.port} (${cleanUser}). Đang tự động cài đặt...`);
      conn.exec('bash -s', (err, stream) => {
        if (err) {
          return finish({ ok: false, error: `Không thể chạy bash trên VPS: ${err.message}` });
        }

        const attachChunker = (readable) => {
          let rem = '';
          readable.on('data', (chunk) => {
            rem += chunk.toString('utf8');
            const parts = rem.split('\n');
            rem = parts.pop() || '';
            for (const p of parts) pushLog(p);
          });
          readable.on('end', () => {
            if (rem.trim()) pushLog(rem);
          });
        };

        attachChunker(stream);
        attachChunker(stream.stderr);

        stream.on('close', (code) => {
          if (code === 0) {
            finish({ ok: true, message: `Đã cài tự động VPS Agent [${vpsTag}] qua SSH thành công!` });
          } else {
            finish({
              ok: false,
              error: `Script cài đặt trên VPS kết thúc với mã lỗi ${code}. Xem log chi tiết bên dưới.`,
            });
          }
        });

        stream.end(script);
      });
    });

    conn.on('error', (err) => {
      const msg = redactSecrets(err.message || 'Lỗi kết nối SSH', [cleanPass]);
      pushLog(`[SSH ERR] ${msg}`);
      finish({ ok: false, error: `Kết nối SSH thất bại (${target.host}:${target.port}): ${msg}` });
    });

    conn.connect({
      host: target.host,
      port: target.port,
      username: cleanUser,
      password: cleanPass,
      readyTimeout: 15000,
      keepaliveInterval: 10000,
    });
  });
}

module.exports = {
  parseSshTarget,
  provisionVpsOverSsh,
};
