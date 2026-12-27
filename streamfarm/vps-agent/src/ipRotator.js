'use strict';

const fs = require('fs');
const { spawn } = require('child_process');

async function fetchExternalIp(timeoutMs = 6000) {
  const endpoints = [
    'https://api.ipify.org',
    'https://ipv4.icanhazip.com',
    'https://ifconfig.me/ip',
  ];

  for (const url of endpoints) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(url, {
        signal: controller.signal,
        headers: { 'User-Agent': 'StreamFarming-Agent/1.0' },
      });
      if (res.ok) {
        const ip = (await res.text()).trim();
        if (/^\d{1,3}(\.\d{1,3}){3}$/.test(ip) || /^[0-9a-fA-F:]{4,}$/.test(ip)) {
          return ip;
        }
      }
    } catch {
      // try next endpoint
    } finally {
      clearTimeout(timer);
    }
  }
  return '';
}

/**
 * Kiểm tra xem IP hiện tại của VPS có sạch với Discord/Cloudflare không
 * bằng endpoint công khai /api/v9/gateway (KHÔNG gửi Token — tuyệt đối an toàn tài khoản).
 */
async function checkDiscordApiClean(timeoutMs = 8000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch('https://discord.com/api/v9/gateway', {
      method: 'GET',
      signal: controller.signal,
      headers: {
        'User-Agent':
          'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        Accept: 'application/json',
      },
    });
    const statusCode = res.status;
    const text = await res.text().catch(() => '');
    if (statusCode === 200 && text.includes('gateway.discord.gg')) {
      return { clean: true, statusCode, rateLimited: false, reason: 'HTTP 200 OK' };
    }
    if (statusCode === 429 || statusCode === 403 || /1015|cloudflare|rate limit/i.test(text)) {
      return {
        clean: false,
        statusCode,
        rateLimited: true,
        reason: `Discord/Cloudflare chặn IP (HTTP ${statusCode})`,
      };
    }
    return {
      clean: false,
      statusCode,
      rateLimited: false,
      reason: `Phản hồi bất thường từ Discord Gateway (HTTP ${statusCode})`,
    };
  } catch (err) {
    return {
      clean: false,
      statusCode: 0,
      rateLimited: false,
      networkError: true,
      reason: `Lỗi mạng khi kiểm tra Discord API (${err && err.message ? err.message : 'timeout'})`,
    };
  } finally {
    clearTimeout(timer);
  }
}

function findChangeIpBinary() {
  const candidates = [
    '/usr/local/bin/changeip',
    '/usr/bin/changeip',
    '/sbin/changeip',
    '/bin/changeip',
    '/root/changeip',
  ];
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return 'changeip';
}

function hasScriptPtyBinary() {
  if (process.platform === 'win32') return false;
  return fs.existsSync('/usr/bin/script') || fs.existsSync('/bin/script');
}

function stripAnsi(text) {
  return String(text || '').replace(/\x1b\[[0-9;]*[a-zA-Z]/g, '');
}

/**
 * Đọc các lựa chọn số (1, 2, 3...) từ output menu của lệnh changeip
 * (bỏ qua mục 0 / Thoát / Exit / Cancel).
 */
function parseChangeIpMenuChoices(menuOutput) {
  const clean = stripAnsi(menuOutput);
  const found = [];
  const seen = new Set();

  for (const rawLine of clean.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    if (/exit|thoat|thoát|cancel|huy|hủy|quit|quay lai|quay lại/i.test(line)) continue;

    // Khớp dạng: "1. Viettel", "[2] FPT", "3) VNPT", "4 - Random"
    const m = line.match(/^[\[\(]?\s*([1-9])\s*[\]\)\.\-:]\s*\S+/);
    if (m && !seen.has(m[1])) {
      seen.add(m[1]);
      found.push(m[1]);
    }
  }

  return found;
}

function runShellCommandWithInput(
  cmdStr,
  stdinText = '',
  timeoutMs = 25000,
  { usePty = false, inputDelayMs = 0 } = {}
) {
  return new Promise((resolve) => {
    const isWin = process.platform === 'win32';
    let shell;
    let args;

    if (isWin) {
      shell = 'cmd.exe';
      args = ['/c', cmdStr];
    } else if (usePty && hasScriptPtyBinary()) {
      shell = 'script';
      args = ['-qec', cmdStr, '/dev/null'];
    } else {
      shell = 'bash';
      args = ['-lc', cmdStr];
    }

    let stdout = '';
    let stderr = '';
    let settled = false;
    let inputSent = false;
    let inputTimer = null;

    const child = spawn(shell, args, {
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });

    const sendStdinNow = () => {
      if (inputSent || settled) return;
      inputSent = true;
      if (inputTimer) {
        clearTimeout(inputTimer);
        inputTimer = null;
      }
      if (!child.stdin || child.stdin.destroyed) return;
      try {
        if (stdinText) {
          child.stdin.write(stdinText);
        }
        // Chờ ngắn trước khi đóng stdin để tránh lệnh bash đang đọc nhiều bước bị EOF sớm
        setTimeout(() => {
          try {
            if (!settled && child.stdin && !child.stdin.destroyed) {
              child.stdin.end();
            }
          } catch {
            // ignore
          }
        }, 450);
      } catch {
        // ignore
      }
    };

    const finish = (code, timedOut = false) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (inputTimer) clearTimeout(inputTimer);
      resolve({
        code,
        timedOut,
        output: stripAnsi(`${stdout}\n${stderr}`).trim().slice(0, 1500),
      });
    };

    const timer = setTimeout(() => {
      try {
        child.kill('SIGKILL');
      } catch {
        // ignore
      }
      finish(-1, true);
    }, timeoutMs);

    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString('utf8');
      if (stdout.length > 4000) stdout = stdout.slice(-4000);
      // Nếu thấy dấu nhắc chọn menu -> gửi lựa chọn ngay sau 250ms thay vì gửi mù trước khi menu in xong
      if (
        !inputSent &&
        inputDelayMs > 0 &&
        /(chon|chọn|nhap|nhập|select|choice|option|enter|:\s*$|>\s*$)/i.test(stdout.slice(-200))
      ) {
        if (inputTimer) clearTimeout(inputTimer);
        inputTimer = setTimeout(sendStdinNow, 250);
      }
    });

    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString('utf8');
      if (stderr.length > 4000) stderr = stderr.slice(-4000);
    });

    child.on('error', (err) => {
      stderr += `\n${err.message}`;
      finish(-1, false);
    });

    child.on('close', (code) => {
      finish(code, false);
    });

    if (child.stdin) {
      child.stdin.on('error', () => {});
      if (inputDelayMs > 0) {
        inputTimer = setTimeout(sendStdinNow, inputDelayMs);
      } else {
        sendStdinNow();
      }
    }
  });
}

async function waitForExternalIpAfterRotate(previousIp = '', maxWaitMs = 9500) {
  const deadline = Date.now() + maxWaitMs;
  let lastValidIp = '';

  // Chờ ban đầu 2.5s để VPS NAT cập nhật route/PPPoE
  await new Promise((r) => setTimeout(r, Math.min(2500, maxWaitMs)));

  while (Date.now() < deadline) {
    const ip = await fetchExternalIp(3500);
    if (ip) {
      lastValidIp = ip;
      if (!previousIp || ip !== previousIp) {
        return ip;
      }
    }
    const left = deadline - Date.now();
    if (left <= 0) break;
    await new Promise((r) => setTimeout(r, Math.min(1500, left)));
  }

  return lastValidIp || (await fetchExternalIp(4000));
}

async function inspectChangeIpMenu(customCommand = '') {
  const bin = String(customCommand || '').trim() || findChangeIpBinary();
  // Gửi EOF sau khoảng ngắn để chỉ đọc menu chọn nhà mạng
  const res = await runShellCommandWithInput(bin, '\n', 8000, { inputDelayMs: 600 });
  const choices = parseChangeIpMenuChoices(res.output);
  return {
    ok: true,
    command: bin,
    choices,
    output: res.output || '(Không có đầu ra từ lệnh changeip — kiểm tra VPS có cài sẵn changeip chưa)',
  };
}

function buildChoiceRotationPlan({ preferredChoice = '', menuChoices = [], startCursor = 0 } = {}) {
  const base =
    Array.isArray(menuChoices) && menuChoices.length > 0 ? [...menuChoices] : ['1', '2', '3', '4'];
  const pref = String(preferredChoice || '').trim();

  // Xoay vòng bắt đầu từ startCursor để lần gọi sau không kẹt mãi ở lựa chọn cũ
  const offset = base.length > 0 ? Math.abs(Number(startCursor) || 0) % base.length : 0;
  const rotated = [...base.slice(offset), ...base.slice(0, offset)];

  const plan = [];
  const seen = new Set();
  const pushUnique = (c) => {
    if (c && !seen.has(c)) {
      seen.add(c);
      plan.push(c);
    }
  };

  if (pref && offset === 0) {
    pushUnique(pref);
  }
  for (const c of rotated) pushUnique(c);
  if (pref) pushUnique(pref);
  return plan;
}

async function rotateIpWithChangeIp({
  ispChoice = '',
  customCommand = '',
  timeoutMs = 25000,
  requireCleanDiscord = true,
  maxTries = 4,
  startCursor = 0,
  onProgress,
} = {}) {
  const notify = (msg) => {
    if (typeof onProgress === 'function' && msg) {
      onProgress(msg);
    }
  };

  const oldIp = await fetchExternalIp(5000);
  const cmd = String(customCommand || '').trim() || findChangeIpBinary();
  const cappedTries = Math.max(1, Math.min(6, Number(maxTries) || 4));

  // Thử đọc nhanh danh sách lựa chọn từ menu changeip (nếu có) để xoay đúng số nhà mạng
  let menuChoices = [];
  try {
    const inspected = await inspectChangeIpMenu(cmd);
    if (inspected && Array.isArray(inspected.choices)) {
      menuChoices = inspected.choices;
    }
  } catch {
    // ignore -> dùng fallback ['1','2','3','4']
  }

  const plan = buildChoiceRotationPlan({
    preferredChoice: ispChoice,
    menuChoices,
    startCursor,
  });

  let lastIp = oldIp || '';
  let lastExecRes = { code: -1, timedOut: false, output: '' };
  let lastDiscordCheck = { clean: false, statusCode: 0, reason: '' };
  let usedChoice = plan[0] || '1';
  let triesUsed = 0;

  for (let i = 0; i < Math.min(cappedTries, plan.length); i += 1) {
    const choice = plan[i];
    usedChoice = choice;
    triesUsed = i + 1;
    const stdinPayload = `${choice}\n\n`;

    notify(`[Auto-ChangeIP] Đang xoay IP bằng '${cmd}' (chọn #${choice}, lần ${triesUsed}/${Math.min(cappedTries, plan.length)})...`);

    // Lần thử chuẩn: chờ menu xuất hiện (hoặc tối đa 1.2s) rồi mới bơm lựa chọn vào stdin
    let execRes = await runShellCommandWithInput(cmd, stdinPayload, timeoutMs, {
      usePty: false,
      inputDelayMs: 1200,
    });
    let newIp = await waitForExternalIpAfterRotate(lastIp, 8500);

    // Nếu IP vẫn chưa đổi và trên Linux có lệnh `script` (PTY) -> thử chạy qua PTY (phòng script dùng /dev/tty)
    if (
      (!newIp || newIp === lastIp) &&
      hasScriptPtyBinary() &&
      process.platform !== 'win32'
    ) {
      notify(`[Auto-ChangeIP] Lựa chọn #${choice} chưa đổi IP qua stdin thường -> thử lại qua chế độ PTY...`);
      const ptyRes = await runShellCommandWithInput(cmd, stdinPayload, timeoutMs, {
        usePty: true,
        inputDelayMs: 1200,
      });
      if (ptyRes.output) execRes = ptyRes;
      newIp = await waitForExternalIpAfterRotate(lastIp, 8500);
    }

    lastExecRes = execRes;
    if (newIp) {
      lastIp = newIp;
    }

    const ipChangedNow = Boolean(oldIp && newIp && newIp !== oldIp);
    const hasInternet = Boolean(newIp);

    if (!hasInternet) {
      notify(`[Auto-ChangeIP] Chưa nhận được IP Internet sau khi chọn #${choice} — thử lựa chọn tiếp theo...`);
      continue;
    }

    if (requireCleanDiscord) {
      lastDiscordCheck = await checkDiscordApiClean(8000);
      if (lastDiscordCheck.clean) {
        const msg = ipChangedNow
          ? `Đã xoay sang IP sạch Discord (HTTP 200): ${oldIp} -> ${newIp} (chọn #${choice})`
          : `IP hiện tại (${newIp}) đã sạch với Discord (HTTP 200) sau khi chạy ${cmd} (#${choice})`;
        return {
          ok: true,
          oldIp: oldIp || 'N/A',
          newIp,
          ipChanged: ipChangedNow,
          discordClean: true,
          discordStatusCode: lastDiscordCheck.statusCode,
          usedChoice: choice,
          triesUsed,
          exitCode: execRes.code,
          timedOut: execRes.timedOut,
          output: execRes.output,
          message: msg,
        };
      }

      notify(
        `[Auto-ChangeIP] Chọn #${choice} -> IP ${newIp} (${ipChangedNow ? 'đã đổi IP' : 'trùng IP cũ'}) nhưng vẫn dính ${lastDiscordCheck.reason}. Tự thử nhà mạng tiếp theo...`
      );
    } else if (ipChangedNow || execRes.code === 0) {
      return {
        ok: true,
        oldIp: oldIp || 'N/A',
        newIp,
        ipChanged: ipChangedNow,
        discordClean: true,
        discordStatusCode: 200,
        usedChoice: choice,
        triesUsed,
        exitCode: execRes.code,
        timedOut: execRes.timedOut,
        output: execRes.output,
        message: ipChangedNow
          ? `Đã xoay IP thành công: ${oldIp} -> ${newIp} (chọn #${choice})`
          : `Đã chạy lệnh ${cmd} (IP hiện tại: ${newIp}).`,
      };
    }
  }

  const ipChanged = Boolean(oldIp && lastIp && oldIp !== lastIp);
  const failReason = !lastIp
    ? `Đã thử ${triesUsed} lựa chọn '${cmd}' nhưng VPS chưa có IP Internet.`
    : requireCleanDiscord && !lastDiscordCheck.clean
    ? `Đã thử ${triesUsed} lựa chọn '${cmd}' (IP hiện tại: ${lastIp}) nhưng vẫn bị ${lastDiscordCheck.reason}.`
    : `Đã chạy '${cmd}' (${triesUsed} lần) nhưng IP không đổi (${lastIp}).`;

  return {
    ok: false,
    oldIp: oldIp || 'N/A',
    newIp: lastIp || 'N/A',
    ipChanged,
    discordClean: Boolean(lastDiscordCheck.clean),
    discordStatusCode: lastDiscordCheck.statusCode || 0,
    usedChoice,
    triesUsed,
    exitCode: lastExecRes.code,
    timedOut: lastExecRes.timedOut,
    output: lastExecRes.output,
    message: failReason,
  };
}

module.exports = {
  fetchExternalIp,
  checkDiscordApiClean,
  parseChangeIpMenuChoices,
  buildChoiceRotationPlan,
  inspectChangeIpMenu,
  rotateIpWithChangeIp,
};
