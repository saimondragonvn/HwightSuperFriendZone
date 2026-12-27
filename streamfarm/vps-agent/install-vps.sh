#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_SUSPEND=1

# ============================================================================
# 1-CLICK SETUP CHO VPS 15K (UBUNTU 22.04+ / 512MB RAM)
# Cai dat co lap: Swap 1.5GB + Node 22 + StreamFarming + VPS Agent (<40MB RAM)
# ============================================================================

VPS_TAG=""
HUB_URL=""
AGENT_SECRET=""
SOURCE_URL=""
TOOL_DIR="/root/streambadge"
AGENT_DIR="/opt/streamfarm-agent"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --tag) VPS_TAG="${2:-}"; shift 2 ;;
    --hub) HUB_URL="${2:-}"; shift 2 ;;
    --secret) AGENT_SECRET="${2:-}"; shift 2 ;;
    --source) SOURCE_URL="${2:-}"; shift 2 ;;
    --tool-dir) TOOL_DIR="${2:-/root/streambadge}"; shift 2 ;;
    --agent-dir) AGENT_DIR="${2:-/opt/streamfarm-agent}"; shift 2 ;;
    *) echo "[WARN] Bo qua tham so khong xac dinh: $1"; shift ;;
  esac
done

HUB_URL="${HUB_URL%/}"

if [ -z "$VPS_TAG" ] || [ -z "$HUB_URL" ] || [ -z "$AGENT_SECRET" ]; then
  echo "[LOI] Thieu tham so bat buoc: --tag <VPS_TAG> --hub <HUB_URL> --secret <AGENT_SECRET>"
  exit 1
fi

echo "============================================================"
echo "  1-CLICK SETUP STREAMFARMING + VPS AGENT [${VPS_TAG}]"
echo "============================================================"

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

# 1. Kiem tra Internet & tu dong changeip tim IP sach Discord (A-Z)
echo "[1/7] Kiem tra Internet & tu dong changeip tim IP sach Discord..."
CHANGEIP_BIN="$(find_changeip_bin)"
EXTERNAL_IP="$(get_ext_ip)"
if [ -z "$EXTERNAL_IP" ] && [ -n "$CHANGEIP_BIN" ]; then
  echo "[INFO] VPS moi chua co Internet -> Tu dong chay changeip (thu lan luot 1, 2, 3, 4)..."
  for CH in 1 2 3 4; do
    run_changeip_choice "$CHANGEIP_BIN" "$CH"
    sleep 4
    EXTERNAL_IP="$(get_ext_ip)"
    if [ -z "$EXTERNAL_IP" ]; then
      run_changeip_choice_pty "$CHANGEIP_BIN" "$CH"
      sleep 4
      EXTERNAL_IP="$(get_ext_ip)"
    fi
    if [ -n "$EXTERNAL_IP" ]; then
      echo "[OK] Da tu dong bat mang qua changeip (#${CH}) -> IP: ${EXTERNAL_IP}"
      break
    fi
  done
fi
if [ -z "$EXTERNAL_IP" ]; then
  echo "[LOI] VPS chua co Internet du da thu tu dong changeip! Hay kiem tra lai mang tren VNC Console."
  exit 1
fi
DC_CODE="$(check_discord_gateway_http)"
if [ "$DC_CODE" = "200" ]; then
  echo "[OK] IP hien tai cua VPS: ${EXTERNAL_IP} & SACH voi Discord API (HTTP 200)!"
elif [ -n "$CHANGEIP_BIN" ]; then
  echo "[WARN] IP hien tai (${EXTERNAL_IP}) bi Discord/Cloudflare chan (HTTP ${DC_CODE}) -> Tu dong chay changeip tim IP sach..."
  OLD_IP="$EXTERNAL_IP"
  for CH in 1 2 3 4; do
    run_changeip_choice "$CHANGEIP_BIN" "$CH"
    sleep 4
    NEW_IP="$(get_ext_ip)"
    if [ -z "$NEW_IP" ] || [ "$NEW_IP" = "$OLD_IP" ]; then
      run_changeip_choice_pty "$CHANGEIP_BIN" "$CH"
      sleep 4
      NEW_IP="$(get_ext_ip)"
    fi
    if [ -n "$NEW_IP" ]; then
      EXTERNAL_IP="$NEW_IP"
      DC_CODE="$(check_discord_gateway_http)"
      if [ "$DC_CODE" = "200" ]; then
        echo "[OK] Da tu dong xoay sang IP sach Discord: ${EXTERNAL_IP} (chon #${CH}, HTTP 200)!"
        break
      else
        echo "[WARN] Chon #${CH} -> IP ${EXTERNAL_IP} van dinh Discord HTTP ${DC_CODE}, thu nha mang tiep theo..."
      fi
    fi
  done
  if [ "$DC_CODE" != "200" ]; then
    echo "[WARN] IP ${EXTERNAL_IP} hien van nhan HTTP ${DC_CODE} tu Discord — van tiep tuc cai dat, VPS Agent se tu xoay IP tiep."
  fi
else
  echo "[OK] IP hien tai cua VPS: ${EXTERNAL_IP} (Discord HTTP: ${DC_CODE})"
fi

# 2. Tao 1.5GB Swap RAM (bat buoc cho VPS 15k-16k 512MB RAM; an toan neu la container LXC/OpenVZ)
echo "[2/7] Kiem tra & bat Swap RAM 1.5GB..."
if [ -z "$(swapon --show 2>/dev/null || true)" ]; then
  SWAP_OK=0
  if [ ! -f /swapfile ]; then
    (fallocate -l 1536M /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=1536 status=none) && chmod 600 /swapfile && mkswap /swapfile >/dev/null 2>&1 || true
  fi
  if [ -f /swapfile ] && swapon /swapfile 2>/dev/null; then
    SWAP_OK=1
    if ! grep -q '^/swapfile ' /etc/fstab; then
      echo '/swapfile none swap sw 0 0' >> /etc/fstab
    fi
    echo "[OK] Da kich hoat 1.5GB Swap RAM."
  else
    rm -f /swapfile 2>/dev/null || true
    echo "[WARN] VPS NAT (LXC/OpenVZ) khong cho phep tao swapfile -> Tu dong chuyen sang che do Ultra-Low-RAM (128MB heap)!"
  fi
else
  echo "[OK] He thong da co san Swap."
fi

# 3. Cai dat Node.js 22 LTS & cong cu co ban
echo "[3/7] Kiem tra Node.js 22 LTS..."
if ! command -v node >/dev/null 2>&1 || [ "$(node -v | sed 's/v//' | cut -d. -f1)" -lt 20 ]; then
  apt-get update -y
  apt-get install -y --no-install-recommends curl ca-certificates gnupg git unzip tar
  curl -fsSL --connect-timeout 15 --max-time 60 https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y --no-install-recommends nodejs
fi
echo "[OK] Node: $(node -v) | npm: $(npm -v)"

# 4. Cai dat / cap nhat source StreamFarming (neu truyen --source)
echo "[4/7] Chuan bi source StreamFarming tai ${TOOL_DIR}..."
mkdir -p "$TOOL_DIR"

if [ -n "$SOURCE_URL" ]; then
  if echo "$SOURCE_URL" | grep -Eq '\.tar\.gz(\?.*)?$|\.tgz(\?.*)?$'; then
    TMP_TAR="/tmp/streamfarming_src.tar.gz"
    curl -fsSL --connect-timeout 15 --max-time 90 "$SOURCE_URL" -o "$TMP_TAR"
    tar -xzf "$TMP_TAR" -C "$TOOL_DIR"
    rm -f "$TMP_TAR"
  else
    if [ -d "${TOOL_DIR}/.git" ]; then
      git -C "$TOOL_DIR" pull --ff-only || true
    else
      rm -rf "$TOOL_DIR"
      git clone --depth 1 "$SOURCE_URL" "$TOOL_DIR"
    fi
  fi
elif [ ! -f "${TOOL_DIR}/package.json" ]; then
  echo "[INFO] VPS moi trang -> Tu dong tai goi StreamFarming rieng tu tu Host (${HUB_URL})..."
  TMP_TAR="/tmp/sf_builtin_src.tar.gz"
  if curl -fsSL --connect-timeout 15 --max-time 90 -H "X-Agent-Secret: ${AGENT_SECRET}" "${HUB_URL}/install/streambadge.tar.gz?tag=${VPS_TAG}" -o "$TMP_TAR"; then
    tar -xzf "$TMP_TAR" -C "$TOOL_DIR"
    rm -f "$TMP_TAR"
    echo "[OK] Da tai & giai nen source StreamFarming vao ${TOOL_DIR}."
  fi
fi

if [ -f "${TOOL_DIR}/package.json" ]; then
  echo "[INFO] Dang cai dependencies cho StreamFarming (bo devDeps, gioi han RAM cho VPS 15k)..."
  export NODE_OPTIONS="--max-old-space-size=384"
  (
    cd "$TOOL_DIR"
    npm install --omit=dev --no-audit --no-fund --prefer-offline --maxsockets=4
    echo "[OK] Da cai xong thu vien npm co ban."
    # Tu dong fix @lng2004/node-datachannel cho Ubuntu 22.04 GLIBC < 2.38
    if grep -q '"@dank074/discord-video-stream"' package.json; then
      if ! node -e 'import("@lng2004/node-datachannel").then(() => process.exit(0)).catch(() => process.exit(1))' >/dev/null 2>&1; then
        echo "[INFO] Ap dung ban tuong thich @lng2004/node-datachannel cho Ubuntu 22.04..."
        npm install --no-save --no-audit --no-fund --maxsockets=4 @lng2004/node-datachannel@0.32.0-20260202
        rm -rf node_modules/@dank074/discord-video-stream/node_modules/@lng2004/node-datachannel
        MJS="node_modules/@lng2004/node-datachannel/dist/esm/lib/index.mjs"
        if [ -f "$MJS" ] && ! grep -q "VP8RtpPacketizer" "$MJS"; then
          printf '\nexport { RtpPacketizer as VP8RtpPacketizer, RtpPacketizer as VP9RtpPacketizer };\n' >> "$MJS"
        fi
      fi
    fi
    # Build ban gon dist/index.js neu co script build:vps (giam manh RAM so voi tsx)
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
else
  echo "[CANH BAO] Chua thay ${TOOL_DIR}/package.json. Hay upload source StreamFarming vao ${TOOL_DIR} (hoac truyen --source)."
fi

# Chuyen quyen giam sat cho VPS Agent (tat PM2 streambadge cu de tranh chay trung 2 tien trinh tren VPS 512MB)
if command -v pm2 >/dev/null 2>&1; then
  pm2 delete streambadge >/dev/null 2>&1 || true
  pm2 save >/dev/null 2>&1 || true
fi

# 5. Tai goi VPS Agent sieu nhe tu Central Host (xac thuc bang X-Agent-Secret header)
echo "[5/7] Tai va cai dat VPS Agent sieu nhe tai ${AGENT_DIR}..."
mkdir -p "${AGENT_DIR}/src"

TMP_BUNDLE="/tmp/sf_agent_bundle.json"
curl -fsSL \
  -H "X-Agent-Secret: ${AGENT_SECRET}" \
  "${HUB_URL}/install/agent-bundle.json?tag=${VPS_TAG}" \
  -o "$TMP_BUNDLE"

AGENT_DIR="$AGENT_DIR" TMP_BUNDLE="$TMP_BUNDLE" node -e '
const fs = require("fs");
const path = require("path");
const bundle = JSON.parse(fs.readFileSync(process.env.TMP_BUNDLE, "utf8"));
if (!bundle.ok || !bundle.files) throw new Error("Bundle khong hop le");
for (const [rel, content] of Object.entries(bundle.files)) {
  const dest = path.resolve(process.env.AGENT_DIR, rel);
  if (!dest.startsWith(path.resolve(process.env.AGENT_DIR))) throw new Error("Duong dan khong an toan");
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, content, "utf8");
}
'
rm -f "$TMP_BUNDLE"

(
  cd "$AGENT_DIR"
  npm install --omit=dev --no-audit --no-fund --maxsockets=4
)

# 6. Tao agent.config.json co lap (chmod 600) — toi uu dac biet cho VPS VN IP NAT 512MB RAM
echo "[6/7] Ghi cau hinh co lap ${AGENT_DIR}/agent.config.json (chmod 600)..."
TOTAL_RAM_MB="$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 512)"
TOOL_HEAP_MB="160"
if [ "$TOTAL_RAM_MB" -le 600 ]; then
  TOOL_HEAP_MB="128"
fi
TOOL_ARGS_JSON="[\"--max-old-space-size=${TOOL_HEAP_MB}\", \"dist/index.js\"]"
if [ ! -f "${TOOL_DIR}/dist/index.js" ] && [ -f "${TOOL_DIR}/src/index.ts" ]; then
  TOOL_ARGS_JSON="[\"--max-old-space-size=256\", \"./node_modules/tsx/dist/cli.mjs\", \"src/index.ts\"]"
fi

VPS_TAG="$VPS_TAG" HUB_URL="$HUB_URL" AGENT_SECRET="$AGENT_SECRET" TOOL_DIR="$TOOL_DIR" TOOL_ARGS_JSON="$TOOL_ARGS_JSON" AGENT_DIR="$AGENT_DIR" node -e '
const fs = require("fs");
const path = require("path");
const example = JSON.parse(fs.readFileSync(path.join(process.env.AGENT_DIR, "agent.config.example.json"), "utf8"));
const cfg = {
  ...example,
  vpsTag: process.env.VPS_TAG,
  hubUrl: process.env.HUB_URL,
  agentSecret: process.env.AGENT_SECRET,
  toolDir: process.env.TOOL_DIR,
  toolCommand: "node",
  toolArgs: JSON.parse(process.env.TOOL_ARGS_JSON),
};
const outPath = path.join(process.env.AGENT_DIR, "agent.config.json");
fs.writeFileSync(outPath, JSON.stringify(cfg, null, 2) + "\n", { encoding: "utf8", mode: 0o600 });
fs.chmodSync(outPath, 0o600);
'

# 7. Dang ky systemd service tu dong chay 24/7 (khong ton RAM cho PM2 daemon!)
echo "[7/7] Dang ky & khoi chay systemd service streamfarm-agent..."
cat > /etc/systemd/system/streamfarm-agent.service <<EOF
[Unit]
Description=StreamFarming Lightweight VPS Agent (${VPS_TAG})
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${AGENT_DIR}
ExecStart=$(command -v node) --max-old-space-size=32 ${AGENT_DIR}/src/index.js
Restart=always
RestartSec=5
Environment=NODE_ENV=production
OOMPolicy=continue

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable streamfarm-agent.service
systemctl restart streamfarm-agent.service

echo "============================================================"
echo "  HOAN TAT 100%! VPS [${VPS_TAG}] DA KET NOI VE HOST TRUNG TAM"
echo "  - Xem trang thai Agent:  systemctl status streamfarm-agent"
echo "  - Xem log Agent:         journalctl -u streamfarm-agent -f"
echo "  - Tu gio khach chi can bam Panel Discord V2 de doi Token!"
echo "============================================================"
