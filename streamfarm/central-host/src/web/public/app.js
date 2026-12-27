'use strict';

(() => {
  const state = {
    authenticated: false,
    ownerDiscordId: '944428607642664972',
    publicHubUrl: '',
    defaultSourceUrl: '',
    nodes: [],
    stats: { total: 0, running: 0, tokenDie: 0, error: 0, stopped: 0, offline: 0, dmLocked: 0 },
    incidents: [],
    filter: 'all',
    search: '',
    selectedLogVps: '',
    logLinesByVps: new Map(),
    panelConfig: null,
    discordEmojis: [],
    discordChannels: [],
    activeEmojiTargetInput: null,
    pendingStreamImageBase64: '',
    socket: null,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatDuration(sec) {
    const t = Math.max(0, Math.floor(Number(sec) || 0));
    const d = Math.floor(t / 86400);
    const h = Math.floor((t % 86400) / 3600);
    const m = Math.floor((t % 3600) / 60);
    if (d > 0) return `${d}d ${h}h`;
    if (h > 0) return `${h}h ${m}m`;
    return `${m}m ${t % 60}s`;
  }

  function formatTimeShort(iso) {
    if (!iso) return '--';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleTimeString('vi-VN', { hour12: false });
  }

  function toast(message, type = 'ok') {
    const stack = $('toast-stack');
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  async function api(url, options = {}) {
    const opts = {
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
    if (res.status === 401 && state.authenticated) {
      state.authenticated = false;
      showLogin();
    }
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `Yêu cầu thất bại (${res.status})`);
    }
    return data;
  }

  function showLogin() {
    $('login-view').classList.remove('hidden');
    $('app-view').classList.add('hidden');
    if (state.socket) {
      state.socket.disconnect();
      state.socket = null;
    }
  }

  function showApp() {
    $('login-view').classList.add('hidden');
    $('app-view').classList.remove('hidden');
  }

  function updateBotChip(bot) {
    const chip = $('bot-status-chip');
    const txt = $('bot-status-text');
    if (bot && bot.ready) {
      chip.className = 'live-chip ok';
      txt.textContent = `Bot: ${bot.tag}`;
    } else {
      chip.className = 'live-chip warn';
      txt.textContent = 'Bot: Offline';
    }
  }

  // ==================== SOCKET.IO REAL-TIME ====================
  function connectAdminSocket() {
    if (state.socket) state.socket.disconnect();

    const sock = io('/admin', {
      withCredentials: true,
      reconnection: true,
      reconnectionDelay: 1200,
      reconnectionDelayMax: 10000,
    });

    state.socket = sock;

    sock.on('connect', () => {
      $('ws-status-chip').className = 'live-chip ok';
      $('ws-status-text').textContent = 'Live WebSocket';
    });

    sock.on('disconnect', () => {
      $('ws-status-chip').className = 'live-chip warn';
      $('ws-status-text').textContent = 'Đang kết nối lại...';
    });

    sock.on('snapshot', (snap) => {
      state.nodes = Array.isArray(snap.nodes) ? snap.nodes : [];
      state.stats = snap.stats || state.stats;
      state.incidents = Array.isArray(snap.incidents) ? snap.incidents : [];
      renderAllFleetViews();
      renderIncidents();
    });

    sock.on('vps:update', (node) => {
      if (!node || !node.vps_tag) return;
      const idx = state.nodes.findIndex((n) => n.vps_tag === node.vps_tag);
      if (idx === -1) state.nodes.push(node);
      else state.nodes[idx] = node;
      renderAllFleetViews();
    });

    sock.on('vps:deleted', ({ vps_tag }) => {
      state.nodes = state.nodes.filter((n) => n.vps_tag !== vps_tag);
      state.logLinesByVps.delete(vps_tag);
      if (state.selectedLogVps === vps_tag) {
        state.selectedLogVps = '';
        renderLogTerminal();
      }
      renderAllFleetViews();
    });

    sock.on('stats:update', (stats) => {
      if (stats) {
        state.stats = stats;
        renderStats();
      }
    });

    sock.on('incident:new', (inc) => {
      if (!inc) return;
      state.incidents.unshift(inc);
      if (state.incidents.length > 100) state.incidents.length = 100;
      renderIncidents();
      if (inc.level === 'CRITICAL' || inc.category === 'TOKEN_DIE' || inc.category === 'DM_LOCKED') {
        toast(`[${inc.vps_tag}] ${inc.message}`, 'error');
      }
    });

    sock.on('log:line', (entry) => {
      if (!entry || !entry.vps_tag) return;
      let arr = state.logLinesByVps.get(entry.vps_tag);
      if (!arr) {
        arr = [];
        state.logLinesByVps.set(entry.vps_tag, arr);
      }
      arr.push(entry);
      if (arr.length > 220) arr.splice(0, arr.length - 220);

      if (state.selectedLogVps === entry.vps_tag) {
        appendSingleLogLine(entry);
      }
    });

    sock.on('panel:updated', (cfg) => {
      if (cfg) {
        state.panelConfig = cfg;
        fillPanelForm(cfg);
      }
    });

    sock.on('ssh:log', (evt) => {
      if (!evt || evt.vps_tag !== currentSetupTag) return;
      appendSshLogLine(evt.line);
    });
  }

  // ==================== TAB 1 RENDERING ====================
  function renderStats() {
    const s = state.stats;
    $('stat-total').textContent = s.total || 0;
    $('stat-running').textContent = s.running || 0;
    $('stat-token-die').textContent = s.tokenDie || 0;
    $('stat-error').textContent = (s.error || 0) + (s.dmLocked || 0);
    $('stat-offline').textContent = s.offline || 0;

    const errTotal = (s.tokenDie || 0) + (s.error || 0) + (s.dmLocked || 0);
    const badge = $('tab-badge-errors');
    if (errTotal > 0) {
      badge.textContent = String(errTotal);
      badge.classList.remove('hidden');
    } else {
      badge.classList.add('hidden');
    }
    $('last-sync-text').textContent = `Đồng bộ: ${new Date().toLocaleTimeString('vi-VN', { hour12: false })}`;
  }

  function statusLabel(status) {
    switch (status) {
      case 'RUNNING': return 'RUNNING';
      case 'TOKEN_DIE': return 'TOKEN DIE';
      case 'ERROR': return 'ERROR';
      case 'STOPPED': return 'STOPPED';
      default: return 'OFFLINE';
    }
  }

  function getFilteredNodes() {
    const q = state.search.trim().toLowerCase();
    return state.nodes
      .filter((n) => {
        if (state.filter === 'errors') {
          if (!['TOKEN_DIE', 'ERROR'].includes(n.status) && !n.dm_failed_reason) return false;
        } else if (state.filter === 'expiring') {
          if (n.days_left === null || n.days_left === undefined || n.days_left > 3) return false;
        } else if (state.filter === 'offline') {
          if (n.status !== 'OFFLINE') return false;
        }
        if (q) {
          const hay = `${n.vps_tag} ${n.customer_discord_id} ${n.customer_username} ${n.notes} ${n.account_tag}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => {
        const rank = { TOKEN_DIE: 1, ERROR: 2, OFFLINE: 3, STOPPED: 4, RUNNING: 5 };
        return (rank[a.status] || 9) - (rank[b.status] || 9) || a.vps_tag.localeCompare(b.vps_tag);
      });
  }

  function renderFleetTable() {
    const tbody = $('fleet-tbody');
    const rows = getFilteredNodes();

    if (rows.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">Không tìm thấy VPS phù hợp bộ lọc.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map((n) => {
        const cls = String(n.status || 'OFFLINE').toLowerCase();
        const ramStr = n.ram_total_mb ? `${Math.round(n.ram_used_mb)}/${Math.round(n.ram_total_mb)}MB` : '--';
        const cpuStr = `${Number(n.cpu_percent || 0).toFixed(1)}%`;
        const upStr = formatDuration(n.uptime_sec);
        const agentStr = n.agent_ram_mb ? `Agent ${Math.round(n.agent_ram_mb)}MB` : '';
        const panelLinkHtml = n.vps_panel_link
          ? `<div><span class="sub-meta">QL:</span> <a class="link-anchor" href="${escapeHtml(n.vps_panel_link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(n.vps_panel_link)}</a></div>`
          : `<div class="sub-meta">QL: Chưa lưu</div>`;

        const renewLinkHtml = n.vps_renew_link
          ? `<div><span class="sub-meta" style="color:#86efac">GH:</span> <a class="link-anchor" href="${escapeHtml(n.vps_renew_link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(n.vps_renew_link)}</a></div>`
          : `<div class="sub-meta">GH: Chưa gắn link gia hạn</div>`;

        const expiryHtml = (() => {
          if (!n.expires_at) return '';
          const parts = n.expires_at.split('-');
          const vnDate = parts.length === 3 ? `${parts[2]}/${parts[1]}/${parts[0]}` : n.expires_at;
          const d = n.days_left;
          if (d !== null && d !== undefined && d < 0) {
            return `<span class="expiry-pill expired">Quá hạn ${Math.abs(d)} ngày (${escapeHtml(vnDate)})</span>`;
          }
          if (d !== null && d !== undefined && d <= 3) {
            return `<span class="expiry-pill soon">Còn ${d} ngày (${escapeHtml(vnDate)})</span>`;
          }
          return `<span class="expiry-pill ok">Hạn ${escapeHtml(vnDate)}${d !== null && d !== undefined ? ` (${d}d)` : ''}</span>`;
        })();

        const linkHtml = `<div class="vps-tag-cell">${panelLinkHtml}${renewLinkHtml}${expiryHtml}</div>`;

        const dmLockHtml = n.dm_failed_reason
          ? `<span class="dm-lock-tag" title="${escapeHtml(n.dm_failed_reason)}">Khách khóa DM</span>`
          : '';

        const errSnippet = n.last_error && ['TOKEN_DIE', 'ERROR'].includes(n.status)
          ? `<span class="sub-meta" title="${escapeHtml(n.last_error)}">${escapeHtml(n.last_error.slice(0, 48))}</span>`
          : '';

        const ipMeta = n.external_ip
          ? `<span class="sub-meta">IP: <code>${escapeHtml(n.external_ip)}</code></span>`
          : '';

        const streamMeta = n.stream_voice_channel_id
          ? `<span class="sub-meta">Room: <code>${escapeHtml(n.stream_voice_channel_id)}</code>${n.stream_game_name ? ` • ${escapeHtml(n.stream_game_name)}` : ''}</span>`
          : '';

        return `
          <tr>
            <td>
              <div class="vps-tag-cell">
                <span class="vps-tag-strong">${escapeHtml(n.vps_tag)}</span>
                <span class="sub-meta">${escapeHtml(n.notes || n.account_tag || 'Chưa ghi chú')}</span>
                ${ipMeta}
                ${streamMeta}
              </div>
            </td>
            <td>
              <div class="vps-tag-cell">
                <span>${escapeHtml(n.customer_username || 'Chưa tải tên')}</span>
                <span class="sub-meta"><code>${escapeHtml(n.customer_discord_id)}</code></span>
              </div>
            </td>
            <td>
              <div class="status-stack">
                <span class="status-badge ${cls}">${statusLabel(n.status)}</span>
                ${dmLockHtml}
                ${errSnippet}
              </div>
            </td>
            <td>
              <div class="metrics-mono">${ramStr} • CPU ${cpuStr}</div>
              <div class="sub-meta">Up: ${upStr}${agentStr ? ` • ${agentStr}` : ''}</div>
            </td>
            <td>${linkHtml}</td>
            <td class="text-right">
              <div class="row-actions">
                <button type="button" class="btn btn-secondary btn-xs" data-act="setup" data-tag="${escapeHtml(n.vps_tag)}">Cài SSH / Setup</button>
                <button type="button" class="btn btn-secondary btn-xs" data-act="stream" data-tag="${escapeHtml(n.vps_tag)}">Stream / Ảnh</button>
                <button type="button" class="btn btn-secondary btn-xs" data-act="rotate-ip" data-tag="${escapeHtml(n.vps_tag)}">Xoay IP</button>
                <button type="button" class="btn btn-success-outline btn-xs" data-act="renew" data-tag="${escapeHtml(n.vps_tag)}">Gửi Gia Hạn</button>
                <button type="button" class="btn btn-secondary btn-xs" data-act="portal" data-tag="${escapeHtml(n.vps_tag)}">Link Khách</button>
                <button type="button" class="btn btn-ghost btn-xs" data-act="logs" data-tag="${escapeHtml(n.vps_tag)}">Log</button>
                <button type="button" class="btn btn-ghost btn-xs" data-act="token" data-tag="${escapeHtml(n.vps_tag)}">Token / Login</button>
                <button type="button" class="btn btn-ghost btn-xs" data-act="restart" data-tag="${escapeHtml(n.vps_tag)}">Restart</button>
                <button type="button" class="btn btn-ghost btn-xs" data-act="edit" data-tag="${escapeHtml(n.vps_tag)}">Sửa</button>
                <button type="button" class="btn btn-danger-outline btn-xs" data-act="delete" data-tag="${escapeHtml(n.vps_tag)}">Xóa</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join('');
  }

  function renderAllFleetViews() {
    renderStats();
    renderFleetTable();
    renderFaultBoard();
    syncLogVpsSelect();
  }

  // ==================== TAB 2: FAULT BOARD & LIVE LOGS ====================
  function renderFaultBoard() {
    const faults = state.nodes.filter(
      (n) => ['TOKEN_DIE', 'ERROR', 'OFFLINE'].includes(n.status) || Boolean(n.dm_failed_reason)
    );
    $('fault-count-label').textContent = `${faults.length} VPS cần chú ý`;

    const container = $('fault-cards');
    if (faults.length === 0) {
      container.innerHTML = `<div class="empty-inline">Toàn bộ VPS đều đang hoạt động ổn định.</div>`;
      return;
    }

    container.innerHTML = faults
      .map((n) => {
        const cls = String(n.status || 'OFFLINE').toLowerCase();
        const reason = n.dm_failed_reason
          ? `${n.dm_failed_reason} — ${n.last_error || ''}`
          : n.last_error || 'Mất kết nối hoặc chưa khởi chạy.';
        return `
          <button type="button" class="fault-card" data-jump-log="${escapeHtml(n.vps_tag)}">
            <div class="fault-card-top">
              <strong class="vps-tag-strong">${escapeHtml(n.vps_tag)}</strong>
              <span class="status-badge ${cls}">${statusLabel(n.status)}</span>
            </div>
            <div class="sub-meta">Khách: ${escapeHtml(n.customer_username || n.customer_discord_id)} (${escapeHtml(n.customer_discord_id)})</div>
            <div class="fault-reason">${escapeHtml(reason)}</div>
          </button>
        `;
      })
      .join('');
  }

  function syncLogVpsSelect() {
    const select = $('log-vps-select');
    const prev = state.selectedLogVps;
    const options = [`<option value="">-- Chọn VPS để soi log live --</option>`];
    for (const n of state.nodes) {
      options.push(
        `<option value="${escapeHtml(n.vps_tag)}" ${n.vps_tag === prev ? 'selected' : ''}>${escapeHtml(n.vps_tag)} [${statusLabel(n.status)}] — ${escapeHtml(n.customer_username || n.customer_discord_id)}</option>`
      );
    }
    select.innerHTML = options.join('');

    const curNode = state.nodes.find((n) => n.vps_tag === state.selectedLogVps);
    const badge = $('log-selected-status');
    if (curNode) {
      badge.className = `status-badge ${String(curNode.status || 'OFFLINE').toLowerCase()}`;
      badge.textContent = statusLabel(curNode.status);
    } else {
      badge.className = 'status-badge offline';
      badge.textContent = 'CHƯA CHỌN';
    }
  }

  function classifyLogLine(entry) {
    const line = typeof entry === 'string' ? entry : entry.line || '';
    const upper = line.toUpperCase();
    const isRateLimit = /HTTP 429|RATE LIMIT|RATE-GUARD|PREFLIGHT RATE-LIMIT|CLOUDFLARE|ERROR CODE:\s*1015/.test(upper);
    const isStrictTokenDie =
      /TOKEN_DIE|HTTP 401|401:\s*UNAUTHORIZED|INVALID TOKEN|ANTI-RESET|SAFE STAND-BY|MÃ ĐÓNG NGUY HIỂM 4004|CLOSE CODE 4004|CODE=40002/.test(
        upper
      ) ||
      (/PREFLIGHT BLOCKED/.test(upper) && !isRateLimit);

    if (entry.isTokenDie || isStrictTokenDie) {
      return 'is-token-die';
    }
    if (isRateLimit || /\[WARN\]|\[SSH WARN\]|\[AUTO-CHANGEIP\]/.test(upper)) {
      return 'is-warn';
    }
    if (entry.isError || /\[ERR\b|\[ERR\]|ERROR:|CRASH|FATAL|UNCAUGHT|EXCEPTION/.test(upper)) {
      return 'is-error';
    }
    if (/\[OK\b|\[OK\]|SUCCESS|ĐĂNG NHẬP THÀNH CÔNG|PREFLIGHT OK|SẠCH/.test(upper)) {
      return 'is-ok';
    }
    return '';
  }

  function createLogLineNode(entry) {
    const cls = classifyLogLine(entry);
    const div = document.createElement('div');
    div.className = `log-line ${cls}`.trim();
    div.textContent = typeof entry === 'string' ? entry : entry.line || '';
    return div;
  }

  function renderLogTerminal() {
    const term = $('log-terminal');
    if (!state.selectedLogVps) {
      term.innerHTML = `<div class="log-placeholder">Chọn một VPS ở thanh trên hoặc bấm vào thẻ lỗi để xem luồng log thời gian thực.</div>`;
      return;
    }

    const errorsOnly = $('log-errors-only').checked;
    const entries = state.logLinesByVps.get(state.selectedLogVps) || [];
    const filtered = errorsOnly
      ? entries.filter((e) => ['is-error', 'is-token-die'].includes(classifyLogLine(e)))
      : entries;

    term.innerHTML = '';
    if (filtered.length === 0) {
      term.innerHTML = `<div class="log-placeholder">Chưa có dòng log phù hợp. Bấm "Kéo 40 dòng mới" để tải trực tiếp từ VPS.</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    for (const entry of filtered) {
      frag.appendChild(createLogLineNode(entry));
    }
    term.appendChild(frag);

    if ($('log-autoscroll').checked) {
      term.scrollTop = term.scrollHeight;
    }
  }

  function appendSingleLogLine(entry) {
    const term = $('log-terminal');
    const placeholder = term.querySelector('.log-placeholder');
    if (placeholder) placeholder.remove();

    const errorsOnly = $('log-errors-only').checked;
    const cls = classifyLogLine(entry);
    if (errorsOnly && !['is-error', 'is-token-die'].includes(cls)) return;

    term.appendChild(createLogLineNode(entry));
    while (term.childElementCount > 240) {
      term.removeChild(term.firstChild);
    }
    if ($('log-autoscroll').checked) {
      term.scrollTop = term.scrollHeight;
    }
  }

  async function selectLogVpsAndFetch(vpsTag) {
    state.selectedLogVps = vpsTag;
    syncLogVpsSelect();
    if (!vpsTag) {
      renderLogTerminal();
      return;
    }
    try {
      const data = await api(`/api/vps/${encodeURIComponent(vpsTag)}/logs?lines=40`);
      const list = (data.lines || []).map((line) => {
        const isRateLimit = /HTTP 429|RATE LIMIT|RATE-GUARD|PREFLIGHT RATE-LIMIT/i.test(line);
        const isWarn = /\[WARN\]/i.test(line);
        const isTokenDie =
          !isRateLimit &&
          /HTTP 401|MÃ ĐÓNG NGUY HIỂM 4004|TOKEN_DIE|PREFLIGHT BLOCKED|INVALID TOKEN|CODE=40002/i.test(line);
        return {
          vps_tag: vpsTag,
          line,
          isError: !isWarn && !isRateLimit && /\[ERR\b|ERROR:|CRASH|FATAL/i.test(line),
          isTokenDie,
        };
      });
      state.logLinesByVps.set(vpsTag, list);
      renderLogTerminal();
      if (data.offline) {
        toast(`${vpsTag} hiện đang OFFLINE — đang hiển thị log đệm.`, 'warn');
      }
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function renderIncidents() {
    const feed = $('incident-feed');
    if (!state.incidents.length) {
      feed.innerHTML = `<div class="empty-inline">Chưa có sự kiện nào.</div>`;
      return;
    }
    feed.innerHTML = state.incidents
      .slice(0, 60)
      .map(
        (inc) => `
          <div class="incident-item ${escapeHtml(inc.level || 'INFO')}">
            <div class="incident-head">
              <strong>${escapeHtml(inc.vps_tag)} • ${escapeHtml(inc.category)}</strong>
              <span>${escapeHtml(formatTimeShort(inc.created_at))}</span>
            </div>
            <div>${escapeHtml(inc.message)}</div>
          </div>
        `
      )
      .join('');
  }

  // ==================== TAB 3: PANEL V2 CUSTOMIZER ====================
  function fillPanelForm(cfg) {
    if (!cfg) return;
    $('panel-title').value = cfg.title || '';
    $('panel-description').value = cfg.description || '';
    $('panel-footer').value = cfg.footer_text || '';
    $('panel-accent-color').value = cfg.accent_color || '';
    $('panel-accent-picker').value = /^#[0-9a-fA-F]{6}$/.test(cfg.accent_color || '')
      ? cfg.accent_color
      : '#2B2D31';
    $('panel-banner-url').value = cfg.banner_url || '';
    $('panel-thumb-url').value = cfg.thumbnail_url || '';

    $('btn-weblogin-label').value = cfg.btn_weblogin_label || 'Đăng Nhập Web';
    $('btn-weblogin-emoji').value = cfg.btn_weblogin_emoji || '🌐';
    $('btn-token-label').value = cfg.btn_token_label || 'Thay Token';
    $('btn-token-emoji').value = cfg.btn_token_emoji || '🔑';
    $('btn-renew-label').value = cfg.btn_renew_label || 'Xem Hạn VPS';
    $('btn-renew-emoji').value = cfg.btn_renew_emoji || '⏳';
    $('btn-restart-label').value = cfg.btn_restart_label || 'Restart';
    $('btn-restart-emoji').value = cfg.btn_restart_emoji || '🔄';

    if (cfg.channel_id) {
      const sel = $('panel-channel-id');
      if (![...sel.options].some((o) => o.value === cfg.channel_id)) {
        const opt = document.createElement('option');
        opt.value = cfg.channel_id;
        opt.textContent = `#channel (${cfg.channel_id})`;
        sel.appendChild(opt);
      }
      sel.value = cfg.channel_id;
    }

    $('preview-msg-id').textContent = cfg.message_id ? `Msg: ${cfg.message_id}` : 'Chưa deploy';
    renderPanelLivePreview();
  }

  function renderPreviewEmoji(rawEmoji) {
    const val = String(rawEmoji || '').trim();
    const m = val.match(/^<(a)?:([a-zA-Z0-9_]+):(\d{17,21})>$/);
    if (m) {
      const ext = m[1] ? 'gif' : 'png';
      return `<img src="https://cdn.discordapp.com/emojis/${m[3]}.${ext}?size=48" alt="${escapeHtml(m[2])}" />`;
    }
    return escapeHtml(val);
  }

  function renderPanelLivePreview() {
    const rawColor = $('panel-accent-color').value.trim();
    const pvBox = $('pv-container');
    if (/^#[0-9a-fA-F]{6}$/.test(rawColor)) {
      pvBox.classList.add('has-accent');
      pvBox.style.borderLeftColor = rawColor;
    } else {
      pvBox.classList.remove('has-accent');
      pvBox.style.borderLeftColor = '';
    }
    $('pv-title').textContent = $('panel-title').value.trim() || 'StreamFarming VPS Control';
    $('pv-desc').textContent = $('panel-description').value.trim();

    const bannerUrl = $('panel-banner-url').value.trim();
    if (/^https?:\/\//i.test(bannerUrl)) {
      $('pv-banner-img').src = bannerUrl;
      $('pv-banner-wrap').classList.remove('hidden');
    } else {
      $('pv-banner-wrap').classList.add('hidden');
    }

    const thumbUrl = $('panel-thumb-url').value.trim();
    if (/^https?:\/\//i.test(thumbUrl)) {
      $('pv-thumb-img').src = thumbUrl;
      $('pv-thumb-img').classList.remove('hidden');
    } else {
      $('pv-thumb-img').classList.add('hidden');
    }

    $('pv-btn-weblogin').innerHTML = `${renderPreviewEmoji($('btn-weblogin-emoji').value)} <span>${escapeHtml($('btn-weblogin-label').value || 'Đăng Nhập Web')}</span>`;
    $('pv-btn-token').innerHTML = `${renderPreviewEmoji($('btn-token-emoji').value)} <span>${escapeHtml($('btn-token-label').value || 'Thay Token')}</span>`;
    $('pv-btn-renew').innerHTML = `${renderPreviewEmoji($('btn-renew-emoji').value)} <span>${escapeHtml($('btn-renew-label').value || 'Xem Hạn VPS')}</span>`;
    $('pv-btn-restart').innerHTML = `${renderPreviewEmoji($('btn-restart-emoji').value)} <span>${escapeHtml($('btn-restart-label').value || 'Restart')}</span>`;

    const footer = $('panel-footer').value.trim();
    $('pv-footer').textContent = footer;
    $('pv-footer').classList.toggle('hidden', !footer);
  }

  async function loadDiscordMeta() {
    try {
      const data = await api('/api/discord/meta');
      updateBotChip(data.bot);
      state.discordEmojis = data.emojis || [];
      state.discordChannels = data.channels || [];

      const sel = $('panel-channel-id');
      const currentVal = sel.value || (state.panelConfig && state.panelConfig.channel_id) || '';
      const opts = [`<option value="">-- Chọn kênh hoặc dùng /setup-panel --</option>`];
      for (const ch of state.discordChannels) {
        opts.push(`<option value="${escapeHtml(ch.id)}">#${escapeHtml(ch.name)} (${escapeHtml(ch.guildName)})</option>`);
      }
      sel.innerHTML = opts.join('');
      if (currentVal) {
        if (![...sel.options].some((o) => o.value === currentVal)) {
          const opt = document.createElement('option');
          opt.value = currentVal;
          opt.textContent = `#channel (${currentVal})`;
          sel.appendChild(opt);
        }
        sel.value = currentVal;
      }

      renderServerEmojiGrid();
    } catch (err) {
      toast(`Không thể tải danh sách Emoji Server: ${err.message}`, 'warn');
    }
  }

  function renderServerEmojiGrid() {
    const grid = $('server-emoji-grid');
    const builtins = ['🔑', '📜', '🔗', '💳', '🔄', '⚡', '🛡️', '🟢', '🚀'];
    const html = builtins.map(
      (e) => `<button type="button" class="emoji-pick" data-emoji-val="${escapeHtml(e)}">${escapeHtml(e)}</button>`
    );

    for (const e of state.discordEmojis) {
      html.push(`
        <button type="button" class="emoji-pick" data-emoji-val="${escapeHtml(e.formatted)}" title=":${escapeHtml(e.name)}:">
          <img src="${escapeHtml(e.url)}" alt="${escapeHtml(e.name)}" />
          <span>:${escapeHtml(e.name)}:</span>
        </button>
      `);
    }

    if (state.discordEmojis.length === 0) {
      html.push(`<span class="sub-meta">Bot chưa kết nối hoặc Server chưa có Custom Emoji.</span>`);
    }
    grid.innerHTML = html.join('');
  }

  // ==================== MODALS ====================
  function openModal(id) {
    $(id).classList.remove('hidden');
  }

  function closeAllModals() {
    document.querySelectorAll('.modal-backdrop').forEach((m) => m.classList.add('hidden'));
    const sshPwd = $('ssh-password');
    if (sshPwd) sshPwd.value = '';
    const adminEmailPwd = $('admin-email-password');
    if (adminEmailPwd) adminEmailPwd.value = '';
    const adminMfa = $('admin-mfa-code');
    if (adminMfa) adminMfa.value = '';
    stopAdminQrPolling();
  }

  let currentPortalTag = '';
  let adminMfaSessionId = '';
  let adminQrSessionId = '';
  let adminQrExpiresAt = 0;
  let adminQrPollTimer = null;
  let adminQrTickTimer = null;

  function stopAdminQrPolling() {
    if (adminQrPollTimer) { clearInterval(adminQrPollTimer); adminQrPollTimer = null; }
    if (adminQrTickTimer) { clearInterval(adminQrTickTimer); adminQrTickTimer = null; }
  }

  function showAdminQrAlert(msg) {
    const el = $('admin-qr-alert');
    if (!el) return;
    if (!msg) { el.classList.add('hidden'); el.textContent = ''; return; }
    el.textContent = msg;
    el.classList.remove('hidden');
  }

  async function startAdminQrLogin() {
    const tag = $('token-vps-tag').value;
    if (!tag) return;
    stopAdminQrPolling();
    adminQrSessionId = '';
    showAdminQrAlert('');
    const ov = $('admin-qr-status-overlay');
    ov.classList.remove('hidden');
    ov.textContent = 'Đang tạo mã QR...';
    $('btn-admin-qr-start').disabled = true;
    $('btn-admin-qr-cancel').classList.add('hidden');
    try {
      const res = await api(`/api/vps/${encodeURIComponent(tag)}/qr/start`, {
        method: 'POST',
        body: JSON.stringify({ accountRole: $('admin-qr-role').value || 'MAIN' }),
      });
      adminQrSessionId = res.qrSessionId;
      adminQrExpiresAt = Number(res.expiresAt) || Date.now() + 120000;
      $('admin-qr-svg').innerHTML = res.qrSvg || '';
      ov.classList.add('hidden');
      $('btn-admin-qr-cancel').classList.remove('hidden');
      const tick = () => {
        const s = Math.max(0, Math.floor((adminQrExpiresAt - Date.now()) / 1000));
        $('admin-qr-timer').textContent = `Còn ${Math.floor(s / 60)}:${s % 60 < 10 ? '0' : ''}${s % 60}`;
      };
      tick();
      adminQrTickTimer = setInterval(tick, 1000);
      adminQrPollTimer = setInterval(async () => {
        if (!adminQrSessionId) return;
        try {
          const stRes = await api(`/api/vps/${encodeURIComponent(tag)}/qr/status?id=${encodeURIComponent(adminQrSessionId)}`);
          if (stRes.state === 'SCANNED') {
            ov.classList.remove('hidden');
            ov.textContent = `Đã quét: ${stRes.user?.username || ''} — Bấm Đăng nhập trên điện thoại!`;
          } else if (stRes.state === 'CONFIRMING') {
            ov.classList.remove('hidden');
            ov.textContent = 'Đang hoàn tất...';
          } else if (stRes.state === 'SUCCESS') {
            stopAdminQrPolling();
            adminQrSessionId = '';
            closeAllModals();
            toast(`[${tag}] ${stRes.message || 'Đăng nhập QR thành công!'}`);
          } else if (['CANCELLED', 'EXPIRED', 'FAILED', 'CAPTCHA_REQUIRED', 'RATE_LIMITED'].includes(stRes.state)) {
            stopAdminQrPolling();
            adminQrSessionId = '';
            $('btn-admin-qr-cancel').classList.add('hidden');
            ov.classList.remove('hidden');
            ov.textContent = 'Đã hết hạn / Đã hủy';
            showAdminQrAlert(stRes.error || 'Phiên QR kết thúc.');
          }
        } catch {
          // wait next poll
        }
      }, 1800);
    } catch (err) {
      ov.classList.remove('hidden');
      ov.textContent = 'Lỗi tạo QR';
      showAdminQrAlert(err.message);
    } finally {
      $('btn-admin-qr-start').disabled = false;
    }
  }

  function switchAdminAuthTab(tabName) {
    document.querySelectorAll('[data-auth-tab]').forEach((b) => {
      b.classList.toggle('active', b.dataset.authTab === tabName);
    });
    $('admin-auth-pane-qr').classList.toggle('active', tabName === 'qr');
    $('admin-auth-pane-email').classList.toggle('active', tabName === 'email');
    $('admin-auth-pane-token').classList.toggle('active', tabName === 'token');
  }

  function showAdminEmailAlert(msg) {
    const el = $('admin-email-alert');
    if (!msg) {
      el.classList.add('hidden');
      el.textContent = '';
      return;
    }
    el.textContent = msg;
    el.classList.remove('hidden');
  }

  function openTokenOrEmailModal(tag) {
    adminMfaSessionId = '';
    adminQrSessionId = '';
    stopAdminQrPolling();
    $('token-modal-tag').textContent = tag;
    $('token-vps-tag').value = tag;
    $('admin-main-token').value = '';
    $('admin-alt-token').value = '';
    $('admin-email-input').value = '';
    $('admin-email-password').value = '';
    $('admin-mfa-code').value = '';
    $('admin-mfa-form').classList.add('hidden');
    $('admin-email-form').classList.remove('hidden');
    $('admin-qr-svg').innerHTML = '';
    $('admin-qr-timer').textContent = 'Chưa tạo mã';
    $('admin-qr-status-overlay').classList.remove('hidden');
    $('admin-qr-status-overlay').textContent = 'Đang tạo mã QR...';
    showAdminQrAlert('');
    showAdminEmailAlert('');
    switchAdminAuthTab('qr');
    openModal('modal-token');
    void startAdminQrLogin();
  }

  async function generatePortalLink(tag) {
    currentPortalTag = tag;
    $('portal-link-modal-tag').textContent = tag;
    $('portal-link-url-box').textContent = 'Đang tạo link...';
    $('portal-link-local-warn').classList.add('hidden');
    openModal('modal-portal-link');
    try {
      const res = await api(`/api/vps/${encodeURIComponent(tag)}/portal-link`, {
        method: 'POST',
        body: JSON.stringify({ ttlMinutes: 30 }),
      });
      $('portal-link-url-box').textContent = res.portalUrl;
      $('portal-link-local-warn').classList.toggle('hidden', !res.isLocalHub);
    } catch (err) {
      $('portal-link-url-box').textContent = `Lỗi: ${err.message}`;
      toast(err.message, 'error');
    }
  }

  let currentSetupTag = '';

  function switchSetupTab(tabName) {
    document.querySelectorAll('.mini-tab').forEach((b) => {
      b.classList.toggle('active', b.dataset.setupTab === tabName);
    });
    document.querySelectorAll('.setup-pane').forEach((p) => {
      p.classList.toggle('active', p.id === `setup-pane-${tabName}`);
    });
  }

  function updateLocalHubWarning(hubUrl) {
    const isLocal = /localhost|127\.0\.0\.1/i.test(String(hubUrl || ''));
    $('setup-local-warning').classList.toggle('hidden', !isLocal);
  }

  function appendSshLogLine(line) {
    const box = $('ssh-live-terminal');
    box.classList.remove('hidden');
    const div = document.createElement('div');
    const isErr = /\[LOI|ERR|FAIL/i.test(line);
    const isWarn = /\[SSH WARN|WARN|CANH BAO/i.test(line);
    const isOk = /\[OK|HOAN TAT/i.test(line);
    div.className = `log-line ${isErr ? 'is-error' : isWarn ? 'is-warn' : isOk ? 'is-ok' : ''}`.trim();
    div.textContent = line;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  async function openSetupModal(vpsTag, preloadedCommand = '') {
    currentSetupTag = vpsTag;
    $('setup-modal-tag').textContent = vpsTag;
    $('setup-source-url').value = state.defaultSourceUrl || '';
    $('ssh-source-url').value = state.defaultSourceUrl || '';
    $('ssh-hub-url').value = state.publicHubUrl || window.location.origin;
    $('setup-hub-url').value = state.publicHubUrl || window.location.origin;
    $('ssh-password').value = '';
    $('ssh-live-terminal').innerHTML = '';
    $('ssh-live-terminal').classList.add('hidden');
    updateLocalHubWarning($('ssh-hub-url').value);
    switchSetupTab('ssh');
    openModal('modal-setup');

    if (preloadedCommand) {
      $('setup-command-box').textContent = preloadedCommand;
    }
    await refreshSetupCommand();
  }

  async function refreshSetupCommand() {
    if (!currentSetupTag) return;
    const src = $('setup-source-url').value.trim();
    const hub = $('setup-hub-url').value.trim();
    const qs = new URLSearchParams();
    if (src) qs.set('sourceUrl', src);
    if (hub) qs.set('hubUrl', hub);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    try {
      const data = await api(`/api/vps/${encodeURIComponent(currentSetupTag)}/setup-command${suffix}`);
      $('setup-command-box').textContent = data.installCommand;
      $('setup-short-box').textContent = data.shortCommand || data.installCommand;
      updateLocalHubWarning(data.hubUrl);
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function openStreamConfigModal(node) {
    state.pendingStreamImageBase64 = '';
    $('stream-modal-tag').textContent = node.vps_tag;
    $('stream-vps-tag').value = node.vps_tag;
    $('stream-voice-id').value = node.stream_voice_channel_id || '';
    $('stream-guild-id').value = node.stream_guild_id || '';
    $('stream-game-name').value = node.stream_game_name || '';
    $('stream-enabled-check').checked = node.stream_enabled !== false;
    $('stream-restart-check').checked = true;
    $('stream-image-file').value = '';
    const existingUrl = /^https?:\/\//i.test(node.stream_image_url || '') ? node.stream_image_url : '';
    $('stream-image-url').value = existingUrl;

    if (existingUrl) {
      $('stream-preview-img').src = existingUrl;
      $('stream-preview-label').textContent = 'Ảnh hiện tại từ URL';
      $('stream-preview-wrap').classList.remove('hidden');
    } else if (node.stream_image_url) {
      $('stream-preview-wrap').classList.add('hidden');
    } else {
      $('stream-preview-wrap').classList.add('hidden');
    }
    openModal('modal-stream');
  }

  function switchTab(tabName) {
    document.querySelectorAll('.tab-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.tab === tabName);
    });
    document.querySelectorAll('.tab-pane').forEach((p) => {
      p.classList.toggle('active', p.id === `tab-${tabName}`);
    });
  }

  // ==================== INIT & EVENT LISTENERS ====================
  async function loadInitialData() {
    const [fleet, inc, panel] = await Promise.all([
      api('/api/vps'),
      api('/api/incidents?limit=60'),
      api('/api/panel'),
    ]);
    state.nodes = fleet.nodes || [];
    state.stats = fleet.stats || state.stats;
    state.incidents = inc.incidents || [];
    state.panelConfig = panel.panel;

    renderAllFleetViews();
    renderIncidents();
    fillPanelForm(state.panelConfig);
    await loadDiscordMeta();
    connectAdminSocket();
  }

  async function bootstrap() {
    // Hỗ trợ mở nhanh bằng ?key=... rồi xóa khỏi URL ngay lập tức
    const params = new URLSearchParams(window.location.search);
    const urlKey = params.get('key');
    if (urlKey) {
      window.history.replaceState({}, '', window.location.pathname);
      try {
        await api('/api/auth/login', {
          method: 'POST',
          body: JSON.stringify({ adminKey: urlKey }),
        });
      } catch {
        // ignore, fall through to auth check
      }
    }

    try {
      const status = await api('/api/auth/status');
      state.ownerDiscordId = status.ownerDiscordId || '944428607642664972';
      state.publicHubUrl = status.publicHubUrl || window.location.origin;
      state.defaultSourceUrl = status.defaultSourceUrl || '';
      $('login-owner-id').textContent = state.ownerDiscordId;
      $('owner-badge').textContent = `Owner: ${state.ownerDiscordId}`;
      updateBotChip(status.bot);

      if (status.authenticated) {
        state.authenticated = true;
        showApp();
        await loadInitialData();
      } else {
        showLogin();
      }
    } catch {
      showLogin();
    }
  }

  // Login submit
  $('login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const errEl = $('login-error');
    errEl.classList.add('hidden');
    try {
      await api('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ adminKey: $('admin-key-input').value.trim() }),
      });
      $('admin-key-input').value = '';
      state.authenticated = true;
      showApp();
      await loadInitialData();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }
  });

  $('logout-btn').addEventListener('click', async () => {
    try {
      await api('/api/auth/logout', { method: 'POST' });
    } catch {
      // ignore
    }
    state.authenticated = false;
    showLogin();
  });

  // Tab navigation
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  // Create VPS
  $('create-vps-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const data = await api('/api/vps', {
        method: 'POST',
        body: JSON.stringify({
          vps_tag: $('new-vps-tag').value.trim(),
          customer_discord_id: $('new-customer-id').value.trim(),
          vps_panel_link: $('new-vps-link').value.trim(),
          vps_renew_link: $('new-vps-renew-link').value.trim(),
          expires_at: $('new-vps-expires').value.trim(),
          notes: $('new-vps-notes').value.trim(),
        }),
      });
      e.target.reset();
      toast(`Đã thêm VPS ${data.node.vps_tag} thành công!`);
      await openSetupModal(data.node.vps_tag, data.installCommand);
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  // Filter chips & search
  document.querySelectorAll('.filter-group .chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('.filter-group .chip').forEach((c) => c.classList.remove('active'));
      chip.classList.add('active');
      state.filter = chip.dataset.filter;
      renderFleetTable();
    });
  });

  $('fleet-search').addEventListener('input', (e) => {
    state.search = e.target.value;
    renderFleetTable();
  });

  // Fleet table row actions
  $('fleet-tbody').addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    const tag = btn.dataset.tag;
    const node = state.nodes.find((n) => n.vps_tag === tag);

    if (act === 'setup') {
      await openSetupModal(tag);
      return;
    }
    if (act === 'stream' && node) {
      openStreamConfigModal(node);
      return;
    }
    if (act === 'rotate-ip' && node) {
      $('rotate-ip-modal-tag').textContent = tag;
      $('rotate-ip-vps-tag').value = tag;
      $('rotate-ip-current').textContent = `IP hiện tại: ${node.external_ip || 'Chưa nhận diện'}`;
      $('rotate-ip-output').textContent = '';
      $('rotate-ip-output').classList.add('hidden');
      openModal('modal-rotate-ip');
      return;
    }
    if (act === 'renew' && node) {
      $('renew-modal-tag').textContent = tag;
      $('renew-modal-customer').textContent = node.customer_username
        ? `${node.customer_username} (${node.customer_discord_id})`
        : node.customer_discord_id;
      $('renew-vps-tag').value = tag;
      $('renew-link-input').value = node.vps_renew_link || '';
      $('renew-expires-input').value = node.expires_at || '';
      $('renew-note-input').value = node.notes || '';
      openModal('modal-renew');
      return;
    }
    if (act === 'portal' && node) {
      await generatePortalLink(tag);
      return;
    }
    if (act === 'logs') {
      switchTab('logs');
      await selectLogVpsAndFetch(tag);
      return;
    }
    if (act === 'token') {
      openTokenOrEmailModal(tag);
      return;
    }
    if (act === 'restart') {
      try {
        const res = await api(`/api/vps/${encodeURIComponent(tag)}/control`, {
          method: 'POST',
          body: JSON.stringify({ action: 'restart' }),
        });
        toast(`[${tag}] ${res.message || 'Đã restart thành công.'}`);
      } catch (err) {
        toast(`[${tag}] ${err.message}`, 'error');
      }
      return;
    }
    if (act === 'edit' && node) {
      $('edit-modal-tag').textContent = tag;
      $('edit-vps-tag').value = tag;
      $('edit-customer-id').value = node.customer_discord_id || '';
      $('edit-vps-link').value = node.vps_panel_link || '';
      $('edit-vps-renew-link').value = node.vps_renew_link || '';
      $('edit-vps-expires').value = node.expires_at || '';
      $('edit-vps-notes').value = node.notes || '';
      openModal('modal-edit');
      return;
    }
    if (act === 'delete') {
      if (!window.confirm(`Xác nhận xóa VPS ${tag} khỏi hệ thống? Agent sẽ bị ngắt kết nối ngay.`)) {
        return;
      }
      try {
        await api(`/api/vps/${encodeURIComponent(tag)}`, { method: 'DELETE' });
        toast(`Đã xóa VPS ${tag}.`, 'warn');
      } catch (err) {
        toast(err.message, 'error');
      }
    }
  });

  // 1-click copy panel link -> renew link (cho VPS vps.info.vn)
  $('btn-copy-panel-to-renew').addEventListener('click', () => {
    const val = $('new-vps-link').value.trim();
    if (!val) {
      toast('Hãy dán Link Quản Lý VPS (vps.info.vn/...) trước.', 'warn');
      return;
    }
    $('new-vps-renew-link').value = val;
    toast('Đã sao chép sang ô Link Tự Gia Hạn!');
  });

  $('btn-modal-use-panel-link').addEventListener('click', () => {
    const tag = $('renew-vps-tag').value;
    const node = state.nodes.find((n) => n.vps_tag === tag);
    if (!node || !node.vps_panel_link) {
      toast('VPS này chưa có Link Quản Lý VPS để sao chép.', 'warn');
      return;
    }
    $('renew-link-input').value = node.vps_panel_link;
    toast('Đã lấy từ Link Quản Lý VPS!');
  });

  // Edit VPS submit
  $('edit-vps-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const tag = $('edit-vps-tag').value;
    try {
      await api(`/api/vps/${encodeURIComponent(tag)}`, {
        method: 'PATCH',
        body: JSON.stringify({
          customer_discord_id: $('edit-customer-id').value.trim(),
          vps_panel_link: $('edit-vps-link').value.trim(),
          vps_renew_link: $('edit-vps-renew-link').value.trim(),
          expires_at: $('edit-vps-expires').value.trim(),
          notes: $('edit-vps-notes').value.trim(),
        }),
      });
      closeAllModals();
      toast(`Đã cập nhật hồ sơ ${tag}.`);
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  // Save renew link only
  $('btn-save-renew-only').addEventListener('click', async () => {
    const tag = $('renew-vps-tag').value;
    const renewLink = $('renew-link-input').value.trim();
    const expiresAt = $('renew-expires-input').value.trim();
    try {
      await api(`/api/vps/${encodeURIComponent(tag)}`, {
        method: 'PATCH',
        body: JSON.stringify({ vps_renew_link: renewLink, expires_at: expiresAt }),
      });
      closeAllModals();
      toast(`Đã lưu Link Tự Gia Hạn & Hạn VPS cho ${tag}.`);
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  // Save renew link & send DM to customer
  $('admin-renew-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const tag = $('renew-vps-tag').value;
    try {
      const res = await api(`/api/vps/${encodeURIComponent(tag)}/send-renew-dm`, {
        method: 'POST',
        body: JSON.stringify({
          vps_renew_link: $('renew-link-input').value.trim(),
          expires_at: $('renew-expires-input').value.trim(),
          note: $('renew-note-input').value.trim(),
        }),
      });
      closeAllModals();
      toast(res.message || `Đã gửi DM Link Tự Gia Hạn cho khách ${tag}!`);
    } catch (err) {
      toast(`[${tag}] ${err.message}`, 'error');
    }
  });

  // Rotate IP modal (changeip)
  $('btn-inspect-changeip').addEventListener('click', async () => {
    const tag = $('rotate-ip-vps-tag').value;
    const btn = $('btn-inspect-changeip');
    btn.disabled = true;
    btn.textContent = 'Đang đọc menu...';
    try {
      const res = await api(`/api/vps/${encodeURIComponent(tag)}/rotate-ip`, {
        method: 'POST',
        body: JSON.stringify({
          customCommand: $('rotate-ip-cmd').value.trim(),
          dryRun: true,
        }),
      });
      $('rotate-ip-output').textContent = res.output || '(Không có đầu ra)';
      $('rotate-ip-output').classList.remove('hidden');
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Xem Menu changeip';
    }
  });

  $('rotate-ip-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const tag = $('rotate-ip-vps-tag').value;
    const btn = $('btn-run-rotate-ip');
    btn.disabled = true;
    btn.textContent = 'Đang dừng tool & xoay IP...';
    try {
      const res = await api(`/api/vps/${encodeURIComponent(tag)}/rotate-ip`, {
        method: 'POST',
        body: JSON.stringify({
          ispChoice: $('rotate-ip-choice').value.trim(),
          customCommand: $('rotate-ip-cmd').value.trim(),
          dryRun: false,
        }),
      });
      if (res.output) {
        $('rotate-ip-output').textContent = res.output;
        $('rotate-ip-output').classList.remove('hidden');
      }
      if (res.newIp) {
        $('rotate-ip-current').textContent = `IP hiện tại: ${res.newIp}`;
      }
      toast(`[${tag}] ${res.message || 'Đã xoay IP xong!'}`);
    } catch (err) {
      toast(`[${tag}] ${err.message}`, 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Xoay IP & Restart Tool Ngay';
    }
  });

  // Admin QR / Email/Pass + 2FA + Portal Link controls
  $('btn-admin-qr-start').addEventListener('click', () => void startAdminQrLogin());
  $('btn-admin-qr-cancel').addEventListener('click', async () => {
    const tag = $('token-vps-tag').value;
    const sid = adminQrSessionId;
    stopAdminQrPolling();
    adminQrSessionId = '';
    $('btn-admin-qr-cancel').classList.add('hidden');
    $('admin-qr-status-overlay').classList.remove('hidden');
    $('admin-qr-status-overlay').textContent = 'Đã hủy';
    if (tag && sid) {
      try {
        await api(`/api/vps/${encodeURIComponent(tag)}/qr/cancel`, {
          method: 'POST',
          body: JSON.stringify({ qrSessionId: sid }),
        });
      } catch {
        // ignore
      }
    }
  });
  $('admin-qr-role').addEventListener('change', () => void startAdminQrLogin());

  document.querySelectorAll('[data-auth-tab]').forEach((btn) => {
    btn.addEventListener('click', () => switchAdminAuthTab(btn.dataset.authTab));
  });

  $('btn-admin-mfa-cancel').addEventListener('click', () => {
    adminMfaSessionId = '';
    $('admin-mfa-form').classList.add('hidden');
    $('admin-email-form').classList.remove('hidden');
    showAdminEmailAlert('');
  });

  $('admin-email-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const tag = $('token-vps-tag').value;
    const btn = $('btn-admin-email-submit');
    const login = $('admin-email-input').value.trim();
    const password = $('admin-email-password').value;
    const accountRole = $('admin-email-role').value || 'MAIN';
    showAdminEmailAlert('');
    btn.disabled = true;
    btn.textContent = 'Đang đăng nhập qua IP VPS...';
    try {
      const res = await fetch(`/api/vps/${encodeURIComponent(tag)}/email-login`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ login, password, accountRole }),
      });
      const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
      $('admin-email-password').value = '';

      if (data.ok) {
        closeAllModals();
        toast(`[${tag}] ${data.message || 'Đăng nhập thành công!'}`);
        return;
      }
      if (data.state === 'MFA_REQUIRED' && data.mfaSessionId) {
        adminMfaSessionId = data.mfaSessionId;
        $('admin-email-form').classList.add('hidden');
        $('admin-mfa-form').classList.remove('hidden');
        $('admin-mfa-code').value = '';
        showAdminEmailAlert(data.message || 'Cần nhập mã 2FA.');
        return;
      }
      showAdminEmailAlert(data.error || 'Đăng nhập thất bại.');
    } catch {
      $('admin-email-password').value = '';
      showAdminEmailAlert('Lỗi kết nối tới Central Host.');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Đăng Nhập Qua IP VPS';
    }
  });

  $('admin-mfa-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!adminMfaSessionId) return;
    const tag = $('token-vps-tag').value;
    const btn = $('btn-admin-mfa-submit');
    btn.disabled = true;
    try {
      const res = await fetch(`/api/vps/${encodeURIComponent(tag)}/email-login-mfa`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mfaSessionId: adminMfaSessionId,
          method: $('admin-mfa-method').value,
          code: $('admin-mfa-code').value.trim(),
        }),
      });
      const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
      if (data.ok) {
        adminMfaSessionId = '';
        closeAllModals();
        toast(`[${tag}] ${data.message || 'Xác minh 2FA thành công!'}`);
        return;
      }
      if (data.state === 'MFA_EXPIRED' || data.state === 'MFA_LOCKED') {
        adminMfaSessionId = '';
        $('admin-mfa-form').classList.add('hidden');
        $('admin-email-form').classList.remove('hidden');
      }
      showAdminEmailAlert(data.error || 'Mã 2FA không hợp lệ.');
    } catch {
      showAdminEmailAlert('Lỗi kết nối khi xác minh 2FA.');
    } finally {
      btn.disabled = false;
    }
  });

  $('btn-copy-portal-link').addEventListener('click', async () => {
    const url = $('portal-link-url-box').textContent;
    if (!url || !/^https?:\/\//i.test(url)) return;
    try {
      await navigator.clipboard.writeText(url);
      toast('Đã copy link đăng nhập web cho khách!');
    } catch {
      toast('Hãy bôi đen link và nhấn Ctrl+C.', 'warn');
    }
  });

  $('btn-regen-portal-link').addEventListener('click', () => {
    if (currentPortalTag) void generatePortalLink(currentPortalTag);
  });

  $('btn-dm-portal-link').addEventListener('click', async () => {
    if (!currentPortalTag) return;
    const btn = $('btn-dm-portal-link');
    btn.disabled = true;
    try {
      const res = await api(`/api/vps/${encodeURIComponent(currentPortalTag)}/send-portal-dm`, {
        method: 'POST',
        body: JSON.stringify({ ttlMinutes: 30 }),
      });
      if (res.portalUrl) $('portal-link-url-box').textContent = res.portalUrl;
      toast(res.message || 'Đã gửi DM link đăng nhập web cho khách!');
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      btn.disabled = false;
    }
  });

  // Admin Token Swap submit
  $('admin-token-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const tag = $('token-vps-tag').value;
    try {
      const res = await api(`/api/vps/${encodeURIComponent(tag)}/token`, {
        method: 'POST',
        body: JSON.stringify({
          mainToken: $('admin-main-token').value.trim(),
          altToken: $('admin-alt-token').value.trim(),
        }),
      });
      closeAllModals();
      toast(`[${tag}] ${res.message || 'Đã cập nhật Token thành công!'}`);
    } catch (err) {
      toast(`[${tag}] ${err.message}`, 'error');
    }
  });

  // Setup modal controls (Auto-SSH + Short VNC + 1-Click)
  document.querySelectorAll('.mini-tab').forEach((btn) => {
    btn.addEventListener('click', () => switchSetupTab(btn.dataset.setupTab));
  });

  $('setup-source-url').addEventListener('change', refreshSetupCommand);
  $('setup-hub-url').addEventListener('change', () => {
    $('ssh-hub-url').value = $('setup-hub-url').value.trim();
    void refreshSetupCommand();
  });
  $('ssh-hub-url').addEventListener('input', (e) => {
    updateLocalHubWarning(e.target.value);
    $('setup-hub-url').value = e.target.value.trim();
  });

  $('btn-copy-short').addEventListener('click', async () => {
    const cmd = $('setup-short-box').textContent;
    try {
      await navigator.clipboard.writeText(cmd);
      toast('Đã copy lệnh siêu ngắn VNC!');
    } catch {
      toast('Không thể copy tự động — hãy bôi đen và Ctrl+C.', 'warn');
    }
  });

  $('btn-copy-setup').addEventListener('click', async () => {
    const cmd = $('setup-command-box').textContent;
    try {
      await navigator.clipboard.writeText(cmd);
      toast('Đã copy lệnh setup 1 chạm!');
    } catch {
      toast('Không thể copy tự động — hãy bôi đen và Ctrl+C.', 'warn');
    }
  });

  $('ssh-provision-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!currentSetupTag) return;
    const btn = $('btn-run-ssh');
    btn.disabled = true;
    btn.textContent = 'Đang kết nối SSH & cài đặt...';
    $('ssh-live-terminal').innerHTML = '';
    appendSshLogLine(`[Web] Đang khởi tạo kết nối SSH tới ${$('ssh-host-port').value.trim()}...`);

    try {
      const res = await api(`/api/vps/${encodeURIComponent(currentSetupTag)}/ssh-provision`, {
        method: 'POST',
        body: JSON.stringify({
          hostPort: $('ssh-host-port').value.trim(),
          username: $('ssh-username').value.trim() || 'root',
          password: $('ssh-password').value,
          hubUrl: $('ssh-hub-url').value.trim(),
          toolDir: $('ssh-tool-dir').value.trim() || '/root/streambadge',
          sourceUrl: $('ssh-source-url').value.trim(),
          keepExistingTool: $('ssh-keep-existing').checked,
        }),
      });
      $('ssh-password').value = '';
      toast(res.message || `Đã cài tự động ${currentSetupTag} qua SSH thành công!`);
    } catch (err) {
      // Chỉ xóa mật khẩu ngay khi sai mật khẩu; giữ nguyên nếu lỗi mạng/NAT tạm thời để bấm thử lại nhanh (vẫn tự xóa khi đóng modal)
      if (/Sai mật khẩu|Đăng nhập SSH thất bại|Authentication/i.test(err.message || '')) {
        $('ssh-password').value = '';
      }
      if (/HTTP\s*(504|502|524)|Gateway Timeout|quá thời gian chờ/i.test(err.message || '')) {
        appendSshLogLine(`[SSH WARN] Phản hồi HTTP tạm timeout (${err.message}). Tiến trình cài đặt ngầm vẫn có thể đang chạy tiếp — hãy theo dõi log live phía trên hoặc chờ 1–2 phút rồi kiểm tra trạng thái VPS.`);
        toast('Cổng proxy tạm timeout, nhưng cài đặt ngầm vẫn đang chạy tiếp — xem log live!', 'warn');
      } else {
        appendSshLogLine(`[LOI] ${err.message}`);
        toast(err.message, 'error');
      }
    } finally {
      btn.disabled = false;
      btn.textContent = 'Bắt Đầu Cài Tự Động Qua SSH';
    }
  });

  // Stream Config Modal (Ảnh + Room ID + Server ID)
  $('stream-image-file').addEventListener('change', (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) {
      state.pendingStreamImageBase64 = '';
      return;
    }
    if (file.size > 6.5 * 1024 * 1024) {
      toast('File ảnh quá lớn (chọn ảnh <= 6MB).', 'error');
      e.target.value = '';
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      state.pendingStreamImageBase64 = String(reader.result || '');
      $('stream-image-url').value = '';
      $('stream-preview-img').src = state.pendingStreamImageBase64;
      $('stream-preview-label').textContent = `Ảnh mới: ${file.name} (${Math.round(file.size / 1024)} KB)`;
      $('stream-preview-wrap').classList.remove('hidden');
    };
    reader.readAsDataURL(file);
  });

  $('stream-image-url').addEventListener('input', (e) => {
    const val = e.target.value.trim();
    if (/^https?:\/\//i.test(val)) {
      state.pendingStreamImageBase64 = '';
      $('stream-image-file').value = '';
      $('stream-preview-img').src = val;
      $('stream-preview-label').textContent = 'Ảnh từ URL';
      $('stream-preview-wrap').classList.remove('hidden');
    } else if (!state.pendingStreamImageBase64) {
      $('stream-preview-wrap').classList.add('hidden');
    }
  });

  $('btn-clear-stream-img').addEventListener('click', () => {
    state.pendingStreamImageBase64 = '';
    $('stream-image-file').value = '';
    $('stream-image-url').value = '';
    $('stream-preview-wrap').classList.add('hidden');
  });

  $('stream-config-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const tag = $('stream-vps-tag').value;
    const btn = $('btn-save-stream-cfg');
    btn.disabled = true;
    btn.textContent = 'Đang đẩy cấu hình & ảnh xuống VPS...';
    try {
      const res = await api(`/api/vps/${encodeURIComponent(tag)}/stream-config`, {
        method: 'POST',
        body: JSON.stringify({
          streamEnabled: $('stream-enabled-check').checked,
          guildId: $('stream-guild-id').value.trim(),
          voiceChannelId: $('stream-voice-id').value.trim(),
          gameName: $('stream-game-name').value.trim(),
          imageUrl: $('stream-image-url').value.trim(),
          imageBase64: state.pendingStreamImageBase64,
          restart: $('stream-restart-check').checked,
        }),
      });
      closeAllModals();
      toast(`[${tag}] ${res.message || 'Đã cập nhật Ảnh & Phòng Stream thành công!'}`);
    } catch (err) {
      toast(`[${tag}] ${err.message}`, 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Lưu & Áp Dụng Xuống VPS Ngay';
    }
  });

  $('btn-rotate-secret').addEventListener('click', async () => {
    if (!currentSetupTag) return;
    if (!window.confirm(`Đổi AGENT_SECRET mới cho ${currentSetupTag}? VPS cũ sẽ bị ngắt kết nối cho tới khi chạy lại lệnh setup.`)) {
      return;
    }
    try {
      const data = await api(`/api/vps/${encodeURIComponent(currentSetupTag)}/rotate-secret`, {
        method: 'POST',
      });
      $('setup-command-box').textContent = data.installCommand;
      toast(`Đã tạo AGENT_SECRET mới cho ${currentSetupTag}.`, 'warn');
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  // Close modals
  document.querySelectorAll('.modal-close').forEach((btn) => {
    btn.addEventListener('click', closeAllModals);
  });
  document.querySelectorAll('.modal-backdrop').forEach((backdrop) => {
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) closeAllModals();
    });
  });

  // Tab 2 handlers
  $('fault-cards').addEventListener('click', async (e) => {
    const card = e.target.closest('button[data-jump-log]');
    if (!card) return;
    await selectLogVpsAndFetch(card.dataset.jumpLog);
  });

  $('log-vps-select').addEventListener('change', (e) => {
    void selectLogVpsAndFetch(e.target.value);
  });

  $('log-errors-only').addEventListener('change', renderLogTerminal);
  $('btn-pull-logs').addEventListener('click', () => {
    if (state.selectedLogVps) void selectLogVpsAndFetch(state.selectedLogVps);
  });

  $('btn-log-restart').addEventListener('click', async () => {
    if (!state.selectedLogVps) return;
    try {
      const res = await api(`/api/vps/${encodeURIComponent(state.selectedLogVps)}/control`, {
        method: 'POST',
        body: JSON.stringify({ action: 'restart' }),
      });
      toast(`[${state.selectedLogVps}] ${res.message}`);
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  $('btn-log-swap-token').addEventListener('click', () => {
    if (!state.selectedLogVps) return;
    openTokenOrEmailModal(state.selectedLogVps);
  });

  $('btn-refresh-incidents').addEventListener('click', async () => {
    try {
      const data = await api('/api/incidents?limit=60');
      state.incidents = data.incidents || [];
      renderIncidents();
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  // Tab 3 live preview bindings
  const liveInputs = [
    'panel-title',
    'panel-description',
    'panel-footer',
    'panel-accent-color',
    'panel-banner-url',
    'panel-thumb-url',
    'btn-weblogin-label',
    'btn-weblogin-emoji',
    'btn-token-label',
    'btn-token-emoji',
    'btn-renew-label',
    'btn-renew-emoji',
    'btn-restart-label',
    'btn-restart-emoji',
  ];
  for (const id of liveInputs) {
    $(id).addEventListener('input', renderPanelLivePreview);
  }

  $('panel-accent-picker').addEventListener('input', (e) => {
    $('panel-accent-color').value = e.target.value.toUpperCase();
    renderPanelLivePreview();
  });

  $('panel-accent-color').addEventListener('input', (e) => {
    const val = e.target.value.trim();
    if (/^#[0-9a-fA-F]{6}$/.test(val)) {
      $('panel-accent-picker').value = val;
    }
  });

  $('btn-clear-accent').addEventListener('click', () => {
    $('panel-accent-color').value = '';
    renderPanelLivePreview();
    toast('Đã chuyển sang chế độ Trong suốt (không viền màu).');
  });

  document.querySelectorAll('.pick-emoji-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeEmojiTargetInput = btn.dataset.target;
      $('emoji-target-name').textContent = btn.dataset.target;
      $('emoji-drawer').classList.remove('hidden');
    });
  });

  $('close-emoji-drawer').addEventListener('click', () => {
    $('emoji-drawer').classList.add('hidden');
  });

  $('server-emoji-grid').addEventListener('click', (e) => {
    const pick = e.target.closest('button[data-emoji-val]');
    if (!pick || !state.activeEmojiTargetInput) return;
    $(state.activeEmojiTargetInput).value = pick.dataset.emojiVal;
    renderPanelLivePreview();
    $('emoji-drawer').classList.add('hidden');
  });

  $('btn-refresh-discord-meta').addEventListener('click', async () => {
    await loadDiscordMeta();
    toast('Đã đồng bộ Emoji & Kênh từ Server Discord.');
  });

  function collectPanelPayload(forceNew = false) {
    return {
      channel_id: $('panel-channel-id').value.trim(),
      title: $('panel-title').value.trim(),
      description: $('panel-description').value.trim(),
      footer_text: $('panel-footer').value.trim(),
      accent_color: $('panel-accent-color').value.trim(),
      banner_url: $('panel-banner-url').value.trim(),
      thumbnail_url: $('panel-thumb-url').value.trim(),
      btn_weblogin_label: $('btn-weblogin-label').value.trim(),
      btn_weblogin_emoji: $('btn-weblogin-emoji').value.trim(),
      btn_token_label: $('btn-token-label').value.trim(),
      btn_token_emoji: $('btn-token-emoji').value.trim(),
      btn_renew_label: $('btn-renew-label').value.trim(),
      btn_renew_emoji: $('btn-renew-emoji').value.trim(),
      btn_restart_label: $('btn-restart-label').value.trim(),
      btn_restart_emoji: $('btn-restart-emoji').value.trim(),
      publish: true,
      forceNew,
    };
  }

  $('panel-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const res = await api('/api/panel', {
        method: 'PUT',
        body: JSON.stringify(collectPanelPayload(false)),
      });
      fillPanelForm(res.panel);
      if (res.discordResult && res.discordResult.ok && !res.discordResult.skipped) {
        toast('Đã lưu & cập nhật nóng Panel V2 trên Discord!');
      } else if (res.discordResult && res.discordResult.error) {
        toast(`Đã lưu SQLite, nhưng Discord báo: ${res.discordResult.error}`, 'warn');
      } else {
        toast('Đã lưu cấu hình Panel V2 vào SQLite.');
      }
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  $('btn-deploy-new-panel').addEventListener('click', async () => {
    const channelId = $('panel-channel-id').value.trim();
    if (!channelId) {
      toast('Hãy chọn Kênh Discord đích trước khi gửi Panel mới.', 'warn');
      return;
    }
    try {
      const res = await api('/api/panel', {
        method: 'PUT',
        body: JSON.stringify(collectPanelPayload(true)),
      });
      fillPanelForm(res.panel);
      if (res.discordResult && res.discordResult.ok) {
        toast('Đã gửi tin nhắn Panel V2 mới thành công!');
      } else {
        toast(res.discordResult?.error || 'Không thể gửi Panel lên Discord.', 'error');
      }
    } catch (err) {
      toast(err.message, 'error');
    }
  });

  void bootstrap();
})();
