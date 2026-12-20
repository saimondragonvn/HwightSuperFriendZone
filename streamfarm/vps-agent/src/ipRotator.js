'use strict';

const fs = require('fs');
const { spawn } = require('child_process');

async function fetchExternalIp(timeoutMs = 6000) {
  const endpoints = [
    'https://api.ipify.org',
    'https://ipv4.icanhazip.com',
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

function findChangeIpBinary() {
  const candidates = ['/usr/local/bin/changeip', '/usr/bin/changeip', '/sbin/changeip', '/bin/changeip'];
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return 'changeip';
}

function runShellCommandWithInput(cmdStr, stdinText = '', timeoutMs = 25000) {
  return new Promise((resolve) => {
    const isWin = process.platform === 'win32';
    const shell = isWin ? 'cmd.exe' : 'bash';
    const args = isWin ? ['/c', cmdStr] : ['-lc', cmdStr];

    let stdout = '';
    let stderr = '';
    let settled = false;

    const child = spawn(shell, args, {
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });

    const finish = (code, timedOut = false) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve({
        code,
        timedOut,
        output: `${stdout}\n${stderr}`.trim().slice(0, 1500),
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
      if (stdinText) {
        child.stdin.write(stdinText);
      }
      child.stdin.end();
    }
  });
}

async function inspectChangeIpMenu(customCommand = '') {
  const bin = customCommand || findChangeIpBinary();
  // Gửi EOF ngay để chỉ in ra menu chọn nhà mạng (không đổi IP thật nếu menu chờ chọn)
  const res = await runShellCommandWithInput(bin, '\n', 8000);
  return {
    ok: true,
    command: bin,
    output: res.output || '(Không có đầu ra từ lệnh changeip — kiểm tra VPS có cài sẵn changeip chưa)',
  };
}

async function rotateIpWithChangeIp({
  ispChoice = '',
  customCommand = '',
  timeoutMs = 25000,
} = {}) {
  const oldIp = await fetchExternalIp(5000);
  const cmd = String(customCommand || '').trim() || findChangeIpBinary();

  // Nếu người dùng truyền số chọn nhà mạng (VD: "1" = Viettel, "2" = FPT, "3" = VNPT)
  const choice = String(ispChoice || '').trim();
  const stdinPayload = choice ? `${choice}\n\n` : '1\n\n';

  const execRes = await runShellCommandWithInput(cmd, stdinPayload, timeoutMs);

  // Chờ 3 giây cho route/interface mạng trên VPS NAT cập nhật IP mới
  await new Promise((r) => setTimeout(r, 3000));
  const newIp = await fetchExternalIp(7000);

  const ipChanged = Boolean(oldIp && newIp && oldIp !== newIp);
  const ok = Boolean(newIp) && (ipChanged || execRes.code === 0);

  return {
    ok,
    oldIp: oldIp || 'N/A',
    newIp: newIp || 'N/A',
    ipChanged,
    exitCode: execRes.code,
    timedOut: execRes.timedOut,
    output: execRes.output,
    message: ipChanged
      ? `Đã xoay IP thành công: ${oldIp} -> ${newIp}`
      : newIp
      ? `Đã chạy lệnh ${cmd} (IP hiện tại: ${newIp}). Nếu menu changeip cần số chọn khác, hãy bấm 'Xem menu changeip' để nhập đúng số.`
      : `Đã chạy ${cmd} nhưng chưa lấy được IP mới (kiểm tra mạng VPS).`,
  };
}

module.exports = {
  fetchExternalIp,
  inspectChangeIpMenu,
  rotateIpWithChangeIp,
};
