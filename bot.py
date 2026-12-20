# -*- coding: utf-8 -*-
"""
=============================================================================
DISCORD BOT QUẢN LÝ SERVER & TỰ ĐỘNG HÓA STORE (COOKIE STORE STYLE)
Phiên bản: discord.py v2.x | Database: SQLite3 (bot_data.db)
Tính năng: Auto AST Calc, VietQR, Secret Paste, Ticket + HTML Transcript,
           Legit System, VIP Key Auto-Revoke, Moderation, Anti-Spam,
           Pillow BannerGen, Revenue Tracking, Bank Webhook.
=============================================================================
"""

import os
import sys
import re
import io
import ast
import json
import glob
import site
import time
import html
import random
import string
import sqlite3
import asyncio
import operator
import base64
import hashlib
import unicodedata
from datetime import datetime, timedelta, timezone
from collections import defaultdict, deque
from urllib.parse import quote
from typing import Optional, List, Dict, Any, Tuple, Union

# Đảm bảo nạp đầy đủ thư viện cài đặt trong .local/lib/python*/site-packages trên Host Katabump / Pterodactyl
for _local_sp in glob.glob(os.path.join(os.getcwd(), ".local", "lib", "python*", "site-packages")) + glob.glob(
    os.path.expanduser("~/.local/lib/python*/site-packages")
):
    if os.path.isdir(_local_sp) and _local_sp not in sys.path:
        sys.path.insert(0, _local_sp)
try:
    _user_sp = site.getusersitepackages()
    if isinstance(_user_sp, str) and os.path.isdir(_user_sp) and _user_sp not in sys.path:
        sys.path.insert(0, _user_sp)
except Exception:
    pass

import aiohttp
from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from dotenv import load_dotenv

import discord
from discord.ext import commands, tasks
from discord import ui

from core_services import (
    load_sepay_config,
    save_sepay_config,
    get_sepay_webhook_secret,
    verify_sepay_auth,
    parse_sepay_payload,
    ensure_bank_tx_table,
    insert_or_check_bank_tx,
    update_bank_tx_result,
    get_recent_bank_txs,
    get_sepay_summary,
    load_backup_config,
    save_backup_config,
    build_backup_zip_bytes,
    restore_backup_bytes,
    get_host_storage_info,
)

import sys
if sys.platform.startswith("win"):
    try:
        if sys.stdout:
            sys.stdout.reconfigure(encoding="utf-8")
        if sys.stderr:
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Tải biến môi trường từ file .env (nếu có)
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")  # Token bảo mật SePay/Casso (tùy chọn)
PORT = int(os.getenv("SERVER_PORT") or os.getenv("PORT") or 8080)
BOT_OWNER_ID = int(os.getenv("BOT_OWNER_ID", "944428607642664972") or "944428607642664972")
# Co-Owner của bot (đồng sở hữu): được quyền tối cao tương đương Chủ Server khi dùng lệnh & Dashboard
CO_OWNER_ID = int(os.getenv("CO_OWNER_ID", "1034425910327259136") or "1034425910327259136")
DASHBOARD_OWNER_IDS = {BOT_OWNER_ID, CO_OWNER_ID}

# Cấu hình đường dẫn Database SQLite lưu trữ vĩnh viễn (Railway Persistent Volume)
railway_vol = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
if os.getenv("DB_PATH"):
    DB_PATH = os.getenv("DB_PATH")
elif railway_vol:
    DB_PATH = os.path.join(railway_vol, "bot_data.db")
elif os.path.isdir("/data"):
    DB_PATH = "/data/bot_data.db"
else:
    DB_PATH = "bot_data.db"

# Cấu hình ngân hàng mặc định qua biến môi trường (nếu chưa cấu hình trong DB)
ENV_BANK_CODE = os.getenv("BANK_CODE", "MB")
ENV_ACCOUNT_NO = os.getenv("ACCOUNT_NO", "0000000000")
ENV_ACCOUNT_NAME = os.getenv("ACCOUNT_NAME", "CHU CUA HANG")

# Múi giờ Việt Nam (UTC+7)
VN_TZ = timezone(timedelta(hours=7))

# Màu sắc chủ đạo chuẩn mkbot 08.11.26 (Seamless Dark Discord)
COLOR_STORE = 0x2B2D31      # Seamless Dark Card (#2B2D31)
COLOR_CYAN = 0x2B2D31       # Xám than tối giản
COLOR_GOLD = 0xFEE75C       # Vàng cảnh báo chuẩn Discord
COLOR_SUCCESS = 0x57F287    # Xanh lá xác nhận chuẩn mkbot
COLOR_DANGER = 0xED4245     # Đỏ cảnh báo chuẩn mkbot
COLOR_PRIMARY = 0x5865F2    # Blurple CTA chuẩn Discord
COLOR_PINK = 0xC084FC       # Tím hồng nhẹ

try:
    from core.ui_theme import (
        COLOR_DARK as MK_COLOR_DARK,
        COLOR_SUCCESS as MK_COLOR_SUCCESS,
        COLOR_DANGER as MK_COLOR_DANGER,
        COLOR_BRAND as MK_COLOR_BRAND,
        ornamental_title as mk_ornamental_title,
        fmt_callout as mk_fmt_callout,
        fmt_kv as mk_fmt_kv,
    )
except Exception:
    MK_COLOR_DARK = 0x2B2D31
    MK_COLOR_SUCCESS = 0x57F287
    MK_COLOR_DANGER = 0xED4245
    MK_COLOR_BRAND = 0x5865F2

    def mk_ornamental_title(text: str) -> str:
        return f"✦•┈๑⋅⋯ {text.strip().upper()} ⋯⋅๑┈·✦"

    def mk_fmt_callout(headline: str, subline: str = "") -> str:
        base = f"**`୧` ⋅ {headline}**"
        return f"{base}\n> * __**{subline}**__" if subline else base

    def mk_fmt_kv(icon: str, label: str, value: Any, code: bool = True) -> str:
        val_str = f"`{value}`" if code else str(value)
        return f"• {icon} **{label}:** {val_str}" if icon else f"• **{label}:** {val_str}"


# =============================================================================
# I. CƠ SỞ DỮ LIỆU SQLITE (bot_data.db)
# =============================================================================
def get_db():
    """Tạo kết nối tới SQLite database với row_factory dạng dict."""
    db_dir = os.path.dirname(DB_PATH)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Khởi tạo toàn bộ bảng dữ liệu cần thiết cho Store & Quản lý Server."""
    with get_db() as conn:
        c = conn.cursor()
        # 1. Bảng cấu hình chung của từng Server (VietQR, AutoRole, NotifyRole, Legit)
        c.execute("""
            CREATE TABLE IF NOT EXISTS store_settings (
                guild_id INTEGER PRIMARY KEY,
                bank_code TEXT DEFAULT 'MB',
                account_no TEXT DEFAULT '0000000000',
                account_name TEXT DEFAULT 'CHU CUA HANG',
                autorole_id INTEGER DEFAULT 0,
                notify_role_id INTEGER DEFAULT 0,
                ticket_log_channel_id INTEGER DEFAULT 0,
                legit_channel_id INTEGER DEFAULT 0,
                legit_message_id INTEGER DEFAULT 0
            )
        """)
        # Tự động thêm cột mới nếu DB đã tạo từ trước (migration an toàn)
        cols = [r["name"] for r in c.execute("PRAGMA table_info(store_settings)").fetchall()]
        if "legit_channel_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN legit_channel_id INTEGER DEFAULT 0")
        if "legit_message_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN legit_message_id INTEGER DEFAULT 0")
        if "stock_channel_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN stock_channel_id INTEGER DEFAULT 0")
        if "stock_message_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN stock_message_id INTEGER DEFAULT 0")
        if "store_name" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN store_name TEXT DEFAULT 'Cookie Store'")
        if "store_author" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN store_author TEXT DEFAULT 'made by ngocngann'")
        if "levelup_channel_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN levelup_channel_id INTEGER DEFAULT 0")
        if "noitu_channel_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN noitu_channel_id INTEGER DEFAULT 0")
        if "admin_role_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN admin_role_id INTEGER DEFAULT 0")
        if "staff_role_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN staff_role_id INTEGER DEFAULT 0")
        if "vip_role_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN vip_role_id INTEGER DEFAULT 0")
        if "baybot_channel_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN baybot_channel_id INTEGER DEFAULT 0")
        if "order_channel_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN order_channel_id INTEGER DEFAULT 0")
        if "order_message_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN order_message_id INTEGER DEFAULT 0")
        if "cat_buy_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN cat_buy_id INTEGER DEFAULT 0")
        if "cat_ask_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN cat_ask_id INTEGER DEFAULT 0")
        if "cat_order_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN cat_order_id INTEGER DEFAULT 0")
        if "cat_done_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN cat_done_id INTEGER DEFAULT 0")
        if "cat_discord_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN cat_discord_id INTEGER DEFAULT 0")
        if "cat_others_id" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN cat_others_id INTEGER DEFAULT 0")
        if "legit_base_count" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN legit_base_count INTEGER DEFAULT 0")
        if "bill_base_count" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN bill_base_count INTEGER DEFAULT 0")
        if "pricelist_title" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN pricelist_title TEXT DEFAULT ''")
        if "pricelist_desc" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN pricelist_desc TEXT DEFAULT ''")
        if "pricelist_body" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN pricelist_body TEXT DEFAULT ''")
        if "pricelist_banner" not in cols:
            c.execute("ALTER TABLE store_settings ADD COLUMN pricelist_banner TEXT DEFAULT ''")
        # 2. Bảng lưu trữ dữ liệu bảo mật (>paste / >taoban)
        c.execute("""
            CREATE TABLE IF NOT EXISTS secret_pastes (
                paste_id TEXT PRIMARY KEY,
                guild_id INTEGER,
                channel_id INTEGER,
                author_id INTEGER,
                title TEXT,
                secret_content TEXT,
                note TEXT,
                created_at TEXT
            )
        """)
        # 3. Bảng đánh giá uy tín (Legit / Feedback)
        c.execute("""
            CREATE TABLE IF NOT EXISTS legit_feedbacks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                customer_id INTEGER,
                seller_text TEXT,
                item_text TEXT,
                stars INTEGER DEFAULT 5,
                comment TEXT,
                created_at TEXT
            )
        """)
        # 4. Bảng Key VIP bản quyền
        c.execute("""
            CREATE TABLE IF NOT EXISTS license_keys (
                key_code TEXT PRIMARY KEY,
                guild_id INTEGER,
                role_id INTEGER,
                duration_days INTEGER,
                is_used INTEGER DEFAULT 0,
                used_by INTEGER DEFAULT 0,
                used_at TEXT
            )
        """)
        # 5. Bảng theo dõi thời hạn Role VIP của khách
        c.execute("""
            CREATE TABLE IF NOT EXISTS active_subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                user_id INTEGER,
                role_id INTEGER,
                key_code TEXT,
                expires_at INTEGER,
                is_active INTEGER DEFAULT 1
            )
        """)
        # 6. Bảng lịch sử cảnh cáo (Warnings)
        c.execute("""
            CREATE TABLE IF NOT EXISTS warnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                user_id INTEGER,
                moderator_id INTEGER,
                reason TEXT,
                created_at TEXT
            )
        """)
        # 7. Bảng câu hỏi thường gặp (FAQ)
        c.execute("""
            CREATE TABLE IF NOT EXISTS faqs (
                guild_id INTEGER,
                keyword TEXT,
                answer TEXT,
                PRIMARY KEY (guild_id, keyword)
            )
        """)
        # 8. Bảng danh sách đen / Scammer (>checkscam)
        c.execute("""
            CREATE TABLE IF NOT EXISTS scam_blacklist (
                target_id TEXT PRIMARY KEY,
                reason TEXT,
                added_by INTEGER,
                created_at TEXT
            )
        """)
        # 9. Bảng thống kê doanh thu (>done, >doanhthu)
        c.execute("""
            CREATE TABLE IF NOT EXISTS sales_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                staff_id INTEGER,
                customer_id INTEGER,
                amount INTEGER,
                item TEXT,
                created_at TEXT,
                day_str TEXT,
                month_str TEXT
            )
        """)
        # 10. Bảng quản lý kho hàng chuẩn Cookie Store • STOCK (>stock, >addstock)
        c.execute("""
            CREATE TABLE IF NOT EXISTS store_stocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                category TEXT,
                price INTEGER DEFAULT 0,
                item_name TEXT,
                item_channel TEXT DEFAULT '',
                status TEXT DEFAULT 'available',
                created_at TEXT
            )
        """)
        stock_cols = [r["name"] for r in c.execute("PRAGMA table_info(store_stocks)").fetchall()]
        if "channel_id" not in stock_cols:
            c.execute("ALTER TABLE store_stocks ADD COLUMN channel_id INTEGER DEFAULT 0")
        if "hold_until" not in stock_cols:
            c.execute("ALTER TABLE store_stocks ADD COLUMN hold_until INTEGER DEFAULT 0")
        if "holder_id" not in stock_cols:
            c.execute("ALTER TABLE store_stocks ADD COLUMN holder_id INTEGER DEFAULT 0")
        # 11. Bảng Giveaways / Phát Quà Tự Động (>gstart, >gend, >greroll)
        c.execute("""
            CREATE TABLE IF NOT EXISTS giveaways (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER,
                channel_id INTEGER,
                prize TEXT,
                winners_count INTEGER DEFAULT 1,
                end_time INTEGER,
                is_ended INTEGER DEFAULT 0,
                host_id INTEGER,
                winner_ids TEXT DEFAULT ''
            )
        """)
        gw_cols = [r["name"] for r in c.execute("PRAGMA table_info(giveaways)").fetchall()]
        if "winner_ids" not in gw_cols:
            c.execute("ALTER TABLE giveaways ADD COLUMN winner_ids TEXT DEFAULT ''")
        if "entry_mode" not in gw_cols:
            # Existing legacy giveaways created before migration used button view
            c.execute("ALTER TABLE giveaways ADD COLUMN entry_mode TEXT DEFAULT 'button'")
        if "react_emoji" not in gw_cols:
            c.execute("ALTER TABLE giveaways ADD COLUMN react_emoji TEXT DEFAULT ''")
        c.execute("""
            CREATE TABLE IF NOT EXISTS giveaway_entries (
                message_id INTEGER,
                user_id INTEGER,
                PRIMARY KEY (message_id, user_id)
            )
        """)
        # 12. Bảng Ví Xu & Mini-Game Giải Trí (>daily, >taixiu, >flip, >pay)
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_economy (
                user_id INTEGER,
                guild_id INTEGER,
                balance INTEGER DEFAULT 0,
                last_daily TEXT DEFAULT '',
                PRIMARY KEY (user_id, guild_id)
            )
        """)
        # 13. Bảng Cửa Hàng Đổi Thưởng Bằng Xu (>shop, >buy)
        c.execute("""
            CREATE TABLE IF NOT EXISTS shop_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                item_name TEXT,
                item_type TEXT,
                price_coins INTEGER,
                role_id INTEGER DEFAULT 0,
                key_days INTEGER DEFAULT 0,
                stock INTEGER DEFAULT -1,
                description TEXT DEFAULT ''
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS shop_purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                user_id INTEGER,
                item_id INTEGER,
                item_name TEXT,
                price_coins INTEGER,
                purchased_at TEXT
            )
        """)
        # 14. Bảng store_revenues đồng bộ cho profile và sales
        c.execute("""
            CREATE TABLE IF NOT EXISTS store_revenues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                staff_id INTEGER,
                customer_id INTEGER,
                amount INTEGER,
                note TEXT,
                timestamp TEXT,
                day_str TEXT,
                month_str TEXT
            )
        """)
        # 15. Bảng mốc chi tiêu nâng cấp Role VIP (>setviptier, >viptiers)
        c.execute("""
            CREATE TABLE IF NOT EXISTS vip_tiers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                tier_name TEXT,
                required_spent INTEGER,
                role_id INTEGER,
                created_at TEXT
            )
        """)
        # 16. Bảng cấp độ & tương tác thành viên (>rank, >toplevel)
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_levels (
                user_id INTEGER,
                guild_id INTEGER,
                xp INTEGER DEFAULT 0,
                level INTEGER DEFAULT 1,
                messages_count INTEGER DEFAULT 0,
                last_xp_time REAL DEFAULT 0,
                PRIMARY KEY (user_id, guild_id)
            )
        """)
        # 17. Bảng phần thưởng Role theo Level (>addlevelrole, >levelroles)
        c.execute("""
            CREATE TABLE IF NOT EXISTS level_roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                level_req INTEGER,
                role_id INTEGER,
                UNIQUE (guild_id, level_req)
            )
        """)
        # 18. Bảng lưu vết các mã thanh toán đang chờ (VietQR / Webhook routing chính xác kênh)
        c.execute("""
            CREATE TABLE IF NOT EXISTS pending_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE,
                guild_id INTEGER,
                channel_id INTEGER,
                user_id INTEGER DEFAULT 0,
                amount INTEGER DEFAULT 0,
                note TEXT DEFAULT '',
                created_at TEXT,
                status TEXT DEFAULT 'pending',
                expires_at REAL DEFAULT 0,
                message_id INTEGER DEFAULT 0
            )
        """)
        pp_cols = [r["name"] for r in c.execute("PRAGMA table_info(pending_payments)").fetchall()]
        if "status" not in pp_cols:
            c.execute("ALTER TABLE pending_payments ADD COLUMN status TEXT DEFAULT 'pending'")
        if "expires_at" not in pp_cols:
            c.execute("ALTER TABLE pending_payments ADD COLUMN expires_at REAL DEFAULT 0")
        if "message_id" not in pp_cols:
            c.execute("ALTER TABLE pending_payments ADD COLUMN message_id INTEGER DEFAULT 0")
        # 19. Bảng lưu trữ thông tin tài khoản được gửi qua Form (>formacc / Ticket)
        c.execute("""
            CREATE TABLE IF NOT EXISTS account_submissions (
                acc_id TEXT PRIMARY KEY,
                guild_id INTEGER,
                channel_id INTEGER,
                user_id INTEGER,
                account_tk TEXT,
                account_mk TEXT,
                twofa_code TEXT,
                token_link TEXT,
                note TEXT,
                created_at TEXT
            )
        """)
        # 20. Bảng phân quyền lệnh tùy biến theo server (>setcmdperm, >cmdperm, >cmdperms)
        c.execute("""
            CREATE TABLE IF NOT EXISTS command_permissions (
                guild_id INTEGER,
                command_name TEXT,
                min_level INTEGER DEFAULT 0,
                allowed_roles TEXT DEFAULT '',
                allowed_users TEXT DEFAULT '',
                is_disabled INTEGER DEFAULT 0,
                updated_at TEXT,
                PRIMARY KEY (guild_id, command_name)
            )
        """)
        # 21. Bảng quản lý đơn hàng theo mã số & yêu cầu xác nhận Legit (>lendon, >legit, >done, >setupdon)
        c.execute("""
            CREATE TABLE IF NOT EXISTS legit_orders (
                order_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                channel_id INTEGER,
                staff_id INTEGER,
                customer_id INTEGER,
                amount INTEGER DEFAULT 0,
                item_name TEXT DEFAULT '',
                status TEXT DEFAULT 'pending',
                comment TEXT DEFAULT '',
                created_at TEXT,
                confirmed_at TEXT DEFAULT '',
                order_log_channel_id INTEGER DEFAULT 0,
                order_log_message_id INTEGER DEFAULT 0
            )
        """)
        lo_cols = [r["name"] for r in c.execute("PRAGMA table_info(legit_orders)").fetchall()]
        if "order_log_channel_id" not in lo_cols:
            c.execute("ALTER TABLE legit_orders ADD COLUMN order_log_channel_id INTEGER DEFAULT 0")
        if "order_log_message_id" not in lo_cols:
            c.execute("ALTER TABLE legit_orders ADD COLUMN order_log_message_id INTEGER DEFAULT 0")
        if "quantity" not in lo_cols:
            c.execute("ALTER TABLE legit_orders ADD COLUMN quantity INTEGER DEFAULT 1")
        if "stars" not in lo_cols:
            c.execute("ALTER TABLE legit_orders ADD COLUMN stars INTEGER DEFAULT 5")
        ensure_bank_tx_table(conn)
        conn.commit()

    try:
        from core.db_migrations import run_migrations
        run_migrations(DB_PATH, os.path.dirname(os.path.abspath(__file__)))
    except Exception as e_mig:
        print(f"⚠️ [DB MIGRATIONS] Lỗi chạy migration: {e_mig}")


# =============================================================================
# II. HÀM TIỆN ÍCH & MÁY TÍNH CÂY CÚ PHÁP AN TOÀN (PYTHON AST)
# =============================================================================
def parse_smart_amount(val_str: str, allow_negative: bool = False) -> int:
    """
    Chuyển đổi định dạng tiền thông minh sang số nguyên VNĐ.
    Ví dụ: '50k' -> 50000, '1.5m' -> 1500000, '2tr5' -> 2500000, '-67m' -> -67000000 (khi allow_negative=True).
    """
    s = (val_str or "").strip().lower().replace(",", "").replace("_", "")
    sign = 1
    if s.startswith("-"):
        if not allow_negative:
            raise ValueError("Số tiền âm không được phép.")
        sign = -1
        s = s[1:].strip()
    elif s.startswith("+"):
        s = s[1:].strip()

    # Xử lý dạng 2tr5, 1m5, 50k5
    m_mid = re.match(r"^(\d+)(tr|m|k)(\d+)$", s)
    if m_mid:
        main_part, unit, sub_part = m_mid.groups()
        mult = 1_000_000 if unit in ("tr", "m") else 1_000
        sub_val = int(sub_part) * (mult // (10 ** len(sub_part)))
        return sign * (int(main_part) * mult + sub_val)

    m_suffix = re.match(r"^(\d+(?:\.\d+)?)\s*(k|m|tr|b|ty)?$", s)
    if not m_suffix:
        raise ValueError("Số tiền không hợp lệ.")
    num_str, unit = m_suffix.groups()
    num = float(num_str)
    multipliers = {
        None: 1,
        "k": 1_000,
        "m": 1_000_000,
        "tr": 1_000_000,
        "b": 1_000_000_000,
        "ty": 1_000_000_000,
    }
    return sign * int(num * multipliers[unit])


def format_vnd(amount: int) -> str:
    """Định dạng số nguyên thành chuỗi tiền tệ VNĐ (VD: 50.000 VNĐ)."""
    return f"{amount:,}".replace(",", ".") + " VNĐ"


# Các toán tử được phép trong AST Calculator
ALLOWED_AST_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

# Biểu thức chính quy kiểm tra chuỗi có phải phép tính toán học không
MATH_PATTERN = re.compile(
    r"^\s*[\(\+\-]?\s*\d+(?:\.\d+)?[kmb]?\s*"
    r"(?:[\+\-\*xX\/÷\^\%]\s*[\(\+\-]?\s*\d+(?:\.\d+)?[kmb]?\s*[\)]*\s*)+$"
)


def _eval_ast_node(node):
    """Đệ quy tính giá trị cây cú pháp AST an toàn tuyệt đối (không dùng eval)."""
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    elif isinstance(node, ast.Constant):  # Python 3.8+
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError("Hằng số không hợp lệ")
    elif isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_AST_OPS:
            raise ValueError("Toán tử không được hỗ trợ")
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        # Giới hạn số mũ để chống treo bot (DoS)
        if op_type is ast.Pow and abs(right) > 1000:
            raise ValueError("Số mũ quá lớn")
        return ALLOWED_AST_OPS[op_type](left, right)
    elif isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_AST_OPS:
            raise ValueError("Toán tử đơn không hợp lệ")
        return ALLOWED_AST_OPS[op_type](_eval_ast_node(node.operand))
    else:
        raise ValueError("Cú pháp không nằm trong danh mục cho phép")


def safe_inline_calculate(raw_text: str):
    """
    Kiểm tra và tính toán biểu thức nếu tin nhắn là phép tính.
    Trả về chuỗi kết quả hoặc None nếu không phải phép tính.
    """
    text = raw_text.strip()
    if len(text) > 80 or not MATH_PATTERN.match(text):
        return None

    # Chuẩn hóa ký tự: x -> *, ÷ -> /, ^ -> **, 50k -> (50*1000)
    normalized = text.lower()
    normalized = re.sub(r"(\d+(?:\.\d+)?)k\b", r"(\1*1000)", normalized)
    normalized = re.sub(r"(\d+(?:\.\d+)?)m\b", r"(\1*1000000)", normalized)
    normalized = re.sub(r"(\d+(?:\.\d+)?)b\b", r"(\1*1000000000)", normalized)
    normalized = normalized.replace("x", "*").replace("÷", "/").replace("^", "**")

    try:
        tree = ast.parse(normalized, mode="eval")
        result = _eval_ast_node(tree)
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        elif isinstance(result, float):
            result = round(result, 4)

        # Định dạng dấu phẩy ngăn cách hàng nghìn nếu kết quả lớn
        res_str = f"{result:,}" if isinstance(result, (int, float)) else str(result)
        return res_str
    except Exception:
        return None


def get_guild_settings(guild_id: int) -> dict:
    """Lấy thông tin cấu hình Store của server, nếu chưa có thì khởi tạo mặc định."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM store_settings WHERE guild_id = ?", (guild_id,)
        ).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO store_settings (guild_id, bank_code, account_no, account_name)
                VALUES (?, ?, ?, ?)
                """,
                (guild_id, ENV_BANK_CODE.upper(), ENV_ACCOUNT_NO, ENV_ACCOUNT_NAME.upper()),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM store_settings WHERE guild_id = ?", (guild_id,)
            ).fetchone()
        return dict(row)


def build_vietqr_url(bank_code: str, account_no: str, account_name: str, amount: int = 0, add_info: str = "") -> str:
    """Tạo đường dẫn ảnh mã QR chuẩn SePay & VietQR."""
    bank_clean = quote(bank_code.strip().upper())
    acc_clean = quote(account_no.strip())
    name_clean = quote(account_name.strip().upper())
    info_clean = quote(add_info.strip())
    # Sử dụng SePay QR API (cực kỳ ổn định trên Discord, không bị Cloudflare hay Bot proxy chặn)
    return f"https://qr.sepay.vn/img?bank={bank_clean}&acc={acc_clean}&template=compact&amount={amount}&des={info_clean}"


async def fetch_qr_image_bytes(bank_code: str, account_no: str, account_name: str, amount: int = 0, add_info: str = ""):
    """
    Tải trực tiếp ảnh QR từ SePay / VietQR về bộ nhớ.
    Trả về (image_bytes, fallback_url).
    Gửi kèm file attachment giúp Discord hiển thị 100% không bao giờ bị lỗi proxy.
    """
    bank_clean = quote(bank_code.strip().upper())
    acc_clean = quote(account_no.strip())
    name_clean = quote(account_name.strip().upper())
    info_clean = quote(add_info.strip())

    sepay_url = f"https://qr.sepay.vn/img?bank={bank_clean}&acc={acc_clean}&template=compact&amount={amount}&des={info_clean}"
    vietqr_url = f"https://img.vietqr.io/image/{bank_clean}-{acc_clean}-compact2.png?accountName={name_clean}&amount={amount}&addInfo={info_clean}"

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    }

    async with aiohttp.ClientSession() as session:
        for url in [sepay_url, vietqr_url]:
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=4)) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        if len(data) > 1000:
                            return data, url
            except Exception:
                continue

    return None, sepay_url


def register_pending_payment(code: str, guild_id: int, channel_id: int, user_id: int = 0, amount: int = 0, note: str = "", message_id: int = 0, expires_at: float = 0):
    """Đăng ký mã giao dịch đang chờ thanh toán để webhook ngân hàng gửi đúng kênh."""
    clean_code = re.sub(r"\s+", "", code.strip().upper())
    now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
    with get_db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO pending_payments (code, guild_id, channel_id, user_id, amount, note, created_at, status, expires_at, message_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (clean_code, guild_id, channel_id, user_id, amount, note, now_str, expires_at, message_id),
        )
        conn.commit()


async def schedule_qr_expiration(guild_id: int, channel_id: int, message_id: int, code: str, delay_seconds: int = 600):
    """Đợi delay_seconds (10 phút = 600s). Nếu chưa thanh toán thì tự động hủy mã QR và cập nhật thông báo."""
    await asyncio.sleep(delay_seconds)
    try:
        clean_code = re.sub(r"\s+", "", code.strip().upper())
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM pending_payments WHERE code = ? ORDER BY id DESC LIMIT 1",
                (clean_code,),
            ).fetchone()
            if not row or row["status"] != "pending":
                # Đã thanh toán (status == 'paid') hoặc đã hủy trước đó
                return

            conn.execute(
                "UPDATE pending_payments SET status = 'expired' WHERE code = ?",
                (clean_code,),
            )
            conn.commit()
            amt = row["amount"]

        # Cập nhật tin nhắn Discord nếu có thể
        ch = bot.get_channel(channel_id)
        if not ch:
            try:
                ch = await bot.fetch_channel(channel_id)
            except Exception:
                ch = None

        if ch:
            g_obj = getattr(ch, "guild", None) or bot.get_guild(guild_id)
            qr_mins = max(1, int(round(delay_seconds / 60)))
            expired_embed, notice_str = build_qr_expired_embed(g_obj, clean_code, amt, qr_minutes=qr_mins)
            if message_id:
                try:
                    msg = await ch.fetch_message(message_id)
                    if msg:
                        await msg.edit(embed=expired_embed, attachments=[])
                except Exception as e:
                    print(f"⚠️ Lỗi cập nhật tin nhắn QR hết hạn: {e}")

            # Gửi thông báo ngắn trong kênh
            if notice_str:
                try:
                    await ch.send(notice_str)
                except Exception as e:
                    print(f"⚠️ Lỗi gửi thông báo hết hạn QR: {e}")
    except Exception as ex:
        print(f"⚠️ Lỗi tiến trình schedule_qr_expiration: {ex}")


async def resolve_payment_channel_and_user(desc: str):
    """
    Phân tích nội dung chuyển khoản để tìm chính xác TextChannel Discord và User ID.
    Hỗ trợ cả phòng Ticket và các phòng gõ lệnh .qr.
    Trả về (channel, user_id, matched_code, is_expired, expected_amount).
    """
    desc_upper = desc.upper().strip()

    # 1. Tìm các tiền tố phổ biến: TICKETxxxx, HDxxxx, QRxxxx, CKxxxx
    code_matches = re.findall(r"(TICKET\s*\d+|HD\s*\d+|QR\s*\d+|CK\s*\d+)", desc_upper)
    candidate_codes = [re.sub(r"\s+", "", m) for m in code_matches]

    # 2. Tìm các chuỗi 4-8 chữ số độc lập
    num_matches = re.findall(r"\b(\d{4,8})\b", desc_upper)
    for n in num_matches:
        candidate_codes.append(f"TICKET{n}")
        candidate_codes.append(f"HD{n}")
        candidate_codes.append(f"QR{n}")
        candidate_codes.append(f"CK{n}")
        candidate_codes.append(n)

    # 3. Tra cứu trong bảng pending_payments
    with get_db() as conn:
        for c in candidate_codes:
            row = conn.execute(
                "SELECT * FROM pending_payments WHERE code = ? OR code LIKE ? ORDER BY id DESC LIMIT 1",
                (c, f"%{c}%"),
            ).fetchone()
            if row:
                is_expired = (row["status"] == "expired") if "status" in row.keys() else False
                expected_amount = int(row["amount"] or 0) if "amount" in row.keys() else 0
                ch_id = row["channel_id"]
                ch = bot.get_channel(ch_id)
                if not ch:
                    try:
                        ch = await bot.fetch_channel(ch_id)
                    except Exception:
                        ch = None
                if ch:
                    return ch, row["user_id"], row["code"], is_expired, expected_amount

    # 4. Fallback: Nếu giao dịch tạo trước khi có bảng pending_payments, dò theo topic/tên kênh
    for target_code in num_matches:
        for guild in bot.guilds:
            for ch in guild.text_channels:
                matched = (
                    ch.name.endswith(f"-{target_code}")
                    or f"ticket{target_code}" in ch.name.lower()
                    or (ch.topic and f"TICKET{target_code}" in ch.topic.upper())
                    or (ch.topic and target_code in ch.topic)
                )
                if matched:
                    u_id = 0
                    if ch.topic:
                        m_uid = re.search(r"\((\d{15,21})\)", ch.topic)
                        if m_uid:
                            u_id = int(m_uid.group(1))
                    return ch, u_id, f"TICKET{target_code}", False, 0

    return None, 0, None, False, 0


# =============================================================================
# III. KHỞI TẠO BOT & ANTI-SPAM TRACKER
# =============================================================================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
PREFIX = "."
bot = commands.Bot(command_prefix=[".", ">"], intents=intents, help_command=None)

def auto_cleanup_and_migrate_host_files():
    """
    Tự động dọn dẹp các file cũ/thừa trên Host Katabump mà KHÔNG LÀM MẤT DỮ LIỆU CŨ:
    1. Bảo toàn tuyệt đối: bot_data.db, .env, boost_tokens_data/, data/, config/rpc_config.json, config/config.json.
    2. Nếu có file `rpc_config.json` nằm lạc ở ngoài thư mục gốc (như trên Katabump), tự động gộp (merge)
       danh sách tài khoản/token vào `config/rpc_config.json` rồi mới dọn file thừa ở ngoài gốc.
    3. Xóa tận gốc các file tính năng đã loại bỏ (badge_spoofer.py, quest_orb.py, stream_config.json, vietnamese_dictionary.txt).
    4. Xóa các bản sao file Cog bị upload nhầm ra ngoài thư mục gốc (ai_chatbot.py, custom_rpc.py, product_panel.py, server_fund.py)
       sau khi đã có bản chuẩn bên trong thư mục `cogs/`.
    """
    import json as _json
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cogs_dir = os.path.join(base_dir, "cogs")
    config_dir = os.path.join(base_dir, "config")
    os.makedirs(cogs_dir, exist_ok=True)
    os.makedirs(config_dir, exist_ok=True)

    # 1. Tự động gộp rpc_config.json ở thư mục gốc (nếu có) vào config/rpc_config.json để không mất Token RPC
    root_rpc_cfg = os.path.join(base_dir, "rpc_config.json")
    target_rpc_cfg = os.path.join(config_dir, "rpc_config.json")
    if os.path.exists(root_rpc_cfg):
        try:
            with open(root_rpc_cfg, "r", encoding="utf-8") as f:
                root_data = _json.load(f)
            target_data = {}
            if os.path.exists(target_rpc_cfg):
                try:
                    with open(target_rpc_cfg, "r", encoding="utf-8") as f:
                        target_data = _json.load(f)
                except Exception:
                    target_data = {}
            # Gộp accounts nếu root_data có dữ liệu mà target_data chưa có hoặc ít hơn
            root_accs = root_data.get("accounts", []) if isinstance(root_data, dict) else []
            target_accs = target_data.get("accounts", []) if isinstance(target_data, dict) else []
            existing_tokens = {a.get("token") for a in target_accs if isinstance(a, dict) and a.get("token")}
            merged_changed = False
            for acc in root_accs:
                if isinstance(acc, dict) and acc.get("token") and acc.get("token") not in existing_tokens:
                    target_accs.append(acc)
                    existing_tokens.add(acc.get("token"))
                    merged_changed = True
            if not target_data and isinstance(root_data, dict):
                target_data = root_data
                merged_changed = True
            elif merged_changed:
                target_data["accounts"] = target_accs
            if merged_changed or not os.path.exists(target_rpc_cfg):
                with open(target_rpc_cfg, "w", encoding="utf-8") as f:
                    _json.dump(target_data, f, ensure_ascii=False, indent=2)
                print("💾 [HOST MIGRATE] Đã tự động bảo toàn & gộp dữ liệu từ rpc_config.json gốc vào config/rpc_config.json!")
            os.remove(root_rpc_cfg)
            print("🧹 [HOST CLEANUP] Đã dọn file rpc_config.json bị nằm trùng ở thư mục gốc.")
        except Exception as e:
            print(f"⚠️ [HOST MIGRATE] Lỗi khi gộp rpc_config.json: {e}")

    # 2. Xóa vĩnh viễn các file của tính năng đã bỏ (Badge, Orb, Stream, Nối từ, AI Chatbot)
    data_dir = os.path.join(base_dir, "data")
    obsolete_files = [
        os.path.join(cogs_dir, "badge_spoofer.py"),
        os.path.join(cogs_dir, "quest_orb.py"),
        os.path.join(cogs_dir, "ai_chatbot.py"),
        os.path.join(base_dir, "badge_spoofer.py"),
        os.path.join(base_dir, "quest_orb.py"),
        os.path.join(base_dir, "ai_chatbot.py"),
        os.path.join(base_dir, "cloudflare_gemini_proxy.js"),
        os.path.join(config_dir, "stream_config.json"),
        os.path.join(config_dir, "stream_config.example.json"),
        os.path.join(config_dir, "ai_runtime_config.json"),
        os.path.join(data_dir, "channel_models.json"),
        os.path.join(base_dir, "stream_config.json"),
    ]
    for obs_path in obsolete_files:
        if os.path.exists(obs_path):
            try:
                os.remove(obs_path)
                print(f"🗑️ [HOST CLEANUP] Đã xóa file tính năng cũ: {os.path.relpath(obs_path, base_dir)}")
            except Exception:
                pass

    # 3. Dọn các file Cog bị upload nhầm ở ngoài thư mục gốc (nếu trong cogs/ đã có bản chuẩn)
    stray_root_cogs = [
        "ai_chatbot.py",
        "custom_rpc.py",
        "product_panel.py",
        "server_fund.py",
        "security_ticket_secret.py",
        "autoboost.py",
        "mk_extras.py",
        "web_dashboard.py",
    ]
    for cog_filename in stray_root_cogs:
        root_copy = os.path.join(base_dir, cog_filename)
        proper_copy = os.path.join(cogs_dir, cog_filename)
        if os.path.exists(root_copy) and os.path.exists(proper_copy):
            try:
                os.remove(root_copy)
                print(f"🧹 [HOST CLEANUP] Đã dọn file bị nằm nhầm ngoài thư mục gốc: {cog_filename} (Đã dùng bản trong cogs/{cog_filename})")
            except Exception:
                pass


ALLOWED_COGS = [
    "anti_alt",
    "anti_raid_scam",
    "autoboost",
    "host_renewal",
    "info_lookup",
    "mk_extras",
    "mk_parity",
    "product_panel",
    "renewal",
    "security_ticket_secret",
    "server_fund",
    "warranty",
    "web_dashboard",
    "web_menu",
    "word_guard",
]
if os.getenv("ENABLE_CUSTOM_RPC", "").strip().lower() in ("1", "true", "yes"):
    ALLOWED_COGS.append("custom_rpc")


async def _record_ticket_opened_helper(*args, **kwargs):
    from cogs.security_ticket_secret import record_ticket_opened
    return await record_ticket_opened(*args, **kwargs)


# Chia sẻ helper functions cho các module mở rộng (cogs)
bot.mk_helpers = {
    "get_guild_settings": get_guild_settings,
    "get_db": get_db,
    "init_db": init_db,
    "DB_PATH": DB_PATH,
    "PORT": PORT,
    "DASHBOARD_OWNER_IDS": DASHBOARD_OWNER_IDS,
    "get_user_perm_level": lambda member: get_user_perm_level(member),
    "create_store_ticket_channel": lambda *args, **kwargs: create_store_ticket_channel(*args, **kwargs),
    "move_ticket_to_category": lambda *args, **kwargs: move_ticket_to_category(*args, **kwargs),
    "get_user_total_spent": lambda guild_id, user_id: get_user_total_spent(guild_id, user_id),
    "sync_user_vip_roles": lambda guild, member, notify_channel=None: check_and_upgrade_vip_role(guild, member, notify_channel=notify_channel),
    "check_and_upgrade_vip_role": lambda guild, member, notify_channel=None: check_and_upgrade_vip_role(guild, member, notify_channel=notify_channel),
    "record_ticket_opened": lambda *args, **kwargs: _record_ticket_opened_helper(*args, **kwargs),
    "process_sepay_webhook_data": lambda data: process_sepay_webhook_data(data),
    "run_discord_backup": lambda target_channel=None, reason="manual": run_discord_backup(target_channel=target_channel, reason=reason),
    "load_ticket_panel_config": lambda: load_ticket_panel_config(),
    "save_ticket_panel_config": lambda cfg: save_ticket_panel_config(cfg),
    "load_ticket_access_config": lambda guild_id: load_ticket_access_config(guild_id),
    "save_ticket_access_config": lambda guild_id, raw: save_ticket_access_config(guild_id, raw),
    "build_ticket_channel_overwrites": lambda guild, opener=None, ticket_type="buy": build_ticket_channel_overwrites(guild, opener=opener, ticket_type=ticket_type),
    "sync_ticket_categories_permissions": lambda guild: sync_ticket_categories_permissions(guild),
    "count_user_open_tickets": lambda guild, user_id: count_user_open_tickets(guild, user_id),
    "build_ticket_panel_embed": lambda guild=None: build_ticket_panel_embed(guild),
    "StorePriceListView": lambda guild=None: StorePriceListView(guild),
    "load_giveaway_config": lambda: load_giveaway_config(),
    "save_giveaway_config": lambda cfg: save_giveaway_config(cfg),
    "load_giveaway_odds": lambda guild_id: load_giveaway_odds(guild_id),
    "save_giveaway_odds": lambda guild_id, raw: save_giveaway_odds(guild_id, raw),
    "finish_giveaway": lambda message_id: finish_giveaway(message_id),
    "build_giveaway_embed": lambda *args, **kwargs: build_giveaway_embed(*args, **kwargs),
    "launch_giveaway_message": lambda *args, **kwargs: launch_giveaway_message(*args, **kwargs),
    "parse_giveaway_args": lambda raw: parse_giveaway_args(raw),
    "GiveawayView": lambda guild=None: GiveawayView(guild),
    "parse_time_duration": lambda t: parse_time_duration(t),
    "parse_discord_emoji": lambda raw, guild=None: parse_discord_emoji(raw, guild),
    "resolve_guild_emojis_in_text": lambda guild, text: resolve_guild_emojis_in_text(guild, text),
    "normalize_emoji_code": lambda raw, guild=None: normalize_emoji_code(raw, guild),
    "refresh_app_emojis_cache": lambda target_bot=None: refresh_app_emojis_cache(target_bot),
    "load_legit_config": lambda: load_legit_config(),
    "save_legit_config": lambda cfg: save_legit_config(cfg),
    "load_bill_config": lambda: load_bill_config(),
    "save_bill_config": lambda cfg: save_bill_config(cfg),
    "load_qr_ui_config": lambda: load_qr_ui_config(),
    "save_qr_ui_config": lambda cfg: save_qr_ui_config(cfg),
    "build_quick_qr_embed": lambda guild, settings, note, channel=None, amount=0, custom_title=None: build_quick_qr_embed(guild, settings, note, channel, amount, custom_title),
    "build_vietqr_payment_embed": lambda guild, settings, amount, transfer_note, channel, requester, channel_code, qr_minutes=10: build_vietqr_payment_embed(guild, settings, amount, transfer_note, channel, requester, channel_code, qr_minutes),
    "load_menus_ui_config": lambda: load_menus_ui_config(),
    "save_menus_ui_config": lambda cfg: save_menus_ui_config(cfg),
    "build_warranty_embed": lambda guild=None: build_warranty_embed(guild),
    "load_banggia_config": lambda: load_banggia_config(),
    "save_banggia_config": lambda cfg: save_banggia_config(cfg),
    "load_panel_config": lambda: load_panel_config_helper(),
    "save_panel_config": lambda cfg: save_panel_config_helper(cfg),
    "format_bill_line": lambda guild, bill_no, customer_id, item_name, quantity=1, is_done=False: format_bill_line(guild, bill_no, customer_id, item_name, quantity, is_done),
    "format_product_with_emoji": lambda guild, raw_item: format_product_with_emoji(guild, raw_item),
    "extract_product_emoji_and_name": lambda guild, raw_item: extract_product_emoji_and_name(guild, raw_item),
    "update_bill_emoji_or_item": lambda guild, bill_no, new_val, emoji_only=False: update_bill_emoji_or_item(guild, bill_no, new_val, emoji_only),
    "refresh_recent_bills": lambda guild, limit=15: refresh_recent_bills(guild, limit),
    "get_recent_bills_for_guild": lambda guild, limit=20: get_recent_bills_for_guild(guild, limit),
    "OrderLegitRequestView": lambda cfg=None, guild=None: OrderLegitRequestView(cfg, guild),
    "build_lg_request_embed": lambda guild, order_id, bill_no, customer_id, staff_id, item_name, selected_stars=5: build_lg_request_embed(guild, order_id, bill_no, customer_id, staff_id, item_name, selected_stars),
    "build_customer_review_embed": lambda *args, **kwargs: build_customer_review_embed(*args, **kwargs),
    "get_total_legit_count": lambda guild_id: get_total_legit_count(guild_id),
    "set_total_legit_count": lambda guild_id, target_total: set_total_legit_count(guild_id, target_total),
    "sync_observed_legit_count": lambda guild, legit_channel=None: sync_observed_legit_count(guild, legit_channel),
    "update_legit_channel_counter": lambda guild, legit_channel=None, force=False: update_legit_channel_counter(guild, legit_channel, force=force),
    "parse_trailing_legit_number": lambda name: parse_trailing_legit_number(name),
    "get_guild_spending_leaderboard": lambda guild: get_guild_spending_leaderboard(guild),
    "set_user_spending_exact": lambda guild_id, user_id, total_spent, orders_count=1, staff_id=0, item_label="Khôi phục Top Chi Tiêu": set_user_spending_exact(guild_id, user_id, total_spent, orders_count, staff_id, item_label),
    "bulk_restore_spending": lambda guild, entries, staff_id=0, upgrade_vip=False: bulk_restore_spending(guild, entries, staff_id=staff_id, upgrade_vip=upgrade_vip),
}


async def bot_setup_hook():
    """Tự động dọn file thừa trên Host và tải danh sách Cogs chính thức."""
    auto_cleanup_and_migrate_host_files()
    cogs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cogs")
    if os.path.exists(cogs_dir):
        for cog_name in ALLOWED_COGS:
            cog_file = os.path.join(cogs_dir, f"{cog_name}.py")
            if os.path.exists(cog_file):
                ext = f"cogs.{cog_name}"
                try:
                    await bot.load_extension(ext)
                    print(f"📦 [EXTENSION] Đã tải thành công Module: {ext}")
                except Exception as e:
                    print(f"⚠️ [EXTENSION] Lỗi khi tải {ext}: {e}")
        try:
            synced = await bot.tree.sync()
            print(f"🌲 [SLASH COMMANDS] Đã đồng bộ {len(synced)} lệnh Slash toàn cục.")
        except Exception as e:
            print(f"⚠️ [SLASH COMMANDS] Lỗi khi đồng bộ tree: {e}")

bot.setup_hook = bot_setup_hook

# Bộ nhớ đệm chống Spam: lưu lịch sử thời gian nhắn tin của từng user
spam_tracker = defaultdict(lambda: deque(maxlen=6))
# Anti-Spam nâng cao: lưu nội dung tin nhắn gần nhất để phát hiện spam lặp
duplicate_msg_tracker = defaultdict(lambda: deque(maxlen=5))
webserver_started = False

# =============================================================================
# III.B. HỆ THỐNG ANTI-NUKE (CHỐNG PHÁ HOẠI SERVER)
# =============================================================================
# Theo dõi hành động nguy hiểm: xóa kênh, xóa role, ban member
nuke_action_tracker = defaultdict(lambda: deque(maxlen=10))  # key: (guild_id, user_id)
NUKE_THRESHOLD = 3        # Số hành động nguy hiểm tối đa trong NUKE_INTERVAL giây
NUKE_INTERVAL = 10.0      # Khoảng thời gian giám sát (giây)
NUKE_WHITELIST = set()     # Set user_id được miễn kiểm tra Anti-Nuke (Owner)

async def check_nuke_action(guild: discord.Guild, user_id: int, action_type: str):
    """
    Kiểm tra hành động của moderator có phải đang nuke server không.
    Nếu vượt ngưỡng, tự động strip toàn bộ role + ban.
    """
    if user_id == guild.owner_id or user_id in NUKE_WHITELIST:
        return False
    if user_id == bot.user.id:
        return False

    key = (guild.id, user_id)
    now = time.time()
    nuke_action_tracker[key].append((now, action_type))

    # Đếm số hành động trong khoảng NUKE_INTERVAL giây gần nhất
    recent = [(t, a) for t, a in nuke_action_tracker[key] if now - t <= NUKE_INTERVAL]
    nuke_action_tracker[key] = deque(recent, maxlen=10)

    if len(recent) >= NUKE_THRESHOLD:
        # NUKE DETECTED — Xử phạt ngay lập tức
        member = guild.get_member(user_id)
        if member:
            try:
                # Strip toàn bộ role khỏi kẻ phá hoại
                roles_to_remove = [r for r in member.roles if r != guild.default_role and r < guild.me.top_role]
                if roles_to_remove:
                    await member.remove_roles(*roles_to_remove, reason=f"⛔ Anti-Nuke: Phát hiện hành vi phá hoại ({len(recent)} hành động trong {NUKE_INTERVAL}s)")
            except Exception as e:
                print(f"⚠️ Anti-Nuke: Lỗi strip role {member}: {e}")
            try:
                await member.ban(reason=f"⛔ Auto-Ban Anti-Nuke: Thực hiện {len(recent)} hành động nguy hiểm ({', '.join(a for _, a in recent)}) trong {NUKE_INTERVAL}s")
            except Exception as e:
                print(f"⚠️ Anti-Nuke: Lỗi ban {member}: {e}")

        # Gửi cảnh báo cho Owner
        try:
            owner = guild.owner
            if owner:
                alert_embed = discord.Embed(
                    title="🚨 CẢNH BÁO ANTI-NUKE: PHÁT HIỆN PHÁ HOẠI SERVER!",
                    description=(
                        f"⛔ **Kẻ phá hoại:** <@{user_id}> (`{user_id}`)\n"
                        f"⛔ **Server:** `{guild.name}`\n"
                        f"⛔ **Hành động:** `{', '.join(a for _, a in recent)}`\n"
                        f"⛔ **Trong vòng:** `{NUKE_INTERVAL}` giây\n\n"
                        f"✅ Đã tự động **strip toàn bộ role** và **ban** khỏi server!\n"
                        f"⚠️ Nếu đây là nhầm lẫn, hãy unban bằng lệnh `>unban {user_id}`"
                    ),
                    color=COLOR_DANGER,
                    timestamp=datetime.now(VN_TZ),
                )
                await owner.send(embed=alert_embed)
        except Exception:
            pass

        # Log vào kênh audit nếu có
        for ch in guild.text_channels:
            if "log" in ch.name.lower() or "audit" in ch.name.lower():
                try:
                    await ch.send(embed=alert_embed)
                except Exception:
                    pass
                break

        nuke_action_tracker[key].clear()
        return True
    return False


# =============================================================================
# III.C. HÀM MÃ HÓA / GIẢI MÃ BASE64 CHO TOKEN / LINK / COOKIE
# =============================================================================
def encode_secret_b64(plaintext: str) -> str:
    """Mã hóa nội dung nhạy cảm bằng Base64 xáo trộn để tránh Discord quét."""
    raw = plaintext.encode("utf-8")
    b64 = base64.b64encode(raw).decode("utf-8")
    # Xáo trộn thêm: đảo ngược + thêm padding giả
    shuffled = b64[::-1]
    salt = hashlib.md5(raw).hexdigest()[:6]
    return f"ENC:{salt}:{shuffled}"

def decode_secret_b64(encoded: str) -> str:
    """Giải mã nội dung đã mã hóa Base64 xáo trộn."""
    try:
        if not encoded.startswith("ENC:"):
            return encoded  # Dữ liệu cũ chưa mã hóa
        parts = encoded.split(":", 2)
        if len(parts) != 3:
            return encoded
        shuffled = parts[2]
        b64 = shuffled[::-1]
        return base64.b64decode(b64).decode("utf-8")
    except Exception:
        return encoded  # Fallback: trả về nguyên bản nếu giải mã lỗi


# =============================================================================
# III.E. HỆ THỐNG PHÂN QUYỀN LỆNH & MỨC ĐỘ LỆNH (COMMAND PERMISSION LEVELS)
# =============================================================================
BOT_OWNER_ID = int(os.getenv("BOT_OWNER_ID", "944428607642664972") or "944428607642664972")
# Co-Owner của bot (đồng sở hữu): được quyền tối cao tương đương Chủ Server khi dùng lệnh & Dashboard
CO_OWNER_ID = int(os.getenv("CO_OWNER_ID", "1034425910327259136") or "1034425910327259136")
DASHBOARD_OWNER_IDS = {BOT_OWNER_ID, CO_OWNER_ID}

LEVEL_NAMES = {
    0: "👤 Thành viên (Member)",
    1: "💎 Khách Hàng / VIP",
    2: "🛡️ Điều hành viên / Staff",
    3: "⚡ Quản trị viên (Admin)",
    4: "👑 Chủ Server (Guild Owner)",
    5: "💻 Chủ Bot (Bot Developer)",
}

LEVEL_DESCRIPTIONS = {
    0: "Tất cả mọi người trong server (Giải trí, Mini-game, Ví Xu cá nhân, Form bảo mật)",
    1: "Thành viên VIP hoặc khách hàng thân thiết (Mở ticket, tạo VietQR, ưu đãi)",
    2: "Nhân viên & Điều hành viên (Quản lý ticket, xử phạt warn/mute/kick, chốt đơn)",
    3: "Quản trị viên (Setup Store, quản lý kho stock, ban/unban, cấu hình bot, set quyền lệnh)",
    4: "Chủ sở hữu máy chủ (Ẩn kênh Log Dyno/Kênh bí mật, Chặn Quản lý tự ý Add Bot, Anti-Nuke)",
    5: "Nhà phát triển / Chủ Bot (Treo RPC 24/7, Sao lưu/Khôi phục database, toàn quyền tối cao)",
}

DEFAULT_COMMAND_LEVELS = {
    # Level 0: Member (Tất cả mọi người)
    "taixiu": 0, "tx": 0,
    "flip": 0, "coinflip": 0, "cf": 0,
    "bal": 0, "balance": 0, "tien": 0, "vi": 0,
    "daily": 0, "diemdanh": 0,
    "pay": 0, "chuyentien": 0,
    "top": 0, "bxh": 0,
    "shop": 0, "cuahang": 0,
    "buy": 0, "mua": 0,
    "profile": 0, "hoso": 0, "me": 0,
    "rank": 0, "level": 0,
    "toplevel": 0, "topcap": 0,
    "spent": 0, "chitieu": 0,
    "banggia": 0, "price": 0,
    "checkscam": 0, "scam": 0,
    "formacc": 0, "guiacc": 0, "sendacc": 0, "bangacc": 0, "nhapacc": 0,
    "paste": 0, "taoban": 0,
    "mysecret": 0,
    "redeem": 0, "nhapkey": 0,
    "serverinfo": 0, "thongtinserver": 0,
    "faq": 0, "hoidap": 0,
    "banner": 0,
    "createticket": 0, "ticket": 0,
    "closerequest": 0, "yeucaudong": 0, "tcr": 0,
    "qr": 0, "vietqr": 0, "bank": 0,

    # Level 1: Khách hàng / VIP
    "viptier": 1,

    # Level 2: Staff / Moderator (Khóa .help và .cmdlevel từ Staff trở lên để thành viên thường không spam)
    "help": 2, "trogiup": 2, "lenh": 2, "commands": 2,
    "cmdlevel": 2, "permlevel": 2, "cmdlevels": 2,
    "rename": 2, "doiten": 2,
    "done": 2, "hoantat": 2, "dongticket": 2,
    "lendon": 2, "taodon": 2, "order": 2, "legit": 2, "yeucaulegit": 2, "reqlegit": 2,
    "closeticket": 2, "close": 2, "dongticketngay": 2,
    "hold": 2, "giucho": 2,
    "unhold": 2, "huygiucho": 2,
    "sellstock": 2, "banstock": 2,
    "stock": 2, "kho": 2,
    "warn": 2, "canhbao": 2,
    "warnings": 2,
    "mute": 2, "cam": 2,
    "unmute": 2, "gocam": 2,
    "kick": 2, "duoi": 2,
    "lock": 2, "khoakenh": 2,
    "unlock": 2, "mokenh": 2,
    "clear": 2, "xoa": 2, "purge": 2,
    "cancelqr": 2, "huyqr": 2, "delqr": 2,

    # Level 3: Administrator
    "setadmin": 3, "setroleadmin": 3, "adminrole": 3,
    "setstaff": 3, "setrolestaff": 3, "staffrole": 3, "setmod": 3,
    "setvip": 3, "setrolevip": 3, "viprole": 3,
    "phanquyen": 3, "roles": 3, "perms": 3, "quyen": 3, "caidatquyen": 3,
    "setupstock": 3, "ghimstock": 3,
    "addstock": 3, "themstock": 3,
    "syncstock": 3, "dongbostock": 3,
    "delstock": 3, "xoastock": 3,
    "clearstock": 3,
    "importstock": 3,
    "setstore": 3,
    "setupqr": 3,
    "doanhthu": 3,
    "setupviproles": 3, "taorolevip": 3,
    "setviptier": 3, "themvip": 3,
    "viptiers": 3, "dschitiêuvip": 3,
    "delviptier": 3, "xoavip": 3,
    "syncvip": 3, "quetvip": 3,
    "addspent": 3, "nap": 3,
    "trutien": 3, "subspent": 3, "remspent": 3, "truchitieu": 3, "setspent": 3,
    "congtien": 3, "truxu": 3,
    "addtucam": 3, "deltucam": 3, "tucam": 3, "tucamtoggle": 3,
    "setbillemoji": 2, "refreshbills": 2,
    "toplevel": 0,
    "setuplegit": 3,
    "setupdon": 3, "setorder": 3, "setuporder": 3, "kenhdon": 3,
    "setupnotify": 3,
    "addscam": 3,
    "addshopitem": 3, "themshop": 3,
    "delshopitem": 3, "xoashop": 3,
    "addlevelrole": 3, "themrolelevel": 3,
    "setlevelupchannel": 3,
    "genkey": 3, "taokey": 3,
    "gstart": 3, "giveaway": 3, "ga": 3,
    "gend": 3,
    "greroll": 3, "rlga": 3, "reroll": 3, "quaylai": 3,
    "gboost": 4, "giveawayodds": 4, "cocauga": 4, "tilega": 4,
    "ban": 3,
    "unban": 3,
    "addrole": 3,
    "removerole": 3,
    "autorole": 3,
    "announce": 3, "thongbao": 3,
    "steal": 3,
    "antinuke": 3, "antiraid": 3,
    "ticketlog": 3, "setticketlog": 3, "ticket-setup-log": 3,
    "setupticket": 2, "ticketpanel": 2, "bangticket": 2, "setupdanhmucticket": 2,
    "chuyenmuc": 2, "moveticket": 2, "doimuc": 2,
    "setupbanggia": 2, "setbanggia": 2, "editbanggia": 2,
    "setbannerbanggia": 2, "bannerbanggia": 2, "setbanner": 2,
    "emojiserver": 2, "listemoji": 2, "emojis": 2,
    "setup_baybot": 3, "setupbaybot": 3, "setbaybot": 3, "baybot": 3,
    "setup_antiraid": 3, "setupantiraid": 3, "create_trap_channel": 3, "taokenhchongspam": 3,
    "unset_baybot": 3, "tatbaybot": 3, "delbaybot": 3, "unset_antiraid": 3,
    "raidmode": 3, "antiraidmode": 3, "antiraidwl": 3, "whitelistraid": 3, "baybotwl": 3,
    "giahan": 4, "renew": 4, "hostrenew": 4, "nhacgiahan": 4,
    "setcmdperm": 3, "setperm": 3, "cmdperm": 3, "cmdperms": 3, "listperms": 3,
    "resetcmdperm": 3, "disablecmd": 3, "enablecmd": 3, "resetallperms": 3,

    # Các lệnh mới (Dashboard, Menu, Word, Note, Welcome...)
    "dashboard": 4, "web": 4, "dash": 4,
    "menus": 3, "menulist": 3, "sendmenu": 3, "guimenu": 3,
    "setword": 3, "xword": 3, "words": 3, "delword": 3, "wordfilter": 3, "wordrule": 3, "loctu": 3,
    "setnote": 3, "xnote": 3, "delnote": 3,
    "setwlc": 3, "testwlc": 3,
    "addtic": 2, "dl": 2, "giaohang": 2,
    "avt": 0, "avatar": 0, "note": 0, "notes": 0,
    "info": 0, "tt": 0, "thongtin": 0, "checkinfo": 0,
    "svinfo": 0, "sv": 0, "server": 0,
    "userinfo": 0, "ui": 0, "whois": 0, "uinfo": 0,
    "roleinfo": 0, "ri": 0, "rinfo": 0,
    "channelinfo": 0, "ci": 0, "cinfo": 0,
    "inviteinfo": 0, "invinfo": 0, "checksv": 0,
    "botinfo": 0, "bi": 0, "binfo": 0,
    "legitcheck": 2, "ticketlogcheck": 2, "setchannels": 3, "kenhcauhinh": 3,

    # Level 4: Server Owner (Độc quyền Chủ Server)
    "ankenh": 4, "hidelog": 4, "locklog": 4, "andynolog": 4, "lockchannel": 4, "ankenhlog": 4,
    "themnguoikenh": 4, "secretadd": 4, "addloguser": 4,
    "xoanguoikenh": 4, "secretremove": 4, "removeloguser": 4,
    "antibot": 4, "chanbot": 4, "antiaddbot": 4,
    "allowserver": 4, "whitelistserver": 4, "chophepserver": 4,
    "banall_lock": 4, "kickall_lock": 4, "nukechannels_lock": 4,
    "backupdb": 4, "saoluudb": 4, "downloaddb": 4,
    "backupall": 4, "saoluu": 4, "backup": 4,
    "restoredb": 4, "khoiphucdb": 4, "uploaddb": 4,
    "sepay": 3, "bankwebhook": 3, "sepaystatus": 3,

    # Level 5: Bot Developer / Owner Tối Cao
    "rpc": 5, "customrpc": 5, "treorpc": 5,
}


def get_user_perm_level(member: discord.Member) -> int:
    """Xác định cấp bậc quyền hạn thực tế của thành viên trong Server."""
    if not isinstance(member, discord.Member):
        return 0
    # 1. Bot Owner
    if BOT_OWNER_ID and member.id == BOT_OWNER_ID:
        return 5
    # 1b. Co-Owner (đồng sở hữu bot)
    if CO_OWNER_ID and member.id == CO_OWNER_ID:
        return 4
    # 2. Server Owner
    if member.guild and member.id == member.guild.owner_id:
        return 4
    # 3. Administrator & Quản lý Server Discord (manage_guild)
    if member.guild_permissions.administrator or member.guild_permissions.manage_guild:
        return 3

    # 4. Kiểm tra Role đã cài đặt qua database (.setadmin, .setstaff, .setvip)
    if member.guild:
        try:
            settings = get_guild_settings(member.guild.id)
            m_role_ids = {r.id for r in member.roles}
            if settings.get("admin_role_id") and settings["admin_role_id"] in m_role_ids:
                return 3
            if settings.get("staff_role_id") and settings["staff_role_id"] in m_role_ids:
                return 2
            if settings.get("vip_role_id") and settings["vip_role_id"] in m_role_ids:
                return 1
        except Exception:
            pass

    # 5. Moderator / Staff theo quyền hạn Discord hoặc tên Role
    if (
        member.guild_permissions.manage_messages
        or member.guild_permissions.manage_channels
        or member.guild_permissions.manage_guild
        or member.guild_permissions.kick_members
        or any(keyword in r.name.lower() for r in member.roles for keyword in ["staff", "mod", "quản lý", "quan ly", "admin", "qtv", "nhân viên"])
    ):
        return 2

    # 6. VIP / Khách Hàng Thân Thiết
    if any("vip" in r.name.lower() or "khách" in r.name.lower() for r in member.roles):
        return 1
    # Check spent_tracker
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT total_spent FROM spent_tracker WHERE guild_id = ? AND user_id = ?",
                (member.guild.id, member.id),
            ).fetchone()
            if row and row[0] >= 50000:
                return 1
    except Exception:
        pass

    return 0


def get_command_perm_info(guild_id: int, command_name: str) -> dict:
    """Lấy thông tin cấu hình quyền của lệnh cho guild. Nếu chưa custom thì lấy mặc định."""
    cmd_name = command_name.lower().lstrip(".>")
    default_lvl = DEFAULT_COMMAND_LEVELS.get(cmd_name, 0)
    info = {
        "command_name": cmd_name,
        "min_level": default_lvl,
        "allowed_roles": [],
        "allowed_users": [],
        "is_disabled": 0,
        "is_custom": False,
    }
    if not guild_id:
        return info

    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT min_level, allowed_roles, allowed_users, is_disabled FROM command_permissions WHERE guild_id = ? AND command_name = ?",
                (guild_id, cmd_name),
            ).fetchone()
            if row:
                info["min_level"] = row["min_level"]
                info["is_disabled"] = row["is_disabled"]
                info["is_custom"] = True
                if row["allowed_roles"]:
                    info["allowed_roles"] = [int(rid) for rid in row["allowed_roles"].split(",") if rid.strip().isdigit()]
                if row["allowed_users"]:
                    info["allowed_users"] = [int(uid) for uid in row["allowed_users"].split(",") if uid.strip().isdigit()]
    except Exception:
        pass
    return info


def check_member_command_access(member: discord.Member, command_name: str) -> tuple[bool, str]:
    """
    Kiểm tra xem member có quyền sử dụng lệnh command_name không.
    Trả về (allowed: bool, reason: str).
    """
    if not member or not getattr(member, "guild", None):
        return True, ""

    user_lvl = get_user_perm_level(member)
    # Bot Developer & Server Owner luôn có quyền bypass
    if user_lvl >= 4:
        return True, ""

    clean_cmd_name = command_name.lower().lstrip(".>")
    perm_info = get_command_perm_info(member.guild.id, clean_cmd_name)

    # 1. Kiểm tra lệnh có bị Admin tắt trong server không
    if perm_info["is_disabled"]:
        return False, f"⚠️ Lệnh `.{clean_cmd_name}` hiện đang bị **tắt** trên máy chủ này bởi Quản trị viên."

    # 2. Kiểm tra nếu user được cấp quyền riêng theo ID
    if member.id in perm_info["allowed_users"]:
        return True, ""

    # 3. Kiểm tra nếu role của user nằm trong allowed_roles
    member_role_ids = {r.id for r in member.roles}
    if any(rid in member_role_ids for rid in perm_info["allowed_roles"]):
        return True, ""

    # 4. Kiểm tra theo cấp độ (min_level)
    req_level = perm_info["min_level"]
    if user_lvl >= req_level:
        return True, ""

    req_name = LEVEL_NAMES.get(req_level, f"Level {req_level}")
    user_name = LEVEL_NAMES.get(user_lvl, f"Level {user_lvl}")
    return False, (
        f"⛔ Bạn không đủ quyền để sử dụng lệnh `.{clean_cmd_name}`!\n"
        f"┃ ➡️ **Cấp độ yêu cầu:** `{req_name}` (Level {req_level})\n"
        f"┃ ➡️ **Cấp độ của bạn:** `{user_name}` (Level {user_lvl})\n"
        f"💡 *Admin có thể dùng `.setadmin @Role` hoặc `.setcmdperm {clean_cmd_name} 0` để mở quyền.*"
    )



# =============================================================================
# IV. CÁC MODAL & PERSISTENT VIEWS (GIAO DIỆN NÚT BẤM CHUẨN STORE)
# =============================================================================

# --- 1. HỆ THỐNG DÁN TOKEN / COOKIE BẢO MẬT (>paste / >taoban) ---
class SecretPasteModal(ui.Modal, title="Gửi Dữ Liệu Bảo Mật"):
    item_title = ui.TextInput(
        label="Tiêu đề / Loại dịch vụ",
        placeholder="VD: Cookie Netflix / Token Discord / Link...",
        required=True,
        max_length=100,
    )
    secret_data = ui.TextInput(
        label="Nội dung bí mật (Token / Cookie / Link)",
        style=discord.TextStyle.paragraph,
        placeholder="Dán nội dung cần bảo mật vào đây...",
        required=True,
        max_length=3500,
    )
    note = ui.TextInput(
        label="Ghi chú (Không bắt buộc)",
        placeholder="VD: Không đổi mật khẩu, không chia sẻ...",
        required=False,
        default="Không chia sẻ dữ liệu cho bên thứ ba",
        max_length=200,
    )

    async def on_submit(self, interaction: discord.Interaction):
        paste_id = "SEC-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
        now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO secret_pastes (paste_id, guild_id, channel_id, author_id, title, secret_content, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paste_id,
                    interaction.guild_id,
                    interaction.channel_id,
                    interaction.user.id,
                    self.item_title.value,
                    encode_secret_b64(self.secret_data.value),
                    self.note.value,
                    now_str,
                ),
            )
            conn.commit()

        raw_val = self.secret_data.value.strip()
        preview = raw_val[:8] + "••••••••••••" if len(raw_val) > 12 else "••••••••••••"

        embed = discord.Embed(
            title=f"DỮ LIỆU BẢO MẬT • {self.item_title.value}",
            description=(
                f"**Mã:** `{paste_id}`\n"
                f"**Người gửi:** {interaction.user.mention}\n"
                f"**Xem trước:** `{preview}`\n"
                f"**Ghi chú:** {self.note.value}"
            ),
            color=COLOR_STORE,
        )
        embed.set_footer(text=f"Bấm nút bên dưới để xem & sao chép • {now_str}")

        await interaction.response.send_message(embed=embed, view=SecretPasteView())


class OpenPasteModalView(ui.View):
    """Nút bấm mở Modal nhập dữ liệu khi Admin gõ lệnh >paste hoặc >taoban."""
    def __init__(self, author_id: int = 0):
        super().__init__(timeout=None)
        self.author_id = author_id

    @ui.button(label="Nhập Dữ Liệu Bảo Mật", style=discord.ButtonStyle.secondary, custom_id="store:open_paste_modal")
    async def open_modal(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(SecretPasteModal())


class SecretPasteView(ui.View):
    """Persistent View cho nút [Xem Đầy Đủ / Copy]."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="Xem Đầy Đủ / Copy",
        style=discord.ButtonStyle.secondary,
        custom_id="store:secret_paste_view",
    )
    async def view_secret(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.message.embeds:
            return await interaction.response.send_message("Không tìm thấy dữ liệu.", ephemeral=True)

        desc = interaction.message.embeds[0].description or ""
        m = re.search(r"`(SEC-[A-Z0-9]+)`", desc)
        if not m:
            return await interaction.response.send_message("Mã dữ liệu không hợp lệ.", ephemeral=True)

        paste_id = m.group(1)
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM secret_pastes WHERE paste_id = ?", (paste_id,)
            ).fetchone()

        if not row:
            return await interaction.response.send_message("Dữ liệu không tồn tại trong hệ thống.", ephemeral=True)

        is_staff = interaction.user.guild_permissions.manage_messages or interaction.user.guild_permissions.administrator
        is_author = interaction.user.id == row["author_id"]
        is_in_ticket = (
            hasattr(interaction.channel, "name")
            and interaction.channel.name.startswith("ticket-")
            and (interaction.channel_id == row["channel_id"])
        )

        if not (is_staff or is_author or is_in_ticket):
            return await interaction.response.send_message(
                "Bạn không có quyền xem dữ liệu này.", ephemeral=True
            )

        secret_embed = discord.Embed(
            title=f"CHI TIẾT DỮ LIỆU • {row['title']}",
            description=(
                f"**Mã:** `{paste_id}`\n"
                f"```text\n{decode_secret_b64(row['secret_content'])}\n```\n"
                f"**Ghi chú:** {row['note']}"
            ),
            color=COLOR_STORE,
        )
        await interaction.response.send_message(embed=secret_embed, ephemeral=True)


# --- 1.1. HỆ THỐNG GỬI THÔNG TIN TÀI KHOẢN BẢO MẬT (TK, MK, 2FA, TOKEN, COOKIE) ---
class SendAccountModal(ui.Modal, title="Gửi Thông Tin Tài Khoản"):
    tk_input = ui.TextInput(
        label="Tài khoản (TK / Email)",
        placeholder="Nhập tài khoản hoặc email...",
        required=True,
        max_length=150,
    )
    mk_input = ui.TextInput(
        label="Mật khẩu (MK)",
        placeholder="Nhập mật khẩu...",
        required=True,
        max_length=150,
    )
    twofa_input = ui.TextInput(
        label="Mã 2FA / Backup Code (Nếu có)",
        style=discord.TextStyle.paragraph,
        placeholder="Nhập key 2FA hoặc mã dự phòng...",
        required=False,
        max_length=1500,
    )
    token_link_input = ui.TextInput(
        label="Token / Cookie / Link (Nếu có)",
        style=discord.TextStyle.paragraph,
        placeholder="Dán token, cookie hoặc link kèm theo...",
        required=False,
        max_length=2000,
    )
    note_input = ui.TextInput(
        label="Ghi chú",
        placeholder="VD: Nâng chính chủ / Không đổi mật khẩu...",
        required=False,
        default="Bảo mật thông tin",
        max_length=250,
    )

    async def on_submit(self, interaction: discord.Interaction):
        acc_id = "ACC-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
        now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
        tk_val = self.tk_input.value.strip()
        mk_val = self.mk_input.value.strip()
        twofa_val = self.twofa_input.value.strip()
        token_val = self.token_link_input.value.strip()
        note_val = self.note_input.value.strip() or "Bảo mật thông tin"

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO account_submissions (acc_id, guild_id, channel_id, user_id, account_tk, account_mk, twofa_code, token_link, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    acc_id,
                    interaction.guild_id,
                    interaction.channel_id,
                    interaction.user.id,
                    encode_secret_b64(tk_val),
                    encode_secret_b64(mk_val),
                    encode_secret_b64(twofa_val) if twofa_val else "",
                    encode_secret_b64(token_val) if token_val else "",
                    note_val,
                    now_str,
                ),
            )
            conn.commit()

        twofa_status = "Có" if twofa_val else "Không"
        token_status = "Có" if token_val else "Không"

        embed = discord.Embed(
            title="THÔNG TIN TÀI KHOẢN",
            description=(
                f"**Mã phiếu:** `{acc_id}`\n"
                f"**Người gửi:** {interaction.user.mention}\n"
                f"**Tài khoản:** `{tk_val}`\n"
                f"**Mật khẩu:** `••••••••••••`\n"
                f"**2FA / Token:** 2FA: `{twofa_status}` • Token/Link: `{token_status}`\n"
                f"**Ghi chú:** {note_val}"
            ),
            color=COLOR_STORE,
        )
        embed.set_footer(text=f"Chỉ người gửi và Staff mới xem được chi tiết • {now_str}")

        await interaction.response.send_message(embed=embed, view=AccountSubmissionView())


class SendTokenModal(ui.Modal, title="Gửi Token / Cookie / Link"):
    title_input = ui.TextInput(
        label="Dịch vụ / Tiêu đề",
        placeholder="VD: Cookie Netflix / Token Discord / Link...",
        required=True,
        max_length=120,
    )
    token_input = ui.TextInput(
        label="Nội dung Token / Cookie / Link",
        style=discord.TextStyle.paragraph,
        placeholder="Dán toàn bộ nội dung vào đây...",
        required=True,
        max_length=3500,
    )
    note_input = ui.TextInput(
        label="Ghi chú",
        placeholder="VD: Bảo hành 30 ngày, không đăng xuất...",
        required=False,
        default="Bảo mật thông tin",
        max_length=250,
    )

    async def on_submit(self, interaction: discord.Interaction):
        acc_id = "ACC-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
        now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
        title_val = self.title_input.value.strip()
        token_val = self.token_input.value.strip()
        note_val = self.note_input.value.strip() or "Bảo mật thông tin"

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO account_submissions (acc_id, guild_id, channel_id, user_id, account_tk, account_mk, twofa_code, token_link, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    acc_id,
                    interaction.guild_id,
                    interaction.channel_id,
                    interaction.user.id,
                    title_val,
                    "",
                    "",
                    encode_secret_b64(token_val),
                    note_val,
                    now_str,
                ),
            )
            conn.commit()

        raw_preview = token_val[:8] + "••••••••••••" if len(token_val) > 12 else "••••••••••••"
        embed = discord.Embed(
            title=f"THÔNG TIN TOKEN / LINK • {title_val}",
            description=(
                f"**Mã phiếu:** `{acc_id}`\n"
                f"**Người gửi:** {interaction.user.mention}\n"
                f"**Dịch vụ:** `{title_val}`\n"
                f"**Nội dung:** `{raw_preview}`\n"
                f"**Ghi chú:** {note_val}"
            ),
            color=COLOR_STORE,
        )
        embed.set_footer(text=f"Chỉ người gửi và Staff mới xem được chi tiết • {now_str}")

        await interaction.response.send_message(embed=embed, view=AccountSubmissionView())


class AccountSubmissionView(ui.View):
    """Persistent View cho nút [Xem Chi Tiết / Copy] và [Xóa]."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="Xem Chi Tiết / Copy",
        style=discord.ButtonStyle.secondary,
        custom_id="store:view_account_details",
        row=0,
    )
    async def view_account(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.message.embeds:
            return await interaction.response.send_message("Không tìm thấy dữ liệu.", ephemeral=True)

        desc = interaction.message.embeds[0].description or ""
        m = re.search(r"`(ACC-[A-Z0-9]+)`", desc)
        if not m:
            return await interaction.response.send_message("Mã dữ liệu không hợp lệ.", ephemeral=True)

        acc_id = m.group(1)
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM account_submissions WHERE acc_id = ?", (acc_id,)
            ).fetchone()

        if not row:
            return await interaction.response.send_message("Dữ liệu không tồn tại hoặc đã bị xóa.", ephemeral=True)

        is_staff = interaction.user.guild_permissions.manage_messages or interaction.user.guild_permissions.administrator
        is_author = interaction.user.id == row["user_id"]
        is_ticket_owner = (
            hasattr(interaction.channel, "topic")
            and interaction.channel.topic
            and str(interaction.user.id) in interaction.channel.topic
        )

        if not (is_staff or is_author or is_ticket_owner):
            return await interaction.response.send_message(
                "Bạn không có quyền xem thông tin tài khoản này.", ephemeral=True
            )

        lines = [
            f"**Mã phiếu:** `{acc_id}`",
            f"**Người gửi:** <@{row['user_id']}> • `{row['created_at']}`\n",
        ]

        if row["account_tk"]:
            lines.append(f"**Tài khoản (TK):**\n```text\n{decode_secret_b64(row['account_tk'])}\n```")
        if row["account_mk"]:
            lines.append(f"**Mật khẩu (MK):**\n```text\n{decode_secret_b64(row['account_mk'])}\n```")
        if row["twofa_code"]:
            lines.append(f"**2FA / Backup:**\n```text\n{decode_secret_b64(row['twofa_code'])}\n```")
        if row["token_link"]:
            lines.append(f"**Token / Cookie / Link:**\n```text\n{decode_secret_b64(row['token_link'])}\n```")
        if row["note"]:
            lines.append(f"**Ghi chú:** {row['note']}")

        secret_embed = discord.Embed(
            title=f"CHI TIẾT TÀI KHOẢN • {acc_id}",
            description="\n".join(lines),
            color=COLOR_STORE,
        )
        await interaction.response.send_message(embed=secret_embed, ephemeral=True)

    @ui.button(
        label="Xóa",
        style=discord.ButtonStyle.danger,
        custom_id="store:delete_account_details",
        row=0,
    )
    async def delete_account(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.message.embeds:
            return await interaction.response.send_message("Không tìm thấy dữ liệu.", ephemeral=True)

        desc = interaction.message.embeds[0].description or ""
        m = re.search(r"`(ACC-[A-Z0-9]+)`", desc)
        if not m:
            return await interaction.response.send_message("Mã dữ liệu không hợp lệ.", ephemeral=True)

        acc_id = m.group(1)
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM account_submissions WHERE acc_id = ?", (acc_id,)
            ).fetchone()

        if not row:
            return await interaction.response.send_message("Dữ liệu không tồn tại hoặc đã bị xóa.", ephemeral=True)

        is_staff = interaction.user.guild_permissions.manage_messages or interaction.user.guild_permissions.administrator
        is_author = interaction.user.id == row["user_id"]

        if not (is_staff or is_author):
            return await interaction.response.send_message(
                "Chỉ người gửi hoặc Staff mới có quyền xóa dữ liệu này.", ephemeral=True
            )

        with get_db() as conn:
            conn.execute("DELETE FROM account_submissions WHERE acc_id = ?", (acc_id,))
            conn.commit()

        deleted_embed = discord.Embed(
            title="ĐÃ XÓA DỮ LIỆU",
            description=f"Mã phiếu `{acc_id}` đã được xóa bởi {interaction.user.mention}.",
            color=COLOR_STORE,
        )
        await interaction.message.edit(embed=deleted_embed, view=None)
        await interaction.response.send_message("Đã xóa dữ liệu thành công.", ephemeral=True)


class AccountFormView(ui.View):
    """Persistent View cho bảng gọi Form gửi tài khoản (>formacc)."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="Gửi Tài Khoản (TK / MK / 2FA)",
        style=discord.ButtonStyle.secondary,
        custom_id="store:open_account_form",
        row=0,
    )
    async def open_acc_form(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(SendAccountModal())

    @ui.button(
        label="Gửi Token / Cookie / Link",
        style=discord.ButtonStyle.secondary,
        custom_id="store:open_token_form",
        row=0,
    )
    async def open_token_form(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(SendTokenModal())


# --- 2. HỆ THỐNG TICKET PHÂN DANH MỤC CHUẨN (MUA - CHƯA PHÂN LOẠI / HỖ TRỢ / DISCORD / OTHERS / ĐANG LÊN ĐƠN / HOÀN TẤT) ---
TICKET_CATEGORIES_SPEC = {
    "buy": {
        "col": "cat_buy_id",
        "cat_name": "Ticket Mua - Chưa Phân Loại",
        "prefix": "buy",
        "label": "🛒 Ticket Mua - Chưa Phân Loại",
        "match_keywords": ["ticket mua", "chưa phân loại", "chua phan loai", "mua hàng", "mua hang"],
    },
    "ask": {
        "col": "cat_ask_id",
        "cat_name": "Ticket Hỗ Trợ",
        "prefix": "help",
        "label": "❓ Ticket Hỗ Trợ",
        "match_keywords": ["ticket hỗ trợ", "ticket ho tro", "hỗ trợ", "ho tro", "hỏi đáp", "bảo hành"],
    },
    "discord": {
        "col": "cat_discord_id",
        "cat_name": "Phân Loại - Discord",
        "prefix": "dc",
        "label": "🪽 Phân Loại - Discord",
        "match_keywords": ["phân loại - discord", "phan loai - discord", "ticket discord"],
    },
    "others": {
        "col": "cat_others_id",
        "cat_name": "Phân Loại - Others",
        "prefix": "other",
        "label": "📦 Phân Loại - Others",
        "match_keywords": ["phân loại - others", "phan loai - others", "ticket others"],
    },
    "order": {
        "col": "cat_order_id",
        "cat_name": "📦 Đang Lên Đơn",
        "prefix": "bill",
        "label": "⏳ Đang Lên Đơn",
        "match_keywords": ["đang lên đơn", "dang len don", "lên đơn", "len don"],
    },
    "done": {
        "col": "cat_done_id",
        "cat_name": "✅ Đơn Hoàn Tất",
        "prefix": "done",
        "label": "✅ Đơn Hoàn Tất / Chờ Đóng",
        "match_keywords": ["đơn hoàn tất", "don hoan tat", "hoàn tất", "khu done", "chờ đóng"],
    },
}


DEFAULT_TICKET_ACCESS_CONFIG: Dict[str, Any] = {
    "allowed_role_ids": [],
    "allowed_user_ids": [],
    "ping_role_ids": [],
    "include_staff_admin_roles": True,
    "include_admin_perm": True,
    "include_manage_messages": False,
    "customer_can_attach": True,
    "customer_can_rename": False,
    "max_open_per_user": 0,
}


def _clean_id_list(raw: Any, limit: int = 40) -> List[int]:
    if isinstance(raw, str):
        tokens = re.findall(r"\d{15,25}", raw)
    elif isinstance(raw, (list, tuple, set)):
        tokens = []
        for item in raw:
            tokens.extend(re.findall(r"\d{15,25}", str(item)))
    else:
        tokens = []
    out: List[int] = []
    for tok in tokens:
        val = int(tok)
        if val > 0 and val not in out:
            out.append(val)
            if len(out) >= limit:
                break
    return out


def load_ticket_access_config(guild_id: int) -> Dict[str, Any]:
    """Đọc cấu hình phân quyền ai được xem / truy cập Ticket cho từng server (SQLite guild_ui_configs)."""
    cfg = dict(DEFAULT_TICKET_ACCESS_CONFIG)
    cfg["allowed_role_ids"] = []
    cfg["allowed_user_ids"] = []
    cfg["ping_role_ids"] = []
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT payload_json FROM guild_ui_configs WHERE guild_id = ? AND config_key = 'ticket_access'",
                (int(guild_id),),
            ).fetchone()
            if row and row["payload_json"]:
                data = json.loads(row["payload_json"])
                if isinstance(data, dict):
                    cfg["allowed_role_ids"] = _clean_id_list(data.get("allowed_role_ids"))
                    cfg["allowed_user_ids"] = _clean_id_list(data.get("allowed_user_ids"))
                    cfg["ping_role_ids"] = _clean_id_list(data.get("ping_role_ids"))
                    cfg["include_staff_admin_roles"] = bool(data.get("include_staff_admin_roles", True))
                    cfg["include_admin_perm"] = bool(data.get("include_admin_perm", True))
                    cfg["include_manage_messages"] = bool(data.get("include_manage_messages", False))
                    cfg["customer_can_attach"] = bool(data.get("customer_can_attach", True))
                    cfg["customer_can_rename"] = bool(data.get("customer_can_rename", False))
                    try:
                        cfg["max_open_per_user"] = max(0, min(10, int(data.get("max_open_per_user") or 0)))
                    except Exception:
                        cfg["max_open_per_user"] = 0
    except Exception:
        pass
    return cfg


def save_ticket_access_config(guild_id: int, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Lưu cấu hình phân quyền xem Ticket cho từng server vào SQLite guild_ui_configs."""
    cur = load_ticket_access_config(guild_id)
    if isinstance(raw, dict):
        if "allowed_role_ids" in raw:
            cur["allowed_role_ids"] = _clean_id_list(raw.get("allowed_role_ids"))
        if "allowed_user_ids" in raw:
            cur["allowed_user_ids"] = _clean_id_list(raw.get("allowed_user_ids"))
        if "ping_role_ids" in raw:
            cur["ping_role_ids"] = _clean_id_list(raw.get("ping_role_ids"))
        for bkey in (
            "include_staff_admin_roles",
            "include_admin_perm",
            "include_manage_messages",
            "customer_can_attach",
            "customer_can_rename",
        ):
            if bkey in raw:
                cur[bkey] = bool(raw[bkey])
        if "max_open_per_user" in raw:
            try:
                cur["max_open_per_user"] = max(0, min(10, int(raw.get("max_open_per_user") or 0)))
            except Exception:
                cur["max_open_per_user"] = 0

    now = int(time.time())
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS guild_ui_configs (
                guild_id INTEGER NOT NULL,
                config_key TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, config_key)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO guild_ui_configs (guild_id, config_key, payload_json, updated_at)
            VALUES (?, 'ticket_access', ?, ?)
            ON CONFLICT(guild_id, config_key) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (int(guild_id), json.dumps(cur, ensure_ascii=False), now),
        )
        conn.commit()
    return cur


def build_ticket_channel_overwrites(
    guild: discord.Guild,
    opener: Optional[discord.abc.User] = None,
    ticket_type: str = "buy",
) -> Dict[Any, discord.PermissionOverwrite]:
    """
    Xây dựng bộ PermissionOverwrite chuẩn cho kênh / danh mục Ticket theo cấu hình server:
    - Chặn @everyone xem kênh (view_channel=False)
    - Luôn cấp quyền cho Bot và Khách mở Ticket (opener)
    - Cấp quyền xem/nhắn cho các Role & User được cấu hình trong `ticket_access` + Staff/Admin Role
    - Nếu server chưa chọn Role nào & chưa cài Staff/Admin Role, tự động fallback bao gồm Role có Manage Messages để tránh khóa Staff.
    """
    cfg = load_ticket_access_config(guild.id)
    settings = get_guild_settings(guild.id)

    staff_overwrite = discord.PermissionOverwrite(
        view_channel=True,
        send_messages=True,
        read_message_history=True,
        attach_files=True,
        embed_links=True,
        manage_messages=True,
    )
    overwrites: Dict[Any, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
            manage_channels=True,
            manage_messages=True,
        ),
    }

    if opener is not None:
        can_attach = bool(cfg.get("customer_can_attach", True))
        overwrites[opener] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=can_attach,
            embed_links=can_attach,
        )

    explicit_role_ids: set[int] = set(cfg.get("allowed_role_ids") or [])
    if cfg.get("include_staff_admin_roles", True):
        for r_col in ("admin_role_id", "staff_role_id"):
            rid = int(settings.get(r_col) or 0)
            if rid > 0:
                explicit_role_ids.add(rid)

    added_any_role = False
    for rid in explicit_role_ids:
        role_obj = guild.get_role(rid)
        if role_obj is not None and not role_obj.is_default():
            overwrites[role_obj] = staff_overwrite
            added_any_role = True

    for uid in (cfg.get("allowed_user_ids") or []):
        mem_obj = guild.get_member(uid)
        if mem_obj is not None:
            overwrites[mem_obj] = staff_overwrite

    include_admin_perm = bool(cfg.get("include_admin_perm", True))
    include_manage_msgs = bool(cfg.get("include_manage_messages", False))
    # Fallback an toàn nếu server hoàn toàn chưa cài role nào cả
    if not added_any_role and not cfg.get("allowed_user_ids"):
        include_manage_msgs = True

    for role in guild.roles:
        if role.is_default() or role in overwrites:
            continue
        if (include_admin_perm and role.permissions.administrator) or (
            include_manage_msgs and role.permissions.manage_messages
        ):
            overwrites[role] = staff_overwrite

    return overwrites


async def sync_ticket_categories_permissions(guild: discord.Guild) -> Dict[str, Any]:
    """Đồng bộ quyền xem (overwrites) lên toàn bộ các Danh mục Ticket đang tồn tại trong server."""
    settings = get_guild_settings(guild.id)
    cat_overwrites = build_ticket_channel_overwrites(guild, opener=None)
    updated: List[str] = []
    failed: List[str] = []
    seen_ids: set[int] = set()
    for spec in TICKET_CATEGORIES_SPEC.values():
        cid = int(settings.get(spec["col"]) or 0)
        cat_obj = guild.get_channel(cid) if cid else None
        if not isinstance(cat_obj, discord.CategoryChannel):
            for c in guild.categories:
                c_low = c.name.lower()
                if c_low == spec["cat_name"].lower() or any(kw in c_low for kw in spec["match_keywords"]):
                    cat_obj = c
                    break
        if isinstance(cat_obj, discord.CategoryChannel) and cat_obj.id not in seen_ids:
            seen_ids.add(cat_obj.id)
            try:
                await cat_obj.edit(
                    overwrites=cat_overwrites,
                    reason="Đồng bộ phân quyền ai được xem Ticket",
                )
                updated.append(cat_obj.name)
            except Exception as e:
                failed.append(f"{cat_obj.name}: {e}")
    return {"updated": updated, "failed": failed}


def count_user_open_tickets(guild: discord.Guild, user_id: int) -> List[discord.TextChannel]:
    """Liệt kê các kênh Ticket đang mở của 1 khách hàng trong server (dựa trên danh mục Ticket & topic kênh)."""
    settings = get_guild_settings(guild.id)
    ticket_cat_ids = {
        int(settings.get(spec["col"]) or 0)
        for spec in TICKET_CATEGORIES_SPEC.values()
        if int(settings.get(spec["col"]) or 0) > 0
    }
    uid_token = f"({int(user_id)})"
    found: List[discord.TextChannel] = []
    for ch in guild.text_channels:
        in_ticket_cat = (ch.category_id in ticket_cat_ids) if ticket_cat_ids else False
        topic = ch.topic or ""
        if uid_token in topic and (in_ticket_cat or "TICKET" in topic.upper()):
            found.append(ch)
    return found


async def get_or_create_ticket_category(
    guild: discord.Guild, ticket_type: str = "buy"
) -> Optional[discord.CategoryChannel]:
    """
    Tìm hoặc tự động khởi tạo Danh mục Discord (CategoryChannel) tương ứng:
    - 'buy'   -> 🛒 TICKET MUA HÀNG
    - 'ask'   -> ❓ TICKET HỎI ĐÁP - BH
    - 'order' -> 📦 ĐANG LÊN ĐƠN
    - 'done'  -> ✅ ĐƠN HOÀN TẤT
    """
    if not guild:
        return None
    spec = TICKET_CATEGORIES_SPEC.get(ticket_type, TICKET_CATEGORIES_SPEC["buy"])
    col_name = spec["col"]
    cat_name = spec["cat_name"]

    settings = get_guild_settings(guild.id)
    saved_cat_id = settings.get(col_name, 0)
    if saved_cat_id:
        cat_obj = guild.get_channel(int(saved_cat_id))
        if isinstance(cat_obj, discord.CategoryChannel):
            return cat_obj

    # Tìm danh mục có tên tương ứng nếu đã tạo sẵn trên server
    for cat in guild.categories:
        c_low = cat.name.lower()
        if c_low == cat_name.lower() or any(kw in c_low for kw in spec["match_keywords"]):
            with get_db() as conn:
                conn.execute(f"UPDATE store_settings SET {col_name} = ? WHERE guild_id = ?", (cat.id, guild.id))
                conn.commit()
            return cat

    # Tự động tạo Category mới nếu chưa có (áp dụng phân quyền từ ticket_access)
    try:
        overwrites = build_ticket_channel_overwrites(guild, opener=None, ticket_type=ticket_type)
        new_cat = await guild.create_category(
            name=cat_name,
            overwrites=overwrites,
            reason=f"Tự động tạo danh mục Ticket ({cat_name})",
        )
        with get_db() as conn:
            conn.execute(f"UPDATE store_settings SET {col_name} = ? WHERE guild_id = ?", (new_cat.id, guild.id))
            conn.commit()
        return new_cat
    except Exception as e:
        print(f"⚠️ Không thể tạo danh mục Ticket {cat_name}: {e}")
        return None


async def move_ticket_to_category(
    guild: discord.Guild,
    channel: discord.TextChannel,
    ticket_type: str,
    actor: Optional[discord.abc.User] = None,
) -> Tuple[bool, str]:
    """
    Chuyển kênh Ticket sang Danh mục khác (Mua Hàng / Hỏi Đáp / Đang Lên Đơn / Đơn Hoàn Tất)
    và cập nhật tiền tố tên kênh tương ứng.
    """
    spec = TICKET_CATEGORIES_SPEC.get(ticket_type)
    if not spec or not guild or not isinstance(channel, discord.TextChannel):
        return False, "Danh mục không hợp lệ."

    target_cat = await get_or_create_ticket_category(guild, ticket_type)
    if not target_cat:
        return False, "Bot thiếu quyền `Manage Channels` để tạo/chuyển danh mục."

    # Giữ phần thân tên kênh, thay tiền tố danh mục
    old_name = channel.name
    body_part = re.sub(
        r"^(?:✅-|🛒-|❓-|📦-|mua-|buy-|hoi-|help-|dc-|other-|bill-|don-|xong-|done-|ticket-)+",
        "",
        old_name,
        flags=re.I,
    ).strip("-")
    if not body_part:
        body_part = old_name
    new_prefix = spec["prefix"]
    new_name = f"{new_prefix}-{body_part}"[:95]

    try:
        edit_kwargs = {"category": target_cat}
        if new_name != old_name:
            edit_kwargs["name"] = new_name
        await channel.edit(
            **edit_kwargs,
            reason=f"Chuyển danh mục Ticket sang {spec['cat_name']}" + (f" bởi {actor}" if actor else ""),
        )
        return True, target_cat.name
    except discord.HTTPException as e:
        # Nếu bị rate-limit đổi tên kênh (2 lần / 10 phút), vẫn chuyển category ngay lập tức!
        try:
            await channel.edit(category=target_cat)
            return True, target_cat.name
        except Exception as inner_e:
            return False, str(inner_e)
    except Exception as e:
        return False, str(e)


class TicketCreateModal(ui.Modal, title="🛒 Mở Ticket Mua Hàng / Thuê Acc"):
    category_input = ui.TextInput(
        label="Mặt hàng / Dịch vụ cần mua",
        placeholder="VD: Gemini Advanced / Claude Pro / Netflix 4K / Nitro...",
        required=True,
        max_length=100,
    )
    duration_input = ui.TextInput(
        label="Thời hạn / Số lượng",
        placeholder="VD: 1 Tháng / 3 Tháng / Vĩnh viễn...",
        required=True,
        max_length=80,
    )
    note_input = ui.TextInput(
        label="Ghi chú thêm (Nâng chính chủ / Cấp sẵn...)",
        placeholder="VD: Nâng chính chủ qua mail cá nhân...",
        required=False,
        default="Mua hàng / Thuê tài khoản bảo hành 1 đổi 1",
        max_length=200,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await create_store_ticket_channel(
            interaction=interaction,
            category_name=self.category_input.value,
            duration_name=self.duration_input.value,
            extra_note=self.note_input.value,
            ticket_type="buy",
        )


class AskTicketModal(ui.Modal, title="❓ Mở Ticket Hỏi Đáp / Bảo Hành"):
    topic_input = ui.TextInput(
        label="Vấn đề cần hỏi / Sản phẩm cần bảo hành",
        placeholder="VD: Hỏi tư vấn gói AI / Bảo hành tài khoản Netflix...",
        required=True,
        max_length=100,
    )
    detail_input = ui.TextInput(
        label="Chi tiết câu hỏi hoặc mã đơn hàng",
        style=discord.TextStyle.paragraph,
        placeholder="VD: Mình muốn hỏi kỹ hơn về chính sách bảo hành / Đơn #0012 bị lỗi...",
        required=True,
        max_length=300,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await create_store_ticket_channel(
            interaction=interaction,
            category_name=self.topic_input.value,
            duration_name="Tư vấn / Bảo hành",
            extra_note=self.detail_input.value,
            ticket_type="ask",
        )


async def create_store_ticket_channel(
    interaction: discord.Interaction,
    category_name: str,
    duration_name: str,
    extra_note: str = "Hỗ trợ trực tiếp 1-1",
    ticket_type: str = "buy",
):
    """Hàm tạo kênh Ticket riêng tư tự động phân vào đúng Danh mục (Mua Hàng / Hỏi Đáp / Đang Lên Đơn)."""
    guild = interaction.guild
    user = interaction.user

    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)

    spec = TICKET_CATEGORIES_SPEC.get(ticket_type, TICKET_CATEGORIES_SPEC["buy"])
    access_cfg = load_ticket_access_config(guild.id)
    max_open = int(access_cfg.get("max_open_per_user") or 0)
    if max_open > 0 and not _is_ticket_staff(user):
        open_chs = count_user_open_tickets(guild, user.id)
        if len(open_chs) >= max_open:
            ch_list = ", ".join(c.mention for c in open_chs[:5])
            return await interaction.followup.send(
                f"⚠️ Bạn đang có **{len(open_chs)}/{max_open}** Ticket đang mở ({ch_list}). Vui lòng tiếp tục trong kênh cũ hoặc đợi đóng trước khi mở Ticket mới!",
                ephemeral=True,
            )

    target_category = await get_or_create_ticket_category(guild, ticket_type)

    # Phân quyền kênh kín theo cấu hình `ticket_access` của từng server
    overwrites = build_ticket_channel_overwrites(guild, opener=user, ticket_type=ticket_type)

    clean_username = re.sub(r"[^a-z0-9]", "", user.name.lower())[:10] or "khach"
    ticket_num = random.randint(1000, 9999)
    prefix = spec["prefix"]
    channel_name = f"{prefix}-{clean_username}-{ticket_num}"

    ticket_channel = await guild.create_text_channel(
        name=channel_name,
        category=target_category,
        overwrites=overwrites,
        topic=f"[{spec['cat_name']}] Ticket của {user.display_name} ({user.id}) | Mã: TICKET{ticket_num}",
    )

    register_pending_payment(
        code=f"TICKET{ticket_num}",
        guild_id=guild.id,
        channel_id=ticket_channel.id,
        user_id=user.id,
        amount=0,
        note=f"Ticket {category_name}",
    )

    try:
        from cogs.security_ticket_secret import record_ticket_opened
        await record_ticket_opened(guild, ticket_channel, user, f"[{spec['label']}] {category_name}", duration_name)
    except Exception:
        pass

    ping_txt, embed = build_ticket_welcome_embed(
        guild=guild,
        user=user,
        ticket_num=ticket_num,
        spec=spec,
        category_name=category_name,
        duration_name=duration_name,
        extra_note=extra_note,
    )

    await ticket_channel.send(
        content=ping_txt,
        embed=embed,
        view=TicketControlView(guild=guild),
    )

    cat_info = f" (Danh mục: **{target_category.name}**)" if target_category else ""
    await interaction.followup.send(
        f"✅ Đã tạo phòng Ticket của bạn tại: {ticket_channel.mention}{cat_info}", ephemeral=True
    )


class RenameTicketModal(ui.Modal, title="✏️ Đổi Tên Kênh Ticket"):
    new_name = ui.TextInput(
        label="Tên phòng mới",
        placeholder="VD: mua-nitro, don-acc-mc, xong-khach...",
        required=True,
        max_length=50,
    )

    async def on_submit(self, interaction: discord.Interaction):
        is_staff = _is_ticket_staff(interaction.user)
        is_author = str(interaction.user.id) in (interaction.channel.topic or "")
        allow_cust_rename = bool(load_ticket_access_config(interaction.guild_id).get("customer_can_rename", False))
        if not (is_staff or (is_author and allow_cust_rename)):
            return await interaction.response.send_message(
                "❌ Chỉ Nhân viên / Admin mới có quyền đổi tên kênh Ticket!", ephemeral=True
            )

        raw_val = self.new_name.value.strip().replace(" ", "-")
        clean = re.sub(r"[\s#@:/\\]+", "-", raw_val).strip("-")
        if not clean:
            clean = "ticket-updated"
        clean = clean[:100].lower()
        old_name = interaction.channel.name

        try:
            await interaction.channel.edit(name=clean, reason=f"Đổi tên bởi {interaction.user}")
            embed = discord.Embed(
                title="ĐỔI TÊN KÊNH TICKET",
                description=(
                    f"**Kênh cũ:** `#{old_name}`\n"
                    f"**Kênh mới:** **`#{clean}`**\n"
                    f"**Thực hiện bởi:** {interaction.user.mention}"
                ),
                color=COLOR_STORE,
                timestamp=datetime.now(VN_TZ),
            )
            await interaction.response.send_message(embed=embed)
        except discord.HTTPException as e:
            if getattr(e, "status", None) == 429:
                await interaction.response.send_message(
                    "⚠️ Discord giới hạn đổi tên kênh tối đa **2 lần trong vòng 10 phút**! Vui lòng chờ ít phút rồi thử lại nhé.",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"⚠️ Không thể đổi tên kênh lúc này: {e}",
                    ephemeral=True,
                )


class TicketCategorySelect(ui.Select):
    """Menu thả xuống trong Ticket giúp Staff phân loại Ticket (Ticket Mua / Hỗ Trợ / Phân Loại - Discord / Phân Loại - Others / Đang Lên Đơn / Hoàn Tất)."""
    def __init__(self):
        options = [
            discord.SelectOption(
                label="Ticket Mua - Chưa Phân Loại",
                value="buy",
                emoji="🛒",
                description="Đưa kênh về danh mục Ticket Mua - Chưa Phân Loại",
            ),
            discord.SelectOption(
                label="Ticket Hỗ Trợ",
                value="ask",
                emoji="❓",
                description="Đưa kênh vào danh mục Ticket Hỗ Trợ (#help-...)",
            ),
            discord.SelectOption(
                label="Phân Loại - Discord",
                value="discord",
                emoji="🪽",
                description="Phân loại đơn hàng mảng Discord (Nitro, Boost, Acc Discord...)",
            ),
            discord.SelectOption(
                label="Phân Loại - Others",
                value="others",
                emoji="📦",
                description="Phân loại đơn hàng mảng Khác (CapCut, Netflix, AI, Game...)",
            ),
            discord.SelectOption(
                label="Đang Lên Đơn",
                value="order",
                emoji="⏳",
                description="Đưa kênh vào danh mục 📦 Đang Lên Đơn",
            ),
            discord.SelectOption(
                label="Đơn Hoàn Tất / Chờ Đóng",
                value="done",
                emoji="✅",
                description="Đưa kênh vào danh mục ✅ Đơn Hoàn Tất",
            ),
        ]
        super().__init__(
            placeholder="📂 Phân loại / Chuyển danh mục Ticket...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="store:ticket_category_select",
            row=2,
        )

    async def callback(self, interaction: discord.Interaction):
        is_staff = (
            interaction.user.guild_permissions.manage_messages
            or interaction.user.guild_permissions.administrator
            or get_user_perm_level(interaction.user) >= 2
        )
        if not is_staff:
            return await interaction.response.send_message(
                "❌ Chỉ Nhân viên / Admin mới có quyền chuyển danh mục Ticket!", ephemeral=True
            )

        selected_type = self.values[0]
        await interaction.response.defer()
        ok, info = await move_ticket_to_category(
            interaction.guild, interaction.channel, selected_type, actor=interaction.user
        )
        if ok:
            spec = TICKET_CATEGORIES_SPEC[selected_type]
            embed = discord.Embed(
                description=f"📂 {interaction.user.mention} đã chuyển Ticket sang danh mục **{spec['cat_name']}**.",
                color=COLOR_STORE,
            )
            await interaction.channel.send(embed=embed)
        else:
            await interaction.followup.send(f"⚠️ Không thể chuyển danh mục: {info}", ephemeral=True)


class TicketCreateBillModal(ui.Modal, title="📦 Lên Đơn Hàng (Tạo Bill)"):
    item_input = ui.TextInput(
        label="Tên sản phẩm / Dịch vụ",
        placeholder="VD: ytbpremium / capcuck / 2butsivi...",
        required=True,
        max_length=120,
    )
    emoji_input = ui.TextInput(
        label="Emoji riêng cho đơn này (Tùy chọn)",
        placeholder="VD: :YOUTUBE: hoặc dán <a:ten:id> / 🔥 (Để trống = tự động)",
        required=False,
        max_length=80,
    )
    qty_input = ui.TextInput(
        label="Số lượng",
        placeholder="Nhập số lượng (Mặc định: 1)",
        default="1",
        required=True,
        max_length=5,
    )
    amount_input = ui.TextInput(
        label="Số tiền VNĐ (Tùy chọn để cộng doanh thu/VIP)",
        placeholder="VD: 50k, 120000 (Để trống hoặc 0 nếu không cần)",
        default="0",
        required=False,
        max_length=20,
    )

    def __init__(self, default_customer_id: int = 0):
        super().__init__()
        self.default_customer_id = default_customer_id

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        channel = interaction.channel
        if not guild or not channel:
            return

        cust_id = self.default_customer_id
        if not cust_id and channel.topic:
            m_uid = re.search(r"\((\d{15,21})\)", channel.topic)
            if m_uid:
                cust_id = int(m_uid.group(1))
        if not cust_id:
            # Tìm thành viên không phải Staff/Bot trong kênh
            for m in channel.members:
                if not m.bot and get_user_perm_level(m) < 2:
                    cust_id = m.id
                    break
        if not cust_id:
            cust_id = interaction.user.id

        customer = guild.get_member(cust_id) or interaction.user
        try:
            qty = max(1, int(self.qty_input.value.strip()))
        except ValueError:
            qty = 1

        amt = 0
        raw_amt = (self.amount_input.value or "").strip()
        if raw_amt and raw_amt != "0":
            try:
                amt = parse_smart_amount(raw_amt)
            except ValueError:
                amt = 0

        raw_item = self.item_input.value.strip() or "Dịch vụ Store"
        custom_emj = (self.emoji_input.value or "").strip()
        if custom_emj:
            _, clean_base = extract_product_emoji_and_name(guild, raw_item)
            item_name = f"{custom_emj} {clean_base}".strip()
        else:
            item_name = raw_item
        await interaction.response.defer()

        now_dt = datetime.now(VN_TZ)
        now_str = now_dt.strftime("%H:%M %d/%m/%Y")
        day_str = now_dt.strftime("%Y-%m-%d")
        month_str = now_dt.strftime("%Y-%m")

        with get_db() as conn:
            if amt > 0:
                conn.execute(
                    """
                    INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (guild.id, interaction.user.id, customer.id, amt, item_name, now_str, day_str, month_str),
                )
            conn.execute(
                """
                INSERT INTO legit_orders (guild_id, channel_id, staff_id, customer_id, amount, item_name, quantity, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (guild.id, channel.id, interaction.user.id, customer.id, amt, item_name, qty, now_str),
            )
            order_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.commit()

        bill_no = get_bill_number_for_order(guild.id, order_id)
        bill_line = format_bill_line(
            guild,
            bill_no=bill_no,
            customer_id=customer.id,
            item_name=item_name,
            quantity=qty,
            is_done=False,
        )

        target_bill_ch = resolve_order_bill_channel(guild, fallback_channel=channel)
        log_msg = await target_bill_ch.send(bill_line, allowed_mentions=discord.AllowedMentions(users=True))
        with get_db() as conn:
            conn.execute(
                "UPDATE legit_orders SET order_log_channel_id = ?, order_log_message_id = ? WHERE order_id = ?",
                (target_bill_ch.id, log_msg.id, order_id),
            )
            conn.commit()

        await move_ticket_to_category(guild, channel, "order", actor=interaction.user)
        if target_bill_ch.id != channel.id:
            await interaction.followup.send(
                f"📦 Đã lên **Bill #{bill_no}** cho {customer.mention} tại {target_bill_ch.mention} (`⏳ Đang thực hiện`).\n"
                f"💡 *Khi hoàn tất đơn, gõ `.done {bill_no}` để cập nhật `✅ Done` và gửi DM cho khách!*"
            )
        else:
            await interaction.followup.send(
                f"✅ Đã tạo **Bill #{bill_no}**! Khi hoàn tất đơn, gõ `.done {bill_no}`.",
                ephemeral=True,
            )


def _is_ticket_staff(member: discord.abc.User) -> bool:
    if isinstance(member, discord.Member):
        return (
            member.guild_permissions.manage_messages
            or member.guild_permissions.administrator
            or get_user_perm_level(member) >= 2
        )
    return False


async def _ticket_handle_create_bill(interaction: discord.Interaction):
    if not _is_ticket_staff(interaction.user):
        return await interaction.response.send_message(
            "❌ Chỉ Nhân viên / Admin mới có quyền lên đơn (Tạo Bill)!", ephemeral=True
        )
    cust_id = 0
    if interaction.channel and interaction.channel.topic:
        m_uid = re.search(r"\((\d{15,21})\)", interaction.channel.topic)
        if m_uid:
            cust_id = int(m_uid.group(1))
    await interaction.response.send_modal(TicketCreateBillModal(default_customer_id=cust_id))


async def _ticket_handle_done(interaction: discord.Interaction):
    if not _is_ticket_staff(interaction.user):
        return await interaction.response.send_message(
            "❌ Chỉ Nhân viên / Admin mới có quyền hoàn tất đơn!", ephemeral=True
        )

    row = None
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM legit_orders WHERE guild_id = ? AND channel_id = ? AND status = 'pending' ORDER BY order_id DESC LIMIT 1",
            (interaction.guild_id, interaction.channel_id),
        ).fetchone()
        if not row and interaction.channel and interaction.channel.topic:
            m_b = re.search(r"Bill\s*#?(\d+)", interaction.channel.topic, re.I)
            if m_b:
                row = resolve_order_row_by_bill_no(interaction.guild_id, int(m_b.group(1)))
                if row and row["status"] != "pending":
                    row = None
            if not row:
                m_u = re.search(r"\((\d{15,21})\)", interaction.channel.topic)
                if m_u:
                    row = conn.execute(
                        "SELECT * FROM legit_orders WHERE guild_id = ? AND customer_id = ? AND status = 'pending' ORDER BY order_id DESC LIMIT 1",
                        (interaction.guild_id, int(m_u.group(1))),
                    ).fetchone()

    if not row:
        return await interaction.response.send_message(
            "⚠️ Không tìm thấy đơn hàng đang chờ (`⏳ Đang thực hiện`) nào trong phòng Ticket này!\n"
            "💡 Nếu bạn nhớ số Bill, hãy gõ `.done <số_bill>` (VD: `.done 286`) hoặc gõ `.bills` để xem danh sách.",
            ephemeral=True,
        )

    await interaction.response.defer()
    order_id = row["order_id"]
    bill_no = get_bill_number_for_order(interaction.guild_id, order_id)
    qty = row["quantity"] if ("quantity" in row.keys() and row["quantity"]) else 1

    with get_db() as conn:
        conn.execute("UPDATE legit_orders SET status = 'done' WHERE order_id = ?", (order_id,))
        conn.commit()

    # Update dòng bill trong kênh bill
    log_ch_id = row["order_log_channel_id"] if "order_log_channel_id" in row.keys() else 0
    log_msg_id = row["order_log_message_id"] if "order_log_message_id" in row.keys() else 0
    if log_ch_id and log_msg_id:
        log_ch = interaction.guild.get_channel(log_ch_id)
        if log_ch:
            try:
                log_msg = await log_ch.fetch_message(log_msg_id)
                if log_msg:
                    done_line = format_bill_line(
                        interaction.guild,
                        bill_no=bill_no,
                        customer_id=row["customer_id"],
                        item_name=row["item_name"],
                        quantity=qty,
                        is_done=True,
                    )
                    await log_msg.edit(content=done_line, embed=None, view=None)
            except Exception:
                pass

    # KHÔNG gửi DM xin legit nữa để tránh lỗi nhân đôi đơn
    await interaction.followup.send(
        f"✅ Đã hoàn thành đơn hàng **Bill #{bill_no}** (Đã cập nhật trạng thái trong kênh quản lý bill và xác nhận hoàn tất cho <@{row['customer_id']}>).",
        allowed_mentions=discord.AllowedMentions(users=True),
    )

    if isinstance(interaction.channel, discord.TextChannel):
        await move_ticket_to_category(interaction.guild, interaction.channel, "done", actor=interaction.user)


async def _ticket_handle_rename(interaction: discord.Interaction):
    is_author = str(interaction.user.id) in (interaction.channel.topic or "")
    if not (_is_ticket_staff(interaction.user) or is_author):
        return await interaction.response.send_message(
            "❌ Bạn không có thẩm quyền đổi tên Ticket này!", ephemeral=True
        )
    await interaction.response.send_modal(RenameTicketModal())


async def _ticket_handle_send_acc(interaction: discord.Interaction):
    await interaction.response.send_modal(SendAccountModal())


async def _ticket_handle_security(interaction: discord.Interaction):
    embed = build_warranty_embed(interaction.guild)
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def _ticket_handle_close_request(interaction: discord.Interaction):
    if not _is_ticket_staff(interaction.user):
        return await interaction.response.send_message(
            "❌ Chỉ Nhân viên / Admin mới có quyền gửi yêu cầu đóng Ticket!", ephemeral=True
        )
    from cogs.security_ticket_secret import TicketCloseReasonModal
    await interaction.response.send_modal(TicketCloseReasonModal())


class TicketToolsSelect(ui.Select):
    """Menu gọn Row 1 gom toàn bộ tiện ích phụ của Ticket (Bill / Done / Đổi tên / Acc / Bảo hành / YC Đóng)."""
    def __init__(self, guild: Optional[discord.Guild] = None):
        cfg_btns = load_menus_ui_config().get("ticket_inside", {}).get("buttons", {})

        def _lbl(key: str, default: str) -> str:
            b = cfg_btns.get(key)
            if isinstance(b, dict) and str(b.get("label") or "").strip():
                return str(b["label"]).strip()[:100]
            return default

        def _emj(key: str, default: str):
            b = cfg_btns.get(key)
            if isinstance(b, dict) and str(b.get("emoji") or "").strip():
                parsed = parse_discord_emoji(str(b["emoji"]).strip(), guild)
                if parsed:
                    return parsed
            return default

        options = [
            discord.SelectOption(
                label=_lbl("create_bill", "Lên Đơn Bill"),
                value="create_bill",
                emoji=_emj("create_bill", "📦"),
                description="Staff tạo Bill mới cho đơn hàng trong Ticket",
            ),
            discord.SelectOption(
                label=_lbl("done", "Done Đơn"),
                value="done",
                emoji=_emj("done", "✅"),
                description="Staff hoàn tất Bill đang chờ & chuyển sang mục Done",
            ),
            discord.SelectOption(
                label=_lbl("rename", "Đổi Tên Kênh"),
                value="rename",
                emoji=_emj("rename", "✏️"),
                description="Đổi tên phòng Ticket hiện tại",
            ),
            discord.SelectOption(
                label=_lbl("send_acc", "Gửi Thông Tin Acc"),
                value="send_acc",
                emoji=_emj("send_acc", "📥"),
                description="Khách / Staff gửi TK, MK, 2FA, Cookie bảo mật",
            ),
            discord.SelectOption(
                label=_lbl("security", "Chính Sách & Bảo Hành"),
                value="security",
                emoji=_emj("security", "🛡️"),
                description="Xem quy định bảo mật, bảo hành 1-1 & hướng dẫn /baohanh",
            ),
            discord.SelectOption(
                label=_lbl("close_req", "Gửi Yêu Cầu Đóng"),
                value="close_req",
                emoji=_emj("close_req", "📩"),
                description="Staff gửi bảng xác nhận đóng Ticket tới khách hàng",
            ),
        ]
        super().__init__(
            placeholder="🛠️ Tiện ích Ticket (Bill / Done / Đổi tên / Acc / Bảo hành)...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="store:ticket_tools_select",
            row=1,
        )

    async def callback(self, interaction: discord.Interaction):
        action = self.values[0]
        if action == "create_bill":
            await _ticket_handle_create_bill(interaction)
        elif action == "done":
            await _ticket_handle_done(interaction)
        elif action == "rename":
            await _ticket_handle_rename(interaction)
        elif action == "send_acc":
            await _ticket_handle_send_acc(interaction)
        elif action == "security":
            await _ticket_handle_security(interaction)
        elif action == "close_req":
            await _ticket_handle_close_request(interaction)


class TicketControlView(ui.View):
    """Bảng điều khiển Ticket tinh gọn (Row 0: 3 nút lõi | Row 1: Tiện ích Ticket | Row 2: Phân loại Danh mục)."""
    def __init__(self, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        self.add_item(TicketToolsSelect(guild=guild))
        self.add_item(TicketCategorySelect())
        self._apply_button_configs(guild)

    def _apply_button_configs(self, guild: Optional[discord.Guild] = None):
        cfg = load_menus_ui_config().get("ticket_inside", {})
        btns = cfg.get("buttons", {})
        btn_defaults = {
            "claim": (self.claim_ticket, "Nhận Ticket", "✅"),
            "qr": (self.show_qr, "Thanh Toán / QR", "💳"),
            "close": (self.close_ticket, "Đóng Ticket", "🔒"),
        }
        for key, (btn_obj, def_lbl, def_emj) in btn_defaults.items():
            bcfg = btns.get(key)
            if isinstance(bcfg, dict):
                lbl = str(bcfg.get("label") or "").strip()
                btn_obj.label = (lbl or def_lbl)[:80]
                raw_em = str(bcfg.get("emoji") or "").strip()
                if raw_em:
                    parsed = parse_discord_emoji(raw_em, guild)
                    btn_obj.emoji = parsed if parsed else def_emj
                else:
                    btn_obj.emoji = def_emj

    @ui.button(
        label="Nhận Ticket",
        emoji="✅",
        style=discord.ButtonStyle.success,
        custom_id="store:ticket_claim",
        row=0,
    )
    async def claim_ticket(self, interaction: discord.Interaction, button: ui.Button):
        if not _is_ticket_staff(interaction.user):
            return await interaction.response.send_message(
                "❌ Chỉ Staff / Admin mới có quyền nhận Ticket.", ephemeral=True
            )

        if not interaction.message.embeds:
            return await interaction.response.send_message("Không tìm thấy thông tin Ticket.", ephemeral=True)

        cfg_ti = load_menus_ui_config().get("ticket_inside", {})
        re_fn = lambda s: resolve_guild_emojis_in_text(interaction.guild, str(s or ""))
        c_emj = re_fn(cfg_ti.get("status_claimed_emoji", "✅")).strip()
        c_txt = re_fn(cfg_ti.get("status_claimed_text", "Đã tiếp nhận bởi {staff}")).replace("{staff}", interaction.user.mention)

        embed = interaction.message.embeds[0]
        desc = embed.description or ""
        status_rep = f"{c_emj} {c_txt}".strip()
        if "Trạng thái:" in desc:
            new_desc = re.sub(
                r"• [^\n]*\*\*Trạng thái:\*\* .*",
                f"• {c_emj or '✅'} **Trạng thái:** {c_txt}",
                desc,
            )
        else:
            new_desc = re.sub(r"·\s*Chờ nhận", f"· {status_rep}", desc)
        embed.description = new_desc
        embed.color = MK_COLOR_SUCCESS

        self._apply_button_configs(interaction.guild)
        button.disabled = True
        button.label = f"Đã nhận: {interaction.user.display_name[:20]}"
        await interaction.response.edit_message(embed=embed, view=self)

        reply_tpl = re_fn(cfg_ti.get("claim_reply", "✅ Nhân viên {staff} đã tiếp nhận Ticket này!"))
        await interaction.channel.send(reply_tpl.replace("{staff}", interaction.user.mention))

    @ui.button(
        label="Thanh Toán / QR",
        emoji="💳",
        style=discord.ButtonStyle.primary,
        custom_id="store:ticket_qr",
        row=0,
    )
    async def show_qr(self, interaction: discord.Interaction, button: ui.Button):
        settings = get_guild_settings(interaction.guild_id)
        channel = interaction.channel

        # 1. Lấy mã Ticket chuẩn từ topic kênh
        ticket_code = None
        if channel.topic:
            m_topic = re.search(r"TICKET\s*(\d+)", channel.topic.upper())
            if m_topic:
                ticket_code = m_topic.group(1)

        # 2. Nếu không có trong topic, lấy từ tên kênh
        if not ticket_code:
            m_name = re.search(r"(\d{4})", channel.name.lower())
            if m_name:
                ticket_code = m_name.group(1)

        # 3. Tra cứu từ database pending_payments theo channel_id
        if not ticket_code:
            with get_db() as conn:
                p_row = conn.execute(
                    "SELECT code FROM pending_payments WHERE channel_id = ? ORDER BY id DESC LIMIT 1",
                    (channel.id,),
                ).fetchone()
                if p_row:
                    m_code = re.search(r"(\d+)", p_row["code"])
                    if m_code:
                        ticket_code = m_code.group(1)

        # 4. Nếu vẫn chưa có, tạo mã mới
        if not ticket_code:
            ticket_code = str(random.randint(1000, 9999))
            try:
                cur_topic = channel.topic or ""
                await channel.edit(topic=f"{cur_topic} | Mã: TICKET{ticket_code}".strip(" |"))
            except Exception:
                pass

        full_code = f"TICKET{ticket_code}"

        register_pending_payment(
            code=full_code,
            guild_id=interaction.guild_id,
            channel_id=channel.id,
            user_id=interaction.user.id,
            amount=0,
            note="Ticket Payment",
        )

        add_info = f"TICKET {ticket_code}"
        img_data, fallback_url = await fetch_qr_image_bytes(
            settings["bank_code"], settings["account_no"], settings["account_name"], 0, add_info
        )

        embed = build_quick_qr_embed(
            guild=interaction.guild,
            settings=settings,
            note=add_info,
            channel=channel,
        )
        if img_data:
            qr_file = discord.File(io.BytesIO(img_data), filename="vietqr.png")
            embed.set_image(url="attachment://vietqr.png")
            await interaction.response.send_message(embed=embed, file=qr_file, ephemeral=True)
        else:
            embed.set_image(url=fallback_url)
            await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(
        label="Đóng Ticket",
        emoji="🔒",
        style=discord.ButtonStyle.danger,
        custom_id="store:ticket_close",
        row=0,
    )
    async def close_ticket(self, interaction: discord.Interaction, button: ui.Button):
        from cogs.security_ticket_secret import execute_ticket_close_workflow, _closing_ticket_channels
        channel = interaction.channel
        if channel.id in _closing_ticket_channels:
            return await interaction.response.send_message(
                "⏳ Ticket này đang được xuất Transcript & đóng...", ephemeral=True
            )
        await interaction.response.send_message(
            "⏳ **Đang lưu HTML Transcript & đóng Ticket sau 5 giây...**"
        )
        await execute_ticket_close_workflow(
            channel=channel,
            closed_by=interaction.user,
            reason="Đóng trực tiếp qua nút Đóng Ticket",
            bot=interaction.client,
        )


class TicketLegacyActionView(ui.View):
    """Persistent compatibility view cho các Ticket cũ đang mở trước bản nâng cấp (giữ 6 custom_id nút cũ)."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="Bill", style=discord.ButtonStyle.secondary, custom_id="store:ticket_create_bill", row=0)
    async def legacy_create_bill(self, interaction: discord.Interaction, button: ui.Button):
        await _ticket_handle_create_bill(interaction)

    @ui.button(label="Done", style=discord.ButtonStyle.secondary, custom_id="store:ticket_done_btn", row=0)
    async def legacy_done(self, interaction: discord.Interaction, button: ui.Button):
        await _ticket_handle_done(interaction)

    @ui.button(label="Đổi tên", style=discord.ButtonStyle.secondary, custom_id="store:ticket_rename", row=0)
    async def legacy_rename(self, interaction: discord.Interaction, button: ui.Button):
        await _ticket_handle_rename(interaction)

    @ui.button(label="Gửi Acc", style=discord.ButtonStyle.secondary, custom_id="store:ticket_send_acc", row=1)
    async def legacy_send_acc(self, interaction: discord.Interaction, button: ui.Button):
        await _ticket_handle_send_acc(interaction)

    @ui.button(label="Bảo mật", style=discord.ButtonStyle.secondary, custom_id="store:ticket_security", row=1)
    async def legacy_security(self, interaction: discord.Interaction, button: ui.Button):
        await _ticket_handle_security(interaction)

    @ui.button(label="YC Đóng", style=discord.ButtonStyle.secondary, custom_id="store:ticket_close_request", row=1)
    async def legacy_close_req(self, interaction: discord.Interaction, button: ui.Button):
        await _ticket_handle_close_request(interaction)


_APP_EMOJI_CACHE: list = []
_CUSTOM_EMOJI_TOKEN_RE = re.compile(r"<(a?):([A-Za-z0-9_~-]{1,32}):(\d{15,25})>")
_SHORTCODE_TOKEN_RE = re.compile(r"(?<!<a)(?<!<):([A-Za-z0-9_~-]{1,32}):(?!\d+>)")


async def refresh_app_emojis_cache(target_bot: Optional[commands.Bot] = None) -> list:
    """Nạp và lưu đệm toàn bộ Application Emojis của Bot (bao gồm emoji động) để phân giải trên mọi Panel."""
    global _APP_EMOJI_CACHE
    b = target_bot or (globals().get("bot"))
    if b and hasattr(b, "fetch_application_emojis"):
        try:
            fetched = await b.fetch_application_emojis()
            if fetched is not None:
                _APP_EMOJI_CACHE = list(fetched)
                try:
                    setattr(b, "_app_emojis_cache", _APP_EMOJI_CACHE)
                except Exception:
                    pass
        except Exception:
            pass
    return _APP_EMOJI_CACHE


def _build_emoji_registry(guild: Optional[discord.Guild] = None) -> tuple[dict[int, tuple[str, bool]], dict[str, tuple[str, int, bool]]]:
    """
    Xây dựng bảng tra cứu Emoji theo ID và theo tên từ:
    1) Emoji của Server hiện tại (ưu tiên cao nhất)
    2) Emoji của tất cả Server mà Bot đang tham gia (bot.emojis)
    3) Application Emojis riêng của Bot (_APP_EMOJI_CACHE)
    Trong cùng bậc ưu tiên, LUÔN ưu tiên emoji động (animated=True) để icon Panel chuyển động mượt.
    """
    by_id: dict[int, tuple[str, bool]] = {}
    by_name: dict[str, tuple[str, int, bool]] = {}
    name_rank: dict[str, int] = {}

    def _register(pool, base_rank: int):
        for e in (pool or ()):
            if getattr(e, "available", True) is False:
                continue
            eid = getattr(e, "id", None)
            ename = str(getattr(e, "name", "") or "").strip()
            if not eid or not ename:
                continue
            eid_int = int(eid)
            is_anim = bool(getattr(e, "animated", False))
            prev_id = by_id.get(eid_int)
            if prev_id is None or (is_anim and not prev_id[1]):
                by_id[eid_int] = (ename, is_anim)
            # Điểm ưu tiên: cùng server +2, emoji động +1
            rank = base_rank + (1 if is_anim else 0)
            key = ename.lower()
            if key not in name_rank or rank > name_rank[key]:
                name_rank[key] = rank
                by_name[key] = (ename, eid_int, is_anim)

    try:
        b = globals().get("bot")
        app_cache = getattr(b, "_app_emojis_cache", None) if b else None
        _register(app_cache if app_cache else _APP_EMOJI_CACHE, 0)
        if b and getattr(b, "emojis", None):
            _register(b.emojis, 2)
    except Exception:
        pass
    if guild and getattr(guild, "emojis", None):
        _register(guild.emojis, 4)

    return by_id, by_name


def normalize_emoji_code(raw: str, guild: Optional[discord.Guild] = None) -> str:
    """Chuẩn hóa mã emoji: tự nâng <:ten:id> hoặc :ten: sang <a:ten:id> nếu đó là emoji động."""
    s = (raw or "").strip()
    if not s or s.lower() in ("none", "null"):
        return ""
    by_id, by_name = _build_emoji_registry(guild)
    m = _CUSTOM_EMOJI_TOKEN_RE.fullmatch(s)
    if m:
        eid = int(m.group(3))
        known = by_id.get(eid)
        is_anim = bool(m.group(1)) or bool(known and known[1])
        real_name = known[0] if known else m.group(2)
        return f"<{'a' if is_anim else ''}:{real_name}:{eid}>"
    m_sc = re.fullmatch(r":([A-Za-z0-9_~-]{1,32}):", s)
    if m_sc:
        hit = by_name.get(m_sc.group(1).lower())
        if hit:
            ename, eid, is_anim = hit
            return f"<{'a' if is_anim else ''}:{ename}:{eid}>"
    if s.isdigit() and 15 <= len(s) <= 25:
        known = by_id.get(int(s))
        if known:
            return f"<{'a' if known[1] else ''}:{known[0]}:{s}>"
    return s


def resolve_guild_emojis_in_text(guild: Optional[discord.Guild], text: str) -> str:
    """
    Tự động:
    1) Nâng cấp mọi `<:ten:id>` thành `<a:ten:id>` nếu emoji ID đó thực sự là emoji động (fix đứng hình trên Embed/Panel).
    2) Chuyển đổi shortcode `:ten_emoji:` sang `<a:ten:id>` / `<:ten:id>` (ưu tiên Server hiện tại & emoji động + App Emojis).
    """
    if not text:
        return ""

    by_id, by_name = _build_emoji_registry(guild)
    if not by_id and not by_name:
        return text

    def _upgrade_tag(match: re.Match) -> str:
        prefix_a, raw_name, eid_str = match.group(1), match.group(2), match.group(3)
        known = by_id.get(int(eid_str))
        if known:
            real_name, is_anim = known
            if is_anim or prefix_a:
                return f"<a:{real_name}:{eid_str}>"
            return f"<:{real_name}:{eid_str}>"
        return match.group(0)

    out = _CUSTOM_EMOJI_TOKEN_RE.sub(_upgrade_tag, text)

    def _repl_shortcode(match: re.Match) -> str:
        hit = by_name.get(match.group(1).lower())
        if not hit:
            return match.group(0)
        ename, eid, is_anim = hit
        return f"<{'a' if is_anim else ''}:{ename}:{eid}>"

    return _SHORTCODE_TOKEN_RE.sub(_repl_shortcode, out)


# Alias tương thích cho toàn bộ hàm Bill, Legit và Giveaway
replace_custom_emoji_shortcodes = resolve_guild_emojis_in_text



def get_server_custom_emojis_list(guild: Optional[discord.Guild]) -> list:
    """Lấy danh sách chuỗi Emoji của Server (ưu tiên emoji động trước) để tự động trang trí Bảng Giá."""
    if not guild or not guild.emojis:
        return ["✨", "💎", "🔥", "⚡"]
    animated = [str(e) for e in guild.emojis if e.animated and e.available]
    static = [str(e) for e in guild.emojis if not e.animated and e.available]
    combined = animated + static
    return combined if combined else ["✨", "💎", "🔥", "⚡"]


BANGGIA_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "banggia_config.json")

DEFAULT_BANGGIA_CONFIG = {
    "title": "",
    "description": "",
    "body": "",
    "bullet_emoji": "",
    "banner_url": "server",
    "footer": "",
}


def load_banggia_config() -> dict:
    """Đọc cấu hình Bảng Giá từ config/banggia_config.json (tự tạo nếu chưa có)."""
    os.makedirs(os.path.dirname(BANGGIA_CONFIG_PATH), exist_ok=True)
    if not os.path.exists(BANGGIA_CONFIG_PATH):
        try:
            with open(BANGGIA_CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_BANGGIA_CONFIG, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        return json.loads(json.dumps(DEFAULT_BANGGIA_CONFIG))
    try:
        with open(BANGGIA_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = json.loads(json.dumps(DEFAULT_BANGGIA_CONFIG))
        if isinstance(data, dict):
            merged.update(data)
        return merged
    except Exception:
        return json.loads(json.dumps(DEFAULT_BANGGIA_CONFIG))


def save_banggia_config(cfg: dict):
    """Lưu cấu hình Bảng Giá ra config/banggia_config.json."""
    os.makedirs(os.path.dirname(BANGGIA_CONFIG_PATH), exist_ok=True)
    with open(BANGGIA_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def build_banggia_embed(guild: Optional[discord.Guild]) -> discord.Embed:
    """Embed Bảng Giá lowkey tối giản, ít chữ, ưu tiên tên sản phẩm & giá."""
    settings = get_guild_settings(guild.id) if guild else {}
    file_cfg = load_banggia_config()

    cfg_bullet = file_cfg.get("bullet_emoji")
    cfg_bullet_str = str(cfg_bullet or "").strip()
    e_bullet = resolve_guild_emojis_in_text(guild, cfg_bullet_str) if cfg_bullet_str else ""

    raw_title = (settings.get("pricelist_title") or "").strip() or (file_cfg.get("title") or "").strip()
    title = resolve_guild_emojis_in_text(guild, raw_title) if raw_title else "Bảng giá"

    raw_desc = (settings.get("pricelist_desc") or "").strip() or (file_cfg.get("description") or "").strip()
    desc = resolve_guild_emojis_in_text(guild, raw_desc) if raw_desc else None

    embed = discord.Embed(
        title=title,
        description=desc,
        color=COLOR_STORE,
    )

    raw_body = (settings.get("pricelist_body") or "").strip() or (file_cfg.get("body") or "").strip()
    if raw_body:
        resolved_body = resolve_guild_emojis_in_text(guild, raw_body)
        chunks = [resolved_body[i:i + 1000] for i in range(0, len(resolved_body), 1000)]
        for idx, chunk in enumerate(chunks[:5]):
            embed.add_field(name="\u200b" if idx > 0 else "Danh mục", value=chunk, inline=False)
    else:
        try:
            from cogs.product_panel import load_products
            products = load_products()
        except Exception:
            products = []

        if products:
            cat_groups = defaultdict(list)
            for p in products:
                cat_groups[p.get("category", "Khác")].append(p)

            for cat_name, items in list(cat_groups.items())[:6]:
                resolved_cat = resolve_guild_emojis_in_text(guild, cat_name)
                lines = []
                for it in items[:8]:
                    p_emoji = (it.get("emoji") or "").strip()
                    p_name_raw = (it.get("name") or "Item").strip()
                    full_name = (
                        f"{resolve_guild_emojis_in_text(guild, p_emoji)} {resolve_guild_emojis_in_text(guild, p_name_raw)}"
                        if p_emoji else resolve_guild_emojis_in_text(guild, p_name_raw)
                    )
                    p_price = it.get("price_display") or f"{it.get('price', 0):,}đ"
                    prefix = f"{e_bullet} " if e_bullet else ""
                    lines.append(f"{prefix}{full_name} — `{p_price}`")
                embed.add_field(
                    name=resolved_cat,
                    value="\n".join(lines),
                    inline=False,
                )

    custom_banner = (settings.get("pricelist_banner") or "").strip() or (file_cfg.get("banner_url") or "").strip()
    banner_to_use = None
    if custom_banner and custom_banner.lower() != "none":
        if custom_banner.lower() == "server" and guild and guild.banner:
            banner_to_use = guild.banner.url
        elif custom_banner.startswith("http"):
            banner_to_use = custom_banner
    elif guild and guild.banner:
        banner_to_use = guild.banner.url

    if banner_to_use:
        embed.set_image(url=banner_to_use)

    custom_footer = (file_cfg.get("footer") or "").strip()
    if custom_footer:
        embed.set_footer(text=custom_footer)
    return embed


class SetupPriceListModal(ui.Modal, title="⚙️ Setup Bảng Giá & Banner Server"):
    title_input = ui.TextInput(
        label="Tiêu đề Bảng Giá (Gõ :ten_emoji: để dùng Emoji Server)",
        placeholder="VD: :crown: BẢNG GIÁ CHÍNH THỨC • GIA HOÀI STORE :crown:",
        required=False,
        max_length=120,
    )
    desc_input = ui.TextInput(
        label="Lời chào / Mô tả đầu bảng (Hỗ trợ :ten_emoji:)",
        style=discord.TextStyle.paragraph,
        placeholder="VD: :sparkles: Cam kết bảo hành 1 đổi 1 Full thời gian...",
        required=False,
        max_length=400,
    )
    body_input = ui.TextInput(
        label="Nội dung Bảng Giá (Để trống = Tự lấy từ /sanpham)",
        style=discord.TextStyle.paragraph,
        placeholder="VD:\n:fire: Nitro Basic: 45.000đ\n:gem: Netflix 4K: 65.000đ\n(Hỗ trợ mọi :emoji: của Server)",
        required=False,
        max_length=2000,
    )
    banner_input = ui.TextInput(
        label="Link ảnh/GIF Banner (Gõ 'server' = Dùng Banner Server)",
        placeholder="VD: https://i.postimg.cc/...gif hoặc gõ: server",
        required=False,
        max_length=300,
    )

    def __init__(self, current_settings: Optional[dict] = None):
        super().__init__()
        file_cfg = load_banggia_config()
        t_default = (current_settings.get("pricelist_title") if current_settings else "") or file_cfg.get("title", "")
        d_default = (current_settings.get("pricelist_desc") if current_settings else "") or file_cfg.get("description", "")
        b_default = (current_settings.get("pricelist_body") if current_settings else "") or file_cfg.get("body", "")
        ban_default = (current_settings.get("pricelist_banner") if current_settings else "") or file_cfg.get("banner_url", "")

        self.title_input.default = t_default
        self.desc_input.default = d_default
        self.body_input.default = b_default
        self.banner_input.default = ban_default

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            return
        new_title = self.title_input.value.strip()
        new_desc = self.desc_input.value.strip()
        new_body = self.body_input.value.strip()
        new_banner = self.banner_input.value.strip().strip("<>\"'")

        with get_db() as conn:
            conn.execute(
                """
                UPDATE store_settings
                SET pricelist_title = ?, pricelist_desc = ?, pricelist_body = ?, pricelist_banner = ?
                WHERE guild_id = ?
                """,
                (new_title, new_desc, new_body, new_banner, guild.id),
            )
            conn.commit()

        # Đồng bộ sang file config/banggia_config.json
        try:
            cfg = load_banggia_config()
            cfg["title"] = new_title
            cfg["description"] = new_desc
            cfg["body"] = new_body
            cfg["banner_url"] = new_banner
            save_banggia_config(cfg)
        except Exception:
            pass

        # Đồng bộ luôn banner sang config/panel_config.json nếu là link http
        if new_banner.startswith("http"):
            try:
                from cogs.product_panel import load_panel_config, save_panel_config
                cfg = load_panel_config()
                cfg["banner_url"] = new_banner
                save_panel_config(cfg)
            except Exception:
                pass

        new_embed = build_banggia_embed(guild)
        try:
            await interaction.response.send_message(
                "✅ Đã lưu cấu hình **Bảng Giá & Banner** thành công! Xem trước bên dưới:",
                embed=new_embed,
                view=AdminPriceListSetupView(),
                ephemeral=True,
            )
        except Exception:
            try:
                await interaction.followup.send(
                    "✅ Đã lưu cấu hình **Bảng Giá & Banner** thành công!",
                    embed=new_embed,
                    ephemeral=True,
                )
            except Exception:
                pass


def parse_discord_emoji(raw: str, guild: Optional[discord.Guild] = None):
    """Phân giải chuỗi emoji (custom server / App Emoji / unicode) thành discord.PartialEmoji chuẩn (giữ nguyên animated=True)."""
    raw = (raw or "").strip()
    if not raw or raw.lower() in ("none", "null"):
        return None
    by_id, by_name = _build_emoji_registry(guild)
    m = _CUSTOM_EMOJI_TOKEN_RE.fullmatch(raw)
    if m:
        eid = int(m.group(3))
        known = by_id.get(eid)
        is_anim = bool(m.group(1)) or bool(known and known[1])
        real_name = known[0] if known else m.group(2)
        return discord.PartialEmoji(name=real_name, id=eid, animated=is_anim)
    m_sc = re.fullmatch(r":([A-Za-z0-9_~-]{1,32}):", raw)
    if m_sc:
        hit = by_name.get(m_sc.group(1).lower())
        if hit:
            ename, eid, is_anim = hit
            return discord.PartialEmoji(name=ename, id=eid, animated=is_anim)
        return None
    if raw.isdigit() and 15 <= len(raw) <= 25:
        known = by_id.get(int(raw))
        if known:
            return discord.PartialEmoji(name=known[0], id=int(raw), animated=known[1])
        return None
    if any(ord(c) > 127 for c in raw):
        return raw[:8]
    return None


def load_ticket_panel_config() -> dict:
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "ticket_panel_config.json")
    default = {
        "title": mk_ornamental_title("TRUNG TÂM HỖ TRỢ & GIAO DỊCH"),
        "description": (
            f"{mk_fmt_callout('Chào mừng quý khách đến với gian hàng!', 'Chọn đúng nút bên dưới để mở phòng hỗ trợ riêng tư 1-1.')}\n\n"
            "• 🛒 **Mua Hàng:** Đặt mua dịch vụ, tài khoản bản quyền, Nitro / AI / Media.\n"
            "• ❓ **Hỗ Trợ / Bảo Hành:** Tư vấn gói dịch vụ, báo lỗi & bảo hành 1 đổi 1 (`/baohanh`).\n"
            "• 🔒 **An toàn 100%:** Tự động lưu HTML Transcript bảo vệ quyền lợi khách hàng."
        ),
        "color": "#2B2D31",
        "banner_url": "",
        "footer": "Uy Tín Tạo Nên Thương Hiệu • Hỗ Trợ 24/7",
        "buttons": {
            "buy": {"label": "Mua Hàng", "emoji": "🛒", "style": "success"},
            "ask": {"label": "Hỗ Trợ / Bảo Hành", "emoji": "❓", "style": "primary"},
            "qr": {"label": "VietQR", "emoji": "💳", "style": "secondary"},
        },
        "extra_buttons": [],
    }
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                default.update(data)
        except Exception:
            pass
    return default


def save_ticket_panel_config(cfg: dict):
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "ticket_panel_config.json")
    os.makedirs(os.path.dirname(cfg_file), exist_ok=True)
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def _render_safe_template(template: str, variables: Dict[str, Any]) -> str:
    """Thay thế biến {key} an toàn trong template tự do (không lỗi KeyError nếu user gõ ngoặc nhọn tùy ý)."""
    if not template:
        return ""
    def _rep(m):
        key = m.group(1)
        if key in variables:
            val = variables[key]
            return "" if val is None else str(val)
        return m.group(0)
    return re.sub(r"\{([a-zA-Z0-9_]+)\}", _rep, str(template))


def load_legit_config() -> dict:
    """Đọc cấu hình Biểu Mẫu & Embed Legit (Basic Lowkey + Template tự do) từ config/legit_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "legit_config.json")
    default = {
        "button_label": "Gửi Legit",
        "button_emoji": "",
        "button_style": "secondary",
        "embed_title_emoji": "",
        "embed_title": "Legit",
        "embed_color": "#1E1F22",
        "request_template": "{customer} → {staff} · {product} · {stars}",
        "request_footer": "#{bill_no} · [OID:{order_id}]",
        "star_emoji": "★",
        "modal_title": "Đánh giá (Legit)",
        "star_default": "5",
        "placeholder_note": "Nhận xét ngắn...",
        "review_title_emoji": "",
        "review_title": "",
        "review_template": "{customer} · {product}\n{stars} ({star_count}/5)\n> {comment}",
        "review_footer": "Legit #{legit_no}",
        "review_color": "#1E1F22",
        "review_banner_url": "",
        "sync_footer_tag": True,
    }
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    default.update(data)
        except Exception as e:
            print(f"⚠️ [Legit] Lỗi đọc config legit_config.json: {e}")
    return default


def save_legit_config(cfg: dict) -> dict:
    """Lưu cấu hình Biểu Mẫu & Embed Legit vào config/legit_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "legit_config.json")
    os.makedirs(os.path.dirname(cfg_file), exist_ok=True)
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def load_bill_config() -> dict:
    """Đọc cấu hình hiển thị Bill (Basic Lowkey + Template tự do) & Custom Emoji Sản Phẩm từ config/bill_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "bill_config.json")
    default = {
        "prefix": "·",
        "bill_label": "#",
        "of_label": "·",
        "product_label": "",
        "qty_label": "×",
        "pending_emoji": "○",
        "pending_text": "Đang làm",
        "done_emoji": "●",
        "done_text": "Done",
        "line_template": "{prefix} Bill `{bill_no}` · {customer} · {product} ×`{qty}` · {status}",
        "product_wrap": "code",
        "emoji_position": "before",
        "default_product_emoji": "",
        "product_emojis": [
            {"keywords": "ytb, youtube", "emoji": "🎬"},
            {"keywords": "spotify, spoti", "emoji": "🎵"},
            {"keywords": "netflix, nfx", "emoji": "🍿"},
            {"keywords": "capcut, capcuck, edit", "emoji": "✂️"},
            {"keywords": "discord, dixcot, nitro, boost", "emoji": "🪽"},
            {"keywords": "mc, minecraft, avt mc", "emoji": "🗿"},
            {"keywords": "gemini, gpt, claude, ai, cursor", "emoji": "✨"},
        ],
    }
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    default.update(data)
        except Exception as e:
            print(f"⚠️ [Bill] Lỗi đọc config bill_config.json: {e}")
    return default


def save_bill_config(cfg: dict) -> dict:
    """Lưu cấu hình hiển thị Bill & Custom Emoji Sản Phẩm vào config/bill_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "bill_config.json")
    os.makedirs(os.path.dirname(cfg_file), exist_ok=True)
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def load_qr_ui_config() -> dict:
    """Đọc cấu hình Embed & Emoji cho VietQR Thanh Toán từ config/qr_ui_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "qr_ui_config.json")
    default = {
        "qr_minutes": 10,
        "qr_title_emoji": "💎",
        "qr_title": "QUÉT MÃ VIETQR THANH TOÁN (HẠN {minutes} PHÚT)",
        "qr_color": "#00FFFF",
        "qr_bullet": "┃ ➡️",
        "qr_bank_label": "Ngân hàng",
        "qr_acc_label": "Số tài khoản",
        "qr_owner_label": "Chủ tài khoản",
        "qr_amount_label": "Số tiền",
        "qr_amount_emoji": "✨",
        "qr_channel_label": "Kênh nhận thông báo",
        "qr_note_emoji": "📋",
        "qr_note_title": "Nội dung chuyển khoản (Đã tích hợp mã nhận diện tự động):",
        "qr_expire_emoji": "⏳",
        "qr_expire_text": "**Thời hạn thanh toán:** `{minutes} phút` *(Sau {minutes} phút chưa chuyển khoản, mã QR sẽ tự động bị hủy và đợi Admin tạo lại mã mới)*",
        "qr_footer_emoji": "⚡",
        "qr_footer_hint": "*Quét mã bằng App Ngân hàng / MoMo để hệ thống tự động xác nhận bill ngay tại kênh này!*",
        "qr_bottom_footer": "Yêu cầu bởi {user} • Mã giao dịch: {code} • Hạn {minutes} phút",
        "quick_title_emoji": "💳",
        "quick_title": "THÔNG TIN CHUYỂN KHOẢN & VIETQR TỰ ĐỘNG",
        "quick_intro": "Quý khách vui lòng quét mã QR bên dưới hoặc chuyển khoản theo thông tin:",
        "quick_footer_emoji": "✨",
        "quick_footer_hint": "*Hệ thống Check Bill tự động sẽ xác nhận giao dịch ngay tại phòng {channel}!*",
        "quick_color": "#2B2D31",
        "expired_emoji": "❌",
        "expired_title": "MÃ VIETQR ĐÃ BỊ HỦY (HẾT HẠN {minutes} PHÚT)",
        "expired_note": "⚠️ Đã quá {minutes} phút chưa nhận được tiền chuyển khoản ngân hàng (Auto Check Bill).\n👉 **Mã QR này đã bị hủy để tránh nhầm lẫn. Vui lòng đợi Admin tạo lại mã QR khác!**",
        "expired_notice_emoji": "⏰ 🔔",
        "expired_notice_text": "**HẾT HẠN THANH TOÁN:** Mã VietQR `{code}` đã hết hạn sau {minutes} phút chưa bank! Mã đã bị hủy tự động. Vui lòng đợi **Admin** tạo lại mã QR mới.",
        "paid_emoji": "✅",
        "paid_title": "THANH TOÁN THÀNH CÔNG (AUTO CHECK BILL)",
        "paid_intro": "**✅ Đã nhận được {amount}! Giao dịch đã được xác nhận tự động.**",
        "paid_note": "👉 *Nhân viên hoặc hệ thống sẽ hỗ trợ bàn giao dịch vụ ngay cho bạn!*",
        "paid_color": "#2ECC71",
    }
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    default.update(data)
        except Exception as e:
            print(f"⚠️ [QR UI] Lỗi đọc config qr_ui_config.json: {e}")
    return default


def save_qr_ui_config(cfg: dict) -> dict:
    """Lưu cấu hình Embed & Emoji cho VietQR Thanh Toán vào config/qr_ui_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "qr_ui_config.json")
    os.makedirs(os.path.dirname(cfg_file), exist_ok=True)
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def build_vietqr_payment_embed(
    guild: Optional[discord.Guild],
    settings: dict,
    amount: int,
    transfer_note: str,
    channel: Any,
    requester: Any,
    channel_code: str,
    qr_minutes: int = 10,
) -> discord.Embed:
    """Embed VietQR lowkey tối giản: thông tin gọn, dễ copy 1 chạm."""
    cfg = load_qr_ui_config()
    re_fn = lambda s: resolve_guild_emojis_in_text(guild, str(s or ""))
    mins = str(qr_minutes)
    req_name = getattr(requester, "display_name", str(requester or "User"))
    ch_mention = getattr(channel, "mention", f"#{getattr(channel, 'name', 'channel')}")

    def fill(s: str) -> str:
        return (
            re_fn(s)
            .replace("{minutes}", mins)
            .replace("{amount}", format_vnd(amount))
            .replace("{code}", str(channel_code))
            .replace("{user}", str(req_name))
            .replace("{channel}", str(ch_mention))
        )

    title_emj = fill(cfg.get("qr_title_emoji", ""))
    title_txt = fill(cfg.get("qr_title", "VietQR · {minutes}p"))
    amt_emj = fill(cfg.get("qr_amount_emoji", ""))
    exp_txt = fill(cfg.get("qr_expire_text", "")).strip()
    foot_hint = fill(cfg.get("qr_footer_hint", "")).strip()

    bank_line = f"`{settings.get('bank_code', 'MB')}` · `{settings.get('account_no', '')}` · `{settings.get('account_name', '')}`"
    lines = [bank_line]
    if amount > 0:
        lines.append(f"{amt_emj} **`{format_vnd(amount)}`**".strip())
    lines.append(f"```{transfer_note}```")
    if exp_txt:
        exp_emj = fill(cfg.get("qr_expire_emoji", ""))
        lines.append(f"{exp_emj} {exp_txt}".strip())
    if foot_hint:
        foot_emj = fill(cfg.get("qr_footer_emoji", ""))
        lines.append(f"{foot_emj} {foot_hint}".strip())

    color_val = _parse_hex_color(cfg.get("qr_color", "#1E1F22"), COLOR_STORE)
    embed = discord.Embed(
        title=f"{title_emj} {title_txt}".strip()[:256],
        description="\n".join(lines)[:4096],
        color=color_val,
    )
    bottom_footer = fill(cfg.get("qr_bottom_footer", "{code} · {minutes}p"))
    bottom_footer_clean = re.sub(r"<a?:([a-zA-Z0-9_]+):\d+>", r":\1:", bottom_footer).strip()
    if bottom_footer_clean:
        embed.set_footer(text=bottom_footer_clean[:2048])
    return embed


def build_quick_qr_embed(
    guild: Optional[discord.Guild],
    settings: dict,
    note: str,
    channel: Any = None,
    amount: int = 0,
    custom_title: Optional[str] = None,
) -> discord.Embed:
    """Embed Xem STK / VietQR nhanh tối giản lowkey."""
    cfg = load_qr_ui_config()
    re_fn = lambda s: resolve_guild_emojis_in_text(guild, str(s or ""))
    ch_mention = getattr(channel, "mention", "kênh này") if channel else "kênh này"

    q_emj = re_fn(cfg.get("quick_title_emoji", ""))
    q_title = custom_title if custom_title else re_fn(cfg.get("quick_title", "VietQR"))
    q_intro = re_fn(cfg.get("quick_intro", "")).strip()
    q_f_hint = re_fn(cfg.get("quick_footer_hint", "")).replace("{channel}", str(ch_mention)).strip()

    lines = []
    if q_intro:
        lines.append(q_intro)
    lines.append(f"`{settings.get('bank_code', 'MB')}` · `{settings.get('account_no', '')}` · `{settings.get('account_name', '')}`")
    if amount > 0:
        lines.append(f"**`{format_vnd(amount)}`**")
    lines.append(f"```{note}```")
    if q_f_hint:
        q_f_emj = re_fn(cfg.get("quick_footer_emoji", ""))
        lines.append(f"{q_f_emj} {q_f_hint}".strip())

    color_val = _parse_hex_color(cfg.get("quick_color", "#1E1F22"), COLOR_STORE)
    return discord.Embed(
        title=f"{q_emj} {q_title}".strip()[:256],
        description="\n".join(lines)[:4096],
        color=color_val,
    )


def build_qr_expired_embed(guild: Optional[discord.Guild], clean_code: str, amount: int, qr_minutes: int = 10) -> tuple[discord.Embed, str]:
    """Embed & thông báo siêu gọn khi mã VietQR hết hạn."""
    cfg = load_qr_ui_config()
    re_fn = lambda s: resolve_guild_emojis_in_text(guild, str(s or ""))
    mins = str(qr_minutes)

    def fill(s: str) -> str:
        return re_fn(s).replace("{minutes}", mins).replace("{code}", str(clean_code)).replace("{amount}", format_vnd(amount))

    ex_emj = fill(cfg.get("expired_emoji", ""))
    ex_title = fill(cfg.get("expired_title", "Hết hạn · {code}"))
    ex_note = fill(cfg.get("expired_note", "Tạo lại bằng `.qr`.")).strip()

    lines = [f"`{clean_code}` · `{format_vnd(amount)}` · Hết hạn {mins}p"]
    if ex_note:
        lines.append(ex_note)

    emb = discord.Embed(
        title=f"{ex_emj} {ex_title}".strip()[:256],
        description="\n".join(lines),
        color=COLOR_DANGER,
    )
    notice_str = f"{fill(cfg.get('expired_notice_emoji', ''))} {fill(cfg.get('expired_notice_text', 'QR `{code}` hết hạn.'))}".strip()
    return emb, notice_str


def build_payment_success_embed(guild: Optional[discord.Guild], amount: int, desc: str, matched_code: str) -> discord.Embed:
    """Embed xác nhận SePay thanh toán thành công kiểu lowkey tối giản."""
    cfg = load_qr_ui_config()
    re_fn = lambda s: resolve_guild_emojis_in_text(guild, str(s or ""))

    def fill(s: str) -> str:
        return re_fn(s).replace("{amount}", format_vnd(amount)).replace("{code}", str(matched_code or "N/A"))

    p_emj = fill(cfg.get("paid_emoji", ""))
    p_title = fill(cfg.get("paid_title", "Đã nhận · {amount}"))
    p_intro = fill(cfg.get("paid_intro", "")).strip()
    p_note = fill(cfg.get("paid_note", "")).strip()

    lines = []
    if p_intro:
        lines.append(p_intro)
    lines.append(f"Mã: `{matched_code or 'N/A'}` · `{datetime.now(VN_TZ).strftime('%H:%M %d/%m')}`")
    if desc:
        lines.append(f"ND: `{desc[:140]}`")
    if p_note:
        lines.append(p_note)

    color_val = _parse_hex_color(cfg.get("paid_color", "#23A559"), COLOR_SUCCESS)
    return discord.Embed(
        title=f"{p_emj} {p_title}".strip()[:256],
        description="\n".join(lines),
        color=color_val,
    )


def load_menus_ui_config() -> dict:
    """Đọc cấu hình các Menu/Embed phụ (Phòng Ticket, Nút trong Ticket, Bảo Hành, Gian Hàng) từ config/menus_ui_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "menus_ui_config.json")
    default = {
        "ticket_inside": {
            "welcome_ping": "{user}",
            "status_waiting_emoji": "⏳",
            "status_waiting_text": "Đang chờ nhân viên tiếp nhận",
            "status_claimed_emoji": "✅",
            "status_claimed_text": "Đã tiếp nhận bởi {staff}",
            "claim_reply": "✅ Nhân viên {staff} đã tiếp nhận Ticket này và sẽ hỗ trợ bạn ngay!",
            "welcome_hint": "> *Dùng menu **Tiện ích Ticket** bên dưới để lên bill, đổi tên, gửi acc hoặc xem chính sách bảo hành (`/baohanh`).*",
            "footer": "{guild} - Uy Tín Tạo Nên Thương Hiệu",
            "color": "#2B2D31",
            "buttons": {
                "claim": {"emoji": "✅", "label": "Nhận Ticket"},
                "qr": {"emoji": "💳", "label": "Thanh Toán / QR"},
                "close": {"emoji": "🔒", "label": "Đóng Ticket"},
                "create_bill": {"emoji": "📦", "label": "Lên Đơn Bill"},
                "done": {"emoji": "✅", "label": "Done Đơn"},
                "rename": {"emoji": "✏️", "label": "Đổi Tên Kênh"},
                "send_acc": {"emoji": "📥", "label": "Gửi Thông Tin Acc"},
                "security": {"emoji": "🛡️", "label": "Chính Sách & Bảo Hành"},
                "close_req": {"emoji": "📩", "label": "Gửi Yêu Cầu Đóng"},
            },
        },
        "warranty": {
            "emoji": "🛡️",
            "title": mk_ornamental_title("CHÍNH SÁCH BẢO HÀNH & BẢO MẬT"),
            "color": "#2B2D31",
            "description": (
                f"{mk_fmt_callout('Cam kết bảo hành 1 đổi 1 minh bạch & nhanh chóng!', 'Vui lòng tuân thủ quy định sử dụng để giữ trọn quyền lợi bảo hành.')}\n\n"
                "• 🔒 Không tự ý đổi mật khẩu / email đối với tài khoản dùng chung hoặc tài khoản thuê.\n"
                "• 🚫 Không chia sẻ Cookie / Token hoặc đăng nhập vượt quá số thiết bị quy định.\n"
                "• 🛡️ Gặp sự cố? Gõ lệnh **`/baohanh`** để tra cứu mã bảo hành & gửi yêu cầu đổi mới 1-1 ngay trong Ticket!"
            ),
        },
        "store_panel_buttons": {
            "select_placeholder": "🛍️ Chọn sản phẩm để xem chi tiết & đặt hàng...",
            "buy_ticket": {"emoji": "🛒", "label": "Mua Ngay"},
            "ask_ticket": {"emoji": "❓", "label": "Hỗ Trợ / Bảo Hành"},
            "qr": {"emoji": "💳", "label": "VietQR"},
            "warranty": {"emoji": "🛡️", "label": "Bảo Hành"},
            "buy_now": {"emoji": "🛒", "label": "Mua Ngay"},
            "qr_now": {"emoji": "💳", "label": "VietQR"},
        },
    }
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    for k in ("ticket_inside", "warranty", "store_panel_buttons"):
                        if isinstance(data.get(k), dict):
                            if k == "ticket_inside" and isinstance(data[k].get("buttons"), dict):
                                default[k]["buttons"].update(data[k]["buttons"])
                                copy_ti = {kk: vv for kk, vv in data[k].items() if kk != "buttons"}
                                default[k].update(copy_ti)
                            else:
                                default[k].update(data[k])
        except Exception as e:
            print(f"⚠️ [Menus UI] Lỗi đọc config menus_ui_config.json: {e}")
    return default


def save_menus_ui_config(cfg: dict) -> dict:
    """Lưu cấu hình các Menu/Embed phụ vào config/menus_ui_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "menus_ui_config.json")
    os.makedirs(os.path.dirname(cfg_file), exist_ok=True)
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def build_ticket_welcome_embed(
    guild: Optional[discord.Guild],
    user: Any,
    ticket_num: int,
    spec: dict,
    category_name: str,
    duration_name: str,
    extra_note: str = "",
) -> tuple[str, discord.Embed]:
    """Embed chào mừng Ticket chuẩn mkbot 08.11.26 Seamless Dark (#2B2D31)."""
    cfg = load_menus_ui_config().get("ticket_inside", {})
    re_fn = lambda s: resolve_guild_emojis_in_text(guild, str(s or ""))
    w_emj = re_fn(cfg.get("status_waiting_emoji", "⏳")).strip() or "⏳"
    w_txt = re_fn(cfg.get("status_waiting_text", "Đang chờ nhân viên tiếp nhận")).strip()
    hint = re_fn(cfg.get("welcome_hint", "")).strip()

    lines = [
        mk_fmt_callout(
            f"Xin chào {user.mention}, cảm ơn bạn đã mở Ticket!",
            "Đội ngũ Staff sẽ tiếp nhận và hỗ trợ bạn trong giây lát.",
        ),
        "",
        mk_fmt_kv("🏷️", "Dịch vụ", category_name),
        mk_fmt_kv("⏳", "Thời hạn / Gói", duration_name),
        mk_fmt_kv("🪪", "Mã giao dịch", f"TICKET{ticket_num}"),
        f"• {w_emj} **Trạng thái:** {w_txt}",
    ]
    if extra_note and extra_note.strip() not in ("", "Hỗ trợ trực tiếp 1-1", "Mua hàng / Thuê tài khoản bảo hành 1 đổi 1"):
        lines.append(f"> 📝 **Ghi chú:** {extra_note.strip()[:240]}")
    if hint:
        lines.append("")
        lines.append(hint)

    color_val = _parse_hex_color(cfg.get("color", "#2B2D31"), MK_COLOR_DARK)
    emb = discord.Embed(
        title=mk_ornamental_title(f"TICKET #{ticket_num}"),
        description="\n".join(lines)[:4096],
        color=color_val,
    )
    brand_name = guild.name if guild else "Store"
    if guild is not None:
        try:
            st = get_guild_settings(guild.id)
            sname = str(st.get("store_name") or "").strip()
            if sname:
                brand_name = sname
        except Exception:
            pass
    footer_tpl = (cfg.get("footer") or "{guild} - Uy Tín Tạo Nên Thương Hiệu").strip()
    emb.set_footer(text=footer_tpl.replace("{guild}", brand_name)[:2048])

    ping_tpl = re_fn(cfg.get("welcome_ping", "{user}")).strip()
    ping_txt = ping_tpl.replace("{user}", user.mention) if ping_tpl else user.mention
    if guild is not None:
        try:
            p_roles = load_ticket_access_config(guild.id).get("ping_role_ids") or []
            role_mentions = [f"<@&{rid}>" for rid in p_roles if guild.get_role(rid) and f"<@&{rid}>" not in ping_txt]
            if role_mentions:
                ping_txt = f"{ping_txt} {' '.join(role_mentions)}".strip()
        except Exception:
            pass
    return ping_txt, emb


def build_warranty_embed(guild: Optional[discord.Guild]) -> discord.Embed:
    """Embed Chính Sách Bảo Hành & Bảo Mật chuẩn mkbot 08.11.26 (#2B2D31) kèm hướng dẫn /baohanh."""
    cfg = load_menus_ui_config().get("warranty", {})
    re_fn = lambda s: resolve_guild_emojis_in_text(guild, str(s or ""))
    w_emj = re_fn(cfg.get("emoji", "🛡️")).strip()
    w_title = re_fn(cfg.get("title", mk_ornamental_title("CHÍNH SÁCH BẢO HÀNH & BẢO MẬT"))).strip()
    w_desc = re_fn(cfg.get("description", "")).strip()
    if "/baohanh" not in w_desc:
        w_desc = (
            f"{w_desc}\n\n"
            "• 🛡️ **Tra cứu & yêu cầu bảo hành:** Gõ lệnh **`/baohanh`** để kiểm tra thời hạn và gửi yêu cầu đổi mới 1-1!"
        ).strip()
    title_out = w_title if "✦" in w_title or not w_emj else f"{w_emj} {w_title}".strip()
    color_val = _parse_hex_color(cfg.get("color", "#2B2D31"), MK_COLOR_DARK)
    emb = discord.Embed(
        title=title_out[:256],
        description=w_desc[:4096],
        color=color_val,
    )
    brand_name = guild.name if guild else "Store"
    emb.set_footer(text=f"{brand_name} - Uy Tín Tạo Nên Thương Hiệu")
    return emb


def _resolve_public_web_menu_url(guild: Optional[discord.Guild] = None) -> str:
    """Resolve URL Web Menu công khai từ PUBLIC_WEB_URL hoặc DASHBOARD_URL."""
    raw = (os.getenv("PUBLIC_WEB_URL") or os.getenv("DASHBOARD_URL") or "").strip().rstrip("/")
    if not raw or not raw.startswith(("http://", "https://")):
        return ""
    base = re.sub(r"/dash/?$", "", raw, flags=re.I).rstrip("/")
    if guild is not None:
        try:
            from core.branch_service import get_branch_info
            info = get_branch_info(DB_PATH, guild.id)
            slug = str(info.get("branch_slug") or "").strip()
            if slug and not slug.startswith("server-"):
                return f"{base}/menu/{slug}"
        except Exception:
            pass
    return f"{base}/menu"


def load_panel_config_helper() -> dict:
    """Đọc cấu hình Gian Hàng Sản Phẩm từ config/panel_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "panel_config.json")
    default = {
        "title": mk_ornamental_title("GIAN HÀNG DỊCH VỤ SỐ"),
        "description": mk_fmt_callout("Chọn sản phẩm bên dưới để xem chi tiết & đặt hàng.", "Hỗ trợ 1-1 nhanh chóng • Bảo hành rõ ràng"),
        "banner_url": "",
        "footer": "Uy Tín Tạo Nên Thương Hiệu • Hỗ Trợ 24/7",
    }
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    default.update(d)
        except Exception:
            pass
    return default


def save_panel_config_helper(cfg: dict) -> dict:
    """Lưu cấu hình Gian Hàng Sản Phẩm vào config/panel_config.json."""
    cfg_file = os.path.join(os.path.dirname(__file__), "config", "panel_config.json")
    os.makedirs(os.path.dirname(cfg_file), exist_ok=True)
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def build_ticket_panel_embed(guild: Optional[discord.Guild] = None) -> discord.Embed:
    cfg = load_ticket_panel_config()
    raw_title = (cfg.get("title") or mk_ornamental_title("TRUNG TÂM HỖ TRỢ & GIAO DỊCH")).strip()
    raw_desc = (cfg.get("description") or "").strip()
    title = resolve_guild_emojis_in_text(guild, raw_title)
    desc = resolve_guild_emojis_in_text(guild, raw_desc) or mk_fmt_callout(
        "Chào mừng quý khách đến với gian hàng!",
        "Chọn đúng nút bên dưới để mở phòng hỗ trợ riêng tư 1-1.",
    )
    color_val = _parse_hex_color(cfg.get("color", "#2B2D31"), MK_COLOR_DARK)
    embed = discord.Embed(title=title[:256], description=desc[:4096], color=color_val)
    banner = (cfg.get("banner_url") or "").strip()
    if banner.startswith("http"):
        embed.set_image(url=banner)
    elif guild and guild.banner:
        embed.set_image(url=guild.banner.url)
    footer_txt = (cfg.get("footer") or "").strip()
    if not footer_txt:
        brand_name = guild.name if guild else "Store"
        footer_txt = f"{brand_name} - Uy Tín Tạo Nên Thương Hiệu"
    embed.set_footer(text=footer_txt[:2048])
    return embed


async def _handle_store_panel_quick_qr(interaction: discord.Interaction):
    settings = get_guild_settings(interaction.guild_id)
    note = f"MUA HANG {interaction.user.name}"
    img_data, fallback_url = await fetch_qr_image_bytes(
        settings["bank_code"], settings["account_no"], settings["account_name"], 0, note
    )
    embed = build_quick_qr_embed(
        guild=interaction.guild,
        settings=settings,
        note=note,
        channel=interaction.channel,
    )
    if img_data:
        qr_file = discord.File(io.BytesIO(img_data), filename="vietqr.png")
        embed.set_image(url="attachment://vietqr.png")
        await interaction.response.send_message(embed=embed, file=qr_file, ephemeral=True)
    else:
        embed.set_image(url=fallback_url)
        await interaction.response.send_message(embed=embed, ephemeral=True)


class StorePriceListLegacyQRView(ui.View):
    """Persistent fallback cho nút QR trên các Bảng Ticket cũ khi panel mới hiển thị Link Web Menu."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="VietQR", emoji="💳", style=discord.ButtonStyle.secondary, custom_id="store:price_qr_btn", row=0)
    async def legacy_price_qr_btn(self, interaction: discord.Interaction, button: ui.Button):
        await _handle_store_panel_quick_qr(interaction)


class StorePriceListView(ui.View):
    """View Bảng Ticket & Bảng Giá chuẩn mkbot 08.11.26 (gọn 2-3 nút: Mua [Success], Hỗ Trợ [Primary], Web Menu [Link] / VietQR)."""
    def __init__(self, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        cfg = load_ticket_panel_config()
        btns = cfg.get("buttons", {})

        style_map = {
            "primary": discord.ButtonStyle.primary,
            "secondary": discord.ButtonStyle.secondary,
            "success": discord.ButtonStyle.success,
            "danger": discord.ButtonStyle.danger,
        }

        b_buy = btns.get("buy", {})
        self.open_ticket_btn.label = (b_buy.get("label") or "Mua Hàng")[:80]
        self.open_ticket_btn.style = style_map.get(b_buy.get("style", "success"), discord.ButtonStyle.success)
        raw_eb = str(b_buy.get("emoji") or "").strip()
        self.open_ticket_btn.emoji = (parse_discord_emoji(raw_eb, guild) or raw_eb) if raw_eb else "🛒"

        b_ask = btns.get("ask", {})
        self.open_ask_ticket_btn.label = (b_ask.get("label") or "Hỗ Trợ / Bảo Hành")[:80]
        self.open_ask_ticket_btn.style = style_map.get(b_ask.get("style", "primary"), discord.ButtonStyle.primary)
        raw_ea = str(b_ask.get("emoji") or "").strip()
        self.open_ask_ticket_btn.emoji = (parse_discord_emoji(raw_ea, guild) or raw_ea) if raw_ea else "❓"

        web_menu_url = _resolve_public_web_menu_url(guild)
        if web_menu_url:
            # Khi đã cấu hình PUBLIC_WEB_URL / DASHBOARD_URL, giữ panel gọn đúng 3 nút: Mua | Hỗ Trợ | Xem Web Menu
            self.remove_item(self.price_qr_btn)
            self.add_item(
                ui.Button(
                    label="Xem Web Menu",
                    emoji="🌐",
                    style=discord.ButtonStyle.link,
                    url=web_menu_url,
                    row=0,
                )
            )
        else:
            b_qr = btns.get("qr", {})
            if isinstance(b_qr, dict) and b_qr.get("enabled") is False:
                self.remove_item(self.price_qr_btn)
            else:
                self.price_qr_btn.label = (b_qr.get("label") or "VietQR")[:80]
                self.price_qr_btn.style = style_map.get(b_qr.get("style", "secondary"), discord.ButtonStyle.secondary)
                raw_eq = str(b_qr.get("emoji") or "").strip()
                self.price_qr_btn.emoji = (parse_discord_emoji(raw_eq, guild) or raw_eq) if raw_eq else "💳"

        max_extra = 1 if web_menu_url else 2
        for eb in (cfg.get("extra_buttons") or [])[:max_extra]:
            if isinstance(eb, dict) and eb.get("url") and eb.get("label"):
                em_extra = parse_discord_emoji(eb.get("emoji", ""), guild)
                kw = {"label": eb["label"][:80], "url": eb["url"], "style": discord.ButtonStyle.link, "row": 0}
                if em_extra:
                    kw["emoji"] = em_extra
                self.add_item(ui.Button(**kw))

    @ui.button(
        label="Mua Hàng",
        emoji="🛒",
        style=discord.ButtonStyle.success,
        custom_id="store:open_ticket_modal",
        row=0,
    )
    async def open_ticket_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(TicketCreateModal())

    @ui.button(
        label="Hỗ Trợ / Bảo Hành",
        emoji="❓",
        style=discord.ButtonStyle.primary,
        custom_id="store:open_ask_ticket_modal",
        row=0,
    )
    async def open_ask_ticket_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(AskTicketModal())

    @ui.button(
        label="VietQR",
        emoji="💳",
        style=discord.ButtonStyle.secondary,
        custom_id="store:price_qr_btn",
        row=0,
    )
    async def price_qr_btn(self, interaction: discord.Interaction, button: ui.Button):
        await _handle_store_panel_quick_qr(interaction)


class AdminPriceListSetupView(ui.View):
    """View quản trị riêng biệt dành riêng cho Admin cấu hình Bảng Giá (tách biệt hoàn toàn khỏi khách)."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="⚙️ Mở Form Setup Bảng Giá / Banner",
        style=discord.ButtonStyle.secondary,
        custom_id="store:admin_setup_pricelist_btn",
        row=0,
    )
    async def setup_pricelist_btn(self, interaction: discord.Interaction, button: ui.Button):
        is_admin = (
            interaction.user.guild_permissions.manage_messages
            or interaction.user.guild_permissions.administrator
            or get_user_perm_level(interaction.user) >= 2
        )
        if not is_admin:
            return await interaction.response.send_message(
                "❌ Chỉ Quản trị viên / Chủ Shop mới có quyền chỉnh sửa Bảng Giá & Banner!", ephemeral=True
            )
        settings = get_guild_settings(interaction.guild_id)
        await interaction.response.send_modal(SetupPriceListModal(current_settings=settings))


# --- 3. HỆ THỐNG QUẢN LÝ BILL, ĐÁNH GIÁ KHÁCH HÀNG & TỰ ĐỘNG UPDATE SỐ LEGIT LÊN TÊN KÊNH ---
_LEGIT_RENAME_LOCKS: dict[int, bool] = {}


_CUSTOM_EMOJI_RE = re.compile(r"<a?:[a-zA-Z0-9_]+:\d+>")
_UNICODE_EMOJI_CLUSTER_RE = re.compile(
    r"(?:[#*0-9]\ufe0f?\u20e3"
    r"|[\U0001F1E6-\U0001F1FF]{2}"
    r"|(?:[\U0001F300-\U0001FAFF\u2600-\u27BF\u231A-\u23FA\u25AA-\u25FE\u2B05-\u2B55\u00A9\u00AE\u203C\u2049\u2122\u2139\u24C2\u3030\u303D\u3297\u3299]"
    r"(?:\ufe0f|[\U0001F3FB-\U0001F3FF])?(?:\u200d[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B05-\u2B55\u2640\u2642\u2695\u2696\u2708\u2764]\ufe0f?)*))+"
)


def extract_product_emoji_and_name(guild: Optional[discord.Guild], raw_item: str) -> tuple[str, str]:
    """
    Tách riêng Emoji (Custom Discord Emoji <a:ten:id> hoặc Unicode Emoji) dù nằm ở ĐẦU, GIỮA hay CUỐI chuỗi
    khỏi tên sản phẩm sạch. Đảm bảo Emoji KHÔNG BAO GIỜ bị kẹt trong dấu backtick.
    """
    text = replace_custom_emoji_shortcodes(guild, (raw_item or "").strip())
    if not text:
        return "", "Dịch vụ Store"

    # 1. Trích xuất toàn bộ Custom Discord Emoji <a:name:id> hoặc <:name:id> ở bất kỳ vị trí nào
    custom_emojis = _CUSTOM_EMOJI_RE.findall(text)
    rest = _CUSTOM_EMOJI_RE.sub(" ", text).strip()

    # 2. Tách Unicode Emoji ở đầu hoặc cuối chuỗi (hỗ trợ cả khi dính sát vào chữ)
    lead_unicodes: list[str] = []
    trail_unicodes: list[str] = []

    while rest:
        m_lead = _UNICODE_EMOJI_CLUSTER_RE.match(rest)
        if m_lead:
            lead_unicodes.append(m_lead.group(0))
            rest = rest[m_lead.end():].strip()
        else:
            break

    while rest:
        m_trail = re.search(rf"({_UNICODE_EMOJI_CLUSTER_RE.pattern})$", rest)
        if m_trail:
            trail_unicodes.insert(0, m_trail.group(1))
            rest = rest[:m_trail.start()].strip()
        else:
            break

    clean_name = re.sub(r"\s+", " ", rest).strip().strip("`|").strip()
    if not clean_name and (custom_emojis or lead_unicodes or trail_unicodes):
        clean_name = "Dịch vụ Store"

    all_emojis = custom_emojis + lead_unicodes + trail_unicodes
    emoji_str = " ".join(e for e in all_emojis if e).strip()
    return emoji_str, clean_name


def _match_configured_product_emoji(guild: Optional[discord.Guild], clean_name: str, cfg: dict) -> str:
    """Tìm custom emoji theo từ khóa đã cài trong config/bill_config.json (ưu tiên từ khóa dài nhất)."""
    low = (clean_name or "").lower()
    best_len = 0
    best_emoji = ""
    for rule in cfg.get("product_emojis") or []:
        if not isinstance(rule, dict):
            continue
        emj_raw = str(rule.get("emoji") or "").strip()
        kws_raw = str(rule.get("keywords") or "").strip()
        if not emj_raw or not kws_raw:
            continue
        for kw in re.split(r"[,;|]+", kws_raw):
            k = kw.strip().lower()
            if k and k in low and len(k) > best_len:
                best_len = len(k)
                best_emoji = emj_raw
    if best_emoji:
        return replace_custom_emoji_shortcodes(guild, best_emoji)
    default_emj = str(cfg.get("default_product_emoji") or "").strip()
    return replace_custom_emoji_shortcodes(guild, default_emj) if default_emj else ""


def format_product_with_emoji(guild: Optional[discord.Guild], raw_item: str) -> str:
    """
    Chuẩn hóa chuỗi sản phẩm theo cấu hình bill_config.json:
    - Nếu đơn hàng ĐÃ CÓ emoji riêng (dù đặt đầu, cuối hoặc :ten:): dùng chính Emoji đó, KHÔNG chèn đè icon tự động!
    - Nếu đơn chưa có emoji riêng: tự dò theo bảng Custom Emoji Sản Phẩm trong Web Dashboard.
    - Emoji luôn đặt NGOÀI backtick để hiển thị chuẩn xác trên Discord.
    """
    cfg = load_bill_config()
    explicit_emoji, clean_name = extract_product_emoji_and_name(guild, raw_item)
    if not clean_name:
        clean_name = "Dịch vụ Store"

    chosen_emoji = explicit_emoji or _match_configured_product_emoji(guild, clean_name, cfg)

    wrap_mode = str(cfg.get("product_wrap") or "code").lower()
    if wrap_mode == "bold":
        name_display = f"**{clean_name}**"
    elif wrap_mode == "plain":
        name_display = clean_name
    else:
        name_display = f"`{clean_name}`"

    if not chosen_emoji:
        return name_display

    pos = str(cfg.get("emoji_position") or "before").lower()
    if pos == "after":
        return f"{name_display} {chosen_emoji}"
    return f"{chosen_emoji} {name_display}"


def format_bill_line(
    guild: Optional[discord.Guild],
    bill_no: int,
    customer_id: int,
    item_name: str,
    quantity: int = 1,
    is_done: bool = False,
) -> str:
    """
    Định dạng chuẩn 1 dòng Bill trong Kênh Quản Lý Bill dựa theo config/bill_config.json.
    Hỗ trợ Template tự do (line_template) + Custom Emoji toàn phần (Server Emoji / Unicode / Trống).
    """
    cfg = load_bill_config()
    re_em = lambda s: replace_custom_emoji_shortcodes(guild, str(s or "").strip())

    prefix = re_em(cfg.get("prefix", "·"))
    bill_label = re_em(cfg.get("bill_label", "#"))
    of_label = re_em(cfg.get("of_label", "·"))
    prod_label = re_em(cfg.get("product_label", ""))
    qty_label = re_em(cfg.get("qty_label", "×"))

    prod_str = format_product_with_emoji(guild, item_name)
    qty = max(1, int(quantity or 1))

    if is_done:
        st_emoji = re_em(cfg.get("done_emoji", ""))
        st_text = re_em(cfg.get("done_text", "Done"))
    else:
        st_emoji = re_em(cfg.get("pending_emoji", ""))
        st_text = re_em(cfg.get("pending_text", "Đang làm"))

    status_str = f"{st_emoji} {st_text}".strip()
    line_tpl = str(cfg.get("line_template") or "").strip()
    if line_tpl:
        rendered = _render_safe_template(line_tpl, {
            "prefix": prefix,
            "bill_no": bill_no,
            "customer": f"<@{customer_id}>",
            "product": prod_str,
            "qty": qty,
            "status": status_str,
            "status_emoji": st_emoji,
            "status_text": st_text,
        })
        return re.sub(r" {2,}", " ", replace_custom_emoji_shortcodes(guild, rendered)).strip()

    head = f"{prefix} {bill_label}".strip()
    prod_part = f"{prod_label} {prod_str}".strip()
    qty_part = f"{qty_label} `{qty}`".strip()
    return f"{head} `{bill_no}` {of_label} <@{customer_id}> · {prod_part} · {qty_part} · {status_str}".strip()


async def sync_bill_log_message(guild: discord.Guild, row) -> bool:
    """Cập nhật lại nội dung tin nhắn Bill trên kênh quản lý đơn từ 1 dòng legit_orders."""
    if not guild or not row:
        return False
    bill_no = get_bill_number_for_order(guild.id, row["order_id"])
    qty = row["quantity"] if ("quantity" in row.keys() and row["quantity"]) else 1
    is_done = str(row["status"] or "") in ("done", "legit")
    new_line = format_bill_line(
        guild,
        bill_no=bill_no,
        customer_id=row["customer_id"],
        item_name=row["item_name"],
        quantity=qty,
        is_done=is_done,
    )

    log_ch_id = row["order_log_channel_id"] if "order_log_channel_id" in row.keys() else 0
    log_msg_id = row["order_log_message_id"] if "order_log_message_id" in row.keys() else 0
    log_msg = None

    if log_ch_id and log_msg_id:
        log_ch = guild.get_channel(int(log_ch_id))
        if log_ch:
            try:
                log_msg = await log_ch.fetch_message(int(log_msg_id))
            except Exception:
                log_msg = None

    if not log_msg:
        bill_ch = resolve_order_bill_channel(guild, None)
        if isinstance(bill_ch, discord.TextChannel):
            pat = re.compile(rf"(?:Bill:?\s*#?|#)`?{bill_no}`?\b", re.IGNORECASE)
            try:
                async for m in bill_ch.history(limit=80):
                    if bot.user and m.author.id == bot.user.id and pat.search(m.content or ""):
                        log_msg = m
                        with get_db() as conn:
                            conn.execute(
                                "UPDATE legit_orders SET order_log_channel_id = ?, order_log_message_id = ? WHERE order_id = ?",
                                (bill_ch.id, m.id, row["order_id"]),
                            )
                            conn.commit()
                        break
            except Exception:
                pass

    if not log_msg:
        return False
    try:
        await log_msg.edit(content=new_line, embed=None, view=None)
        return True
    except Exception:
        return False


def _is_pure_emoji_input(guild: Optional[discord.Guild], text: str) -> bool:
    """Kiểm tra chuỗi đầu vào có phải thuần túy là Emoji (để giữ nguyên tên SP khi đổi emoji)."""
    resolved = replace_custom_emoji_shortcodes(guild, (text or "").strip())
    rest = _CUSTOM_EMOJI_RE.sub("", resolved).strip()
    rest = _UNICODE_EMOJI_CLUSTER_RE.sub("", rest).strip()
    return bool(resolved) and rest == ""


async def update_bill_emoji_or_item(
    guild: discord.Guild,
    bill_no: int,
    new_val: str,
    emoji_only: bool = False,
) -> tuple[bool, str, bool]:
    """
    Cập nhật Emoji hoặc tên sản phẩm cho 1 Bill cụ thể trong DB & tự động sửa lại tin nhắn trên kênh.
    Trả về (ok, formatted_product_or_error, discord_message_edited).
    """
    row = resolve_order_row_by_bill_no(guild.id, int(bill_no))
    if not row:
        return False, f"Không tìm thấy Bill #{bill_no}", False

    raw_val = (new_val or "").strip()
    clear_flags = {"none", "clear", "xoa", "bo", "empty", "-"}
    old_item = row["item_name"] or "Dịch vụ Store"
    _, clean_old_name = extract_product_emoji_and_name(guild, old_item)

    if raw_val.lower() in clear_flags:
        final_item = clean_old_name
    elif emoji_only or _is_pure_emoji_input(guild, raw_val):
        resolved_emj = replace_custom_emoji_shortcodes(guild, raw_val)
        final_item = f"{resolved_emj} {clean_old_name}".strip()
    else:
        final_item = raw_val

    with get_db() as conn:
        conn.execute(
            "UPDATE legit_orders SET item_name = ? WHERE order_id = ?",
            (final_item, row["order_id"]),
        )
        conn.commit()
        updated_row = conn.execute(
            "SELECT * FROM legit_orders WHERE order_id = ?", (row["order_id"],)
        ).fetchone()

    edited = await sync_bill_log_message(guild, updated_row)
    return True, format_product_with_emoji(guild, final_item), edited


async def refresh_recent_bills(guild: discord.Guild, limit: int = 15) -> tuple[int, int]:
    """Re-render lại N bill gần nhất trên kênh quản lý bill theo cấu hình & emoji mới nhất."""
    safe_limit = max(1, min(50, int(limit or 15)))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM legit_orders WHERE guild_id = ? ORDER BY order_id DESC LIMIT ?",
            (guild.id, safe_limit),
        ).fetchall()
    updated = 0
    for r in rows:
        if await sync_bill_log_message(guild, r):
            updated += 1
    return updated, len(rows)


def get_recent_bills_for_guild(guild: discord.Guild, limit: int = 20) -> list[dict]:
    """Lấy danh sách đơn hàng gần nhất cho Web Dashboard tùy chỉnh Emoji từng đơn."""
    safe_limit = max(1, min(50, int(limit or 20)))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM legit_orders WHERE guild_id = ? ORDER BY order_id DESC LIMIT ?",
            (guild.id, safe_limit),
        ).fetchall()
    out = []
    cfg = load_bill_config()
    for r in rows:
        b_no = get_bill_number_for_order(guild.id, r["order_id"])
        qty = r["quantity"] if ("quantity" in r.keys() and r["quantity"]) else 1
        is_done = str(r["status"] or "") in ("done", "legit")
        raw_item = r["item_name"] or "Dịch vụ Store"
        explicit_emj, clean_name = extract_product_emoji_and_name(guild, raw_item)
        active_emj = explicit_emj or _match_configured_product_emoji(guild, clean_name, cfg)
        mem = guild.get_member(int(r["customer_id"])) if r["customer_id"] else None
        cust_name = mem.display_name if mem else f"User {r['customer_id']}"
        out.append({
            "order_id": r["order_id"],
            "bill_no": b_no,
            "customer_id": str(r["customer_id"]),
            "customer_name": cust_name,
            "item_name": raw_item,
            "explicit_emoji": explicit_emj,
            "active_emoji": active_emj,
            "clean_name": clean_name,
            "quantity": qty,
            "status": r["status"],
            "is_done": is_done,
            "created_at": r["created_at"] or "",
        })
    return out


# Hỗ trợ đọc & giữ nguyên font số Unicode trên tên kênh (VD: ✨・『✅』｜legit・𝟔𝟓𝟔, 𝟲𝟱𝟲, ６５６, 656)
_FANCY_DIGIT_BASES = (
    0x1D7CE,  # Mathematical Bold 𝟎-𝟗
    0x1D7D8,  # Double-Struck 𝟘-𝟡
    0x1D7E2,  # Sans-Serif 𝟢-𝟫
    0x1D7EC,  # Sans-Serif Bold 𝟬-𝟵
    0x1D7F6,  # Monospace 𝟶-𝟿
    0xFF10,   # Fullwidth ０-９
)


def _detect_digit_style_base(sample_digits: str) -> int:
    if not sample_digits:
        return 0x30
    cp = ord(sample_digits[0])
    for base in _FANCY_DIGIT_BASES:
        if base <= cp <= base + 9:
            return base
    return 0x30


def _format_number_with_style(num: int, base_cp: int = 0x30) -> str:
    s = str(max(0, int(num or 0)))
    if base_cp == 0x30:
        return s
    return "".join(chr(base_cp + (ord(ch) - 48)) if "0" <= ch <= "9" else ch for ch in s)


def parse_trailing_legit_number(channel_name: str) -> Optional[int]:
    """Đọc số Legit ở cuối tên kênh (kể cả font số Unicode đậm 𝟔𝟓𝟔 / 𝟲𝟱𝟲 / ６５６ / 656)."""
    raw = str(channel_name or "")
    normalized = unicodedata.normalize("NFKD", raw)
    m = re.search(r"[・\-_｜|•·]\s*(\d+)\s*$", normalized)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def build_updated_legit_channel_name(old_name: str, next_number: int, fallback_prefix: str = "✨・『✅』｜Legit・") -> str:
    """Cập nhật số Legit ở cuối tên kênh nhưng giữ nguyên 100% ký tự & font chữ số gốc của kênh."""
    raw = str(old_name or "")
    chars = list(raw)
    end = len(chars) - 1
    while end >= 0 and chars[end].isspace():
        end -= 1
    start = end
    while start >= 0 and unicodedata.normalize("NFKD", chars[start]).isdigit():
        start -= 1
    trailing = "".join(chars[start + 1 : end + 1])
    before = "".join(chars[: start + 1])
    if trailing and re.search(r"legit|feedback|uy-tin|danh-gia", unicodedata.normalize("NFKD", raw), re.IGNORECASE):
        style_base = _detect_digit_style_base(trailing)
        return f"{before}{_format_number_with_style(next_number, style_base)}"
    return f"{fallback_prefix}{next_number}"


def build_customer_review_embed(
    guild: Optional[discord.Guild],
    customer_id: int,
    staff_id_or_text: Any,
    item_name: str,
    stars: int = 5,
    comment_text: str = "Uy tín, nhanh gọn",
    legit_no: Optional[int] = None,
    bill_no: Optional[int] = None,
) -> discord.Embed:
    """
    Tạo Embed bài đăng Legit chuẩn Basic Lowkey + Template text & emoji tự do từ config/legit_config.json.
    Đồng bộ visual & thẻ `Legit #<N>` với Hwight-ORB.
    """
    cfg = load_legit_config()
    re_em = lambda s: replace_custom_emoji_shortcodes(guild, str(s or ""))

    title_emoji = re_em(cfg.get("review_title_emoji", "")).strip()
    title_raw = str(cfg.get("review_title", "") or "").strip()
    star_emoji = re_em(cfg.get("star_emoji") if cfg.get("star_emoji") is not None else "★").strip() or "★"
    color_hex = str(cfg.get("review_color") or cfg.get("embed_color") or "#1E1F22").strip()
    try:
        embed_color = int(color_hex.lstrip("#"), 16)
    except ValueError:
        embed_color = COLOR_STORE

    stars_clamped = max(1, min(5, int(stars or 5)))
    star_str = star_emoji * stars_clamped
    prod_str = format_product_with_emoji(guild, item_name)

    if isinstance(staff_id_or_text, int) and staff_id_or_text > 0:
        staff_display = f"<@{staff_id_or_text}>"
    else:
        raw_s = str(staff_id_or_text or "").strip()
        if raw_s.isdigit():
            staff_display = f"<@{raw_s}>"
        elif raw_s.startswith("<@"):
            staff_display = raw_s
        else:
            staff_display = raw_s or "Staff"

    clean_comment = (comment_text or "Uy tín").strip()
    quoted_comment = "\n".join(f"> {line}" for line in clean_comment.splitlines()) if clean_comment else "> Uy tín"
    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    lno = int(legit_no) if legit_no is not None else (get_total_legit_count(guild.id) if guild else 1)

    tpl_vars = {
        "customer": f"<@{customer_id}>",
        "staff": staff_display,
        "product": prod_str,
        "stars": star_str,
        "star_count": stars_clamped,
        "star_emoji": star_emoji,
        "comment": clean_comment,
        "comment_quote": quoted_comment,
        "legit_no": lno,
        "bill_no": bill_no if bill_no is not None else "",
        "time": now_str,
    }

    title_rendered = re_em(_render_safe_template(title_raw, tpl_vars)).strip()
    header = f"{title_emoji} {title_rendered}".strip()

    body_tpl = str(cfg.get("review_template") or "").strip()
    if not body_tpl:
        body_tpl = "{customer} · {product}\n{stars} ({star_count}/5)\n> {comment}"
    desc = re_em(_render_safe_template(body_tpl, tpl_vars)).strip()

    embed = discord.Embed(
        title=header[:256] if header else None,
        description=desc[:4096],
        color=embed_color,
    )

    banner = str(cfg.get("review_banner_url") or "").strip()
    if banner.startswith(("http://", "https://")):
        embed.set_image(url=banner)

    footer_tpl = str(cfg.get("review_footer") if cfg.get("review_footer") is not None else "Legit #{legit_no}").strip()
    footer_txt = re_em(_render_safe_template(footer_tpl, tpl_vars)).strip()
    # Đảm bảo luôn có thẻ `Legit #<N>` ở footer (nếu bật sync_footer_tag) để đồng bộ 2 chiều với Hwight-ORB
    sync_tag = cfg.get("sync_footer_tag", True) is not False
    if sync_tag:
        combined = f"{header} {desc} {footer_txt}"
        if not re.search(rf"Legit\s*#\s*{lno}\b", unicodedata.normalize("NFKD", combined), re.IGNORECASE):
            footer_txt = f"{footer_txt} · Legit #{lno}".strip(" ·")
    if footer_txt:
        embed.set_footer(text=footer_txt[:2048])
    return embed


def get_total_legit_count(guild_id: int) -> int:
    """Tính tổng số Legit = legit_base_count + số bản ghi trong legit_feedbacks."""
    settings = get_guild_settings(guild_id)
    base = int(settings.get("legit_base_count") or 0)
    with get_db() as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM legit_feedbacks WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()[0]
    return max(0, base + int(cnt or 0))


def set_total_legit_count(guild_id: int, target_total: int) -> int:
    """Đặt chính xác tổng số Legit (hỗ trợ cả tăng lẫn giảm khi bộ đếm bị lệch)."""
    safe_target = max(0, int(target_total or 0))
    get_guild_settings(guild_id)
    with get_db() as conn:
        cnt = int(
            conn.execute(
                "SELECT COUNT(*) FROM legit_feedbacks WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()[0]
            or 0
        )
        new_base = safe_target - cnt
        conn.execute(
            "UPDATE store_settings SET legit_base_count = ? WHERE guild_id = ?",
            (new_base, guild_id),
        )
        conn.commit()
    return get_total_legit_count(guild_id)


async def sync_observed_legit_count(
    guild: Optional[discord.Guild],
    legit_channel: Optional[discord.abc.Messageable] = None,
) -> Tuple[int, Optional[int], int]:
    """
    Đồng bộ 2 chiều với Hwight-ORB: đọc số Legit lớn nhất đang có từ:
    1) Tên kênh Legit (hỗ trợ số Unicode đậm 𝟔𝟓𝟔)
    2) 30 tin nhắn gần nhất trong kênh Legit (bắt tất cả thẻ `Legit #<N>` từ cả 2 bot)
    3) Tổng hiện tại trong SQLite.
    Trả về (total_after_sync, channel_name_num, max_msg_num).
    """
    if not guild:
        return 0, None, 0
    ch = legit_channel or await resolve_legit_channel(guild)
    cur_total = get_total_legit_count(guild.id)
    if not ch:
        return cur_total, None, 0

    from_name = parse_trailing_legit_number(getattr(ch, "name", ""))
    from_msgs = 0
    try:
        async for m in ch.history(limit=30):
            parts = [m.content or ""]
            for e in (m.embeds or []):
                parts.append(e.title or "")
                parts.append(e.description or "")
                if e.footer and e.footer.text:
                    parts.append(e.footer.text)
                for fld in (e.fields or []):
                    parts.append(f"{fld.name or ''} {fld.value or ''}")
            blob = unicodedata.normalize("NFKD", " ".join(parts))
            for match in re.finditer(r"Legit\s*#\s*(\d+)", blob, re.IGNORECASE):
                n = int(match.group(1))
                if n > from_msgs:
                    from_msgs = n
    except Exception:
        pass

    observed = max(cur_total, from_name or 0, from_msgs)
    if observed > cur_total:
        set_total_legit_count(guild.id, observed)
    return get_total_legit_count(guild.id), from_name, from_msgs


def get_bill_number_for_order(guild_id: int, order_id: int) -> int:
    """Tính số Bill hiển thị = bill_base_count + order_id."""
    settings = get_guild_settings(guild_id)
    base = int(settings.get("bill_base_count") or 0)
    return base + int(order_id)


def resolve_order_row_by_bill_no(guild_id: int, bill_or_order_no: int):
    """Tìm dòng đơn hàng trong legit_orders từ số Bill hiển thị (VD: 286) hoặc order_id gốc."""
    settings = get_guild_settings(guild_id)
    base = int(settings.get("bill_base_count") or 0)
    candidates = [bill_or_order_no]
    if base > 0 and bill_or_order_no > base:
        candidates.insert(0, bill_or_order_no - base)

    with get_db() as conn:
        for cid in candidates:
            row = conn.execute(
                "SELECT * FROM legit_orders WHERE guild_id = ? AND order_id = ?",
                (guild_id, cid),
            ).fetchone()
            if row:
                return row
    return None


async def update_legit_channel_counter(
    guild: discord.Guild,
    legit_channel: Optional[discord.TextChannel] = None,
    force: bool = False,
) -> Optional[str]:
    """
    Cập nhật số Legit lên tên kênh an toàn (giữ nguyên font số Unicode đậm 𝟔𝟓𝟔,
    KHÔNG BAO GIỜ tự tụt ngược số của bot khác trừ khi admin bấm force=True).
    """
    if not guild:
        return None
    settings = get_guild_settings(guild.id)
    ch = legit_channel
    if not ch:
        legit_ch_id = settings.get("legit_channel_id", 0)
        ch = guild.get_channel(legit_ch_id) if legit_ch_id else None
    if not ch:
        ch = discord.utils.find(
            lambda c: any(k in c.name.lower() for k in ["legit", "feedback", "uy-tin", "danh-gia"]),
            guild.text_channels,
        )
    if not ch or isinstance(ch, discord.Thread):
        return None

    total = get_total_legit_count(guild.id)
    current_ch_num = parse_trailing_legit_number(ch.name)
    if not force and current_ch_num is not None and current_ch_num >= total:
        return ch.name

    new_name = build_updated_legit_channel_name(ch.name, total)
    if ch.name == new_name:
        return new_name

    async def _do_rename():
        if _LEGIT_RENAME_LOCKS.get(ch.id):
            return
        _LEGIT_RENAME_LOCKS[ch.id] = True
        try:
            latest_total = get_total_legit_count(guild.id)
            cur_num = parse_trailing_legit_number(ch.name)
            if not force and cur_num is not None and cur_num >= latest_total:
                return
            target_name = build_updated_legit_channel_name(ch.name, latest_total)
            if ch.name != target_name:
                await asyncio.wait_for(
                    ch.edit(name=target_name, reason=f"Cập nhật bộ đếm Legit: #{latest_total}"),
                    timeout=6.0,
                )
        except Exception:
            pass
        finally:
            _LEGIT_RENAME_LOCKS[ch.id] = False

    asyncio.create_task(_do_rename())
    return new_name


async def resolve_text_channel(guild: Optional[discord.Guild], channel_id) -> Optional[discord.abc.Messageable]:
    """Lấy kênh theo ID: thử cache trước, nếu thiếu thì gọi API fetch_channel (tránh lỗi cache host)."""
    if not guild or not channel_id:
        return None
    try:
        cid = int(channel_id)
    except (TypeError, ValueError):
        return None
    ch = guild.get_channel(cid) or guild.get_thread(cid)
    if ch is None:
        try:
            ch = await guild.fetch_channel(cid)
        except Exception:
            ch = None
    return ch if isinstance(ch, (discord.TextChannel, discord.Thread)) else None


async def resolve_legit_channel(guild: Optional[discord.Guild]) -> Optional[discord.abc.Messageable]:
    """
    Tìm kênh Legit đã setup (.setuplegit hoặc Dashboard). Thứ tự ưu tiên:
    1. legit_channel_id trong database  2. Kênh có tên chứa legit/feedback/uy-tin/danh-gia (tự lưu lại).
    """
    if not guild:
        return None
    settings = get_guild_settings(guild.id)
    ch = await resolve_text_channel(guild, settings.get("legit_channel_id", 0))
    if ch is not None:
        return ch
    ch = discord.utils.find(
        lambda c: any(k in c.name.lower() for k in ["legit", "feedback", "uy-tin", "danh-gia"]),
        guild.text_channels,
    )
    if ch is not None:
        try:
            with get_db() as conn:
                conn.execute(
                    "UPDATE store_settings SET legit_channel_id = ? WHERE guild_id = ?",
                    (ch.id, guild.id),
                )
                conn.commit()
        except Exception:
            pass
    return ch


async def safe_send(channel, **kwargs) -> Tuple[bool, str]:
    """Gửi tin nhắn an toàn, trả về (thành_công, lý_do_lỗi) thay vì nuốt lỗi im lặng."""
    if channel is None:
        return False, "Không tìm thấy kênh"
    try:
        await channel.send(**kwargs)
        return True, ""
    except discord.Forbidden:
        return False, "Thiếu quyền (Forbidden)"
    except discord.HTTPException as e:
        return False, f"Lỗi Discord HTTP {getattr(e, 'status', '?')}: {e}"
    except Exception as e:
        return False, str(e)


class LegitFeedbackModal(ui.Modal, title="Gửi Đánh Giá / Xác Nhận Legit"):
    seller_input = ui.TextInput(
        label="Nhân viên làm đơn (@tag hoặc tên)",
        placeholder="VD: @.tt / @Gia Hoài...",
        required=True,
        max_length=100,
    )
    item_input = ui.TextInput(
        label="Sản phẩm / Dịch vụ",
        placeholder="VD: capcuck / acc dixcot / cslq...",
        required=True,
        max_length=150,
    )
    stars_input = ui.TextInput(
        label="Số sao đánh giá (1 - 5)",
        placeholder="Nhập số từ 1 đến 5 (Mặc định: 5)",
        default="5",
        required=True,
        max_length=2,
    )
    comment_input = ui.TextInput(
        label="Đánh giá của khách hàng",
        style=discord.TextStyle.paragraph,
        placeholder="VD: Nhanh bổ rẻ / Vip / done nhanh, ut...",
        default="Nhanh bổ rẻ, uy tín",
        required=True,
        max_length=400,
    )

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

        try:
            stars = max(1, min(5, int(self.stars_input.value.strip())))
        except ValueError:
            stars = 5

        now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
        seller_val = self.seller_input.value.strip()
        item_val = self.item_input.value.strip()
        comment_val = self.comment_input.value.strip()

        legit_ch = await resolve_legit_channel(interaction.guild) if interaction.guild else None
        if interaction.guild:
            await sync_observed_legit_count(interaction.guild, legit_ch)

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO legit_feedbacks (guild_id, customer_id, seller_text, item_text, stars, comment, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    interaction.guild_id,
                    interaction.user.id,
                    seller_val,
                    item_val,
                    stars,
                    comment_val,
                    now_str,
                ),
            )
            conn.commit()

        total_legit = get_total_legit_count(interaction.guild_id) if interaction.guild_id else 1
        embed = build_customer_review_embed(
            interaction.guild,
            customer_id=interaction.user.id,
            staff_id_or_text=seller_val,
            item_name=item_val,
            stars=stars,
            comment_text=comment_val,
            legit_no=total_legit,
        )

        await interaction.followup.send(
            f"Đã ghi nhận Legit `#{total_legit}`.", ephemeral=True
        )

        target_ch = legit_ch or interaction.channel

        ok_post, err_post = await safe_send(target_ch, embed=embed)
        if not ok_post:
            print(f"⚠️ [LEGIT] Không gửi được vào #{getattr(target_ch, 'name', '?')}: {err_post}")
            try:
                await interaction.followup.send(
                    f"⚠️ Bot không gửi được lượt Legit vào {target_ch.mention}: `{err_post}`", ephemeral=True
                )
            except Exception:
                pass
        elif legit_ch is None:
            try:
                await interaction.followup.send(
                    "⚠️ Server chưa cài kênh Legit nên bot gửi tạm tại đây. Admin dùng `.setuplegit #kênh` hoặc Dashboard để cài.",
                    ephemeral=True,
                )
            except Exception:
                pass
        if interaction.guild:
            await update_legit_channel_counter(interaction.guild, legit_ch)


class OrderLegitNoteModal(ui.Modal, title="Đánh giá (Legit)"):
    def __init__(self, order_id: int, default_item: str = "", default_stars: int = 5, staff_id: int = 0):
        super().__init__()
        self.order_id = order_id
        self.default_item = default_item
        self.staff_id = staff_id

        cfg = load_legit_config()
        self.title = str(cfg.get("modal_title") or "Đánh giá (Legit)")[:45]

        def_stars = str(max(1, min(5, int(default_stars or cfg.get("star_default", 5) or 5))))
        self.stars_input = ui.TextInput(
            label="Số sao (1 - 5)",
            placeholder="5",
            default=def_stars,
            required=True,
            max_length=1,
        )

        self.note_input = ui.TextInput(
            label="Nhận xét",
            style=discord.TextStyle.paragraph,
            placeholder=str(cfg.get("placeholder_note") or "Nhận xét ngắn...")[:100],
            default="",
            required=True,
            max_length=400,
        )
        self.add_item(self.stars_input)
        self.add_item(self.note_input)

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        try:
            stars = max(1, min(5, int(self.stars_input.value.strip())))
        except ValueError:
            stars = 5
        note_text = self.note_input.value.strip()
        if not note_text:
            return await interaction.followup.send("Vui lòng nhập nhận xét.", ephemeral=True)
        item_val = self.default_item or "Dịch vụ Store"
        await confirm_order_legit(interaction, self.order_id, note_text, stars=stars, updated_item=item_val)


def build_lg_request_embed(
    guild: Optional[discord.Guild],
    order_id: int,
    bill_no: int,
    customer_id: int,
    staff_id: int,
    item_name: str,
    selected_stars: int = 5,
) -> discord.Embed:
    """
    Tạo Embed Biểu Mẫu Đánh Giá Legit (Basic Lowkey + Template tự do & Custom Emoji).
    """
    cfg = load_legit_config()
    re_em = lambda s: replace_custom_emoji_shortcodes(guild, str(s or ""))

    title_emoji = re_em(cfg.get("embed_title_emoji", "")).strip()
    title_raw = str(cfg.get("embed_title", "Legit") or "").strip()
    star_emoji = re_em(cfg.get("star_emoji") if cfg.get("star_emoji") is not None else "★").strip() or "★"
    color_hex = str(cfg.get("embed_color") or "#1E1F22").strip()
    try:
        embed_color = int(color_hex.lstrip("#"), 16)
    except ValueError:
        embed_color = COLOR_STORE

    stars_clamped = max(1, min(5, int(selected_stars or cfg.get("star_default", 5) or 5)))
    star_icons = star_emoji * stars_clamped
    prod_str = format_product_with_emoji(guild, item_name)
    cur_legit = get_total_legit_count(guild.id) if guild else 0

    tpl_vars = {
        "customer": f"<@{customer_id}>",
        "staff": f"<@{staff_id}>",
        "product": prod_str,
        "stars": star_icons,
        "star_count": stars_clamped,
        "star_emoji": star_emoji,
        "bill_no": bill_no,
        "order_id": order_id,
        "legit_no": cur_legit + 1,
    }

    title_rendered = re_em(_render_safe_template(title_raw, tpl_vars)).strip()
    header = f"{title_emoji} {title_rendered}".strip()

    req_tpl = str(cfg.get("request_template") or "").strip() or "{customer} → {staff} · {product} · {stars}"
    desc = re_em(_render_safe_template(req_tpl, tpl_vars)).strip()

    embed = discord.Embed(
        title=header[:256] if header else None,
        description=desc[:4096],
        color=embed_color,
    )
    ft_tpl = str(cfg.get("request_footer") or "#{bill_no} · [OID:{order_id}]").strip()
    ft_txt = re_em(_render_safe_template(ft_tpl, tpl_vars)).strip()
    if f"[OID:{order_id}]" not in ft_txt:
        ft_txt = f"{ft_txt} · [OID:{order_id}]".strip(" ·")
    embed.set_footer(text=ft_txt[:2048])
    return embed


async def confirm_order_legit(
    interaction: discord.Interaction,
    order_id: int,
    comment_text: str,
    stars: int = 5,
    updated_item: Optional[str] = None,
):
    """
    Xử lý khi khách bấm đánh giá / xác nhận Legit:
    1. Defer ngay chống timeout.
    2. Đồng bộ 2 chiều số Legit hiện có trên kênh (tránh lệch với Hwight-ORB).
    3. Lưu đánh giá vào legit_feedbacks & cập nhật đơn sang 'legit'.
    4. Đổi dòng Bill sang Done (nếu có).
    5. Đăng Embed Legit (kèm thẻ Legit #<N>) vào kênh Legit và cập nhật tên kênh an toàn.
    """
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM legit_orders WHERE order_id = ?", (order_id,)
        ).fetchone()

    if not row:
        return await interaction.followup.send("Không tìm thấy dữ liệu đơn hàng này.", ephemeral=True)

    guild = interaction.guild or bot.get_guild(row["guild_id"])
    bill_no = get_bill_number_for_order(row["guild_id"], order_id)

    is_customer = interaction.user.id == row["customer_id"]
    is_staff = False
    if interaction.user.id == row["staff_id"]:
        is_staff = True
    elif interaction.guild and isinstance(interaction.user, discord.Member):
        is_staff = (
            interaction.user.guild_permissions.manage_messages
            or interaction.user.guild_permissions.administrator
        )

    if not (is_customer or is_staff):
        return await interaction.followup.send(
            f"Chỉ khách hàng <@{row['customer_id']}> mới có thể gửi đánh giá.",
            ephemeral=True,
        )

    if row["status"] == "legit":
        return await interaction.followup.send(
            f"Bill `#{bill_no}` đã đánh giá Legit trước đó.",
            ephemeral=True,
        )

    # Tìm kênh Legit & đồng bộ số Legit hiện có từ kênh + tin nhắn của Hwight-ORB trước khi +1
    legit_ch = await resolve_legit_channel(guild) if guild else None
    if guild:
        await sync_observed_legit_count(guild, legit_ch)

    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    stars_clamped = max(1, min(5, int(stars or row["stars"] or 5)))
    final_item = (updated_item or row["item_name"] or "Dịch vụ Store").strip()
    qty = row["quantity"] if ("quantity" in row.keys() and row["quantity"]) else 1

    with get_db() as conn:
        conn.execute(
            "UPDATE legit_orders SET status = 'legit', item_name = ?, stars = ?, comment = ?, confirmed_at = ? WHERE order_id = ?",
            (final_item, stars_clamped, comment_text, now_str, order_id),
        )
        conn.execute(
            """
            INSERT INTO legit_feedbacks (guild_id, customer_id, seller_text, item_text, stars, comment, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["guild_id"],
                row["customer_id"],
                str(row["staff_id"]),
                final_item,
                stars_clamped,
                comment_text,
                now_str,
            ),
        )
        conn.commit()

    total_legit = get_total_legit_count(row["guild_id"])

    review_embed = build_customer_review_embed(
        guild,
        customer_id=row["customer_id"],
        staff_id_or_text=row["staff_id"],
        item_name=final_item,
        stars=stars_clamped,
        comment_text=comment_text,
        legit_no=total_legit,
        bill_no=bill_no,
    )

    # 1. Cập nhật biểu mẫu tại chỗ (nếu có message)
    if interaction.message:
        try:
            if legit_ch and interaction.channel and interaction.channel.id == legit_ch.id:
                await interaction.message.edit(content=None, embed=review_embed, view=None)
            else:
                legit_mention = legit_ch.mention if legit_ch else "kênh Legit"
                await interaction.message.edit(
                    content=f"Đã đăng `Legit #{total_legit}` tại {legit_mention}.",
                    embed=review_embed,
                    view=None,
                )
        except Exception:
            pass

    # 2. Đăng lượt đánh giá Legit vào kênh Legit
    legit_post_error = ""
    if legit_ch is None:
        legit_post_error = "Chưa cài kênh Legit (`.setuplegit #kênh` hoặc Dashboard)."
    elif not interaction.channel or interaction.channel.id != legit_ch.id:
        ok_post, err_post = await safe_send(legit_ch, embed=review_embed)
        if not ok_post:
            legit_post_error = f"Không gửi được vào {legit_ch.mention}: `{err_post}`"
            print(f"⚠️ [LEGIT] Không gửi được vào #{legit_ch.name}: {err_post}")

    # 3. Đảm bảo dòng Bill trong Kênh Quản Lý Bill hiển thị Done
    if guild:
        try:
            log_ch_id = row["order_log_channel_id"] if "order_log_channel_id" in row.keys() else 0
            log_msg_id = row["order_log_message_id"] if "order_log_message_id" in row.keys() else 0
            if log_ch_id and log_msg_id and (not interaction.message or interaction.message.id != log_msg_id):
                log_ch = guild.get_channel(log_ch_id)
                if log_ch:
                    log_msg = await log_ch.fetch_message(log_msg_id)
                    if log_msg:
                        done_line = format_bill_line(
                            guild,
                            bill_no=bill_no,
                            customer_id=row["customer_id"],
                            item_name=final_item,
                            quantity=qty,
                            is_done=True,
                        )
                        await log_msg.edit(content=done_line, embed=None, view=None)
        except Exception:
            pass

    await interaction.followup.send(
        (
            f"Đã ghi nhận `Legit #{total_legit}` ({stars_clamped}/5) tại {legit_ch.mention if legit_ch else 'kênh Legit'}."
            if not legit_post_error
            else f"Đã ghi nhận `Legit #{total_legit}`.\n{legit_post_error}"
        ),
        ephemeral=True,
    )

    if not guild:
        return

    try:
        orig_ch_id = row["channel_id"] if "channel_id" in row.keys() else 0
        orig_ch = guild.get_channel(orig_ch_id) if orig_ch_id else None
        if isinstance(orig_ch, discord.TextChannel):
            c_low = orig_ch.name.lower()
            t_low = (orig_ch.topic or "").lower()
            if c_low.startswith(("buy-", "help-", "dc-", "other-", "bill-", "mua-", "hoi-", "don-", "ticket-")) or "ticket" in t_low:
                await move_ticket_to_category(guild, orig_ch, "done", actor=interaction.user)
    except Exception:
        pass

    if legit_ch:
        await update_legit_channel_counter(guild, legit_ch)


class OrderLegitRequestView(ui.View):
    """Biểu mẫu Đánh Giá Legit 1 nút Lowkey (hỗ trợ bỏ trống emoji hoặc gắn Custom Server Emoji)."""
    def __init__(self, cfg: Optional[dict] = None, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        c = cfg or load_legit_config()
        btn_label = str(c.get("button_label") or "Gửi Legit")[:80]
        btn_emoji_str = str(c.get("button_emoji") or "").strip()
        btn_style_str = str(c.get("button_style") or "secondary").lower()

        style_map = {
            "success": discord.ButtonStyle.success,
            "primary": discord.ButtonStyle.primary,
            "secondary": discord.ButtonStyle.secondary,
            "danger": discord.ButtonStyle.danger,
        }
        self.legit_button.label = btn_label
        self.legit_button.style = style_map.get(btn_style_str, discord.ButtonStyle.secondary)
        self.legit_button.emoji = parse_discord_emoji(btn_emoji_str, guild=guild) if btn_emoji_str else None

    def _extract_order_id(self, interaction: discord.Interaction) -> int:
        if not interaction.message:
            return 0
        text_blobs = [interaction.message.content or ""]
        for emb in interaction.message.embeds:
            text_blobs.append(emb.title or "")
            text_blobs.append(emb.description or "")
            if emb.footer and emb.footer.text:
                text_blobs.append(emb.footer.text)
        full_text = " ".join(text_blobs)

        m_oid = re.search(r"OID:(\d+)", full_text)
        if m_oid:
            return int(m_oid.group(1))

        m_num = re.search(r"(?:Bill\s*#?|#0*)(\d+)", full_text, re.IGNORECASE)
        if not m_num:
            return 0
        raw_num = int(m_num.group(1))
        if interaction.guild_id:
            row = resolve_order_row_by_bill_no(interaction.guild_id, raw_num)
            if row:
                return row["order_id"]
        return raw_num

    @ui.button(
        label="Gửi Legit",
        style=discord.ButtonStyle.secondary,
        custom_id="store:order_note_legit",
        row=0,
    )
    async def legit_button(self, interaction: discord.Interaction, button: ui.Button):
        order_id = self._extract_order_id(interaction)
        if not order_id:
            return await interaction.response.send_message("Không đọc được mã đơn hàng.", ephemeral=True)

        default_item = ""
        default_stars = 5
        staff_id = 0
        with get_db() as conn:
            row = conn.execute("SELECT * FROM legit_orders WHERE order_id = ?", (order_id,)).fetchone()
            if row:
                if (
                    interaction.user.id != row["customer_id"]
                    and interaction.user.id != row["staff_id"]
                    and not (interaction.guild and isinstance(interaction.user, discord.Member) and interaction.user.guild_permissions.manage_messages)
                ):
                    return await interaction.response.send_message(
                        f"Chỉ khách hàng <@{row['customer_id']}> mới có thể đánh giá.",
                        ephemeral=True,
                    )
                default_item = row["item_name"] or ""
                default_stars = row["stars"] if ("stars" in row.keys() and row["stars"]) else 5
                staff_id = row["staff_id"] or 0

        await interaction.response.send_modal(
            OrderLegitNoteModal(order_id, default_item=default_item, default_stars=default_stars, staff_id=staff_id)
        )


class LegitPanelView(ui.View):
    """Persistent View cho bảng .setuplegit (Lowkey)."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="Gửi Legit",
        style=discord.ButtonStyle.secondary,
        custom_id="store:legit_submit_btn",
    )
    async def submit_legit_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(LegitFeedbackModal())

    @ui.button(
        label="Thống kê",
        style=discord.ButtonStyle.secondary,
        custom_id="store:legit_count_btn",
    )
    async def count_legit_btn(self, interaction: discord.Interaction, button: ui.Button):
        total_cnt = get_total_legit_count(interaction.guild_id)
        with get_db() as conn:
            order_cnt = conn.execute(
                "SELECT COUNT(*) as oc FROM legit_orders WHERE guild_id = ? AND status IN ('done', 'legit')",
                (interaction.guild_id,),
            ).fetchone()["oc"] or 0

        embed = discord.Embed(
            title="Thống kê Legit",
            description=f"Legit: **`{total_cnt:,}`** · Bill hoàn thành: **`{order_cnt:,}`**",
            color=COLOR_STORE,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def send_or_bump_legit_panel(guild: discord.Guild, target_channel: discord.TextChannel = None):
    """
    Lưu kênh Legit và tự động đồng bộ tên kênh thành `✨・『✅』｜Legit・<số_legit>`.
    """
    settings = get_guild_settings(guild.id)
    ch_id = (target_channel.id if target_channel else 0) or settings.get("legit_channel_id", 0)
    channel = target_channel or guild.get_channel(ch_id)
    if not channel:
        channel = discord.utils.find(
            lambda c: any(k in c.name.lower() for k in ["legit", "feedback", "uy-tin", "danh-gia"]),
            guild.text_channels,
        )
    if not channel:
        return None

    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET legit_channel_id = ? WHERE guild_id = ?",
            (channel.id, guild.id),
        )
        conn.commit()

    await update_legit_channel_counter(guild, channel)
    return channel


# --- 3.1. HỆ THỐNG SETUP KÊNH QUẢN LÝ BILL (>setupdon / >setorder / >kenhdon) ---
class CreateOrderModal(ui.Modal, title="Tạo Bill Đơn Hàng Mới"):
    customer_input = ui.TextInput(
        label="ID hoặc Tên khách hàng",
        placeholder="Nhập ID Discord hoặc tên khách...",
        required=True,
        max_length=100,
    )
    item_input = ui.TextInput(
        label="Sản phẩm",
        placeholder="VD: ytbpremium / capcuck / 2butsivi...",
        required=True,
        max_length=150,
    )
    emoji_input = ui.TextInput(
        label="Emoji riêng cho đơn này (Tùy chọn)",
        placeholder="VD: :YOUTUBE: hoặc dán <a:ten:id> / 🔥 (Để trống = tự động)",
        required=False,
        max_length=80,
    )
    quantity_input = ui.TextInput(
        label="Số lượng",
        placeholder="1",
        default="1",
        required=True,
        max_length=10,
    )
    amount_input = ui.TextInput(
        label="Giá trị đơn (Tùy chọn, để 0 nếu không tính)",
        placeholder="VD: 50k, 120k, 0...",
        default="0",
        required=False,
        max_length=50,
    )

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        raw_cust = self.customer_input.value.strip()
        target_mem = None

        m_id = re.search(r"(\d{15,21})", raw_cust)
        if m_id:
            uid = int(m_id.group(1))
            target_mem = guild.get_member(uid)
            if not target_mem:
                try:
                    target_mem = await guild.fetch_member(uid)
                except Exception:
                    target_mem = None
        if not target_mem:
            clean_q = raw_cust.lstrip("@").lower()
            target_mem = discord.utils.find(
                lambda m: m.name.lower() == clean_q or m.display_name.lower() == clean_q or clean_q in m.display_name.lower(),
                guild.members,
            )

        if not target_mem:
            return await interaction.response.send_message(
                "⚠️ Không tìm thấy khách hàng. Hãy nhập đúng ID Discord hoặc dùng lệnh `.bill @khách <sản phẩm> [số lượng]`.",
                ephemeral=True,
            )

        try:
            qty = max(1, int(self.quantity_input.value.strip()))
        except ValueError:
            qty = 1

        raw_amt = (self.amount_input.value or "0").strip()
        try:
            amount = parse_smart_amount(raw_amt) if raw_amt and raw_amt != "0" else 0
        except ValueError:
            amount = 0

        raw_item = self.item_input.value.strip() or "Dịch vụ Store"
        custom_emj = (self.emoji_input.value or "").strip()
        if custom_emj:
            _, clean_base = extract_product_emoji_and_name(guild, raw_item)
            clean_item = f"{custom_emj} {clean_base}".strip()
        else:
            clean_item = raw_item
        now_dt = datetime.now(VN_TZ)
        now_str = now_dt.strftime("%H:%M %d/%m/%Y")
        day_str = now_dt.strftime("%Y-%m-%d")
        month_str = now_dt.strftime("%Y-%m")

        with get_db() as conn:
            if amount > 0:
                conn.execute(
                    """
                    INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (guild.id, interaction.user.id, target_mem.id, amount, clean_item, now_str, day_str, month_str),
                )
            conn.execute(
                """
                INSERT INTO legit_orders (guild_id, channel_id, staff_id, customer_id, amount, item_name, quantity, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (guild.id, interaction.channel_id, interaction.user.id, target_mem.id, amount, clean_item, qty, now_str),
            )
            order_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.commit()

        bill_no = get_bill_number_for_order(guild.id, order_id)
        bill_line = format_bill_line(
            guild,
            bill_no=bill_no,
            customer_id=target_mem.id,
            item_name=clean_item,
            quantity=qty,
            is_done=False,
        )

        settings = get_guild_settings(guild.id)
        order_ch_id = settings.get("order_channel_id", 0)
        order_ch = guild.get_channel(order_ch_id) if order_ch_id else interaction.channel

        sent_msg = await order_ch.send(bill_line, allowed_mentions=discord.AllowedMentions(users=True))
        with get_db() as conn:
            conn.execute(
                "UPDATE legit_orders SET order_log_channel_id = ?, order_log_message_id = ? WHERE order_id = ?",
                (order_ch.id, sent_msg.id, order_id),
            )
            conn.commit()

        await interaction.response.send_message(
            f"✅ Đã lên **Bill #{bill_no}** tại {order_ch.mention}! Khi làm xong hãy gõ `.done {bill_no}`.",
            ephemeral=True,
        )

        if amount > 0:
            await check_and_upgrade_vip_role(guild, target_mem, notify_channel=interaction.channel)


class OrderChannelPanelView(ui.View):
    """Persistent View cho bảng Kênh Quản Lý Bill (>setupdon)."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="➕ Lên Bill Mới",
        style=discord.ButtonStyle.success,
        custom_id="store:order_panel_create_btn",
    )
    async def create_order_btn(self, interaction: discord.Interaction, button: ui.Button):
        is_staff = (
            interaction.user.guild_permissions.manage_messages
            or interaction.user.guild_permissions.administrator
            or get_user_perm_level(interaction.user) >= 2
        )
        if not is_staff:
            return await interaction.response.send_message(
                "⚠️ Chỉ Staff hoặc Quản trị viên mới có quyền lên đơn hàng.", ephemeral=True
            )
        await interaction.response.send_modal(CreateOrderModal())

    @ui.button(
        label="📊 Thống Kê Bill",
        style=discord.ButtonStyle.secondary,
        custom_id="store:order_panel_stats_btn",
    )
    async def stats_order_btn(self, interaction: discord.Interaction, button: ui.Button):
        with get_db() as conn:
            total_orders = conn.execute(
                "SELECT COUNT(*) FROM legit_orders WHERE guild_id = ?",
                (interaction.guild_id,),
            ).fetchone()[0]
            done_orders = conn.execute(
                "SELECT COUNT(*) FROM legit_orders WHERE guild_id = ? AND status IN ('done', 'legit')",
                (interaction.guild_id,),
            ).fetchone()[0]
            pending_orders = total_orders - done_orders

        embed = discord.Embed(
            title="📊 THỐNG KÊ QUẢN LÝ BILL",
            description=(
                f"• **Tổng số Bill đã tạo:** `{total_orders:,}`\n"
                f"• **Đã hoàn thành (`✅ Done`):** `{done_orders:,}`\n"
                f"• **Đang thực hiện (`⏳`):** `{pending_orders:,}`"
            ),
            color=COLOR_STORE,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def send_or_bump_order_panel(guild: discord.Guild, target_channel: discord.TextChannel = None):
    """
    Lưu kênh Quản Lý Bill (>setupdon). Không gửi embed rác chen ngang các dòng Bill 1-line để kênh Bill sạch y hệt ảnh mẫu.
    """
    settings = get_guild_settings(guild.id)
    ch_id = (target_channel.id if target_channel else 0) or settings.get("order_channel_id", 0)
    channel = target_channel or guild.get_channel(ch_id)
    if not channel:
        return None

    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET order_channel_id = ? WHERE guild_id = ?",
            (channel.id, guild.id),
        )
        conn.commit()
    return channel


# --- 4. NÚT TỰ NHẬN THÔNG BÁO SALE / HÀNG MỚI VỀ (>setupnotify) ---
class NotificationRoleView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="🔔 Nhận / Hủy Thông Báo Sale & Hàng Mới Về",
        style=discord.ButtonStyle.primary,
        custom_id="store:toggle_notify_role",
    )
    async def toggle_notify(self, interaction: discord.Interaction, button: ui.Button):
        settings = get_guild_settings(interaction.guild_id)
        role_id = settings["notify_role_id"]
        role = interaction.guild.get_role(role_id) if role_id else None

        if not role:
            return await interaction.response.send_message(
                "⚠️ Admin chưa cấu hình Role thông báo hoặc Role đã bị xóa.", ephemeral=True
            )

        if role in interaction.user.roles:
            await interaction.user.remove_roles(role, reason="Khách tự tắt thông báo Sale")
            await interaction.response.send_message(
                f"🔕 Đã gỡ Role {role.mention}. Bạn sẽ không nhận thông báo Sale nữa.", ephemeral=True
            )
        else:
            await interaction.user.add_roles(role, reason="Khách đăng ký nhận thông báo Sale")
            await interaction.response.send_message(
                f"🔔 Đã cấp Role {role.mention}! Bạn sẽ là người đầu tiên nhận thông báo khi có Flash Sale & Hàng mới về!",
                ephemeral=True,
            )


# --- 5. HỆ THỐNG KHO HÀNG TỰ ĐỘNG CHUẨN COOKIE STORE • STOCK ---
def format_vietnam_time_stock(dt: datetime) -> str:
    """Định dạng thời gian chuẩn: 07/10/2026 6:59 SA / 15/10/2026 10:50 CH."""
    ampm = "SA" if dt.hour < 12 else "CH"
    hour_12 = dt.hour % 12
    if hour_12 == 0:
        hour_12 = 12
    return f"{dt.strftime('%d/%m/%Y')} {hour_12}:{dt.strftime('%M')} {ampm}"


def render_stock_embed(guild: discord.Guild) -> discord.Embed:
    """Tạo Embed kho hàng chuẩn phong cách Cookie Store • STOCK theo ảnh."""
    settings = get_guild_settings(guild.id)
    store_name = settings.get("store_name") or "Cookie Store"
    store_author = settings.get("store_author") or "made by ngocngann"

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM store_stocks
            WHERE guild_id = ? AND (status = 'available' OR status = 'holding')
            ORDER BY category ASC, id ASC
            """,
            (guild.id,),
        ).fetchall()

    total_items = len(rows)
    embed = discord.Embed(
        title=f"📦 {store_name} • STOCK",
        color=0x57F287,  # Màu xanh lá vibrant chuẩn Store
        timestamp=datetime.now(VN_TZ),
    )

    now_vn = datetime.now(VN_TZ)
    time_str = format_vietnam_time_stock(now_vn)

    if not rows:
        embed.description = (
            "*(Hiện tại kho hàng đang trống hoặc đang cập nhật sản phẩm mới...)*\n\n"
            "💡 **Quản trị viên:** Dùng lệnh `>addstock <danh mục> <giá> <#kênh>` hoặc `>createacc` để thêm hàng vào kho!"
        )
        embed.set_footer(text=f"⚡ {store_name} • {store_author} • Còn 0 acc • {time_str}")
        return embed

    # Gom nhóm theo danh mục
    cat_map = defaultdict(list)
    for r in rows:
        cat_map[r["category"]].append(r)

    desc_lines = []
    for cat, items in cat_map.items():
        cat_upper = cat.upper()
        icon = "🎮 " if not any(cat_upper.startswith(e) for e in ["🎮", "📦", "💎", "⭐", "🔥", "⚡", "✨", "👑"]) else ""
        desc_lines.append(f"**{icon}{cat_upper} • {len(items)} acc**")

        for item in items:
            p_str = "0đ" if item["price"] <= 0 else format_vnd(item["price"])
            ch_id = item["channel_id"]
            ch_obj = guild.get_channel(ch_id) if ch_id else None

            # Ưu tiên hiển thị mention kênh thật dạng # channel-name
            if ch_obj:
                channel_display = ch_obj.mention
            elif item["item_channel"] and item["item_channel"].startswith("<#") and item["item_channel"].endswith(">"):
                raw_digits = re.sub(r"[^\d]", "", item["item_channel"])
                target_ch = guild.get_channel(int(raw_digits)) if raw_digits.isdigit() else None
                if target_ch:
                    channel_display = target_ch.mention
                else:
                    channel_display = f"# `{item['item_name'] or 'acc-mc'}`"
            elif item["item_channel"]:
                clean_name = item["item_channel"].replace("#", "").strip().lower()
                target_ch = discord.utils.get(guild.text_channels, name=clean_name)
                if target_ch:
                    channel_display = target_ch.mention
                else:
                    channel_display = f"# `{item['item_channel']}`"
            else:
                channel_display = f"# `{item['item_name']}`"

            if item["status"] == "holding":
                desc_lines.append(f"💎 `{p_str}` — {channel_display} *(⏳ Đang giữ chỗ)*")
            else:
                desc_lines.append(f"💎 `{p_str}` — {channel_display}")

        desc_lines.append("")

    embed.description = "\n".join(desc_lines)
    embed.set_footer(text=f"⚡ {store_name} • {store_author} • Còn {total_items} acc • {time_str}")
    return embed


async def refresh_persistent_stock_panel(guild: discord.Guild):
    """Cập nhật bảng Stock đã ghim ở kênh cấu hình theo thời gian thực."""
    settings = get_guild_settings(guild.id)
    ch_id = settings.get("stock_channel_id", 0)
    msg_id = settings.get("stock_message_id", 0)
    if ch_id and msg_id:
        ch = guild.get_channel(ch_id)
        if ch:
            try:
                msg = await ch.fetch_message(msg_id)
                embed = render_stock_embed(guild)
                await msg.edit(embed=embed, view=StockControlView())
            except Exception:
                pass


class AddStockModal(ui.Modal, title="➕ Thêm Sản Phẩm / Kênh Vào Kho Stock"):
    cat_input = ui.TextInput(
        label="Danh mục (VD: RÈ SỐC ACC MC)",
        placeholder="RÈ SỐC ACC MC / NETFLIX 4K / GEMINI...",
        default="RÈ SỐC ACC MC",
        required=True,
        max_length=60,
    )
    price_input = ui.TextInput(
        label="Đơn giá (VD: 165k hoặc 0)",
        placeholder="165k, 0, 50000...",
        default="165k",
        required=True,
        max_length=30,
    )
    item_input = ui.TextInput(
        label="Kênh hoặc Tên Acc (Tag #kênh hoặc nhập tên)",
        placeholder="VD: #✅-cape-hero hoặc acc-mc-01",
        required=True,
        max_length=80,
    )
    auto_create = ui.TextInput(
        label="Tự tạo kênh Discord mới nếu chưa có? (co / khong)",
        default="khong",
        required=False,
        max_length=10,
    )

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_messages:
            return await interaction.response.send_message("❌ Chỉ Staff / Admin mới có quyền thêm hàng vào kho!", ephemeral=True)

        try:
            price = parse_smart_amount(self.price_input.value)
        except ValueError:
            return await interaction.response.send_message("❌ Định dạng giá không hợp lệ! Ví dụ: `165k`, `0`, `50000`...", ephemeral=True)

        guild = interaction.guild
        val = self.item_input.value.strip()
        ch_obj = None

        m_id = re.search(r"<#(\d+)>", val)
        if m_id:
            ch_obj = guild.get_channel(int(m_id.group(1)))
        elif val.isdigit():
            ch_obj = guild.get_channel(int(val))
        else:
            clean_name = val.replace("#", "").strip().lower()
            ch_obj = discord.utils.get(guild.text_channels, name=clean_name)

        should_create = self.auto_create.value.strip().lower() in ["co", "có", "yes", "y", "1"]
        if not ch_obj and should_create:
            clean_ch_name = re.sub(r"[\s#@:/\\]+", "-", val).strip("-")[:50].lower()
            if not clean_ch_name:
                clean_ch_name = f"acc-{random.randint(100,999)}"
            cat_obj = discord.utils.find(lambda c: "kho" in c.name.lower() or "stock" in c.name.lower(), guild.categories)
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=True, send_messages=False, read_message_history=True),
                guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
            }
            try:
                ch_obj = await guild.create_text_channel(name=clean_ch_name, category=cat_obj, overwrites=overwrites)
                info_embed = discord.Embed(
                    title=f"📦 THÔNG TIN TÀI KHOẢN: #{clean_ch_name}",
                    description=(
                        f"┃ ➡️ **Danh mục:** 🎮 `{self.cat_input.value.upper()}`\n"
                        f"┃ ➡️ **Đơn giá:** 💎 **`{format_vnd(price)}`**\n"
                        f"┃ ➡️ **Tình trạng:** ✅ *Sẵn sàng giao dịch*\n\n"
                        f"👉 Quý khách muốn mua hãy gõ `>createticket` hoặc bấm nút mua tại bảng `>stock`!"
                    ),
                    color=0x57F287,
                )
                await ch_obj.send(embed=info_embed)
            except Exception:
                pass

        ch_id = ch_obj.id if ch_obj else 0
        ch_name = ch_obj.name if ch_obj else val
        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO store_stocks (guild_id, category, price, item_name, item_channel, channel_id, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'available', ?)
                """,
                (guild.id, self.cat_input.value.strip(), price, ch_name, ch_name, ch_id, now_str),
            )
            conn.commit()

        await refresh_persistent_stock_panel(guild)
        await interaction.response.send_message(
            f"✅ Đã thêm **{ch_obj.mention if ch_obj else f'#{ch_name}'}** ({format_vnd(price)}) vào danh mục **{self.cat_input.value.upper()}**!",
            ephemeral=True,
        )


class HoldStockModal(ui.Modal, title="⏳ Giữ Chỗ Tài Khoản / Mặt Hàng"):
    target_input = ui.TextInput(
        label="Tên Kênh hoặc Tag Kênh cần giữ",
        placeholder="VD: #✅-cape-hero hoặc tên kênh",
        required=True,
        max_length=60,
    )
    minutes_input = ui.TextInput(
        label="Thời gian giữ chỗ (Số phút: 5 - 30)",
        default="15",
        required=True,
        max_length=5,
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            mins = int(self.minutes_input.value.strip())
            mins = max(5, min(mins, 60))
        except ValueError:
            return await interaction.response.send_message("❌ Số phút giữ chỗ không hợp lệ!", ephemeral=True)

        val = self.target_input.value.strip()
        guild = interaction.guild
        ch_id = 0
        m_id = re.search(r"<#(\d+)>", val)
        if m_id:
            ch_id = int(m_id.group(1))
        elif val.isdigit():
            ch_id = int(val)
        else:
            clean = val.replace("#", "").strip().lower()
            ch = discord.utils.get(guild.text_channels, name=clean)
            if ch:
                ch_id = ch.id

        now_ts = int(time.time())
        until_ts = now_ts + (mins * 60)

        with get_db() as conn:
            if ch_id:
                row = conn.execute(
                    "SELECT * FROM store_stocks WHERE guild_id = ? AND channel_id = ? AND status = 'available'",
                    (guild.id, ch_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM store_stocks WHERE guild_id = ? AND (item_name LIKE ? OR item_channel LIKE ?) AND status = 'available'",
                    (guild.id, f"%{val}%", f"%{val}%"),
                ).fetchone()

            if not row:
                return await interaction.response.send_message(
                    "❌ Không tìm thấy món hàng còn trống khớp với yêu cầu!", ephemeral=True
                )

            conn.execute(
                "UPDATE store_stocks SET status = 'holding', hold_until = ?, holder_id = ? WHERE id = ?",
                (until_ts, interaction.user.id, row["id"]),
            )
            conn.commit()

        target_ch = guild.get_channel(row["channel_id"]) if row["channel_id"] else None
        if target_ch and not target_ch.name.startswith("⏳-"):
            try:
                await target_ch.edit(name=f"⏳-{target_ch.name.replace('✅-', '')}")
            except Exception:
                pass

        await refresh_persistent_stock_panel(guild)
        await interaction.response.send_message(
            f"⏳ Đã giữ chỗ thành công cho bạn trong vòng **{mins} phút**! Vui lòng tạo Ticket để thanh toán trước khi hết hạn.",
            ephemeral=True,
        )


class StockControlView(ui.View):
    """Persistent View cho bảng tồn kho >stock chuẩn Cookie Store (Đầy đủ chức năng tương tác)."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="🛒 Mua Ngay / Tạo Ticket",
        style=discord.ButtonStyle.success,
        custom_id="store:stock_buy_ticket",
        row=0,
    )
    async def buy_ticket(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(TicketCreateModal())

    @ui.button(
        label="🔄 Cập Nhật Kho",
        style=discord.ButtonStyle.secondary,
        custom_id="store:stock_refresh",
        row=0,
    )
    async def refresh_stock(self, interaction: discord.Interaction, button: ui.Button):
        embed = render_stock_embed(interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self)

    @ui.button(
        label="💳 Xem VietQR",
        style=discord.ButtonStyle.primary,
        custom_id="store:stock_qr",
        row=0,
    )
    async def show_qr(self, interaction: discord.Interaction, button: ui.Button):
        settings = get_guild_settings(interaction.guild_id)
        qr_url = build_vietqr_url(
            settings["bank_code"], settings["account_no"], settings["account_name"], 0, f"MUA HANG {interaction.user.name}"
        )
        embed = discord.Embed(
            title="💳 THÔNG TIN THANH TOÁN STORE",
            description=(
                f"```text\n"
                f"Ngân hàng : {settings['bank_code']}\n"
                f"Số TK     : {settings['account_no']}\n"
                f"Chủ TK    : {settings['account_name']}\n"
                f"```"
            ),
            color=COLOR_CYAN,
        )
        embed.set_image(url=qr_url)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(
        label="➕ Thêm Món Vào Kho",
        style=discord.ButtonStyle.success,
        custom_id="store:stock_add_btn",
        row=1,
    )
    async def add_stock_btn(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.user.guild_permissions.manage_messages:
            return await interaction.response.send_message("❌ Chỉ Staff / Admin mới có quyền thêm hàng vào kho!", ephemeral=True)
        await interaction.response.send_modal(AddStockModal())

    @ui.button(
        label="⏳ Giữ Chỗ Acc",
        style=discord.ButtonStyle.secondary,
        custom_id="store:stock_hold_btn",
        row=1,
    )
    async def hold_stock_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(HoldStockModal())


@tasks.loop(minutes=1)
async def auto_check_stock_holds():
    """Tự động kiểm tra và giải phóng các tài khoản giữ chỗ đã hết hạn."""
    now_ts = int(time.time())
    with get_db() as conn:
        expired = conn.execute(
            "SELECT * FROM store_stocks WHERE status = 'holding' AND hold_until > 0 AND hold_until <= ?",
            (now_ts,),
        ).fetchall()
        if expired:
            conn.execute(
                "UPDATE store_stocks SET status = 'available', hold_until = 0, holder_id = 0 WHERE status = 'holding' AND hold_until > 0 AND hold_until <= ?",
                (now_ts,),
            )
            conn.commit()

    for item in expired:
        guild = bot.get_guild(item["guild_id"])
        if guild:
            ch = guild.get_channel(item["channel_id"]) if item["channel_id"] else None
            if ch and ch.name.startswith("⏳-"):
                try:
                    await ch.edit(name=ch.name.replace("⏳-", ""))
                except Exception:
                    pass
            await refresh_persistent_stock_panel(guild)


# --- 6. HỆ THỐNG GIVEAWAY ĐƠN GIẢN, DỄ CHỈNH CONFIG FONT/EMOJI & CHỐNG TRÙNG NGƯỜI TRÚNG ---
GIVEAWAY_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "giveaway_config.json")

DEFAULT_GIVEAWAY_CONFIG = {
    "style_mode": "mkbot",
    "entry_mode": "reaction",
    "font_style": "normal",
    "_font_style_options": "normal | bold_sans (𝗔𝗕𝗖) | small_caps (ᴀʙᴄ) | monospace (𝚊𝚋𝚌)",
    "color": "#2B2D31",
    "ended_color": "#2B2D31",
    "button_style": "secondary",
    "emojis": {
        "header": "",
        "bullet": "·",
        "prize": "",
        "gift": "<a:gift:1514162401442791427>",
        "join": "<:User_ID:1538452605309689976>",
        "clock": "<a:clock:1525734822180552785>",
        "host": "<a:aDecorate_Star:1526884229688983592>",
        "winners": "<:user:1535343261454041098>",
        "announce": "<a:ga:1532424897710522368>",
        "error": "<:icon_no:1543662184335147038>",
        "time": "<a:clock:1525734822180552785>",
        "entries": "",
        "button": "",
    },
    "texts": {
        "content_header": "# ⊹ ⋆˚࿔ G I V E A W A Y 𝜗𝜚˚⋆ ⊹",
        "title": "**{prize}**",
        "ended_title": "**{prize}**",
        "reroll_title": "Giveaway · Reroll",
        "button_label": "Tham gia",
        "body_template": "{join_emoji} Nhấn vào {gift_emoji} để tham gia\n{clock_emoji} Đếm ngược: {end_time}\n{host_emoji} Tổ chức bởi: {host}",
        "ended_template": "{join_emoji} **Giveaway đã kết thúc!**\n{clock_emoji} Trạng thái: **Đã kết thúc**\n{host_emoji} Tổ chức bởi: {host}\n\n{winner_emoji} **Người chiến thắng:** {winner_mentions}",
        "reroll_embed_template": "{join_emoji} **Giveaway đã kết thúc!**\n{clock_emoji} Trạng thái: **Đã kết thúc**\n{host_emoji} Tổ chức bởi: {host}\n\n{winner_emoji} **Người chiến thắng (Reroll):** {winner_mentions}",
        "footer": "Giveaway với {winners} giải • Kết thúc lúc {end_vn_time}",
        "claim_note": "",
        "banner_url": "",
    },
}

# Branch-2 (mkbot 08.11.26) emoji IDs with cross-guild name lookup & Unicode fallbacks
GIVEAWAY_MKBOT_EMOJI_META: Dict[str, Tuple[int, Tuple[str, ...], str]] = {
    "gift":     (1514162401442791427, ("gift", "giveaway", "ga"), "🎁"),
    "join":     (1538452605309689976, ("user_id", "arrow2", "arrow", "join"), "🎟️"),
    "clock":    (1525734822180552785, ("clock", "time", "timer"), "⏰"),
    "host":     (1526884229688983592, ("adecorate_star", "star", "crown", "host"), "✨"),
    "winners":  (1535343261454041098, ("user", "champion", "trophy", "winner"), "🏆"),
    "announce": (1532424897710522368, ("ga", "tada", "party", "gift"), "🎉"),
    "error":    (1543662184335147038, ("icon_no", "no", "cross", "error"), "❌"),
}

_FINISHING_GIVEAWAYS: set[int] = set()


_GIVEAWAY_TO_GLOBAL_ICON_KEY: Dict[str, str] = {
    "gift": "gift",
    "join": "user_id",
    "clock": "clock",
    "host": "star",
    "winners": "user",
    "announce": "ga",
    "error": "no",
}

_BRANCH2_DEFAULT_EMOJI_IDS: set[int] = {
    meta[0] for meta in GIVEAWAY_MKBOT_EMOJI_META.values() if meta[0]
}


def _resolve_giveaway_emoji(guild: Optional[discord.Guild], cfg: dict, key: str) -> str:
    """
    Resolve Giveaway emoji with full admin customizability across all servers:
      1) Explicit value in giveaway_config.json (never drops user's custom emoji; skips inaccessible Branch-2 default placeholder IDs)
      2) Per-guild Global UI Icon Pack override (SQLite guild_ui_configs key='ui_icons')
      3) Accessible Branch-2 ID -> Guild matching emoji -> Clean Unicode fallback
    """
    em_map = (cfg or {}).get("emojis", {}) or {}
    raw = str(em_map.get(key) or "").strip()
    by_id, by_name = _build_emoji_registry(guild)
    pref_id, pref_names, uni_fb = GIVEAWAY_MKBOT_EMOJI_META.get(key, (0, (), ""))

    if raw:
        if raw.lower() in ("off", "none", "null"):
            return ""
        m = _CUSTOM_EMOJI_TOKEN_RE.fullmatch(raw)
        if m:
            eid = int(m.group(3))
            if eid in by_id:
                rname, ranim = by_id[eid]
                return f"<{'a' if (ranim or m.group(1)) else ''}:{rname}:{eid}>"
            # If this is NOT a legacy Branch-2 default placeholder ID, honor the user's explicit custom emoji!
            if eid not in _BRANCH2_DEFAULT_EMOJI_IDS:
                return raw
            # Otherwise fall through to Global Icon Pack / current server match
        elif re.fullmatch(r":([A-Za-z0-9_~-]{1,32}):", raw):
            hit = by_name.get(raw.strip(":").lower())
            if hit:
                return f"<{'a' if hit[2] else ''}:{hit[0]}:{hit[1]}>"
        elif raw.isdigit() and 15 <= len(raw) <= 25:
            eid = int(raw)
            if eid in by_id:
                rname, ranim = by_id[eid]
                return f"<{'a' if ranim else ''}:{rname}:{raw}>"
        else:
            return raw

    # Priority 2: Check Per-Guild Global UI Icon Pack override (SQLite)
    global_key = _GIVEAWAY_TO_GLOBAL_ICON_KEY.get(key)
    if global_key:
        try:
            from core.ui_theme import load_custom_icons, _resolve_raw_override
            gid = getattr(guild, "id", 0) if guild is not None else 0
            overrides = load_custom_icons(DB_PATH, gid)
            if global_key in overrides:
                resolved_ov = _resolve_raw_override(overrides[global_key], by_id, by_name)
                if resolved_ov is not None:
                    return resolved_ov
        except Exception:
            pass

    # Priority 3: Accessible Branch-2 ID -> Server name match -> Unicode fallback
    if pref_id and pref_id in by_id:
        rname, ranim = by_id[pref_id]
        return f"<{'a' if ranim else ''}:{rname}:{pref_id}>"

    for pname in pref_names:
        hit = by_name.get(pname)
        if hit:
            return f"<{'a' if hit[2] else ''}:{hit[0]}:{hit[1]}>"

    return uni_fb


def _resolve_giveaway_reaction_emoji(
    guild: Optional[discord.Guild], cfg: Optional[dict] = None
) -> Tuple[Any, str]:
    """Return (emoji_obj_for_add_reaction, display_text_for_embed) with safe fallback."""
    cfg_use = cfg if isinstance(cfg, dict) else load_giveaway_config()
    disp = _resolve_giveaway_emoji(guild, cfg_use, "gift") or "🎁"
    emoji_obj = parse_discord_emoji(disp, guild) or disp
    return emoji_obj, disp


def _is_matching_giveaway_reaction(
    payload_emoji: Any,
    stored_react_emoji: str,
    guild: Optional[discord.Guild] = None,
) -> bool:
    """Check whether a raw reaction emoji matches the Giveaway's configured reaction emoji."""
    if payload_emoji is None:
        return False
    p_id = getattr(payload_emoji, "id", None)
    p_name = str(getattr(payload_emoji, "name", "") or "").strip()
    p_str = str(payload_emoji).strip()

    stored = (stored_react_emoji or "").strip()
    if stored:
        m = _CUSTOM_EMOJI_TOKEN_RE.fullmatch(stored)
        if m:
            return p_id is not None and int(p_id) == int(m.group(3))
        if stored.isdigit() and 15 <= len(stored) <= 25:
            return p_id is not None and int(p_id) == int(stored)
        return p_str == stored or p_name == stored

    if p_id is not None and int(p_id) == 1514162401442791427:
        return True
    cfg = load_giveaway_config()
    cur_disp = _resolve_giveaway_emoji(guild, cfg, "gift")
    m_cur = _CUSTOM_EMOJI_TOKEN_RE.fullmatch(cur_disp)
    if m_cur and p_id is not None and int(p_id) == int(m_cur.group(3)):
        return True
    return p_str in (cur_disp, "🎁", "🎉") or p_name in ("🎁", "🎉")


async def _sync_giveaway_reactions_to_db(
    msg: Optional[discord.Message],
    message_id: int,
    stored_react_emoji: str,
    guild: Optional[discord.Guild] = None,
) -> bool:
    """Synchronize live Discord reactions on a reaction-mode giveaway into giveaway_entries."""
    if not msg or not getattr(msg, "reactions", None):
        return False
    matched_reaction = None
    for react in msg.reactions:
        if _is_matching_giveaway_reaction(react.emoji, stored_react_emoji, guild):
            matched_reaction = react
            break
    if matched_reaction is None:
        return False

    live_user_ids: list[int] = []
    try:
        async for user in matched_reaction.users(limit=None):
            if not getattr(user, "bot", False):
                live_user_ids.append(int(user.id))
    except Exception:
        return False

    with get_db() as conn:
        conn.execute("DELETE FROM giveaway_entries WHERE message_id = ?", (message_id,))
        for uid in dict.fromkeys(live_user_ids):
            conn.execute(
                "INSERT OR IGNORE INTO giveaway_entries (message_id, user_id) VALUES (?, ?)",
                (message_id, uid),
            )
        conn.commit()
    return True


def _format_vn_end_time(end_ts: int) -> str:
    """Format UNIX timestamp as 'HH:MM ngày DD/MM/YYYY' in GMT+7 (matching branch 2)."""
    dt = datetime.fromtimestamp(int(end_ts), tz=VN_TZ)
    return dt.strftime("%H:%M ngày %d/%m/%Y")


def load_giveaway_config() -> dict:
    """Đọc cấu hình Giveaway từ config/giveaway_config.json (tự tạo nếu chưa có)."""
    os.makedirs(os.path.dirname(GIVEAWAY_CONFIG_PATH), exist_ok=True)
    if not os.path.exists(GIVEAWAY_CONFIG_PATH):
        try:
            with open(GIVEAWAY_CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_GIVEAWAY_CONFIG, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        return json.loads(json.dumps(DEFAULT_GIVEAWAY_CONFIG))

    try:
        with open(GIVEAWAY_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = json.loads(json.dumps(DEFAULT_GIVEAWAY_CONFIG))
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, dict) and isinstance(merged.get(k), dict):
                    merged[k].update(v)
                else:
                    merged[k] = v
        return merged
    except Exception:
        return json.loads(json.dumps(DEFAULT_GIVEAWAY_CONFIG))


def save_giveaway_config(cfg: dict):
    os.makedirs(os.path.dirname(GIVEAWAY_CONFIG_PATH), exist_ok=True)
    with open(GIVEAWAY_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def apply_giveaway_font(text: str, style: str = "normal") -> str:
    """Biến đổi font chữ tiêu đề/nhãn Giveaway theo cấu hình trong giveaway_config.json."""
    style = (style or "normal").strip().lower()
    if style == "normal" or not text:
        return text

    normal_chars = string.ascii_uppercase + string.ascii_lowercase + string.digits
    if style == "bold_sans":
        bold_chars = "𝗔𝗕𝗖𝗗𝗘𝗙𝗚𝗛𝗜𝗝𝗞𝗟𝗠𝗡𝗢𝗣𝗤𝗥𝗦𝗧𝗨𝗩𝗪𝗫𝗬𝗭𝗮𝗯𝗰𝗱𝗲𝗳𝗴𝗵𝗶𝗷𝗸𝗹𝗺𝗻𝗼𝗽𝗾𝗿𝘀𝘁𝘂𝘃𝘄𝘅𝘆𝘇𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵"
        trans = str.maketrans(normal_chars, bold_chars)
        return text.translate(trans)
    elif style == "monospace":
        mono_chars = "𝙰𝙱𝙲𝙳𝙴𝙵𝙶𝙷𝙸𝙹𝙺𝙻𝙼𝙽𝙾𝙿𝚀𝚁𝚂𝚃𝚄𝚅𝚆𝚇𝚈𝚉𝚊𝚋𝚌𝚍𝚎𝚏𝚐𝚑𝚒𝚓𝚔𝚕𝚖𝚗𝚘𝚙𝚚𝚛𝚜𝚝𝚞𝚟𝚠𝚡𝚢𝚣𝟶𝟷𝟸𝟹𝟺𝟻𝟼𝟽𝟾𝟿"
        trans = str.maketrans(normal_chars, mono_chars)
        return text.translate(trans)
    elif style == "small_caps":
        sc_map = str.maketrans(
            "abcdefghijklmnopqrstuvwxyz",
            "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
        )
        return text.translate(sc_map)
    return text


def _parse_hex_color(hex_str: str, fallback: int = COLOR_STORE) -> int:
    try:
        clean = str(hex_str or "").strip().lstrip("#")
        if clean.lower().startswith("0x"):
            clean = clean[2:]
        return int(clean, 16)
    except Exception:
        return fallback


def build_giveaway_embed(
    guild: Optional[discord.Guild],
    prize: str,
    winners_count: int,
    host_id: int,
    end_ts: int,
    entries_count: int,
    is_ended: bool = False,
    winner_ids: Optional[list[int]] = None,
    is_reroll: bool = False,
    host_user: Optional[discord.abc.User] = None,
    gift_emoji_override: Optional[str] = None,
) -> discord.Embed:
    """Tạo Embed Giveaway chuẩn Cơ sở 2 (mkbot 08.11.26) hỗ trợ đa server & tùy chỉnh qua giveaway_config.json."""
    cfg = load_giveaway_config()
    font_style = cfg.get("font_style", "normal")
    em = cfg.get("emojis", {}) or {}
    tx = cfg.get("texts", {}) or {}
    re_em = lambda s: replace_custom_emoji_shortcodes(guild, str(s or ""))

    def _e_raw(key: str) -> str:
        return re_em(em.get(key, "")).strip()

    e_head = _e_raw("header")
    e_gift = (gift_emoji_override or "").strip() or _resolve_giveaway_emoji(guild, cfg, "gift")
    e_join = _resolve_giveaway_emoji(guild, cfg, "join")
    e_clock = _resolve_giveaway_emoji(guild, cfg, "clock")
    e_host = _resolve_giveaway_emoji(guild, cfg, "host")
    e_winner = _resolve_giveaway_emoji(guild, cfg, "winners")

    prize_formatted = re_em(prize)
    end_vn_time = _format_vn_end_time(end_ts)
    win_str = (
        ", ".join(f"<@{uid}>" for uid in (winner_ids or []))
        if winner_ids
        else "Không có ai tham gia!"
    )
    claim_note = re_em(tx.get("claim_note", "")).strip()

    tpl_vars = {
        "prize": prize_formatted,
        "winners": winners_count,
        "host": f"<@{host_id}>",
        "end_time": f"<t:{int(end_ts)}:R>",
        "end_date": f"<t:{int(end_ts)}:F>",
        "end_vn_time": end_vn_time,
        "entries": entries_count,
        "winner_mentions": win_str,
        "claim_note": claim_note,
        "bullet": _e_raw("bullet") or "·",
        "gift_emoji": e_gift,
        "join_emoji": e_join,
        "clock_emoji": e_clock,
        "host_emoji": e_host,
        "winner_emoji": e_winner,
        "prize_emoji": _e_raw("prize"),
        "winners_emoji": e_winner,
        "time_emoji": e_clock,
        "entries_emoji": _e_raw("entries"),
    }

    raw_title_tpl = (
        (tx.get("ended_title") or "**{prize}**")
        if is_ended
        else (tx.get("title") or "**{prize}**")
    )
    rendered_title = re_em(_render_safe_template(str(raw_title_tpl), tpl_vars)).strip()
    styled_title = apply_giveaway_font(rendered_title, font_style)
    color_val = _parse_hex_color(
        cfg.get("ended_color" if is_ended else "color", "#2B2D31"),
        0x2B2D31,
    )

    if not is_ended:
        default_body = (
            "{join_emoji} Nhấn vào {gift_emoji} để tham gia\n"
            "{clock_emoji} Đếm ngược: {end_time}\n"
            "{host_emoji} Tổ chức bởi: {host}"
        )
        tpl = str(tx.get("body_template") or "").strip() or default_body
        desc = re_em(_render_safe_template(tpl, tpl_vars)).strip()
    elif is_reroll:
        default_reroll = (
            "{join_emoji} **Giveaway đã kết thúc!**\n"
            "{clock_emoji} Trạng thái: **Đã kết thúc**\n"
            "{host_emoji} Tổ chức bởi: {host}\n\n"
            "{winner_emoji} **Người chiến thắng (Reroll):** {winner_mentions}"
        )
        tpl = str(tx.get("reroll_embed_template") or "").strip() or default_reroll
        desc = re_em(_render_safe_template(tpl, tpl_vars)).strip()
    else:
        default_ended = (
            "{join_emoji} **Giveaway đã kết thúc!**\n"
            "{clock_emoji} Trạng thái: **Đã kết thúc**\n"
            "{host_emoji} Tổ chức bởi: {host}\n\n"
            "{winner_emoji} **Người chiến thắng:** {winner_mentions}"
        )
        tpl = str(tx.get("ended_template") or "").strip() or default_ended
        desc = re_em(_render_safe_template(tpl, tpl_vars)).strip()
        if claim_note and "{claim_note}" not in tpl:
            desc = f"{desc}\n{claim_note}".strip()

    embed = discord.Embed(
        title=f"{e_head} {styled_title}".strip()[:256],
        description=desc[:4096],
        color=color_val,
    )

    # Branch-2 Author (Guild Name + Guild Icon)
    if guild is not None:
        g_icon = guild.icon.url if getattr(guild, "icon", None) else None
        embed.set_author(name=guild.name[:256], icon_url=g_icon)

    # Branch-2 Thumbnail (Host Avatar)
    resolved_host = host_user
    if resolved_host is None and guild is not None and host_id:
        resolved_host = guild.get_member(int(host_id))
    if resolved_host is None and host_id:
        try:
            resolved_host = bot.get_user(int(host_id))
        except Exception:
            resolved_host = None
    if resolved_host is not None and getattr(resolved_host, "display_avatar", None):
        embed.set_thumbnail(url=resolved_host.display_avatar.url)

    banner_url = str(tx.get("banner_url") or "").strip()
    if banner_url.startswith(("http://", "https://")):
        embed.set_image(url=banner_url)

    # Branch-2 Footer (with Bot Avatar Icon)
    footer_tpl = str(tx.get("footer") or "").strip()
    if footer_tpl:
        footer_text = re_em(_render_safe_template(footer_tpl, tpl_vars)).strip()
        bot_icon = (
            bot.user.display_avatar.url
            if getattr(bot, "user", None) and getattr(bot.user, "display_avatar", None)
            else None
        )
        embed.set_footer(
            text=apply_giveaway_font(footer_text, font_style)[:2048],
            icon_url=bot_icon,
        )
    return embed


async def launch_giveaway_message(
    guild: discord.Guild,
    channel: discord.abc.Messageable,
    host: discord.abc.User,
    prize: str,
    winners_count: int,
    duration_sec: int,
    cfg: Optional[dict] = None,
) -> discord.Message:
    """Đăng một tin nhắn Giveaway chuẩn Cơ sở 2 (hỗ trợ Reaction mặc định hoặc Button), tự lưu SQLite."""
    cfg_use = cfg if isinstance(cfg, dict) else load_giveaway_config()
    entry_mode = str(cfg_use.get("entry_mode") or "reaction").strip().lower()
    if entry_mode not in ("reaction", "button"):
        entry_mode = "reaction"

    now_ts = int(time.time())
    end_ts = now_ts + int(duration_sec)
    react_emoji_obj, react_emoji_disp = _resolve_giveaway_reaction_emoji(guild, cfg_use)

    embed = build_giveaway_embed(
        guild=guild,
        prize=prize,
        winners_count=winners_count,
        host_id=host.id,
        end_ts=end_ts,
        entries_count=0,
        is_ended=False,
        host_user=host,
        gift_emoji_override=react_emoji_disp,
    )

    content_header = replace_custom_emoji_shortcodes(
        guild, str((cfg_use.get("texts") or {}).get("content_header") or "")
    ).strip()

    if entry_mode == "button":
        msg = await channel.send(
            content=content_header or None,
            embed=embed,
            view=GiveawayView(guild),
        )
        stored_react = ""
    else:
        msg = await channel.send(
            content=content_header or None,
            embed=embed,
        )
        stored_react = react_emoji_disp
        try:
            await msg.add_reaction(react_emoji_obj)
        except Exception:
            # Fallback safely to 🎉 if custom emoji is inaccessible on this guild
            stored_react = "🎉"
            try:
                await msg.add_reaction("🎉")
                fallback_embed = build_giveaway_embed(
                    guild=guild,
                    prize=prize,
                    winners_count=winners_count,
                    host_id=host.id,
                    end_ts=end_ts,
                    entries_count=0,
                    is_ended=False,
                    host_user=host,
                    gift_emoji_override="🎉",
                )
                await msg.edit(embed=fallback_embed)
            except Exception:
                pass

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO giveaways (message_id, guild_id, channel_id, prize, winners_count, end_time, is_ended, host_id, winner_ids, entry_mode, react_emoji)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, '', ?, ?)
            """,
            (
                msg.id,
                guild.id,
                channel.id,
                prize,
                winners_count,
                end_ts,
                host.id,
                entry_mode,
                stored_react,
            ),
        )
        conn.commit()
    return msg


def _parse_winner_ids_str(raw_str: str) -> list[int]:
    if not raw_str:
        return []
    res = []
    for tok in str(raw_str).split(","):
        tok = tok.strip()
        if tok.isdigit():
            uid = int(tok)
            if uid not in res:
                res.append(uid)
    return res


def _serialize_winner_ids(uids: list[int]) -> str:
    unique_uids = list(dict.fromkeys(int(u) for u in uids if u))
    return ",".join(str(u) for u in unique_uids)


class GiveawayView(ui.View):
    """Persistent View cho Giveaway Lowkey: Hỗ trợ bỏ trống emoji hoặc gắn Custom Server Emoji + Style nút."""
    def __init__(self, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        cfg = load_giveaway_config()
        btn_label = str(cfg.get("texts", {}).get("button_label") or "Tham gia")[:80]
        btn_emoji = str(cfg.get("emojis", {}).get("button") or "").strip()
        style_map = {
            "secondary": discord.ButtonStyle.secondary,
            "primary": discord.ButtonStyle.primary,
            "success": discord.ButtonStyle.success,
            "danger": discord.ButtonStyle.danger,
        }
        self.enter_giveaway.style = style_map.get(str(cfg.get("button_style") or "secondary").lower(), discord.ButtonStyle.secondary)
        self.enter_giveaway.label = btn_label
        self.enter_giveaway.emoji = parse_discord_emoji(btn_emoji, guild) if btn_emoji else None

    @ui.button(
        label="Tham gia",
        style=discord.ButtonStyle.secondary,
        custom_id="store:giveaway_enter",
    )
    async def enter_giveaway(self, interaction: discord.Interaction, button: ui.Button):
        msg_id = interaction.message.id
        with get_db() as conn:
            gw = conn.execute("SELECT * FROM giveaways WHERE message_id = ?", (msg_id,)).fetchone()
            if not gw:
                return await interaction.response.send_message("⚠️ Sự kiện Giveaway này không còn tồn tại.", ephemeral=True)
            if gw["is_ended"]:
                return await interaction.response.send_message("⏰ Sự kiện Giveaway này đã kết thúc.", ephemeral=True)

            already = conn.execute(
                "SELECT * FROM giveaway_entries WHERE message_id = ? AND user_id = ?",
                (msg_id, interaction.user.id),
            ).fetchone()

            if already:
                conn.execute(
                    "DELETE FROM giveaway_entries WHERE message_id = ? AND user_id = ?",
                    (msg_id, interaction.user.id),
                )
                conn.commit()
                cnt = conn.execute("SELECT COUNT(*) FROM giveaway_entries WHERE message_id = ?", (msg_id,)).fetchone()[0]
                await interaction.response.send_message(f"👋 Đã hủy tham gia Giveaway. (Hiện có `{cnt}` người tham gia)", ephemeral=True)
            else:
                conn.execute(
                    "INSERT INTO giveaway_entries (message_id, user_id) VALUES (?, ?)",
                    (msg_id, interaction.user.id),
                )
                conn.commit()
                cnt = conn.execute("SELECT COUNT(*) FROM giveaway_entries WHERE message_id = ?", (msg_id,)).fetchone()[0]
                await interaction.response.send_message(f"✅ Đã đăng ký tham gia Giveaway! (Hiện có `{cnt}` người tham gia)", ephemeral=True)

        new_embed = build_giveaway_embed(
            guild=interaction.guild,
            prize=gw["prize"],
            winners_count=gw["winners_count"],
            host_id=gw["host_id"],
            end_ts=gw["end_time"],
            entries_count=cnt,
            is_ended=False,
        )
        try:
            await interaction.message.edit(embed=new_embed, view=GiveawayView(interaction.guild))
        except Exception:
            pass


GIVEAWAY_ODDS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "giveaway_odds.json")


def _load_all_giveaway_odds() -> Dict[str, Any]:
    try:
        with open(GIVEAWAY_ODDS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        return {}


def _save_all_giveaway_odds(data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(GIVEAWAY_ODDS_FILE), exist_ok=True)
    tmp = GIVEAWAY_ODDS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, GIVEAWAY_ODDS_FILE)


def load_giveaway_odds(guild_id: int) -> Dict[str, Any]:
    """Đọc cấu hình cơ cấu / tăng tỉ lệ trúng Giveaway theo Role hoặc Người chơi."""
    all_d = _load_all_giveaway_odds()
    raw = all_d.get(str(guild_id))
    cfg = {"enabled": True, "stack_mode": "sum", "rules": []}
    if isinstance(raw, dict):
        cfg["enabled"] = bool(raw.get("enabled", True))
        sm = str(raw.get("stack_mode") or "sum").strip().lower()
        cfg["stack_mode"] = sm if sm in ("sum", "max") else "sum"
        if isinstance(raw.get("rules"), list):
            cfg["rules"] = raw["rules"]
    return cfg


def save_giveaway_odds(guild_id: int, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Chuẩn hóa và lưu cấu hình tỉ lệ Giveaway cho từng server."""
    sm = str(raw.get("stack_mode") or "sum").strip().lower()
    if sm not in ("sum", "max"):
        sm = "sum"
    clean_rules: List[Dict[str, Any]] = []
    for r in (raw.get("rules") or [])[:50]:
        if not isinstance(r, dict):
            continue
        ttype = str(r.get("target_type") or "role").strip().lower()
        if ttype not in ("role", "user"):
            continue
        tid = re.sub(r"\D+", "", str(r.get("target_id") or ""))
        if not tid:
            continue
        mode = str(r.get("mode") or "boost").strip().lower()
        if mode not in ("boost", "chance"):
            mode = "boost"
        try:
            pct = float(r.get("percent") if r.get("percent") is not None else 50)
        except Exception:
            pct = 50.0
        if mode == "chance":
            pct = max(0.0, min(100.0, pct))
        else:
            pct = max(-100.0, min(10000.0, pct))
        gw_id = re.sub(r"\D+", "", str(r.get("giveaway_id") or "0")) or "0"
        note = str(r.get("note") or "").strip()[:80]
        clean_rules.append({
            "target_type": ttype,
            "target_id": tid,
            "mode": mode,
            "percent": round(pct, 2),
            "giveaway_id": gw_id,
            "note": note,
        })
    saved = {
        "enabled": bool(raw.get("enabled", True)),
        "stack_mode": sm,
        "rules": clean_rules,
    }
    all_d = _load_all_giveaway_odds()
    all_d[str(guild_id)] = saved
    _save_all_giveaway_odds(all_d)
    return saved


def _weighted_pick_one(items: List[Tuple[int, float]]) -> int:
    total = sum(max(0.0, w) for _, w in items)
    if total <= 0:
        return random.choice([uid for uid, _ in items])
    r = random.uniform(0.0, total)
    acc = 0.0
    for uid, w in items:
        acc += max(0.0, w)
        if r <= acc:
            return uid
    return items[-1][0]


def pick_weighted_giveaway_winners(
    guild: Optional[discord.Guild],
    candidate_ids: List[int],
    num_picks: int,
    message_id: int = 0,
    odds_cfg: Optional[Dict[str, Any]] = None,
    member_roles_map: Optional[Dict[int, set]] = None,
) -> List[int]:
    """
    Chọn người chiến thắng Giveaway KHÔNG TRÙNG LẶP theo cơ cấu tỉ lệ (Role & User):
    - mode = 'boost' : cộng thêm +X% vào trọng số cơ bản 100 (VD: +100% = x2 vé, +200% = x3 vé, -100% = 0 vé).
    - mode = 'chance': ấn định trực tiếp xác suất trúng X% (VD: 80% trúng hoặc 100% chắc chắn trúng nếu tham gia).
    """
    if num_picks <= 0 or not candidate_ids:
        return []
    unique_cands = list(dict.fromkeys(int(u) for u in candidate_ids))
    num_picks = min(num_picks, len(unique_cands))

    cfg = odds_cfg if odds_cfg is not None else (load_giveaway_odds(guild.id) if guild else {"enabled": False, "rules": []})
    rules = cfg.get("rules") or []
    if not cfg.get("enabled", True) or not rules:
        return random.sample(unique_cands, num_picks)

    mid_str = str(message_id or 0)
    active_rules = [
        r for r in rules
        if str(r.get("giveaway_id") or "0") in ("", "0", mid_str)
    ]
    if not active_rules:
        return random.sample(unique_cands, num_picks)

    stack_mode = str(cfg.get("stack_mode") or "sum").lower()
    user_profiles: Dict[int, Tuple[float, float]] = {}  # uid -> (weight, target_chance_pct)

    for uid in unique_cands:
        if member_roles_map is not None:
            role_ids = {str(x) for x in member_roles_map.get(uid, set())}
        elif guild is not None:
            mem = guild.get_member(uid)
            role_ids = {str(r.id) for r in getattr(mem, "roles", [])} if mem else set()
        else:
            role_ids = set()

        boost_vals: List[float] = []
        chance_vals: List[float] = []
        uid_str = str(uid)

        for r in active_rules:
            ttype = r.get("target_type")
            tid = str(r.get("target_id") or "")
            matched = (ttype == "user" and tid == uid_str) or (ttype == "role" and tid in role_ids)
            if not matched:
                continue
            pct = float(r.get("percent") or 0.0)
            if r.get("mode") == "chance":
                chance_vals.append(max(0.0, min(100.0, pct)))
            else:
                boost_vals.append(pct)

        if boost_vals:
            if any(v <= -100.0 for v in boost_vals):
                eff_boost = -100.0
            elif stack_mode == "max":
                eff_boost = max(boost_vals)
            else:
                eff_boost = sum(boost_vals)
        else:
            eff_boost = 0.0

        weight = max(0.0, 100.0 + eff_boost)
        target_chance = max(chance_vals) if chance_vals else 0.0
        user_profiles[uid] = (weight, target_chance)

    remaining = list(unique_cands)
    winners: List[int] = []

    for _ in range(num_picks):
        if not remaining:
            break

        # 1. Ưu tiên nhóm ấn định 100% trúng (chắc chắn trúng nếu có tham gia)
        guaranteed = [u for u in remaining if user_profiles[u][1] >= 100.0]
        if guaranteed:
            picked = random.choice(guaranteed)
            winners.append(picked)
            remaining.remove(picked)
            continue

        # 2. Tách nhóm ấn định xác suất (0 < chance < 100) và nhóm thường/boost trọng số
        target_grp = [(u, user_profiles[u][1]) for u in remaining if 0.0 < user_profiles[u][1] < 100.0]
        regular_grp = [(u, user_profiles[u][0]) for u in remaining if user_profiles[u][1] <= 0.0 and user_profiles[u][0] > 0.0]

        if target_grp and regular_grp:
            sum_target_pct = sum(p for _, p in target_grp)
            p_target = min(0.99, sum_target_pct / 100.0)
            if random.random() < p_target:
                picked = _weighted_pick_one(target_grp)
            else:
                picked = _weighted_pick_one(regular_grp)
        elif target_grp:
            picked = _weighted_pick_one(target_grp)
        elif regular_grp:
            picked = _weighted_pick_one(regular_grp)
        else:
            picked = random.choice(remaining)

        winners.append(picked)
        remaining.remove(picked)

    return winners


async def finish_giveaway(message_id: int):
    """Kết thúc giveaway chuẩn Cơ sở 2: đồng bộ reaction, quay số không trùng (có .gboost), xóa reaction, sửa embed & thông báo kênh."""
    mid = int(message_id)
    if mid in _FINISHING_GIVEAWAYS:
        return
    _FINISHING_GIVEAWAYS.add(mid)
    try:
        with get_db() as conn:
            gw = conn.execute("SELECT * FROM giveaways WHERE message_id = ?", (mid,)).fetchone()
            if not gw or gw["is_ended"]:
                return
            gw_dict = dict(gw)

        guild = bot.get_guild(gw_dict["guild_id"])
        channel = guild.get_channel(gw_dict["channel_id"]) if guild else None
        if channel is None and guild is not None:
            try:
                channel = await guild.fetch_channel(gw_dict["channel_id"])
            except Exception:
                channel = None

        msg = None
        if channel is not None:
            try:
                msg = await channel.fetch_message(mid)
            except Exception:
                msg = None

        entry_mode = str(gw_dict.get("entry_mode") or "button").lower()
        react_emoji = str(gw_dict.get("react_emoji") or "")

        # Đồng bộ reaction trực tiếp từ Discord trước khi quay số để không sót người tham gia nếu bot vừa restart
        if entry_mode == "reaction" and msg is not None:
            await _sync_giveaway_reactions_to_db(msg, mid, react_emoji, guild)

        with get_db() as conn:
            gw_recheck = conn.execute("SELECT is_ended FROM giveaways WHERE message_id = ?", (mid,)).fetchone()
            if not gw_recheck or gw_recheck["is_ended"]:
                return
            entries = conn.execute(
                "SELECT DISTINCT user_id FROM giveaway_entries WHERE message_id = ?",
                (mid,),
            ).fetchall()
            candidate_ids = list(dict.fromkeys(r["user_id"] for r in entries))
            winners_count = max(1, int(gw_dict.get("winners_count") or 1))
            num_picks = min(len(candidate_ids), winners_count)
            winner_ids = (
                pick_weighted_giveaway_winners(guild, candidate_ids, num_picks, message_id=mid)
                if num_picks > 0
                else []
            )

            conn.execute(
                "UPDATE giveaways SET is_ended = 1, winner_ids = ? WHERE message_id = ?",
                (_serialize_winner_ids(winner_ids), mid),
            )
            conn.commit()

        if not guild or not channel:
            return

        ended_embed = build_giveaway_embed(
            guild=guild,
            prize=gw_dict["prize"],
            winners_count=winners_count,
            host_id=gw_dict["host_id"],
            end_ts=gw_dict["end_time"],
            entries_count=len(candidate_ids),
            is_ended=True,
            winner_ids=winner_ids,
            gift_emoji_override=react_emoji or None,
        )
        if msg is not None:
            try:
                await msg.clear_reactions()
            except Exception:
                pass
            try:
                await msg.edit(embed=ended_embed, view=None)
            except Exception:
                pass

        cfg = load_giveaway_config()
        tx = cfg.get("texts", {}) or {}
        e_announce = _resolve_giveaway_emoji(guild, cfg, "announce")
        e_err = _resolve_giveaway_emoji(guild, cfg, "error")
        prize_disp = replace_custom_emoji_shortcodes(guild, gw_dict["prize"])
        host_mention = f"<@{gw_dict['host_id']}>" if gw_dict.get("host_id") else "người tổ chức"

        if not winner_ids:
            await channel.send(
                f"{e_err} **Sự kiện Giveaway `{prize_disp}` đã kết thúc nhưng không có người tham gia!**"
            )
            return

        winner_mentions = ", ".join(f"<@{uid}>" for uid in winner_ids)
        claim_note = replace_custom_emoji_shortcodes(guild, str(tx.get("claim_note") or "")).strip()
        extra_note = f"\n*{claim_note}*" if claim_note else ""
        await channel.send(
            f"{e_announce} **Chúc mừng {winner_mentions} đã trúng giải `{prize_disp}` của {host_mention}**{extra_note}"
        )
    finally:
        _FINISHING_GIVEAWAYS.discard(mid)


@tasks.loop(seconds=5)
async def auto_check_giveaways():
    """Quét mỗi 5 giây và tự động kết thúc giveaway khi đến hạn (giống Cơ sở 2)."""
    try:
        now_ts = int(time.time())
        with get_db() as conn:
            rows = conn.execute(
                "SELECT message_id FROM giveaways WHERE is_ended = 0 AND end_time <= ?",
                (now_ts,),
            ).fetchall()

        for r in rows:
            try:
                await finish_giveaway(r["message_id"])
            except Exception as e:
                print(f"⚠️ Lỗi khi tự động kết thúc giveaway {r['message_id']}: {e}")
    except Exception as e:
        print(f"⚠️ Lỗi vòng lặp auto_check_giveaways: {e}")


# --- 7. TIỆN ÍCH VÍ XU & ECONOMY ---
def get_user_balance(guild_id: int, user_id: int) -> int:
    with get_db() as conn:
        row = conn.execute(
            "SELECT balance FROM user_economy WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO user_economy (user_id, guild_id, balance) VALUES (?, ?, 0)",
                (user_id, guild_id),
            )
            conn.commit()
            return 0
        return row["balance"]


def update_user_balance(guild_id: int, user_id: int, delta: int):
    with get_db() as conn:
        get_user_balance(guild_id, user_id)
        conn.execute(
            "UPDATE user_economy SET balance = MAX(0, balance + ?) WHERE guild_id = ? AND user_id = ?",
            (delta, guild_id, user_id),
        )
        conn.commit()


# --- 8. TIỆN ÍCH TÍNH TỔNG CHI TIÊU & TỰ ĐỘNG THĂNG HẠNG ROLE VIP ---
def get_user_total_spent(guild_id: int, user_id: int) -> tuple[int, int]:
    """Tính tổng số tiền đã chi tiêu và tổng số đơn hàng đã mua của người dùng trong Server."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT MAX(0, COALESCE(SUM(amount), 0)) as s,
                   COALESCE(SUM(CASE WHEN amount > 0 THEN 1 ELSE 0 END), 0) as c
            FROM (
                SELECT amount, customer_id, guild_id FROM sales_orders
                UNION ALL
                SELECT amount, customer_id, guild_id FROM store_revenues
            ) WHERE guild_id = ? AND customer_id = ?
            """,
            (guild_id, user_id),
        ).fetchone()
        if row:
            return int(row["s"] or 0), int(row["c"] or 0)
        return 0, 0


def set_user_spending_exact(
    guild_id: int,
    user_id: int,
    total_spent: int,
    orders_count: int = 1,
    staff_id: int = 0,
    item_label: str = "Khôi phục Top Chi Tiêu",
) -> tuple[int, int]:
    """Đặt chính xác tổng chi tiêu & số đơn của 1 thành viên (tương thích 100% với .topspent / .vip / .doanhthu)."""
    safe_spent = max(0, int(total_spent or 0))
    safe_orders = max(1, min(200, int(orders_count or 1))) if safe_spent > 0 else 0
    now_dt = datetime.now(VN_TZ)
    now_str = now_dt.strftime("%H:%M %d/%m/%Y")
    day_str = now_dt.strftime("%Y-%m-%d")
    month_str = now_dt.strftime("%Y-%m")
    actor = int(staff_id or BOT_OWNER_ID or 0)

    with get_db() as conn:
        conn.execute("DELETE FROM sales_orders WHERE guild_id = ? AND customer_id = ?", (guild_id, user_id))
        conn.execute("DELETE FROM store_revenues WHERE guild_id = ? AND customer_id = ?", (guild_id, user_id))
        if safe_spent > 0:
            n = min(safe_orders, safe_spent)
            base = safe_spent // n
            rem = safe_spent % n
            rows = [
                (guild_id, actor, user_id, base + (1 if i < rem else 0), item_label[:120], now_str, day_str, month_str)
                for i in range(n)
            ]
            conn.executemany(
                """
                INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        conn.commit()
    return get_user_total_spent(guild_id, user_id)


def get_guild_spending_leaderboard(guild: discord.Guild) -> list[dict]:
    """Lấy toàn bộ bảng xếp hạng Top Chi Tiêu kèm tên/ID dạng string cho Web Dashboard."""
    rows, _, _, _ = _fetch_leaderboard_data(guild.id, "spent")
    out = []
    for idx, r in enumerate(rows, 1):
        uid = int(r["user_id"])
        mem = guild.get_member(uid)
        out.append({
            "rank": idx,
            "user_id": str(uid),
            "display_name": mem.display_name if mem else f"User {uid}",
            "username": mem.name if mem else "",
            "in_guild": mem is not None,
            "total_spent": int(r["val"] or 0),
            "orders": int(r["extra"] or 0),
        })
    return out


def _norm_member_str(s: str) -> str:
    raw = unicodedata.normalize("NFKC", str(s or "")).strip()
    if raw.startswith("@"):
        raw = raw[1:].strip()
    return re.sub(r"\s+", " ", raw).lower()


def _match_member_for_restore(guild: discord.Guild, entry: dict, used_ids: set[int]) -> tuple[int, str, str]:
    """Khớp 1 dòng Top Chi Tiêu vào Discord member thật theo ID -> exact display/nick/global/name -> ký tự đặc biệt -> substring."""
    raw_uid = str(entry.get("user_id") or "").strip()
    m_id = re.search(r"\b(\d{15,22})\b", raw_uid) or re.search(r"<@!?(\d{15,22})>", str(entry.get("name") or ""))
    if m_id:
        uid = int(m_id.group(1))
        mem = guild.get_member(uid)
        return uid, (mem.display_name if mem else f"<@{uid}>"), "exact_id"

    q_raw = str(entry.get("name") or "").strip()
    if q_raw.startswith("@"):
        q_raw = q_raw[1:].strip()
    q_norm = _norm_member_str(q_raw)

    members = [m for m in guild.members if not m.bot and m.id not in used_ids]

    # 1. Khớp ký tự tượng hình Ai Cập / sói (VD: 𓃠 / 𓃢 / 🐺)
    if entry.get("hieroglyph_wolf"):
        for m in members:
            dn = m.display_name or ""
            if any((0x13000 <= ord(ch) <= 0x1342F) or ch in ("🐺", "🦊", "🐕", "🐾") for ch in dn):
                return m.id, m.display_name, "hieroglyph_wolf"
        fb = int(entry.get("fallback_user_id") or 0)
        if fb:
            mem = guild.get_member(fb)
            return fb, (mem.display_name if mem else f"<@{fb}>"), "fallback_db_id"

    if not q_norm:
        return 0, "", "empty"

    # 2. Khớp tuyệt đối display_name / nick / global_name / username
    for attr in ("display_name", "nick", "global_name", "name"):
        for m in members:
            val = getattr(m, attr, None)
            if val and _norm_member_str(val) == q_norm:
                return m.id, m.display_name, f"exact_{attr}"

    # 3. Khớp sau khi bỏ ký tự dấu câu đầu/cuối
    q_alnum = re.sub(r"[^\w\u00C0-\u1EF9\u3040-\u30FF\u4E00-\u9FFF]+", "", q_norm)
    if len(q_alnum) >= 2:
        alnum_hits = []
        for m in members:
            for attr in ("display_name", "nick", "global_name", "name"):
                val = getattr(m, attr, None)
                if val and re.sub(r"[^\w\u00C0-\u1EF9\u3040-\u30FF\u4E00-\u9FFF]+", "", _norm_member_str(val)) == q_alnum:
                    alnum_hits.append(m)
                    break
        if len(alnum_hits) == 1:
            return alnum_hits[0].id, alnum_hits[0].display_name, "norm_alnum"

    # 4. Khớp chứa chuỗi duy nhất (substring) nếu tên đủ rõ (>= 2 ký tự)
    if len(q_norm) >= 2:
        sub_hits = []
        for m in members:
            hay = " ".join(
                _norm_member_str(getattr(m, a, "") or "")
                for a in ("display_name", "nick", "global_name", "name")
            )
            if q_norm in hay:
                sub_hits.append(m)
        if len(sub_hits) == 1:
            return sub_hits[0].id, sub_hits[0].display_name, "substring"

    # 5. Fallback ID từ DB cũ nếu có
    fb = int(entry.get("fallback_user_id") or 0)
    if fb and fb not in used_ids:
        mem = guild.get_member(fb)
        return fb, (mem.display_name if mem else f"<@{fb}>"), "fallback_id"

    return 0, "", "unmatched"


async def bulk_restore_spending(
    guild: discord.Guild,
    entries: list[dict],
    staff_id: int = 0,
    upgrade_vip: bool = False,
) -> dict:
    """Khôi phục hàng loạt Top Chi Tiêu cho 1 server bằng cách khớp trực tiếp danh sách thành viên thật."""
    if not getattr(guild, "chunked", True):
        try:
            await asyncio.wait_for(guild.chunk(cache=True), timeout=15.0)
        except Exception:
            pass

    used_ids: set[int] = set()
    matched: list[dict] = []
    unmatched: list[dict] = []

    for entry in entries:
        amt = int(entry.get("amount") or 0)
        orders = max(1, int(entry.get("orders") or 1))
        if amt <= 0:
            continue
        uid, label, method = _match_member_for_restore(guild, entry, used_ids)
        if not uid:
            unmatched.append({"name": entry.get("name", ""), "amount": amt, "orders": orders})
            continue
        used_ids.add(uid)
        final_amt, final_orders = set_user_spending_exact(
            guild.id, uid, amt, orders, staff_id=staff_id or BOT_OWNER_ID, item_label="Khôi phục Top Chi Tiêu"
        )
        if upgrade_vip:
            mem = guild.get_member(uid)
            if mem:
                try:
                    await check_and_upgrade_vip_role(guild, mem, notify_channel=None)
                except Exception:
                    pass
        matched.append({
            "name": entry.get("name", label),
            "matched_name": label,
            "user_id": str(uid),
            "amount": final_amt,
            "orders": final_orders,
            "method": method,
        })

    return {
        "guild_id": str(guild.id),
        "guild_name": guild.name,
        "ok_count": len(matched),
        "total": len(matched) + len(unmatched),
        "matched": matched,
        "unmatched": unmatched,
    }


async def _run_pending_top_restore():
    """Chạy đúng 1 lần khi có file data/pending_top_restore.json trên host rồi tự xóa file."""
    pending_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pending_top_restore.json")
    if not os.path.exists(pending_file):
        return
    try:
        await asyncio.sleep(2.0)
        with open(pending_file, "r", encoding="utf-8") as f:
            payload = json.load(f)
        entries = payload.get("entries") or []
        target_gids = {int(x) for x in (payload.get("target_guild_ids") or []) if str(x).isdigit()}
        target_kws = [str(k).lower() for k in (payload.get("target_keywords") or []) if k]
        upgrade_vip = bool(payload.get("upgrade_vip", False))

        if not entries or not bot.guilds:
            return

        # Chọn chính xác guild chứa các thành viên trong ảnh Top Chi Tiêu
        best_guild = None
        best_score = -1
        for g in bot.guilds:
            if not getattr(g, "chunked", True):
                try:
                    await asyncio.wait_for(g.chunk(cache=True), timeout=12.0)
                except Exception:
                    pass
            used: set[int] = set()
            hits = 0
            for e in entries:
                uid, _, meth = _match_member_for_restore(g, e, used)
                if uid and meth not in ("exact_id", "fallback_db_id", "fallback_id"):
                    hits += 1
                    used.add(uid)
            bonus = 0
            if g.id in target_gids:
                bonus += 3
            g_low = (g.name or "").lower()
            if any(kw in g_low for kw in target_kws):
                bonus += 4
            score = hits * 10 + bonus
            print(f"🔎 [TOP RESTORE] Quét server '{g.name}' (ID: {g.id}, {len(g.members)} mem): khớp {hits}/{len(entries)} tên (score={score})")
            if score > best_score:
                best_score = score
                best_guild = g

        if not best_guild:
            return

        report = await bulk_restore_spending(best_guild, entries, staff_id=BOT_OWNER_ID, upgrade_vip=upgrade_vip)
        print(f"💎 [TOP RESTORE] Đã khôi phục {report['ok_count']}/{report['total']} thành viên vào '{best_guild.name}' (ID: {best_guild.id}):")
        for idx, m in enumerate(report["matched"], 1):
            print(f"   #{idx:02d} {m['name']} -> {m['matched_name']} ({m['user_id']}) : {format_vnd(m['amount'])} ({m['orders']} đơn) [{m['method']}]")
        if report["unmatched"]:
            print(f"⚠️ [TOP RESTORE] Chưa khớp {len(report['unmatched'])} mục: {report['unmatched']}")

        try:
            report_path = os.path.join(os.path.dirname(pending_file), "last_top_restore_report.json")
            with open(report_path, "w", encoding="utf-8") as rf:
                json.dump(report, rf, ensure_ascii=False, indent=2)
        except Exception:
            pass

        try:
            os.remove(pending_file)
        except Exception:
            pass
    except Exception as e:
        print(f"⚠️ [TOP RESTORE] Lỗi khôi phục: {e}")


def make_spending_progress_bar(current: int, target: int, length: int = 10) -> str:
    """Tạo thanh tiến độ chi tiêu trực quan đẹp mắt [██████░░░░] 60%."""
    if target <= 0:
        return f"[`{'█' * length}`] **100%**"
    ratio = min(1.0, max(0.0, current / target))
    filled = int(ratio * length)
    bar = "█" * filled + "░" * (length - filled)
    percent = int(ratio * 100)
    return f"[`{bar}`] **{percent}%**"


async def ensure_guild_vip_tiers(guild: discord.Guild):
    """
    Tự động kiểm tra và khởi tạo các mốc Role VIP cho Server nếu chưa có.
    Tìm role có sẵn hoặc tạo mới nếu bot có quyền manage_roles.
    """
    with get_db() as conn:
        tiers = conn.execute(
            "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
            (guild.id,),
        ).fetchall()
        if tiers:
            return tiers

        # Nếu chưa có mốc nào, tự động tạo các Role VIP chuẩn: 50k, 100k, 200k, 500k, 1M, 2M, 5M
        now_str = datetime.now(VN_TZ).strftime("%d/%m/%Y %H:%M")
        for amount, default_name, color in DEFAULT_VIP_TIERS_CONFIG:
            matched_role = discord.utils.find(lambda r: r.name.lower() == default_name.lower(), guild.roles)
            if not matched_role and guild.me.guild_permissions.manage_roles:
                try:
                    matched_role = await guild.create_role(
                        name=default_name,
                        color=color,
                        hoist=True,
                        reason="Tự động tạo Role VIP cho hệ thống chi tiêu",
                    )
                except Exception as e:
                    print(f"⚠️ Không thể tạo role {default_name}: {e}")

            if matched_role:
                conn.execute(
                    """
                    INSERT INTO vip_tiers (guild_id, tier_name, required_spent, role_id, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (guild.id, matched_role.name, amount, matched_role.id, now_str),
                )
        conn.commit()

        tiers = conn.execute(
            "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
            (guild.id,),
        ).fetchall()
        return tiers


async def check_and_upgrade_vip_role(guild: discord.Guild, member: discord.Member, notify_channel: discord.TextChannel = None) -> list:
    """
    Tự động kiểm tra tổng chi tiêu của khách hàng.
    Phân biệt chính xác từng mốc VIP: Tự động trao Role mốc cao nhất đạt được,
    và thu hồi các Role VIP mốc thấp hơn để thành viên có đúng 1 danh hiệu VIP tương xứng!
    """
    if not isinstance(member, discord.Member):
        fetched = guild.get_member(member.id)
        if not fetched:
            try:
                fetched = await guild.fetch_member(member.id)
            except Exception:
                fetched = None
        if fetched:
            member = fetched
        else:
            return []

    total_spent, _ = get_user_total_spent(guild.id, member.id)

    # Đảm bảo server đã có các mốc VIP (nếu chưa có thì tự động tạo)
    tiers = await ensure_guild_vip_tiers(guild)
    if not tiers:
        if notify_channel:
            await notify_channel.send(
                "💡 Server chưa thiết lập mốc Role VIP nào! Admin hãy gõ lệnh `>setupviproles` để tự động tạo trọn bộ Role VIP (50k - 5M)."
            )
        return []

    # Tìm mốc VIP cao nhất mà khách hàng đạt được
    highest_tier = None
    for tier in tiers:
        role = guild.get_role(tier["role_id"])
        # Nếu role bị xóa trên Discord nhưng mốc vẫn còn trong DB, tự động tìm lại hoặc tạo lại
        if not role:
            role = discord.utils.find(lambda r: r.name.lower() == tier["tier_name"].lower(), guild.roles)
            if not role and guild.me.guild_permissions.manage_roles:
                try:
                    target_color = get_vip_color_by_amount(tier["required_spent"])
                    role = await guild.create_role(
                        name=tier["tier_name"],
                        color=target_color,
                        hoist=True,
                        reason="Tự động tái tạo Role VIP bị thiếu",
                    )
                except Exception:
                    role = None
            if role:
                with get_db() as conn:
                    conn.execute("UPDATE vip_tiers SET role_id = ? WHERE id = ?", (role.id, tier["id"]))
                    conn.commit()

        if role and total_spent >= tier["required_spent"]:
            highest_tier = (tier, role)

    if not highest_tier:
        return []

    target_tier, target_role = highest_tier

    # Kiểm tra phân quyền Discord (Role Hierarchy)
    if not guild.me.guild_permissions.manage_roles:
        if notify_channel:
            await notify_channel.send("❌ Bot thiếu quyền **Quản Lý Vai Trò (Manage Roles)** để cấp Role VIP trên server!")
        return []

    if guild.me.top_role <= target_role:
        warning_embed = discord.Embed(
            title="⚠️ LỖI THỨ BẬC VAI TRÒ (DISCORD ROLE HIERARCHY)",
            description=(
                f"Khách hàng {member.mention} đã đạt mốc chi tiêu **`{format_vnd(target_tier['required_spent'])}`** "
                f"và đủ điều kiện nhận Role {target_role.mention}!\n\n"
                f"⛔ **Tuy nhiên Bot KHÔNG THỂ cấp Role vì:**\n"
                f"Vai trò của Bot ({guild.me.top_role.mention}) đang nằm **DƯỚI** vai trò {target_role.mention} "
                f"trong danh sách Vai Trò của Server!\n\n"
                f"👉 **CÁCH KHẮC PHỤC NGAY (CHỈ MẤT 5 GIÂY):**\n"
                f"1. Vào **Cài Đặt Máy Chủ** ➔ **Vai Trò (Roles)**\n"
                f"2. Nắm và **kéo Role của Bot lên cao hơn** các Role VIP!\n"
                f"3. Gõ `>syncvip {member.mention}` để Bot trao ngay Role VIP cho bạn!"
            ),
            color=COLOR_DANGER,
        )
        if notify_channel:
            await notify_channel.send(embed=warning_embed)
        return []

    # Thu hồi các role VIP mốc thấp hơn nếu khách đang giữ để tránh trùng lặp
    for tier in tiers:
        if tier["required_spent"] < target_tier["required_spent"]:
            r = guild.get_role(tier["role_id"])
            if r and r in member.roles and r.id != target_role.id:
                try:
                    await member.remove_roles(r, reason="Nâng cấp lên hạng VIP cao hơn")
                except Exception:
                    pass

    # Trao role mốc cao nhất nếu chưa có
    upgraded_tiers = []
    if target_role not in member.roles:
        try:
            await member.add_roles(target_role, reason=f"Đạt mốc chi tiêu VIP Store: {format_vnd(target_tier['required_spent'])}")
            upgraded_tiers.append((target_tier, target_role))
        except Exception as e:
            print(f"⚠️ Không thể cấp role {target_role.name} cho {member}: {e}")
            if notify_channel:
                await notify_channel.send(f"⚠️ Lỗi khi cấp role {target_role.mention}: `{e}`")

    if upgraded_tiers:
        embed = discord.Embed(
            title="👑 CHÚC MỪNG THĂNG HẠNG THÀNH VIÊN VIP! 👑",
            description=(
                f"🎉 Chúc mừng quý khách {member.mention} đã chính thức được thăng hạng đặc quyền!\n\n"
                f"┃ ➡️ **Hạng VIP mới:** **{target_tier['tier_name']}** ({target_role.mention})\n"
                f"┃ ➡️ **Mốc yêu cầu:** 💎 **`{format_vnd(target_tier['required_spent'])}`**\n"
                f"┃ ➡️ **Tổng tiền đã chi tiêu:** 💎 **`{format_vnd(total_spent)}`**\n\n"
                f"✨ *Cảm ơn bạn đã luôn tin tưởng và đồng hành cùng {guild.name}!*"
            ),
            color=COLOR_GOLD,
            timestamp=datetime.now(VN_TZ),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text=f"Hệ Thống Thăng Hạng VIP Tự Động • ⏱️ Tự động ẩn sau 30 giây • {guild.name}")

        # Gửi thông báo vào kênh chat / ticket (tự động xóa sau 30 giây tránh vướng)
        if notify_channel:
            try:
                await notify_channel.send(
                    content=f"🔔 {member.mention} | Bạn đã được thăng hạng VIP mới!",
                    embed=embed,
                    delete_after=30,
                )
            except Exception:
                pass

        # Gửi tin nhắn riêng (DM) chúc mừng khách
        try:
            await member.send(embed=embed)
        except Exception:
            pass

    return upgraded_tiers


async def process_add_spent(channel: discord.TextChannel, staff: discord.Member, customer: discord.Member, amount: int, item_name: str = "Cộng chi tiêu"):
    """Xử lý cộng chi tiêu tích lũy cho khách hàng và tự động phân biệt gán Role VIP."""
    now_dt = datetime.now(VN_TZ)
    now_str = now_dt.strftime("%H:%M %d/%m/%Y")
    day_str = now_dt.strftime("%Y-%m-%d")
    month_str = now_dt.strftime("%Y-%m")

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (channel.guild.id, staff.id, customer.id, amount, item_name, now_str, day_str, month_str),
        )
        order_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()

    total_spent, orders_count = get_user_total_spent(channel.guild.id, customer.id)

    # Tự động kiểm tra và phân biệt mốc để gán Role VIP
    upgraded = await check_and_upgrade_vip_role(channel.guild, customer, notify_channel=channel)

    upgraded_text = ""
    if upgraded:
        new_roles_str = ", ".join([r.mention for _, r in upgraded])
        upgraded_text = f"\n\n🎉 **THĂNG HẠNG VIP MỚI:** Khách hàng đạt mốc và đã nhận {new_roles_str}!"
    else:
        # Hiển thị vai trò VIP hiện tại của khách nếu đã có từ trước
        with get_db() as conn:
            all_tiers = conn.execute(
                "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
                (channel.guild.id,),
            ).fetchall()
        cur_tier = None
        for t in all_tiers:
            if total_spent >= t["required_spent"]:
                cur_tier = t
        if cur_tier:
            c_role = channel.guild.get_role(cur_tier["role_id"])
            c_disp = c_role.mention if c_role else f"`{cur_tier['tier_name']}`"
            upgraded_text = f"\n\n👑 **Hạng VIP hiện tại:** {c_disp}"

    embed = discord.Embed(
        title=f"✅ ĐÃ CỘNG CHI TIÊU CHO KHÁCH HÀNG #{order_id}",
        description=(
            f"┃ ➡️ **Khách hàng:** {customer.mention}\n"
            f"┃ ➡️ **Người thực hiện:** {staff.mention}\n"
            f"┃ ➡️ **Số tiền vừa cộng:** 💎 **`+{format_vnd(amount)}`**\n"
            f"┃ ➡️ **Tổng tích lũy hiện tại:** 💰 **`{format_vnd(total_spent)}`** ({orders_count} đơn)"
            f"{upgraded_text}"
        ),
        color=COLOR_SUCCESS,
        timestamp=now_dt,
    )
    await channel.send(embed=embed)


async def process_sub_spent(channel: discord.TextChannel, staff: discord.Member, customer: discord.Member, amount: int, reason: str = "Trừ chi tiêu"):
    """Xử lý trừ chi tiêu tích lũy của khách hàng và tự động hạ Role VIP nếu tụt mốc."""
    cur_spent, _ = get_user_total_spent(channel.guild.id, customer.id)
    if cur_spent <= 0:
        return await channel.send(
            f"ℹ️ Khách hàng {customer.mention} hiện đang ở mốc **0 VNĐ**, không thể trừ thêm!",
            delete_after=8,
        )

    deduct = min(abs(int(amount)), int(cur_spent))
    now_dt = datetime.now(VN_TZ)
    now_str = now_dt.strftime("%H:%M %d/%m/%Y")
    day_str = now_dt.strftime("%Y-%m-%d")
    month_str = now_dt.strftime("%Y-%m")

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (channel.guild.id, staff.id, customer.id, -deduct, f"[TRỪ TIỀN] {reason}", now_str, day_str, month_str),
        )
        adj_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        all_tiers = conn.execute(
            "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
            (channel.guild.id,),
        ).fetchall()
        conn.commit()

    new_total, orders_count = get_user_total_spent(channel.guild.id, customer.id)

    # Tự động gỡ các Role VIP có mốc cao hơn tổng chi tiêu mới
    removed_roles = []
    highest_valid_tier = None
    for t in all_tiers:
        r_obj = channel.guild.get_role(t["role_id"]) if t["role_id"] else None
        if t["required_spent"] > new_total:
            if r_obj and r_obj in customer.roles:
                try:
                    await customer.remove_roles(r_obj, reason=f"Điều chỉnh giảm chi tiêu (-{format_vnd(deduct)})")
                    removed_roles.append(r_obj)
                except Exception as e:
                    print(f"⚠️ Lỗi gỡ Role VIP {r_obj.name}: {e}")
        else:
            highest_valid_tier = t

    if highest_valid_tier and highest_valid_tier["role_id"]:
        valid_role = channel.guild.get_role(highest_valid_tier["role_id"])
        if valid_role and valid_role not in customer.roles:
            try:
                await customer.add_roles(valid_role, reason=f"Cập nhật Role VIP theo mốc mới ({format_vnd(new_total)})")
            except Exception:
                pass

    vip_note = ""
    if removed_roles:
        vip_note = "\n\n📉 **ĐIỀU CHỈNH ROLE VIP:** Đã gỡ " + ", ".join(r.mention for r in removed_roles)
        if highest_valid_tier and highest_valid_tier["role_id"]:
            vr = channel.guild.get_role(highest_valid_tier["role_id"])
            if vr:
                vip_note += f" (Giữ mốc {vr.mention})"
    elif highest_valid_tier:
        vr = channel.guild.get_role(highest_valid_tier["role_id"])
        vip_note = f"\n\n👑 **Hạng VIP hiện tại:** {vr.mention if vr else highest_valid_tier['tier_name']}"

    embed = discord.Embed(
        title=f"➖ ĐÃ TRỪ CHI TIÊU KHÁCH HÀNG #{adj_id}",
        description=(
            f"┃ ➡️ **Khách hàng:** {customer.mention}\n"
            f"┃ ➡️ **Người thực hiện:** {staff.mention}\n"
            f"┃ ➡️ **Số tiền vừa trừ:** 🔻 **`-{format_vnd(deduct)}`**\n"
            f"┃ ➡️ **Tổng tích lũy còn lại:** 💰 **`{format_vnd(new_total)}`** ({orders_count} đơn)\n"
            f"┃ ➡️ **Lý do:** `{reason}`"
            f"{vip_note}"
        ),
        color=COLOR_GOLD,
        timestamp=now_dt,
    )
    await channel.send(embed=embed)


# --- 9. HỆ THỐNG CẤP ĐỘ, XP & THÔNG BÁO THĂNG CẤP (PING VÀO KÊNH) ---
def xp_needed_for_level(level: int) -> int:
    """Tính lượng XP cần thiết để thăng cấp từ `level` lên `level + 1`."""
    return 5 * (level ** 2) + 50 * level + 100


async def handle_user_activity_xp(message: discord.Message):
    """
    Tự động tính điểm XP tương tác khi thành viên chat trong server.
    Nếu đủ điểm thăng cấp, bot sẽ ping người dùng vào kênh thông báo được chỉ định!
    """
    if message.author.bot or not message.guild:
        return
    if message.content.strip().startswith((".", ">")):
        return

    now_ts = time.time()
    user_id = message.author.id
    guild_id = message.guild.id

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM user_levels WHERE user_id = ? AND guild_id = ?",
            (user_id, guild_id),
        ).fetchone()

        if not row:
            conn.execute(
                """
                INSERT INTO user_levels (user_id, guild_id, xp, level, messages_count, last_xp_time)
                VALUES (?, ?, 0, 1, 1, ?)
                """,
                (user_id, guild_id, now_ts),
            )
            conn.commit()
            return

        last_xp = row["last_xp_time"] or 0
        current_xp = row["xp"]
        current_level = row["level"]
        msg_count = (row["messages_count"] or 0) + 1

        # Cooldown nhận XP: 45 giây một lần để chống spam
        if (now_ts - last_xp) < 45.0:
            conn.execute(
                "UPDATE user_levels SET messages_count = ? WHERE user_id = ? AND guild_id = ?",
                (msg_count, user_id, guild_id),
            )
            conn.commit()
            return

        xp_gain = random.randint(15, 25)
        new_xp = current_xp + xp_gain
        new_level = current_level
        leveled_up = False

        while True:
            needed = xp_needed_for_level(new_level)
            if new_xp >= needed:
                new_xp -= needed
                new_level += 1
                leveled_up = True
            else:
                break

        conn.execute(
            """
            UPDATE user_levels
            SET xp = ?, level = ?, messages_count = ?, last_xp_time = ?
            WHERE user_id = ? AND guild_id = ?
            """,
            (new_xp, new_level, msg_count, now_ts, user_id, guild_id),
        )
        conn.commit()

    if leveled_up:
        # Kiểm tra Role thưởng theo Level
        role_reward = None
        with get_db() as conn:
            role_row = conn.execute(
                "SELECT role_id FROM level_roles WHERE guild_id = ? AND level_req = ?",
                (guild_id, new_level),
            ).fetchone()
            if role_row:
                role_reward = message.guild.get_role(role_row["role_id"])
                if role_reward and role_reward not in message.author.roles:
                    try:
                        await message.author.add_roles(role_reward, reason=f"Đạt mốc cấp độ Level {new_level}")
                    except Exception as e:
                        print(f"⚠️ Lỗi cấp role level {role_reward.name}: {e}")

        # Lấy kênh thông báo thăng cấp (nếu có cấu hình)
        settings = get_guild_settings(guild_id)
        levelup_ch_id = settings.get("levelup_channel_id", 0)
        target_channel = message.guild.get_channel(levelup_ch_id) if levelup_ch_id else message.channel

        if not target_channel:
            target_channel = message.channel

        role_part = f" · {role_reward.mention}" if role_reward else ""
        embed = discord.Embed(
            description=f"{message.author.mention} → **Lv.{new_level}**{role_part}",
            color=COLOR_STORE,
        )
        try:
            await target_channel.send(embed=embed, delete_after=10)
        except Exception:
            pass


# =============================================================================
# V. SỰ KIỆN BOT, AUTO INLINE CALCULATOR, ANTI-SPAM & AUTO LEGIT REACTION
# =============================================================================
@bot.event
async def on_ready():
    global webserver_started
    init_db()
    # Nạp đệm toàn bộ Application Emojis (bao gồm emoji động) trước khi đăng ký Persistent Views
    await refresh_app_emojis_cache(bot)
    # Đăng ký Persistent Views để các nút bấm hoạt động xuyên suốt 24/7
    bot.add_view(SecretPasteView())
    bot.add_view(OpenPasteModalView())
    bot.add_view(TicketControlView())
    bot.add_view(TicketLegacyActionView())
    bot.add_view(StorePriceListView())
    if _resolve_public_web_menu_url():
        bot.add_view(StorePriceListLegacyQRView())
    bot.add_view(AdminPriceListSetupView())
    bot.add_view(LegitPanelView())
    bot.add_view(OrderLegitRequestView())
    bot.add_view(OrderChannelPanelView())
    bot.add_view(NotificationRoleView())
    bot.add_view(StockControlView())
    bot.add_view(GiveawayView())
    bot.add_view(AccountSubmissionView())
    bot.add_view(AccountFormView())

    if not auto_revoke_expired_keys.is_running():
        auto_revoke_expired_keys.start()
    if not auto_check_giveaways.is_running():
        auto_check_giveaways.start()
    if not auto_check_stock_holds.is_running():
        auto_check_stock_holds.start()
    if not auto_backup_loop.is_running():
        auto_backup_loop.start()

    # Khởi chạy Webserver Keep-Alive & Webhook Ngân hàng (chỉ chạy 1 lần)
    if not webserver_started:
        webserver_started = True
        bot.loop.create_task(start_webserver())
        bot.loop.create_task(_run_pending_top_restore())

    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.watching, name="24/7"
        )
    )
    # Tự động đồng bộ và khôi phục mốc VIP nếu database vừa được tạo mới sau khi deploy
    for guild in bot.guilds:
        try:
            await ensure_guild_vip_tiers(guild)
        except Exception:
            pass

    print(f"✅ Bot đã sẵn sàng hoạt động: {bot.user} (ID: {bot.user.id})")
    is_persistent = bool(
        os.getenv("DB_PATH") 
        or os.getenv("RAILWAY_VOLUME_MOUNT_PATH") 
        or os.getenv("P_SERVER_UUID") 
        or os.path.exists("/home/container") 
        or os.path.isdir("/data")
    )
    print(f"📁 Database Path: {os.path.abspath(DB_PATH)}")
    if is_persistent:
        print("💾 DỮ LIỆU AN TOÀN: Bot đang chạy trên ổ đĩa lưu trữ vĩnh viễn của Host!")
    else:
        print("⚠️ CẢNH BÁO MẤT DỮ LIỆU: Bot đang chạy trên ổ đĩa tạm (chưa tạo Volume trên Railway)! Dữ liệu sẽ mất khi redeploy.")


@bot.event
async def on_member_join(member: discord.Member):
    """Tự động cấp Role thành viên mới nếu server đã bật >autorole."""
    if member.bot:
        return
    settings = get_guild_settings(member.guild.id)
    if settings["autorole_id"]:
        role = member.guild.get_role(settings["autorole_id"])
        if role:
            try:
                await member.add_roles(role, reason="AutoRole khi vào Server")
            except Exception:
                pass



@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    """Anti-Nuke: Giám sát xóa kênh hàng loạt."""
    guild = channel.guild
    try:
        async for entry in guild.audit_logs(limit=1, action=discord.AuditLogAction.channel_delete):
            if entry.target.id == channel.id and entry.user.id != bot.user.id:
                await check_nuke_action(guild, entry.user.id, "xóa_kênh")
            break
    except Exception as e:
        print(f"⚠️ Anti-Nuke AuditLog lỗi (channel_delete): {e}")


@bot.event
async def on_guild_role_delete(role: discord.Role):
    """Anti-Nuke: Giám sát xóa role hàng loạt."""
    guild = role.guild
    try:
        async for entry in guild.audit_logs(limit=1, action=discord.AuditLogAction.role_delete):
            if entry.target.id == role.id and entry.user.id != bot.user.id:
                await check_nuke_action(guild, entry.user.id, "xóa_role")
            break
    except Exception as e:
        print(f"⚠️ Anti-Nuke AuditLog lỗi (role_delete): {e}")


@bot.event
async def on_member_ban(guild: discord.Guild, user: discord.User):
    """Anti-Nuke: Giám sát ban member hàng loạt."""
    try:
        async for entry in guild.audit_logs(limit=1, action=discord.AuditLogAction.ban):
            if entry.target.id == user.id and entry.user.id != bot.user.id:
                await check_nuke_action(guild, entry.user.id, "ban_member")
            break
    except Exception as e:
        print(f"⚠️ Anti-Nuke AuditLog lỗi (member_ban): {e}")


@bot.check
async def global_command_perm_check(ctx: commands.Context):
    """Kiểm tra quyền hạn của người dùng trước khi thực thi bất kỳ lệnh nào."""
    if not ctx.guild or not ctx.command:
        return True

    cmd_name = ctx.command.name.lower()
    allowed, reason = check_member_command_access(ctx.author, cmd_name)
    if not allowed:
        user_lvl = get_user_perm_level(ctx.author)
        # Nếu thành viên không có quyền (Level < 2) cố tình gõ .help hoặc lệnh quản lý -> Xóa tin nhắn ngay và im lặng để chống spam kênh!
        if user_lvl < 2:
            try:
                await ctx.message.delete()
            except Exception:
                pass
            return False

        embed = discord.Embed(
            title="GIỚI HẠN QUYỀN SỬ DỤNG LỆNH",
            description=reason,
            color=COLOR_STORE,
        )
        await ctx.reply(embed=embed, mention_author=False, delete_after=6)
        return False
    return True


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    """Ghi nhận thành viên tham gia Giveaway bằng Reaction (bền bỉ sau khi restart bot, giống Cơ sở 2)."""
    if not bot.user or payload.user_id == bot.user.id or not payload.guild_id:
        return
    if payload.member and getattr(payload.member, "bot", False):
        return
    try:
        with get_db() as conn:
            gw = conn.execute(
                "SELECT message_id, guild_id, is_ended, entry_mode, react_emoji FROM giveaways WHERE message_id = ?",
                (payload.message_id,),
            ).fetchone()
            if not gw or gw["is_ended"]:
                return
            if str(gw["entry_mode"] or "reaction").lower() != "reaction":
                return
            guild = bot.get_guild(payload.guild_id)
            if not _is_matching_giveaway_reaction(payload.emoji, gw["react_emoji"] or "", guild):
                return
            conn.execute(
                "INSERT OR IGNORE INTO giveaway_entries (message_id, user_id) VALUES (?, ?)",
                (payload.message_id, payload.user_id),
            )
            conn.commit()
    except Exception as e:
        print(f"⚠️ Lỗi on_raw_reaction_add giveaway {payload.message_id}: {e}")


@bot.event
async def on_raw_reaction_remove(payload: discord.RawReactionActionEvent):
    """Xóa thành viên khỏi danh sách tham gia Giveaway khi bỏ Reaction (giống Cơ sở 2)."""
    if not bot.user or payload.user_id == bot.user.id or not payload.guild_id:
        return
    try:
        with get_db() as conn:
            gw = conn.execute(
                "SELECT message_id, guild_id, is_ended, entry_mode, react_emoji FROM giveaways WHERE message_id = ?",
                (payload.message_id,),
            ).fetchone()
            if not gw or gw["is_ended"]:
                return
            if str(gw["entry_mode"] or "reaction").lower() != "reaction":
                return
            guild = bot.get_guild(payload.guild_id)
            if not _is_matching_giveaway_reaction(payload.emoji, gw["react_emoji"] or "", guild):
                return
            conn.execute(
                "DELETE FROM giveaway_entries WHERE message_id = ? AND user_id = ?",
                (payload.message_id, payload.user_id),
            )
            conn.commit()
    except Exception as e:
        print(f"⚠️ Lỗi on_raw_reaction_remove giveaway {payload.message_id}: {e}")


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    now_ts = time.time()
    content_raw = message.content.strip()
    content_lower = content_raw.lower()

    # 1. HỆ THỐNG ANTI-SPAM (Quá 5 tin nhắn / 4 giây — luôn miễn trừ Owner Bot & Chủ Server)
    _env_owner_raw = (os.getenv("OWNER_ID") or "").strip()
    _fixed_owners = {BOT_OWNER_ID, CO_OWNER_ID, message.guild.owner_id}
    if _env_owner_raw.isdigit():
        _fixed_owners.add(int(_env_owner_raw))
    if message.author.id not in _fixed_owners and not message.author.guild_permissions.manage_messages:
        user_times = spam_tracker[(message.guild.id, message.author.id)]
        user_times.append(now_ts)
        if len(user_times) >= 5 and (now_ts - user_times[0]) <= 4.0:
            user_times.clear()
            try:
                await message.channel.purge(
                    limit=5, check=lambda m: m.author.id == message.author.id
                )
            except Exception:
                pass
            warn_embed = discord.Embed(
                description=f"⚠️ {message.author.mention} **Cảnh báo Anti-Spam:** Vui lòng không nhắn quá nhanh (Tối đa 5 tin / 4 giây)!",
                color=COLOR_DANGER,
            )
            await message.channel.send(embed=warn_embed, delete_after=6)
            return

    # 1.2 Anti-Scam MrBeast / Cross-Channel Raid / Honeypot được xử lý tập trung tại cogs/anti_raid_scam.py

    # 2. TỰ ĐỘNG BẮT TIN NHẮN "+1 legit ..."
    if content_lower.startswith("+1 legit") or "+1 legit " in content_lower:
        seller_ref: Any = "Store Staff"
        if message.mentions:
            seller_ref = message.mentions[0].id

        clean_body = re.sub(r"^\+?1\s*legit\s*", "", content_raw, flags=re.IGNORECASE).strip()
        clean_body = re.sub(r"<@!?\d+>\s*", "", clean_body).strip()
        item_val = clean_body[:80] if clean_body else "Dịch vụ Store"

        now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO legit_feedbacks (guild_id, customer_id, seller_text, item_text, stars, comment, created_at)
                VALUES (?, ?, ?, ?, 5, ?, ?)
                """,
                (
                    message.guild.id,
                    message.author.id,
                    str(seller_ref),
                    item_val,
                    clean_body or content_raw,
                    now_str,
                ),
            )
            conn.commit()

        legit_ch = await resolve_legit_channel(message.guild)

        fb_embed = build_customer_review_embed(
            message.guild,
            customer_id=message.author.id,
            staff_id_or_text=seller_ref,
            item_name=item_val,
            stars=5,
            comment_text=clean_body or content_raw,
        )

        if legit_ch and message.channel.id == legit_ch.id:
            try:
                await message.delete()
            except Exception:
                pass
            await safe_send(legit_ch, embed=fb_embed)
            await update_legit_channel_counter(message.guild, legit_ch)
        else:
            try:
                await message.add_reaction("✅")
            except Exception:
                pass
            if legit_ch:
                ok_fb, err_fb = await safe_send(legit_ch, embed=fb_embed)
                if ok_fb:
                    await update_legit_channel_counter(message.guild, legit_ch)
                else:
                    print(f"⚠️ [LEGIT] Không gửi được vào #{legit_ch.name}: {err_fb}")

    # 2.2 TỰ ĐỘNG BẮT CÚ PHÁP CỘNG / TRỪ CHI TIÊU NHANH (VD: >+100k @khách, >-67m @khách, .-50k @khách)
    # Dành cho Quản trị viên / Nhân viên Store (manage_messages, administrator hoặc level >= 2)
    if (
        message.author.guild_permissions.manage_messages
        or message.author.guild_permissions.administrator
        or get_user_perm_level(message.author) >= 2
    ):
        m_delta = re.match(
            r"^(?:[.\s>])?([+-])\s*([0-9\.,_]+(?:tr|ty|k|m|b)?[0-9]*)\s*(?:to\s+)?(?:<@!?(\d+)>|(\d{15,21}))(.*)$",
            content_raw,
            re.IGNORECASE | re.DOTALL,
        )
        m_delta_rev = None if m_delta else re.match(
            r"^(?:[.\s>])?([+-])\s*(?:<@!?(\d+)>|(\d{15,21}))\s+([0-9\.,_]+(?:tr|ty|k|m|b)?[0-9]*)(.*)$",
            content_raw,
            re.IGNORECASE | re.DOTALL,
        )
        if m_delta or m_delta_rev:
            if m_delta:
                sign = m_delta.group(1)
                amt_str = m_delta.group(2)
                uid_str = m_delta.group(3) or m_delta.group(4)
                extra_item = (m_delta.group(5) or "").strip()
            else:
                sign = m_delta_rev.group(1)
                uid_str = m_delta_rev.group(2) or m_delta_rev.group(3)
                amt_str = m_delta_rev.group(4)
                extra_item = (m_delta_rev.group(5) or "").strip()

            target_mem = None
            if uid_str:
                target_mem = message.guild.get_member(int(uid_str))
                if not target_mem:
                    try:
                        target_mem = await message.guild.fetch_member(int(uid_str))
                    except Exception:
                        target_mem = None
            if not target_mem and message.mentions:
                target_mem = message.mentions[0]

            if target_mem and not isinstance(target_mem, discord.Member):
                target_mem = message.guild.get_member(target_mem.id)

            if not target_mem:
                await message.channel.send("⚠️ Không tìm thấy thành viên được tag để cộng/trừ tiền!", delete_after=8)
                return

            try:
                amt = parse_smart_amount(amt_str)
                if amt > 0:
                    if sign == "-":
                        await process_sub_spent(
                            message.channel,
                            message.author,
                            target_mem,
                            amt,
                            reason=extra_item or "Trừ chi tiêu nhanh",
                        )
                    else:
                        await process_add_spent(
                            message.channel,
                            message.author,
                            target_mem,
                            amt,
                            item_name=extra_item or "Cộng chi tiêu nhanh",
                        )
                    return
            except Exception as e:
                print(f"⚠️ Lỗi cú pháp cộng/trừ tiền nhanh: {e}")

    # 2.2B Kênh Bẫy Bot Spam (Honeypot) được xử lý tập trung tại cogs/anti_raid_scam.py (miễn trừ Owner + xóa tin toàn server)
    settings = get_guild_settings(message.guild.id)
    baybot_ch_id = settings.get("baybot_channel_id", 0)
    if baybot_ch_id and message.channel.id == baybot_ch_id and message.author.id not in _fixed_owners:
        return

    # 3. TÍNH TOÁN THÔNG MINH KHÔNG CẦN LỆNH (AUTO INLINE CALCULATOR)
    if not content_raw.startswith((".", ">")):
        calc_res = safe_inline_calculate(content_raw)
        if calc_res is not None:
            await message.reply(
                f"🧮 **Kết quả:** `{content_raw}` = **`{calc_res}`**",
                mention_author=False,
            )
            return

        # Kiểm tra từ khóa FAQ tự động nếu trùng khớp chính xác
        with get_db() as conn:
            faq_row = conn.execute(
                "SELECT answer FROM faqs WHERE guild_id = ? AND keyword = ?",
                (message.guild.id, content_lower),
            ).fetchone()
            if faq_row:
                embed = discord.Embed(
                    title=f"💡 Giải đáp nhanh: {content_raw}",
                    description=faq_row["answer"],
                    color=COLOR_CYAN,
                )
                await message.reply(embed=embed, mention_author=False)
                return

        # 4. TÍNH ĐIỂM XP TƯƠNG TÁC & TỰ ĐỘNG THĂNG CẤP (PING VÀO KÊNH)
        await handle_user_activity_xp(message)

    await bot.process_commands(message)


# =============================================================================
# VI. NHÓM LỆNH STORE, VIETQR, PASTE & BẢNG GIÁ
# =============================================================================
@bot.command(name="paste", aliases=["taoban"])
@commands.has_permissions(manage_messages=True)
async def cmd_paste(ctx: commands.Context):
    """Mở trình dán Token / Cookie / Link bí mật chống lộ & cắt xén."""
    try:
        await ctx.message.delete()
    except Exception:
        pass
    embed = discord.Embed(
        title="🔐 TRÌNH TẠO BẢNG DỮ LIỆU BẢO MẬT (TOKEN / COOKIE / ACC)",
        description=(
            "┃ ➡️ Bấm nút bên dưới để mở cửa sổ **Modal nhập liệu kín**.\n"
            "┃ ➡️ Dữ liệu sau khi gửi sẽ được ẩn an toàn, chỉ khách trong Ticket hoặc Admin mới bấm xem & copy được."
        ),
        color=COLOR_STORE,
    )
    await ctx.send(embed=embed, view=OpenPasteModalView(ctx.author.id), delete_after=60)


@bot.command(name="setupqr")
@commands.has_permissions(administrator=True)
async def cmd_setupqr(ctx: commands.Context, bank_code: str, account_no: str, *, account_name: str):
    """Cài đặt tài khoản ngân hàng VietQR: >setupqr <ngân hàng> <stk> <tên chủ tk>"""
    get_guild_settings(ctx.guild.id)
    with get_db() as conn:
        conn.execute(
            """
            UPDATE store_settings
            SET bank_code = ?, account_no = ?, account_name = ?
            WHERE guild_id = ?
            """,
            (bank_code.upper(), account_no, account_name.upper(), ctx.guild.id),
        )
        conn.commit()

    img_data, fallback_url = await fetch_qr_image_bytes(bank_code, account_no, account_name)
    embed = discord.Embed(
        title="✅ ĐÃ CẬP NHẬT CẤU HÌNH VIETQR STORE",
        description=(
            f"```text\n"
            f"Ngân hàng      : {bank_code.upper()}\n"
            f"Số tài khoản   : {account_no}\n"
            f"Chủ tài khoản  : {account_name.upper()}\n"
            f"```"
        ),
        color=COLOR_SUCCESS,
    )
    if img_data:
        qr_file = discord.File(io.BytesIO(img_data), filename="vietqr.png")
        embed.set_thumbnail(url="attachment://vietqr.png")
        await ctx.reply(embed=embed, file=qr_file)
    else:
        embed.set_thumbnail(url=fallback_url)
        await ctx.reply(embed=embed)


@bot.command(name="qr", aliases=["vietqr", "bank"])
async def cmd_qr(ctx: commands.Context, amount_str: str = "0", *, content: str = ""):
    """Tạo mã VietQR tự động (hết hạn sau 10 phút nếu chưa bank): .qr <số tiền> [nội dung]"""
    settings = get_guild_settings(ctx.guild.id)
    try:
        amount = parse_smart_amount(amount_str)
    except ValueError:
        return await ctx.reply(
            "❌ Định dạng số tiền không hợp lệ! Ví dụ đúng: `.qr 50k Mua Nitro` hoặc `.qr 1.5m`"
        )

    # 1. Xác định mã thanh toán duy nhất cho kênh hiện tại
    channel_code = None
    if ctx.channel.topic:
        m_t = re.search(r"TICKET\s*(\d+)", ctx.channel.topic.upper())
        if m_t:
            channel_code = f"TICKET{m_t.group(1)}"
    if not channel_code:
        m_n = re.search(r"ticket-[^-]+-(\d+)", ctx.channel.name.lower())
        if m_n:
            channel_code = f"TICKET{m_n.group(1)}"

    # Nếu không phải ticket hoặc chưa có mã, sinh mã HDxxxx ngẫu nhiên
    if not channel_code:
        channel_code = f"HD{random.randint(1000, 9999)}"

    # Tự động hủy các mã QR pending cũ trong kênh này để tránh nhầm lẫn
    try:
        with get_db() as conn:
            conn.execute(
                "UPDATE pending_payments SET status = 'cancelled' WHERE channel_id = ? AND status = 'pending'",
                (ctx.channel.id,),
            )
            conn.commit()
    except Exception:
        pass

    # 2. Xây dựng nội dung chuyển khoản: luôn có mã channel_code ở đầu
    user_tag = re.sub(r"[^A-Za-z0-9]", "", ctx.author.name.upper())[:10]
    extra_content = content.strip().upper()
    if extra_content:
        if channel_code in extra_content:
            transfer_note = extra_content
        else:
            transfer_note = f"{channel_code} {extra_content}"
    else:
        transfer_note = f"{channel_code} {user_tag}"

    # Chuẩn VietQR giới hạn addInfo tối đa 50 ký tự
    transfer_note = transfer_note[:50].strip()

    img_data, fallback_url = await fetch_qr_image_bytes(
        settings["bank_code"], settings["account_no"], settings["account_name"], amount, transfer_note
    )

    qr_cfg = load_qr_ui_config()
    try:
        qr_minutes = max(1, min(120, int(qr_cfg.get("qr_minutes") or 10)))
    except Exception:
        qr_minutes = 10
    delay_sec = qr_minutes * 60

    now_ts = time.time()
    expires_at = now_ts + delay_sec

    embed = build_vietqr_payment_embed(
        guild=ctx.guild,
        settings=settings,
        amount=amount,
        transfer_note=transfer_note,
        channel=ctx.channel,
        requester=ctx.author,
        channel_code=channel_code,
        qr_minutes=qr_minutes,
    )

    if img_data:
        qr_file = discord.File(io.BytesIO(img_data), filename="vietqr.png")
        embed.set_image(url="attachment://vietqr.png")
        sent_msg = await ctx.reply(embed=embed, file=qr_file)
    else:
        embed.set_image(url=fallback_url)
        sent_msg = await ctx.reply(embed=embed)

    # 3. Đăng ký vào pending_payments và kích hoạt timer tự hủy
    register_pending_payment(
        code=channel_code,
        guild_id=ctx.guild.id,
        channel_id=ctx.channel.id,
        user_id=ctx.author.id,
        amount=amount,
        note=transfer_note,
        message_id=sent_msg.id,
        expires_at=expires_at,
    )
    asyncio.create_task(schedule_qr_expiration(ctx.guild.id, ctx.channel.id, sent_msg.id, channel_code, delay_sec))


@bot.command(name="cancelqr", aliases=["huyqr", "delqr"])
@commands.has_permissions(manage_messages=True)
async def cmd_cancelqr(ctx: commands.Context, code: str = None):
    """Hủy mã QR thanh toán đang chờ: .cancelqr [mã_gd]"""
    with get_db() as conn:
        if code:
            clean = code.strip().upper()
            conn.execute("UPDATE pending_payments SET status = 'cancelled' WHERE code = ? AND guild_id = ?", (clean, ctx.guild.id))
        else:
            conn.execute("UPDATE pending_payments SET status = 'cancelled' WHERE channel_id = ? AND status = 'pending'", (ctx.channel.id,))
        conn.commit()
    await ctx.reply("🛑 Đã hủy mã QR thanh toán đang chờ! Quản trị viên có thể tạo lại mã mới bằng lệnh `.qr`.")


@bot.command(name="banggia", aliases=["pricelist", "gia"])
async def cmd_banggia(ctx: commands.Context):
    """Hiển thị Bảng Giá dịch vụ kèm Banner Server, Emoji Server, nút Tạo Ticket (Mua / Hỏi Đáp) & VietQR."""
    try:
        await ctx.message.delete()
    except Exception:
        pass
    embed = build_banggia_embed(ctx.guild)
    await ctx.send(embed=embed, view=StorePriceListView())


@bot.command(name="setupbanggia", aliases=["setbanggia", "cauhinhbanggia"])
@commands.has_permissions(manage_messages=True)
async def cmd_setupbanggia(ctx: commands.Context, target_channel: discord.TextChannel = None):
    """
    Gửi Bảng Giá sạch sẽ (đã bỏ nút setup công khai) vào kênh chỉ định
    và gửi Bảng Điều Khiển Quản Trị riêng (kèm nút Mở Form Setup) cho Admin.
    """
    try:
        await ctx.message.delete()
    except Exception:
        pass
    ch = target_channel or ctx.channel
    embed = build_banggia_embed(ctx.guild)
    sent_msg = await ch.send(embed=embed, view=StorePriceListView())

    # Liệt kê nhanh tối đa 12 emoji của server để Admin tiện copy shortcode :emoji_name:
    emoji_preview = ""
    if ctx.guild.emojis:
        sample = [f"{e} `:{e.name}:`" for e in list(ctx.guild.emojis)[:12]]
        emoji_preview = "\n**Emoji Server có sẵn (gõ `:ten_emoji:` trong form Setup):**\n" + " • ".join(sample)

    guide_embed = discord.Embed(
        title="⚙️ BẢNG ĐIỀU KHIỂN SETUP BẢNG GIÁ (DÀNH RIÊNG CHO ADMIN)",
        description=(
            f"✅ Đã đăng Bảng Giá công khai tại {ch.mention} ({sent_msg.jump_url}).\n\n"
            f"🔒 **Bảng Giá công khai đã được bỏ nút Setup** (khách hàng chỉ thấy các nút Ticket Mua/Hỏi Đáp).\n\n"
            f"• **Cách 1 (Form Popup):** Bấm nút **`[⚙️ Mở Form Setup Bảng Giá / Banner]`** bên dưới để mở Form nhập tiêu đề, nội dung và Banner riêng tư.\n"
            f"• **Cách 2 (Sửa File):** Bạn có thể mở file `config/banggia_config.json` để tự cấu hình riêng mọi câu chữ.\n"
            f"• **Đổi nhanh Banner:** Gõ `.setbannerbanggia <link_ảnh_hoặc_gif>` (hoặc `.setbannerbanggia server` để lấy Banner Server).\n"
            f"• **Xem toàn bộ Emoji Server:** Gõ `.emojiserver`"
            f"{emoji_preview}"
        ),
        color=COLOR_STORE,
    )
    await ctx.send(embed=guide_embed, view=AdminPriceListSetupView(), delete_after=60)


@bot.command(name="adminbanggia", aliases=["editbanggia", "panelbanggia"])
@commands.has_permissions(manage_messages=True)
async def cmd_adminbanggia(ctx: commands.Context):
    """Mở bảng điều khiển Setup Bảng Giá riêng tư cho Quản trị viên (không gửi lại bảng giá)."""
    try:
        await ctx.message.delete()
    except Exception:
        pass
    embed = discord.Embed(
        title="⚙️ QUẢN TRỊ BẢNG GIÁ & BANNER RIÊNG TƯ",
        description=(
            "Bấm nút bên dưới để mở Form chỉnh sửa Tiêu đề, Nội dung, Banner và Emoji Server.\n\n"
            "• Hoặc bạn có thể chỉnh trực tiếp file `config/banggia_config.json` trên máy chủ.\n"
            "• Gõ `.setbannerbanggia <link>` để đổi nhanh ảnh/GIF banner."
        ),
        color=COLOR_STORE,
    )
    await ctx.send(embed=embed, view=AdminPriceListSetupView())


@bot.command(name="setbannerbanggia", aliases=["bannerbanggia", "setbanner"])
@commands.has_permissions(manage_messages=True)
async def cmd_setbannerbanggia(ctx: commands.Context, *, banner_url: str = "server"):
    """Cài đặt ảnh/GIF Banner cho Bảng Giá (.banggia) và Bảng Bán Hàng (.storepanel)."""
    clean_url = banner_url.strip().strip("<>\"'")
    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET pricelist_banner = ? WHERE guild_id = ?",
            (clean_url, ctx.guild.id),
        )
        conn.commit()

    if clean_url.startswith("http"):
        try:
            from cogs.product_panel import load_panel_config, save_panel_config
            cfg = load_panel_config()
            cfg["banner_url"] = clean_url
            save_panel_config(cfg)
        except Exception:
            pass

    embed = build_banggia_embed(ctx.guild)
    await ctx.reply(
        content="✅ **Đã cập nhật Banner cho Bảng Giá & Store Panel!** Dưới đây là bản xem trước:",
        embed=embed,
        view=StorePriceListView(),
    )


@bot.command(name="emojiserver", aliases=["listemoji", "emojis"])
@commands.has_permissions(manage_messages=True)
async def cmd_emojiserver(ctx: commands.Context):
    """Liệt kê toàn bộ Emoji của Server kèm mã :ten_emoji: để chèn vào Bảng Giá / Store Panel."""
    if not ctx.guild.emojis:
        return await ctx.reply("⚠️ Server hiện chưa tải lên Custom Emoji nào.")

    lines = []
    for e in ctx.guild.emojis[:50]:
        kind = "GIF" if e.animated else "PNG"
        lines.append(f"{e} — Gõ `:{e.name}:` hoặc `{e}` `[{kind}]`")

    embed = discord.Embed(
        title=f"✨ DANH SÁCH EMOJI CỦA SERVER ({len(ctx.guild.emojis)} Emoji)",
        description=(
            "Bạn có thể copy `:{ten_emoji}:` bên dưới để dán vào **`.setupbanggia`** hoặc **`.sanpham`** — Bot sẽ tự động hiển thị đúng Emoji của Server!\n\n"
            + "\n".join(lines)
        ),
        color=COLOR_STORE,
    )
    await ctx.reply(embed=embed)


# =============================================================================
# VII. HỆ THỐNG TICKET PHÂN DANH MỤC (MUA HÀNG / HỖ TRỢ / DISCORD / OTHERS / ĐANG LÊN ĐƠN)
# =============================================================================
@bot.command(name="setupticket", aliases=["ticketpanel", "bangticket", "setupdanhmucticket"])
@commands.has_permissions(manage_messages=True)
async def cmd_setupticket(ctx: commands.Context, target_channel: discord.TextChannel = None):
    """
    Tự động tạo đủ 6 Danh mục Ticket chuẩn trên Server:
    1. Ticket Mua - Chưa Phân Loại (buy-...)
    2. Ticket Hỗ Trợ (help-...)
    3. Phân Loại - Discord (dc-...)
    4. Phân Loại - Others (other-...)
    5. 📦 Đang Lên Đơn (bill-...)
    6. ✅ Đơn Hoàn Tất (done-...)
    Và gửi Bảng Mở Ticket phân loại rõ ràng vào kênh chỉ định.
    """
    try:
        await ctx.message.delete()
    except Exception:
        pass

    ch = target_channel or ctx.channel
    created_cats = []
    for t_key in ("buy", "ask", "discord", "others", "order", "done"):
        cat_obj = await get_or_create_ticket_category(ctx.guild, t_key)
        if cat_obj:
            created_cats.append(f"`{cat_obj.name}`")

    embed = build_ticket_panel_embed(ctx.guild)
    await ch.send(embed=embed, view=StorePriceListView(ctx.guild))

    if created_cats:
        await ctx.send(
            f"✅ Đã đồng bộ 6 Danh mục Ticket ({', '.join(created_cats)}) và đăng Bảng Ticket tại {ch.mention}!",
            delete_after=15,
        )


@bot.command(name="chuyenmuc", aliases=["moveticket", "doimuc", "phanloai"])
async def cmd_chuyenmuc(ctx: commands.Context, loai: str = "order"):
    """
    Chuyển nhanh kênh Ticket hiện tại sang danh mục khác:
    .chuyenmuc mua     -> Ticket Mua - Chưa Phân Loại (buy-)
    .chuyenmuc hoi     -> Ticket Hỗ Trợ (help-)
    .chuyenmuc discord -> Phân Loại - Discord (dc-)
    .chuyenmuc others  -> Phân Loại - Others (other-)
    .chuyenmuc don     -> 📦 Đang Lên Đơn (bill-)
    .chuyenmuc xong    -> ✅ Đơn Hoàn Tất (done-)
    """
    raw = loai.strip().lower()
    mapping = {
        "mua": "buy",
        "buy": "buy",
        "muahang": "buy",
        "hoi": "ask",
        "help": "ask",
        "ask": "ask",
        "hotro": "ask",
        "hoidap": "ask",
        "bh": "ask",
        "discord": "discord",
        "dc": "discord",
        "dixcot": "discord",
        "others": "others",
        "other": "others",
        "khac": "others",
        "don": "order",
        "bill": "order",
        "lendon": "order",
        "order": "order",
        "xong": "done",
        "done": "done",
        "hoantat": "done",
    }
    t_type = mapping.get(raw)
    if not t_type:
        return await ctx.reply(
            "⚠️ Cú pháp: `.chuyenmuc <mua | hoi | discord | others | don | xong>`\n"
            "• `mua`: Chuyển sang **Ticket Mua - Chưa Phân Loại**\n"
            "• `hoi`: Chuyển sang **Ticket Hỗ Trợ** (`#help-...`)\n"
            "• `discord`: Chuyển sang **Phân Loại - Discord** (`#dc-...`)\n"
            "• `others`: Chuyển sang **Phân Loại - Others** (`#other-...`)\n"
            "• `don`: Chuyển sang **📦 Đang Lên Đơn** (`#bill-...`)\n"
            "• `xong`: Chuyển sang **✅ Đơn Hoàn Tất** (`#done-...`)"
        )

    ok, info = await move_ticket_to_category(ctx.guild, ctx.channel, t_type, actor=ctx.author)
    if ok:
        await ctx.reply(f"📂 Đã chuyển kênh {ctx.channel.mention} sang danh mục **{info}**!")
    else:
        await ctx.reply(f"⚠️ Không thể chuyển danh mục: {info}")


@bot.command(name="createticket", aliases=["ticket"])
async def cmd_createticket(ctx: commands.Context, category_name: str = None, *, duration_name: str = "1 Tháng"):
    """
    Tạo bảng mở Ticket phân danh mục (nếu không truyền tham số)
    hoặc mở trực tiếp kênh Ticket vào đúng danh mục Mua Hàng / Hỏi Đáp.
    """
    if not category_name:
        return await cmd_setupticket(ctx, ctx.channel)

    guild = ctx.guild
    user = ctx.author
    is_ask = any(k in category_name.lower() for k in ("hoi", "hỏi", "bh", "bảo hành", "tư vấn"))
    t_type = "ask" if is_ask else "buy"
    spec = TICKET_CATEGORIES_SPEC[t_type]
    target_category = await get_or_create_ticket_category(guild, t_type)

    overwrites = build_ticket_channel_overwrites(guild, opener=user, ticket_type=t_type)

    clean_username = re.sub(r"[^a-z0-9]", "", user.name.lower())[:10] or "khach"
    ticket_num = random.randint(1000, 9999)
    ticket_channel = await guild.create_text_channel(
        name=f"{spec['prefix']}-{clean_username}-{ticket_num}",
        category=target_category,
        overwrites=overwrites,
        topic=f"[{spec['cat_name']}] Ticket của {user.display_name} ({user.id}) | Mã: TICKET{ticket_num}",
    )

    register_pending_payment(
        code=f"TICKET{ticket_num}",
        guild_id=guild.id,
        channel_id=ticket_channel.id,
        user_id=user.id,
        amount=0,
        note=f"Ticket {category_name}",
    )

    try:
        from cogs.security_ticket_secret import record_ticket_opened
        await record_ticket_opened(guild, ticket_channel, user, f"[{spec['label']}] {category_name}", duration_name)
    except Exception:
        pass

    ping_txt, embed = build_ticket_welcome_embed(
        guild=guild,
        user=user,
        ticket_num=ticket_num,
        spec=spec,
        category_name=category_name,
        duration_name=duration_name,
        extra_note="",
    )
    await ticket_channel.send(content=ping_txt, embed=embed, view=TicketControlView(guild=guild))
    await ctx.reply(f"✅ Đã tạo Ticket tại: {ticket_channel.mention} (Danh mục: **{spec['cat_name']}**)")


@bot.command(name="formacc", aliases=["guiacc", "sendacc", "bangacc", "nhapacc"])
async def cmd_formacc(ctx: commands.Context):
    """Gửi bảng mở Form nhập thông tin tài khoản (TK, MK, 2FA, Token, Cookie) tinh gọn."""
    try:
        await ctx.message.delete()
    except Exception:
        pass

    embed = discord.Embed(
        title="BIỂU MẪU GỬI THÔNG TIN TÀI KHOẢN",
        description=(
            "Chọn hình thức bên dưới để gửi thông tin bảo mật:\n\n"
            "• **Gửi Tài Khoản (TK / MK / 2FA):** Tài khoản, mật khẩu, mã 2FA, ghi chú.\n"
            "• **Gửi Token / Cookie / Link:** Chuỗi Token, Cookie hoặc đường dẫn dịch vụ.\n\n"
            "Mật khẩu và dữ liệu nhạy cảm được ẩn tự động trên kênh. Chỉ người gửi và Staff mới có quyền xem chi tiết."
        ),
        color=COLOR_STORE,
    )
    embed.set_footer(text=f"{ctx.guild.name} • Bảo mật thông tin")
    await ctx.send(embed=embed, view=AccountFormView())


@bot.command(name="setuplegit")
@commands.has_permissions(manage_channels=True)
async def cmd_setuplegit(ctx: commands.Context, channel: discord.TextChannel = None, initial_count: int = None):
    """
    Thiết lập Kênh Legit (Tự động đổi tên kênh thành ✨・『✅』｜Legit・<số> và nhận đánh giá khách hàng):
    .setuplegit [#kênh] [số_legit_hiện_tại]
    """
    try:
        await ctx.message.delete()
    except Exception:
        pass

    target_channel = channel or ctx.channel
    if initial_count is not None:
        set_total_legit_count(ctx.guild.id, int(initial_count))
    else:
        await sync_observed_legit_count(ctx.guild, target_channel)

    await send_or_bump_legit_panel(ctx.guild, target_channel)
    total_cnt = get_total_legit_count(ctx.guild.id)

    embed = discord.Embed(
        title="Đã cài kênh Legit",
        description=(
            f"Kênh: {target_channel.mention}\n"
            f"Số Legit hiện tại: **`#{total_cnt}`**\n"
            f"Chỉnh số: `.setlegitcount <số>` hoặc trên Dashboard."
        ),
        color=COLOR_STORE,
    )
    await ctx.send(embed=embed, delete_after=10)


@bot.command(name="setupdon", aliases=["setorder", "setuporder", "kenhdon", "setupbill"])
@commands.has_permissions(manage_channels=True)
async def cmd_setupdon(ctx: commands.Context, channel: discord.TextChannel = None, starting_bill: int = None):
    """
    Thiết lập Kênh Quản Lý Bill (Nơi hiển thị các dòng » + Bill: 286 của @user | ...):
    .setupdon [#kênh] [số_bill_hiện_tại]
    """
    try:
        await ctx.message.delete()
    except Exception:
        pass

    target_channel = channel or ctx.channel
    if starting_bill is not None:
        get_guild_settings(ctx.guild.id)
        with get_db() as conn:
            max_oid = conn.execute(
                "SELECT COALESCE(MAX(order_id), 0) FROM legit_orders WHERE guild_id = ?",
                (ctx.guild.id,),
            ).fetchone()[0]
            new_base = max(0, int(starting_bill) - int(max_oid or 0))
            conn.execute(
                "UPDATE store_settings SET bill_base_count = ? WHERE guild_id = ?",
                (new_base, ctx.guild.id),
            )
            conn.commit()

    await send_or_bump_order_panel(ctx.guild, target_channel)

    embed = discord.Embed(
        title="✅ ĐÃ CÀI ĐẶT KÊNH QUẢN LÝ BILL",
        description=(
            f"• **Kênh Quản Lý Bill:** {target_channel.mention}\n"
            f"• **Tạo Bill mới:** `.bill @khách <sản phẩm>` hoặc `.lendon @khách <sản phẩm> | <số lượng>`\n"
            f"• **Hoàn tất Bill:** `.done <số_bill>` (VD: `.done 286`)\n"
            f"• **Đặt số thứ tự Bill:** `.setbillcount <số>` (VD: `.setbillcount 285`)"
        ),
        color=COLOR_STORE,
    )
    await ctx.send(embed=embed, delete_after=10)


@cmd_setuplegit.error
async def cmd_setuplegit_error(ctx: commands.Context, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.reply("❌ Bạn cần quyền **Quản lý kênh (Manage Channels)** hoặc **Admin** để dùng lệnh này!")
    elif isinstance(error, commands.ChannelNotFound):
        await ctx.reply("❌ Không tìm thấy kênh được chỉ định! Ví dụ: `>setuplegit #feedback`")
    else:
        await ctx.reply(f"❌ Đã xảy ra lỗi: {error}")


# =============================================================================
# VIII. HỆ THỐNG KEY BẢN QUYỀN & CẤP ROLE CÓ THỜI HẠN
# =============================================================================
def generate_random_key() -> str:
    """Sinh mã ngẫu nhiên định dạng KEY-XXXX-YYYY-ZZZZ."""
    chars = string.ascii_uppercase + string.digits
    p1 = "".join(random.choices(chars, k=4))
    p2 = "".join(random.choices(chars, k=4))
    p3 = "".join(random.choices(chars, k=4))
    return f"KEY-{p1}-{p2}-{p3}"


@bot.command(name="genkey")
@commands.has_permissions(administrator=True)
async def cmd_genkey(ctx: commands.Context, role: discord.Role, days: int, amount: int = 1):
    """Tạo Key VIP cấp Role có thời hạn: >genkey <@role> <số ngày (0=vĩnh viễn)> [số lượng]"""
    amount = max(1, min(50, amount))
    keys_created = []

    with get_db() as conn:
        for _ in range(amount):
            k = generate_random_key()
            conn.execute(
                """
                INSERT INTO license_keys (key_code, guild_id, role_id, duration_days)
                VALUES (?, ?, ?, ?)
                """,
                (k, ctx.guild.id, role.id, days),
            )
            keys_created.append(k)
        conn.commit()

    dur_text = "Vĩnh viễn" if days <= 0 else f"{days} Ngày"
    keys_block = "\n".join(keys_created)
    embed = discord.Embed(
        title="🔑 ĐÃ KHỞI TẠO KEY BẢN QUYỀN VIP",
        description=(
            f"┃ ➡️ **Role cấp phát:** {role.mention}\n"
            f"┃ ➡️ **Thời hạn gói:** `{dur_text}`\n"
            f"┃ ➡️ **Số lượng:** `{amount} Key`\n\n"
            f"📋 **Danh sách mã Key (Dùng lệnh `>redeem <key>` để kích hoạt):**\n"
            f"```text\n{keys_block}\n```"
        ),
        color=COLOR_GOLD,
    )
    await ctx.reply(embed=embed)


@bot.command(name="redeem")
async def cmd_redeem(ctx: commands.Context, key_code: str):
    """Kích hoạt mã Key VIP và tự động nhận Role: >redeem <key>"""
    key_clean = key_code.strip().upper()
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM license_keys WHERE key_code = ? AND guild_id = ?",
            (key_clean, ctx.guild.id),
        ).fetchone()

        if not row:
            return await ctx.reply("❌ Mã Key không tồn tại hoặc không thuộc Server này!")
        if row["is_used"]:
            return await ctx.reply("❌ Mã Key này đã được sử dụng trước đó rồi!")

        role = ctx.guild.get_role(row["role_id"])
        if not role:
            return await ctx.reply("⚠️ Role liên kết với Key này không còn tồn tại trên Server!")

        days = row["duration_days"]
        now_dt = datetime.now(VN_TZ)
        if days > 0:
            exp_dt = now_dt + timedelta(days=days)
            exp_ts = int(exp_dt.timestamp())
            exp_str = exp_dt.strftime("%H:%M %d/%m/%Y")
        else:
            exp_ts = 0  # 0 = Vĩnh viễn
            exp_str = "Vĩnh viễn (Lifetime)"

        try:
            await ctx.author.add_roles(role, reason=f"Kích hoạt Key VIP: {key_clean}")
        except discord.Forbidden:
            return await ctx.reply("❌ Bot không đủ quyền cấp Role này (Hãy kéo Role của Bot lên cao hơn)!")

        conn.execute(
            "UPDATE license_keys SET is_used = 1, used_by = ?, used_at = ? WHERE key_code = ?",
            (ctx.author.id, now_dt.strftime("%H:%M %d/%m/%Y"), key_clean),
        )
        conn.execute(
            """
            INSERT INTO active_subscriptions (guild_id, user_id, role_id, key_code, expires_at, is_active)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (ctx.guild.id, ctx.author.id, role.id, key_clean, exp_ts),
        )
        conn.commit()

    embed = discord.Embed(
        title="✨ KÍCH HOẠT KEY BẢN QUYỀN THÀNH CÔNG!",
        description=(
            f"┃ ➡️ **Khách hàng:** {ctx.author.mention}\n"
            f"┃ ➡️ **Mã Key:** `{key_clean}`\n"
            f"┃ ➡️ **Role nhận được:** {role.mention}\n"
            f"┃ ➡️ **Ngày hết hạn:** 💎 `{exp_str}`"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)
    try:
        await ctx.author.send(embed=embed)
    except Exception:
        pass


@tasks.loop(minutes=5)
async def auto_revoke_expired_keys():
    """Task chạy ngầm 5 phút/lần: Quét Database và tự động gỡ Role khi hết hạn."""
    now_ts = int(datetime.now(VN_TZ).timestamp())
    with get_db() as conn:
        expired_rows = conn.execute(
            """
            SELECT * FROM active_subscriptions
            WHERE is_active = 1 AND expires_at > 0 AND expires_at <= ?
            """,
            (now_ts,),
        ).fetchall()

        for sub in expired_rows:
            guild = bot.get_guild(sub["guild_id"])
            if guild:
                member = guild.get_member(sub["user_id"])
                role = guild.get_role(sub["role_id"])
                if member and role and role in member.roles:
                    try:
                        await member.remove_roles(role, reason="Hết hạn Key VIP tự động")
                    except Exception:
                        pass
                    try:
                        dm_embed = discord.Embed(
                            title="⏰ THÔNG BÁO HẾT HẠN GÓI VIP / KEY BẢN QUYỀN",
                            description=(
                                f"Chào {member.mention}, gói quyền lợi **{role.name}** (Key: `{sub['key_code']}`) "
                                f"tại **{guild.name}** của bạn đã hết hạn sử dụng.\n\n"
                                f"┃ ➡️ Hệ thống đã tự động thu hồi Role theo quy định.\n"
                                f"┃ ➡️ Vui lòng tạo Ticket tại Server để gia hạn và tiếp tục sử dụng dịch vụ nhé! 💖"
                            ),
                            color=COLOR_GOLD,
                        )
                        await member.send(embed=dm_embed)
                    except Exception:
                        pass

            conn.execute(
                "UPDATE active_subscriptions SET is_active = 0 WHERE id = ?",
                (sub["id"],),
            )
        conn.commit()


# =============================================================================
# IX. QUẢN LÝ SERVER, KIỂM DUYỆT & TIỆN ÍCH NÂNG CAO
# =============================================================================
@bot.command(name="addrole")
@commands.has_permissions(manage_roles=True)
async def cmd_addrole(ctx: commands.Context, member: discord.Member, role: discord.Role):
    """Cấp role cho thành viên: >addrole @user @role"""
    await member.add_roles(role, reason=f"Cấp bởi {ctx.author}")
    await ctx.reply(f"✅ Đã cấp role {role.mention} cho {member.mention}!")


@bot.command(name="removerole")
@commands.has_permissions(manage_roles=True)
async def cmd_removerole(ctx: commands.Context, member: discord.Member, role: discord.Role):
    """Gỡ role của thành viên: >removerole @user @role"""
    await member.remove_roles(role, reason=f"Gỡ bởi {ctx.author}")
    await ctx.reply(f"✅ Đã gỡ role {role.mention} khỏi {member.mention}!")


@bot.command(name="autorole")
@commands.has_permissions(administrator=True)
async def cmd_autorole(ctx: commands.Context, role: discord.Role = None):
    """Cài đặt tự động phát role khi có người mới vào Server: >autorole @role (hoặc bỏ trống để tắt)."""
    get_guild_settings(ctx.guild.id)
    role_id = role.id if role else 0
    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET autorole_id = ? WHERE guild_id = ?",
            (role_id, ctx.guild.id),
        )
        conn.commit()
    if role:
        await ctx.reply(f"✅ Đã bật **AutoRole**: Thành viên mới vào sẽ tự động nhận {role.mention}!")
    else:
        await ctx.reply("🔕 Đã tắt tính năng **AutoRole**.")


@bot.command(name="ban")
@commands.has_permissions(ban_members=True)
async def cmd_ban(ctx: commands.Context, member: discord.Member, *, reason: str = "Vi phạm nội quy Server"):
    """Cấm thành viên khỏi Server: >ban @user [lý do]"""
    await member.ban(reason=f"{ctx.author}: {reason}")
    await ctx.reply(f"🔨 Đã **Ban** `{member}` | Lý do: `{reason}`")


@bot.command(name="unban")
@commands.has_permissions(ban_members=True)
async def cmd_unban(ctx: commands.Context, user_id: int, *, reason: str = "Được ân xá"):
    """Gỡ lệnh cấm theo ID: >unban <user_id> [lý do]"""
    user_obj = await bot.fetch_user(user_id)
    await ctx.guild.unban(user_obj, reason=f"{ctx.author}: {reason}")
    await ctx.reply(f"✅ Đã **Unban** `{user_obj}` (`{user_id}`)!")


@bot.command(name="kick")
@commands.has_permissions(kick_members=True)
async def cmd_kick(ctx: commands.Context, member: discord.Member, *, reason: str = "Vi phạm nội quy"):
    """Đuổi thành viên khỏi Server: >kick @user [lý do]"""
    await member.kick(reason=f"{ctx.author}: {reason}")
    await ctx.reply(f"👢 Đã **Kick** `{member}` | Lý do: `{reason}`")


@bot.command(name="checkaudit", aliases=["checkkick", "soiout", "checkout"])
@commands.has_permissions(manage_messages=True)
async def cmd_checkaudit(ctx: commands.Context, target_id: Optional[int] = None):
    """
    Kiểm tra Audit Log của Discord xem thành viên tự out hay bị kick/ban:
    .checkaudit [User_ID]
    """
    check_id = target_id or 1049295330857979947
    guild = ctx.guild
    if not guild:
        return

    found_entry = None
    action_type = None

    # 1. Quét tìm lệnh Kick gần nhất trong Audit Log
    try:
        async for entry in guild.audit_logs(limit=50, action=discord.AuditLogAction.kick):
            if entry.target and entry.target.id == check_id:
                found_entry = entry
                action_type = "BỊ KICK (Đuổi khỏi server)"
                break
    except discord.Forbidden:
        return await ctx.reply("⚠️ Bot thiếu quyền `Xem Nhật Ký Kiểm Tra` (View Audit Log) trong Server!")
    except Exception as e:
        pass

    # 2. Nếu không bị kick, quét tiếp xem có bị Ban không
    if not found_entry:
        try:
            async for entry in guild.audit_logs(limit=50, action=discord.AuditLogAction.ban):
                if entry.target and entry.target.id == check_id:
                    found_entry = entry
                    action_type = "BỊ BAN (Cấm khỏi server)"
                    break
        except Exception:
            pass

    if found_entry:
        embed = discord.Embed(
            title=f"🚨 KẾT QUẢ KIỂM TRA: {action_type}",
            description=(
                f"• **Thành viên:** `{found_entry.target}` (ID: `{check_id}`)\n"
                f"• **Người thực hiện:** {found_entry.user.mention} (`{found_entry.user.name}`)\n"
                f"• **Lý do ghi nhận:** `{found_entry.reason or 'Không ghi lý do'}`\n"
                f"• **Thời gian:** <t:{int(found_entry.created_at.timestamp())}:F>"
            ),
            color=COLOR_DANGER,
            timestamp=datetime.now(VN_TZ),
        )
    else:
        embed = discord.Embed(
            title="✅ KẾT QUẢ KIỂM TRA: TỰ OUT SERVER",
            description=(
                f"• **ID kiểm tra:** `{check_id}`\n\n"
                f"🔍 Bot đã quét toàn bộ Audit Log gần nhất của Discord và **KHÔNG CÓ BẤT KỲ LỆNH KICK/BAN NÀO** nhắm vào ID này!\n\n"
                f"👉 **Kết luận 100%:** Người dùng này đã **tự tay bấm Rời khỏi máy chủ (Leave Server)**, không hề có ai hoặc bot nào đuổi cả!"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
    embed.set_footer(text=f"{guild.name} • Tra cứu Discord Audit Log")
    await ctx.reply(embed=embed)


def parse_duration_to_timedelta(dur_str: str) -> timedelta:
    """Chuyển chuỗi 10m, 2h, 7d... sang timedelta (tối đa 28 ngày chuẩn Discord Timeout)."""
    m = re.match(r"^(\d+)(s|m|h|d)$", dur_str.strip().lower())
    if not m:
        return timedelta(minutes=10)
    val, unit = int(m.group(1)), m.group(2)
    if unit == "s":
        td = timedelta(seconds=val)
    elif unit == "m":
        td = timedelta(minutes=val)
    elif unit == "h":
        td = timedelta(hours=val)
    else:
        td = timedelta(days=val)
    return min(td, timedelta(days=28))


@bot.command(name="mute")
@commands.has_permissions(moderate_members=True)
async def cmd_mute(
    ctx: commands.Context,
    member: discord.Member,
    duration: str = "10m",
    *,
    reason: str = "Vi phạm quy tắc chat",
):
    """Timeout thành viên chính thức của Discord (từ 10m đến 28 ngày): >mute @user 1h [lý do]"""
    td = parse_duration_to_timedelta(duration)
    await member.timeout(td, reason=f"{ctx.author}: {reason}")
    await ctx.reply(
        f"🔇 Đã **Mute (Timeout)** {member.mention} trong `{duration}` | Lý do: `{reason}`"
    )


@bot.command(name="unmute")
@commands.has_permissions(moderate_members=True)
async def cmd_unmute(ctx: commands.Context, member: discord.Member):
    """Gỡ Timeout cho thành viên: >unmute @user"""
    await member.timeout(None, reason=f"Unmute bởi {ctx.author}")
    await ctx.reply(f"🔊 Đã gỡ **Mute** cho {member.mention}!")


@bot.command(name="warn")
@commands.has_permissions(manage_messages=True)
async def cmd_warn(ctx: commands.Context, member: discord.Member, *, reason: str = "Nhắc nhở vi phạm"):
    """Cảnh cáo thành viên và lưu vào Database: >warn @user [lý do]"""
    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO warnings (guild_id, user_id, moderator_id, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ctx.guild.id, member.id, ctx.author.id, reason, now_str),
        )
        total = conn.execute(
            "SELECT COUNT(*) FROM warnings WHERE guild_id = ? AND user_id = ?",
            (ctx.guild.id, member.id),
        ).fetchone()[0]
        conn.commit()

    embed = discord.Embed(
        title="⚠️ CẢNH CÁO VI PHẠM",
        description=(
            f"┃ ➡️ **Thành viên:** {member.mention}\n"
            f"┃ ➡️ **Người xử lý:** {ctx.author.mention}\n"
            f"┃ ➡️ **Lý do:** `{reason}`\n"
            f"┃ ➡️ **Tổng số lần cảnh cáo:** `{total} lần`"
        ),
        color=COLOR_DANGER,
    )
    await ctx.reply(embed=embed)


@bot.command(name="warnings")
async def cmd_warnings(ctx: commands.Context, member: discord.Member = None):
    """Xem lịch sử cảnh cáo của thành viên: >warnings [@user]"""
    target = member or ctx.author
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY id DESC LIMIT 15",
            (ctx.guild.id, target.id),
        ).fetchall()

    if not rows:
        return await ctx.reply(f"✅ {target.mention} chưa có bất kỳ cảnh cáo nào!")

    lines = [
        f"`#{idx+1}` [{r['created_at']}] - **Lý do:** {r['reason']} (Bởi <@{r['moderator_id']}>)"
        for idx, r in enumerate(rows)
    ]
    embed = discord.Embed(
        title=f"📋 LỊCH SỬ CẢNH CÁO: {target.display_name}",
        description="\n".join(lines),
        color=COLOR_GOLD,
    )
    await ctx.reply(embed=embed)


@bot.command(name="clear", aliases=["purge"])
@commands.has_permissions(manage_messages=True)
async def cmd_clear(ctx: commands.Context, amount: int = 10):
    """Dọn dẹp tin nhắn rác nhanh: >clear <số lượng>"""
    amount = max(1, min(200, amount))
    deleted = await ctx.channel.purge(limit=amount + 1)
    await ctx.send(f"🧹 Đã dọn dẹp **`{len(deleted)-1}`** tin nhắn!", delete_after=4)


@bot.command(name="lock")
@commands.has_permissions(manage_channels=True)
async def cmd_lock(ctx: commands.Context):
    """Khóa nhanh kênh chat hiện tại."""
    overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
    overwrite.send_messages = False
    await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
    await ctx.reply("🔒 **Kênh chat đã được khóa bởi Quản trị viên!**")


@bot.command(name="unlock")
@commands.has_permissions(manage_channels=True)
async def cmd_unlock(ctx: commands.Context):
    """Mở khóa kênh chat hiện tại."""
    overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
    overwrite.send_messages = None
    await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
    await ctx.reply("🔓 **Kênh chat đã được mở khóa!**")


@bot.command(name="steal")
@commands.has_permissions(manage_emojis=True)
async def cmd_steal(ctx: commands.Context, *, emojis_input: str = ""):
    """
    Trộm 1 hoặc NHIỀU Emoji (kể cả GIF) từ Server khác về Server mình cùng lúc:
    • Trộm nhiều Emoji: >steal <emoji1> <emoji2> <emoji3> ...
    • Trộm 1 Emoji đổi tên: >steal <emoji> [tên_mới]
    • Trộm từ tin nhắn trả lời: Reply vào tin nhắn có emoji rồi gõ `>steal`
    """
    raw_content = emojis_input.strip()

    # Nếu người dùng reply tin nhắn và gõ >steal mà không paste emoji
    if not raw_content and ctx.message.reference:
        try:
            ref_msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
            raw_content = ref_msg.content
        except Exception:
            pass

    if not raw_content:
        return await ctx.reply(
            "❌ Vui lòng gửi kèm ít nhất một Custom Emoji hoặc Reply vào tin nhắn chứa Emoji!\n"
            "• Ví dụ steal nhiều emoji: `>steal <:e1:...> <:e2:...> <:e3:...>`"
        )

    # Tìm tất cả emoji dạng <a:name:id> hoặc <:name:id>
    matches = re.findall(r"<(a?):([a-zA-Z0-9_]+):(\d+)>", raw_content)
    if not matches:
        return await ctx.reply(
            "❌ Không tìm thấy Custom Emoji nào hợp lệ!\n"
            "💡 *Lưu ý: Chỉ trộm được Custom Emoji của server Discord, không thể trộm emoji mặc định của hệ điều hành (😀, 👍, ...)*"
        )

    # Nếu chỉ có 1 emoji và có từ thứ 2 không phải emoji thì dùng làm custom name
    custom_name = None
    if len(matches) == 1:
        parts = raw_content.split()
        if len(parts) >= 2 and not parts[1].startswith("<"):
            custom_name = re.sub(r"[^a-zA-Z0-9_]", "", parts[1])[:32]

    # Giới hạn tối đa 25 emoji mỗi lần để tránh rate limit Discord
    if len(matches) > 25:
        matches = matches[:25]

    status_msg = await ctx.reply(f"⏳ Đang tiến hành trộm **{len(matches)}** Emoji về Server...")

    added = []
    failed = []

    async with aiohttp.ClientSession() as session:
        for is_anim, orig_name, emoji_id in matches:
            final_name = (custom_name if (len(matches) == 1 and custom_name) else orig_name)[:32]
            ext = "gif" if is_anim else "png"
            url = f"https://cdn.discordapp.com/emojis/{emoji_id}.{ext}"

            try:
                async with session.get(url) as resp:
                    if resp.status != 200:
                        failed.append(f"`:{orig_name}:` (Không tải được ảnh)")
                        continue
                    img_bytes = await resp.read()

                new_emoji = await ctx.guild.create_custom_emoji(
                    name=final_name,
                    image=img_bytes,
                    reason=f"Steal bởi {ctx.author} ({ctx.author.id})",
                )
                added.append(f"{new_emoji} `:{new_emoji.name}:`")
                # Nghỉ nhẹ 0.3s giữa các emoji để tránh Discord Rate Limit
                await asyncio.sleep(0.3)
            except discord.HTTPException as e:
                err_text = str(e)
                if e.code == 30008:
                    failed.append(f"`:{orig_name}:` (Server đã hết slot chứa Emoji)")
                    break
                elif "already exists" in err_text.lower():
                    failed.append(f"`:{orig_name}:` (Tên đã tồn tại)")
                else:
                    failed.append(f"`:{orig_name}:` (Lỗi Discord: {e.text[:40]})")
            except Exception as e:
                failed.append(f"`:{orig_name}:` ({str(e)[:30]})")

    # Tạo Embed thông báo kết quả
    embed = discord.Embed(
        title="✨ KẾT QUẢ TRỘM EMOJI (BULK STEAL)",
        color=COLOR_SUCCESS if added else COLOR_DANGER,
        timestamp=datetime.now(VN_TZ),
    )
    if added:
        embed.add_field(
            name=f"✅ Thành Công ({len(added)}/{len(matches)}):",
            value="\n".join(added[:15]) + (f"\n*...và {len(added) - 15} emoji khác*" if len(added) > 15 else ""),
            inline=False,
        )
    if failed:
        embed.add_field(
            name=f"⚠️ Thất Bại ({len(failed)}):",
            value="\n".join(failed[:10]),
            inline=False,
        )
    embed.set_footer(text=f"Yêu cầu bởi {ctx.author.display_name}")

    try:
        await status_msg.edit(content=None, embed=embed)
    except Exception:
        await ctx.send(embed=embed)



@cmd_steal.error
async def cmd_steal_error(ctx: commands.Context, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.reply("❌ Bạn cần quyền **Quản lý biểu cảm (Manage Emojis & Stickers)** để dùng lệnh này!")
    elif isinstance(error, commands.BotMissingPermissions):
        await ctx.reply("❌ Bot thiếu quyền **Quản lý biểu cảm (Manage Emojis & Stickers)** trên Server!")
    else:
        await ctx.reply(f"❌ Lỗi lệnh steal: {error}")


@bot.command(name="banner")
async def cmd_banner(ctx: commands.Context, member: discord.Member = None):
    """Lấy ảnh Banner của người dùng hoặc của Server: >banner [@user]"""
    target = member or ctx.author
    fetched_user = await bot.fetch_user(target.id)

    if fetched_user.banner:
        embed = discord.Embed(
            title=f"🖼️ BANNER CỦA {fetched_user.display_name.upper()}",
            color=COLOR_CYAN,
        )
        embed.set_image(url=fetched_user.banner.url)
        return await ctx.reply(embed=embed)

    if ctx.guild.banner:
        embed = discord.Embed(
            title=f"🖼️ BANNER SERVER: {ctx.guild.name.upper()}",
            description="*(Người dùng này không có Banner cá nhân, hiển thị Banner của Server)*",
            color=COLOR_CYAN,
        )
        embed.set_image(url=ctx.guild.banner.url)
        return await ctx.reply(embed=embed)

    await ctx.reply("❌ Người dùng này (và cả Server) hiện chưa cài đặt ảnh Banner!")


def _get_system_font(size: int, bold: bool = False):
    """Tìm font tiếng Việt có sẵn trên hệ thống Windows hoặc fallback."""
    font_candidates = [
        "C:\\Windows\\Fonts\\arialbd.ttf" if bold else "C:\\Windows\\Fonts\\arial.ttf",
        "C:\\Windows\\Fonts\\segoeuib.ttf" if bold else "C:\\Windows\\Fonts\\segoeui.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
    ]
    for candidate in font_candidates:
        if os.path.exists(candidate):
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


@bot.command(name="bannergen")
async def cmd_bannergen(ctx: commands.Context, *, text: str):
    """Tự động vẽ ảnh Banner thông báo sắc nét bằng thư viện Pillow: >bannergen <nội dung>"""
    width, height = 1000, 360
    img = Image.new("RGB", (width, height), color=(18, 20, 28))
    draw = ImageDraw.Draw(img)

    # Vẽ nền chuyển sắc (Gradient) & viền Cyan hiện đại
    for y in range(height):
        r = int(18 + (y / height) * 15)
        g = int(22 + (y / height) * 35)
        b = int(35 + (y / height) * 65)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Khung viền đôi sang trọng
    draw.rectangle([12, 12, width - 12, height - 12], outline=(0, 255, 255), width=3)
    draw.rectangle([22, 22, width - 22, height - 22], outline=(88, 101, 242), width=1)

    # Tải font chữ hỗ trợ Unicode
    font_title = _get_system_font(44, bold=True)
    font_sub = _get_system_font(24, bold=False)

    header_text = f"✦ {ctx.guild.name.upper()} OFFICIAL STORE ✦"
    draw.text((width // 2, 70), header_text, fill=(0, 255, 255), anchor="mm", font=font_sub)

    # Tự động ngắt dòng nếu nội dung dài
    words = text.upper().split()
    lines, cur = [], ""
    for w in words:
        if len(cur + " " + w) <= 28:
            cur = (cur + " " + w).strip()
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    final_body = "\n".join(lines[:3])

    draw.multiline_text(
        (width // 2, height // 2 + 15),
        final_body,
        fill=(255, 255, 255),
        anchor="mm",
        align="center",
        font=font_title,
        spacing=12,
    )
    draw.text(
        (width // 2, height - 45),
        "UY TÍN • TỰ ĐỘNG 24/7 • BẢO HÀNH 1 ĐỔI 1",
        fill=(241, 196, 15),
        anchor="mm",
        font=font_sub,
    )

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    await ctx.reply(
        content=f"✨ Banner thông báo của {ctx.author.mention} đã sẵn sàng!",
        file=discord.File(buf, filename="store_banner.png"),
    )


@bot.group(name="faq", invoke_without_command=True)
async def cmd_faq(ctx: commands.Context):
    """Quản lý hệ thống trả lời tự động FAQ: >faq add / list / del"""
    await ctx.reply(
        "📌 **Cú pháp FAQ:**\n"
        "• `>faq add <từ khóa> | <câu trả lời>`\n"
        "• `>faq list`\n"
        "• `>faq del <từ khóa>`"
    )


@cmd_faq.command(name="add")
@commands.has_permissions(manage_messages=True)
async def cmd_faq_add(ctx: commands.Context, *, content: str):
    if "|" not in content:
        return await ctx.reply("❌ Vui lòng ngăn cách từ khóa và câu trả lời bằng dấu `|`")
    kw, ans = [x.strip() for x in content.split("|", 1)]
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO faqs (guild_id, keyword, answer) VALUES (?, ?, ?)",
            (ctx.guild.id, kw.lower(), ans),
        )
        conn.commit()
    await ctx.reply(f"✅ Đã lưu FAQ cho từ khóa: `{kw.lower()}`")


@cmd_faq.command(name="list")
async def cmd_faq_list(ctx: commands.Context):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT keyword, answer FROM faqs WHERE guild_id = ?", (ctx.guild.id,)
        ).fetchall()
    if not rows:
        return await ctx.reply("📭 Server hiện chưa có FAQ nào.")
    desc = "\n".join([f"• **`{r['keyword']}`** ➔ {r['answer'][:80]}" for r in rows])
    embed = discord.Embed(title="📚 DANH SÁCH CÂU HỎI THƯỜNG GẶP (FAQ)", description=desc, color=COLOR_CYAN)
    await ctx.reply(embed=embed)


@cmd_faq.command(name="del")
@commands.has_permissions(manage_messages=True)
async def cmd_faq_del(ctx: commands.Context, *, keyword: str):
    with get_db() as conn:
        conn.execute(
            "DELETE FROM faqs WHERE guild_id = ? AND keyword = ?",
            (ctx.guild.id, keyword.strip().lower()),
        )
        conn.commit()
    await ctx.reply(f"🗑️ Đã xóa FAQ: `{keyword.strip().lower()}`")


# =============================================================================
# X. CÁC TÍNH NĂNG NÂNG CẤP ĐỘC QUYỀN CHO STORE
# =============================================================================

# --- 1. KIỂM TRA LỪA ĐẢO / DANH SÁCH ĐEN (>checkscam, >addscam) ---
@bot.command(name="checkscam")
async def cmd_checkscam(ctx: commands.Context, target_id: str):
    """Tra cứu STK ngân hàng hoặc Discord ID có nằm trong danh sách Scammer không."""
    clean_id = target_id.strip().replace("<@", "").replace(">", "")
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM scam_blacklist WHERE target_id = ?", (clean_id,)
        ).fetchone()

    if row:
        embed = discord.Embed(
            title="🚨 CẢNH BÁO ĐỎ: PHÁT HIỆN ĐỐI TƯỢNG SCAM / LỪA ĐẢO!",
            description=(
                f"┃ ➡️ **STK / ID tra cứu:** `{clean_id}`\n"
                f"┃ ➡️ **Trạng thái:** ⛔ **NẰM TRONG DANH SÁCH ĐEN (BLACKLIST)**\n"
                f"┃ ➡️ **Bằng chứng / Lý do:** `{row['reason']}`\n"
                f"┃ ➡️ **Ngày ghi nhận:** `{row['created_at']}`\n\n"
                f"⚠️ **Khuyến cáo:** *Tuyệt đối KHÔNG giao dịch hoặc chuyển tiền cho số tài khoản/ID này!*"
            ),
            color=COLOR_DANGER,
        )
    else:
        embed = discord.Embed(
            title="🛡️ KẾT QUẢ KIỂM TRA AN TOÀN (CHECK SCAM)",
            description=(
                f"┃ ➡️ **STK / ID tra cứu:** `{clean_id}`\n"
                f"┃ ➡️ **Trạng thái:** ✅ **Chưa có ghi nhận lừa đảo trên hệ thống**\n\n"
                f"💡 *Lưu ý: Luôn giao dịch trực tiếp qua Ticket chính thức của Store để được bảo hiểm 100%.*"
            ),
            color=COLOR_SUCCESS,
        )
    await ctx.reply(embed=embed)


@bot.command(name="addscam")
@commands.has_permissions(administrator=True)
async def cmd_addscam(ctx: commands.Context, target_id: str, *, reason: str):
    """Thêm STK hoặc ID lừa đảo vào danh sách đen: >addscam <stk/id> <lý do>"""
    clean_id = target_id.strip().replace("<@", "").replace(">", "")
    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO scam_blacklist (target_id, reason, added_by, created_at) VALUES (?, ?, ?, ?)",
            (clean_id, reason, ctx.author.id, now_str),
        )
        conn.commit()
    await ctx.reply(f"🚨 Đã đưa `{clean_id}` vào **Danh sách đen Scammer** | Lý do: `{reason}`")


# --- 2. HỆ THỐNG LÊN ĐƠN BILL (`» + Bill: 286`), HOÀN TẤT ĐƠN (`.done 286`) & UPDATE SỐ LEGIT LÊN KÊNH ---
def resolve_order_bill_channel(guild: discord.Guild, fallback_channel: discord.abc.Messageable) -> discord.abc.Messageable:
    """
    Tìm Kênh Quản Lý Bill:
    1. Ưu tiên kênh đã cài đặt bằng `.setupdon` (`order_channel_id`).
    2. Nếu chưa cài, tự động dò kênh có tên chứa `bill`, `quan-ly-bill`, `len-don`, `lên-đơn`, `don-hang` (không phải `khu-done`).
    3. Nếu vẫn không có, gửi ngay tại kênh hiện tại (`fallback_channel`).
    """
    if not guild:
        return fallback_channel
    settings = get_guild_settings(guild.id)
    order_ch_id = settings.get("order_channel_id", 0)
    if order_ch_id:
        ch = guild.get_channel(int(order_ch_id))
        if ch:
            return ch

    for ch in guild.text_channels:
        c_low = ch.name.lower()
        if "done" in c_low or "xong" in c_low:
            continue
        if any(k in c_low for k in ("bill", "len-don", "lên-đơn", "don-hang", "đơn-hàng", "quan-ly-don")):
            try:
                with get_db() as conn:
                    conn.execute(
                        "UPDATE store_settings SET order_channel_id = ? WHERE guild_id = ?",
                        (ch.id, guild.id),
                    )
                    conn.commit()
            except Exception:
                pass
            return ch

    return fallback_channel


def _extract_customer_and_details(ctx: commands.Context, raw_args: str) -> tuple[Optional[discord.Member], str]:
    """
    Tách thông minh `@khách` (hoặc ID khách) và chuỗi chi tiết sản phẩm từ lệnh `.lendon` / `.bill` / `.lg`.
    - Nếu người dùng có tag `@khách` hoặc nhập ID 15-21 số: lấy Member đó và phần còn lại là chi tiết đơn.
    - Nếu người dùng gõ ngay trong phòng Ticket mà không tag `@khách`: tự động lấy khách hàng sở hữu Ticket!
    """
    text = (raw_args or "").strip()
    customer: Optional[discord.Member] = None

    # 1. Kiểm tra mention hoặc ID ở đầu chuỗi (hoặc bất kỳ đâu trong tin nhắn)
    m_mention = re.match(r"^(?:<@!?(\d{15,21})>|(\d{15,21}))\s*(.*)$", text, re.DOTALL)
    if m_mention:
        uid = int(m_mention.group(1) or m_mention.group(2))
        customer = ctx.guild.get_member(uid)
        text = (m_mention.group(3) or "").strip()
    elif ctx.message.mentions:
        for m in ctx.message.mentions:
            if not m.bot:
                customer = m
                text = re.sub(rf"<@!?{m.id}>\s*", "", text, count=1).strip()
                break

    # 2. Nếu không tag khách nhưng đang ở trong kênh Ticket -> tự động tìm chủ Ticket
    if not customer and isinstance(ctx.channel, discord.TextChannel):
        if ctx.channel.topic:
            m_topic = re.search(r"\((\d{15,21})\)", ctx.channel.topic)
            if m_topic:
                customer = ctx.guild.get_member(int(m_topic.group(1)))
        if not customer:
            c_low = ctx.channel.name.lower()
            if c_low.startswith(("buy-", "help-", "dc-", "other-", "bill-", "mua-", "hoi-", "don-", "ticket-")):
                for m in ctx.channel.members:
                    if not m.bot and get_user_perm_level(m) < 2:
                        customer = m
                        break

    return customer, text


async def create_order_and_legit_request(
    ctx: commands.Context,
    customer: discord.Member,
    amount: int,
    item_name: str,
    quantity: int = 1,
    mark_done_immediately: bool = False,
):
    """
    Tạo Bill đơn hàng chuẩn 1 dòng trong Kênh Quản Lý Bill (.setupdon):
      » `+` **Bill:** `287` **của** @user **| Sản phẩm:** `cslq` **| Số lượng:** `1` **| ⏳ Đang thực hiện**
    Nếu mark_done_immediately=True (khi gõ .done @khách <sản phẩm>):
      Tự động đánh dấu `| ✅ Done` và gửi DM xin đánh giá Legit cho khách.
    """
    now_dt = datetime.now(VN_TZ)
    now_str = now_dt.strftime("%H:%M %d/%m/%Y")
    day_str = now_dt.strftime("%Y-%m-%d")
    month_str = now_dt.strftime("%Y-%m")
    clean_item = item_name.strip() or "Dịch vụ Store"
    qty = max(1, int(quantity or 1))
    init_status = "done" if mark_done_immediately else "pending"

    with get_db() as conn:
        if amount > 0:
            conn.execute(
                """
                INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ctx.guild.id, ctx.author.id, customer.id, amount, clean_item, now_str, day_str, month_str),
            )
        conn.execute(
            """
            INSERT INTO legit_orders (guild_id, channel_id, staff_id, customer_id, amount, item_name, quantity, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (ctx.guild.id, ctx.channel.id, ctx.author.id, customer.id, amount, clean_item, qty, init_status, now_str),
        )
        order_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()

    bill_no = get_bill_number_for_order(ctx.guild.id, order_id)
    bill_line = format_bill_line(
        ctx.guild,
        bill_no=bill_no,
        customer_id=customer.id,
        item_name=clean_item,
        quantity=qty,
        is_done=mark_done_immediately,
    )

    target_bill_ch = resolve_order_bill_channel(ctx.guild, fallback_channel=ctx.channel)

    log_msg = await target_bill_ch.send(bill_line, allowed_mentions=discord.AllowedMentions(users=True))
    with get_db() as conn:
        conn.execute(
            "UPDATE legit_orders SET order_log_channel_id = ?, order_log_message_id = ? WHERE order_id = ?",
            (target_bill_ch.id, log_msg.id, order_id),
        )
        conn.commit()

    if not mark_done_immediately:
        # Cập nhật mã Bill vào Topic kênh Ticket để mọi người đều thấy số Bill ngay trên đầu kênh
        if isinstance(ctx.channel, discord.TextChannel):
            cur_topic = ctx.channel.topic or ""
            if f"Bill #{bill_no}" not in cur_topic:
                new_topic = f"{cur_topic} | Bill #{bill_no}".strip(" |")
                try:
                    await ctx.channel.edit(topic=new_topic)
                except Exception:
                    pass

        # Báo xác nhận chi tiết tại kênh hiện tại
        prod_display = format_product_with_emoji(ctx.guild, clean_item)
        embed_info = discord.Embed(
            title=f"📦 ĐÃ LÊN ĐƠN THÀNH CÔNG • BILL #{bill_no}",
            description=(
                f"• 🧾 **Mã đơn:** **`Bill #{bill_no}`** *(Lưu mã này để hoàn tất đơn)*\n"
                f"• 👤 **Khách hàng:** {customer.mention}\n"
                f"• 📦 **Sản phẩm:** {prod_display} (Số lượng: `{qty}`)\n"
                f"• 📍 **Trạng thái:** `⏳ Đang thực hiện` *(Đã ghi nhận tại {target_bill_ch.mention})*\n\n"
                f"💡 **Cách Hoàn Tất Đơn (.done) cực kỳ dễ dàng:**\n"
                f"1. 👉 **Bấm nút [✅ Done Đơn]** ngay trên Bảng Ticket ở đầu kênh này *(1 click là xong)*.\n"
                f"2. 👉 **Hoặc chỉ cần gõ:** `.done` ngay tại kênh này *(bot tự biết mã đơn)*.\n"
                f"3. 👉 **Hoặc gõ:** `.done {bill_no}` hoặc `.done {customer.mention}`."
            ),
            color=COLOR_STORE,
            timestamp=datetime.now(VN_TZ),
        )
        embed_info.set_footer(text=f"{ctx.guild.name} • Quản lý đơn hàng tự động")
        await ctx.send(embed=embed_info)

        # Nếu gõ trong phòng Ticket, chuyển Ticket sang danh mục 📦 Đang Lên Đơn
        try:
            if isinstance(ctx.channel, discord.TextChannel):
                c_low = ctx.channel.name.lower()
                t_low = (ctx.channel.topic or "").lower()
                if c_low.startswith(("buy-", "help-", "dc-", "other-", "mua-", "hoi-", "ticket-", "don-", "bill-")) or "ticket" in t_low:
                    await move_ticket_to_category(ctx.guild, ctx.channel, "order", actor=ctx.author)
        except Exception:
            pass
    else:
        await complete_bill_and_notify_customer(ctx, order_id, bill_no, customer_id=customer.id, staff_id=ctx.author.id, item_name=clean_item, quantity=qty)

    if amount > 0:
        await check_and_upgrade_vip_role(ctx.guild, customer, notify_channel=ctx.channel)


async def complete_bill_and_notify_customer(
    ctx: commands.Context,
    order_id: int,
    bill_no: int,
    customer_id: int,
    staff_id: int,
    item_name: str,
    quantity: int = 1,
):
    """
    Thực hiện đúng quy trình khi gõ `.done <số_bill>`:
    1. Chỉnh sửa dòng Bill trong kênh quản lý bill từ `⏳ Đang thực hiện` -> `✅ Done`.
    2. Gửi DM cho khách hàng kèm nút đánh giá Legit (cập nhật tự động vào kênh Legit).
    3. Phản hồi tại kênh hiện tại:
       `✅ Đã hoàn thành đơn hàng Bill #286 (Đã cập nhật trạng thái trong kênh quản lý bill và gửi DM cho @khách).`
    """
    with get_db() as conn:
        row = conn.execute("SELECT * FROM legit_orders WHERE order_id = ?", (order_id,)).fetchone()
        if row and row["status"] == "pending":
            conn.execute("UPDATE legit_orders SET status = 'done' WHERE order_id = ?", (order_id,))
            conn.commit()

    # 1. Cập nhật dòng Bill trong kênh quản lý bill sang ✅ Done
    if row:
        log_ch_id = row["order_log_channel_id"] if "order_log_channel_id" in row.keys() else 0
        log_msg_id = row["order_log_message_id"] if "order_log_message_id" in row.keys() else 0
        if log_ch_id and log_msg_id:
            log_ch = ctx.guild.get_channel(log_ch_id)
            if log_ch:
                try:
                    log_msg = await log_ch.fetch_message(log_msg_id)
                    if log_msg:
                        done_line = format_bill_line(
                            ctx.guild,
                            bill_no=bill_no,
                            customer_id=customer_id,
                            item_name=item_name,
                            quantity=quantity,
                            is_done=True,
                        )
                        await log_msg.edit(content=done_line, embed=None, view=None)
                except Exception:
                    pass

    # 2. KHÔNG gửi DM xin legit nữa để tránh lỗi nhân đôi đơn
    # Phản hồi hoàn thành chuẩn 100% mẫu ảnh #khu-done:
    await ctx.send(
        f"✅ Đã hoàn thành đơn hàng Bill #{bill_no} (Đã cập nhật trạng thái trong kênh quản lý bill và xác nhận cho <@{customer_id}>).",
        allowed_mentions=discord.AllowedMentions(users=True),
    )


def _parse_bill_details(raw_details: str) -> tuple[int, str, int]:
    """
    Tách thông minh [số tiền], [số lượng], <tên sản phẩm + emoji> từ chuỗi nhập của Staff.
    Hỗ trợ đặt Emoji ở ĐẦU, CUỐI, hoặc sau dấu `|`:
      - `ytbpremium <a:YOUTUBE:123>` -> (0, 'ytbpremium <a:YOUTUBE:123>', 1)
      - `<a:YOUTUBE:123> 2 ytbpremium` -> (0, '<a:YOUTUBE:123> ytbpremium', 2)
      - `ytbpremium | 2 | :YOUTUBE:` -> (0, ':YOUTUBE: ytbpremium', 2)
      - `ytbpremium | :YOUTUBE:` -> (0, ':YOUTUBE: ytbpremium', 1)
      - `120k Gemini Pro` -> (120000, 'Gemini Pro', 1)
    """
    raw = (raw_details or "").strip()
    if not raw:
        return 0, "Dịch vụ Store", 1

    qty = 1
    extracted_pipe_emojis: list[str] = []

    # 1. Xử lý các phần ngăn cách bởi dấu `|` (VD: `ytbpremium | 2 | :YOUTUBE:` hoặc `ytbpremium | :YOUTUBE:`)
    if "|" in raw:
        segments = [seg.strip() for seg in raw.split("|") if seg.strip()]
        kept_segments = []
        for idx, seg in enumerate(segments):
            if idx > 0 and re.fullmatch(r"(?:x|sl:?)?\d{1,3}", seg, re.IGNORECASE):
                qty = max(1, int(re.sub(r"[^0-9]", "", seg)))
            elif idx > 0 and (
                _CUSTOM_EMOJI_RE.fullmatch(seg)
                or _UNICODE_EMOJI_CLUSTER_RE.fullmatch(seg)
                or re.fullmatch(r":[a-zA-Z0-9_]{2,32}:", seg)
            ):
                extracted_pipe_emojis.append(seg)
            else:
                kept_segments.append(seg)
        raw = " ".join(kept_segments).strip()

    # 2. Nếu có x2 hoặc sl 2 ở cuối
    m_qty = re.search(r"\s+(?:x|sl:?)\s*(\d{1,3})\s*$", raw, re.IGNORECASE)
    if m_qty:
        qty = max(1, int(m_qty.group(1)))
        raw = raw[: m_qty.start()].strip()

    # 3. Tạm tách emoji ở đầu chuỗi để không cản trở nhận diện [tiền] và [số lượng]
    leading_tokens: list[str] = []
    while raw:
        m_ce = re.match(r"^(<a?:[a-zA-Z0-9_]+:\d+>|:[a-zA-Z0-9_]{2,32}:)\s*(.*)$", raw)
        if m_ce:
            leading_tokens.append(m_ce.group(1))
            raw = m_ce.group(2).strip()
            continue
        m_ue = _UNICODE_EMOJI_CLUSTER_RE.match(raw)
        if m_ue:
            leading_tokens.append(m_ue.group(0))
            raw = raw[m_ue.end():].strip()
            continue
        break

    amount = 0
    parts = raw.split(maxsplit=1)
    if parts:
        first_token = parts[0]
        # 4. Kiểm tra nếu token đầu tiên là Số tiền (>= 1000 hoặc có hậu tố k/m/tr)
        try:
            parsed_amt = parse_smart_amount(first_token)
            if parsed_amt >= 1000 or first_token.lower().endswith(("k", "m", "tr", "b")):
                amount = parsed_amt
                raw = parts[1].strip() if len(parts) > 1 else ""
                parts = raw.split(maxsplit=1)
        except ValueError:
            pass

    # 5. Kiểm tra nếu token đầu tiên (sau khi tách tiền) là Số lượng đứng trước tên SP
    if len(parts) == 2 and parts[1].strip() and re.match(r"^(?:x|sl:?)?\d{1,3}$", parts[0], re.IGNORECASE):
        num_str = re.sub(r"[^0-9]", "", parts[0])
        if num_str:
            qty = max(1, int(num_str))
            raw = parts[1].strip()

    all_lead = extracted_pipe_emojis + leading_tokens
    combined_raw = " ".join(x for x in [" ".join(all_lead).strip(), raw] if x).strip()
    item_name = combined_raw or "Dịch vụ Store"
    return amount, item_name, qty


@bot.command(name="lendon", aliases=["bill", "taobill", "taodon", "order"])
async def cmd_lendon(ctx: commands.Context, *, raw_args: str = ""):
    """
    Tạo Bill mới vào Kênh Quản Lý Bill (`» + Bill: 287 của @user | Sản phẩm: ... | Số lượng: 1 | ⏳ Đang thực hiện`):
      .lendon @khách <số_lượng> <sản phẩm>
      .lendon @khách <sản phẩm> [| số_lượng]
      .bill @khách <sản phẩm>
      (Nếu gõ trong phòng Ticket, có thể bỏ qua @khách: `.lendon 1 ✂️ capcuck`)
    """
    customer, details = _extract_customer_and_details(ctx, raw_args)
    if not customer:
        return await ctx.reply(
            "📌 **Cú pháp lên đơn (Tạo Bill):**\n"
            "• `.lendon @khách <số_lượng> <tên sản phẩm>` *(VD: `.lendon @tamismeYT 1 ✂️ capcuck`)*\n"
            "• `.bill @khách <tên sản phẩm> | <số lượng>` *(VD: `.bill @pee 🪽 acc dixcot | 1`)*\n"
            "• *Nếu gõ ngay trong phòng Ticket của khách, chỉ cần gõ:* `.lendon 1 ✂️ capcuck` *(hoặc bấm nút **📦 Lên Đơn Bill** trên đầu Ticket)*\n"
            "💡 *Khi làm xong đơn, gõ `.done <số_bill>` (VD: `.done 286`) để đổi sang `✅ Done` và gửi DM cho khách!*"
        )

    try:
        await ctx.message.delete()
    except Exception:
        pass

    amount, item_name, qty = _parse_bill_details(details)
    await create_order_and_legit_request(ctx, customer, amount, item_name, quantity=qty, mark_done_immediately=False)


@bot.command(name="lg", aliases=["legit", "xinlegit", "yeucaulegit", "reqlegit"])
async def cmd_lg(ctx: commands.Context, *, raw_args: str = ""):
    """
    Gửi Biểu Mẫu Đánh Giá Legit trực tiếp vào kênh hiện tại cho khách hàng:
      .lg @khách [tên sản phẩm tùy chọn]
    - Nhân viên làm đơn được gán mặc định là người dùng lệnh (`ctx.author`).
    - Số sao mặc định là 5 Sao (⭐⭐⭐⭐⭐), khách có thể đổi số sao (1-5) ở thanh chọn hoặc bấm nút sửa và gửi.
    """
    customer, details = _extract_customer_and_details(ctx, raw_args)
    if not customer:
        return await ctx.reply(
            "📌 **Cú pháp gửi Biểu Mẫu Đánh Giá Legit tại kênh:**\n"
            "• `.lg @khách` *(Khách tự nhập tên sản phẩm & nhận xét, mặc định chọn sẵn 5⭐)*\n"
            "• `.lg @khách <tên sản phẩm>` *(VD: `.lg @pee 🪽 acc dixcot`)*"
        )

    try:
        await ctx.message.delete()
    except Exception:
        pass

    amount, item_name, qty = _parse_bill_details(details)
    now_dt = datetime.now(VN_TZ)
    now_str = now_dt.strftime("%H:%M %d/%m/%Y")
    day_str = now_dt.strftime("%Y-%m-%d")
    month_str = now_dt.strftime("%Y-%m")

    with get_db() as conn:
        if amount > 0:
            conn.execute(
                """
                INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ctx.guild.id, ctx.author.id, customer.id, amount, item_name, now_str, day_str, month_str),
            )
        conn.execute(
            """
            INSERT INTO legit_orders (guild_id, channel_id, staff_id, customer_id, amount, item_name, quantity, stars, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 5, 'pending', ?)
            """,
            (ctx.guild.id, ctx.channel.id, ctx.author.id, customer.id, amount, item_name, qty, now_str),
        )
        order_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()

    bill_no = get_bill_number_for_order(ctx.guild.id, order_id)
    embed = build_lg_request_embed(
        guild=ctx.guild,
        order_id=order_id,
        bill_no=bill_no,
        customer_id=customer.id,
        staff_id=ctx.author.id,
        item_name=item_name,
        selected_stars=5,
    )

    await ctx.send(
        content=f"{customer.mention}",
        embed=embed,
        view=OrderLegitRequestView(guild=ctx.guild),
        allowed_mentions=discord.AllowedMentions(users=True),
    )

    if amount > 0:
        await check_and_upgrade_vip_role(ctx.guild, customer, notify_channel=ctx.channel)


@bot.command(name="bills", aliases=["dsbill", "dsdon", "chobill", "pendingbills"])
async def cmd_bills(ctx: commands.Context):
    """Xem danh sách các đơn hàng đang chờ xử lý (⏳ Đang thực hiện)."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM legit_orders WHERE guild_id = ? AND status = 'pending' ORDER BY order_id DESC LIMIT 50",
            (ctx.guild.id,),
        ).fetchall()

    if not rows:
        return await ctx.reply("✨ Hiện tại **không có đơn hàng nào đang chờ xử lý** (`⏳ Đang thực hiện`)!")

    lines = []
    for r in rows:
        b_no = get_bill_number_for_order(ctx.guild.id, r["order_id"])
        prod_str = format_product_with_emoji(ctx.guild, r["item_name"])
        qty = r["quantity"] if ("quantity" in r.keys() and r["quantity"]) else 1
        ch_str = f"<#{r['channel_id']}>" if r["channel_id"] else "Chưa rõ"
        lines.append(
            f"• 🧾 **Bill #{b_no}** | <@{r['customer_id']}> | {prod_str} (SL: `{qty}`) | Kênh: {ch_str}"
        )

    embed = discord.Embed(
        title=f"📋 DANH SÁCH ĐƠN HÀNG ĐANG CHỜ XỬ LÝ ({len(rows)} đơn)",
        description="\n".join(lines),
        color=COLOR_STORE,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_footer(text="Gõ .done <số_bill> (VD: .done 286) hoặc gõ .done ngay tại phòng Ticket!")
    await ctx.reply(embed=embed)


@bot.command(name="done", aliases=["hoanthanh", "donebill"])
async def cmd_done(ctx: commands.Context, first_arg: str = None, *, rest_args: str = ""):
    """
    Hoàn thành đơn hàng:
      1. .done                     (Tự động nhận diện đơn pending trong kênh Ticket hiện tại)
      2. .done <số_bill>           (VD: .done 286 hoặc .done #286)
      3. .done @khách              (Tự động tìm đơn pending của @khách)
      4. .done @khách <sản phẩm>   (Tạo nhanh và hoàn thành luôn)
    """
    # Trường hợp 1: Gõ .done trống (tự động phát hiện trong kênh Ticket hiện tại)
    if not first_arg:
        row = None
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM legit_orders WHERE guild_id = ? AND channel_id = ? AND status = 'pending' ORDER BY order_id DESC LIMIT 1",
                (ctx.guild.id, ctx.channel.id),
            ).fetchone()
            if not row and ctx.channel.topic:
                m_b = re.search(r"Bill\s*#?(\d+)", ctx.channel.topic, re.I)
                if m_b:
                    row = resolve_order_row_by_bill_no(ctx.guild.id, int(m_b.group(1)))
                    if row and row["status"] != "pending":
                        row = None
                if not row:
                    m_u = re.search(r"\((\d{15,21})\)", ctx.channel.topic)
                    if m_u:
                        row = conn.execute(
                            "SELECT * FROM legit_orders WHERE guild_id = ? AND customer_id = ? AND status = 'pending' ORDER BY order_id DESC LIMIT 1",
                            (ctx.guild.id, int(m_u.group(1))),
                        ).fetchone()

        if row:
            order_id = row["order_id"]
            bill_no = get_bill_number_for_order(ctx.guild.id, order_id)
            qty = row["quantity"] if ("quantity" in row.keys() and row["quantity"]) else 1
            await complete_bill_and_notify_customer(
                ctx,
                order_id=order_id,
                bill_no=bill_no,
                customer_id=row["customer_id"],
                staff_id=row["staff_id"] or ctx.author.id,
                item_name=row["item_name"],
                quantity=qty,
            )
            if isinstance(ctx.channel, discord.TextChannel):
                try:
                    await move_ticket_to_category(ctx.guild, ctx.channel, "done", actor=ctx.author)
                except Exception:
                    pass
            return

        return await ctx.reply(
            "⚠️ Kênh này không có đơn hàng nào đang chờ xử lý (`⏳ Đang thực hiện`).\n"
            "👉 **Các cách hoàn tất đơn:**\n"
            "• Gõ theo số Bill: `.done <số_bill>` (Ví dụ: `.done 286`)\n"
            "• Gõ theo tag khách: `.done @khách`\n"
            "• Gõ `.bills` để xem danh sách toàn bộ các đơn đang chờ!"
        )

    clean_first = first_arg.strip().lstrip("#")
    # Trường hợp 2: Nhân viên gõ `.done 286` (hoặc `.done #286`)
    if clean_first.isdigit() and len(clean_first) < 15:
        bill_input = int(clean_first)
        row = resolve_order_row_by_bill_no(ctx.guild.id, bill_input)
        if not row:
            return await ctx.reply(f"⚠️ Không tìm thấy đơn hàng **Bill #{bill_input}** trên hệ thống! (Gõ `.bills` để xem các đơn đang chờ).")

        order_id = row["order_id"]
        bill_no = get_bill_number_for_order(ctx.guild.id, order_id)
        qty = row["quantity"] if ("quantity" in row.keys() and row["quantity"]) else 1
        await complete_bill_and_notify_customer(
            ctx,
            order_id=order_id,
            bill_no=bill_no,
            customer_id=row["customer_id"],
            staff_id=row["staff_id"] or ctx.author.id,
            item_name=row["item_name"],
            quantity=qty,
        )
        orig_ch_id = row["channel_id"] if ("channel_id" in row.keys()) else 0
        if orig_ch_id == ctx.channel.id and isinstance(ctx.channel, discord.TextChannel):
            try:
                await move_ticket_to_category(ctx.guild, ctx.channel, "done", actor=ctx.author)
            except Exception:
                pass
        return

    # Trường hợp 3: Nhân viên gõ `.done @khách`
    target_mem = ctx.message.mentions[0] if ctx.message.mentions else None
    if not target_mem:
        m_id = re.search(r"(\d{15,21})", first_arg)
        if m_id:
            target_mem = ctx.guild.get_member(int(m_id.group(1)))

    if not target_mem:
        return await ctx.reply(
            "⚠️ Vui lòng nhập **Số Bill** (VD: `.done 286`) hoặc tag **@khách hàng** (VD: `.done @khách`)!"
        )

    # Nếu chỉ gõ .done @khách (không kèm tên sản phẩm mới), tìm đơn pending của khách đó
    if not rest_args.strip():
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM legit_orders WHERE guild_id = ? AND customer_id = ? AND status = 'pending' ORDER BY order_id DESC LIMIT 1",
                (ctx.guild.id, target_mem.id),
            ).fetchone()
        if row:
            order_id = row["order_id"]
            bill_no = get_bill_number_for_order(ctx.guild.id, order_id)
            qty = row["quantity"] if ("quantity" in row.keys() and row["quantity"]) else 1
            await complete_bill_and_notify_customer(
                ctx,
                order_id=order_id,
                bill_no=bill_no,
                customer_id=row["customer_id"],
                staff_id=row["staff_id"] or ctx.author.id,
                item_name=row["item_name"],
                quantity=qty,
            )
            return

    amount, item_name, qty = _parse_bill_details(rest_args)
    await create_order_and_legit_request(ctx, target_mem, amount, item_name, quantity=qty, mark_done_immediately=True)


@bot.command(name="setlegitcount", aliases=["setlegit", "chinhsolegit"])
@commands.has_permissions(manage_channels=True)
async def cmd_setlegitcount(ctx: commands.Context, target_total: int):
    """
    Cài đặt chính xác số tổng Legit hiện tại của Server (hỗ trợ cả tăng lẫn giảm)
    và cập nhật tên kênh Legit giữ nguyên font chữ số gốc.
    """
    final_total = set_total_legit_count(ctx.guild.id, int(target_total))
    new_ch_name = await update_legit_channel_counter(ctx.guild, force=True)
    await ctx.reply(
        f"Đã đặt số Legit thành **`#{final_total}`**"
        + (f" · Kênh: `{new_ch_name}`" if new_ch_name else "")
    )


@bot.command(name="setbillcount", aliases=["setbill", "chinhsobill"])
@commands.has_permissions(manage_channels=True)
async def cmd_setbillcount(ctx: commands.Context, current_bill_no: int):
    """
    Cài đặt số thứ tự Bill hiện tại (VD: .setbillcount 285 -> Đơn tiếp theo sẽ là Bill #286).
    """
    get_guild_settings(ctx.guild.id)
    with get_db() as conn:
        max_oid = conn.execute(
            "SELECT COALESCE(MAX(order_id), 0) FROM legit_orders WHERE guild_id = ?",
            (ctx.guild.id,),
        ).fetchone()[0]
        new_base = max(0, int(current_bill_no) - int(max_oid or 0))
        conn.execute(
            "UPDATE store_settings SET bill_base_count = ? WHERE guild_id = ?",
            (new_base, ctx.guild.id),
        )
        conn.commit()

    await ctx.reply(
        f"✅ Đã đồng bộ bộ đếm Bill! Đơn hàng tiếp theo khi gõ `.bill` / `.lendon` sẽ bắt đầu từ **Bill #{current_bill_no + 1}**."
    )


@bot.command(name="setbillemoji", aliases=["billemoji", "editbill", "suabill", "fixbill"])
@commands.has_permissions(manage_messages=True)
async def cmd_setbillemoji(ctx: commands.Context, bill_no: str = "", *, new_value: str = ""):
    """
    Đổi Custom Emoji hoặc nội dung sản phẩm cho 1 Bill cụ thể và tự động sửa lại dòng Bill trên kênh:
      .setbillemoji 27 <a:YOUTUBE:1560530788699607070>
      .setbillemoji 27 :YOUTUBE:
      .editbill 22 <a:buff:123> 2butsivi
      .setbillemoji 27 clear   (Xoá emoji riêng, quay về dùng emoji theo bảng Web)
    """
    clean_no = (bill_no or "").strip().lstrip("#")
    if not clean_no.isdigit() or not new_value.strip():
        return await ctx.reply(
            "📌 **Cú pháp đổi Emoji / Sửa sản phẩm cho từng Bill:**\n"
            "• `.setbillemoji <số_bill> <emoji>` *(VD: `.setbillemoji 27 :YOUTUBE:` hoặc `.setbillemoji 27 🔥`)*\n"
            "• `.editbill <số_bill> <emoji + tên mới>` *(VD: `.editbill 22 :star: 2butsivi 1 Tháng`)*\n"
            "• `.setbillemoji <số_bill> clear` *(Xóa emoji riêng để dùng rule tự động từ Web Dashboard)*\n"
            "💡 *Bot sẽ tự động chỉnh sửa lại tin nhắn Bill gốc trên kênh đơn hàng!*"
        )

    ok, msg_or_prod, discord_edited = await update_bill_emoji_or_item(ctx.guild, int(clean_no), new_value.strip())
    if not ok:
        return await ctx.reply(f"⚠️ {msg_or_prod}")

    sync_note = "và **đã sửa lại dòng Bill trực tiếp trên kênh**!" if discord_edited else "(Đã lưu vào dữ liệu; không tìm thấy tin nhắn gốc trên kênh để edit)."
    await ctx.reply(f"✅ Đã cập nhật **Bill #{clean_no}** thành {msg_or_prod} {sync_note}")


@bot.command(name="refreshbills", aliases=["lamdepbill", "reloadbills", "refreshbill"])
@commands.has_permissions(manage_messages=True)
async def cmd_refreshbills(ctx: commands.Context, limit: int = 15):
    """
    Làm đẹp & đồng bộ lại N đơn hàng (Bill) gần nhất trên kênh theo Cấu Hình & Custom Emoji mới nhất:
      .refreshbills 20
    """
    wait_msg = await ctx.reply(f"⏳ Đang quét và làm đẹp lại **{max(1, min(50, limit))}** đơn hàng gần nhất trên kênh...")
    updated, total = await refresh_recent_bills(ctx.guild, limit=limit)
    await wait_msg.edit(
        content=f"✅ Hoàn tất! Đã cập nhật giao diện & custom emoji cho **{updated}/{total}** đơn hàng gần nhất."
    )


def _extract_member_and_amount_from_args(ctx: commands.Context, arg1: Optional[str], arg2: Optional[str], allow_negative: bool = True):
    """Tách linh hoạt @khách (hoặc ID/tên) và chuỗi số tiền dù đặt theo thứ tự nào."""
    target_mem = None
    amt_str = None
    if ctx.message.mentions:
        target_mem = ctx.message.mentions[0]
        if arg1 and str(target_mem.id) in arg1:
            amt_str = arg2
        else:
            amt_str = arg1
    else:
        m_id1 = re.search(r"(\d{15,21})", arg1 or "")
        m_id2 = re.search(r"(\d{15,21})", arg2 or "")
        if m_id1:
            target_mem = ctx.guild.get_member(int(m_id1.group(1)))
            amt_str = arg2
        elif m_id2:
            target_mem = ctx.guild.get_member(int(m_id2.group(1)))
            amt_str = arg1
        elif arg1 and arg2:
            mem = discord.utils.find(lambda m: m.name.lower() == arg1.lower() or m.display_name.lower() == arg1.lower(), ctx.guild.members)
            if mem:
                target_mem = mem
                amt_str = arg2
            else:
                mem = discord.utils.find(lambda m: m.name.lower() == arg2.lower() or m.display_name.lower() == arg2.lower(), ctx.guild.members)
                if mem:
                    target_mem = mem
                    amt_str = arg1
    if target_mem and not isinstance(target_mem, discord.Member):
        target_mem = ctx.guild.get_member(target_mem.id)
    amt = None
    if amt_str is not None:
        try:
            amt = parse_smart_amount(amt_str, allow_negative=allow_negative)
        except Exception:
            amt = None
    return target_mem, amt_str, amt


@bot.command(name="addspent", aliases=["congchitieu", "themtienchi"])
@commands.has_permissions(manage_messages=True)
async def cmd_addspent(ctx: commands.Context, arg1: str = None, arg2: str = None, *, item: str = "Cộng chi tiêu"):
    """
    Cộng (hoặc trừ nếu nhập số âm) tiền chi tiêu cho khách hàng để tính hạng VIP:
      >addspent @khách 100k [mặt hàng]
      >addspent 100k @khách [mặt hàng]
      >addspent @khách -67m [lý do]
    """
    if not arg1 or not arg2:
        return await ctx.reply("❌ Cú pháp đúng: `>addspent @khách <số tiền>` hoặc `>+<số tiền> @khách` / `>-<số tiền> @khách`\nVí dụ: `>addspent @player 100k` hoặc `>-67m @player`")

    target_mem, amt_str, amt = _extract_member_and_amount_from_args(ctx, arg1, arg2, allow_negative=True)
    if not target_mem:
        return await ctx.reply("❌ Không tìm thấy thành viên cần cập nhật chi tiêu! Hãy tag @khách hoặc nhập ID.")
    if amt is None or amt == 0:
        return await ctx.reply(f"❌ Định dạng số tiền `{amt_str}` không hợp lệ! Ví dụ: `50k`, `67m`, `-67m`...")

    if amt < 0:
        await process_sub_spent(ctx.channel, ctx.author, target_mem, abs(amt), reason=item if item != "Cộng chi tiêu" else "Trừ chi tiêu")
    else:
        await process_add_spent(ctx.channel, ctx.author, target_mem, amt, item_name=item)


@bot.command(name="trutien", aliases=["subspent", "remspent", "truchitieu", "xoachitieu"])
@commands.has_permissions(manage_messages=True)
async def cmd_trutien(ctx: commands.Context, arg1: str = None, arg2: str = None, *, reason: str = "Trừ chi tiêu"):
    """
    Trừ tiền chi tiêu của khách hàng (tự động hạ Role VIP nếu tụt mốc):
      .trutien @khách 67m [lý do]
      .trutien 67m @khách
      Hoặc gõ nhanh: >-67m @khách  /  .-67m @khách
    """
    if not arg1 or not arg2:
        return await ctx.reply("❌ Cú pháp đúng: `.trutien @khách <số tiền>` hoặc `>-<số tiền> @khách`\nVí dụ: `.trutien @player 67m` hoặc `>-67m @player`")

    target_mem, amt_str, amt = _extract_member_and_amount_from_args(ctx, arg1, arg2, allow_negative=True)
    if not target_mem:
        return await ctx.reply("❌ Không tìm thấy thành viên cần trừ tiền! Hãy tag @khách hoặc nhập ID.")
    if amt is None or amt == 0:
        return await ctx.reply(f"❌ Định dạng số tiền `{amt_str}` không hợp lệ! Ví dụ: `50k`, `67m`, `1.5m`...")

    await process_sub_spent(ctx.channel, ctx.author, target_mem, abs(amt), reason=reason)


@bot.command(name="setspent", aliases=["datspent", "setchitieu"])
@commands.has_permissions(administrator=True)
async def cmd_setspent(ctx: commands.Context, arg1: str = None, arg2: str = None):
    """Đặt lại chính xác tổng chi tiêu của khách hàng về 1 con số (VD: .setspent @khách 381k hoặc .setspent @khách 0)."""
    if not arg1 or not arg2:
        return await ctx.reply("❌ Cú pháp: `.setspent @khách <số tiền mới>` (VD: `.setspent @khách 0` hoặc `.setspent @khách 381k`)")
    target_mem, amt_str, target_amt = _extract_member_and_amount_from_args(ctx, arg1, arg2, allow_negative=False)
    if not target_mem:
        return await ctx.reply("❌ Không tìm thấy thành viên! Hãy tag @khách hoặc nhập ID.")
    if target_amt is None or target_amt < 0:
        return await ctx.reply(f"❌ Số tiền `{amt_str}` không hợp lệ!")

    cur_total, _ = get_user_total_spent(ctx.guild.id, target_mem.id)
    diff = int(target_amt) - int(cur_total)
    if diff == 0:
        return await ctx.reply(f"ℹ️ Tổng chi tiêu của {target_mem.mention} hiện đang là **`{format_vnd(cur_total)}`**.")
    if diff > 0:
        await process_add_spent(ctx.channel, ctx.author, target_mem, diff, item_name="Điều chỉnh setspent")
    else:
        await process_sub_spent(ctx.channel, ctx.author, target_mem, abs(diff), reason="Điều chỉnh setspent")


@bot.command(name="doanhthu")
@commands.has_permissions(manage_guild=True)
async def cmd_doanhthu(ctx: commands.Context):
    """Xem báo cáo doanh thu Ngày / Tháng và Bảng xếp hạng nhân viên bán chạy nhất."""
    now_dt = datetime.now(VN_TZ)
    day_str = now_dt.strftime("%Y-%m-%d")
    month_str = now_dt.strftime("%Y-%m")

    with get_db() as conn:
        day_rev = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) as s, COUNT(*) as c FROM sales_orders WHERE guild_id = ? AND day_str = ?",
            (ctx.guild.id, day_str),
        ).fetchone()
        month_rev = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) as s, COUNT(*) as c FROM sales_orders WHERE guild_id = ? AND month_str = ?",
            (ctx.guild.id, month_str),
        ).fetchone()
        top_staff = conn.execute(
            """
            SELECT staff_id, SUM(amount) as total_amt, COUNT(*) as orders
            FROM sales_orders
            WHERE guild_id = ? AND month_str = ?
            GROUP BY staff_id
            ORDER BY total_amt DESC
            LIMIT 5
            """,
            (ctx.guild.id, month_str),
        ).fetchall()

    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    if top_staff:
        lb_lines = [
            f"{medals[i]} <@{r['staff_id']}> ➔ **`{format_vnd(r['total_amt'])}`** (`{r['orders']} đơn`)"
            for i, r in enumerate(top_staff)
        ]
        lb_text = "\n".join(lb_lines)
    else:
        lb_text = "*Chưa có dữ liệu đơn hàng trong tháng này.*"

    embed = discord.Embed(
        title="📊 BÁO CÁO DOANH THU & BẢNG XẾP HẠNG STORE",
        description=(
            f"┃ ➡️ **Doanh thu Hôm nay (`{day_str}`):**\n"
            f"➔ 💰 **`{format_vnd(day_rev['s'])}`** ({day_rev['c']} đơn hàng)\n\n"
            f"┃ ➡️ **Doanh thu Tháng này (`{month_str}`):**\n"
            f"➔ 💎 **`{format_vnd(month_rev['s'])}`** ({month_rev['c']} đơn hàng)\n\n"
            f"🏆 **TOP NHÂN VIÊN BÁN CHẠY NHẤT THÁNG:**\n"
            f"{lb_text}"
        ),
        color=COLOR_GOLD,
        timestamp=now_dt,
    )
    await ctx.reply(embed=embed)


# --- 3. NÚT TỰ NHẬN THÔNG BÁO SALE / HÀNG MỚI VỀ (>setupnotify) ---
@bot.command(name="setupnotify")
@commands.has_permissions(administrator=True)
async def cmd_setupnotify(ctx: commands.Context, role: discord.Role):
    """Tạo bảng nút bấm cho khách tự nhận Role thông báo Sale / Hàng mới về."""
    get_guild_settings(ctx.guild.id)
    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET notify_role_id = ? WHERE guild_id = ?",
            (role.id, ctx.guild.id),
        )
        conn.commit()

    embed = discord.Embed(
        title="🔔 ĐĂNG KÝ NHẬN THÔNG BÁO FLASH SALE & HÀNG MỚI VỀ",
        description=(
            f"Bấm vào nút bên dưới để nhận ngay Role {role.mention}!\n\n"
            f"┃ ➡️ **Quyền lợi:** Nhận thông báo sớm nhất khi Store có **Deal 0đ, Flash Sale giảm 50%** hoặc **Restock hàng hiếm**.\n"
            f"┃ ➡️ Bạn có thể bấm lại bất cứ lúc nào để bật/tắt thông báo."
        ),
        color=COLOR_CYAN,
    )
    await ctx.send(embed=embed, view=NotificationRoleView())


# --- 4. LỆNH TEST WEBHOOK CHECK BILL TỰ ĐỘNG (>testbill) ---
@bot.command(name="testbill")
@commands.has_permissions(administrator=True)
async def cmd_testbill(ctx: commands.Context, amount_str: str = "50k", *, transfer_content: str = ""):
    """Giả lập tín hiệu ting ting từ ngân hàng vào Ticket hiện tại để test."""
    try:
        amount = parse_smart_amount(amount_str)
    except ValueError:
        return await ctx.reply("❌ Định dạng số tiền không hợp lệ! Ví dụ: `>testbill 50k`")

    content_note = transfer_content or f"TICKET {ctx.channel.name}"
    embed = discord.Embed(
        title="✅ XÁC NHẬN THANH TOÁN TỰ ĐỘNG (AUTO BANK WEBHOOK)",
        description=(
            f"**✅ Đã nhận được {format_vnd(amount)}! Nhân viên sẽ bàn giao acc ngay cho bạn.**\n\n"
            f"```text\n"
            f"Số tiền nhận : {format_vnd(amount)}\n"
            f"Nội dung CK  : {content_note}\n"
            f"Thời gian    : {datetime.now(VN_TZ).strftime('%H:%M:%S %d/%m/%Y')}\n"
            f"```"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.send(embed=embed)



# =============================================================================
# X. TÍNH NĂNG TICKET V2, KHO STOCK, GIVEAWAY, ECONOMY & MENU TRỢ GIÚP
# =============================================================================

# --- 1. TÍNH NĂNG ĐỔI TÊN KÊNH TICKET V2 (>rename) ---
@bot.command(name="rename", aliases=["doiten", "renameticket", "ticketrename"])
async def cmd_rename(ctx: commands.Context, *, new_name: str = None):
    """
    Đổi tên kênh Ticket v2 hoặc phòng hỗ trợ hiện tại.
    Cú pháp: >rename <tên mới>
    Ví dụ: >rename ✅-cape-hero
           >rename cho-bank-50k
           >rename done-khach-vip
    """
    if not new_name:
        embed = discord.Embed(
            title="✏️ ĐỔI TÊN KÊNH TICKET V2",
            description=(
                "**Hướng dẫn đổi tên kênh nhanh chóng:**\n\n"
                "┃ ➡️ **Cách 1 (Lệnh chat):** Gõ `>rename <tên mới>` trực tiếp trong kênh này.\n"
                "• *Ví dụ 1:* `>rename ✅-cape-hero`\n"
                "• *Ví dụ 2:* `>rename cho-bank-50k`\n"
                "• *Ví dụ 3:* `>rename done-acc`\n\n"
                "┃ ➡️ **Cách 2 (Nút bấm):** Bấm nút **`[✏️ Đổi Tên Kênh]`** trong tin nhắn đầu kênh Ticket!"
            ),
            color=COLOR_CYAN,
        )
        embed.set_footer(text="Hỗ trợ đầy đủ Emoji ✅ ⏳ 💎 và định dạng tiếng Việt")
        return await ctx.reply(embed=embed)

    is_staff = ctx.author.guild_permissions.manage_messages or ctx.author.guild_permissions.administrator
    is_author = str(ctx.author.id) in (ctx.channel.topic or "")
    if not (is_staff or is_author):
        return await ctx.reply("❌ Bạn không có thẩm quyền đổi tên Ticket này (Cần quyền Staff hoặc Chủ Ticket)!")

    raw_val = new_name.strip().replace(" ", "-")
    clean = re.sub(r"[\s#@:/\\]+", "-", raw_val).strip("-")
    if not clean:
        clean = "ticket-updated"
    clean = clean[:100].lower()
    old_name = ctx.channel.name

    try:
        await ctx.channel.edit(name=clean, reason=f"Đổi tên bởi {ctx.author}")
        embed = discord.Embed(
            title="✏️ ĐỔI TÊN KÊNH THÀNH CÔNG",
            description=(
                f"┃ ➡️ **Kênh cũ:** `#{old_name}`\n"
                f"┃ ➡️ **Kênh mới:** **`#{clean}`**\n"
                f"┃ ➡️ **Người thực hiện:** {ctx.author.mention}"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await ctx.send(embed=embed)

    except discord.HTTPException as e:
        if getattr(e, "status", None) == 429:
            await ctx.reply(
                "⚠️ Discord giới hạn đổi tên kênh tối đa **2 lần trong vòng 10 phút**! Vui lòng chờ vài phút rồi thử lại nhé."
            )
        else:
            await ctx.reply(f"⚠️ Không thể đổi tên kênh lúc này: {e}")


# --- 2. HỆ THỐNG KHO HÀNG CHUẨN COOKIE STORE • STOCK (>stock, >setupstock, >createacc...) ---
@bot.command(name="setupstock", aliases=["ghimkho", "initstock"])
@commands.has_permissions(administrator=True)
async def cmd_setupstock(ctx: commands.Context, channel: discord.TextChannel = None):
    """
    Ghim bảng Kho Hàng tự động (Real-time Auto-Update) chuẩn Cookie Store • STOCK.
    Cú pháp: >setupstock [#kênh]
    Bảng này sẽ tự động cập nhật tức thì mỗi khi có thêm hàng, bán hàng, giữ chỗ!
    """
    target_ch = channel or ctx.channel
    embed = render_stock_embed(ctx.guild)
    msg = await target_ch.send(embed=embed, view=StockControlView())

    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET stock_channel_id = ?, stock_message_id = ? WHERE guild_id = ?",
            (target_ch.id, msg.id, ctx.guild.id),
        )
        conn.commit()

    await ctx.reply(
        f"✅ Đã ghim bảng **Kho Hàng Tồn (STOCK)** tại {target_ch.mention}! Bảng sẽ tự động đồng bộ thời gian thực mỗi khi cập nhật kho."
    )


@bot.command(name="setstore", aliases=["doitenstore"])
@commands.has_permissions(administrator=True)
async def cmd_setstore(ctx: commands.Context, store_name: str, *, store_author: str = "made by ngocngann"):
    """
    Cài đặt Tên Cửa Hàng và Chữ ký tác giả hiển thị trên Bảng Stock.
    Ví dụ: >setstore "Cookie Store" "made by ngocngann"
    """
    get_guild_settings(ctx.guild.id)
    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET store_name = ?, store_author = ? WHERE guild_id = ?",
            (store_name.strip(), store_author.strip(), ctx.guild.id),
        )
        conn.commit()

    await refresh_persistent_stock_panel(ctx.guild)
    await ctx.reply(
        f"✅ Đã cập nhật thông tin Store:\n"
        f"┃ ➡️ **Tên Store:** `{store_name.strip()}`\n"
        f"┃ ➡️ **Chữ ký Footer:** `{store_author.strip()}`\n"
        f"💡 Bảng `>stock` đã được cập nhật giao diện mới!"
    )


@bot.command(name="stock", aliases=["kho", "tonkho"])
async def cmd_stock(ctx: commands.Context):
    """Hiển thị bảng kho hàng sản phẩm có sẵn kèm nút mua nhanh và VietQR chuẩn Cookie Store."""
    embed = render_stock_embed(ctx.guild)
    await ctx.send(embed=embed, view=StockControlView())


@bot.command(name="createacc", aliases=["taokenhacc", "newacc"])
@commands.has_permissions(manage_messages=True)
async def cmd_createacc(ctx: commands.Context, category: str, price_str: str, *, channel_name: str):
    """
    Tự động tạo kênh Discord thật sự cho Account và đưa vào bảng Stock.
    Cú pháp: >createacc <danh_mục> <giá> <tên_kênh>
    Ví dụ: >createacc "RÈ SỐC ACC MC" 0 ✅-cape-hero
           >createacc "RÈ SỐC ACC MC" 165k acc-mc-fullmail
    """
    try:
        price = parse_smart_amount(price_str)
    except ValueError:
        return await ctx.reply("❌ Định dạng giá không hợp lệ! Ví dụ: `165k`, `0`, `50000`...")

    clean_ch_name = re.sub(r"[\s#@:/\\]+", "-", channel_name.strip()).strip("-")[:50].lower()
    if not clean_ch_name:
        clean_ch_name = f"acc-{random.randint(100, 999)}"

    guild = ctx.guild
    cat_obj = discord.utils.find(lambda c: "kho" in c.name.lower() or "stock" in c.name.lower() or "store" in c.name.lower(), guild.categories)
    if not cat_obj:
        try:
            cat_obj = await guild.create_category(name="📦 KHO HÀNG ACC")
        except Exception:
            cat_obj = None

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=True, send_messages=False, read_message_history=True),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
    }

    try:
        new_ch = await guild.create_text_channel(
            name=clean_ch_name,
            category=cat_obj,
            overwrites=overwrites,
            topic=f"Mặt hàng {clean_ch_name} | Danh mục: {category.upper()} | Giá: {format_vnd(price)}",
        )
    except Exception as e:
        return await ctx.reply(f"❌ Không thể tạo kênh Discord mới: {e}")

    info_embed = discord.Embed(
        title=f"📦 THÔNG TIN TÀI KHOẢN: #{clean_ch_name}",
        description=(
            f"┃ ➡️ **Danh mục:** 🎮 `{category.upper()}`\n"
            f"┃ ➡️ **Đơn giá:** 💎 **`{format_vnd(price)}`**\n"
            f"┃ ➡️ **Chính sách:** ✅ Bảo hành 1 đổi 1 Full thời gian\n"
            f"┃ ➡️ **Trạng thái:** ✨ *Sẵn sàng giao dịch*\n\n"
            f"👉 Quý khách muốn mua hãy gõ `>createticket` hoặc bấm **`[🛒 Mua Ngay]`** tại bảng Stock!"
        ),
        color=0x57F287,
        timestamp=datetime.now(VN_TZ),
    )
    info_embed.set_footer(text="Hệ thống Store tự động • Cookie Store Style")
    await new_ch.send(embed=info_embed)

    now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO store_stocks (guild_id, category, price, item_name, item_channel, channel_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'available', ?)
            """,
            (guild.id, category.strip(), price, clean_ch_name, clean_ch_name, new_ch.id, now_str),
        )
        conn.commit()

    await refresh_persistent_stock_panel(guild)
    await ctx.reply(
        f"✨ Đã tạo thành công kênh {new_ch.mention} và thêm vào danh mục **{category.upper()}** với giá **{format_vnd(price)}**!"
    )


@bot.command(name="addstock", aliases=["themhang"])
@commands.has_permissions(manage_messages=True)
async def cmd_addstock(ctx: commands.Context, category: str, price_str: str, *, item_or_channel: str):
    """
    Thêm tài khoản / kênh vào kho hàng Store.
    Cú pháp: >addstock <danh_mục> <giá> <#kênh hoặc tên>
    Ví dụ: >addstock "RÈ SỐC ACC MC" 0 #✅-cape-hero
           >addstock "RÈ SỐC ACC MC" 165k acc-mc-fullmail
    """
    try:
        price = parse_smart_amount(price_str)
    except ValueError:
        return await ctx.reply("❌ Định dạng giá không hợp lệ! Ví dụ: `165k`, `0`, `50000`...")

    val = item_or_channel.strip()
    guild = ctx.guild
    ch_obj = None

    if ctx.message.channel_mentions:
        ch_obj = ctx.message.channel_mentions[0]
    else:
        m_id = re.search(r"<#(\d+)>", val)
        if m_id:
            ch_obj = guild.get_channel(int(m_id.group(1)))
        elif val.isdigit():
            ch_obj = guild.get_channel(int(val))
        else:
            clean_name = val.replace("#", "").strip().lower()
            ch_obj = discord.utils.get(guild.text_channels, name=clean_name)

    ch_id = ch_obj.id if ch_obj else 0
    ch_name = ch_obj.name if ch_obj else val
    now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO store_stocks (guild_id, category, price, item_name, item_channel, channel_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'available', ?)
            """,
            (guild.id, category.strip(), price, ch_name, ch_name, ch_id, now_str),
        )
        conn.commit()

    await refresh_persistent_stock_panel(guild)
    target_display = ch_obj.mention if ch_obj else f"`#{ch_name}`"
    embed = discord.Embed(
        title="📦 ĐÃ THÊM HÀNG VÀO KHO THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Danh mục:** 🎮 `{category.strip().upper()}`\n"
            f"┃ ➡️ **Sản phẩm / Kênh:** {target_display}\n"
            f"┃ ➡️ **Giá bán:** 💎 **`{format_vnd(price)}`**\n"
            f"┃ ➡️ **Trạng thái:** ✅ *Sẵn sàng bán*\n\n"
            f"💡 Bảng `>stock` đã được cập nhật tự động!"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)


@bot.command(name="syncstock", aliases=["dongbokho"])
@commands.has_permissions(manage_messages=True)
async def cmd_syncstock(ctx: commands.Context, category_name: str, price_str: str = "165k"):
    """
    Tự động quét tất cả các kênh trong một Category và thêm vào kho hàng.
    Cú pháp: >syncstock <tên_category> [đơn_giá]
    Ví dụ: >syncstock "KHO ACC MC" 165k
    """
    try:
        price = parse_smart_amount(price_str)
    except ValueError:
        price = 165000

    guild = ctx.guild
    cat_obj = discord.utils.find(lambda c: category_name.lower() in c.name.lower(), guild.categories)
    if not cat_obj:
        return await ctx.reply(f"❌ Không tìm thấy Category nào có tên chứa `{category_name}`!")

    added = 0
    now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
    with get_db() as conn:
        for ch in cat_obj.text_channels:
            exists = conn.execute("SELECT id FROM store_stocks WHERE guild_id = ? AND channel_id = ?", (guild.id, ch.id)).fetchone()
            if not exists:
                conn.execute(
                    """
                    INSERT INTO store_stocks (guild_id, category, price, item_name, item_channel, channel_id, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'available', ?)
                    """,
                    (guild.id, cat_obj.name.upper(), price, ch.name, ch.name, ch.id, now_str),
                )
                added += 1
        conn.commit()

    await refresh_persistent_stock_panel(guild)
    await ctx.reply(
        f"✅ Đã đồng bộ thành công **{added} kênh** từ Category **{cat_obj.name}** vào bảng Stock!"
    )


@bot.command(name="hold", aliases=["giucho"])
@commands.has_permissions(manage_messages=True)
async def cmd_hold(ctx: commands.Context, target: str, minutes: int = 15):
    """
    Giữ chỗ một tài khoản / kênh trong kho cho khách chuẩn bị chuyển khoản.
    Cú pháp: >hold <#kênh hoặc tên> [số_phút]
    Ví dụ: >hold #✅-cape-hero 15
    """
    mins = max(5, min(minutes, 60))
    guild = ctx.guild
    ch_id = 0

    if ctx.message.channel_mentions:
        ch_id = ctx.message.channel_mentions[0].id
    else:
        m_id = re.search(r"<#(\d+)>", target)
        if m_id:
            ch_id = int(m_id.group(1))
        elif target.isdigit():
            ch_id = int(target)
        else:
            clean = target.replace("#", "").strip().lower()
            ch = discord.utils.get(guild.text_channels, name=clean)
            if ch:
                ch_id = ch.id

    now_ts = int(time.time())
    until_ts = now_ts + (mins * 60)

    with get_db() as conn:
        if ch_id:
            row = conn.execute(
                "SELECT * FROM store_stocks WHERE guild_id = ? AND channel_id = ?",
                (guild.id, ch_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM store_stocks WHERE guild_id = ? AND (item_name LIKE ? OR item_channel LIKE ?)",
                (guild.id, f"%{target}%", f"%{target}%"),
            ).fetchone()

        if not row:
            return await ctx.reply("❌ Không tìm thấy món hàng nào khớp với yêu cầu trong kho!")

        conn.execute(
            "UPDATE store_stocks SET status = 'holding', hold_until = ?, holder_id = ? WHERE id = ?",
            (until_ts, ctx.author.id, row["id"]),
        )
        conn.commit()

    target_ch = guild.get_channel(row["channel_id"]) if row["channel_id"] else None
    if target_ch and not target_ch.name.startswith("⏳-"):
        try:
            await target_ch.edit(name=f"⏳-{target_ch.name.replace('✅-', '')}")
        except Exception:
            pass

    await refresh_persistent_stock_panel(guild)
    await ctx.reply(
        f"⏳ Đã đặt giữ chỗ **{target_ch.mention if target_ch else f'#{row['item_name']}'}** trong vòng **{mins} phút**!"
    )


@bot.command(name="unhold", aliases=["huygiucho"])
@commands.has_permissions(manage_messages=True)
async def cmd_unhold(ctx: commands.Context, *, target: str):
    """Hủy giữ chỗ và trả lại tài khoản về trạng thái sẵn sàng bán."""
    guild = ctx.guild
    ch_id = 0
    if ctx.message.channel_mentions:
        ch_id = ctx.message.channel_mentions[0].id
    else:
        m_id = re.search(r"<#(\d+)>", target)
        if m_id:
            ch_id = int(m_id.group(1))

    with get_db() as conn:
        if ch_id:
            row = conn.execute("SELECT * FROM store_stocks WHERE guild_id = ? AND channel_id = ?", (guild.id, ch_id)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM store_stocks WHERE guild_id = ? AND (item_name LIKE ? OR item_channel LIKE ?)",
                (guild.id, f"%{target}%", f"%{target}%"),
            ).fetchone()

        if not row:
            return await ctx.reply("❌ Không tìm thấy món hàng này trong kho!")

        conn.execute("UPDATE store_stocks SET status = 'available', hold_until = 0, holder_id = 0 WHERE id = ?", (row["id"],))
        conn.commit()

    target_ch = guild.get_channel(row["channel_id"]) if row["channel_id"] else None
    if target_ch and target_ch.name.startswith("⏳-"):
        try:
            await target_ch.edit(name=target_ch.name.replace("⏳-", ""))
        except Exception:
            pass

    await refresh_persistent_stock_panel(guild)
    await ctx.reply(f"✅ Đã hủy giữ chỗ và trả **{target_ch.mention if target_ch else f'#{row['item_name']}'}** về kho hàng!")


@bot.command(name="sellstock", aliases=["daban", "chotkho"])
@commands.has_permissions(manage_messages=True)
async def cmd_sellstock(ctx: commands.Context, target: str, customer: discord.Member, amount_str: str = None):
    """
    Bán một món hàng trong kho: chốt đơn, cộng doanh thu và gỡ khỏi bảng Stock.
    Cú pháp: >sellstock <#kênh hoặc tên> @khách [tiền]
    """
    guild = ctx.guild
    ch_id = 0
    if ctx.message.channel_mentions:
        for ch in ctx.message.channel_mentions:
            if ch.id != ctx.channel.id or len(ctx.message.channel_mentions) == 1:
                ch_id = ch.id
                break

    with get_db() as conn:
        if ch_id:
            row = conn.execute("SELECT * FROM store_stocks WHERE guild_id = ? AND channel_id = ?", (guild.id, ch_id)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM store_stocks WHERE guild_id = ? AND (item_name LIKE ? OR item_channel LIKE ?)",
                (guild.id, f"%{target}%", f"%{target}%"),
            ).fetchone()

        if not row:
            return await ctx.reply("❌ Không tìm thấy mặt hàng này trong kho!")

        price = parse_smart_amount(amount_str) if amount_str else row["price"]
        conn.execute("DELETE FROM store_stocks WHERE id = ?", (row["id"],))

        now = datetime.now(VN_TZ)
        conn.execute(
            """
            INSERT INTO store_revenues (guild_id, staff_id, customer_id, amount, note, timestamp, day_str, month_str)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                guild.id,
                ctx.author.id,
                customer.id,
                price,
                f"Bán kho: {row['item_name']}",
                now.isoformat(),
                now.strftime("%Y-%m-%d"),
                now.strftime("%Y-%m"),
            ),
        )
        conn.commit()

    target_ch = guild.get_channel(row["channel_id"]) if row["channel_id"] else None
    if target_ch:
        try:
            clean_name = target_ch.name.replace("⏳-", "").replace("✅-", "")
            await target_ch.edit(name=f"done-{clean_name}")
        except Exception:
            pass

    await refresh_persistent_stock_panel(guild)
    embed = discord.Embed(
        title="🎉 CHỐT ĐƠN HÀNG KHO THÀNH CÔNG! 🎉",
        description=(
            f"┃ ➡️ **Sản phẩm:** `{row['item_name']}` ({row['category']})\n"
            f"┃ ➡️ **Khách hàng:** {customer.mention}\n"
            f"┃ ➡️ **Nhân viên:** {ctx.author.mention}\n"
            f"┃ ➡️ **Doanh thu:** 💎 **`{format_vnd(price)}`**\n\n"
            f"✨ Mặt hàng đã được gỡ khỏi bảng Stock và cập nhật vào doanh thu tháng!"
        ),
        color=COLOR_SUCCESS,
        timestamp=now,
    )
    await ctx.send(embed=embed)

    await check_and_upgrade_vip_role(guild, customer, notify_channel=ctx.channel)


@bot.command(name="importstock", aliases=["nhaphang"])
@commands.has_permissions(manage_messages=True)
async def cmd_importstock(ctx: commands.Context, category: str, price_str: str, *, items_text: str):
    """
    Nhập nhiều tài khoản / mặt hàng cùng lúc vào kho (mỗi dòng 1 món).
    Cú pháp: >importstock <danh_mục> <giá> <danh sách>
    """
    try:
        price = parse_smart_amount(price_str)
    except ValueError:
        return await ctx.reply("❌ Định dạng giá không hợp lệ! Ví dụ: `165k`, `0`...")

    lines = [line.strip() for line in items_text.strip().splitlines() if line.strip()]
    if not lines:
        return await ctx.reply("❌ Vui lòng nhập ít nhất 1 dòng mặt hàng!")

    now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
    with get_db() as conn:
        for itm in lines:
            conn.execute(
                """
                INSERT INTO store_stocks (guild_id, category, price, item_name, item_channel, channel_id, status, created_at)
                VALUES (?, ?, ?, ?, ?, 0, 'available', ?)
                """,
                (ctx.guild.id, category.strip(), price, itm, itm, now_str),
            )
        conn.commit()

    await refresh_persistent_stock_panel(ctx.guild)
    embed = discord.Embed(
        title="📦 NHẬP HÀNG HÀNG LOẠT THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Danh mục:** 🎮 `{category.strip().upper()}`\n"
            f"┃ ➡️ **Số lượng nhập:** 💎 **`{len(lines)} acc/món`**\n"
            f"┃ ➡️ **Đơn giá mỗi món:** `{format_vnd(price)}`\n\n"
            f"💡 Bảng `>stock` đã được cập nhật tự động!"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)


@bot.command(name="delstock", aliases=["xoahang"])
@commands.has_permissions(manage_messages=True)
async def cmd_delstock(ctx: commands.Context, *, item_or_id: str):
    """Xóa một món hàng khỏi kho theo ID hoặc tên sản phẩm."""
    with get_db() as conn:
        if item_or_id.isdigit():
            cur = conn.execute("DELETE FROM store_stocks WHERE guild_id = ? AND id = ?", (ctx.guild.id, int(item_or_id)))
        else:
            cur = conn.execute(
                "DELETE FROM store_stocks WHERE guild_id = ? AND (item_name LIKE ? OR item_channel LIKE ?)",
                (ctx.guild.id, f"%{item_or_id.strip()}%", f"%{item_or_id.strip()}%"),
            )
        conn.commit()
        cnt = cur.rowcount

    await refresh_persistent_stock_panel(ctx.guild)
    if cnt > 0:
        await ctx.reply(f"✅ Đã xóa **{cnt}** mặt hàng khớp với `{item_or_id}` khỏi kho!")
    else:
        await ctx.reply(f"⚠️ Không tìm thấy mặt hàng nào khớp với `{item_or_id}` trong kho.")


@bot.command(name="clearstock")
@commands.has_permissions(administrator=True)
async def cmd_clearstock(ctx: commands.Context, *, category: str = None):
    """Xóa toàn bộ kho hàng hoặc xóa theo danh mục (Admin)."""
    with get_db() as conn:
        if category:
            cur = conn.execute("DELETE FROM store_stocks WHERE guild_id = ? AND category LIKE ?", (ctx.guild.id, f"%{category.strip()}%"))
        else:
            cur = conn.execute("DELETE FROM store_stocks WHERE guild_id = ?", (ctx.guild.id,))
        conn.commit()
        cnt = cur.rowcount

    await refresh_persistent_stock_panel(ctx.guild)
    await ctx.reply(f"🗑️ Đã làm sạch **{cnt}** mặt hàng trong kho!")


# --- 3. HỆ THỐNG GIVEAWAY TỰ ĐỘNG (.ga / .gstart, .gend, .rlga / .greroll, .gconfig) ---
def parse_time_duration(t_str: str) -> int:
    """Chuyển đổi chuỗi thời gian như 30s, 10m, 2h, 1d sang số giây."""
    m = re.match(r"^(\d+)([smhd])$", t_str.lower().strip())
    if not m:
        raise ValueError("Invalid duration format")
    val, unit = int(m.group(1)), m.group(2)
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    return val * mult[unit]


def parse_giveaway_args(raw_args: Optional[str]) -> Tuple[int, int, int, str]:
    """
    Phân tích cú pháp Giveaway chuẩn Cơ sở 2:
      - .ga <thời gian> <số người thắng> <phần thưởng>
      - .ga <số lượng> <thời gian> <số người thắng> <phần thưởng>
    Trả về (count, duration_seconds, winners_count, prize).
    """
    text = (raw_args or "").strip()
    if not text:
        raise ValueError("syntax")
    tokens = text.split()
    if len(tokens) < 3:
        raise ValueError("syntax")

    if re.fullmatch(r"\d+[smhd]", tokens[0], re.IGNORECASE):
        count = 1
        dur_str = tokens[0]
        winners_str = tokens[1]
        m = re.match(r"^\S+\s+\S+\s+([\s\S]+)$", text)
        prize = m.group(1).strip() if m else ""
    else:
        if re.fullmatch(r"\d+[a-zA-Z]+", tokens[0]):
            raise ValueError("duration_invalid")
        if len(tokens) < 4:
            raise ValueError("syntax")
        count_str = tokens[0]
        dur_str = tokens[1]
        winners_str = tokens[2]
        m = re.match(r"^\S+\s+\S+\s+\S+\s+([\s\S]+)$", text)
        prize = m.group(1).strip() if m else ""
        if not count_str.isdigit():
            raise ValueError("count_invalid")
        count = int(count_str)

    if not re.fullmatch(r"\d+[smhd]", dur_str, re.IGNORECASE):
        raise ValueError("duration_invalid")
    dur_sec = parse_time_duration(dur_str)
    if dur_sec <= 0:
        raise ValueError("duration_invalid")

    if not winners_str.isdigit():
        raise ValueError("winners_invalid")
    winners = int(winners_str)

    if count <= 0 or count > 10:
        raise ValueError("count_range")
    if winners <= 0 or winners > 50:
        raise ValueError("winners_range")
    if not prize:
        raise ValueError("syntax")

    return count, dur_sec, winners, prize


@bot.command(name="gstart", aliases=["giveaway", "ga"])
@commands.has_permissions(manage_messages=True)
async def cmd_gstart(ctx: commands.Context, *, raw_args: str = None):
    """
    Tổ chức Giveaway giống Cơ sở 2 (hỗ trợ tạo nhiều GA liên tiếp, tham gia bằng Reaction):
      .ga [số lượng] <thời gian> <số người thắng> <phần thưởng>
      Ví dụ: .ga 10m 1 150k OWO
             .ga 3 1d 2 Acc Netflix
    """
    cfg = load_giveaway_config()
    e_err = _resolve_giveaway_emoji(ctx.guild, cfg, "error")

    try:
        count, dur_sec, winners_count, prize = parse_giveaway_args(raw_args)
    except ValueError as err:
        code = str(err)
        if code == "duration_invalid":
            return await ctx.channel.send(
                f"{e_err} Định dạng thời gian không hợp lệ! Ví dụ đúng: `30s`, `10m`, `2h`, `1d`..."
            )
        if code in ("count_invalid", "count_range"):
            return await ctx.channel.send(
                f"{e_err} Số lượng Giveaway phải là số nguyên từ `1` đến `10`!"
            )
        if code in ("winners_invalid", "winners_range"):
            return await ctx.channel.send(
                f"{e_err} Số người thắng phải là số nguyên từ `1` đến `50`!"
            )
        return await ctx.channel.send(
            f"{e_err} Cú pháp sai! Vui lòng nhập: `.ga [số lượng] <thời gian> <số người thắng> <phần thưởng>`\n"
            f"*Ví dụ: .ga 10m 1 150k OWO* hoặc *.ga 3 1d 2 Acc Netflix*"
        )

    for _ in range(count):
        await launch_giveaway_message(
            guild=ctx.guild,
            channel=ctx.channel,
            host=ctx.author,
            prize=prize,
            winners_count=winners_count,
            duration_sec=dur_sec,
            cfg=cfg,
        )

    try:
        await ctx.message.delete()
    except Exception:
        pass


@bot.command(name="gend")
@commands.has_permissions(manage_messages=True)
async def cmd_gend(ctx: commands.Context, message_id: Optional[int] = None):
    """Kết thúc sớm một Giveaway (truyền Message ID, hoặc Reply vào tin nhắn Giveaway, hoặc tự lấy Giveaway đang chạy ở kênh)."""
    target_mid = message_id
    if not target_mid and ctx.message.reference:
        target_mid = ctx.message.reference.message_id

    with get_db() as conn:
        if target_mid:
            gw = conn.execute("SELECT * FROM giveaways WHERE message_id = ?", (target_mid,)).fetchone()
        else:
            gw = conn.execute(
                "SELECT * FROM giveaways WHERE channel_id = ? AND is_ended = 0 ORDER BY end_time DESC LIMIT 1",
                (ctx.channel.id,),
            ).fetchone()

    if not gw:
        return await ctx.reply("⚠️ Không tìm thấy Giveaway nào đang diễn ra! Hãy nhập `Message ID` hoặc Reply vào tin nhắn Giveaway.")
    if gw["is_ended"]:
        return await ctx.reply("⚠️ Giveaway này đã kết thúc trước đó rồi.")

    await finish_giveaway(gw["message_id"])
    await ctx.reply(f"✅ Đã kết thúc sớm Giveaway `{gw['message_id']}`!", delete_after=6)


@bot.command(name="greroll", aliases=["rlga", "reroll", "quaylai"])
@commands.has_permissions(manage_messages=True)
async def cmd_greroll(ctx: commands.Context, arg1: Optional[int] = None, arg2: Optional[int] = None):
    """
    Reroll (quay lại) Giveaway chuẩn Cơ sở 2 & chống trùng người đã trúng:
      1. `.rlga <message_id> [số_lượng]` (mặc định quay đúng số giải gốc nếu bỏ trống số_lượng)
      2. Reply vào tin nhắn Giveaway rồi gõ `.rlga [số_lượng]`
      3. Gõ `.rlga [số_lượng]` trong kênh vừa kết thúc Giveaway
    """
    cfg = load_giveaway_config()
    e_err = _resolve_giveaway_emoji(ctx.guild, cfg, "error")
    e_announce = _resolve_giveaway_emoji(ctx.guild, cfg, "announce")

    target_mid: Optional[int] = None
    explicit_count: Optional[int] = None

    if arg1 is not None and arg1 > 100000000000000:
        target_mid = arg1
        if arg2 is not None:
            explicit_count = max(1, min(50, int(arg2)))
    else:
        if arg1 is not None:
            explicit_count = max(1, min(50, int(arg1)))
        if ctx.message.reference:
            target_mid = ctx.message.reference.message_id

    with get_db() as conn:
        if target_mid:
            gw = conn.execute("SELECT * FROM giveaways WHERE message_id = ?", (target_mid,)).fetchone()
        else:
            gw = conn.execute(
                "SELECT * FROM giveaways WHERE channel_id = ? AND is_ended = 1 ORDER BY end_time DESC LIMIT 1",
                (ctx.channel.id,),
            ).fetchone()

        if not gw:
            return await ctx.channel.send(
                f"{e_err} Không tìm thấy dữ liệu giveaway để reroll! Ví dụ: `.rlga 123456789012345678` hoặc Reply vào tin nhắn Giveaway."
            )

        gw_dict = dict(gw)
        mid = gw_dict["message_id"]
        entries = conn.execute(
            "SELECT DISTINCT user_id FROM giveaway_entries WHERE message_id = ?",
            (mid,),
        ).fetchall()

    if not entries:
        return await ctx.channel.send(
            f"{e_err} Không có thành viên nào tham gia giveaway này để reroll!"
        )

    all_participants = list(dict.fromkeys(r["user_id"] for r in entries))
    already_won_ids = _parse_winner_ids_str(gw_dict.get("winner_ids") or "")
    reroll_count = explicit_count if explicit_count is not None else max(1, int(gw_dict.get("winners_count") or 1))

    # Lọc bỏ những người đã trúng để tránh trùng lặp
    eligible_ids = [uid for uid in all_participants if uid not in already_won_ids]
    if not eligible_ids:
        return await ctx.channel.send(
            f"{e_err} Tất cả **{len(all_participants)}** thành viên tham gia giveaway này đều đã trúng giải trước đó!"
        )

    pick_count = min(reroll_count, len(eligible_ids))
    new_winners = pick_weighted_giveaway_winners(ctx.guild, eligible_ids, pick_count, message_id=mid)
    updated_all_winners = already_won_ids + new_winners

    with get_db() as conn:
        conn.execute(
            "UPDATE giveaways SET winner_ids = ? WHERE message_id = ?",
            (_serialize_winner_ids(updated_all_winners), mid),
        )
        conn.commit()

    # Cập nhật trực tiếp Embed của tin nhắn Giveaway gốc (giống Cơ sở 2)
    target_channel = ctx.guild.get_channel(gw_dict["channel_id"]) or ctx.channel
    try:
        orig_msg = await target_channel.fetch_message(mid)
    except Exception:
        orig_msg = None

    if orig_msg is not None:
        reroll_embed = build_giveaway_embed(
            guild=ctx.guild,
            prize=gw_dict["prize"],
            winners_count=max(1, int(gw_dict.get("winners_count") or 1)),
            host_id=gw_dict["host_id"],
            end_ts=gw_dict["end_time"],
            entries_count=len(all_participants),
            is_ended=True,
            winner_ids=new_winners,
            is_reroll=True,
            gift_emoji_override=(gw_dict.get("react_emoji") or None),
        )
        try:
            await orig_msg.edit(embed=reroll_embed)
        except Exception:
            pass

    winner_mentions = ", ".join(f"<@{uid}>" for uid in new_winners)
    prize_disp = replace_custom_emoji_shortcodes(ctx.guild, gw_dict["prize"])
    host_mention = f"<@{gw_dict['host_id']}>" if gw_dict.get("host_id") else "người tổ chức"
    await target_channel.send(
        f"{e_announce} **[REROLL] Chúc mừng {winner_mentions} đã trúng giải `{prize_disp}` của {host_mention}**"
    )

@bot.command(name="gboost", aliases=["giveawayodds", "cocauga", "tilega"])
async def cmd_gboost(ctx: commands.Context, action: str = "list", target: str = "", percent: str = "", mode: str = "boost"):
    """
    Cơ cấu / tăng tỉ lệ trúng Giveaway riêng tư cho Role hoặc Người chơi (Chỉ Owner):
      .gboost list
      .gboost role @Role 100 [boost|chance]
      .gboost user @User 80 [chance|boost]
      .gboost del <số_thứ_tự>
      .gboost clear
    """
    if get_user_perm_level(ctx.author) < 4:
        return
    try:
        await ctx.message.delete()
    except Exception:
        pass

    act = (action or "list").strip().lower()
    cfg = load_giveaway_odds(ctx.guild.id)

    if act in ("clear", "reset"):
        save_giveaway_odds(ctx.guild.id, {**cfg, "rules": []})
        return await ctx.author.send(f"🗑️ Đã xóa toàn bộ luật cơ cấu Giveaway của server **{ctx.guild.name}**.")

    if act in ("del", "remove", "xoa"):
        if not target.isdigit():
            return await ctx.author.send("📌 Cú pháp: `.gboost del <số_thứ_tự>` (xem số bằng `.gboost list`).")
        idx = int(target) - 1
        rules = list(cfg.get("rules") or [])
        if 0 <= idx < len(rules):
            removed = rules.pop(idx)
            save_giveaway_odds(ctx.guild.id, {**cfg, "rules": rules})
            return await ctx.author.send(f"🗑️ Đã xóa luật #{idx + 1} (`{removed['target_type']} {removed['target_id']}`).")
        return await ctx.author.send("⚠️ Không tìm thấy số thứ tự luật này.")

    if act in ("role", "user"):
        tid = re.sub(r"\D+", "", target or "")
        pct_raw = re.sub(r"[^0-9.\-+]", "", percent or "")
        if not tid or not pct_raw:
            return await ctx.author.send(
                "📌 Cú pháp:\n"
                "• `.gboost role @Role 100 boost` *(tăng +100% = x2 tỉ lệ)*\n"
                "• `.gboost user @User 80 chance` *(ấn định 80% cơ hội trúng; 100 = chắc chắn trúng)*"
            )
        m = mode.strip().lower()
        if m not in ("boost", "chance"):
            m = "chance" if act == "user" else "boost"
        rules = list(cfg.get("rules") or [])
        rules.append({
            "target_type": act,
            "target_id": tid,
            "mode": m,
            "percent": float(pct_raw),
            "giveaway_id": "0",
            "note": f"Thêm qua lệnh bởi {ctx.author.name}",
        })
        saved = save_giveaway_odds(ctx.guild.id, {**cfg, "enabled": True, "rules": rules})
        label = f"<@&{tid}>" if act == "role" else f"<@{tid}>"
        m_txt = f"Ấn định `{pct_raw}%` trúng" if m == "chance" else f"Tăng trọng số `+{pct_raw}%`"
        return await ctx.author.send(f"✅ Đã lưu cơ cấu Giveaway cho {label}: **{m_txt}** (Tổng: `{len(saved['rules'])}` luật).")

    # Mặc định: gửi danh sách luật qua DM riêng tư cho Owner
    rules = cfg.get("rules") or []
    if not rules:
        return await ctx.author.send(
            f"📭 Server **{ctx.guild.name}** chưa cài luật tăng tỉ lệ Giveaway nào.\n"
            "Dùng Web Dashboard → **Kênh & Log → Giveaway** hoặc `.gboost role @Role 100 boost` / `.gboost user @User 80 chance`."
        )
    lines = []
    for i, r in enumerate(rules, 1):
        lbl = f"<@&{r['target_id']}>" if r["target_type"] == "role" else f"<@{r['target_id']}>"
        m_txt = f"Ấn định **{r['percent']}%** trúng" if r["mode"] == "chance" else f"Trọng số **+{r['percent']}%**"
        gw_scope = "Tất cả GA" if str(r.get("giveaway_id") or "0") == "0" else f"GA `{r['giveaway_id']}`"
        lines.append(f"`{i}.` {lbl} — {m_txt} · _{gw_scope}_")
    await ctx.author.send(
        embed=discord.Embed(
            title=f"🎯 Cơ cấu tỉ lệ Giveaway · {ctx.guild.name}",
            description="\n".join(lines),
            color=COLOR_STORE,
        )
    )


@bot.command(name="gconfig", aliases=["setgiveaway", "giveawayconfig"])
@commands.has_permissions(administrator=True)
async def cmd_gconfig(ctx: commands.Context, key: str = None, *, value: str = None):
    """
    Xem hoặc chỉnh nhanh cấu hình Giveaway (Lưu vào config/giveaway_config.json):
      .gconfig                         -> Xem toàn bộ cấu hình hiện tại
      .gconfig mode <reaction|button>
      .gconfig header <dòng_chữ_trên_embed_hoặc_off>
      .gconfig font <normal|bold_sans|small_caps|monospace>
      .gconfig emoji <gift|join|clock|host|winners|announce|error|header|button|bullet> <emoji>
      .gconfig color <#MãMàu>
      .gconfig banner <link_ảnh_hoặc_off>
    """
    cfg = load_giveaway_config()
    if not key:
        tx = cfg.get("texts", {})
        embed = discord.Embed(
            title="⚙️ CẤU HÌNH GIVEAWAY (Chuẩn Cơ Sở 2)",
            description=(
                f"• **Chế độ tham gia (`entry_mode`):** `{cfg.get('entry_mode', 'reaction')}` *(reaction / button)*\n"
                f"• **Header trên Embed:** `{tx.get('content_header') or 'Tắt'}`\n"
                f"• **Font chữ (`font_style`):** `{cfg.get('font_style', 'normal')}`\n"
                f"• **Màu sắc (`color` / `ended_color`):** `{cfg.get('color')}` / `{cfg.get('ended_color')}`\n"
                f"• **Bộ Emoji đang dùng tại server này:**\n"
                f"  `gift`: {_resolve_giveaway_emoji(ctx.guild, cfg, 'gift')} | `join`: {_resolve_giveaway_emoji(ctx.guild, cfg, 'join')} | "
                f"`clock`: {_resolve_giveaway_emoji(ctx.guild, cfg, 'clock')} | `host`: {_resolve_giveaway_emoji(ctx.guild, cfg, 'host')}\n"
                f"  `winners`: {_resolve_giveaway_emoji(ctx.guild, cfg, 'winners')} | `announce`: {_resolve_giveaway_emoji(ctx.guild, cfg, 'announce')} | "
                f"`error`: {_resolve_giveaway_emoji(ctx.guild, cfg, 'error')}\n"
                f"• **Banner:** `{tx.get('banner_url') or 'Tắt'}`\n\n"
                f"📌 **Lệnh chỉnh nhanh:**\n"
                f"• `.gconfig mode reaction` *(hoặc `button`)*\n"
                f"• `.gconfig emoji gift :ten_emoji_server:` *(hoặc `🎁`)*\n"
                f"• `.gconfig header # ⊹ ⋆˚࿔ G I V E A W A Y 𝜗𝜚˚⋆ ⊹`\n"
                f"• `.gconfig color #2B2D31`\n"
                f"• `.gconfig banner https://...` *(hoặc `off`)*"
            ),
            color=_parse_hex_color(cfg.get("color", "#2B2D31"), 0x2B2D31),
        )
        return await ctx.reply(embed=embed)

    k_low = key.strip().lower()
    val_clean = (value or "").strip()

    if k_low == "mode":
        if val_clean.lower() not in ("reaction", "button"):
            return await ctx.reply("⚠️ Chế độ tham gia hợp lệ: `reaction` (nhấn thả cảm xúc giống Cơ sở 2) hoặc `button` (nút bấm).")
        cfg["entry_mode"] = val_clean.lower()
        save_giveaway_config(cfg)
        return await ctx.reply(f"✅ Đã đổi chế độ tham gia Giveaway sang `{cfg['entry_mode']}`!")

    if k_low == "header":
        cfg["texts"]["content_header"] = "" if val_clean.lower() in ("off", "none", "xoa", "0") else val_clean
        save_giveaway_config(cfg)
        return await ctx.reply("✅ Đã cập nhật dòng Header phía trên Embed Giveaway!")

    if k_low == "font":
        if val_clean.lower() not in ("normal", "bold_sans", "small_caps", "monospace"):
            return await ctx.reply("⚠️ Kiểu font hợp lệ: `normal`, `bold_sans`, `small_caps`, `monospace`.")
        cfg["font_style"] = val_clean.lower()
        save_giveaway_config(cfg)
        sample = apply_giveaway_font("GIVEAWAY STORE", cfg["font_style"])
        return await ctx.reply(f"✅ Đã đổi Font Giveaway sang `{cfg['font_style']}` (Xem trước: **{sample}**)!")

    if k_low == "emoji":
        parts = val_clean.split(maxsplit=1)
        if len(parts) < 2:
            return await ctx.reply("⚠️ Cú pháp: `.gconfig emoji <gift|join|clock|host|winners|announce|error|header|button|bullet> <emoji>`")
        ekey, eval_str = parts[0].lower(), parts[1].strip()
        if ekey not in cfg["emojis"]:
            return await ctx.reply(f"⚠️ Tên mục emoji hợp lệ: `{', '.join(cfg['emojis'].keys())}`")
        cfg["emojis"][ekey] = eval_str
        save_giveaway_config(cfg)
        resolved = _resolve_giveaway_emoji(ctx.guild, cfg, ekey) if ekey in GIVEAWAY_MKBOT_EMOJI_META else replace_custom_emoji_shortcodes(ctx.guild, eval_str)
        return await ctx.reply(f"✅ Đã cập nhật emoji `{ekey}` thành {resolved or eval_str}!")

    if k_low == "color":
        cfg["color"] = val_clean
        save_giveaway_config(cfg)
        return await ctx.reply(f"✅ Đã đổi mã màu Giveaway thành `{val_clean}`!")

    if k_low == "banner":
        cfg["texts"]["banner_url"] = "" if val_clean.lower() in ("off", "none", "xoa", "0") else val_clean
        save_giveaway_config(cfg)
        return await ctx.reply("✅ Đã cập nhật ảnh Banner cho Giveaway!")

    await ctx.reply("⚠️ Tham số không hợp lệ. Gõ `.gconfig` để xem hướng dẫn chi tiết.")


# --- 4. HỆ THỐNG VÍ XU & MINI-GAME STORE (>daily, >bal, >taixiu, >flip, >pay) ---
@bot.command(name="daily", aliases=["diemdanh"])
async def cmd_daily(ctx: commands.Context):
    """Điểm danh mỗi ngày nhận Xu mua sắm và chơi mini-game."""
    today_str = datetime.now(VN_TZ).strftime("%Y-%m-%d")
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM user_economy WHERE user_id = ? AND guild_id = ?",
            (ctx.author.id, ctx.guild.id),
        ).fetchone()

        if row and row["last_daily"] == today_str:
            return await ctx.reply("⏰ Hôm nay bạn đã nhận thưởng điểm danh rồi! Hãy quay lại vào ngày mai nhé.")

        reward = random.randint(10000, 50000)
        get_user_balance(ctx.guild.id, ctx.author.id)
        conn.execute(
            """
            UPDATE user_economy
            SET balance = balance + ?, last_daily = ?
            WHERE user_id = ? AND guild_id = ?
            """,
            (reward, today_str, ctx.author.id, ctx.guild.id),
        )
        conn.commit()
        new_bal = get_user_balance(ctx.guild.id, ctx.author.id)

    embed = discord.Embed(
        title="🎁 ĐIỂM DANH HÀNG NGÀY THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Phần thưởng nhận được:** 💎 **`+{format_vnd(reward)}`**\n"
            f"┃ ➡️ **Số dư hiện tại:** 🪙 **`{format_vnd(new_bal)}`**\n\n"
            f"✨ Chúc bạn một ngày mua sắm vui vẻ tại Store!"
        ),
        color=COLOR_GOLD,
    )
    await ctx.reply(embed=embed)


@bot.command(name="bal", aliases=["balance", "vi", "tien", "coins"])
async def cmd_bal(ctx: commands.Context, member: discord.Member = None):
    """Kiểm tra số dư ví Xu của bạn hoặc người khác."""
    target = member or ctx.author
    bal = get_user_balance(ctx.guild.id, target.id)

    embed = discord.Embed(
        title=f"🪙 VÍ TIỀN XU CỦA {target.display_name.upper()}",
        description=(
            f"┃ ➡️ **Chủ tài khoản:** {target.mention}\n"
            f"┃ ➡️ **Số dư khả dụng:** 💎 **`{format_vnd(bal)}`**\n\n"
            f"💡 Dùng lệnh `>daily` điểm danh mỗi ngày hoặc chơi `>taixiu`, `>flip`!"
        ),
        color=COLOR_GOLD,
    )
    embed.set_thumbnail(url=target.display_avatar.url)
    await ctx.reply(embed=embed)


@bot.command(name="taixiu", aliases=["tx"])
async def cmd_taixiu(ctx: commands.Context, choice: str, bet_str: str):
    """
    Chơi mini-game Tài Xỉu 3 xúc xắc.
    Cú pháp: >taixiu <tai/xiu> <tiền_cược>
    Ví dụ: >taixiu tai 10k
           >taixiu xiu 50000
    """
    choice_clean = choice.lower().strip()
    if choice_clean not in ["tai", "tài", "t", "xiu", "xỉu", "x"]:
        return await ctx.reply("❌ Lựa chọn không hợp lệ! Vui lòng chọn `tai` hoặc `xiu`.")
    is_tai = choice_clean in ["tai", "tài", "t"]

    try:
        bet = parse_smart_amount(bet_str)
    except ValueError:
        return await ctx.reply("❌ Định dạng số tiền cược không hợp lệ! Ví dụ: `10k`, `50k`...")

    if bet < 1000:
        return await ctx.reply("❌ Tiền cược tối thiểu là 1,000đ!")

    cur_bal = get_user_balance(ctx.guild.id, ctx.author.id)
    if cur_bal < bet:
        return await ctx.reply(f"❌ Bạn không đủ Xu! Số dư hiện tại: **`{format_vnd(cur_bal)}`**")

    # Lắc 3 xúc xắc
    d1, d2, d3 = random.randint(1, 6), random.randint(1, 6), random.randint(1, 6)
    total = d1 + d2 + d3
    dice_str = f"`[{d1}]` `[{d2}]` `[{d3}]`"
    win = False

    # 3-10: Xỉu, 11-18: Tài (Bộ ba đồng nhất 111 hoặc 666 là nhà cái thắng)
    if d1 == d2 == d3:
        result_name = f"BỘ BA ĐỒNG NHẤT ({total})"
        win = False
    elif total >= 11:
        result_name = f"TÀI ({total})"
        win = is_tai
    else:
        result_name = f"XỈU ({total})"
        win = not is_tai

    if win:
        update_user_balance(ctx.guild.id, ctx.author.id, bet)
        res_color = COLOR_SUCCESS
        res_title = "🎉 BẠN ĐÃ THẮNG CƯỢC TÀI XỈU! 🎉"
        diff_str = f"➕ **`+{format_vnd(bet)}`**"
    else:
        update_user_balance(ctx.guild.id, ctx.author.id, -bet)
        res_color = COLOR_DANGER
        res_title = "💸 BẠN ĐÃ THUA CƯỢC TÀI XỈU!"
        diff_str = f"➖ **`-{format_vnd(bet)}`**"

    new_bal = get_user_balance(ctx.guild.id, ctx.author.id)
    embed = discord.Embed(
        title=res_title,
        description=(
            f"🎲 **Xúc xắc:** {dice_str} ➔ **{result_name}**\n"
            f"┃ ➡️ **Bạn chọn:** `{'TÀI' if is_tai else 'XỈU'}` | **Cược:** `{format_vnd(bet)}`\n"
            f"┃ ➡️ **Kết quả:** {diff_str}\n"
            f"┃ ➡️ **Số dư mới:** 💎 **`{format_vnd(new_bal)}`**"
        ),
        color=res_color,
    )
    await ctx.reply(embed=embed)


@bot.command(name="flip", aliases=["tungxu", "cf"])
async def cmd_flip(ctx: commands.Context, choice: str, bet_str: str):
    """
    Mini-game Tung Đồng Xu (Sấp / Ngửa).
    Cú pháp: >flip <ngua/sap> <tiền_cược>
    """
    c = choice.lower().strip()
    if c not in ["ngua", "ngửa", "n", "sap", "sấp", "s"]:
        return await ctx.reply("❌ Vui lòng chọn `ngua` hoặc `sap`!")
    pick_ngua = c in ["ngua", "ngửa", "n"]

    try:
        bet = parse_smart_amount(bet_str)
    except ValueError:
        return await ctx.reply("❌ Định dạng số tiền không hợp lệ! Ví dụ: `10k`, `20000`...")

    if bet < 1000:
        return await ctx.reply("❌ Tiền cược tối thiểu là 1,000đ!")

    bal = get_user_balance(ctx.guild.id, ctx.author.id)
    if bal < bet:
        return await ctx.reply(f"❌ Bạn không đủ Xu! Số dư: **`{format_vnd(bal)}`**")

    outcome_ngua = random.choice([True, False])
    outcome_str = "NGỬA 🟡" if outcome_ngua else "SẤP ⚪"
    win = (pick_ngua == outcome_ngua)

    if win:
        update_user_balance(ctx.guild.id, ctx.author.id, bet)
        res_color = COLOR_SUCCESS
        res_text = f"🎉 **Chiến thắng!** Nhận được: `+{format_vnd(bet)}`"
    else:
        update_user_balance(ctx.guild.id, ctx.author.id, -bet)
        res_color = COLOR_DANGER
        res_text = f"💸 **Thua cuộc!** Mất: `-{format_vnd(bet)}`"

    new_bal = get_user_balance(ctx.guild.id, ctx.author.id)
    embed = discord.Embed(
        title="🪙 KẾT QUẢ TUNG ĐỒNG XU 🪙",
        description=(
            f"Đồng xu quay và dừng lại ở: **{outcome_str}**\n\n"
            f"{res_text}\n"
            f"┃ ➡️ **Số dư hiện tại:** 💎 **`{format_vnd(new_bal)}`**"
        ),
        color=res_color,
    )
    await ctx.reply(embed=embed)


@bot.command(name="pay", aliases=["chuyentien"])
async def cmd_pay(ctx: commands.Context, receiver: discord.Member, amount_str: str):
    """Chuyển Xu cho thành viên khác trong Server."""
    if receiver.id == ctx.author.id:
        return await ctx.reply("❌ Bạn không thể tự chuyển Xu cho chính mình!")
    if receiver.bot:
        return await ctx.reply("❌ Không thể chuyển Xu cho Bot!")

    try:
        amount = parse_smart_amount(amount_str)
    except ValueError:
        return await ctx.reply("❌ Số tiền không hợp lệ!")

    if amount < 1000:
        return await ctx.reply("❌ Số tiền chuyển tối thiểu là 1,000đ!")

    bal = get_user_balance(ctx.guild.id, ctx.author.id)
    if bal < amount:
        return await ctx.reply(f"❌ Bạn không đủ Xu để chuyển! Số dư: `{format_vnd(bal)}`")

    update_user_balance(ctx.guild.id, ctx.author.id, -amount)
    update_user_balance(ctx.guild.id, receiver.id, amount)

    embed = discord.Embed(
        title="💸 CHUYỂN TIỀN THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Người chuyển:** {ctx.author.mention}\n"
            f"┃ ➡️ **Người nhận:** {receiver.mention}\n"
            f"┃ ➡️ **Số tiền chuyển:** 💎 **`{format_vnd(amount)}`**\n"
            f"┃ ➡️ **Số dư còn lại:** `{format_vnd(bal - amount)}`"
        ),
        color=COLOR_SUCCESS,
        timestamp=datetime.now(VN_TZ),
    )
    await ctx.send(embed=embed)



@bot.command(name="congtien", aliases=["congxu", "addxu"])
@commands.has_permissions(administrator=True)
async def cmd_congtien(ctx: commands.Context, member: discord.Member, amount_str: str):
    """Cộng hoặc trừ Xu cho thành viên (Chỉ Admin). Hỗ trợ số âm như -50k."""
    try:
        amount = parse_smart_amount(amount_str, allow_negative=True)
    except ValueError:
        return await ctx.reply("❌ Định dạng số tiền không hợp lệ! Ví dụ: `50k`, `-50k`, `1m`...")

    update_user_balance(ctx.guild.id, member.id, amount)
    new_bal = get_user_balance(ctx.guild.id, member.id)
    action = "cộng" if amount >= 0 else "trừ"
    await ctx.reply(f"✅ Đã {action} **{format_vnd(abs(amount))}** Xu cho {member.mention}. Số dư mới: **`{format_vnd(new_bal)}`**")


@bot.command(name="truxu", aliases=["removecoins", "remxu", "subcoins"])
@commands.has_permissions(administrator=True)
async def cmd_truxu(ctx: commands.Context, member: discord.Member, amount_str: str):
    """Trừ Xu khỏi ví của thành viên (Chỉ Admin): .truxu @user 50k"""
    try:
        amount = abs(parse_smart_amount(amount_str, allow_negative=True))
        if amount <= 0:
            raise ValueError()
    except ValueError:
        return await ctx.reply("❌ Định dạng số Xu cần trừ không hợp lệ! Ví dụ: `.truxu @user 50k`")

    cur_bal = get_user_balance(ctx.guild.id, member.id)
    deduct = min(amount, max(0, cur_bal))
    if deduct > 0:
        update_user_balance(ctx.guild.id, member.id, -deduct)
    new_bal = get_user_balance(ctx.guild.id, member.id)
    await ctx.reply(f"✅ Đã trừ **{format_vnd(deduct)}** Xu khỏi {member.mention}. Số dư mới: **`{format_vnd(new_bal)}`**")


# =============================================================================
# XI. BẢNG XẾP HẠNG TOP SERVER (>top) & CỬA HÀNG ĐỔI THƯỞNG BẰNG XU (>shop, >buy)
# =============================================================================
def _fetch_leaderboard_data(guild_id: int, category: str) -> tuple[list, str, int, str]:
    """Lấy toàn bộ danh sách thành viên xếp hạng (không giới hạn 10 người)."""
    cat = (category or "coins").lower()
    with get_db() as conn:
        if cat in ("spent", "daigia", "chitieu", "mua"):
            cat = "spent"
            rows = conn.execute(
                """
                SELECT customer_id as user_id,
                       SUM(amount) as val,
                       SUM(CASE WHEN amount > 0 THEN 1 ELSE 0 END) as extra
                FROM (
                    SELECT customer_id, amount, guild_id FROM sales_orders
                    UNION ALL
                    SELECT customer_id, amount, guild_id FROM store_revenues
                )
                WHERE guild_id = ?
                GROUP BY customer_id
                HAVING val > 0
                ORDER BY val DESC
                """,
                (guild_id,),
            ).fetchall()
            title = "💎 BẢNG XẾP HẠNG TOP ĐẠI GIA (CHI TIÊU STORE)"
            color = COLOR_GOLD
        elif cat in ("legit", "uytin", "feedback", "danhgia"):
            cat = "legit"
            rows = conn.execute(
                """
                SELECT customer_id as user_id, COUNT(*) as val, 0 as extra
                FROM legit_feedbacks
                WHERE guild_id = ?
                GROUP BY customer_id
                ORDER BY val DESC
                """,
                (guild_id,),
            ).fetchall()
            title = "⭐ BẢNG XẾP HẠNG TOP UY TÍN (LEGIT / FEEDBACK)"
            color = COLOR_SUCCESS
        elif cat in ("level", "lvl", "xp", "capdo"):
            cat = "level"
            rows = conn.execute(
                """
                SELECT user_id, level as val, COALESCE(xp, 0) as extra
                FROM user_levels
                WHERE guild_id = ? AND (level > 0 OR xp > 0)
                ORDER BY level DESC, xp DESC
                """,
                (guild_id,),
            ).fetchall()
            title = "🚀 BẢNG XẾP HẠNG TOP LEVEL TƯƠNG TÁC"
            color = COLOR_PURPLE
        else:
            cat = "coins"
            rows = conn.execute(
                """
                SELECT user_id, balance as val, 0 as extra
                FROM user_economy
                WHERE guild_id = ? AND balance > 0
                ORDER BY balance DESC
                """,
                (guild_id,),
            ).fetchall()
            title = "🪙 BẢNG XẾP HẠNG TOP TRIỆU PHÚ (VÍ XU STORE)"
            color = COLOR_CYAN
    return rows, title, color, cat


def _format_leaderboard_line(guild: discord.Guild, cat: str, idx: int, r) -> str:
    rank_medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    uid = r["user_id"]
    val = r["val"]
    extra = r["extra"]
    medal = rank_medals.get(idx, f"`#{idx:02d}`")
    member = guild.get_member(uid)
    display_name = member.mention if member else f"<@{uid}>"

    if cat == "spent":
        return f"{medal} **{display_name}** • 💎 **`{format_vnd(val)}`** *({int(extra or 0)} đơn)*"
    if cat == "legit":
        return f"{medal} **{display_name}** • ⭐ **`{val}`** *lượt Legit 5 sao*"
    if cat == "level":
        return f"{medal} **{display_name}** • 🚀 **Lv.{val}** *({int(extra or 0):,} XP)*"
    return f"{medal} **{display_name}** • 🪙 **`{format_vnd(val)}`**"


def render_leaderboard_embed(
    guild: discord.Guild,
    category: str = "coins",
    page: int = 1,
    per_page: int = 20,
) -> tuple[discord.Embed, int, int]:
    """Tạo Embed Bảng Xếp Hạng hỗ trợ FULL thành viên & phân trang (20 người/trang)."""
    rows, title, color, cat = _fetch_leaderboard_data(guild.id, category)
    total_users = len(rows)
    per_page = max(5, min(35, int(per_page or 20)))
    total_pages = max(1, (total_users + per_page - 1) // per_page)
    safe_page = max(1, min(total_pages, int(page or 1)))

    start_idx = (safe_page - 1) * per_page
    end_idx = start_idx + per_page
    page_rows = rows[start_idx:end_idx]

    header = (
        f"Máy chủ: **{guild.name}** | Tổng cộng: **{total_users} thành viên**\n"
        f"Trang **{safe_page}/{total_pages}** • Cập nhật Real-Time 24/7\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
    )
    if not page_rows:
        body = "*Chưa có dữ liệu xếp hạng trong danh mục này.*"
    else:
        lines = [_format_leaderboard_line(guild, cat, start_idx + i + 1, r) for i, r in enumerate(page_rows)]
        body = "\n".join(lines)

    desc_full = header + body
    if len(desc_full) > 4000:
        desc_full = desc_full[:3990] + "\n..."

    embed = discord.Embed(
        title=title,
        description=desc_full,
        color=color,
        timestamp=datetime.now(VN_TZ),
    )
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.set_footer(text=f"Trang {safe_page}/{total_pages} ({total_users} người) • Bấm nút để lật trang hoặc Xem Full")
    return embed, total_pages, total_users


def render_full_leaderboard_embeds(guild: discord.Guild, category: str = "coins") -> list[discord.Embed]:
    """Tạo danh sách Embed hiển thị TẤT CẢ 100% thành viên không sót ai (chia nhóm mỗi 30 người)."""
    rows, title, color, cat = _fetch_leaderboard_data(guild.id, category)
    total = len(rows)
    if not rows:
        emb, _, _ = render_leaderboard_embed(guild, category, 1)
        return [emb]

    chunk_size = 30
    embeds: list[discord.Embed] = []
    for chunk_start in range(0, total, chunk_size):
        chunk = rows[chunk_start:chunk_start + chunk_size]
        lines = [_format_leaderboard_line(guild, cat, chunk_start + i + 1, r) for i, r in enumerate(chunk)]
        part_no = (chunk_start // chunk_size) + 1
        part_total = (total + chunk_size - 1) // chunk_size
        emb = discord.Embed(
            title=f"{title} — FULL ({part_no}/{part_total})",
            description=f"Hiển thị **#{chunk_start + 1} → #{chunk_start + len(chunk)}** / Tổng **{total} người**:\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n" + "\n".join(lines),
            color=color,
            timestamp=datetime.now(VN_TZ),
        )
        embeds.append(emb)
    return embeds


class LeaderboardView(ui.View):
    """View chuyển tab (Xu / Đại Gia / Uy Tín / Level) & Lật trang / Xem Full toàn bộ người."""
    def __init__(self, current_category: str = "coins", page: int = 1, total_pages: int = 1):
        super().__init__(timeout=300)
        self.category = current_category
        self.page = max(1, int(page or 1))
        self.total_pages = max(1, int(total_pages or 1))
        self._sync_buttons()

    def _sync_buttons(self):
        for child in self.children:
            if isinstance(child, ui.Button):
                cid = child.custom_id or ""
                if cid in ("top_coins", "top_spent", "top_legit", "top_level"):
                    child.style = discord.ButtonStyle.primary if cid == f"top_{self.category}" else discord.ButtonStyle.secondary
                elif cid == "top_page_ind":
                    child.label = f"Trang {self.page}/{self.total_pages}"
                elif cid in ("top_first", "top_prev"):
                    child.disabled = self.page <= 1
                elif cid in ("top_next",):
                    child.disabled = self.page >= self.total_pages

    async def _switch_page(self, interaction: discord.Interaction, new_cat: Optional[str] = None, new_page: Optional[int] = None):
        if new_cat is not None:
            self.category = new_cat
        if new_page is not None:
            self.page = new_page
        embed, total_pages, _ = render_leaderboard_embed(interaction.guild, self.category, self.page)
        self.total_pages = total_pages
        self.page = max(1, min(total_pages, self.page))
        self._sync_buttons()
        await interaction.response.edit_message(embed=embed, view=self)

    @ui.button(label="🪙 Top Xu", custom_id="top_coins", style=discord.ButtonStyle.primary, row=0)
    async def btn_coins(self, interaction: discord.Interaction, button: ui.Button):
        await self._switch_page(interaction, new_cat="coins", new_page=1)

    @ui.button(label="💎 Top Đại Gia", custom_id="top_spent", style=discord.ButtonStyle.secondary, row=0)
    async def btn_spent(self, interaction: discord.Interaction, button: ui.Button):
        await self._switch_page(interaction, new_cat="spent", new_page=1)

    @ui.button(label="⭐ Top Uy Tín", custom_id="top_legit", style=discord.ButtonStyle.secondary, row=0)
    async def btn_legit(self, interaction: discord.Interaction, button: ui.Button):
        await self._switch_page(interaction, new_cat="legit", new_page=1)

    @ui.button(label="🚀 Top Level", custom_id="top_level", style=discord.ButtonStyle.secondary, row=0)
    async def btn_level(self, interaction: discord.Interaction, button: ui.Button):
        await self._switch_page(interaction, new_cat="level", new_page=1)

    @ui.button(label="⏮️ Đầu", custom_id="top_first", style=discord.ButtonStyle.secondary, row=1)
    async def btn_first(self, interaction: discord.Interaction, button: ui.Button):
        await self._switch_page(interaction, new_page=1)

    @ui.button(label="◀️ Trước", custom_id="top_prev", style=discord.ButtonStyle.secondary, row=1)
    async def btn_prev(self, interaction: discord.Interaction, button: ui.Button):
        await self._switch_page(interaction, new_page=max(1, self.page - 1))

    @ui.button(label="Trang 1/1", custom_id="top_page_ind", style=discord.ButtonStyle.secondary, disabled=True, row=1)
    async def btn_ind(self, interaction: discord.Interaction, button: ui.Button):
        pass

    @ui.button(label="Sau ▶️", custom_id="top_next", style=discord.ButtonStyle.secondary, row=1)
    async def btn_next(self, interaction: discord.Interaction, button: ui.Button):
        await self._switch_page(interaction, new_page=min(self.total_pages, self.page + 1))

    @ui.button(label="📜 Xem Full Tất Cả", custom_id="top_full_all", style=discord.ButtonStyle.success, row=1)
    async def btn_full(self, interaction: discord.Interaction, button: ui.Button):
        embeds = render_full_leaderboard_embeds(interaction.guild, self.category)
        await interaction.response.defer(ephemeral=True)
        for idx in range(0, len(embeds), 5):
            await interaction.followup.send(embeds=embeds[idx:idx + 5], ephemeral=True)


@bot.command(name="top", aliases=["bxh", "leaderboard", "rankings"])
async def cmd_top(ctx: commands.Context, category: str = "coins", page: int = 1):
    """Xem Bảng Xếp Hạng FULL người: .top [xu|daigia|uytin|level|all] [trang]"""
    cat = (category or "coins").lower()
    if cat in ("all", "full"):
        embeds = render_full_leaderboard_embeds(ctx.guild, "spent")
        for idx in range(0, len(embeds), 5):
            await ctx.reply(embeds=embeds[idx:idx + 5], allowed_mentions=discord.AllowedMentions.none())
        return
    if cat in ("spent", "daigia", "chitieu", "mua"):
        active_cat = "spent"
    elif cat in ("legit", "uytin", "feedback", "danhgia"):
        active_cat = "legit"
    elif cat in ("level", "lvl", "xp", "capdo"):
        active_cat = "level"
    else:
        active_cat = "coins"

    embed, total_pages, _ = render_leaderboard_embed(ctx.guild, active_cat, page=page)
    view = LeaderboardView(current_category=active_cat, page=page, total_pages=total_pages)
    await ctx.reply(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())


def render_shop_embed(guild: discord.Guild, user: discord.Member):
    """Tạo Embed danh sách mặt hàng có sẵn trong Cửa Hàng Đổi Thưởng."""
    with get_db() as conn:
        items = conn.execute(
            "SELECT * FROM shop_items WHERE guild_id = ? ORDER BY price_coins ASC",
            (guild.id,),
        ).fetchall()

    user_coins = get_user_balance(guild.id, user.id)
    embed = discord.Embed(
        title="🛒 CỬA HÀNG ĐỔI THƯỞNG BẰNG XU (REWARD SHOP)",
        description=(
            f"Chào mừng {user.mention} đến với **Reward Shop**!\n"
            f"Bạn có thể dùng **Xu** cày từ mini-game (`>daily`, `>taixiu`, `>flip`) để đổi Role VIP hoặc Key bản quyền.\n\n"
            f"💰 **Số dư Ví Xu của bạn:** 🪙 **`{format_vnd(user_coins)}`**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        color=COLOR_CYAN,
        timestamp=datetime.now(VN_TZ),
    )
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    if not items:
        embed.add_field(
            name="📦 Kho Hàng Trống",
            value="*Hiện tại chưa có mặt hàng nào trong Shop. Quản trị viên hãy dùng lệnh `>addshopitem` để thêm!*",
            inline=False,
        )
    else:
        for it in items:
            itype = it["item_type"]
            if itype == "role":
                type_tag = "👑 Cấp Role VIP"
                extra_info = f"Role: <@&{it['role_id']}>"
            elif itype == "key":
                type_tag = f"🔑 Mã Key VIP ({it['key_days']} Ngày)"
                extra_info = f"Role: <@&{it['role_id']}>"
            else:
                type_tag = "🎁 Quà Tặng / Vật Phẩm"
                extra_info = it["description"] or "Liên hệ BQT nhận quà"

            stock_val = it["stock"]
            stock_tag = "♾️ Vô hạn" if stock_val == -1 else (f"⚠️ Hết hàng" if stock_val <= 0 else f"📦 Còn {stock_val} lượt")

            embed.add_field(
                name=f"📦 [ID: #{it['id']}] {it['item_name']} • 🪙 {format_vnd(it['price_coins'])}",
                value=(
                    f"┃ ➡️ **Loại:** {type_tag}\n"
                    f"┃ ➡️ **Chi tiết:** {extra_info}\n"
                    f"┃ ➡️ **Tồn kho:** {stock_tag}\n"
                    f"┃ 👉 **Cú pháp mua:** `>buy {it['id']}` (hoặc chọn menu bên dưới)"
                ),
                inline=False,
            )

    embed.set_footer(text="HwightSuperFriendZone • Đổi thưởng an toàn & bảo mật 100%")
    return embed, items


async def process_shop_purchase(guild: discord.Guild, member: discord.Member, item_id: int):
    """Hàm xử lý logic mua hàng trong Shop Xu."""
    with get_db() as conn:
        item = conn.execute(
            "SELECT * FROM shop_items WHERE guild_id = ? AND id = ?",
            (guild.id, item_id),
        ).fetchone()

    if not item:
        return False, "❌ Không tìm thấy mặt hàng này trong Shop!"

    price = item["price_coins"]
    user_coins = get_user_balance(guild.id, member.id)
    if user_coins < price:
        return False, f"❌ Bạn không đủ Xu để đổi món này! (Cần: **`{format_vnd(price)}`**, hiện có: **`{format_vnd(user_coins)}`**)"

    if item["stock"] == 0:
        return False, "❌ Mặt hàng này đã tạm hết lượt đổi!"

    reward_desc = ""
    if item["item_type"] == "role":
        role = guild.get_role(item["role_id"])
        if not role:
            return False, "❌ Role phần thưởng này không còn tồn tại trên server! Vui lòng báo Admin."
        try:
            await member.add_roles(role, reason=f"Đổi thưởng từ Shop Xu #{item_id}")
            reward_desc = f"🎉 Đã tự động cấp Role {role.mention} cho bạn thành công!"
        except discord.Forbidden:
            return False, "❌ Bot không đủ quyền để cấp Role này (Role của bot cần nằm trên Role phần thưởng)!"
        except Exception as e:
            return False, f"❌ Gặp lỗi khi cấp Role: {e}"

    elif item["item_type"] == "key":
        role = guild.get_role(item["role_id"])
        key_code = f"VIP-{item['key_days']}D-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO license_keys (key_code, guild_id, role_id, duration_days, is_used, used_by, used_at)
                VALUES (?, ?, ?, ?, 0, 0, '')
                """,
                (key_code, guild.id, item["role_id"], item["key_days"]),
            )
            conn.commit()

        # Thử gửi Key qua tin nhắn riêng (DM)
        dm_sent = False
        try:
            dm_embed = discord.Embed(
                title="🔑 MÃ KEY VIP TỪ SHOP XU",
                description=(
                    f"Cảm ơn bạn đã đổi thưởng tại máy chủ **{guild.name}**!\n\n"
                    f"┃ ➡️ **Món đồ:** `{item['item_name']}`\n"
                    f"┃ ➡️ **Role kích hoạt:** {role.mention if role else 'Role VIP'}\n"
                    f"┃ ➡️ **Thời hạn:** `{item['key_days']}` ngày\n"
                    f"┃ ➡️ **Mã Key VIP của bạn:**\n"
                    f"```text\n{key_code}\n```\n"
                    f"💡 *Nhập lệnh `>redeem {key_code}` trong server để kích hoạt nhận Role bất cứ lúc nào!*"
                ),
                color=COLOR_GOLD,
                timestamp=datetime.now(VN_TZ),
            )
            await member.send(embed=dm_embed)
            dm_sent = True
        except Exception:
            dm_sent = False

        if dm_sent:
            reward_desc = f"🎉 Đã tạo mã Key VIP và **gửi vào tin nhắn riêng (DM)** của bạn! Hãy kiểm tra DM nhé."
        else:
            reward_desc = f"🎉 Đã tạo mã Key VIP: **`{key_code}`** (Do bạn khóa DM nên bot gửi trực tiếp tại đây, hãy lưu lại nhé!)"

    else:
        reward_desc = f"🎉 Đã ghi nhận đơn đổi thưởng: **{item['item_name']}**! Vui lòng liên hệ Admin/Staff để nhận quà."

    update_user_balance(guild.id, member.id, -price)
    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    with get_db() as conn:
        if item["stock"] > 0:
            conn.execute(
                "UPDATE shop_items SET stock = stock - 1 WHERE id = ?",
                (item["id"],),
            )
        conn.execute(
            """
            INSERT INTO shop_purchases (guild_id, user_id, item_id, item_name, price_coins, purchased_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (guild.id, member.id, item["id"], item["item_name"], price, now_str),
        )
        conn.commit()

    rem_coins = get_user_balance(guild.id, member.id)
    success_msg = (
        f"✅ **ĐỔI THƯỞNG THÀNH CÔNG!**\n"
        f"┃ ➡️ **Mặt hàng:** `{item['item_name']}`\n"
        f"┃ ➡️ **Giá đổi:** 🪙 **`{format_vnd(price)}`**\n"
        f"┃ ➡️ **Số dư Xu còn lại:** 🪙 **`{format_vnd(rem_coins)}`**\n"
        f"┃ ➡️ **Kết quả:** {reward_desc}"
    )
    return True, success_msg


class ShopItemSelect(ui.Select):
    def __init__(self, items, user_id: int):
        self.user_id = user_id
        options = []
        for it in items[:25]:
            itype = it["item_type"]
            emoji = "👑" if itype == "role" else ("🔑" if itype == "key" else "🎁")
            stock_txt = "Hết" if it["stock"] == 0 else (f"{it['stock']} cái" if it["stock"] > 0 else "Vô hạn")
            options.append(
                discord.SelectOption(
                    label=f"#{it['id']} - {it['item_name'][:45]}",
                    value=str(it["id"]),
                    description=f"{format_vnd(it['price_coins'])} • Kho: {stock_txt}",
                    emoji=emoji,
                )
            )
        super().__init__(placeholder="🛒 Chọn mặt hàng bạn muốn đổi bằng Xu...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("❌ Menu này được mở cho người dùng khác! Hãy gõ `>shop` để mở menu của riêng bạn.", ephemeral=True)

        item_id = int(self.values[0])
        success, msg = await process_shop_purchase(interaction.guild, interaction.user, item_id)
        if success:
            embed = discord.Embed(
                title="🎁 GIAO DỊCH ĐỔI THƯỞNG THÀNH CÔNG",
                description=msg,
                color=COLOR_SUCCESS,
                timestamp=datetime.now(VN_TZ),
            )
            embed.set_thumbnail(url=interaction.user.display_avatar.url)
            await interaction.response.send_message(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


class ShopView(ui.View):
    def __init__(self, items, user_id: int):
        super().__init__(timeout=180)
        if items:
            self.add_item(ShopItemSelect(items, user_id))


@bot.command(name="shop", aliases=["cuahang", "doithuong", "shopxu"])
async def cmd_shop(ctx: commands.Context):
    """Mở Cửa Hàng Đổi Thưởng bằng Xu tích lũy."""
    embed, items = render_shop_embed(ctx.guild, ctx.author)
    view = ShopView(items, ctx.author.id) if items else None
    await ctx.reply(embed=embed, view=view)


@bot.command(name="buy", aliases=["mua", "doiqua"])
async def cmd_buy(ctx: commands.Context, item_id: int):
    """Đổi thưởng mặt hàng từ Shop Xu bằng ID (VD: >buy 1)."""
    success, msg = await process_shop_purchase(ctx.guild, ctx.author, item_id)
    if success:
        embed = discord.Embed(
            title="🎁 GIAO DỊCH ĐỔI THƯỞNG THÀNH CÔNG",
            description=msg,
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        embed.set_thumbnail(url=ctx.author.display_avatar.url)
        await ctx.reply(embed=embed)
    else:
        await ctx.reply(msg)


@bot.command(name="addshopitem", aliases=["themshop", "taoshop"])
@commands.has_permissions(administrator=True)
async def cmd_addshopitem(
    ctx: commands.Context,
    item_type: str,
    price_str: str,
    item_name: str,
    target: str = "0",
    extra: str = "-1",
):
    """
    Thêm mặt hàng mới vào Shop Đổi Thưởng (Chỉ Admin).
    Cú pháp:
    - Role: >addshopitem role 50k "Role VIP Bạc" @Role [kho]
    - Key:  >addshopitem key 100k "Key VIP 7 Ngày" @Role 7 [kho]
    - Khác: >addshopitem custom 20k "Thẻ Cào 10k" "Chi tiết quà" [kho]
    """
    itype = item_type.lower()
    if itype not in ("role", "key", "custom"):
        return await ctx.reply("❌ Loại mặt hàng phải là: `role`, `key`, hoặc `custom`!")

    try:
        price = parse_smart_amount(price_str)
        if price <= 0:
            raise ValueError()
    except Exception:
        return await ctx.reply("❌ Giá Xu không hợp lệ! (VD: `50k`, `100000`, `1.5m`)")

    role_id = 0
    key_days = 0
    stock = -1
    description = ""

    if itype == "role":
        m_role = re.search(r"\d+", target)
        if not m_role:
            return await ctx.reply("❌ Bạn chưa chỉ định @Role phần thưởng!")
        role_id = int(m_role.group())
        role = ctx.guild.get_role(role_id)
        if not role:
            return await ctx.reply(f"❌ Không tìm thấy Role với ID `{role_id}` trên máy chủ!")
        try:
            stock = int(extra)
        except ValueError:
            stock = -1

    elif itype == "key":
        m_role = re.search(r"\d+", target)
        if not m_role:
            return await ctx.reply("❌ Bạn chưa chỉ định @Role cho Key!")
        role_id = int(m_role.group())
        try:
            key_days = int(extra)
        except ValueError:
            key_days = 30
        stock = -1

    else:
        description = target
        try:
            stock = int(extra)
        except ValueError:
            stock = -1

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO shop_items (guild_id, item_name, item_type, price_coins, role_id, key_days, stock, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (ctx.guild.id, item_name, itype, price, role_id, key_days, stock, description),
        )
        new_id = cursor.lastrowid
        conn.commit()

    embed = discord.Embed(
        title="✅ ĐÃ THÊM MẶT HÀNG MỚI VÀO SHOP XU",
        description=(
            f"┃ ➡️ **ID mặt hàng:** `#{new_id}`\n"
            f"┃ ➡️ **Tên món:** **{item_name}**\n"
            f"┃ ➡️ **Loại:** `{itype.upper()}`\n"
            f"┃ ➡️ **Giá đổi:** 🪙 **`{format_vnd(price)}`**\n"
            f"┃ ➡️ **Tồn kho:** `{'Vô hạn' if stock == -1 else f'{stock} lượt'}`\n\n"
            f"💡 Thành viên có thể gõ `>shop` hoặc `>buy {new_id}` để đổi thưởng ngay!"
        ),
        color=COLOR_SUCCESS,
        timestamp=datetime.now(VN_TZ),
    )
    await ctx.reply(embed=embed)


@bot.command(name="delshopitem", aliases=["xoashop"])
@commands.has_permissions(administrator=True)
async def cmd_delshopitem(ctx: commands.Context, item_id: int):
    """Xóa mặt hàng khỏi Shop Đổi Thưởng theo ID (Chỉ Admin)."""
    with get_db() as conn:
        row = conn.execute("SELECT item_name FROM shop_items WHERE guild_id = ? AND id = ?", (ctx.guild.id, item_id)).fetchone()
        if not row:
            return await ctx.reply(f"❌ Không tìm thấy mặt hàng với ID `#{item_id}` trong Shop!")
        conn.execute("DELETE FROM shop_items WHERE guild_id = ? AND id = ?", (ctx.guild.id, item_id))
        conn.commit()
    await ctx.reply(f"✅ Đã xóa mặt hàng **{row['item_name']}** (`#{item_id}`) khỏi Shop!")


@bot.command(name="clearshop", aliases=["xoatatcashop"])
@commands.has_permissions(administrator=True)
async def cmd_clearshop(ctx: commands.Context):
    """Xóa toàn bộ mặt hàng trong Shop Đổi Thưởng của Server (Chỉ Admin)."""
    with get_db() as conn:
        conn.execute("DELETE FROM shop_items WHERE guild_id = ?", (ctx.guild.id,))
        conn.commit()
    await ctx.reply("✅ Đã xóa sạch toàn bộ mặt hàng trong Shop Đổi Thưởng của Server!")


# --- 5. HỒ SƠ KHÁCH HÀNG VIP, THÔNG TIN SERVER & THÔNG BÁO ---
@bot.command(name="profile", aliases=["hoso", "me"])
async def cmd_profile(ctx: commands.Context, member: discord.Member = None):
    """Xem hồ sơ khách hàng VIP, tổng chi tiêu tại Store và số Xu."""
    target = member or ctx.author
    spent, orders = get_user_total_spent(ctx.guild.id, target.id)
    coins = get_user_balance(ctx.guild.id, target.id)

    with get_db() as conn:
        tiers = conn.execute(
            "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
            (ctx.guild.id,),
        ).fetchall()

    current_tier = None
    next_tier = None
    for t in tiers:
        if spent >= t["required_spent"]:
            current_tier = t
        elif next_tier is None:
            next_tier = t

    vip_rank = current_tier["tier_name"] if current_tier else (
        "💎 VIP 5M (KIM CƯƠNG)" if spent >= 5000000 else (
            "👑 VIP 2M (CHÍ TÔN)" if spent >= 2000000 else (
                "🥇 VIP 1M (HOÀNG GIA)" if spent >= 1000000 else (
                    "✨ VIP 500K (VÀNG)" if spent >= 500000 else (
                        "🥈 VIP 200K (BẠC)" if spent >= 200000 else (
                            "🥈 VIP 100K" if spent >= 100000 else (
                                "🥉 VIP 50K" if spent >= 50000 else "🌱 THÀNH VIÊN MỚI"
                            )
                        )
                    )
                )
            )
        )
    )

    if next_tier:
        rem = next_tier["required_spent"] - spent
        p_bar = make_spending_progress_bar(spent, next_tier["required_spent"])
        progress_str = f"{p_bar} *(Còn thiếu {format_vnd(rem)} lên {next_tier['tier_name']})*"
    elif current_tier:
        progress_str = "🏆 **Đã đạt mốc VIP tối đa!**"
    else:
        progress_str = "💡 *Dùng `>setviptier` để đặt mốc thăng hạng Role*"

    embed = discord.Embed(
        title=f"👑 THẺ HỒ SƠ KHÁCH HÀNG: {target.display_name.upper()}",
        description=(
            f"┃ ➡️ **Khách hàng:** {target.mention} (`{target.id}`)\n"
            f"┃ ➡️ **Hạng thành viên:** **{vip_rank}**\n"
            f"┃ ➡️ **Tổng tiền đã chi:** 💎 **`{format_vnd(spent)}`**\n"
            f"┃ ➡️ **Số đơn đã chốt:** 📦 **`{orders} đơn`**\n"
            f"┃ ➡️ **Tiến độ mốc VIP:** {progress_str}\n"
            f"┃ ➡️ **Ví Xu Store:** 🪙 **`{format_vnd(coins)}`**\n"
            f"┃ ➡️ **Ngày tham gia:** `{target.joined_at.astimezone(VN_TZ).strftime('%d/%m/%Y') if target.joined_at else 'N/A'}`"
        ),
        color=COLOR_GOLD,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.set_footer(text="Hệ thống Khách Hàng Thân Thiết Store • Trao Role Tự Động")
    await ctx.reply(embed=embed)


# --- 5B. HỆ THỐNG MỐC CHI TIÊU & TỰ ĐỘNG THĂNG HẠNG ROLE VIP ---
@bot.command(name="spent", aliases=["chitieu", "tiendachi", "tongchi"])
async def cmd_spent(ctx: commands.Context, member: discord.Member = None):
    """Xem tổng số tiền đã chi tiêu cho Server, hạng VIP và tiến độ mốc tiếp theo."""
    target = member or ctx.author
    spent, orders = get_user_total_spent(ctx.guild.id, target.id)

    with get_db() as conn:
        tiers = conn.execute(
            "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
            (ctx.guild.id,),
        ).fetchall()

    current_tier = None
    next_tier = None
    for t in tiers:
        if spent >= t["required_spent"]:
            current_tier = t
        elif next_tier is None:
            next_tier = t

    current_tier_name = current_tier["tier_name"] if current_tier else "Thành viên mới"
    current_role_str = f" (<@&{current_tier['role_id']}>)" if current_tier else ""

    embed = discord.Embed(
        title=f"💎 HỒ SƠ CHI TIÊU STORE: {target.display_name.upper()}",
        description=(
            f"┃ ➡️ **Khách hàng:** {target.mention} (`{target.id}`)\n"
            f"┃ ➡️ **Tổng tiền đã chi:** 💎 **`{format_vnd(spent)}`**\n"
            f"┃ ➡️ **Số đơn hàng đã chốt:** 📦 **`{orders} đơn`**\n"
            f"┃ ➡️ **Hạng VIP hiện tại:** **{current_tier_name}**{current_role_str}"
        ),
        color=COLOR_CYAN,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_thumbnail(url=target.display_avatar.url)

    if next_tier:
        rem = next_tier["required_spent"] - spent
        p_bar = make_spending_progress_bar(spent, next_tier["required_spent"])
        role_mention = f"<@&{next_tier['role_id']}>"
        embed.add_field(
            name="🚀 Mốc Nâng Cấp VIP Tiếp Theo",
            value=(
                f"┃ ➡️ **Mục tiêu:** **{next_tier['tier_name']}** ({role_mention})\n"
                f"┃ ➡️ **Mốc yêu cầu:** 💎 **`{format_vnd(next_tier['required_spent'])}`**\n"
                f"┃ ➡️ **Còn thiếu:** 🪙 **`{format_vnd(rem)}`**\n"
                f"┃ ➡️ **Tiến độ:** {p_bar}"
            ),
            inline=False,
        )
    elif current_tier:
        embed.add_field(
            name="🏆 Cấp Bậc Danh Giá",
            value="🎉 Chúc mừng bạn đã chinh phục mốc VIP cao nhất của Server!",
            inline=False,
        )
    else:
        embed.add_field(
            name="💡 Mẹo Nâng Cấp VIP",
            value="Mỗi khi bạn mua hàng qua Ticket (`>done` hoặc `>sellstock`), tiền sẽ được cộng dồn tự động để nâng cấp Role VIP!",
            inline=False,
        )

    embed.set_footer(text="Hệ Thống Tích Lũy Chi Tiêu & Nâng Cấp Role VIP Tự Động")
    await ctx.reply(embed=embed)


@bot.command(name="viptiers", aliases=["moctietieu", "viproles", "dsphanthuong"])
async def cmd_viptiers(ctx: commands.Context):
    """Xem danh sách các mốc chi tiêu nâng cấp Role VIP của Server."""
    with get_db() as conn:
        tiers = conn.execute(
            "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
            (ctx.guild.id,),
        ).fetchall()

    embed = discord.Embed(
        title=f"👑 BẢNG MỐC CHI TIÊU NÂNG CẤP ROLE VIP - {ctx.guild.name.upper()}",
        description="Khách hàng tích lũy đủ chi tiêu sẽ được **Bot tự động trao Role VIP** ngay lập tức!\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        color=COLOR_GOLD,
        timestamp=datetime.now(VN_TZ),
    )
    if ctx.guild.icon:
        embed.set_thumbnail(url=ctx.guild.icon.url)

    if not tiers:
        embed.add_field(
            name="⚠️ Chưa Có Mốc Chi Tiêu",
            value=(
                "*Server chưa thiết lập mốc nâng cấp Role nào.*\n"
                "👉 Quản trị viên hãy dùng lệnh **1-click tự động tạo toàn bộ Role VIP**:\n"
                "`>setupviproles` (tự tạo role 50k, 100k, 200k, 500k, 1M, 2M, 5M)\n\n"
                "👉 Hoặc tạo từng mốc riêng (bot sẽ tự tạo Role mới nếu chưa có):\n"
                "`>setviptier 50k` hoặc `>setviptier 100k`"
            ),
            inline=False,
        )
    else:
        for t in tiers:
            role = ctx.guild.get_role(t["role_id"])
            role_str = role.mention if role else f"`ID: {t['role_id']}`"
            embed.add_field(
                name=f"💎 [ID: #{t['id']}] {t['tier_name']} • Mốc: {format_vnd(t['required_spent'])}",
                value=f"┃ ➡️ **Role trao thưởng:** {role_str}\n┃ ➡️ **Ngày tạo:** `{t['created_at']}`",
                inline=False,
            )

    embed.set_footer(text="Admin dùng >setupviproles để tạo nhanh, >setviptier để thêm lẻ, >delviptier để xóa")
    await ctx.reply(embed=embed)


def get_vip_color_by_amount(amount: int) -> discord.Color:
    """Trả về mã màu tương ứng cho từng mốc VIP."""
    if amount >= 5000000:
        return discord.Color.from_rgb(0, 255, 255)    # 5M: Cyan Diamond
    if amount >= 2000000:
        return discord.Color.from_rgb(155, 89, 182)  # 2M: Purple Chí Tôn
    if amount >= 1000000:
        return discord.Color.from_rgb(241, 196, 15)   # 1M: Gold Hoàng Gia
    if amount >= 500000:
        return discord.Color.from_rgb(52, 152, 219)   # 500k: Deep Blue
    if amount >= 200000:
        return discord.Color.from_rgb(46, 204, 113)   # 200k: Emerald Green
    if amount >= 100000:
        return discord.Color.from_rgb(192, 192, 192)  # 100k: Silver Bạc
    return discord.Color.from_rgb(205, 127, 50)        # 50k: Bronze Đồng


DEFAULT_VIP_TIERS_CONFIG = [
    (50000, "🥉 VIP 50K", discord.Color.from_rgb(205, 127, 50)),
    (100000, "🥈 VIP 100K", discord.Color.from_rgb(192, 192, 192)),
    (200000, "🥉 VIP 200K (Bạc)", discord.Color.from_rgb(46, 204, 113)),
    (500000, "🥈 VIP 500K (Vàng)", discord.Color.from_rgb(52, 152, 219)),
    (1000000, "🥇 VIP 1M (Hoàng Gia)", discord.Color.from_rgb(241, 196, 15)),
    (2000000, "👑 VIP 2M (Chí Tôn)", discord.Color.from_rgb(155, 89, 182)),
    (5000000, "💎 VIP 5M (Kim Cương)", discord.Color.from_rgb(0, 255, 255)),
]


@bot.command(name="setupviproles", aliases=["taorolevip", "initviptiers", "setupvip", "taomocvip"])
@commands.has_permissions(administrator=True)
async def cmd_setupviproles(ctx: commands.Context):
    """
    ⚡ 1-Click: Tự động tạo toàn bộ các Role VIP trên Server và cấu hình các mốc chi tiêu chuẩn.
    Bao gồm các mốc: 50k, 100k, 200k, 500k, 1M, 2M, 5M.
    Nếu Role đã tồn tại, bot sẽ sử dụng lại. Nếu chưa có, bot sẽ TỰ ĐỘNG TẠO ROLE MỚI!
    """
    if not ctx.guild.me.guild_permissions.manage_roles:
        return await ctx.reply("❌ Bot cần có quyền **Quản Lý Vai Trò (Manage Roles)** để tự động tạo và gán Role trên Server!")

    loading_msg = await ctx.reply("⏳ Đang khởi tạo và cấu hình hệ thống Role VIP tự động...")
    status_lines = []
    now_str = datetime.now(VN_TZ).strftime("%d/%m/%Y %H:%M")

    with get_db() as conn:
        for amount, default_name, color in DEFAULT_VIP_TIERS_CONFIG:
            matched_role = None
            for r in ctx.guild.roles:
                if r.name.lower() == default_name.lower():
                    matched_role = r
                    break

            created_new = False
            if not matched_role:
                try:
                    matched_role = await ctx.guild.create_role(
                        name=default_name,
                        color=color,
                        hoist=True,
                        reason="Hệ thống VIP tự động khởi tạo vai trò chi tiêu",
                    )
                    created_new = True
                except Exception as e:
                    status_lines.append(f"⚠️ Mốc **{format_vnd(amount)}**: Lỗi tạo role: `{e}`")
                    continue

            # Cập nhật hoặc chèn vào database
            existing = conn.execute(
                "SELECT id FROM vip_tiers WHERE guild_id = ? AND required_spent = ?",
                (ctx.guild.id, amount),
            ).fetchone()

            if existing:
                conn.execute(
                    "UPDATE vip_tiers SET tier_name = ?, role_id = ? WHERE id = ?",
                    (matched_role.name, matched_role.id, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO vip_tiers (guild_id, tier_name, required_spent, role_id, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (ctx.guild.id, matched_role.name, amount, matched_role.id, now_str),
                )

            tag_status = "✨ *Tạo mới*" if created_new else "🔄 *Đã có sẵn*"
            status_lines.append(
                f"┃ ➡️ **`{format_vnd(amount):>10}`** ➔ {matched_role.mention} ({tag_status})"
            )
        conn.commit()

    embed = discord.Embed(
        title="👑 KHỞI TẠO HỆ THỐNG ROLE VIP TỰ ĐỘNG THÀNH CÔNG",
        description=(
            "Đã tự động khởi tạo và cấu hình đầy đủ các mốc Role VIP trên Server:\n\n"
            + "\n".join(status_lines)
            + "\n\n"
            "💡 **Hướng dẫn tiếp theo:**\n"
            "1. **Quan trọng:** Vào **Cài đặt Server ➔ Vai trò**, kéo Role của Bot lên cao hơn các Role VIP vừa tạo để Bot có quyền trao Role!\n"
            "2. Gõ `>syncvip all` để quét và trao ngay Role VIP cho các khách đã chi tiêu trước đây!\n"
            "3. Khi khách chốt đơn qua `>done` hoặc `>sellstock`, Bot sẽ tự động nâng cấp Role và gửi thông báo chúc mừng!"
        ),
        color=COLOR_SUCCESS,
        timestamp=datetime.now(VN_TZ),
    )
    if ctx.guild.icon:
        embed.set_thumbnail(url=ctx.guild.icon.url)
    await loading_msg.edit(content=None, embed=embed)


@bot.command(name="setviptier", aliases=["themviptier", "caidatvip", "taorole"])
@commands.has_permissions(administrator=True)
async def cmd_setviptier(ctx: commands.Context, amount_str: str, *, role_or_name: str = None):
    """
    Thiết lập mốc chi tiêu nâng cấp Role VIP (Chỉ Admin).
    Hỗ trợ TỰ ĐỘNG TẠO ROLE MỚI TRÊN DISCORD nếu chưa có Role!

    Cú pháp:
      >setviptier <tiền>                (Tự tạo Role "VIP <tiền>")
      >setviptier <tiền> <tên_role>     (Tự tạo Role với tên chỉ định)
      >setviptier <tiền> @Role          (Dùng Role có sẵn)
      >setviptier <tiền> @Role <tên>    (Dùng Role có sẵn + đặt tên riêng)

    Ví dụ:
      >setviptier 50k
      >setviptier 100k
      >setviptier 200k VIP Bạc
      >setviptier 500k @VIP-Vàng
    """
    try:
        amount = parse_smart_amount(amount_str)
        if amount <= 0:
            raise ValueError()
    except Exception:
        return await ctx.reply("❌ Định dạng số tiền mốc không hợp lệ! Ví dụ: `50k`, `100k`, `200k`, `1m`, `5000000`...")

    target_role = None
    name = None

    # 1. Kiểm tra nếu có mention role
    if ctx.message.role_mentions:
        target_role = ctx.message.role_mentions[0]
        if role_or_name:
            clean_name = re.sub(r"<@&\d+>", "", role_or_name).strip()
            if clean_name:
                name = clean_name
    elif role_or_name:
        role_or_name_clean = role_or_name.strip()
        # Kiểm tra nếu là role ID
        if role_or_name_clean.isdigit():
            target_role = ctx.guild.get_role(int(role_or_name_clean))
        
        # Nếu chưa thấy, tìm theo tên role trong server
        if not target_role:
            for r in ctx.guild.roles:
                if r.name.lower() == role_or_name_clean.lower():
                    target_role = r
                    break

        # Nếu không có role sẵn, đặt tên mong muốn để bot tự tạo role mới
        if not target_role:
            name = role_or_name_clean

    # Nếu không chỉ định tên và không có role, tự đặt tên theo định dạng chuẩn
    if not target_role and not name:
        if amount >= 1000000:
            val = amount / 1000000
            label = f"{int(val) if val.is_integer() else val}M"
        elif amount >= 1000:
            val = amount / 1000
            label = f"{int(val) if val.is_integer() else val}K"
        else:
            label = str(amount)
        name = f"VIP {label}"

    # Tự động tạo Role mới trên Discord nếu chưa có
    created_new = False
    if not target_role:
        if not ctx.guild.me.guild_permissions.manage_roles:
            return await ctx.reply(
                "❌ Bot cần có quyền **Quản Lý Vai Trò (Manage Roles)** để tự động tạo Role trên Server!\n"
                "👉 Bạn có thể cấp quyền cho Bot hoặc tạo Role trước rồi gõ: `>setviptier " + amount_str + " @Role`"
            )
        try:
            target_color = get_vip_color_by_amount(amount)
            target_role = await ctx.guild.create_role(
                name=name,
                color=target_color,
                hoist=True,
                reason=f"Hệ thống VIP tự động tạo vai trò cho mốc {format_vnd(amount)}",
            )
            created_new = True
        except Exception as e:
            return await ctx.reply(f"❌ Không thể tự tạo role trên server: {e}")

    if not name:
        name = target_role.name

    now_str = datetime.now(VN_TZ).strftime("%d/%m/%Y %H:%M")

    with get_db() as conn:
        cursor = conn.cursor()
        existing = conn.execute(
            "SELECT id FROM vip_tiers WHERE guild_id = ? AND required_spent = ?",
            (ctx.guild.id, amount),
        ).fetchone()

        if existing:
            conn.execute(
                "UPDATE vip_tiers SET tier_name = ?, role_id = ? WHERE id = ?",
                (name, target_role.id, existing["id"]),
            )
            new_id = existing["id"]
        else:
            cursor.execute(
                """
                INSERT INTO vip_tiers (guild_id, tier_name, required_spent, role_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ctx.guild.id, name, amount, target_role.id, now_str),
            )
            new_id = cursor.lastrowid
        conn.commit()

    role_note = "✨ **(Bot vừa tự động tạo mới trên Discord!)**" if created_new else "🔄 *(Sử dụng Role sẵn có)*"
    embed = discord.Embed(
        title="✅ ĐÃ THIẾT LẬP MỐC ROLE VIP MỚI",
        description=(
            f"┃ ➡️ **Mã mốc (ID):** `#{new_id}`\n"
            f"┃ ➡️ **Tên hạng:** **{name}**\n"
            f"┃ ➡️ **Mốc chi tiêu yêu cầu:** 💎 **`{format_vnd(amount)}`**\n"
            f"┃ ➡️ **Role tự động trao:** {target_role.mention} {role_note}\n\n"
            f"💡 Khi khách đạt mốc qua `>done` hoặc `>sellstock`, Bot sẽ tự động trao Role và chúc mừng!\n"
            f"👉 Dùng `>syncvip` để đồng bộ ngay cho các thành viên hiện tại."
        ),
        color=COLOR_SUCCESS,
        timestamp=datetime.now(VN_TZ),
    )
    await ctx.reply(embed=embed)


@bot.command(name="delviptier", aliases=["xoaviptier"])
@commands.has_permissions(administrator=True)
async def cmd_delviptier(ctx: commands.Context, tier_id: int):
    """Xóa một mốc chi tiêu VIP theo ID (Chỉ Admin)."""
    with get_db() as conn:
        row = conn.execute("SELECT * FROM vip_tiers WHERE guild_id = ? AND id = ?", (ctx.guild.id, tier_id)).fetchone()
        if not row:
            return await ctx.reply(f"❌ Không tìm thấy mốc VIP nào với ID `#{tier_id}`!")
        conn.execute("DELETE FROM vip_tiers WHERE guild_id = ? AND id = ?", (ctx.guild.id, tier_id))
        conn.commit()

    await ctx.reply(f"✅ Đã xóa mốc VIP **{row['tier_name']}** (`#{tier_id}`) thành công!")


@bot.command(name="syncvip", aliases=["quetvip", "dongbovip"])
@commands.has_permissions(administrator=True)
async def cmd_syncvip(ctx: commands.Context, target: str = "all"):
    """
    Quét lại chi tiêu và tự động cấp Role VIP cho người đủ mốc (Chỉ Admin).
    Cú pháp: `>syncvip @user` hoặc `>syncvip all`
    """
    msg = await ctx.reply("⏳ Đang quét cơ sở dữ liệu và đồng bộ Role VIP...")

    with get_db() as conn:
        tiers = conn.execute(
            "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
            (ctx.guild.id,),
        ).fetchall()

    if not tiers:
        return await msg.edit(content="❌ Server chưa cài đặt mốc VIP nào! Hãy dùng `>setviptier` trước nhé.")

    upgraded_count = 0
    members_to_check = []

    if ctx.message.mentions:
        members_to_check = ctx.message.mentions
    elif target.lower() in ("all", "tatca"):
        members_to_check = [m for m in ctx.guild.members if not m.bot]
    else:
        m_id = re.search(r"\d+", target)
        if m_id:
            m = ctx.guild.get_member(int(m_id.group()))
            if m:
                members_to_check = [m]

    if not members_to_check:
        return await msg.edit(content="❌ Không tìm thấy thành viên cần đồng bộ!")

    for mem in members_to_check:
        upgraded = await check_and_upgrade_vip_role(ctx.guild, mem)
        if upgraded:
            upgraded_count += len(upgraded)

    await msg.edit(
        content=(
            f"✅ **ĐỒNG BỘ ROLE VIP HOÀN TẤT!**\n"
            f"┃ ➡️ Đã kiểm tra: **{len(members_to_check)}** thành viên\n"
            f"┃ ➡️ Đã trao mới: **{upgraded_count}** lượt Role VIP đạt mốc!"
        )
    )


# =============================================================================
# XII. HỆ THỐNG CẤP ĐỘ, XP & THÔNG BÁO THĂNG CẤP (>rank, >toplevel, >setlevelupchannel)
# =============================================================================
@bot.command(name="rank", aliases=["level", "capdo", "lv"])
async def cmd_rank(ctx: commands.Context, member: discord.Member = None):
    """Xem thẻ cấp độ, kinh nghiệm XP và thứ hạng hoạt động trong Server."""
    target = member or ctx.author
    if target.bot:
        return await ctx.reply("❌ Bot không tham gia hệ thống cấp độ!")

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM user_levels WHERE user_id = ? AND guild_id = ?",
            (target.id, ctx.guild.id),
        ).fetchone()

        if not row:
            xp = 0
            level = 1
            messages = 0
        else:
            xp = row["xp"]
            level = row["level"]
            messages = row["messages_count"] or 0

        # Tính thứ hạng rank trong server
        rank_pos = conn.execute(
            """
            SELECT COUNT(*) + 1 FROM user_levels
            WHERE guild_id = ? AND (level > ? OR (level = ? AND xp > ?))
            """,
            (ctx.guild.id, level, level, xp),
        ).fetchone()[0]

    needed_xp = xp_needed_for_level(level)
    p_bar = make_spending_progress_bar(xp, needed_xp)

    embed = discord.Embed(
        title=f"📊 HỒ SƠ CẤP ĐỘ: {target.display_name.upper()}",
        description=(
            f"┃ ➡️ **Thành viên:** {target.mention} (`{target.id}`)\n"
            f"┃ ➡️ **Cấp độ hiện tại:** 🚀 **Level {level}**\n"
            f"┃ ➡️ **Thứ hạng hoạt động:** 🏆 **Top #{rank_pos}**\n"
            f"┃ ➡️ **Điểm kinh nghiệm:** ✨ **`{xp} / {needed_xp} XP`**\n"
            f"┃ ➡️ **Tiến độ thăng cấp:** {p_bar}\n"
            f"┃ ➡️ **Tổng tin nhắn:** 💬 **`{messages:,} tin`**"
        ),
        color=COLOR_PRIMARY,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.set_footer(text=f"Tương tác chat để nhận XP & thăng cấp • {ctx.guild.name}")
    await ctx.reply(embed=embed)


@bot.command(name="toplevel", aliases=["toprank", "topcapdo", "bxhlevel"])
async def cmd_toplevel(ctx: commands.Context, page: int = 1):
    """Xem Bảng Xếp Hạng FULL thành viên theo Level (có phân trang)."""
    embed, total_pages, total_users = render_leaderboard_embed(ctx.guild, "level", page=page)
    view = LeaderboardView(current_category="level", page=page, total_pages=total_pages)
    await ctx.reply(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="setlevelupchannel", aliases=["kenhthangcap", "kenhlevel", "setlevelchannel"])
@commands.has_permissions(administrator=True)
async def cmd_setlevelupchannel(ctx: commands.Context, channel: discord.TextChannel = None):
    """
    Cài đặt kênh thông báo thăng cấp và PING người dùng khi lên Level (Chỉ Admin).
    Cú pháp: >setlevelupchannel #kênh-thông-báo hoặc >setlevelupchannel (để thông báo tại kênh chat).
    """
    channel_id = channel.id if channel else 0
    with get_db() as conn:
        conn.execute(
            "UPDATE store_settings SET levelup_channel_id = ? WHERE guild_id = ?",
            (channel_id, ctx.guild.id),
        )
        conn.commit()

    if channel:
        embed = discord.Embed(
            title="✅ ĐÃ THIẾT LẬP KÊNH THÔNG BÁO THĂNG CẤP",
            description=(
                f"┃ ➡️ **Kênh chỉ định:** {channel.mention}\n"
                f"┃ ➡️ **Cơ chế:** Khi bất kỳ thành viên nào chat tương tác đủ điểm lên cấp, Bot sẽ **PING trực tiếp** người đó vào {channel.mention} kèm bảng vinh danh xịn xò!\n"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await ctx.reply(embed=embed)
    else:
        await ctx.reply("✅ Đã hủy kênh chỉ định! Bot sẽ thông báo và ping thăng cấp ngay tại kênh chat mà thành viên vừa nhắn.")


@bot.command(name="addlevelrole", aliases=["themlevelrole", "setlevelrole", "taolevelrole"])
@commands.has_permissions(administrator=True)
async def cmd_addlevelrole(ctx: commands.Context, level: int, *, role_or_name: str = None):
    """
    Gán Role thưởng tự động khi thành viên đạt cấp độ nhất định (Chỉ Admin).
    Hỗ trợ TỰ ĐỘNG TẠO ROLE MỚI TRÊN DISCORD nếu chưa có Role!

    Cú pháp:
      >addlevelrole <level>             (Tự tạo Role "🚀 Level <level>")
      >addlevelrole <level> <tên_role>  (Tự tạo Role với tên chỉ định)
      >addlevelrole <level> @Role       (Dùng Role đã có sẵn)

    Ví dụ:
      >addlevelrole 5
      >addlevelrole 10 Hoạt Bát
      >addlevelrole 20 @VIP-Chuyên-Cần
    """
    if level < 2:
        return await ctx.reply("❌ Cấp độ thưởng phải từ Level 2 trở lên!")

    target_role = None
    created_new = False

    if ctx.message.role_mentions:
        target_role = ctx.message.role_mentions[0]
    elif role_or_name:
        role_or_name_clean = role_or_name.strip()
        if role_or_name_clean.isdigit():
            target_role = ctx.guild.get_role(int(role_or_name_clean))
        if not target_role:
            for r in ctx.guild.roles:
                if r.name.lower() == role_or_name_clean.lower():
                    target_role = r
                    break
        if not target_role:
            if not ctx.guild.me.guild_permissions.manage_roles:
                return await ctx.reply("❌ Bot cần có quyền **Quản Lý Vai Trò (Manage Roles)** để tự động tạo Role trên Server!")
            try:
                target_role = await ctx.guild.create_role(
                    name=role_or_name_clean,
                    color=discord.Color.from_rgb(114, 137, 218),
                    hoist=True,
                    reason=f"Hệ thống Level tự động tạo Role cho Level {level}",
                )
                created_new = True
            except Exception as e:
                return await ctx.reply(f"❌ Không thể tạo Role mới trên server: {e}")
    else:
        role_name = f"🚀 Level {level}"
        for r in ctx.guild.roles:
            if r.name.lower() == role_name.lower():
                target_role = r
                break
        if not target_role:
            if not ctx.guild.me.guild_permissions.manage_roles:
                return await ctx.reply("❌ Bot cần có quyền **Quản Lý Vai Trò (Manage Roles)** để tự động tạo Role trên Server!")
            try:
                target_role = await ctx.guild.create_role(
                    name=role_name,
                    color=discord.Color.from_rgb(114, 137, 218),
                    hoist=True,
                    reason=f"Hệ thống Level tự động tạo Role cho Level {level}",
                )
                created_new = True
            except Exception as e:
                return await ctx.reply(f"❌ Không thể tạo Role mới trên server: {e}")

    with get_db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO level_roles (guild_id, level_req, role_id)
            VALUES (?, ?, ?)
            """,
            (ctx.guild.id, level, target_role.id),
        )
        conn.commit()

    role_note = "✨ **(Bot vừa tự động tạo mới trên Discord!)**" if created_new else "🔄 *(Sử dụng Role sẵn có)*"
    embed = discord.Embed(
        title="✅ ĐÃ THIẾT LẬP ROLE THƯỞNG CẤP ĐỘ",
        description=(
            f"┃ ➡️ **Mốc Cấp Độ:** 🚀 **Level {level}**\n"
            f"┃ ➡️ **Role Trao Thưởng:** {target_role.mention} {role_note}\n\n"
            f"💡 Khi thành viên tương tác đạt **Level {level}**, Bot sẽ tự động trao Role này và ping thông báo!"
        ),
        color=COLOR_SUCCESS,
        timestamp=datetime.now(VN_TZ),
    )
    await ctx.reply(embed=embed)


@bot.command(name="dellevelrole", aliases=["xoalevelrole"])
@commands.has_permissions(administrator=True)
async def cmd_dellevelrole(ctx: commands.Context, level: int):
    """Xóa Role thưởng của một cấp độ (Chỉ Admin)."""
    with get_db() as conn:
        row = conn.execute("SELECT * FROM level_roles WHERE guild_id = ? AND level_req = ?", (ctx.guild.id, level)).fetchone()
        if not row:
            return await ctx.reply(f"❌ Không tìm thấy Role thưởng nào cài cho **Level {level}**!")
        conn.execute("DELETE FROM level_roles WHERE guild_id = ? AND level_req = ?", (ctx.guild.id, level))
        conn.commit()

    await ctx.reply(f"✅ Đã xóa Role thưởng của **Level {level}** thành công!")


@bot.command(name="levelroles", aliases=["dslevelrole"])
async def cmd_levelroles(ctx: commands.Context):
    """Xem danh sách các Role thưởng theo Cấp độ trong Server."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM level_roles WHERE guild_id = ? ORDER BY level_req ASC",
            (ctx.guild.id,),
        ).fetchall()

    embed = discord.Embed(
        title=f"👑 DANH SÁCH ROLE THƯỞNG THEO LEVEL - {ctx.guild.name.upper()}",
        description="Đạt các mốc Cấp độ tương tác sau để mở khóa Role danh giá tự động:\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        color=COLOR_GOLD,
        timestamp=datetime.now(VN_TZ),
    )
    if ctx.guild.icon:
        embed.set_thumbnail(url=ctx.guild.icon.url)

    if not rows:
        embed.add_field(
            name="⚠️ Chưa Có Role Thưởng",
            value="*Server chưa gán Role thưởng cho Level nào.*\n👉 Admin dùng: `>addlevelrole <level> @Role` để tạo!",
            inline=False,
        )
    else:
        for r in rows:
            role = ctx.guild.get_role(r["role_id"])
            role_str = role.mention if role else f"`ID: {r['role_id']}`"
            embed.add_field(
                name=f"🚀 Cột Mốc: Level {r['level_req']}",
                value=f"┃ ➡️ **Role nhận được:** {role_str}",
                inline=False,
            )

    embed.set_footer(text="Admin dùng >addlevelrole để thêm hoặc >dellevelrole để xóa")
    await ctx.reply(embed=embed)


@bot.command(name="serverinfo", aliases=["thongtinserver"])
async def cmd_serverinfo(ctx: commands.Context):
    """Xem tổng quan thông tin và trạng thái Server (đồng bộ giao diện đầy đủ từ cogs.info_lookup)."""
    g = ctx.guild
    if not g:
        return
    try:
        from cogs.info_lookup import build_server_info_embed, ServerInfoView
        return await ctx.reply(embed=build_server_info_embed(g), view=ServerInfoView(g), mention_author=False)
    except Exception:
        pass
    embed = discord.Embed(
        title=f"🏰 THÔNG TIN MÁY CHỦ: {g.name.upper()}",
        description=(
            f"┃ ➡️ **Chủ Server:** {g.owner.mention if g.owner else 'N/A'}\n"
            f"┃ ➡️ **ID Server:** `{g.id}`\n"
            f"┃ ➡️ **Tổng thành viên:** 👥 **`{g.member_count}`**\n"
            f"┃ ➡️ **Kênh văn bản & Thoại:** 💬 **`{len(g.text_channels)} text / {len(g.voice_channels)} voice`**\n"
            f"┃ ➡️ **Tổng số Role:** 🛡️ **`{len(g.roles)}`**\n"
            f"┃ ➡️ **Cấp độ Boost:** 🚀 **`Level {g.premium_tier}`** ({g.premium_subscription_count} Boosts)\n"
            f"┃ ➡️ **Ngày tạo Server:** `{g.created_at.astimezone(VN_TZ).strftime('%d/%m/%Y %H:%M')}`"
        ),
        color=COLOR_CYAN,
        timestamp=datetime.now(VN_TZ),
    )
    if g.icon:
        embed.set_thumbnail(url=g.icon.url)
    await ctx.reply(embed=embed)


@bot.command(name="announce", aliases=["thongbao"])
@commands.has_permissions(administrator=True)
async def cmd_announce(ctx: commands.Context, channel: discord.TextChannel, *, content_text: str):
    """Đăng thông báo chính thức chuẩn giao diện Store vào kênh chỉ định."""
    embed = discord.Embed(
        title=f"📢 THÔNG BÁO TỪ BAN QUẢN TRỊ {ctx.guild.name.upper()}",
        description=content_text,
        color=COLOR_CYAN,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_footer(text=f"Đăng bởi {ctx.author.display_name} • Store Announcement", icon_url=ctx.author.display_avatar.url)
    await channel.send(embed=embed)
    await ctx.reply(f"✅ Đã gửi thông báo đến kênh {channel.mention} thành công!")


async def run_discord_backup(target_channel: Optional[discord.abc.Messageable] = None, reason: str = "auto") -> Tuple[bool, str]:
    """Đóng gói full snapshot .zip (bot_data.db + config/data JSON) và gửi lên kênh Backup hoặc DM Owner."""
    try:
        zip_bytes, filename, included = build_backup_zip_bytes(DB_PATH)
    except Exception as e:
        return False, f"Lỗi đóng gói backup: {e}"

    cfg = load_backup_config()
    sent_targets: List[str] = []
    size_kb = len(zip_bytes) / 1024
    msg_text = f"Backup `{filename}` · `{size_kb:.1f} KB` · {len(included)} tệp ({reason})"

    if target_channel is not None:
        try:
            await target_channel.send(
                content=msg_text,
                file=discord.File(io.BytesIO(zip_bytes), filename=filename),
            )
            sent_targets.append(f"#{getattr(target_channel, 'name', 'channel')}")
        except Exception as e:
            return False, f"Không gửi được backup: {e}"
    else:
        ch_id = int(cfg.get("channel_id") or 0)
        if ch_id:
            ch = bot.get_channel(ch_id)
            if ch is None:
                try:
                    ch = await bot.fetch_channel(ch_id)
                except Exception:
                    ch = None
            if ch:
                try:
                    await ch.send(
                        content=msg_text,
                        file=discord.File(io.BytesIO(zip_bytes), filename=filename),
                    )
                    sent_targets.append(f"#{getattr(ch, 'name', ch_id)}")
                except Exception as e:
                    print(f"⚠️ [AUTO-BACKUP] Không gửi được tới kênh {ch_id}: {e}")

        if cfg.get("dm_owner", True) and not sent_targets:
            try:
                owner = bot.get_user(BOT_OWNER_ID) or await bot.fetch_user(BOT_OWNER_ID)
                if owner:
                    await owner.send(
                        content=msg_text,
                        file=discord.File(io.BytesIO(zip_bytes), filename=filename),
                    )
                    sent_targets.append("DM Owner")
            except Exception as e:
                print(f"⚠️ [AUTO-BACKUP] Không DM được cho Owner: {e}")

    if sent_targets:
        save_backup_config({"last_backup_at": datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S")})
        return True, f"Đã gửi `{filename}` tới {', '.join(sent_targets)}"
    return False, "Chưa cấu hình kênh backup hoặc không thể DM Owner."


@tasks.loop(hours=1)
async def auto_backup_loop():
    """Tự động sao lưu DB + Config lên Discord định kỳ (chống mất data khi hết hạn host)."""
    await bot.wait_until_ready()
    try:
        cfg = load_backup_config()
        if not cfg.get("enabled", True):
            return
        interval_h = max(1, int(cfg.get("interval_hours") or 24))
        last_str = str(cfg.get("last_backup_at") or "").strip()
        due = True
        if last_str:
            try:
                last_dt = datetime.strptime(last_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=VN_TZ)
                if (datetime.now(VN_TZ) - last_dt).total_seconds() < interval_h * 3600:
                    due = False
            except Exception:
                due = True
        if due:
            ok, info = await run_discord_backup(reason="auto")
            print(f"💾 [AUTO-BACKUP] {info}" if ok else f"⚠️ [AUTO-BACKUP] {info}")
    except Exception as e:
        print(f"⚠️ [AUTO-BACKUP] Lỗi vòng lặp: {e}")


@bot.command(name="backupdb", aliases=["saoluudb", "downloaddb"])
@commands.has_permissions(administrator=True)
async def cmd_backupdb(ctx: commands.Context):
    """Tải trực tiếp file database bot_data.db qua Discord."""
    if not os.path.exists(DB_PATH):
        return await ctx.reply("Chưa có file database.")
    try:
        info = get_host_storage_info(DB_PATH)
        vol = "Persistent" if info["is_persistent"] else "Ổ tạm"
        await ctx.reply(
            content=f"`bot_data.db` · `{info['db_size_kb']} KB` · `{vol}`",
            file=discord.File(DB_PATH, filename="bot_data.db"),
        )
    except Exception as e:
        await ctx.reply(f"Lỗi backup: `{e}`")


@bot.command(name="backupall", aliases=["saoluu", "backup"])
@commands.has_permissions(administrator=True)
async def cmd_backupall(ctx: commands.Context):
    """Tải full backup .zip (DB + toàn bộ config JSON) để chuyển host nhanh."""
    ok, info = await run_discord_backup(target_channel=ctx.channel, reason="manual")
    if not ok:
        await ctx.reply(f"Lỗi backup: `{info}`")


@bot.command(name="restoredb", aliases=["khoiphucdb", "uploaddb"])
@commands.has_permissions(administrator=True)
async def cmd_restoredb(ctx: commands.Context):
    """Khôi phục database từ file `.db` hoặc full backup `.zip` đính kèm."""
    if not ctx.message.attachments:
        return await ctx.reply("Đính kèm file `bot_data.db` hoặc `bot_backup_*.zip` khi gõ `.restoredb`.")

    att = ctx.message.attachments[0]
    if not att.filename.lower().endswith((".db", ".zip")):
        return await ctx.reply("Chỉ hỗ trợ file `.db` hoặc `.zip`.")

    try:
        raw = await att.read()
        ok, msg, restored_files = restore_backup_bytes(att.filename, raw, DB_PATH)
        if not ok:
            return await ctx.reply(f"Lỗi: `{msg}`")
        init_db()
        await ctx.reply(f"Đã khôi phục `{len(restored_files)}` tệp ({', '.join(restored_files[:6])}).")
    except Exception as e:
        await ctx.reply(f"Lỗi khôi phục: `{e}`")


@bot.command(name="sepay", aliases=["bankwebhook", "sepaystatus"])
@commands.has_permissions(administrator=True)
async def cmd_sepay(ctx: commands.Context):
    """Xem trạng thái SePay Bank Webhook & 5 giao dịch gần nhất."""
    settings = get_guild_settings(ctx.guild.id)
    scfg = load_sepay_config()
    sec, sec_src = get_sepay_webhook_secret()
    try:
        from cogs.web_dashboard import get_base_url
        base = await get_base_url(bot)
    except Exception:
        base = f"http://localhost:{PORT}"

    with get_db() as conn:
        summary = get_sepay_summary(conn)
        recent = get_recent_bank_txs(conn, 5)

    lines = [
        f"Endpoint: `{base}/webhook/sepay`",
        f"Auth: `{'Apikey (' + sec_src + ')' if sec else 'Chưa đặt secret'}`",
        f"Bank: `{settings.get('bank_code')}` · `{settings.get('account_no')}` · `{settings.get('account_name')}`",
        f"Hôm nay: `{format_vnd(summary['today_amount'])}` ({summary['today_count']} GD) · Đang chờ QR: `{summary['pending_count']}`",
    ]
    if recent:
        lines.append("")
        for tx in recent:
            lines.append(f"· `+{format_vnd(tx['amount'])}` · `{tx['status']}` · `{(tx['content'] or '')[:32]}`")

    embed = discord.Embed(
        title=f"SePay · {'ON' if scfg.get('enabled', True) else 'OFF'}",
        description="\n".join(lines),
        color=COLOR_STORE,
    )
    await ctx.reply(embed=embed)


# =============================================================================
# X. HỆ THỐNG CHỐNG NUKE (LỆNH BẪY BOT SPAM ĐÃ CHUYỂN SANG cogs/anti_raid_scam.py)
# =============================================================================


@bot.command(name="antinuke", aliases=["antiraid"])
@commands.has_permissions(administrator=True)
async def cmd_antinuke(ctx: commands.Context, action: str = "status", member: discord.Member = None):
    """Quản lý hệ thống chống Nuke, Mass Ban, Xóa Kênh: >antinuke [status|whitelist @user]"""
    action = action.lower()
    if action in ("status", "info", "trangthai"):
        embed = discord.Embed(
            title="🛡️ HỆ THỐNG BẢO VỆ SERVER (ANTI-NUKE & ANTI-RAID)",
            description=(
                f"┃ ➡️ **Trạng thái:** 🟢 `Đang Hoạt Động 24/7`\n"
                f"┃ ➡️ **Ngưỡng phát hiện:** Tối đa `{NUKE_THRESHOLD}` hành động nguy hiểm / `{NUKE_INTERVAL}` giây\n"
                f"┃ ➡️ **Hành động giám sát:** Xóa kênh, Xóa Role, Mass Ban Member\n"
                f"┃ ➡️ **Biện pháp xử phạt:** Tự động **Strip toàn bộ Role** và **Ban vĩnh viễn** kẻ phá hoại\n"
                f"┃ ➡️ **Số người trong Whitelist:** `{len(NUKE_WHITELIST)}` người\n"
                f"┃ ➡️ **Anti-Scam Links:** Bật (Tự động xóa link lừa đảo MrBeast, Fake Nitro)\n\n"
                f"👉 Dùng `>antinuke whitelist @user` để thêm/xóa người tin cậy vào Whitelist."
            ),
            color=COLOR_SUCCESS,
        )
        return await ctx.reply(embed=embed)

    if action in ("whitelist", "wl"):
        if not member:
            return await ctx.reply("❌ Vui lòng tag thành viên muốn thêm/xóa khỏi Whitelist! Ví dụ: `>antinuke whitelist @user`")
        if member.id in NUKE_WHITELIST:
            NUKE_WHITELIST.remove(member.id)
            return await ctx.reply(f"✅ Đã **xóa** {member.mention} khỏi danh sách Whitelist Anti-Nuke.")
        else:
            NUKE_WHITELIST.add(member.id)
            return await ctx.reply(f"✅ Đã **thêm** {member.mention} vào danh sách Whitelist Anti-Nuke (Miễn kiểm tra).")

    await ctx.reply("❓ Cú pháp đúng: `>antinuke status` hoặc `>antinuke whitelist @user`")


# =============================================================================
# =============================================================================
# XI. HỆ THỐNG PHÂN QUYỀN LỆNH DỄ DÙNG (.phanquyen, .setadmin, .setstaff, .setvip, .setcmdperm...)
# =============================================================================

@bot.command(name="setadmin", aliases=["setroleadmin", "adminrole"])
@commands.has_permissions(administrator=True)
async def cmd_setadmin(ctx: commands.Context, *, target: str = None):
    """Cài đặt Role Quản trị viên: .setadmin @Role hoặc .setadmin clear để xóa"""
    if not target:
        return await ctx.reply("❌ Vui lòng tag Role cần set Quản trị viên! Ví dụ: `.setadmin @Admin` (Hoặc gõ `.setadmin clear` để hủy gán)")

    # Kiểm tra lệnh xóa / hủy
    if target.strip().lower() in ["clear", "reset", "none", "huy", "xoa", "0"]:
        with get_db() as conn:
            conn.execute("UPDATE store_settings SET admin_role_id = 0 WHERE guild_id = ?", (ctx.guild.id,))
            conn.commit()
        return await ctx.reply("✅ Đã **hủy bỏ** Role Admin tùy chỉnh! Mặc định giờ ai có quyền `Administrator` của Discord sẽ có quyền Admin của Bot.")

    role = None
    if ctx.message.role_mentions:
        role = ctx.message.role_mentions[0]
    else:
        # Tìm theo ID hoặc tên Role
        t = target.strip()
        if t.isdigit():
            role = ctx.guild.get_role(int(t))
        if not role:
            role = discord.utils.get(ctx.guild.roles, name=t)

    if not role:
        return await ctx.reply("❌ Không tìm thấy Role này! Vui lòng tag trực tiếp Role (VD: `.setadmin @Admin`) hoặc gõ `.setadmin clear` để hủy.")

    with get_db() as conn:
        conn.execute("UPDATE store_settings SET admin_role_id = ? WHERE guild_id = ?", (role.id, ctx.guild.id))
        conn.commit()

    embed = discord.Embed(
        title="⚡ CẬP NHẬT ROLE QUẢN TRỊ VIÊN (ADMIN) THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Role được chỉ định:** {role.mention}\n"
            f"┃ ➡️ **Cấp độ thẩm quyền:** `⚡ Quản trị viên (Admin)` (Level 3)\n"
            f"┃ ➡️ **Quyền hạn:** Sử dụng toàn bộ các lệnh cài đặt Store, quản lý Stock, cấu hình Bot, ghim bảng hàng...\n\n"
            f"💡 *Tất cả thành viên có role {role.mention} sẽ tự động có quyền Quản trị viên!*\n"
            f"*(Nếu muốn hủy hoặc đổi lại: gõ `.setadmin @RoleKhác` hoặc `.setadmin clear`)*"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)


@bot.command(name="unsetadmin")
@commands.has_permissions(administrator=True)
async def cmd_unsetadmin(ctx: commands.Context):
    """Hủy Role Admin đã gán: .unsetadmin"""
    with get_db() as conn:
        conn.execute("UPDATE store_settings SET admin_role_id = 0 WHERE guild_id = ?", (ctx.guild.id,))
        conn.commit()
    await ctx.reply("✅ Đã **hủy bỏ** Role Admin tùy chỉnh! Mặc định giờ ai có quyền `Administrator` của Discord sẽ có quyền Admin của Bot.")


@bot.command(name="setstaff", aliases=["setrolestaff", "staffrole", "setmod"])
@commands.has_permissions(administrator=True)
async def cmd_setstaff(ctx: commands.Context, *, target: str = None):
    """Cài đặt Role Nhân viên / Staff: .setstaff @Role hoặc .setstaff clear để xóa"""
    if not target:
        return await ctx.reply("❌ Vui lòng tag Role cần set Nhân viên! Ví dụ: `.setstaff @Staff` (Hoặc gõ `.setstaff clear` để hủy gán)")

    if target.strip().lower() in ["clear", "reset", "none", "huy", "xoa", "0"]:
        with get_db() as conn:
            conn.execute("UPDATE store_settings SET staff_role_id = 0 WHERE guild_id = ?", (ctx.guild.id,))
            conn.commit()
        return await ctx.reply("✅ Đã **hủy bỏ** Role Staff tùy chỉnh! Mặc định ai có quyền Quản lý tin nhắn / Moderator sẽ có quyền Staff.")

    role = None
    if ctx.message.role_mentions:
        role = ctx.message.role_mentions[0]
    else:
        t = target.strip()
        if t.isdigit():
            role = ctx.guild.get_role(int(t))
        if not role:
            role = discord.utils.get(ctx.guild.roles, name=t)

    if not role:
        return await ctx.reply("❌ Không tìm thấy Role này! Vui lòng tag trực tiếp Role (VD: `.setstaff @Staff`) hoặc gõ `.setstaff clear` để hủy.")

    with get_db() as conn:
        conn.execute("UPDATE store_settings SET staff_role_id = ? WHERE guild_id = ?", (role.id, ctx.guild.id))
        conn.commit()

    embed = discord.Embed(
        title="🛡️ CẬP NHẬT ROLE NHÂN VIÊN (STAFF) THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Role được chỉ định:** {role.mention}\n"
            f"┃ ➡️ **Cấp độ thẩm quyền:** `🛡️ Điều hành viên / Staff` (Level 2)\n"
            f"┃ ➡️ **Quyền hạn:** Chốt đơn (.done), giữ chỗ (.hold), xem tồn kho (.stock), bán hàng (.sellstock), xử lý ticket...\n\n"
            f"💡 *Tất cả thành viên có role {role.mention} sẽ tự động có quyền Staff!*\n"
            f"*(Nếu muốn hủy hoặc đổi lại: gõ `.setstaff @RoleKhác` hoặc `.setstaff clear`)*"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)


@bot.command(name="unsetstaff", aliases=["unsetmod"])
@commands.has_permissions(administrator=True)
async def cmd_unsetstaff(ctx: commands.Context):
    """Hủy Role Staff đã gán: .unsetstaff"""
    with get_db() as conn:
        conn.execute("UPDATE store_settings SET staff_role_id = 0 WHERE guild_id = ?", (ctx.guild.id,))
        conn.commit()
    await ctx.reply("✅ Đã **hủy bỏ** Role Staff tùy chỉnh!")


@bot.command(name="setvip", aliases=["setrolevip", "viprole"])
@commands.has_permissions(administrator=True)
async def cmd_setvip(ctx: commands.Context, *, target: str = None):
    """Cài đặt Role Khách VIP: .setvip @Role hoặc .setvip clear để xóa"""
    if not target:
        return await ctx.reply("❌ Vui lòng tag Role cần set Khách VIP! Ví dụ: `.setvip @VIP` (Hoặc gõ `.setvip clear` để hủy gán)")

    if target.strip().lower() in ["clear", "reset", "none", "huy", "xoa", "0"]:
        with get_db() as conn:
            conn.execute("UPDATE store_settings SET vip_role_id = 0 WHERE guild_id = ?", (ctx.guild.id,))
            conn.commit()
        return await ctx.reply("✅ Đã **hủy bỏ** Role Khách VIP tùy chỉnh!")

    role = None
    if ctx.message.role_mentions:
        role = ctx.message.role_mentions[0]
    else:
        t = target.strip()
        if t.isdigit():
            role = ctx.guild.get_role(int(t))
        if not role:
            role = discord.utils.get(ctx.guild.roles, name=t)

    if not role:
        return await ctx.reply("❌ Không tìm thấy Role này! Vui lòng tag trực tiếp Role (VD: `.setvip @VIP`) hoặc gõ `.setvip clear` để hủy.")

    with get_db() as conn:
        conn.execute("UPDATE store_settings SET vip_role_id = ? WHERE guild_id = ?", (role.id, ctx.guild.id))
        conn.commit()

    embed = discord.Embed(
        title="💎 CẬP NHẬT ROLE KHÁCH VIP THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Role được chỉ định:** {role.mention}\n"
            f"┃ ➡️ **Cấp độ thẩm quyền:** `💎 Khách Hàng / VIP` (Level 1)\n"
            f"┃ ➡️ **Quyền hạn:** Ưu đãi và đặc quyền khách quen của Store.\n\n"
            f"💡 *Tất cả thành viên có role {role.mention} sẽ tự động có quyền VIP!*\n"
            f"*(Nếu muốn hủy hoặc đổi lại: gõ `.setvip @RoleKhác` hoặc `.setvip clear`)*"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)


@bot.command(name="unsetvip")
@commands.has_permissions(administrator=True)
async def cmd_unsetvip(ctx: commands.Context):
    """Hủy Role VIP đã gán: .unsetvip"""
    with get_db() as conn:
        conn.execute("UPDATE store_settings SET vip_role_id = 0 WHERE guild_id = ?", (ctx.guild.id,))
        conn.commit()
    await ctx.reply("✅ Đã **hủy bỏ** Role VIP tùy chỉnh!")


@bot.command(name="resetallperms", aliases=["resetperms", "resetquyen", "khoiphucquyen"])
@commands.has_permissions(administrator=True)
async def cmd_resetallperms(ctx: commands.Context):
    """Khôi phục toàn bộ phân quyền của server về mặc định sạch sẽ: .resetallperms"""
    with get_db() as conn:
        # 1. Reset các role tùy chỉnh về 0
        conn.execute(
            "UPDATE store_settings SET admin_role_id = 0, staff_role_id = 0, vip_role_id = 0 WHERE guild_id = ?",
            (ctx.guild.id,),
        )
        # 2. Xóa các quyền lệnh tùy chỉnh riêng
        conn.execute("DELETE FROM command_permissions WHERE guild_id = ?", (ctx.guild.id,))
        conn.commit()

    embed = discord.Embed(
        title="🔄 ĐÃ KHÔI PHỤC TOÀN BỘ PHÂN QUYỀN VỀ MẶC ĐỊNH",
        description=(
            "✅ Tất cả các thiết lập quyền hạn bị nhầm lẫn đã được xóa sạch!\n\n"
            "• **Role Admin:** Trả về mặc định (Chỉ ai có quyền Administrator Discord)\n"
            "• **Role Staff:** Trả về mặc định (Ai có quyền Quản lý tin nhắn / Moderator)\n"
            "• **Role VIP:** Đã hủy bỏ\n"
            "• **Tùy chỉnh lệnh riêng:** Đã đưa tất cả lệnh về phân quyền chuẩn của Bot\n\n"
            "💡 *Bây giờ bạn có thể dùng `.phanquyen` để xem lại hoặc `.setadmin @Role` để gán lại role đúng!*"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)


@bot.command(name="phanquyen", aliases=["perms", "roles", "quyen", "caidatquyen"])
@commands.has_permissions(administrator=True)
async def cmd_phanquyen(ctx: commands.Context):
    """Bảng tổng quan và hướng dẫn phân quyền cực dễ chỉnh: .phanquyen"""
    settings = get_guild_settings(ctx.guild.id)
    admin_r = ctx.guild.get_role(settings.get("admin_role_id", 0))
    staff_r = ctx.guild.get_role(settings.get("staff_role_id", 0))
    vip_r = ctx.guild.get_role(settings.get("vip_role_id", 0))

    admin_str = admin_r.mention if admin_r else "*(Chưa cài - Mặc định ai có quyền Administrator Discord)*"
    staff_str = staff_r.mention if staff_r else "*(Chưa cài - Mặc định ai có quyền Quản lý tin nhắn / Mod)*"
    vip_str = vip_r.mention if vip_r else "*(Chưa cài)*"

    embed = discord.Embed(
        title="🔐 TRUNG TÂM PHÂN QUYỀN MÁY CHỦ",
        description=(
            "Chào mừng bạn đến với hệ thống phân quyền đơn giản & dễ chỉnh nhất!\n"
            "Chỉ cần tag Role là phân quyền xong ngay, không cần cấu hình phức tạp.\n\n"
            f"👑 **Chủ Server:** {ctx.guild.owner.mention} *(Toàn quyền)*\n"
            f"⚡ **Role Quản Trị (Admin):** {admin_str}\n"
            f"🛡️ **Role Nhân Viên (Staff):** {staff_str}\n"
            f"💎 **Role Khách VIP:** {vip_str}\n"
            f"👤 **Thành viên thường:** Dùng lệnh cơ bản (.qr, .ticket, game...)\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        color=COLOR_CYAN,
    )
    embed.add_field(
        name="🛠️ 1. CÁC LỆNH GÁN ROLE CỰC DỄ",
        value=(
            "• `.setadmin @Role` : Gán role Quản trị viên (Admin Level 3)\n"
            "• `.setstaff @Role` : Gán role Nhân viên (Staff Level 2)\n"
            "• `.setvip @Role`   : Gán role Khách VIP (Level 1)\n"
        ),
        inline=False,
    )
    embed.add_field(
        name="🎯 2. TÙY CHỈNH TỪNG LỆNH RIÊNG BIỆT (NẾU CẦN)",
        value=(
            "• `.setcmdperm <lệnh> <0/1/2/3 hoặc @Role>` : Đổi quyền 1 lệnh\n"
            "   VD: `.setcmdperm stock staff` hoặc `.setcmdperm stock 2`\n"
            "   VD: `.setcmdperm ban @Admin`\n"
            "• `.cmdperm <lệnh>` : Xem quyền của 1 lệnh cụ thể\n"
            "• `.cmdperms` : Xem danh sách lệnh đã tùy chỉnh\n"
            "• `.resetcmdperm <lệnh>` : Đặt lại quyền mặc định cho lệnh"
        ),
        inline=False,
    )
    embed.add_field(
        name="🔄 3. NẾU SET LỘN / MUỐN KHÔI PHỤC LẠI",
        value=(
            "• **Gán đè role đúng:** Gõ lại `.setadmin @RoleĐúng` hoặc `.setstaff @RoleĐúng`\n"
            "• **Hủy gán role:** `.setadmin clear` (hoặc `.unsetadmin`), `.setstaff clear`\n"
            "• **Xóa quyền 1 lệnh:** `.resetcmdperm <tên_lệnh>`\n"
            "• **Khôi phục toàn bộ sạch sẽ về gốc:** `.resetallperms`"
        ),
        inline=False,
    )
    embed.set_footer(text="Chủ Server & Admin Discord không bao giờ bị mất quyền! Dùng prefix dấu chấm (.)")
    await ctx.reply(embed=embed)


@bot.command(name="setcmdperm", aliases=["setperm"])
@commands.has_permissions(administrator=True)
async def cmd_setcmdperm(ctx: commands.Context, command_name: str = None, *, perm_target: str = None):
    """
    Cài đặt quyền sử dụng lệnh cho Server:
    .setcmdperm <tên_lệnh> <mức_độ: 0-4 / all / staff / admin / @role / @user>
    """
    if not command_name or not perm_target:
        return await ctx.reply(
            "📖 **Cách dùng lệnh .setcmdperm:**\n"
            "`.setcmdperm <tên_lệnh> <mức_độ / @role>`\n\n"
            "**Các mức độ (Level) hỗ trợ cả chữ và số:**\n"
            "• `0` (hoặc `all`, `member`): Ai cũng dùng được\n"
            "• `1` (hoặc `vip`): Khách VIP trở lên\n"
            "• `2` (hoặc `staff`, `mod`): Nhân viên / Staff trở lên\n"
            "• `3` (hoặc `admin`, `qtv`): Chỉ Quản trị viên\n"
            "• Tag `@Role`: Cấp đặc quyền riêng cho Role đó\n\n"
            "**Ví dụ:**\n"
            "`• .setcmdperm stock staff`\n"
            "`• .setcmdperm qr 0`\n"
            "`• .setcmdperm formacc @Nhân Viên`"
        )

    cmd_name = command_name.strip().lower().lstrip(".>")
    perm_target = perm_target.strip()

    info = get_command_perm_info(ctx.guild.id, cmd_name)
    new_min_level = info["min_level"]
    allowed_roles = list(info["allowed_roles"])
    allowed_users = list(info["allowed_users"])

    LEVEL_MAP = {
        "0": 0, "all": 0, "member": 0, "tatca": 0, "everyone": 0,
        "1": 1, "vip": 1, "khach": 1, "khachhang": 1,
        "2": 2, "staff": 2, "mod": 2, "nhanvien": 2, "nv": 2, "quanly": 2,
        "3": 3, "admin": 3, "qtv": 3, "quantri": 3,
        "4": 4, "owner": 4, "chu": 4,
    }

    target_lower = perm_target.lower()
    if target_lower in LEVEL_MAP:
        new_min_level = LEVEL_MAP[target_lower]
        target_desc = f"Mức độ: `{LEVEL_NAMES.get(new_min_level)}` (Level {new_min_level})"
    elif ctx.message.role_mentions:
        role = ctx.message.role_mentions[0]
        if role.id not in allowed_roles:
            allowed_roles.append(role.id)
        target_desc = f"Vai trò (Role): {role.mention}"
    elif ctx.message.mentions:
        target_user = ctx.message.mentions[0]
        if target_user.id not in allowed_users:
            allowed_users.append(target_user.id)
        target_desc = f"Thành viên: {target_user.mention}"
    else:
        return await ctx.reply("❌ Tham số không hợp lệ! Vui lòng nhập cấp độ (0, 1, 2, 3 hoặc all, staff, admin) hoặc tag `@Role` / `@User`.")

    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    roles_str = ",".join(str(r) for r in allowed_roles)
    users_str = ",".join(str(u) for u in allowed_users)

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO command_permissions (guild_id, command_name, min_level, allowed_roles, allowed_users, is_disabled, updated_at)
            VALUES (?, ?, ?, ?, ?, 0, ?)
            ON CONFLICT(guild_id, command_name) DO UPDATE SET
                min_level = excluded.min_level,
                allowed_roles = excluded.allowed_roles,
                allowed_users = excluded.allowed_users,
                updated_at = excluded.updated_at
            """,
            (ctx.guild.id, cmd_name, new_min_level, roles_str, users_str, now_str),
        )
        conn.commit()

    embed = discord.Embed(
        title="✅ CẬP NHẬT PHÂN QUYỀN LỆNH THÀNH CÔNG",
        description=(
            f"┃ ➡️ **Tên lệnh:** `.{cmd_name}`\n"
            f"┃ ➡️ **Đã cấp quyền cho:** {target_desc}\n"
            f"┃ ➡️ **Mức độ tối thiểu:** `{LEVEL_NAMES.get(new_min_level)}`\n"
            f"┃ ➡️ **Các Role được phép:** {', '.join(f'<@&{r}>' for r in allowed_roles) if allowed_roles else 'Không'}\n"
            f"┃ ➡️ **Các User được phép:** {', '.join(f'<@{u}>' for u in allowed_users) if allowed_users else 'Không'}"
        ),
        color=COLOR_SUCCESS,
    )
    await ctx.reply(embed=embed)


@bot.command(name="cmdperm", aliases=["checkperm"])
async def cmd_cmdperm(ctx: commands.Context, command_name: str = ""):
    """Xem thông tin phân quyền của 1 lệnh cụ thể trong Server: .cmdperm <tên_lệnh>"""
    if not command_name:
        return await ctx.reply("❌ Vui lòng nhập tên lệnh cần kiểm tra! Ví dụ: `.cmdperm stock`")

    cmd_name = command_name.strip().lower().lstrip(".>")
    info = get_command_perm_info(ctx.guild.id, cmd_name)

    status_str = "🔴 ĐANG TẮT" if info["is_disabled"] else "🟢 ĐANG BẬT"
    custom_str = "⭐ Đã tùy biến theo Server" if info["is_custom"] else "⚙️ Mặc định của Bot"

    roles_display = ", ".join(f"<@&{r}>" for r in info["allowed_roles"]) if info["allowed_roles"] else "*Không có*"
    users_display = ", ".join(f"<@{u}>" for u in info["allowed_users"]) if info["allowed_users"] else "*Không có*"

    embed = discord.Embed(
        title=f"🔐 THÔNG TIN QUYỀN LỆNH: .{cmd_name.upper()}",
        description=(
            f"┃ ➡️ **Trạng thái:** {status_str} ({custom_str})\n"
            f"┃ ➡️ **Cấp độ tối thiểu:** `{LEVEL_NAMES.get(info['min_level'], f'Level {info['min_level']}')}` (Level {info['min_level']})\n"
            f"┃ ➡️ **Đặc quyền Role:** {roles_display}\n"
            f"┃ ➡️ **Đặc quyền User:** {users_display}\n\n"
            f"💡 *Admin có thể dùng `.setcmdperm {cmd_name} <level/@role>` để chỉnh quyền.*"
        ),
        color=COLOR_CYAN,
    )
    await ctx.reply(embed=embed)


@bot.command(name="cmdperms", aliases=["listperms", "allperms"])
@commands.has_permissions(administrator=True)
async def cmd_cmdperms(ctx: commands.Context):
    """Xem danh sách các lệnh đã được cấu hình phân quyền tùy chỉnh trong Server."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT command_name, min_level, allowed_roles, allowed_users, is_disabled, updated_at FROM command_permissions WHERE guild_id = ? ORDER BY command_name ASC",
            (ctx.guild.id,),
        ).fetchall()

    if not rows:
        return await ctx.reply("ℹ️ Máy chủ này chưa có lệnh nào bị thay đổi phân quyền tùy chỉnh (Đang dùng mặc định chuẩn của bot)!")

    lines = []
    for r in rows:
        st = "🔴 [Tắt]" if r["is_disabled"] else "🟢 [Bật]"
        lvl = f"Lvl {r['min_level']}"
        roles_cnt = len([x for x in r["allowed_roles"].split(",") if x.strip()]) if r["allowed_roles"] else 0
        lines.append(f"{st} `.{r['command_name']}` — **{lvl}** ({roles_cnt} Roles)")

    embed = discord.Embed(
        title=f"📋 BẢNG PHÂN QUYỀN LỆNH SERVER: {ctx.guild.name.upper()}",
        description="Danh sách các lệnh đã được Quản trị viên thiết lập quyền riêng:\n\n" + "\n".join(lines),
        color=COLOR_CYAN,
    )
    embed.set_footer(text="Dùng .setcmdperm để sửa hoặc .resetcmdperm để xóa")
    await ctx.reply(embed=embed)


@bot.command(name="resetcmdperm")
@commands.has_permissions(administrator=True)
async def cmd_resetcmdperm(ctx: commands.Context, command_name: str):
    """Khôi phục quyền hạn mặc định ban đầu của một lệnh: .resetcmdperm <tên_lệnh>"""
    cmd_name = command_name.strip().lower().lstrip(".>")
    with get_db() as conn:
        conn.execute("DELETE FROM command_permissions WHERE guild_id = ? AND command_name = ?", (ctx.guild.id, cmd_name))
        conn.commit()
    default_lvl = DEFAULT_COMMAND_LEVELS.get(cmd_name, 0)
    await ctx.reply(f"✅ Đã khôi phục lệnh `.{cmd_name}` về phân quyền mặc định: `{LEVEL_NAMES.get(default_lvl)}` (Level {default_lvl})!")


@bot.command(name="disablecmd")
@commands.has_permissions(administrator=True)
async def cmd_disablecmd(ctx: commands.Context, command_name: str):
    """Tắt một lệnh trong Server không cho ai sử dụng: .disablecmd <tên_lệnh>"""
    cmd_name = command_name.strip().lower().lstrip(".>")
    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO command_permissions (guild_id, command_name, min_level, allowed_roles, allowed_users, is_disabled, updated_at)
            VALUES (?, ?, 0, '', '', 1, ?)
            ON CONFLICT(guild_id, command_name) DO UPDATE SET is_disabled = 1, updated_at = excluded.updated_at
            """,
            (ctx.guild.id, cmd_name, now_str),
        )
        conn.commit()
    await ctx.reply(f"🛑 Đã **khóa/tắt** lệnh `.{cmd_name}` trên máy chủ này thành công!")


@bot.command(name="enablecmd")
@commands.has_permissions(administrator=True)
async def cmd_enablecmd(ctx: commands.Context, command_name: str):
    """Mở khóa lại một lệnh đã bị tắt trong Server: .enablecmd <tên_lệnh>"""
    cmd_name = command_name.strip().lower().lstrip(".>")
    with get_db() as conn:
        conn.execute(
            "UPDATE command_permissions SET is_disabled = 0 WHERE guild_id = ? AND command_name = ?",
            (ctx.guild.id, cmd_name),
        )
        conn.commit()
    await ctx.reply(f"🟢 Đã **mở khóa** lệnh `.{cmd_name}` hoạt động bình thường trở lại!")


@bot.command(name="cmdlevel", aliases=["permlevel", "cmdlevels"])
async def cmd_cmdlevel(ctx: commands.Context, command_name: str = ""):
    """Hiển thị các mức độ lệnh hiện có của bot hoặc tra cứu cấp độ của 1 lệnh cụ thể."""
    if command_name:
        cmd_name = command_name.strip().lower().replace(">", "")
        info = get_command_perm_info(ctx.guild.id, cmd_name)
        lvl = info["min_level"]
        embed = discord.Embed(
            title=f"📊 MỨC ĐỘ YÊU CẦU CỦA LỆNH: >{cmd_name.upper()}",
            description=(
                f"┃ ➡️ **Cấp độ yêu cầu:** `{LEVEL_NAMES.get(lvl, f'Level {lvl}')}` (Cấp {lvl}/5)\n"
                f"┃ ➡️ **Mô tả thẩm quyền:** {LEVEL_DESCRIPTIONS.get(lvl, '')}\n"
                f"┃ ➡️ **Cấp độ hiện tại của bạn:** `{LEVEL_NAMES.get(get_user_perm_level(ctx.author))}`"
            ),
            color=COLOR_CYAN,
        )
        return await ctx.reply(embed=embed)

    user_lvl = get_user_perm_level(ctx.author)
    embed = discord.Embed(
        title="🌟 BẢNG PHÂN LOẠI MỨC ĐỘ LỆNH CỦA BOT STORE 🌟",
        description=(
            f"👤 **Cấp độ quyền hiện tại của bạn:** ✨ `{LEVEL_NAMES.get(user_lvl)}` (Level {user_lvl}/5) ✨\n\n"
            f"Bot phân chia toàn bộ hệ thống lệnh thành **6 cấp độ thẩm quyền** sau:\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        color=COLOR_CYAN,
    )
    embed.add_field(
        name="👤 CẤP ĐỘ 0: THÀNH VIÊN (MEMBER)",
        value=(
            "• **Đối tượng:** Tất cả mọi người trong máy chủ.\n"
            "• **Chức năng:** Tài Xỉu, Tung đồng xu, Ví Xu, Điểm danh, Xem giá, Trợ lý AI, Form dán acc/token cá nhân.\n"
            "• **Lệnh mẫu:** `>taixiu`, `>flip`, `>daily`, `>bal`, `>formacc`, `>paste`, `>banggia`, `>ask`"
        ),
        inline=False,
    )
    embed.add_field(
        name="💎 CẤP ĐỘ 1: KHÁCH HÀNG / VIP (CUSTOMER)",
        value=(
            "• **Đối tượng:** Khách mua hàng, người mở đơn hoặc đạt mốc chi tiêu VIP.\n"
            "• **Chức năng:** Mở Ticket hỗ trợ riêng, gửi yêu cầu đóng Ticket, tạo mã thanh toán VietQR tự động.\n"
            "• **Lệnh mẫu:** `>createticket`, `>closerequest`, `>qr <tiền>`"
        ),
        inline=False,
    )
    embed.add_field(
        name="🛡️ CẤP ĐỘ 2: ĐIỀU HÀNH VIÊN / STAFF (MODERATOR)",
        value=(
            "• **Đối tượng:** Nhân viên Store, Quản lý Ticket, Người kiểm duyệt.\n"
            "• **Chức năng:** Quản lý kho hàng, chốt đơn bán acc, đóng Ticket xuất HTML Transcript, xử phạt (warn, mute, kick, clear, lock).\n"
            "• **Lệnh mẫu:** `>stock`, `>sellstock`, `>hold`, `>done`, `>close`, `>warn`, `>mute`, `>kick`, `>clear`"
        ),
        inline=False,
    )
    embed.add_field(
        name="⚡ CẤP ĐỘ 3: QUẢN TRỊ VIÊN (ADMINISTRATOR)",
        value=(
            "• **Đối tượng:** Admin quản lý Server.\n"
            "• **Chức năng:** Setup hệ thống Store, ghim stock, tạo mốc VIP, cộng tiền, tạo Key, cài kênh Log Ticket, quản lý phân quyền lệnh.\n"
            "• **Lệnh mẫu:** `>setupstock`, `>addstock`, `>setstore`, `>ticketlog`, `>setupviproles`, `>setcmdperm`, `>setup_baybot`"
        ),
        inline=False,
    )
    embed.add_field(
        name="👑 CẤP ĐỘ 4 & 5: SERVER OWNER & BOT DEVELOPER",
        value=(
            "• **Đối tượng:** Chủ máy chủ & Nhà phát triển Bot.\n"
            "• **Chức năng:** Ẩn kênh Log Dyno / Kênh bí mật (`>ankenh`), Chặn Quản lý tự ý Add Bot (`>antibot`), Anti-Mass Ban, Treo RPC 24/7 (`>rpc`), Sao lưu/Khôi phục DB.\n"
            "• **Lệnh mẫu:** `>ankenh`, `>themnguoikenh`, `>xoanguoikenh`, `>antibot`, `>rpc`, `>backupdb`, `>restoredb`"
        ),
        inline=False,
    )
    embed.set_footer(text="Gõ >help để xem các lệnh bạn có quyền sử dụng tương ứng với cấp độ!")
    await ctx.reply(embed=embed)


# --- XII. MENU TRỢ GIÚP TỔNG HỢP THEO PHÂN QUYỀN (>help) ---
@bot.command(name="help", aliases=["lenh", "trogiup", "commands"])
async def cmd_help(ctx: commands.Context, command_query: str = None):
    """
    Menu trợ giúp dành cho Staff / Admin / Owner (Thành viên không có quyền gọi sẽ tự động bị xóa tin nhắn chống spam):
    .help [tên_lệnh]
    """
    user_lvl = get_user_perm_level(ctx.author)
    if user_lvl < 2:
        try:
            await ctx.message.delete()
        except Exception:
            pass
        return

    try:
        await ctx.message.delete()
    except Exception:
        pass

    # 1. Tra cứu chi tiết một lệnh cụ thể
    if command_query:
        cmd_name = command_query.strip().lower().lstrip(".>")
        cmd = bot.get_command(cmd_name)
        if not cmd:
            return await ctx.send(f"Không tìm thấy lệnh `.{cmd_name}`.", delete_after=8)

        allowed, reason = check_member_command_access(ctx.author, cmd.name)
        if not allowed:
            return await ctx.send("Bạn không có quyền truy cập lệnh này.", delete_after=6)

        info = get_command_perm_info(ctx.guild.id, cmd.name)
        aliases_str = ", ".join(f"`.{a}`" for a in cmd.aliases) if cmd.aliases else "Không có"
        embed = discord.Embed(
            title=f"CHI TIẾT LỆNH • .{cmd.name.upper()}",
            description=(
                f"**Mô tả:** {cmd.help or 'Không có mô tả chi tiết.'}\n"
                f"**Cú pháp:** `.{cmd.name} {cmd.signature}`\n"
                f"**Viết tắt:** {aliases_str}\n"
                f"**Cấp độ yêu cầu:** `{LEVEL_NAMES.get(info['min_level'])}`"
            ),
            color=COLOR_STORE,
        )
        return await ctx.send(embed=embed, delete_after=45)

    # 2. Menu trợ giúp lowkey tối giản (ít text nhất)
    embed = discord.Embed(
        title=f"Commands · Lv.{user_lvl}",
        color=COLOR_STORE,
    )
    embed.add_field(
        name="Chung",
        value="`.qr <tiền> [nd]` · `.banggia` · `.ticket` · `.formacc` · `.paste` · `.profile`",
        inline=False,
    )
    if user_lvl >= 2:
        embed.add_field(
            name="Staff",
            value="`.setupticket` · `.lendon` · `.done` · `.lg` · `.close` · `.rename` · `.chuyenmuc` · `.cancelqr`",
            inline=False,
        )
    if user_lvl >= 3:
        embed.add_field(
            name="Admin",
            value="`.sepay` · `.setupdon` · `.setuplegit` · `.setupbanggia` · `.ticketlog` · `.doanhthu` · `.phanquyen`",
            inline=False,
        )
    if user_lvl >= 4:
        embed.add_field(
            name="Owner",
            value="`.dashboard` · `.backupall` · `.backupdb` · `.restoredb` · `.antibot` · `.ankenh` · `.rpc`",
            inline=False,
        )
    await ctx.send(embed=embed, delete_after=45)


@bot.event
async def on_command_error(ctx: commands.Context, error):
    """Xử lý lỗi lệnh tập trung, chống spam báo lỗi khi người không có quyền gõ lệnh."""
    if isinstance(error, commands.CommandNotFound):
        return
    elif isinstance(error, commands.CheckFailure):
        return
    elif isinstance(error, commands.MissingPermissions):
        if ctx.guild and (ctx.author.guild_permissions.manage_guild or ctx.author.id == ctx.guild.owner_id):
            if "administrator" in error.missing_permissions:
                try:
                    return await ctx.reinvoke()
                except Exception as reinvoke_err:
                    print(f"⚠️ Lỗi reinvoke lệnh {ctx.command}: {reinvoke_err}")
        if ctx.guild and get_user_perm_level(ctx.author) < 2:
            try:
                await ctx.message.delete()
            except Exception:
                pass
            return
        perms = ", ".join(error.missing_permissions)
        await ctx.reply(f"Bạn không đủ quyền để dùng lệnh này (Yêu cầu: `{perms}`).", delete_after=6)
    elif isinstance(error, commands.BotMissingPermissions):
        perms = ", ".join(error.missing_permissions)
        await ctx.reply(f"❌ Bot thiếu quyền thực thi trên Server! (Yêu cầu quyền: `{perms}`)")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.reply(f"❌ Thiếu tham số bắt buộc `{error.param.name}`! Hãy xem `>help` để biết cú pháp chuẩn.")
    elif isinstance(error, commands.BadArgument):
        await ctx.reply(f"❌ Tham số truyền vào không hợp lệ: {error}")
    else:
        if ctx.command and ctx.command.has_error_handler():
            return
        print(f"⚠️ Lỗi lệnh [{ctx.command}]: {error}")


# =============================================================================
# XI. WEBSERVER KEEP-ALIVE 24/7 & CỔNG WEBHOOK NGÂN HÀNG (SEPAY / CASSO)
# =============================================================================
async def handle_health(request: web.Request):
    """Route trang chủ lowkey tối giản cho Keep-Alive & truy cập nhanh Dashboard."""
    try:
        import hmac
        from cogs.web_dashboard import get_secret, _is_authed
        key = request.query.get("key", "")
        if (key and hmac.compare_digest(key, get_secret())) or _is_authed(request):
            target = f"/dash/?key={key}" if key else "/dash/"
            return web.HTTPFound(target)
    except Exception:
        pass
    html_page = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Console</title>
<style>
body{background:#09090b;color:#fafafa;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;padding:20px}
.box{background:#111114;border:1px solid #27272a;padding:28px 32px;border-radius:12px;max-width:380px;width:100%;text-align:center}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#22c55e;margin-right:8px}
h2{margin:0 0 8px;font-size:16px;font-weight:600;letter-spacing:-.01em}
p{color:#71717a;margin:0 0 20px;font-size:13px}
a{display:inline-block;background:#fafafa;color:#09090b;padding:9px 18px;border-radius:8px;text-decoration:none;font-size:13px;font-weight:600}
a:hover{opacity:.9}
code{background:#18181b;border:1px solid #27272a;padding:2px 6px;border-radius:5px;color:#d4d4d8;font-size:12px}
</style>
</head>
<body>
<div class="box">
  <h2><span class="dot"></span>Online</h2>
  <p>SePay: <code>POST /webhook/sepay</code></p>
  <a href="/dash/">Dashboard</a>
</div>
</body>
</html>"""
    return web.Response(text=html_page, content_type="text/html", status=200)


async def handle_health_json(request: web.Request):
    """JSON Healthcheck cho Railway / Render / Docker / UptimeRobot."""
    storage = get_host_storage_info(DB_PATH)
    scfg = load_sepay_config()
    sec, _ = get_sepay_webhook_secret()
    lat = 0
    try:
        if bot.latency is not None and bot.latency == bot.latency:
            lat = max(0, round(bot.latency * 1000))
    except Exception:
        lat = 0
    return web.json_response({
        "ok": True,
        "ready": bool(bot.is_ready()),
        "guilds": len(bot.guilds),
        "latency_ms": lat,
        "platform": storage["platform"],
        "db_persistent": storage["is_persistent"],
        "sepay_enabled": bool(scfg.get("enabled", True)),
        "sepay_auth": bool(sec),
    })


async def process_sepay_webhook_data(data: Any) -> Dict[str, Any]:
    """
    Core xử lý giao dịch ngân hàng từ SePay / Casso / Dashboard Test:
    - Chống trùng lặp bằng dedupe_key (sepay_id / referenceCode / hash)
    - Lọc chỉ nhận tiền vào (transferType == 'in')
    - Kiểm tra hết hạn QR & chuyển thiếu tiền (underpaid)
    - Định tuyến đúng phòng Ticket / QR + Kênh log dự phòng + Kênh mirror tất cả GD
    - Tự động cộng chi tiêu VIP nếu bật
    """
    scfg = load_sepay_config()
    if not scfg.get("enabled", True):
        return {"success": True, "processed": 0, "skipped": 0, "message": "SePay webhook đang tắt"}

    transactions = parse_sepay_payload(data)
    if not transactions:
        return {"success": True, "processed": 0, "skipped": 0, "message": "No transactions found"}

    processed = 0
    duplicates = 0
    results: List[Dict[str, Any]] = []

    for tx in transactions:
        amt = int(tx.get("amount", 0))
        desc = tx.get("content", "")
        tx_type = tx.get("transfer_type", "in")

        if amt <= 0:
            continue

        with get_db() as conn:
            is_dup, row_id = insert_or_check_bank_tx(conn, tx)

        if is_dup:
            duplicates += 1
            print(f"ℹ️ [SEPAY] Bỏ qua giao dịch trùng lặp ({tx['dedupe_key']})")
            continue

        # Bỏ qua tiền ra (transferType == 'out') để không cộng nhầm khi bạn chuyển khoản đi
        if scfg.get("only_transfer_in", True) and tx_type == "out":
            with get_db() as conn:
                update_bank_tx_result(conn, row_id, "ignored_out")
            results.append({"id": row_id, "status": "ignored_out", "amount": amt})
            continue

        print(f"💰 [SEPAY] +{format_vnd(amt)} | '{desc}'")
        processed += 1

        # 1. Ưu tiên Quỹ Server (ServerFund)
        fund_cog = bot.get_cog("ServerFund")
        if fund_cog and hasattr(fund_cog, "process_incoming_bank_tx"):
            try:
                handled = await fund_cog.process_incoming_bank_tx(amt, desc, tx)
                if handled:
                    with get_db() as conn:
                        update_bank_tx_result(conn, row_id, "fund")
                    results.append({"id": row_id, "status": "fund", "amount": amt})
                    continue
            except Exception as e:
                print(f"⚠️ [SEPAY] Lỗi ServerFund: {e}")

        target_channel, customer_user_id, matched_code, is_expired, expected_amount = await resolve_payment_channel_and_user(desc)
        final_status = "unmatched"
        matched_guild_id = 0
        matched_ch_id = 0

        if target_channel:
            matched_guild_id = target_channel.guild.id
            matched_ch_id = target_channel.id
            customer_member = target_channel.guild.get_member(customer_user_id) if customer_user_id else None
            mention_str = customer_member.mention if customer_member else ""

            if is_expired:
                final_status = "expired"
                embed = discord.Embed(
                    title=f"QR hết hạn · +{format_vnd(amt)}",
                    description=f"Mã: `{matched_code or 'N/A'}`\nND: `{desc[:180]}`\nStaff kiểm tra thủ công.",
                    color=COLOR_GOLD,
                )
            elif scfg.get("check_exact_amount", True) and expected_amount > 0 and amt < expected_amount:
                final_status = "underpaid"
                missing = expected_amount - amt
                embed = discord.Embed(
                    title=f"Thiếu tiền · +{format_vnd(amt)}",
                    description=(
                        f"Yêu cầu: `{format_vnd(expected_amount)}` · Thiếu: **`{format_vnd(missing)}`**\n"
                        f"Mã: `{matched_code or 'N/A'}` · ND: `{desc[:140]}`"
                    ),
                    color=COLOR_GOLD,
                )
            else:
                final_status = "matched"
                try:
                    with get_db() as conn:
                        conn.execute(
                            "UPDATE pending_payments SET status = 'paid' WHERE code = ? OR code LIKE ?",
                            (matched_code, f"%{matched_code}%"),
                        )
                        conn.commit()
                except Exception:
                    pass

                embed = build_payment_success_embed(
                    guild=target_channel.guild,
                    amount=amt,
                    desc=desc,
                    matched_code=matched_code,
                )

            try:
                await target_channel.send(content=mention_str or None, embed=embed)
            except Exception as e:
                print(f"⚠️ [SEPAY] Lỗi gửi tin vào #{target_channel.name}: {e}")

            # Cộng chi tiêu VIP khi giao dịch khớp thành công
            if final_status == "matched" and scfg.get("auto_vip_credit", True) and customer_member:
                now_dt = datetime.now(VN_TZ)
                with get_db() as conn:
                    conn.execute(
                        """
                        INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            target_channel.guild.id,
                            bot.user.id if bot.user else 0,
                            customer_member.id,
                            amt,
                            f"SePay ({matched_code})",
                            now_dt.strftime("%H:%M %d/%m/%Y"),
                            now_dt.strftime("%Y-%m-%d"),
                            now_dt.strftime("%Y-%m"),
                        ),
                    )
                    conn.commit()
                try:
                    await check_and_upgrade_vip_role(target_channel.guild, customer_member, notify_channel=target_channel)
                except Exception as e:
                    print(f"⚠️ [SEPAY] Lỗi nâng cấp VIP: {e}")
        else:
            # Fallback cho giao dịch chưa khớp mã Ticket/QR — CHỈ gửi tới guild khớp STK nhận (không broadcast đa server!)
            tx_acc_norm = re.sub(r"[^0-9A-Za-z]", "", str(tx.get("account_number") or "")).upper()
            if tx_acc_norm == "0000000000":
                tx_acc_norm = ""

            guild_settings_map: Dict[int, Dict[str, Any]] = {}
            try:
                with get_db() as conn:
                    for srow in conn.execute("SELECT guild_id, account_no, ticket_log_channel_id FROM store_settings").fetchall():
                        guild_settings_map[int(srow["guild_id"])] = dict(srow)
            except Exception:
                pass

            acc_matched_guilds: List[discord.Guild] = []
            if tx_acc_norm:
                for g in bot.guilds:
                    g_acc = re.sub(
                        r"[^0-9A-Za-z]", "", str((guild_settings_map.get(g.id) or {}).get("account_no") or "")
                    ).upper()
                    if g_acc and g_acc != "0000000000" and g_acc == tx_acc_norm:
                        acc_matched_guilds.append(g)

            if acc_matched_guilds:
                unmatched_target_guilds = acc_matched_guilds
                if len(acc_matched_guilds) == 1:
                    matched_guild_id = acc_matched_guilds[0].id
            elif len(bot.guilds) == 1:
                unmatched_target_guilds = list(bot.guilds)
                matched_guild_id = bot.guilds[0].id
            else:
                unmatched_target_guilds = []
                print(
                    f"ℹ️ [SEPAY] Giao dịch chưa khớp ticket (STK nhận: {tx_acc_norm or 'N/A'}) "
                    f"không khớp store_settings.account_no của server nào — bỏ qua broadcast đa server."
                )

            guild_ch_map = scfg.get("guild_channels") or {}
            for guild in unmatched_target_guilds:
                g_entry = guild_ch_map.get(str(guild.id)) or {}
                fb_id = int(g_entry.get("fallback_channel_id") or 0)
                log_ch = guild.get_channel(fb_id) if fb_id else None
                if not log_ch:
                    g_st = guild_settings_map.get(guild.id) or get_guild_settings(guild.id)
                    log_ch_id = int(g_st.get("ticket_log_channel_id") or 0)
                    log_ch = guild.get_channel(log_ch_id) if log_ch_id else None
                if not log_ch:
                    log_ch = discord.utils.find(
                        lambda c: any(k in c.name.lower() for k in ("bank", "sepay", "bill", "log")),
                        guild.text_channels,
                    )
                if log_ch:
                    fb_embed = discord.Embed(
                        title=f"SePay · +{format_vnd(amt)}",
                        description=f"ND: `{desc[:220]}`\nChưa khớp ticket · `.done @user {amt}`",
                        color=MK_COLOR_DARK,
                    )
                    try:
                        await log_ch.send(embed=fb_embed)
                    except Exception:
                        pass

        # Kênh mirror log toàn bộ tiền vào — CHỈ mirror tới đúng guild khớp giao dịch (hoặc khớp STK), tuyệt đối không lộ sang server khác!
        guild_ch_map = scfg.get("guild_channels") or {}
        mirror_guilds: List[discord.Guild] = []
        if target_channel and matched_guild_id:
            mg = bot.get_guild(matched_guild_id)
            if mg:
                mirror_guilds = [mg]
        else:
            tx_acc_norm = re.sub(r"[^0-9A-Za-z]", "", str(tx.get("account_number") or "")).upper()
            if tx_acc_norm == "0000000000":
                tx_acc_norm = ""
            if tx_acc_norm:
                try:
                    with get_db() as conn:
                        rows_acc = conn.execute("SELECT guild_id, account_no FROM store_settings").fetchall()
                    matched_gids = {
                        int(r["guild_id"])
                        for r in rows_acc
                        if re.sub(r"[^0-9A-Za-z]", "", str(r["account_no"] or "")).upper() == tx_acc_norm
                    }
                    mirror_guilds = [g for g in bot.guilds if g.id in matched_gids]
                except Exception:
                    mirror_guilds = []
            if not mirror_guilds and len(bot.guilds) == 1:
                mirror_guilds = list(bot.guilds)

        for guild in mirror_guilds:
            g_entry = guild_ch_map.get(str(guild.id)) or {}
            all_id = int(g_entry.get("all_log_channel_id") or 0)
            if all_id and all_id != matched_ch_id:
                all_ch = guild.get_channel(all_id)
                if all_ch:
                    try:
                        mirror = discord.Embed(
                            description=f"**+{format_vnd(amt)}** · `{final_status}` · `{matched_code or '-'}` · `{(desc or '')[:120]}`",
                            color=MK_COLOR_SUCCESS if final_status == "matched" else MK_COLOR_DARK,
                        )
                        await all_ch.send(embed=mirror)
                    except Exception:
                        pass

        with get_db() as conn:
            update_bank_tx_result(
                conn,
                row_id,
                final_status,
                matched_code=matched_code or "",
                guild_id=matched_guild_id,
                channel_id=matched_ch_id,
                user_id=customer_user_id or 0,
            )
        results.append({"id": row_id, "status": final_status, "amount": amt, "code": matched_code or ""})

    return {"success": True, "processed": processed, "duplicates": duplicates, "results": results}


async def handle_bank_webhook(request: web.Request):
    """Cổng nhận Webhook tự động chuẩn SePay (Authorization: Apikey <KEY>) & Casso."""
    q_secret = request.query.get("secret", "") or request.query.get("apikey", "")
    authed, reason = verify_sepay_auth(dict(request.headers), q_secret)
    if not authed:
        print(f"⚠️ [SEPAY WEBHOOK] Từ chối truy cập ({reason})")
        return web.json_response({"success": False, "error": "Unauthorized"}, status=401)

    try:
        data = await request.json()
    except Exception as e:
        print(f"⚠️ [SEPAY WEBHOOK] JSON không hợp lệ: {e}")
        return web.json_response({"success": False, "error": "Invalid JSON"}, status=400)

    res = await process_sepay_webhook_data(data)
    return web.json_response(res, status=200)


async def start_webserver():
    """Khởi chạy aiohttp Web Server ngầm cùng Event Loop của Bot."""
    try:
        app = web.Application(client_max_size=30 * 1024 * 1024)

        # Tích hợp Public Web Menu (/, /menu, /menu/{branch_slug}, /api/public/menu)
        try:
            from cogs.web_menu import register_web_menu
            register_web_menu(app, bot)
            print("🌐 [WEB MENU] Đã tích hợp Public Web Menu (/, /menu, /api/public/menu)!")
        except Exception as e_wm:
            print(f"⚠️ [WEB MENU] Không thể kích hoạt Public Web Menu: {e_wm}")

        # Fallback GET / -> handle_health nếu cogs.web_menu chưa đăng ký GET /
        has_root_get = any(
            route.method == "GET" and getattr(route.resource, "canonical", None) == "/"
            for route in app.router.routes()
        )
        if not has_root_get:
            app.router.add_get("/", handle_health)

        app.router.add_get("/health", handle_health_json)
        app.router.add_post("/", handle_bank_webhook)
        app.router.add_post("/webhook", handle_bank_webhook)
        app.router.add_post("/webhook/bank", handle_bank_webhook)
        app.router.add_post("/webhook/sepay", handle_bank_webhook)
        app.router.add_post("/api/sepay/webhook", handle_bank_webhook)

        # Tích hợp Web Dashboard quản trị
        try:
            from cogs.web_dashboard import register_dashboard, announce_dashboard_link
            register_dashboard(app, bot)
            bot.loop.create_task(announce_dashboard_link(bot))
            print("🚀 [DASHBOARD] Đã tích hợp Dashboard quản trị vào Web Server!")
        except Exception as e_dash:
            print(f"⚠️ [DASHBOARD] Không thể kích hoạt Dashboard: {e_dash}")

        # Tích hợp StreamFarming Central Host: tự động bật nếu tồn tại thư mục streamfarm/ (trừ khi ENABLE_STREAMFARM=0)
        _sf_env = os.getenv("ENABLE_STREAMFARM", "").strip().lower()
        _sf_entry = os.path.join(os.path.dirname(os.path.abspath(__file__)), "streamfarm", "central-host", "src", "index.js")
        _should_start_sf = (
            _sf_env in ("1", "true", "yes", "on")
            if _sf_env in ("0", "false", "no", "off", "1", "true", "yes", "on")
            else os.path.isfile(_sf_entry)
        )
        if _should_start_sf:
            try:
                from streamfarm_bridge import register_streamfarm_bridge
                register_streamfarm_bridge(app, bot)
                print("🚀 [STREAMFARM] Đã tích hợp StreamFarming Central Host (/sf/ + /socket.io/)!")
            except Exception as e_sf:
                print(f"⚠️ [STREAMFARM] Không thể kích hoạt StreamFarming Bridge: {e_sf}")

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", PORT)
        await site.start()
        print(f"🌐 Keep-Alive & SePay Webhook Server đang lắng nghe tại cổng {PORT}")
    except Exception as e:
        print(f"⚠️ Không thể khởi chạy Web Server tại cổng {PORT}: {e}")


# =============================================================================
# XII. KHỞI CHẠY CHƯƠNG TRÌNH
# =============================================================================
if __name__ == "__main__":
    init_db()
    if not TOKEN or TOKEN == "THAY_TOKEN_BOT_CUA_BAN_VAO_DAY":
        print("❌ Lỗi: Chưa cung cấp DISCORD_TOKEN trong file .env hoặc biến môi trường!")
        exit(1)
    try:
        bot.run(TOKEN)
    except discord.errors.PrivilegedIntentsRequired:
        print("\n" + "="*70)
        print("❌ LỖI: Bot chưa được bật 'Privileged Gateway Intents' trên Discord Developer Portal!")
        print("Vui lòng truy cập: https://discord.com/developers/applications")
        print("Chọn Bot -> Tab 'Bot' -> Kéo xuống phần 'Privileged Gateway Intents':")
        print("  [x] PRESENCE INTENT")
        print("  [x] SERVER MEMBERS INTENT")
        print("  [x] MESSAGE CONTENT INTENT")
        print("Bật cả 3 tùy chọn trên rồi lưu lại (Save Changes), sau đó khởi động lại Bot!")
        print("="*70 + "\n")
    except discord.errors.LoginFailure:
        print("❌ Lỗi: Token Discord không chính xác hoặc đã bị reset!")
    except Exception as e:
        print(f"❌ Lỗi khởi chạy Bot: {e}")
