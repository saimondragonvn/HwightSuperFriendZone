'use strict';

const fs = require('fs');
const path = require('path');
const {
  generateSecret,
  hashOpaqueToken,
  redactSecrets,
  normalizeHexColor,
  computeDaysUntilExpiry,
} = require('../utils/security');

function openSqliteDriver(dbPath) {
  const dir = path.dirname(dbPath);
  if (!fs.existsSync(dir)) {
    fs.mkdirSync(dir, { recursive: true });
  }

  try {
    const BetterSqlite3 = require('better-sqlite3');
    const db = new BetterSqlite3(dbPath);
    db.pragma('journal_mode = WAL');
    db.pragma('synchronous = NORMAL');
    db.pragma('foreign_keys = ON');
    return { driver: 'better-sqlite3', db };
  } catch (betterErr) {
    try {
      const { DatabaseSync } = require('node:sqlite');
      const db = new DatabaseSync(dbPath);
      db.exec('PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL; PRAGMA foreign_keys = ON;');
      return { driver: 'node:sqlite', db };
    } catch (nativeErr) {
      throw new Error(
        `Không thể khởi tạo SQLite (better-sqlite3: ${betterErr.message} | node:sqlite: ${nativeErr.message})`
      );
    }
  }
}

const DEFAULT_PANEL_CONFIG = Object.freeze({
  guild_id: '',
  channel_id: '',
  message_id: '',
  title: 'StreamFarming VPS Control',
  description:
    'Quản lý riêng VPS treo tool của bạn ngay tại đây.\nĐổi Token tức thì, xem log sạch hoặc khởi động lại chỉ bằng 1 chạm.',
  footer_text: 'Hệ thống cô lập 1 Khách = 1 VPS • Phản hồi riêng tư',
  accent_color: '',
  banner_url: '',
  thumbnail_url: '',
  btn_token_label: 'Thay Token',
  btn_token_emoji: '🔑',
  btn_weblogin_label: 'Đăng Nhập Web',
  btn_weblogin_emoji: '🌐',
  btn_logs_label: 'Xem Log',
  btn_logs_emoji: '📜',
  btn_link_label: 'Link Quản Lý VPS',
  btn_link_emoji: '🔗',
  btn_renew_label: 'Xem Hạn VPS',
  btn_renew_emoji: '⏳',
  btn_restart_label: 'Restart',
  btn_restart_emoji: '🔄',
});

class ControlPlaneDatabase {
  constructor(dbPath) {
    this.dbPath = dbPath;
    const opened = openSqliteDriver(dbPath);
    this.driver = opened.driver;
    this.db = opened.db;
    this._initSchema();
  }

  _initSchema() {
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS vps_nodes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vps_tag TEXT NOT NULL UNIQUE,
        customer_discord_id TEXT NOT NULL,
        customer_username TEXT NOT NULL DEFAULT '',
        vps_panel_link TEXT NOT NULL DEFAULT '',
        vps_renew_link TEXT NOT NULL DEFAULT '',
        expires_at TEXT NOT NULL DEFAULT '',
        renew_reminder_sent_for TEXT NOT NULL DEFAULT '',
        stream_enabled INTEGER NOT NULL DEFAULT 1,
        stream_guild_id TEXT NOT NULL DEFAULT '',
        stream_voice_channel_id TEXT NOT NULL DEFAULT '',
        stream_image_url TEXT NOT NULL DEFAULT '',
        stream_game_name TEXT NOT NULL DEFAULT '',
        agent_secret TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'OFFLINE',
        last_error TEXT NOT NULL DEFAULT '',
        last_error_at TEXT DEFAULT NULL,
        last_seen_at TEXT DEFAULT NULL,
        account_tag TEXT NOT NULL DEFAULT '',
        external_ip TEXT NOT NULL DEFAULT '',
        cpu_percent REAL NOT NULL DEFAULT 0,
        ram_used_mb REAL NOT NULL DEFAULT 0,
        ram_total_mb REAL NOT NULL DEFAULT 0,
        agent_ram_mb REAL NOT NULL DEFAULT 0,
        uptime_sec INTEGER NOT NULL DEFAULT 0,
        tool_pid INTEGER DEFAULT NULL,
        token_die_notified INTEGER NOT NULL DEFAULT 0,
        dm_failed_reason TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now'))
      );

      CREATE INDEX IF NOT EXISTS idx_vps_nodes_customer
        ON vps_nodes(customer_discord_id);

      CREATE INDEX IF NOT EXISTS idx_vps_nodes_status
        ON vps_nodes(status);

      CREATE TABLE IF NOT EXISTS panel_config (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        guild_id TEXT NOT NULL DEFAULT '',
        channel_id TEXT NOT NULL DEFAULT '',
        message_id TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        footer_text TEXT NOT NULL DEFAULT '',
        accent_color TEXT NOT NULL DEFAULT '',
        banner_url TEXT NOT NULL DEFAULT '',
        thumbnail_url TEXT NOT NULL DEFAULT '',
        btn_token_label TEXT NOT NULL DEFAULT 'Thay Token',
        btn_token_emoji TEXT NOT NULL DEFAULT '🔑',
        btn_weblogin_label TEXT NOT NULL DEFAULT 'Đăng Nhập Web',
        btn_weblogin_emoji TEXT NOT NULL DEFAULT '🌐',
        btn_logs_label TEXT NOT NULL DEFAULT 'Xem Log',
        btn_logs_emoji TEXT NOT NULL DEFAULT '📜',
        btn_link_label TEXT NOT NULL DEFAULT 'Link Quản Lý VPS',
        btn_link_emoji TEXT NOT NULL DEFAULT '🔗',
        btn_renew_label TEXT NOT NULL DEFAULT 'Gia Hạn VPS',
        btn_renew_emoji TEXT NOT NULL DEFAULT '💳',
        btn_restart_label TEXT NOT NULL DEFAULT 'Restart',
        btn_restart_emoji TEXT NOT NULL DEFAULT '🔄',
        updated_at TEXT NOT NULL DEFAULT (datetime('now'))
      );

      CREATE TABLE IF NOT EXISTS incident_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vps_tag TEXT NOT NULL,
        customer_discord_id TEXT NOT NULL DEFAULT '',
        level TEXT NOT NULL DEFAULT 'INFO',
        category TEXT NOT NULL DEFAULT 'SYSTEM',
        message TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
      );

      CREATE INDEX IF NOT EXISTS idx_incident_events_created
        ON incident_events(created_at DESC);

      CREATE INDEX IF NOT EXISTS idx_incident_events_vps
        ON incident_events(vps_tag, id DESC);

      CREATE TABLE IF NOT EXISTS portal_sessions (
        token_hash TEXT PRIMARY KEY,
        vps_tag TEXT NOT NULL,
        customer_discord_id TEXT NOT NULL,
        created_by TEXT NOT NULL DEFAULT 'customer',
        expires_at INTEGER NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
      );

      CREATE INDEX IF NOT EXISTS idx_portal_sessions_expires
        ON portal_sessions(expires_at);
    `);

    this._ensureColumn('vps_nodes', 'vps_renew_link', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('vps_nodes', 'expires_at', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('vps_nodes', 'renew_reminder_sent_for', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('vps_nodes', 'stream_enabled', 'INTEGER NOT NULL DEFAULT 1');
    this._ensureColumn('vps_nodes', 'stream_guild_id', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('vps_nodes', 'stream_voice_channel_id', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('vps_nodes', 'stream_image_url', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('vps_nodes', 'stream_game_name', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('vps_nodes', 'external_ip', "TEXT NOT NULL DEFAULT ''");
    this._ensureColumn('panel_config', 'btn_weblogin_label', "TEXT NOT NULL DEFAULT 'Đăng Nhập Web'");
    this._ensureColumn('panel_config', 'btn_weblogin_emoji', "TEXT NOT NULL DEFAULT '🌐'");
    this._ensureColumn('panel_config', 'btn_renew_label', "TEXT NOT NULL DEFAULT 'Xem Hạn VPS'");
    this._ensureColumn('panel_config', 'btn_renew_emoji', "TEXT NOT NULL DEFAULT '⏳'");
    // Đồng bộ tên nút mặc định cũ 'Gia Hạn VPS' -> 'Xem Hạn VPS' (giữ nguyên emoji server đã chọn)
    this.db
      .prepare("UPDATE panel_config SET btn_renew_label = 'Xem Hạn VPS' WHERE id = 1 AND btn_renew_label = 'Gia Hạn VPS'")
      .run();

    const existingPanel = this.db.prepare('SELECT id FROM panel_config WHERE id = 1').get();
    if (!existingPanel) {
      this.db
        .prepare(
          `INSERT INTO panel_config (
            id, guild_id, channel_id, message_id, title, description, footer_text,
            accent_color, banner_url, thumbnail_url,
            btn_token_label, btn_token_emoji,
            btn_logs_label, btn_logs_emoji,
            btn_link_label, btn_link_emoji,
            btn_renew_label, btn_renew_emoji,
            btn_restart_label, btn_restart_emoji
          ) VALUES (
            1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
          )`
        )
        .run(
          DEFAULT_PANEL_CONFIG.guild_id,
          DEFAULT_PANEL_CONFIG.channel_id,
          DEFAULT_PANEL_CONFIG.message_id,
          DEFAULT_PANEL_CONFIG.title,
          DEFAULT_PANEL_CONFIG.description,
          DEFAULT_PANEL_CONFIG.footer_text,
          DEFAULT_PANEL_CONFIG.accent_color,
          DEFAULT_PANEL_CONFIG.banner_url,
          DEFAULT_PANEL_CONFIG.thumbnail_url,
          DEFAULT_PANEL_CONFIG.btn_token_label,
          DEFAULT_PANEL_CONFIG.btn_token_emoji,
          DEFAULT_PANEL_CONFIG.btn_logs_label,
          DEFAULT_PANEL_CONFIG.btn_logs_emoji,
          DEFAULT_PANEL_CONFIG.btn_link_label,
          DEFAULT_PANEL_CONFIG.btn_link_emoji,
          DEFAULT_PANEL_CONFIG.btn_renew_label,
          DEFAULT_PANEL_CONFIG.btn_renew_emoji,
          DEFAULT_PANEL_CONFIG.btn_restart_label,
          DEFAULT_PANEL_CONFIG.btn_restart_emoji
        );
    }
  }

  _ensureColumn(tableName, columnName, columnDef) {
    const cols = this.db.prepare(`PRAGMA table_info(${tableName})`).all();
    if (!cols.some((c) => c.name === columnName)) {
      this.db.exec(`ALTER TABLE ${tableName} ADD COLUMN ${columnName} ${columnDef}`);
    }
  }

  close() {
    this.db.close();
  }

  markAllOfflineOnBoot() {
    this.db
      .prepare(
        `UPDATE vps_nodes
         SET status = CASE WHEN status = 'TOKEN_DIE' THEN 'TOKEN_DIE' ELSE 'OFFLINE' END,
             tool_pid = NULL,
             updated_at = datetime('now')`
      )
      .run();
  }

  listVpsNodes({ onlyErrors = false, search = '' } = {}) {
    const clauses = [];
    const params = [];

    if (onlyErrors) {
      clauses.push(`(status IN ('TOKEN_DIE', 'ERROR', 'OFFLINE') OR dm_failed_reason != '')`);
    }

    const q = String(search || '').trim().toLowerCase();
    if (q) {
      clauses.push(
        `(LOWER(vps_tag) LIKE ? OR customer_discord_id LIKE ? OR LOWER(customer_username) LIKE ? OR LOWER(notes) LIKE ?)`
      );
      const pattern = `%${q}%`;
      params.push(pattern, pattern, pattern, pattern);
    }

    const whereSql = clauses.length > 0 ? `WHERE ${clauses.join(' AND ')}` : '';
    return this.db
      .prepare(
        `SELECT * FROM vps_nodes
         ${whereSql}
         ORDER BY
           CASE status
             WHEN 'TOKEN_DIE' THEN 1
             WHEN 'ERROR' THEN 2
             WHEN 'OFFLINE' THEN 3
             WHEN 'STOPPED' THEN 4
             ELSE 5
           END ASC,
           vps_tag ASC`
      )
      .all(...params);
  }

  getVpsByTag(vpsTag) {
    return (
      this.db
        .prepare('SELECT * FROM vps_nodes WHERE vps_tag = ?')
        .get(String(vpsTag || '').trim().toUpperCase()) || null
    );
  }

  listVpsByCustomer(customerDiscordId) {
    return this.db
      .prepare(
        `SELECT * FROM vps_nodes
         WHERE customer_discord_id = ?
         ORDER BY vps_tag ASC`
      )
      .all(String(customerDiscordId || '').trim());
  }

  getCustomerOwnedVps(vpsTag, customerDiscordId) {
    return (
      this.db
        .prepare(
          `SELECT * FROM vps_nodes
           WHERE vps_tag = ? AND customer_discord_id = ?`
        )
        .get(String(vpsTag || '').trim().toUpperCase(), String(customerDiscordId || '').trim()) ||
      null
    );
  }

  createVpsNode({
    vps_tag,
    customer_discord_id,
    customer_username = '',
    vps_panel_link = '',
    vps_renew_link = '',
    expires_at = '',
    notes = '',
  }) {
    const tag = String(vps_tag).trim().toUpperCase();
    const secret = generateSecret(32);

    this.db
      .prepare(
        `INSERT INTO vps_nodes (
          vps_tag, customer_discord_id, customer_username,
          vps_panel_link, vps_renew_link, expires_at, agent_secret, notes, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OFFLINE')`
      )
      .run(
        tag,
        String(customer_discord_id).trim(),
        String(customer_username || '').trim(),
        String(vps_panel_link || '').trim(),
        String(vps_renew_link || '').trim(),
        String(expires_at || '').trim(),
        secret,
        String(notes || '').trim()
      );

    return this.getVpsByTag(tag);
  }

  updateVpsNode(vpsTag, patch) {
    const existing = this.getVpsByTag(vpsTag);
    if (!existing) return null;

    const nextCustomerId =
      patch.customer_discord_id !== undefined
        ? String(patch.customer_discord_id).trim()
        : existing.customer_discord_id;
    const customerChanged = nextCustomerId !== existing.customer_discord_id;

    const nextUsername =
      patch.customer_username !== undefined
        ? String(patch.customer_username).trim()
        : customerChanged
        ? ''
        : existing.customer_username;

    const nextLink =
      patch.vps_panel_link !== undefined
        ? String(patch.vps_panel_link).trim()
        : existing.vps_panel_link;

    const nextRenewLink =
      patch.vps_renew_link !== undefined
        ? String(patch.vps_renew_link).trim()
        : existing.vps_renew_link;

    const nextExpiresAt =
      patch.expires_at !== undefined
        ? String(patch.expires_at).trim()
        : existing.expires_at || '';
    const expiryChanged = nextExpiresAt !== (existing.expires_at || '');

    const nextNotes =
      patch.notes !== undefined ? String(patch.notes).trim() : existing.notes;

    this.db
      .prepare(
        `UPDATE vps_nodes
         SET customer_discord_id = ?,
             customer_username = ?,
             vps_panel_link = ?,
             vps_renew_link = ?,
             expires_at = ?,
             renew_reminder_sent_for = CASE WHEN ? = 1 OR ? = 1 THEN '' ELSE renew_reminder_sent_for END,
             notes = ?,
             token_die_notified = CASE WHEN ? = 1 THEN 0 ELSE token_die_notified END,
             dm_failed_reason = CASE WHEN ? = 1 THEN '' ELSE dm_failed_reason END,
             updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(
        nextCustomerId,
        nextUsername,
        nextLink,
        nextRenewLink,
        nextExpiresAt,
        customerChanged ? 1 : 0,
        expiryChanged ? 1 : 0,
        nextNotes,
        customerChanged ? 1 : 0,
        customerChanged ? 1 : 0,
        existing.vps_tag
      );

    const updated = this.getVpsByTag(existing.vps_tag);
    if (customerChanged) {
      this.revokePortalSessionsForVps(existing.vps_tag);
    }
    return updated;
  }

  updateVpsStreamConfig(vpsTag, patch = {}) {
    const existing = this.getVpsByTag(vpsTag);
    if (!existing) return null;

    const nextEnabled =
      patch.stream_enabled !== undefined
        ? patch.stream_enabled
          ? 1
          : 0
        : existing.stream_enabled ?? 1;
    const nextGuild =
      patch.stream_guild_id !== undefined
        ? String(patch.stream_guild_id || '').trim()
        : existing.stream_guild_id || '';
    const nextVoice =
      patch.stream_voice_channel_id !== undefined
        ? String(patch.stream_voice_channel_id || '').trim()
        : existing.stream_voice_channel_id || '';
    const nextImage =
      patch.stream_image_url !== undefined
        ? String(patch.stream_image_url || '').trim()
        : existing.stream_image_url || '';
    const nextGame =
      patch.stream_game_name !== undefined
        ? String(patch.stream_game_name || '').trim().slice(0, 80)
        : existing.stream_game_name || '';

    this.db
      .prepare(
        `UPDATE vps_nodes
         SET stream_enabled = ?,
             stream_guild_id = ?,
             stream_voice_channel_id = ?,
             stream_image_url = ?,
             stream_game_name = ?,
             updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(nextEnabled, nextGuild, nextVoice, nextImage, nextGame, existing.vps_tag);

    return this.getVpsByTag(existing.vps_tag);
  }

  markRenewReminderSent(vpsTag, expiresAt) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    this.db
      .prepare(
        `UPDATE vps_nodes
         SET renew_reminder_sent_for = ?, updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(String(expiresAt || '').trim(), tag);
    return this.getVpsByTag(tag);
  }

  listExpiringNodesForReminder(daysBefore = 3) {
    const rows = this.db
      .prepare(
        `SELECT * FROM vps_nodes
         WHERE expires_at != '' AND vps_renew_link != ''
           AND renew_reminder_sent_for != expires_at`
      )
      .all();

    return rows.filter((node) => {
      const daysLeft = computeDaysUntilExpiry(node.expires_at);
      return daysLeft !== null && daysLeft <= daysBefore && daysLeft >= -1;
    });
  }

  updateCustomerUsername(customerDiscordId, username) {
    if (!customerDiscordId || !username) return;
    this.db
      .prepare(
        `UPDATE vps_nodes
         SET customer_username = ?, updated_at = datetime('now')
         WHERE customer_discord_id = ?`
      )
      .run(String(username).trim(), String(customerDiscordId).trim());
  }

  updateCustomerVpsLink(vpsTag, customerDiscordId, link) {
    const owned = this.getCustomerOwnedVps(vpsTag, customerDiscordId);
    if (!owned) return null;

    this.db
      .prepare(
        `UPDATE vps_nodes
         SET vps_panel_link = ?, updated_at = datetime('now')
         WHERE vps_tag = ? AND customer_discord_id = ?`
      )
      .run(String(link || '').trim(), owned.vps_tag, owned.customer_discord_id);

    return this.getVpsByTag(owned.vps_tag);
  }

  rotateAgentSecret(vpsTag) {
    const existing = this.getVpsByTag(vpsTag);
    if (!existing) return null;
    const secret = generateSecret(32);
    this.db
      .prepare(
        `UPDATE vps_nodes
         SET agent_secret = ?, updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(secret, existing.vps_tag);
    return this.getVpsByTag(existing.vps_tag);
  }

  deleteVpsNode(vpsTag) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    this.revokePortalSessionsForVps(tag);
    const res = this.db.prepare('DELETE FROM vps_nodes WHERE vps_tag = ?').run(tag);
    return Number(res.changes || 0) > 0;
  }

  updateAgentTelemetry(vpsTag, telemetry) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const existing = this.getVpsByTag(tag);
    if (!existing) return null;

    const status = telemetry.status || existing.status || 'RUNNING';
    const safeError =
      telemetry.lastError !== undefined
        ? redactSecrets(String(telemetry.lastError || '')).slice(0, 500)
        : existing.last_error;

    const isErrorStatus = status === 'TOKEN_DIE' || status === 'ERROR';
    const lastErrorAt =
      isErrorStatus && telemetry.lastError
        ? new Date().toISOString()
        : existing.last_error_at;

    const resetNotify = status === 'RUNNING' ? 0 : existing.token_die_notified;
    const nextDmFailed = status === 'RUNNING' ? '' : existing.dm_failed_reason;

    this.db
      .prepare(
        `UPDATE vps_nodes
         SET status = ?,
             last_error = ?,
             last_error_at = ?,
             last_seen_at = ?,
             account_tag = ?,
             external_ip = ?,
             cpu_percent = ?,
             ram_used_mb = ?,
             ram_total_mb = ?,
             agent_ram_mb = ?,
             uptime_sec = ?,
             tool_pid = ?,
             token_die_notified = ?,
             dm_failed_reason = ?,
             updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(
        status,
        safeError,
        lastErrorAt,
        new Date().toISOString(),
        telemetry.accountTag !== undefined
          ? String(telemetry.accountTag || '').slice(0, 100)
          : existing.account_tag,
        telemetry.externalIp
          ? String(telemetry.externalIp).trim().slice(0, 64)
          : existing.external_ip || '',
        Number(telemetry.cpuPercent ?? existing.cpu_percent) || 0,
        Number(telemetry.ramUsedMb ?? existing.ram_used_mb) || 0,
        Number(telemetry.ramTotalMb ?? existing.ram_total_mb) || 0,
        Number(telemetry.agentRamMb ?? existing.agent_ram_mb) || 0,
        Math.max(0, Math.floor(Number(telemetry.uptimeSec ?? existing.uptime_sec) || 0)),
        telemetry.toolPid !== undefined ? telemetry.toolPid : existing.tool_pid,
        resetNotify,
        nextDmFailed,
        tag
      );

    return this.getVpsByTag(tag);
  }

  setVpsStatus(vpsTag, status, lastError = null) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    const existing = this.getVpsByTag(tag);
    if (!existing) return null;

    const safeError =
      lastError !== null
        ? redactSecrets(String(lastError)).slice(0, 500)
        : existing.last_error;

    const isErr = status === 'TOKEN_DIE' || status === 'ERROR' || status === 'OFFLINE';
    const lastErrorAt = isErr && lastError ? new Date().toISOString() : existing.last_error_at;

    this.db
      .prepare(
        `UPDATE vps_nodes
         SET status = ?,
             last_error = ?,
             last_error_at = ?,
             tool_pid = CASE WHEN ? = 'OFFLINE' THEN NULL ELSE tool_pid END,
             token_die_notified = CASE WHEN ? = 'RUNNING' THEN 0 ELSE token_die_notified END,
             dm_failed_reason = CASE WHEN ? = 'RUNNING' THEN '' ELSE dm_failed_reason END,
             updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(status, safeError, lastErrorAt, status, status, status, tag);

    return this.getVpsByTag(tag);
  }

  markTokenDieNotified(vpsTag, dmFailedReason = '') {
    const tag = String(vpsTag || '').trim().toUpperCase();
    this.db
      .prepare(
        `UPDATE vps_nodes
         SET token_die_notified = 1,
             dm_failed_reason = ?,
             updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(redactSecrets(String(dmFailedReason || '')).slice(0, 300), tag);
    return this.getVpsByTag(tag);
  }

  resetTokenDieNotified(vpsTag) {
    const tag = String(vpsTag || '').trim().toUpperCase();
    this.db
      .prepare(
        `UPDATE vps_nodes
         SET token_die_notified = 0,
             dm_failed_reason = '',
             last_error = '',
             updated_at = datetime('now')
         WHERE vps_tag = ?`
      )
      .run(tag);
    return this.getVpsByTag(tag);
  }

  getPanelConfig() {
    const row = this.db.prepare('SELECT * FROM panel_config WHERE id = 1').get();
    return row ? { ...DEFAULT_PANEL_CONFIG, ...row } : { ...DEFAULT_PANEL_CONFIG };
  }

  updatePanelConfig(patch) {
    const current = this.getPanelConfig();
    const next = {
      guild_id: patch.guild_id !== undefined ? String(patch.guild_id).trim() : current.guild_id,
      channel_id:
        patch.channel_id !== undefined ? String(patch.channel_id).trim() : current.channel_id,
      message_id:
        patch.message_id !== undefined ? String(patch.message_id).trim() : current.message_id,
      title:
        patch.title !== undefined
          ? String(patch.title).trim().slice(0, 120) || DEFAULT_PANEL_CONFIG.title
          : current.title,
      description:
        patch.description !== undefined
          ? String(patch.description).trim().slice(0, 600)
          : current.description,
      footer_text:
        patch.footer_text !== undefined
          ? String(patch.footer_text).trim().slice(0, 160)
          : current.footer_text,
      accent_color:
        patch.accent_color !== undefined
          ? normalizeHexColor(patch.accent_color, current.accent_color)
          : current.accent_color,
      banner_url:
        patch.banner_url !== undefined ? String(patch.banner_url).trim() : current.banner_url,
      thumbnail_url:
        patch.thumbnail_url !== undefined
          ? String(patch.thumbnail_url).trim()
          : current.thumbnail_url,
      btn_token_label:
        patch.btn_token_label !== undefined
          ? String(patch.btn_token_label).trim().slice(0, 60) || DEFAULT_PANEL_CONFIG.btn_token_label
          : current.btn_token_label,
      btn_token_emoji:
        patch.btn_token_emoji !== undefined
          ? String(patch.btn_token_emoji).trim().slice(0, 80)
          : current.btn_token_emoji,
      btn_weblogin_label:
        patch.btn_weblogin_label !== undefined
          ? String(patch.btn_weblogin_label).trim().slice(0, 60) || DEFAULT_PANEL_CONFIG.btn_weblogin_label
          : current.btn_weblogin_label,
      btn_weblogin_emoji:
        patch.btn_weblogin_emoji !== undefined
          ? String(patch.btn_weblogin_emoji).trim().slice(0, 80)
          : current.btn_weblogin_emoji,
      btn_logs_label:
        patch.btn_logs_label !== undefined
          ? String(patch.btn_logs_label).trim().slice(0, 60) || DEFAULT_PANEL_CONFIG.btn_logs_label
          : current.btn_logs_label,
      btn_logs_emoji:
        patch.btn_logs_emoji !== undefined
          ? String(patch.btn_logs_emoji).trim().slice(0, 80)
          : current.btn_logs_emoji,
      btn_link_label:
        patch.btn_link_label !== undefined
          ? String(patch.btn_link_label).trim().slice(0, 60) || DEFAULT_PANEL_CONFIG.btn_link_label
          : current.btn_link_label,
      btn_link_emoji:
        patch.btn_link_emoji !== undefined
          ? String(patch.btn_link_emoji).trim().slice(0, 80)
          : current.btn_link_emoji,
      btn_renew_label:
        patch.btn_renew_label !== undefined
          ? String(patch.btn_renew_label).trim().slice(0, 60) ||
            DEFAULT_PANEL_CONFIG.btn_renew_label
          : current.btn_renew_label,
      btn_renew_emoji:
        patch.btn_renew_emoji !== undefined
          ? String(patch.btn_renew_emoji).trim().slice(0, 80)
          : current.btn_renew_emoji,
      btn_restart_label:
        patch.btn_restart_label !== undefined
          ? String(patch.btn_restart_label).trim().slice(0, 60) ||
            DEFAULT_PANEL_CONFIG.btn_restart_label
          : current.btn_restart_label,
      btn_restart_emoji:
        patch.btn_restart_emoji !== undefined
          ? String(patch.btn_restart_emoji).trim().slice(0, 80)
          : current.btn_restart_emoji,
    };

    this.db
      .prepare(
        `UPDATE panel_config
         SET guild_id = ?, channel_id = ?, message_id = ?,
             title = ?, description = ?, footer_text = ?,
             accent_color = ?, banner_url = ?, thumbnail_url = ?,
             btn_token_label = ?, btn_token_emoji = ?,
             btn_weblogin_label = ?, btn_weblogin_emoji = ?,
             btn_logs_label = ?, btn_logs_emoji = ?,
             btn_link_label = ?, btn_link_emoji = ?,
             btn_renew_label = ?, btn_renew_emoji = ?,
             btn_restart_label = ?, btn_restart_emoji = ?,
             updated_at = datetime('now')
         WHERE id = 1`
      )
      .run(
        next.guild_id,
        next.channel_id,
        next.message_id,
        next.title,
        next.description,
        next.footer_text,
        next.accent_color,
        next.banner_url,
        next.thumbnail_url,
        next.btn_token_label,
        next.btn_token_emoji,
        next.btn_weblogin_label,
        next.btn_weblogin_emoji,
        next.btn_logs_label,
        next.btn_logs_emoji,
        next.btn_link_label,
        next.btn_link_emoji,
        next.btn_renew_label,
        next.btn_renew_emoji,
        next.btn_restart_label,
        next.btn_restart_emoji
      );

    return this.getPanelConfig();
  }

  addIncident({ vps_tag, customer_discord_id = '', level = 'INFO', category = 'SYSTEM', message }) {
    const safeMsg = redactSecrets(String(message || '')).slice(0, 800);
    const info = this.db
      .prepare(
        `INSERT INTO incident_events (vps_tag, customer_discord_id, level, category, message)
         VALUES (?, ?, ?, ?, ?)`
      )
      .run(
        String(vps_tag || 'SYSTEM').trim().toUpperCase(),
        String(customer_discord_id || '').trim(),
        String(level || 'INFO').toUpperCase(),
        String(category || 'SYSTEM').toUpperCase(),
        safeMsg
      );

    // Giữ tối đa 400 sự kiện gần nhất để SQLite luôn nhẹ
    this.db
      .prepare(
        `DELETE FROM incident_events
         WHERE id NOT IN (SELECT id FROM incident_events ORDER BY id DESC LIMIT 400)`
      )
      .run();

    const rowId = Number(info.lastInsertRowid);
    return this.db.prepare('SELECT * FROM incident_events WHERE id = ?').get(rowId);
  }

  listIncidents({ vpsTag = '', limit = 80, onlyErrors = false } = {}) {
    const clauses = [];
    const params = [];

    if (vpsTag) {
      clauses.push('vps_tag = ?');
      params.push(String(vpsTag).trim().toUpperCase());
    }
    if (onlyErrors) {
      clauses.push(`level IN ('ERROR', 'CRITICAL', 'WARN')`);
    }

    const whereSql = clauses.length > 0 ? `WHERE ${clauses.join(' AND ')}` : '';
    const cappedLimit = Math.max(1, Math.min(200, Number(limit) || 80));
    params.push(cappedLimit);

    return this.db
      .prepare(
        `SELECT * FROM incident_events
         ${whereSql}
         ORDER BY id DESC
         LIMIT ?`
      )
      .all(...params);
  }

  createPortalSession({ vpsTag, customerDiscordId, ttlMinutes = 30, createdBy = 'customer' }) {
    const now = Date.now();
    this.db.prepare('DELETE FROM portal_sessions WHERE expires_at <= ?').run(now);
    const rawToken = generateSecret(24);
    const tokenHash = hashOpaqueToken(rawToken);
    const safeTtlMin = Math.max(5, Math.min(1440, Number(ttlMinutes) || 30));
    const expiresAt = now + safeTtlMin * 60 * 1000;

    this.db
      .prepare(
        `INSERT INTO portal_sessions (token_hash, vps_tag, customer_discord_id, created_by, expires_at)
         VALUES (?, ?, ?, ?, ?)`
      )
      .run(
        tokenHash,
        String(vpsTag || '').trim().toUpperCase(),
        String(customerDiscordId || '').trim(),
        String(createdBy || 'customer').slice(0, 64),
        expiresAt
      );

    return {
      token: rawToken,
      expiresAt,
      ttlMinutes: safeTtlMin,
    };
  }

  resolvePortalSession(rawToken) {
    const clean = String(rawToken || '').trim();
    if (!clean || clean.length < 24 || clean.length > 128) return null;
    const now = Date.now();
    this.db.prepare('DELETE FROM portal_sessions WHERE expires_at <= ?').run(now);
    const tokenHash = hashOpaqueToken(clean);
    const row = this.db
      .prepare('SELECT * FROM portal_sessions WHERE token_hash = ? AND expires_at > ?')
      .get(tokenHash, now);
    if (!row) return null;
    const node = this.getCustomerOwnedVps(row.vps_tag, row.customer_discord_id);
    if (!node) return null;
    return {
      session: row,
      node,
    };
  }

  revokePortalSessionsForVps(vpsTag) {
    this.db
      .prepare('DELETE FROM portal_sessions WHERE vps_tag = ?')
      .run(String(vpsTag || '').trim().toUpperCase());
  }

  getSummaryStats() {
    const rows = this.db
      .prepare('SELECT status, dm_failed_reason, expires_at FROM vps_nodes')
      .all();

    const stats = {
      total: rows.length,
      running: 0,
      tokenDie: 0,
      error: 0,
      stopped: 0,
      offline: 0,
      dmLocked: 0,
      expiringSoon: 0,
    };

    for (const r of rows) {
      if (r.status === 'RUNNING') stats.running += 1;
      else if (r.status === 'TOKEN_DIE') stats.tokenDie += 1;
      else if (r.status === 'ERROR') stats.error += 1;
      else if (r.status === 'STOPPED') stats.stopped += 1;
      else stats.offline += 1;

      if (r.dm_failed_reason) stats.dmLocked += 1;
      const daysLeft = computeDaysUntilExpiry(r.expires_at);
      if (daysLeft !== null && daysLeft <= 3) stats.expiringSoon += 1;
    }

    return stats;
  }
}

module.exports = {
  ControlPlaneDatabase,
  DEFAULT_PANEL_CONFIG,
};
