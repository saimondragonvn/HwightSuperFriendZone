'use strict';

(() => {
  const $ = (id) => document.getElementById(id);

  const state = {
    node: null,
    activeTab: 'qr',
    qrSessionId: '',
    qrExpiresAt: 0,
    qrPollTimer: null,
    qrTickTimer: null,
    qrAutoStarted: false,
    mfaSessionId: '',
    mfaMethod: 'totp',
    mfaMethods: { totp: true, sms: false, backup: true, webauthn: false },
  };

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function showAlert(msg, kind = 'error') {
    const el = $('portal-alert');
    if (!msg) {
      el.classList.add('hidden');
      el.textContent = '';
      return;
    }
    el.className = `inline-alert ${kind}`;
    el.textContent = msg;
    el.classList.remove('hidden');
  }

  function showExpired(msg) {
    stopQrPolling();
    $('portal-app-view').classList.add('hidden');
    $('portal-expired-view').classList.remove('hidden');
    if (msg) $('portal-expired-msg').textContent = msg;
  }

  function formatStatusLabel(status) {
    switch (String(status || '').toUpperCase()) {
      case 'RUNNING': return 'ĐANG CHẠY';
      case 'TOKEN_DIE': return 'TOKEN DIE';
      case 'ERROR': return 'ĐANG LỖI';
      case 'STOPPED': return 'TẠM DỪNG';
      default: return 'OFFLINE';
    }
  }

  function formatCountdown(msRemain) {
    const sec = Math.max(0, Math.floor(msRemain / 1000));
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  }

  function renderNode(node) {
    if (!node) return;
    state.node = node;
    $('portal-vps-tag').textContent = node.vps_tag || '--';

    const badge = $('portal-status-badge');
    const cls = String(node.status || 'OFFLINE').toLowerCase();
    badge.className = `status-badge ${cls}`;
    badge.textContent = formatStatusLabel(node.status);

    $('portal-account-tag').textContent = node.account_tag || 'Chưa nhận diện';
    $('portal-external-ip').textContent = node.external_ip || 'Chưa nhận diện';

    if (node.expires_at) {
      const p = node.expires_at.split('-');
      const vnDate = p.length === 3 ? `${p[2]}/${p[1]}/${p[0]}` : node.expires_at;
      const d = node.days_left;
      $('portal-expiry').textContent = d !== null && d !== undefined ? `${vnDate} (${d} ngày)` : vnDate;
    } else {
      $('portal-expiry').textContent = 'Chưa cập nhật';
    }

    if (node.portal_expires_at) {
      const exp = new Date(node.portal_expires_at);
      $('portal-link-expiry').textContent = Number.isNaN(exp.getTime())
        ? '--'
        : exp.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', hour12: false });
    }

    $('portal-role-wrap').classList.toggle('hidden', !node.stream_enabled);
    $('portal-expired-view').classList.add('hidden');
    $('portal-app-view').classList.remove('hidden');
  }

  function stopQrPolling() {
    if (state.qrPollTimer) {
      clearInterval(state.qrPollTimer);
      state.qrPollTimer = null;
    }
    if (state.qrTickTimer) {
      clearInterval(state.qrTickTimer);
      state.qrTickTimer = null;
    }
  }

  function setQrOverlay(htmlOrText, dimmed = true, show = true) {
    const box = $('portal-qr-box');
    const ov = $('portal-qr-overlay');
    box.classList.toggle('is-dimmed', Boolean(dimmed));
    ov.classList.toggle('hidden', !show);
    if (show) {
      ov.innerHTML = htmlOrText;
    }
  }

  function switchTab(name) {
    state.activeTab = name;
    document.querySelectorAll('.portal-tab').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.ptab === name);
    });
    document.querySelectorAll('.portal-pane').forEach((pane) => {
      pane.classList.toggle('active', pane.id === `portal-pane-${name}`);
    });
    if (name === 'qr' && state.node && state.node.connected && !state.qrSessionId) {
      void startQrLogin();
    }
  }

  async function portalApi(url, options = {}) {
    const res = await fetch(url, {
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
    if (res.status === 401 && data.state === 'PORTAL_EXPIRED') {
      showExpired(data.error);
      const err = new Error(data.error || 'PORTAL_EXPIRED');
      err.expired = true;
      throw err;
    }
    return { status: res.status, data };
  }

  async function startQrLogin() {
    stopQrPolling();
    state.qrSessionId = '';
    showAlert('');
    $('portal-qr-refresh-btn').disabled = true;
    $('portal-qr-cancel-btn').classList.add('hidden');
    $('portal-qr-timer').textContent = '--:--';
    setQrOverlay('<span>Đang kết nối Discord tạo mã QR...</span>', true, true);

    try {
      const accountRole = $('portal-role-select').value || 'MAIN';
      const { data } = await portalApi('/api/portal/qr/start', {
        method: 'POST',
        body: JSON.stringify({ accountRole }),
      });
      if (data.node) renderNode(data.node);

      if (!data.ok || !data.qrSvg) {
        setQrOverlay('<span>Chưa tạo được mã QR</span>', true, true);
        showAlert(data.error || 'Không thể tạo mã QR Discord lúc này.', 'warn');
        return;
      }

      state.qrSessionId = data.qrSessionId;
      state.qrExpiresAt = Number(data.expiresAt) || Date.now() + 120000;
      $('portal-qr-svg-wrap').innerHTML = data.qrSvg;
      setQrOverlay('', false, false);
      $('portal-qr-cancel-btn').classList.remove('hidden');

      const updateTick = () => {
        const rem = state.qrExpiresAt - Date.now();
        $('portal-qr-timer').textContent = formatCountdown(rem);
        if (rem <= 0 && state.qrTickTimer) {
          clearInterval(state.qrTickTimer);
          state.qrTickTimer = null;
        }
      };
      updateTick();
      state.qrTickTimer = setInterval(updateTick, 1000);

      state.qrPollTimer = setInterval(() => void pollQrStatus(), 1800);
    } catch (err) {
      if (!err.expired) {
        setQrOverlay('<span>Lỗi tạo mã QR</span>', true, true);
        showAlert('Lỗi kết nối khi tạo mã QR Discord.', 'error');
      }
    } finally {
      $('portal-qr-refresh-btn').disabled = false;
    }
  }

  async function pollQrStatus() {
    if (!state.qrSessionId) return;
    try {
      const { data } = await portalApi(
        `/api/portal/qr/status?id=${encodeURIComponent(state.qrSessionId)}`
      );
      if (data.node) renderNode(data.node);

      const st = String(data.state || 'EXPIRED');
      if (st === 'WAITING_SCAN') {
        setQrOverlay('', false, false);
        return;
      }

      if (st === 'SCANNED') {
        const u = data.user || {};
        const avatarHtml = u.avatarUrl && /^https:\/\//i.test(u.avatarUrl)
          ? `<img class="qr-avatar" src="${escapeHtml(u.avatarUrl)}" alt="" />`
          : '';
        setQrOverlay(
          `${avatarHtml}<div><strong>${escapeHtml(u.username || 'Đã quét!')}</strong></div><div style="font-size:11.5px;color:#374151;">Bấm <strong>Đăng nhập</strong> trên điện thoại</div>`,
          true,
          true
        );
        showAlert(data.message || 'Đã quét mã QR! Hãy xác nhận trên App Discord điện thoại.', 'warn');
        return;
      }

      if (st === 'CONFIRMING') {
        setQrOverlay('<span>Đang hoàn tất đăng nhập trên VPS...</span>', true, true);
        return;
      }

      // Terminal states
      stopQrPolling();
      state.qrSessionId = '';
      $('portal-qr-cancel-btn').classList.add('hidden');
      $('portal-qr-timer').textContent = '0:00';

      if (st === 'SUCCESS') {
        setQrOverlay(
          `<div style="font-size:28px;">✅</div><div><strong>Đăng nhập thành công!</strong></div><div style="font-size:11.5px;color:#374151;">${escapeHtml(data.accountTag || '')}</div>`,
          true,
          true
        );
        showAlert(data.message || 'Đăng nhập bằng mã QR thành công! Tool đang khởi động lại trên VPS.', 'ok');
        setTimeout(() => void loadStatus(), 2500);
        return;
      }

      setQrOverlay(
        `<div><strong>${st === 'CANCELLED' ? 'Đã hủy mã QR' : st === 'EXPIRED' ? 'Mã QR đã hết hạn' : 'Chưa hoàn tất'}</strong></div><div style="font-size:11.5px;color:#374151;">Bấm "Tạo mã QR mới"</div>`,
        true,
        true
      );
      showAlert(data.error || 'Phiên mã QR đã kết thúc.', 'warn');
    } catch (err) {
      if (err.expired) stopQrPolling();
    }
  }

  async function cancelQrLogin() {
    const sid = state.qrSessionId;
    stopQrPolling();
    state.qrSessionId = '';
    $('portal-qr-cancel-btn').classList.add('hidden');
    if (sid) {
      try {
        await portalApi('/api/portal/qr/cancel', {
          method: 'POST',
          body: JSON.stringify({ qrSessionId: sid }),
        });
      } catch {
        // ignore
      }
    }
    setQrOverlay('<span>Đã hủy mã QR. Bấm "Tạo mã QR mới" để quét lại.</span>', true, true);
    $('portal-qr-timer').textContent = '--:--';
  }

  function setMfaMethod(method) {
    state.mfaMethod = method;
    document.querySelectorAll('.mfa-method-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.mfaMethod === method);
    });
    const codeInput = $('portal-mfa-code');
    const label = $('portal-mfa-label');
    if (method === 'backup') {
      label.textContent = 'Mã dự phòng (Backup Code 8 ký tự)';
      codeInput.placeholder = 'abcd1234';
      codeInput.inputMode = 'text';
    } else if (method === 'sms') {
      label.textContent = 'Mã xác minh gửi qua SMS';
      codeInput.placeholder = '123456';
      codeInput.inputMode = 'numeric';
    } else {
      label.textContent = 'Mã 6 số từ ứng dụng Authenticator';
      codeInput.placeholder = '123456';
      codeInput.inputMode = 'numeric';
    }
    $('portal-sms-send-btn').classList.toggle('hidden', method !== 'sms' || !state.mfaMethods.sms);
  }

  function showMfaStep(mfaSessionId, methods) {
    state.mfaSessionId = mfaSessionId;
    state.mfaMethods = methods || { totp: true, sms: false, backup: true };
    $('portal-email-form').classList.add('hidden');
    $('portal-mfa-form').classList.remove('hidden');
    $('portal-mfa-code').value = '';
    document.querySelectorAll('.mfa-method-btn').forEach((btn) => {
      const m = btn.dataset.mfaMethod;
      btn.classList.toggle('hidden', m === 'sms' && !state.mfaMethods.sms);
    });
    setMfaMethod(state.mfaMethods.totp ? 'totp' : state.mfaMethods.backup ? 'backup' : 'sms');
    $('portal-mfa-code').focus();
  }

  function resetToEmailStep() {
    state.mfaSessionId = '';
    $('portal-mfa-form').classList.add('hidden');
    $('portal-email-form').classList.remove('hidden');
    $('portal-mfa-code').value = '';
  }

  async function loadStatus() {
    try {
      const { status, data } = await portalApi('/api/portal/status');
      if (status === 200 && data.ok && data.node) {
        renderNode(data.node);
        if (!data.node.connected) {
          setQrOverlay('<span>VPS đang OFFLINE</span>', true, true);
          showAlert('VPS hiện đang mất kết nối (OFFLINE). Vui lòng liên hệ Admin kiểm tra nguồn VPS.', 'warn');
        } else if (!state.qrAutoStarted && state.activeTab === 'qr') {
          state.qrAutoStarted = true;
          void startQrLogin();
        }
      } else {
        showExpired(data.error);
      }
    } catch (err) {
      if (!err.expired) {
        showExpired('Không thể kết nối tới máy chủ. Vui lòng thử mở lại link từ Discord.');
      }
    }
  }

  document.querySelectorAll('.portal-tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      switchTab(btn.dataset.ptab);
      showAlert('');
    });
  });

  $('portal-role-select').addEventListener('change', () => {
    if (state.activeTab === 'qr' && state.node && state.node.connected) {
      void startQrLogin();
    }
  });

  $('portal-qr-refresh-btn').addEventListener('click', () => void startQrLogin());
  $('portal-qr-cancel-btn').addEventListener('click', () => void cancelQrLogin());

  document.querySelectorAll('.mfa-method-btn').forEach((btn) => {
    btn.addEventListener('click', () => setMfaMethod(btn.dataset.mfaMethod));
  });

  $('portal-mfa-cancel').addEventListener('click', () => {
    resetToEmailStep();
    showAlert('');
  });

  $('portal-email-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    showAlert('');
    const btn = $('portal-email-submit');
    const login = $('portal-email-input').value.trim();
    const password = $('portal-password-input').value;
    const accountRole = $('portal-role-select').value || 'MAIN';

    btn.disabled = true;
    btn.textContent = 'Đang đăng nhập...';
    try {
      const { data } = await portalApi('/api/portal/login', {
        method: 'POST',
        body: JSON.stringify({ login, password, accountRole }),
      });
      $('portal-password-input').value = '';
      if (data.node) renderNode(data.node);

      if (data.ok) {
        $('portal-email-input').value = '';
        showAlert(data.message || 'Đăng nhập thành công! Tool đang khởi động lại trên VPS.', 'ok');
        setTimeout(() => void loadStatus(), 2500);
        return;
      }

      if (data.state === 'MFA_REQUIRED' && data.mfaSessionId) {
        showMfaStep(data.mfaSessionId, data.methods);
        showAlert(data.message || 'Vui lòng nhập mã xác minh 2 bước (2FA).', 'warn');
        return;
      }

      showAlert(data.error || 'Đăng nhập thất bại.', data.state === 'CAPTCHA_REQUIRED' || data.state === 'EMAIL_VERIFY_REQUIRED' || data.state === 'RATE_LIMITED' ? 'warn' : 'error');
    } catch (err) {
      $('portal-password-input').value = '';
      if (!err.expired) showAlert('Lỗi kết nối tới máy chủ.', 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Vẫn Đăng Nhập Bằng Mail/Pass';
    }
  });

  $('portal-sms-send-btn').addEventListener('click', async () => {
    if (!state.mfaSessionId) return;
    const btn = $('portal-sms-send-btn');
    btn.disabled = true;
    try {
      const { data } = await portalApi('/api/portal/mfa', {
        method: 'POST',
        body: JSON.stringify({ mfaSessionId: state.mfaSessionId, method: 'sms_send' }),
      });
      showAlert(data.state === 'MFA_SMS_SENT' ? data.message || 'Đã gửi mã SMS.' : data.error || 'Không thể gửi SMS.', data.state === 'MFA_SMS_SENT' ? 'ok' : 'error');
    } catch (err) {
      if (!err.expired) showAlert('Lỗi kết nối khi gửi SMS.', 'error');
    } finally {
      btn.disabled = false;
    }
  });

  $('portal-mfa-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!state.mfaSessionId) {
      resetToEmailStep();
      return;
    }
    const btn = $('portal-mfa-submit');
    const code = $('portal-mfa-code').value.trim();
    btn.disabled = true;
    try {
      const { data } = await portalApi('/api/portal/mfa', {
        method: 'POST',
        body: JSON.stringify({ mfaSessionId: state.mfaSessionId, method: state.mfaMethod, code }),
      });
      if (data.node) renderNode(data.node);
      if (data.ok) {
        resetToEmailStep();
        $('portal-email-input').value = '';
        showAlert(data.message || 'Xác minh 2FA thành công!', 'ok');
        setTimeout(() => void loadStatus(), 2500);
        return;
      }
      if (data.state === 'MFA_EXPIRED' || data.state === 'MFA_LOCKED') {
        resetToEmailStep();
      }
      $('portal-mfa-code').value = '';
      showAlert(data.error || 'Mã 2FA không đúng.', 'error');
    } catch (err) {
      if (!err.expired) showAlert('Lỗi kết nối khi xác minh 2FA.', 'error');
    } finally {
      btn.disabled = false;
    }
  });

  $('portal-token-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    showAlert('');
    const btn = $('portal-token-submit');
    const mainToken = $('portal-main-token').value.trim();
    const altToken = $('portal-alt-token').value.trim();
    btn.disabled = true;
    btn.textContent = 'Đang ghi Token...';
    try {
      const { data } = await portalApi('/api/portal/token', {
        method: 'POST',
        body: JSON.stringify({ mainToken, altToken }),
      });
      $('portal-main-token').value = '';
      $('portal-alt-token').value = '';
      if (data.node) renderNode(data.node);
      showAlert(data.ok ? data.message || 'Đã cập nhật Token!' : data.error || 'Thất bại.', data.ok ? 'ok' : 'error');
      if (data.ok) setTimeout(() => void loadStatus(), 2500);
    } catch (err) {
      $('portal-main-token').value = '';
      $('portal-alt-token').value = '';
      if (!err.expired) showAlert('Lỗi kết nối khi cập nhật Token.', 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Ghi Token & Khởi Động Lại VPS';
    }
  });

  $('portal-refresh-btn').addEventListener('click', () => {
    showAlert('');
    void loadStatus();
  });

  $('portal-restart-btn').addEventListener('click', async () => {
    const btn = $('portal-restart-btn');
    btn.disabled = true;
    try {
      const { data } = await portalApi('/api/portal/restart', { method: 'POST' });
      if (data.node) renderNode(data.node);
      showAlert(data.ok ? data.message || 'Đã khởi động lại tool.' : data.error || 'Restart thất bại.', data.ok ? 'ok' : 'warn');
    } catch (err) {
      if (!err.expired) showAlert('Không thể khởi động lại tool lúc này.', 'error');
    } finally {
      btn.disabled = false;
    }
  });

  $('portal-logout-btn').addEventListener('click', async () => {
    await cancelQrLogin();
    try {
      await fetch('/api/portal/logout', { method: 'POST', credentials: 'same-origin' });
    } catch {
      // ignore
    }
    showExpired('Bạn đã đóng phiên đăng nhập an toàn. Có thể bấm lại "Đăng Nhập Web" trên Discord bất cứ lúc nào.');
  });

  void loadStatus();
})();
