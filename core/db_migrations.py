# -*- coding: utf-8 -*-
"""
Idempotent SQLite schema migrations & indexing for the unified bot:
- Multi-server / 2-branch controlled sync (branch_groups, branch_links)
- Unlimited SQLite Product Catalog (products) auto-seeded from data/store_products.json
- Full Warranty System (warranties, warranty_claims)
- Full Renewal Reminder System (renewal_subscriptions, renewal_logs)
- mkbot 08.11.26 parity tables (vouchers, user_vouchers, staff_points, leaderboards,
  user_qr_setup, mk_system_settings, custom_product_codes, ai_training_rules,
  word_chain_games, counting_games, recent_joins, member_welcomes, guild_ui_configs)
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from typing import Any, Dict


def _parse_warranty_days_hint(raw: str) -> int:
    s = str(raw or "").lower()
    if not s:
        return 0
    m_y = re.search(r"(\d+)\s*(?:năm|nam|y\b)", s)
    if m_y:
        return int(m_y.group(1)) * 365
    m_m = re.search(r"(\d+)\s*(?:tháng|thang|th\b|t\b|mo\b)", s)
    if m_m:
        return int(m_m.group(1)) * 30
    m_d = re.search(r"(\d+)\s*(?:ngày|ngay|d\b)", s)
    if m_d:
        return int(m_d.group(1))
    return 0


def _parse_cycle_days_hint(price_display: str, name: str) -> int:
    combined = f"{price_display} {name}".lower()
    m_y = re.search(r"(\d+)\s*(?:n\b|năm|nam|y\b)", combined)
    if m_y:
        return int(m_y.group(1)) * 365
    m_m = re.search(r"(\d+)\s*(?:t\b|tháng|thang|th\b|mo\b)", combined)
    if m_m:
        return int(m_m.group(1)) * 30
    m_d = re.search(r"(\d+)\s*(?:d\b|ngày|ngay)", combined)
    if m_d:
        return int(m_d.group(1))
    return 0


def _seed_products_from_json(conn: sqlite3.Connection, base_dir: str) -> int:
    """Seed SQLite products table from legacy data/store_products.json if empty."""
    existing = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    if existing > 0:
        return 0
    json_path = os.path.join(base_dir, "data", "store_products.json")
    if not os.path.isfile(json_path):
        return 0
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            items = json.load(f)
        if not isinstance(items, list):
            return 0
    except Exception:
        return 0

    now = int(time.time())
    inserted = 0
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        raw_slug = str(item.get("id") or f"prod_{idx + 1}").strip().lower()
        slug = re.sub(r"[^a-z0-9_-]+", "_", raw_slug).strip("_") or f"prod_{idx + 1}"
        price = int(item.get("price") or 0)
        price_display = str(item.get("price_display") or "").strip()
        warranty_display = str(item.get("warranty") or "").strip()
        warranty_days = int(item.get("warranty_days") or _parse_warranty_days_hint(warranty_display))
        cycle_days = int(item.get("renewal_cycle_days") or _parse_cycle_days_hint(price_display, name))
        conn.execute(
            """
            INSERT OR IGNORE INTO products (
                scope_key, slug, name, category, price, price_display,
                stock_status, badge, description, warranty_days, warranty_display,
                renewal_cycle_days, image_url, sort_order, is_active, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                "global",
                slug,
                name,
                str(item.get("category") or "Khác").strip() or "Khác",
                price,
                price_display,
                str(item.get("stock") or "Còn hàng").strip() or "Còn hàng",
                str(item.get("badge") or "").strip(),
                str(item.get("description") or "").strip(),
                warranty_days,
                warranty_display,
                cycle_days,
                str(item.get("image_url") or "").strip(),
                idx,
                now,
            ),
        )
        inserted += 1
    return inserted


def run_migrations(db_path: str, base_dir: str = "") -> Dict[str, Any]:
    """Run all additive, idempotent SQLite migrations safely without touching existing data."""
    if not base_dir:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)

    conn = sqlite3.connect(db_path, timeout=20.0)
    conn.row_factory = sqlite3.Row
    try:
        c = conn.cursor()

        # 1. Multi-server & 2-branch linking
        c.execute("""
            CREATE TABLE IF NOT EXISTS branch_groups (
                group_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                sync_catalog INTEGER NOT NULL DEFAULT 1,
                sync_vip_spending INTEGER NOT NULL DEFAULT 1,
                sync_warranties INTEGER NOT NULL DEFAULT 1,
                sync_renewals INTEGER NOT NULL DEFAULT 1,
                sync_vouchers INTEGER NOT NULL DEFAULT 1,
                sync_legit_counter INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS branch_links (
                guild_id INTEGER PRIMARY KEY,
                group_id TEXT DEFAULT '',
                branch_slug TEXT UNIQUE,
                branch_name TEXT DEFAULT '',
                discord_invite_url TEXT DEFAULT '',
                order_channel_url TEXT DEFAULT '',
                support_channel_id INTEGER DEFAULT 0,
                warranty_log_channel_id INTEGER DEFAULT 0,
                renewal_channel_id INTEGER DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            )
        """)

        # 2. Unlimited Product Catalog (Web Menu + Discord Store Panel)
        c.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope_key TEXT NOT NULL DEFAULT 'global',
                slug TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Khác',
                price INTEGER NOT NULL DEFAULT 0,
                price_display TEXT NOT NULL DEFAULT '',
                stock_status TEXT NOT NULL DEFAULT 'Còn hàng',
                badge TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                warranty_days INTEGER NOT NULL DEFAULT 0,
                warranty_display TEXT NOT NULL DEFAULT '',
                renewal_cycle_days INTEGER NOT NULL DEFAULT 0,
                image_url TEXT NOT NULL DEFAULT '',
                sort_order INTEGER NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 1,
                updated_at INTEGER NOT NULL DEFAULT 0,
                UNIQUE(scope_key, slug)
            )
        """)

        # 3. Warranty System
        c.execute("""
            CREATE TABLE IF NOT EXISTS warranties (
                warranty_code TEXT PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                scope_key TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                order_code TEXT NOT NULL DEFAULT '',
                product_name TEXT NOT NULL,
                purchased_at INTEGER NOT NULL,
                duration_days INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                terms_note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_by INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS warranty_claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                warranty_code TEXT NOT NULL,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                ticket_channel_id INTEGER NOT NULL DEFAULT 0,
                issue_description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'processing',
                staff_id INTEGER NOT NULL DEFAULT 0,
                staff_resolution TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                resolved_at INTEGER NOT NULL DEFAULT 0
            )
        """)

        # 4. Renewal Reminder System
        c.execute("""
            CREATE TABLE IF NOT EXISTS renewal_subscriptions (
                sub_code TEXT PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                scope_key TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                package_name TEXT NOT NULL,
                price INTEGER NOT NULL DEFAULT 0,
                cycle_days INTEGER NOT NULL DEFAULT 30,
                start_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                remind_days_csv TEXT NOT NULL DEFAULT '3,1,0',
                sent_milestones_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'active',
                fallback_channel_id INTEGER NOT NULL DEFAULT 0,
                note TEXT NOT NULL DEFAULT '',
                created_by INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS renewal_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sub_code TEXT NOT NULL,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                milestone_key TEXT NOT NULL,
                delivery_method TEXT NOT NULL,
                delivery_status TEXT NOT NULL,
                error_detail TEXT NOT NULL DEFAULT '',
                sent_at INTEGER NOT NULL
            )
        """)

        # 5. mkbot 08.11.26 parity tables (multi-guild aware)
        c.execute("""
            CREATE TABLE IF NOT EXISTS vouchers (
                voucher_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                scope_key TEXT NOT NULL,
                code TEXT NOT NULL,
                initial_quantity INTEGER NOT NULL,
                remaining_quantity INTEGER NOT NULL,
                expiry_timestamp INTEGER NOT NULL,
                expiry_display TEXT NOT NULL,
                discount_type TEXT NOT NULL,
                discount_value INTEGER NOT NULL,
                discount_display TEXT NOT NULL,
                product_restriction TEXT NOT NULL DEFAULT '',
                channel_id INTEGER NOT NULL DEFAULT 0,
                message_id INTEGER NOT NULL DEFAULT 0,
                created_by INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                UNIQUE(scope_key, code)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_vouchers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                scope_key TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                voucher_id INTEGER NOT NULL,
                claimed_at INTEGER NOT NULL,
                used_at INTEGER NOT NULL DEFAULT 0,
                used_bill_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'claimed',
                UNIQUE(user_id, voucher_id)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS staff_points (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL DEFAULT '',
                points INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS leaderboards (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                lb_type TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_qr_setup (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                bank_code TEXT NOT NULL DEFAULT '',
                stk TEXT NOT NULL DEFAULT '',
                account_name TEXT NOT NULL DEFAULT '',
                qr_image_url TEXT NOT NULL DEFAULT '',
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS mk_system_settings (
                scope_key TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL DEFAULT '',
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (scope_key, key)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS custom_product_codes (
                scope_key TEXT NOT NULL,
                code TEXT NOT NULL,
                product_name TEXT NOT NULL,
                emoji TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (scope_key, code)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS ai_training_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope_key TEXT NOT NULL,
                instruction TEXT NOT NULL,
                created_by INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS word_chain_games (
                channel_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                current_word TEXT NOT NULL DEFAULT '',
                last_player_id INTEGER NOT NULL DEFAULT 0,
                words_used_json TEXT NOT NULL DEFAULT '[]',
                turn_count INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at INTEGER NOT NULL DEFAULT 0,
                last_activity_at INTEGER NOT NULL DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS counting_games (
                channel_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                current_number INTEGER NOT NULL DEFAULT 0,
                last_player_id INTEGER NOT NULL DEFAULT 0,
                turn_count INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at INTEGER NOT NULL DEFAULT 0,
                last_activity_at INTEGER NOT NULL DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS recent_joins (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                joined_at INTEGER NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS member_welcomes (
                guild_id INTEGER NOT NULL,
                welcomer_id INTEGER NOT NULL,
                new_member_id INTEGER NOT NULL,
                welcomed_at INTEGER NOT NULL,
                PRIMARY KEY (guild_id, welcomer_id, new_member_id)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS guild_ui_configs (
                guild_id INTEGER NOT NULL,
                config_key TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, config_key)
            )
        """)

        # 6. Performance indexes for multi-guild queries & public Web Menu
        indexes = [
            "CREATE INDEX IF NOT EXISTS idx_products_scope_active ON products (scope_key, is_active, sort_order)",
            "CREATE INDEX IF NOT EXISTS idx_warranties_scope_user ON warranties (scope_key, user_id, status)",
            "CREATE INDEX IF NOT EXISTS idx_warranties_status_exp ON warranties (status, expires_at)",
            "CREATE INDEX IF NOT EXISTS idx_warranty_claims_code ON warranty_claims (warranty_code, status)",
            "CREATE INDEX IF NOT EXISTS idx_renewals_status_exp ON renewal_subscriptions (status, expires_at)",
            "CREATE INDEX IF NOT EXISTS idx_renewals_scope_user ON renewal_subscriptions (scope_key, user_id, status)",
            "CREATE INDEX IF NOT EXISTS idx_renewal_logs_sub ON renewal_logs (sub_code, sent_at)",
            "CREATE INDEX IF NOT EXISTS idx_vouchers_scope_status ON vouchers (scope_key, status, expiry_timestamp)",
            "CREATE INDEX IF NOT EXISTS idx_user_vouchers_user ON user_vouchers (user_id, scope_key, status)",
            "CREATE INDEX IF NOT EXISTS idx_staff_points_guild ON staff_points (guild_id, points DESC)",
            "CREATE INDEX IF NOT EXISTS idx_branch_links_group ON branch_links (group_id)",
        ]
        for idx_sql in indexes:
            c.execute(idx_sql)

        # Safe indexes on pre-existing tables if present
        existing_tables = {
            r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "sales_orders" in existing_tables:
            c.execute("CREATE INDEX IF NOT EXISTS idx_sales_orders_guild_cust ON sales_orders (guild_id, customer_id)")
        if "pending_payments" in existing_tables:
            c.execute("CREATE INDEX IF NOT EXISTS idx_pending_payments_guild_status ON pending_payments (guild_id, status)")
        if "giveaways" in existing_tables:
            c.execute("CREATE INDEX IF NOT EXISTS idx_giveaways_active_end ON giveaways (is_ended, end_time)")

        seeded = _seed_products_from_json(conn, base_dir)
        conn.commit()
        return {"ok": True, "seeded_products": seeded}
    finally:
        conn.close()
