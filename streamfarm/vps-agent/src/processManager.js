'use strict';

const fs = require('fs');
const { spawn } = require('child_process');
const { updateTokenFiles, resolveToolFile } = require('./tokenUpdater');
const { applyStreamConfigUpdate } = require('./streamConfigUpdater');
const { rotateIpWithChangeIp, inspectChangeIpMenu } = require('./ipRotator');

class ToolProcessManager {
  constructor({ config, detector, redactor, onLogLine, onStatusChange }) {
    this.config = config;
    this.detector = detector;
    this.redactor = redactor;
    this.onLogLine = onLogLine;
    this.onStatusChange = onStatusChange;

    this.child = null;
    this.status = 'STOPPED';
    this.lastError = '';
    this.accountTag = '';
    this.startedAtMs = 0;
    this.manualStop = false;
    this.restartTimer = null;
    this.crashTimestamps = [];

    this.maxBufferLines = Math.max(40, Math.min(500, Number(config.maxBufferLines) || 200));
    this.ringBuffer = [];
    this.pendingWaiters = new Set();
    this.lastIpRotateAtMs = 0;
    this.ipRotating = false;
  }

  getSnapshot() {
    return {
      status: this.status,
      lastError: this.lastError,
      accountTag: this.accountTag,
      toolPid: this.child && !this.child.killed ? this.child.pid : null,
      startedAtMs: this.startedAtMs,
    };
  }

  getRecentLines(count = 35) {
    const capped = Math.max(10, Math.min(40, Number(count) || 35));
    return this.ringBuffer.slice(-capped).map((entry) => this.redactor.redact(entry.line));
  }

  _getRecentErrorLine() {
    for (let i = this.ringBuffer.length - 1; i >= 0; i -= 1) {
      const item = this.ringBuffer[i];
      if (!item || !item.line) continue;
      if (item.isTokenDie || item.isError || /ERR|Error:|TypeError:|EADDRINUSE|PREFLIGHT/i.test(item.line)) {
        return item.line;
      }
    }
    return '';
  }

  _setStatus(nextStatus, reason = '') {
    const cleanReason = this.redactor.redact(reason || '').slice(0, 500);
    const changed = this.status !== nextStatus || (cleanReason && cleanReason !== this.lastError);
    this.status = nextStatus;
    if (cleanReason || nextStatus === 'RUNNING') {
      this.lastError = nextStatus === 'RUNNING' ? '' : cleanReason;
    }

    if (changed && this.onStatusChange) {
      this.onStatusChange({
        status: this.status,
        reason: this.lastError || cleanReason,
        accountTag: this.accountTag,
      });
    }

    for (const waiter of this.pendingWaiters) {
      waiter({ status: this.status, reason: this.lastError, accountTag: this.accountTag });
    }
  }

  _pushLine(rawLine, isStderr = false) {
    const trimmed = String(rawLine || '').replace(/\r$/, '');
    if (!trimmed) return;

    const cleanLine = this.redactor.redact(trimmed).slice(0, 1200);
    const inspected = this.detector.inspect(cleanLine);

    if (inspected.accountTag) {
      this.accountTag = inspected.accountTag;
    }

    const entry = {
      ts: new Date().toISOString(),
      level: isStderr && inspected.level === 'INFO' ? 'ERROR' : inspected.level,
      line: cleanLine,
      isError: inspected.isError || isStderr,
      isTokenDie: inspected.isTokenDie,
    };

    this.ringBuffer.push(entry);
    if (this.ringBuffer.length > this.maxBufferLines) {
      this.ringBuffer.splice(0, this.ringBuffer.length - this.maxBufferLines);
    }

    if (this.onLogLine) {
      this.onLogLine(entry);
    }

    if (inspected.isTokenDie) {
      this._setStatus('TOKEN_DIE', cleanLine);
    } else if (inspected.isRecovery) {
      this._setStatus('RUNNING', '');
    } else if (inspected.isError && this.status !== 'TOKEN_DIE') {
      this.lastError = cleanLine.slice(0, 500);
    }

    // Chỉ tự xoay IP theo sự kiện khi phát hiện Cloudflare / 429 / Captcha (có cooldown >= 30 phút, KHÔNG xoay định kỳ khi đang chạy ổn)
    if (inspected.isIpBlock && this.config.autoRotateIpOnBlock && !this.ipRotating) {
      const cooldownMs = Math.max(15, Number(this.config.rotateIpCooldownMinutes) || 30) * 60 * 1000;
      if (Date.now() - this.lastIpRotateAtMs >= cooldownMs) {
        this._pushLine(
          `[VPS-Agent] Phát hiện dấu hiệu Cloudflare/429/Captcha -> Kích hoạt xoay IP an toàn (cooldown ${Math.round(cooldownMs / 60000)} phút)...`
        );
        void this.rotateIpSafely({
          ispChoice: this.config.rotateIpChoice || '1',
          customCommand: this.config.rotateIpCommand || '',
          reason: 'auto_cloudflare_guard',
        });
      }
    }
  }

  _attachStream(stream, isStderr) {
    let remainder = '';
    stream.setEncoding('utf8');
    stream.on('data', (chunk) => {
      remainder += chunk;
      const lines = remainder.split('\n');
      remainder = lines.pop() || '';
      for (const line of lines) {
        this._pushLine(line, isStderr);
      }
    });
    stream.on('end', () => {
      if (remainder.trim()) {
        this._pushLine(remainder, isStderr);
        remainder = '';
      }
    });
  }

  start() {
    if (this.restartTimer) {
      clearTimeout(this.restartTimer);
      this.restartTimer = null;
    }

    if (this.child && this.child.exitCode === null && !this.child.killed) {
      return { ok: true, status: this.status, message: 'Tool StreamFarming đang chạy.' };
    }

    if (!fs.existsSync(this.config.toolDir)) {
      const err = `Không tìm thấy thư mục StreamFarming: ${this.config.toolDir}`;
      this._setStatus('ERROR', err);
      return { ok: false, error: err };
    }

    this.manualStop = false;
    const cmd = this.config.toolCommand || 'node';
    const args = Array.isArray(this.config.toolArgs) ? this.config.toolArgs : ['dist/index.js'];

    try {
      // Dùng stdin='pipe' (giống PM2) để process.stdin của child là Socket/Pipe có sẵn .unref()
      // (tránh lỗi "process.stdin.unref is not a function" trên các bản dist/index.js cũ)
      const child = spawn(cmd, args, {
        cwd: this.config.toolDir,
        env: { ...process.env },
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
      });

      if (child.stdin) {
        child.stdin.on('error', () => {});
      }

      this.child = child;
      this.startedAtMs = Date.now();
      this._setStatus('RUNNING', '');

      this._attachStream(child.stdout, false);
      this._attachStream(child.stderr, true);

      child.on('error', (err) => {
        if (this.child !== child) return;
        this.child = null;
        this.startedAtMs = 0;
        this._setStatus('ERROR', `Không thể khởi chạy tiến trình tool: ${err.message}`);
      });

      // Nghe 'close' (thay vì 'exit') để đảm bảo 100% stdout/stderr đã flush & phân tích xong trước khi chốt trạng thái
      child.on('close', (code, signal) => {
        if (this.child !== child) return;
        this.child = null;
        this.startedAtMs = 0;

        if (this.manualStop) {
          this._setStatus('STOPPED', '');
          return;
        }

        const realErr = this.lastError || this._getRecentErrorLine();

        // Exit code 42 của StreamFarming SafetyGuard = dừng khẩn do 4004 / Token Die -> KHÔNG tự restart vòng lặp
        if (this.status === 'TOKEN_DIE' || code === 42) {
          this._setStatus(
            'TOKEN_DIE',
            realErr || `Tiến trình dừng an toàn (exit=${code}) do Token Die / SafetyGuard.`
          );
          return;
        }

        const exitMsg = realErr
          ? `${realErr.slice(0, 320)} (code=${code ?? 'null'})`
          : `StreamFarming dừng đột ngột (code=${code ?? 'null'}, signal=${signal ?? 'none'}).`;
        this._setStatus('ERROR', exitMsg);
        this._scheduleCrashRestart();
      });

      return { ok: true, status: this.status, message: 'Đã khởi chạy StreamFarming.' };
    } catch (err) {
      this._setStatus('ERROR', `Lỗi spawn tiến trình: ${err.message}`);
      return { ok: false, error: err.message };
    }
  }

  _scheduleCrashRestart() {
    if (!this.config.autoRestartOnCrash || this.manualStop || this.status === 'TOKEN_DIE') {
      return;
    }

    const now = Date.now();
    const windowMs = Number(this.config.crashWindowMs) || 600000;
    const maxRestarts = Number(this.config.maxCrashRestartsPerWindow) || 5;

    this.crashTimestamps = this.crashTimestamps.filter((ts) => now - ts < windowMs);
    if (this.crashTimestamps.length >= maxRestarts) {
      this._setStatus(
        'ERROR',
        `Tool crash quá ${maxRestarts} lần trong ${Math.round(windowMs / 60000)} phút — tạm ngưng tự khởi động lại để bảo vệ VPS.`
      );
      return;
    }

    this.crashTimestamps.push(now);
    const delayMs = Math.min(30000, 4000 * Math.pow(2, this.crashTimestamps.length - 1));
    this._pushLine(
      `[VPS-Agent] Tự động khởi động lại StreamFarming sau ${Math.round(delayMs / 1000)}s (lần ${this.crashTimestamps.length}/${maxRestarts})...`
    );

    this.restartTimer = setTimeout(() => {
      this.restartTimer = null;
      if (!this.manualStop && this.status !== 'TOKEN_DIE') {
        this.start();
      }
    }, delayMs);
  }

  stop(graceMs = 6000) {
    if (this.restartTimer) {
      clearTimeout(this.restartTimer);
      this.restartTimer = null;
    }

    this.manualStop = true;
    const child = this.child;
    if (!child || child.exitCode !== null) {
      this.child = null;
      this.startedAtMs = 0;
      this._setStatus('STOPPED', '');
      return Promise.resolve({ ok: true, status: 'STOPPED', message: 'Tool đã dừng.' });
    }

    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(killTimer);
        if (this.child === child) {
          this.child = null;
          this.startedAtMs = 0;
        }
        this._setStatus('STOPPED', '');
        resolve({ ok: true, status: 'STOPPED', message: 'Đã dừng StreamFarming an toàn.' });
      };

      const killTimer = setTimeout(() => {
        try {
          child.kill('SIGKILL');
        } catch {
          // ignore
        }
        finish();
      }, graceMs);

      child.once('exit', finish);
      try {
        child.kill('SIGTERM');
      } catch {
        finish();
      }
    });
  }

  async restart() {
    this.crashTimestamps = [];
    await this.stop();
    await new Promise((r) => setTimeout(r, 400));
    const res = this.start();
    if (!res.ok) return res;
    return {
      ok: true,
      status: this.status,
      message: 'Đã khởi động lại StreamFarming thành công.',
    };
  }

  async updateTokenAndRestart({ mainToken, altToken = '' }) {
    // Đăng ký token mới vào bộ lọc che ẩn trước khi ghi xuống ổ đĩa
    this.redactor.addSecret(mainToken);
    if (altToken) this.redactor.addSecret(altToken);

    await this.stop();
    await new Promise((r) => setTimeout(r, 400));

    try {
      updateTokenFiles(this.config, { mainToken, altToken });
    } catch (err) {
      return {
        ok: false,
        status: this.status,
        error: this.redactor.redact(err.message),
      };
    }

    this.lastError = '';
    this.accountTag = '';
    this.crashTimestamps = [];
    const startRes = this.start();
    if (!startRes.ok) {
      return startRes;
    }

    // Chờ ngắn (tối đa 4s) xem Preflight Check của StreamFarming có báo Token Die ngay lập tức không
    const earlyResult = await new Promise((resolve) => {
      let settled = false;
      const done = (val) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        this.pendingWaiters.delete(listener);
        resolve(val);
      };

      const listener = (evt) => {
        if (evt.status === 'TOKEN_DIE') {
          done({ ok: false, status: 'TOKEN_DIE', error: evt.reason || 'Token mới bị từ chối (HTTP 401).' });
        } else if (evt.accountTag) {
          done({
            ok: true,
            status: 'RUNNING',
            accountTag: evt.accountTag,
            message: 'Đã ghi Token mới, xóa session cũ và đăng nhập thành công!',
          });
        }
      };

      this.pendingWaiters.add(listener);
      const timer = setTimeout(() => {
        if (this.status === 'TOKEN_DIE') {
          done({ ok: false, status: 'TOKEN_DIE', error: this.lastError || 'Token mới bị từ chối.' });
        } else if (this.status === 'ERROR') {
          done({ ok: false, status: 'ERROR', error: this.lastError || 'Tool báo lỗi khi khởi động lại.' });
        } else {
          done({
            ok: true,
            status: this.status,
            accountTag: this.accountTag,
            message: 'Đã ghi Token mới, xóa session cũ và khởi động lại StreamFarming.',
          });
        }
      }, 3500);
    });

    return earlyResult;
  }

  async updateStreamConfigAndRestart(payload = {}) {
    const shouldRestart = payload.restart !== false;
    if (shouldRestart) {
      await this.stop();
    }

    let applied;
    try {
      applied = await applyStreamConfigUpdate(this.config, payload);
    } catch (err) {
      if (shouldRestart) {
        this.start();
      }
      return {
        ok: false,
        status: this.status,
        error: this.redactor.redact(err.message),
      };
    }

    if (shouldRestart) {
      this.crashTimestamps = [];
      const startRes = this.start();
      if (!startRes.ok) {
        return startRes;
      }
    }

    return {
      ok: true,
      status: this.status,
      savedImageRelPath: applied.savedImageRelPath || '',
      message: `Đã áp dụng cấu hình Stream (${applied.summary})${shouldRestart ? ' và khởi động lại tool.' : '.'}`,
    };
  }

  async rotateIpSafely({ ispChoice = '', customCommand = '', dryRun = false } = {}) {
    if (dryRun) {
      const inspected = await inspectChangeIpMenu(customCommand || this.config.rotateIpCommand || '');
      return {
        ...inspected,
        output: this.redactor.redact(inspected.output),
      };
    }

    if (this.ipRotating) {
      return { ok: false, error: 'Đang trong tiến trình xoay IP, vui lòng đợi vài giây.' };
    }

    this.ipRotating = true;
    this.lastIpRotateAtMs = Date.now();
    try {
      // 1. Dừng an toàn StreamFarming trước khi đổi IP để không gây đứt/lặp reconnect Discord (chống Reset Password!)
      await this.stop();
      await new Promise((r) => setTimeout(r, 400));

      // 2. Xóa session cũ vì đổi IP mới sẽ bắt đầu phiên sạch
      const sessionPath = resolveToolFile(
        this.config.toolDir,
        this.config.sessionFileToClear || 'data/sessions.json'
      );
      if (sessionPath && fs.existsSync(sessionPath)) {
        try {
          fs.unlinkSync(sessionPath);
        } catch {
          // ignore
        }
      }

      // 3. Chạy lệnh changeip của nhà cung cấp VPS
      const rotRes = await rotateIpWithChangeIp({
        ispChoice: ispChoice || this.config.rotateIpChoice || '1',
        customCommand: customCommand || this.config.rotateIpCommand || '',
      });

      this._pushLine(`[VPS-Agent] ${this.redactor.redact(rotRes.message)}`);

      // 4. Bật lại StreamFarming trên IP dân cư mới
      this.crashTimestamps = [];
      this.start();

      return {
        ...rotRes,
        status: this.status,
        output: this.redactor.redact(rotRes.output || ''),
      };
    } catch (err) {
      this.start();
      return {
        ok: false,
        status: this.status,
        error: this.redactor.redact(err.message),
      };
    } finally {
      this.ipRotating = false;
    }
  }
}

module.exports = { ToolProcessManager };
