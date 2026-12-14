# -*- coding: utf-8 -*-
"""
=============================================================================
COG: HỆ THỐNG TÍCH LŨY DONATE LOWKEY (10P VIETQR + LIVE PANEL + MENU + ROLE)
- 1 nút Donate: bấm là ra ngay mã VietQR cá nhân hóa (hạn 10 phút tự hủy).
- SePay Webhook tiền vào: tự cộng dồn tổng tiền tích lũy, cập nhật Live Panel,
  bắn log thông báo ra kênh riêng ai vừa bank bao nhiêu tiền, và tự cấp Role Donate.
- Menu dropdown ngay trên Panel: xem Top Donate, Lịch sử bank, Tích lũy cá nhân.
- Toàn bộ Icon/Emoji, chữ, màu, Role Donate, Kênh Log, Kênh Panel chỉnh trực tiếp trên Web.
=============================================================================
"""
import os
import re
import io
import json
import time
import random
import sqlite3
import asyncio
from urllib.parse import quote
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple

import aiohttp
import discord
from discord.ext import commands, tasks
from discord import ui

VN_TZ = timezone(timedelta(hours=7))

COLOR_LOWKEY = 0x1E1F22
COLOR_SUCCESS = 0x23A559
COLOR_DANGER = 0xDA373C

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
DONATE_UI_CONFIG_FILE = os.path.join(CONFIG_DIR, "donate_ui_config.json")

railway_vol = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
if os.getenv("DB_PATH"):
    DB_PATH = os.getenv("DB_PATH")
elif railway_vol:
    DB_PATH = os.path.join(railway_vol, "bot_data.db")
elif os.path.isdir("/data"):
    DB_PATH = "/data/bot_data.db"
else:
    DB_PATH = "bot_data.db"

ENV_BANK_CODE = os.getenv("BANK_CODE", "MB")
ENV_ACCOUNT_NO = os.getenv("ACCOUNT_NO", "0000000000")
ENV_ACCOUNT_NAME = os.getenv("ACCOUNT_NAME", "CHU CUA HANG")

DEFAULT_DONATE_UI: Dict[str, Any] = {
    "title": "Donate",
    "title_emoji": "",
    "description": "",
    "color": "#1E1F22",
    "log_color": "#23A559",
    "banner_url": "",
    "footer": "",
    "btn_label": "Donate",
    "btn_emoji": "",
    "btn_style": "secondary",
    "menu_placeholder": "Xem tích lũy & danh sách donate...",
    "menu_top_label": "Top Donate",
    "menu_top_emoji": "",
    "menu_history_label": "Lịch sử gần đây",
    "menu_history_emoji": "",
    "menu_me_label": "Tích lũy của tôi",
    "menu_me_emoji": "",
    "log_title": "Donate mới",
    "log_emoji": "",
    "qr_title": "VietQR Donate · {minutes}p",
}


# =============================================================================
# I. DATABASE & UI CONFIG
# =============================================================================
def get_db() -> sqlite3.Connection:
    db_path = os.getenv("DB_PATH") or DB_PATH
    db_dir = os.path.dirname(db_path)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_fund_db() -> None:
    with get_db() as conn:
        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS server_fund_settings (
                guild_id INTEGER PRIMARY KEY,
                channel_id INTEGER DEFAULT 0,
                board_channel_id INTEGER DEFAULT 0,
                board_message_id INTEGER DEFAULT 0,
                bank_code TEXT DEFAULT '',
                account_no TEXT DEFAULT '',
                account_name TEXT DEFAULT '',
                goal_amount INTEGER DEFAULT 0,
                goal_title TEXT DEFAULT '',
                memo_prefix TEXT DEFAULT 'DONATE',
                fund_name TEXT DEFAULT 'Donate',
                donate_role_id INTEGER DEFAULT 0,
                min_role_amount INTEGER DEFAULT 0,
                qr_minutes INTEGER DEFAULT 10
            )
        """)
        cols = [r["name"] for r in c.execute("PRAGMA table_info(server_fund_settings)").fetchall()]
        migrations = [
            ("board_channel_id", "INTEGER DEFAULT 0"),
            ("board_message_id", "INTEGER DEFAULT 0"),
            ("goal_amount", "INTEGER DEFAULT 0"),
            ("goal_title", "TEXT DEFAULT ''"),
            ("donate_role_id", "INTEGER DEFAULT 0"),
            ("min_role_amount", "INTEGER DEFAULT 0"),
            ("role_duration_days", "INTEGER DEFAULT 30"),
            ("role_stack_mode", "TEXT DEFAULT 'extend'"),
            ("qr_minutes", "INTEGER DEFAULT 10"),
        ]
        for col, ddl in migrations:
            if col not in cols:
                c.execute(f"ALTER TABLE server_fund_settings ADD COLUMN {col} {ddl}")

        c.execute("""
            CREATE TABLE IF NOT EXISTS server_fund_role_tiers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                role_id INTEGER NOT NULL,
                min_amount INTEGER DEFAULT 0,
                duration_days INTEGER DEFAULT 30,
                match_by TEXT DEFAULT 'single',
                stack_mode TEXT DEFAULT 'extend',
                label TEXT DEFAULT ''
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS server_fund_active_roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                role_id INTEGER NOT NULL,
                granted_at REAL DEFAULT 0,
                expires_at REAL DEFAULT 0,
                duration_days INTEGER DEFAULT 30,
                source_note TEXT DEFAULT '',
                UNIQUE(guild_id, user_id, role_id)
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS server_fund_donations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                user_id INTEGER DEFAULT 0,
                donor_name TEXT DEFAULT 'Ẩn danh',
                amount INTEGER DEFAULT 0,
                content TEXT DEFAULT '',
                tx_code TEXT DEFAULT '',
                created_at TEXT,
                timestamp REAL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS server_fund_expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                admin_id INTEGER DEFAULT 0,
                amount INTEGER DEFAULT 0,
                reason TEXT DEFAULT '',
                created_at TEXT,
                timestamp REAL
            )
        """)
        conn.commit()


def load_donate_ui_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_DONATE_UI)
    if os.path.exists(DONATE_UI_CONFIG_FILE):
        try:
            with open(DONATE_UI_CONFIG_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
                if isinstance(raw, dict):
                    cfg.update(raw)
        except Exception:
            pass
    return cfg


def save_donate_ui_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    cfg = load_donate_ui_config()
    for k in DEFAULT_DONATE_UI:
        if k in raw:
            cfg[k] = str(raw.get(k) or "").strip()
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = DONATE_UI_CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DONATE_UI_CONFIG_FILE)
    return cfg


# =============================================================================
# II. TIỆN ÍCH (EMOJI, FORMAT TIỀN, QR, QUYỀN)
# =============================================================================
def parse_smart_amount(val_str: str) -> int:
    s = (val_str or "").strip().lower().replace(",", "").replace(".", "").replace("_", "")
    # Hỗ trợ dạng 1.5m trước khi xóa dấu chấm
    raw = (val_str or "").strip().lower().replace(",", "").replace("_", "")
    m_mid = re.match(r"^(\d+)(tr|m|k)(\d+)$", raw)
    if m_mid:
        main_part, unit, sub_part = m_mid.groups()
        mult = 1_000_000 if unit in ("tr", "m") else 1_000
        sub_val = int(sub_part) * (mult // (10 ** len(sub_part)))
        return int(main_part) * mult + sub_val
    m_suffix = re.match(r"^(\d+(?:\.\d+)?)\s*(k|m|tr|b|ty)?$", raw)
    if not m_suffix:
        if s.isdigit():
            return int(s)
        raise ValueError("Số tiền không hợp lệ.")
    num_str, unit = m_suffix.groups()
    mult = {None: 1, "k": 1_000, "m": 1_000_000, "tr": 1_000_000, "b": 1_000_000_000, "ty": 1_000_000_000}[unit]
    return int(float(num_str) * mult)


def format_vnd(amount: int) -> str:
    return f"{int(amount or 0):,}".replace(",", ".") + "đ"


def _hex_color(raw: str, default: int = COLOR_LOWKEY) -> int:
    try:
        s = str(raw or "").strip().lstrip("#")
        if len(s) == 6:
            return int(s, 16)
    except Exception:
        pass
    return default


def _resolve_emojis(guild: Optional[discord.Guild], text: str) -> str:
    if not text:
        return ""
    try:
        from bot import resolve_guild_emojis_in_text
        return resolve_guild_emojis_in_text(guild, text)
    except Exception:
        return text


def _parse_emoji(raw: str, guild: Optional[discord.Guild] = None):
    raw = (raw or "").strip()
    if not raw or raw.lower() in ("none", "null"):
        return None
    try:
        from bot import parse_discord_emoji
        return parse_discord_emoji(raw, guild)
    except Exception:
        m = re.match(r"^<(a?):([A-Za-z0-9_~-]{1,32}):(\d{15,25})>$", raw)
        if m:
            eid = int(m.group(3))
            is_anim = bool(m.group(1))
            ename = m.group(2)
            if guild and getattr(guild, "emojis", None):
                for e in guild.emojis:
                    if e.id == eid:
                        is_anim = is_anim or bool(e.animated)
                        ename = e.name
                        break
            return discord.PartialEmoji(name=ename, id=eid, animated=is_anim)
        if any(ord(c) > 127 for c in raw):
            return raw[:8]
        return None


def render_progress_bar(current: int, goal: int, length: int = 12) -> str:
    if goal <= 0:
        return ""
    ratio = min(max(current / goal, 0.0), 1.0)
    percent = (current / goal) * 100
    filled = int(round(length * ratio))
    return f"`{'█' * filled}{'░' * (length - filled)}` {percent:.0f}%"


async def fetch_qr_bytes(bank_code: str, account_no: str, account_name: str, amount: int, add_info: str) -> Tuple[Optional[bytes], str]:
    bank_clean = quote(bank_code.strip().upper())
    acc_clean = quote(account_no.strip())
    name_clean = quote(account_name.strip().upper())
    info_clean = quote(add_info.strip())

    sepay_url = f"https://qr.sepay.vn/img?bank={bank_clean}&acc={acc_clean}&template=compact&amount={amount}&des={info_clean}"
    vietqr_url = f"https://img.vietqr.io/image/{bank_clean}-{acc_clean}-compact2.png?accountName={name_clean}&amount={amount}&addInfo={info_clean}"
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "image/*,*/*;q=0.8"}
    async with aiohttp.ClientSession() as session:
        for url in (sepay_url, vietqr_url):
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        if len(data) > 1000:
                            return data, url
            except Exception:
                continue
    return None, sepay_url


def is_fund_manager(member: discord.Member) -> bool:
    if not isinstance(member, discord.Member):
        return False
    if member.guild and member.id == member.guild.owner_id:
        return True
    perms = member.guild_permissions
    if perms.administrator or perms.manage_guild:
        return True
    return False


# =============================================================================
# III. TRUY VẤN DỮ LIỆU QUỸ / DONATE
# =============================================================================
def get_fund_settings(guild_id: int) -> Dict[str, Any]:
    init_fund_db()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM server_fund_settings WHERE guild_id = ?", (guild_id,)).fetchone()
        store_row = None
        try:
            store_row = conn.execute(
                "SELECT bank_code, account_no, account_name FROM store_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        except Exception:
            store_row = None

        b_def = (store_row["bank_code"] if store_row and store_row["bank_code"] else ENV_BANK_CODE)
        a_def = (store_row["account_no"] if store_row and store_row["account_no"] else ENV_ACCOUNT_NO)
        n_def = (store_row["account_name"] if store_row and store_row["account_name"] else ENV_ACCOUNT_NAME)

        if not row:
            conn.execute(
                """
                INSERT OR IGNORE INTO server_fund_settings
                (guild_id, bank_code, account_no, account_name, goal_amount, memo_prefix, fund_name, qr_minutes)
                VALUES (?, ?, ?, ?, 0, 'DONATE', 'Donate', 10)
                """,
                (guild_id, b_def, a_def, n_def),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM server_fund_settings WHERE guild_id = ?", (guild_id,)).fetchone()

        d = dict(row) if row else {}
        # Tự fallback STK từ store_settings nếu bank của quỹ để trống
        if not d.get("bank_code"):
            d["bank_code"] = b_def
        if not d.get("account_no") or d.get("account_no") == "0000000000":
            d["account_no"] = a_def
        if not d.get("account_name") or d.get("account_name") == "CHU QUY SERVER":
            d["account_name"] = n_def
        if not d.get("memo_prefix"):
            d["memo_prefix"] = "DONATE"
        if not d.get("qr_minutes"):
            d["qr_minutes"] = 10
        if d.get("role_duration_days") is None:
            d["role_duration_days"] = 30
        if not d.get("role_stack_mode"):
            d["role_stack_mode"] = "extend"
        return d


def update_fund_settings(guild_id: int, **kwargs) -> Dict[str, Any]:
    get_fund_settings(guild_id)
    allowed = {
        "channel_id", "board_channel_id", "board_message_id",
        "bank_code", "account_no", "account_name",
        "goal_amount", "goal_title", "memo_prefix", "fund_name",
        "donate_role_id", "min_role_amount", "role_duration_days", "role_stack_mode", "qr_minutes",
    }
    fields, values = [], []
    for k, v in kwargs.items():
        if k in allowed:
            fields.append(f"{k} = ?")
            values.append(v)
    if fields:
        values.append(guild_id)
        with get_db() as conn:
            conn.execute(f"UPDATE server_fund_settings SET {', '.join(fields)} WHERE guild_id = ?", values)
            conn.commit()
    return get_fund_settings(guild_id)


def get_donate_role_tiers(guild_id: int) -> List[Dict[str, Any]]:
    """Lấy danh sách các gói Role Donate có thời hạn (30 ngày, 60 ngày, 90 ngày, vĩnh viễn...) của server."""
    init_fund_db()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM server_fund_role_tiers WHERE guild_id = ? ORDER BY min_amount ASC, duration_days ASC, id ASC",
            (guild_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def save_donate_role_tiers(guild_id: int, tiers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Lưu danh sách gói Role Donate có thời hạn từ Web Dashboard."""
    init_fund_db()
    cleaned: List[Tuple[int, int, int, int, str, str, str]] = []
    for item in (tiers or [])[:25]:
        if not isinstance(item, dict):
            continue
        rid_str = str(item.get("role_id") or "0").strip()
        if not rid_str.isdigit() or int(rid_str) <= 0:
            continue
        try:
            min_amt = max(0, int(item.get("min_amount") or 0))
        except Exception:
            min_amt = 0
        try:
            dur_days = max(0, min(3650, int(item.get("duration_days") if item.get("duration_days") is not None else 30)))
        except Exception:
            dur_days = 30
        match_by = str(item.get("match_by") or "single").strip().lower()
        if match_by not in ("single", "total"):
            match_by = "single"
        stack_mode = str(item.get("stack_mode") or "extend").strip().lower()
        if stack_mode not in ("extend", "reset"):
            stack_mode = "extend"
        label = str(item.get("label") or "").strip()[:60]
        cleaned.append((guild_id, int(rid_str), min_amt, dur_days, match_by, stack_mode, label))

    with get_db() as conn:
        conn.execute("DELETE FROM server_fund_role_tiers WHERE guild_id = ?", (guild_id,))
        for row in cleaned:
            conn.execute(
                """
                INSERT INTO server_fund_role_tiers
                (guild_id, role_id, min_amount, duration_days, match_by, stack_mode, label)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
        conn.commit()
    return get_donate_role_tiers(guild_id)


def get_active_donate_roles(guild_id: int, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Lấy danh sách thành viên đang giữ Role Donate có thời hạn (kèm hạn hết)."""
    init_fund_db()
    with get_db() as conn:
        if user_id:
            rows = conn.execute(
                "SELECT * FROM server_fund_active_roles WHERE guild_id = ? AND user_id = ? ORDER BY expires_at ASC",
                (guild_id, int(user_id)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM server_fund_active_roles WHERE guild_id = ? ORDER BY CASE WHEN expires_at = 0 THEN 9999999999 ELSE expires_at END ASC",
                (guild_id,),
            ).fetchall()
    now = time.time()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        exp = float(d.get("expires_at") or 0)
        d["is_permanent"] = (exp <= 0)
        d["seconds_left"] = max(0, int(exp - now)) if exp > 0 else -1
        d["days_left"] = round(d["seconds_left"] / 86400.0, 1) if exp > 0 else -1
        d["expires_str"] = (
            "Vĩnh viễn" if exp <= 0
            else datetime.fromtimestamp(exp, tz=VN_TZ).strftime("%H:%M %d/%m/%Y")
        )
        out.append(d)
    return out


def upsert_active_donate_role_record(
    guild_id: int,
    user_id: int,
    role_id: int,
    duration_days: int = 30,
    stack_mode: str = "extend",
    source_note: str = "",
) -> Dict[str, Any]:
    """Lưu hoặc gia hạn mốc thời gian của 1 Role Donate trong SQLite (duration_days=0 là vĩnh viễn)."""
    init_fund_db()
    now = time.time()
    dur = max(0, min(3650, int(duration_days or 0)))
    with get_db() as conn:
        old = conn.execute(
            "SELECT * FROM server_fund_active_roles WHERE guild_id = ? AND user_id = ? AND role_id = ?",
            (guild_id, int(user_id), int(role_id)),
        ).fetchone()
        if dur == 0:
            new_exp = 0.0
        else:
            old_exp = float(old["expires_at"] or 0) if old else 0.0
            if old and old_exp == 0.0 and int(old["duration_days"] or 0) == 0:
                # Đã có vĩnh viễn trước đó thì giữ vĩnh viễn
                new_exp = 0.0
            elif stack_mode == "extend" and old_exp > now:
                new_exp = old_exp + dur * 86400.0
            else:
                new_exp = now + dur * 86400.0

        conn.execute(
            """
            INSERT INTO server_fund_active_roles
            (guild_id, user_id, role_id, granted_at, expires_at, duration_days, source_note)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id, role_id) DO UPDATE SET
                granted_at = excluded.granted_at,
                expires_at = excluded.expires_at,
                duration_days = excluded.duration_days,
                source_note = excluded.source_note
            """,
            (guild_id, int(user_id), int(role_id), now, new_exp, dur, str(source_note or "")[:120]),
        )
        conn.commit()
    return {
        "guild_id": guild_id,
        "user_id": int(user_id),
        "role_id": int(role_id),
        "duration_days": dur,
        "expires_at": new_exp,
    }


def delete_active_donate_role_record(guild_id: int, user_id: int, role_id: int) -> bool:
    init_fund_db()
    with get_db() as conn:
        cur = conn.execute(
            "DELETE FROM server_fund_active_roles WHERE guild_id = ? AND user_id = ? AND role_id = ?",
            (guild_id, int(user_id), int(role_id)),
        )
        conn.commit()
        return cur.rowcount > 0


def get_user_donate_total(guild_id: int, user_id: int) -> Tuple[int, int]:
    if not user_id:
        return 0, 0
    with get_db() as conn:
        r = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt FROM server_fund_donations WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ).fetchone()
    return (int(r["total"] or 0), int(r["cnt"] or 0)) if r else (0, 0)


def get_fund_stats(guild_id: int, top_limit: int = 10, recent_limit: int = 15) -> Dict[str, Any]:
    init_fund_db()
    with get_db() as conn:
        r_don = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt FROM server_fund_donations WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
        r_exp = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM server_fund_expenses WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
        top_rows = conn.execute(
            """
            SELECT user_id, MAX(donor_name) AS donor_name, SUM(amount) AS user_total, COUNT(*) AS times
            FROM server_fund_donations
            WHERE guild_id = ?
            GROUP BY CASE WHEN user_id > 0 THEN CAST(user_id AS TEXT) ELSE LOWER(donor_name) END
            ORDER BY user_total DESC
            LIMIT ?
            """,
            (guild_id, top_limit),
        ).fetchall()
        recent_rows = conn.execute(
            "SELECT * FROM server_fund_donations WHERE guild_id = ? ORDER BY id DESC LIMIT ?",
            (guild_id, recent_limit),
        ).fetchall()

    total_don = int(r_don["total"] or 0) if r_don else 0
    don_cnt = int(r_don["cnt"] or 0) if r_don else 0
    total_exp = int(r_exp["total"] or 0) if r_exp else 0
    return {
        "total_donated": total_don,
        "donation_count": don_cnt,
        "total_spent": total_exp,
        "current_balance": total_don - total_exp,
        "top_donors": [dict(r) for r in top_rows],
        "recent_donations": [dict(r) for r in recent_rows],
    }


def delete_donation_record(guild_id: int, donation_id: int) -> bool:
    with get_db() as conn:
        cur = conn.execute(
            "DELETE FROM server_fund_donations WHERE guild_id = ? AND id = ?",
            (guild_id, donation_id),
        )
        conn.commit()
        return cur.rowcount > 0


# =============================================================================
# IV. GIAO DIỆN EMBED LOWKEY (PANEL TÍCH LŨY + LOG THÔNG BÁO + QR 10 PHÚT)
# =============================================================================
def build_fund_board_embed(guild: Optional[discord.Guild]) -> discord.Embed:
    gid = guild.id if guild else 0
    settings = get_fund_settings(gid)
    stats = get_fund_stats(gid, top_limit=5, recent_limit=5)
    ui_cfg = load_donate_ui_config()

    re_fn = lambda s: _resolve_emojis(guild, str(s or ""))
    t_emj = re_fn(ui_cfg.get("title_emoji", "")).strip()
    t_txt = re_fn(ui_cfg.get("title") or settings.get("fund_name") or "Donate").strip()
    title = f"{t_emj} {t_txt}".strip()[:256]

    curr_bal = stats["current_balance"]
    goal_amt = int(settings.get("goal_amount") or 0)
    donate_role_id = int(settings.get("donate_role_id") or 0)
    min_role = int(settings.get("min_role_amount") or 0)

    lines: List[str] = []
    custom_desc = re_fn(ui_cfg.get("description", "")).strip()
    if custom_desc:
        lines.append(custom_desc)

    total_line = f"Tổng tích lũy: **`{format_vnd(curr_bal)}`** · `{stats['donation_count']}` lượt"
    if goal_amt > 0:
        total_line += f"\n{render_progress_bar(curr_bal, goal_amt)} (`{format_vnd(goal_amt)}`)"
    lines.append(total_line)

    if donate_role_id > 0:
        dur_d = int(settings.get("role_duration_days") if settings.get("role_duration_days") is not None else 30)
        dur_tag = f" · `{dur_d} ngày`" if dur_d > 0 else " · `Vĩnh viễn`"
        role_hint = f"Role: <@&{donate_role_id}>" + (f" (từ `{format_vnd(min_role)}`)" if min_role > 0 else "") + dur_tag
        lines.append(role_hint)

    tiers = get_donate_role_tiers(gid)
    if tiers:
        tier_lines = []
        for t in tiers[:6]:
            td = int(t.get("duration_days") or 0)
            td_txt = f"`{td} ngày`" if td > 0 else "`Vĩnh viễn`"
            tm = int(t.get("min_amount") or 0)
            m_txt = f"từ `{format_vnd(tm)}`" if tm > 0 else "mọi mức"
            tier_lines.append(f"· <@&{t['role_id']}> ({m_txt} · {td_txt})")
        lines.append("\n".join(tier_lines))

    top_lines: List[str] = []
    for idx, d in enumerate(stats["top_donors"], 1):
        uid = int(d.get("user_id") or 0)
        who = f"<@{uid}>" if uid > 0 else f"`{d.get('donor_name')}`"
        top_lines.append(f"`{idx}.` {who} — `{format_vnd(d.get('user_total', 0))}`")

    embed = discord.Embed(
        title=title,
        description="\n".join(lines),
        color=_hex_color(ui_cfg.get("color", "#1E1F22"), COLOR_LOWKEY),
    )
    if top_lines:
        embed.add_field(name="Top Donate", value="\n".join(top_lines), inline=False)

    banner = (ui_cfg.get("banner_url") or "").strip()
    if banner.startswith("http"):
        embed.set_image(url=banner)
    footer = (ui_cfg.get("footer") or "").strip()
    if footer:
        embed.set_footer(text=footer[:2048])
    return embed


def build_donation_log_embed(
    guild: discord.Guild,
    donor_user: Optional[discord.abc.User],
    donor_name: str,
    amount: int,
    user_total: int,
    new_balance: int,
    role_granted: Optional[discord.Role] = None,
    granted_roles_info: Optional[List[Dict[str, Any]]] = None,
    note: str = "",
) -> discord.Embed:
    ui_cfg = load_donate_ui_config()
    re_fn = lambda s: _resolve_emojis(guild, str(s or ""))
    l_emj = re_fn(ui_cfg.get("log_emoji", "")).strip()
    l_title = re_fn(ui_cfg.get("log_title") or "Donate mới").strip()

    who = donor_user.mention if donor_user else f"**{donor_name}**"
    lines = [
        f"{who} · **`+{format_vnd(amount)}`**",
        f"Tích lũy: `{format_vnd(user_total)}` · Tổng quỹ: `{format_vnd(new_balance)}`",
    ]
    if granted_roles_info:
        for gr in granted_roles_info:
            r_obj = gr.get("role")
            exp = float(gr.get("expires_at") or 0)
            dur = int(gr.get("duration_days") or 0)
            if r_obj:
                if exp > 0:
                    lines.append(f"Role: {r_obj.mention} · Hạn `{dur} ngày` (hết <t:{int(exp)}:R>)")
                else:
                    lines.append(f"Role: {r_obj.mention} · `Vĩnh viễn`")
    elif role_granted:
        lines.append(f"Role: {role_granted.mention}")
    if note:
        lines.append(f"> {note[:140]}")

    embed = discord.Embed(
        title=f"{l_emj} {l_title}".strip()[:256],
        description="\n".join(lines),
        color=_hex_color(ui_cfg.get("log_color", "#23A559"), COLOR_SUCCESS),
    )
    if donor_user and getattr(donor_user, "display_avatar", None):
        embed.set_thumbnail(url=donor_user.display_avatar.url)
    return embed


# =============================================================================
# V. VIEW & MODAL TƯƠNG TÁC (PERSISTENT 24/7)
# =============================================================================
class DonateAmountModal(ui.Modal, title="Nhập số tiền Donate"):
    amount_input = ui.TextInput(
        label="Số tiền (VD: 20k, 50k, 100k)",
        placeholder="50k",
        required=True,
        max_length=16,
    )
    note_input = ui.TextInput(
        label="Lời nhắn (tùy chọn)",
        placeholder="Ủng hộ server...",
        required=False,
        max_length=40,
    )

    def __init__(self, cog: "ServerFund", guild: discord.Guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction: discord.Interaction):
        try:
            amt = parse_smart_amount(self.amount_input.value)
            if amt < 1000:
                return await interaction.response.send_message("Tối thiểu `1.000đ`.", ephemeral=True)
        except Exception:
            return await interaction.response.send_message("Số tiền không hợp lệ (VD: `20k`, `50k`).", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await self.cog.send_ephemeral_donate_qr(interaction, self.guild, amount=amt, user_message=self.note_input.value.strip())


class DonateQrActionView(ui.View):
    """Nút phụ nhỏ dưới QR 10p để nhập số tiền cố định nếu muốn."""
    def __init__(self, cog: "ServerFund", guild: discord.Guild):
        super().__init__(timeout=600)
        self.cog = cog
        self.guild = guild

    @ui.button(label="Chọn số tiền", style=discord.ButtonStyle.secondary)
    async def set_amt_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(DonateAmountModal(self.cog, self.guild))


class DonatePanelMenu(ui.Select):
    """Menu dropdown gắn ngay trên Panel Tích Lũy Donate (Persistent)."""
    def __init__(self, guild: Optional[discord.Guild] = None):
        ui_cfg = load_donate_ui_config()
        opts = [
            discord.SelectOption(
                label=(ui_cfg.get("menu_top_label") or "Top Donate")[:100],
                value="top",
                emoji=_parse_emoji(ui_cfg.get("menu_top_emoji", ""), guild),
            ),
            discord.SelectOption(
                label=(ui_cfg.get("menu_history_label") or "Lịch sử gần đây")[:100],
                value="history",
                emoji=_parse_emoji(ui_cfg.get("menu_history_emoji", ""), guild),
            ),
            discord.SelectOption(
                label=(ui_cfg.get("menu_me_label") or "Tích lũy của tôi")[:100],
                value="me",
                emoji=_parse_emoji(ui_cfg.get("menu_me_emoji", ""), guild),
            ),
        ]
        super().__init__(
            custom_id="donate:menu",
            placeholder=(ui_cfg.get("menu_placeholder") or "Xem tích lũy & danh sách donate...")[:150],
            min_values=1,
            max_values=1,
            options=opts,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            return
        choice = self.values[0]
        ui_cfg = load_donate_ui_config()
        col = _hex_color(ui_cfg.get("color", "#1E1F22"), COLOR_LOWKEY)

        if choice == "top":
            stats = get_fund_stats(guild.id, top_limit=15)
            lines = []
            for idx, d in enumerate(stats["top_donors"], 1):
                uid = int(d.get("user_id") or 0)
                who = f"<@{uid}>" if uid > 0 else f"`{d.get('donor_name')}`"
                lines.append(f"`{idx}.` {who} — **`{format_vnd(d.get('user_total', 0))}`** ({d.get('times', 1)} lần)")
            emb = discord.Embed(
                title=f"Top Donate · {format_vnd(stats['current_balance'])}",
                description="\n".join(lines) if lines else "Chưa có lượt donate nào.",
                color=col,
            )
            return await interaction.response.send_message(embed=emb, ephemeral=True)

        if choice == "history":
            stats = get_fund_stats(guild.id, recent_limit=15)
            lines = []
            for r in stats["recent_donations"]:
                uid = int(r.get("user_id") or 0)
                who = f"<@{uid}>" if uid > 0 else f"`{r.get('donor_name')}`"
                lines.append(f"· **`+{format_vnd(r.get('amount', 0))}`** · {who} · `{r.get('created_at', '')}`")
            emb = discord.Embed(
                title="Lịch sử Donate",
                description="\n".join(lines) if lines else "Chưa có giao dịch.",
                color=col,
            )
            return await interaction.response.send_message(embed=emb, ephemeral=True)

        # choice == "me"
        u_total, u_cnt = get_user_donate_total(guild.id, interaction.user.id)
        settings = get_fund_settings(guild.id)
        role_id = int(settings.get("donate_role_id") or 0)
        min_amt = int(settings.get("min_role_amount") or 0)
        lines = [f"{interaction.user.mention} · **`{format_vnd(u_total)}`** ({u_cnt} lần)"]
        active_roles = get_active_donate_roles(guild.id, interaction.user.id)
        if active_roles:
            for ar in active_roles:
                exp = float(ar.get("expires_at") or 0)
                exp_txt = f"hết hạn <t:{int(exp)}:R> (`{ar['expires_str']}`)" if exp > 0 else "`Vĩnh viễn`"
                lines.append(f"Role: <@&{ar['role_id']}> — {exp_txt}")
        elif role_id:
            has_r = any(r.id == role_id for r in getattr(interaction.user, "roles", []))
            if has_r:
                lines.append(f"Role: <@&{role_id}> (Đã nhận)")
            elif min_amt > u_total:
                lines.append(f"Role: <@&{role_id}> (Còn thiếu `{format_vnd(min_amt - u_total)}`)")
            else:
                lines.append(f"Role: <@&{role_id}>")
        emb = discord.Embed(title="Tích lũy của tôi", description="\n".join(lines), color=col)
        await interaction.response.send_message(embed=emb, ephemeral=True)


class DonatePanelView(ui.View):
    """Panel Donate Lowkey (Persistent): 1 Dropdown Menu + 1 Nút bấm hiện QR hạn 10 phút."""
    def __init__(self, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        self.add_item(DonatePanelMenu(guild))
        ui_cfg = load_donate_ui_config()
        style_map = {
            "primary": discord.ButtonStyle.primary,
            "secondary": discord.ButtonStyle.secondary,
            "success": discord.ButtonStyle.success,
            "danger": discord.ButtonStyle.danger,
        }
        self.donate_qr_btn.label = (ui_cfg.get("btn_label") or "Donate")[:80]
        self.donate_qr_btn.style = style_map.get(str(ui_cfg.get("btn_style") or "secondary").lower(), discord.ButtonStyle.secondary)
        self.donate_qr_btn.emoji = _parse_emoji(ui_cfg.get("btn_emoji", ""), guild)

    @ui.button(label="Donate", style=discord.ButtonStyle.secondary, custom_id="donate:open_qr", row=1)
    async def donate_qr_btn(self, interaction: discord.Interaction, button: ui.Button):
        cog: Optional[ServerFund] = interaction.client.get_cog("ServerFund")
        if not cog or not interaction.guild:
            return await interaction.response.send_message("Module Donate chưa sẵn sàng.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await cog.send_ephemeral_donate_qr(interaction, interaction.guild, amount=0, user_message="")


# =============================================================================
# VI. COG CHÍNH: SERVER FUND / DONATE ACCUMULATION
# =============================================================================
class ServerFund(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._active_qr_msgs: Dict[str, discord.WebhookMessage] = {}
        init_fund_db()

    async def cog_load(self):
        self.bot.add_view(DonatePanelView(None))
        if not self.auto_revoke_expired_donate_roles.is_running():
            self.auto_revoke_expired_donate_roles.start()

    def cog_unload(self):
        if self.auto_revoke_expired_donate_roles.is_running():
            self.auto_revoke_expired_donate_roles.cancel()

    @tasks.loop(minutes=10)
    async def auto_revoke_expired_donate_roles(self):
        """Tự động thu hồi các Role Donate có thời hạn (30 ngày+) khi hết hạn."""
        await self.bot.wait_until_ready()
        now = time.time()
        try:
            with get_db() as conn:
                expired_rows = conn.execute(
                    "SELECT * FROM server_fund_active_roles WHERE expires_at > 0 AND expires_at <= ?",
                    (now,),
                ).fetchall()
            for r in expired_rows:
                gid = int(r["guild_id"])
                uid = int(r["user_id"])
                rid = int(r["role_id"])
                guild = self.bot.get_guild(gid)
                if guild:
                    await self.revoke_timed_donate_role(guild, uid, rid, reason="Hết thời hạn Role Donate")
                else:
                    delete_active_donate_role_record(gid, uid, rid)
        except Exception as e:
            print(f"⚠️ [DONATE ROLE EXPIRE] Lỗi vòng lặp thu hồi role: {e}")

    async def grant_timed_donate_role(
        self,
        guild: discord.Guild,
        member: discord.Member,
        role_id: int,
        duration_days: int = 30,
        stack_mode: str = "extend",
        source_note: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Cấp 1 Role Donate kèm thời hạn cụ thể (duration_days=0 là vĩnh viễn) và ghi nhận SQLite."""
        role = guild.get_role(int(role_id))
        if not role:
            return None
        if role not in member.roles:
            try:
                await member.add_roles(role, reason=source_note or f"Donate Role ({duration_days}d)")
            except Exception as e:
                print(f"⚠️ [DONATE] Không cấp được Role {role.name}: {e}")
                return None
        rec = upsert_active_donate_role_record(
            guild_id=guild.id,
            user_id=member.id,
            role_id=role.id,
            duration_days=duration_days,
            stack_mode=stack_mode,
            source_note=source_note,
        )
        return {"role": role, **rec}

    async def revoke_timed_donate_role(
        self,
        guild: discord.Guild,
        user_id: int,
        role_id: int,
        reason: str = "Hết thời hạn Role Donate",
    ) -> bool:
        """Thu hồi Role Donate khi hết hạn (hoặc thu hồi thủ công trên Web) & báo log kênh."""
        delete_active_donate_role_record(guild.id, user_id, role_id)
        role = guild.get_role(int(role_id))
        member = guild.get_member(int(user_id))
        if not member:
            try:
                member = await guild.fetch_member(int(user_id))
            except Exception:
                member = None

        removed = False
        if member and role and role in member.roles:
            try:
                await member.remove_roles(role, reason=reason)
                removed = True
            except Exception as e:
                print(f"⚠️ [DONATE] Không gỡ được Role {role.name} của {user_id}: {e}")

        # Gửi thông báo gọn về kênh log Donate nếu có
        settings = get_fund_settings(guild.id)
        log_ch_id = int(settings.get("channel_id") or 0)
        if log_ch_id and role:
            log_ch = guild.get_channel(log_ch_id)
            if log_ch:
                try:
                    emb = discord.Embed(
                        title="⏳ Role Donate đã hết hạn",
                        description=f"<@{user_id}> · Đã thu hồi {role.mention}\nLý do: `{reason}`",
                        color=COLOR_LOWKEY,
                        timestamp=datetime.now(VN_TZ),
                    )
                    await log_ch.send(embed=emb)
                except Exception:
                    pass
        if removed and member and role:
            try:
                await member.send(
                    embed=discord.Embed(
                        title=f"⏳ Role Donate tại {guild.name} đã hết hạn",
                        description=f"Role **{role.name}** của bạn đã hết thời hạn và được hệ thống thu hồi tự động. Cảm ơn bạn đã ủng hộ server!",
                        color=COLOR_LOWKEY,
                    )
                )
            except Exception:
                pass
        return removed

    async def create_donation_qr_embed(
        self,
        guild: discord.Guild,
        user: discord.abc.User,
        amount: int = 0,
        user_message: str = "",
    ) -> Tuple[discord.Embed, Optional[discord.File], str, int]:
        """Tạo mã VietQR Donate cá nhân hóa (mặc định hạn 10 phút) và lưu vào pending_payments."""
        settings = get_fund_settings(guild.id)
        ui_cfg = load_donate_ui_config()
        bank_code = settings.get("bank_code") or ENV_BANK_CODE
        account_no = settings.get("account_no") or ENV_ACCOUNT_NO
        account_name = settings.get("account_name") or ENV_ACCOUNT_NAME
        memo_prefix = re.sub(r"[^A-Z0-9]", "", str(settings.get("memo_prefix") or "DONATE").upper())[:10] or "DONATE"
        qr_minutes = max(1, min(60, int(settings.get("qr_minutes") or 10)))

        code = f"{memo_prefix}{random.randint(10000, 99999)}"
        safe_msg = re.sub(r"[^a-zA-Z0-9 ]", "", user_message).strip()[:20]
        memo_content = f"{code} {safe_msg}".strip() if safe_msg else code

        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        expires_ts = int(time.time() + qr_minutes * 60)
        note_str = f"[FUND] {user.id} | {user_message}".strip()

        with get_db() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO pending_payments
                (code, guild_id, channel_id, user_id, amount, note, created_at, status, expires_at, message_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, 0)
                """,
                (code, guild.id, int(settings.get("channel_id") or 0), user.id, amount, note_str, now_str, float(expires_ts)),
            )
            conn.commit()

        img_bytes, fallback_url = await fetch_qr_bytes(bank_code, account_no, account_name, amount, memo_content)
        title_tpl = _resolve_emojis(guild, ui_cfg.get("qr_title") or "VietQR Donate · {minutes}p")
        title = title_tpl.replace("{minutes}", str(qr_minutes))[:256]

        lines = [f"`{bank_code}` · `{account_no}` · `{account_name}`"]
        if amount > 0:
            lines.append(f"**`{format_vnd(amount)}`**")
        lines.append(f"```{memo_content}```")
        lines.append(f"Hết hạn <t:{expires_ts}:R>")

        embed = discord.Embed(
            title=title,
            description="\n".join(lines),
            color=_hex_color(ui_cfg.get("color", "#1E1F22"), COLOR_LOWKEY),
        )
        embed.set_footer(text=f"{code} · {qr_minutes}p")

        file_obj = None
        if img_bytes:
            file_obj = discord.File(io.BytesIO(img_bytes), filename="vietqr_donate.png")
            embed.set_image(url="attachment://vietqr_donate.png")
        else:
            embed.set_image(url=fallback_url)

        return embed, file_obj, code, qr_minutes

    async def _expire_ephemeral_qr(self, msg: Optional[discord.WebhookMessage], code: str, delay_seconds: int) -> None:
        await asyncio.sleep(delay_seconds)
        self._active_qr_msgs.pop(code, None)
        try:
            with get_db() as conn:
                row = conn.execute(
                    "SELECT status FROM pending_payments WHERE code = ? ORDER BY id DESC LIMIT 1",
                    (code,),
                ).fetchone()
                if not row or row["status"] != "pending":
                    return
                conn.execute("UPDATE pending_payments SET status = 'expired' WHERE code = ?", (code,))
                conn.commit()
            if msg:
                emb = discord.Embed(
                    title=f"Hết hạn · {code}",
                    description="QR đã hết hạn. Bấm lại nút Donate để tạo mã mới.",
                    color=COLOR_DANGER,
                )
                await msg.edit(embed=emb, attachments=[], view=None)
        except Exception:
            pass

    async def send_ephemeral_donate_qr(
        self,
        interaction: discord.Interaction,
        guild: discord.Guild,
        amount: int = 0,
        user_message: str = "",
    ) -> None:
        embed, file_obj, code, qr_minutes = await self.create_donation_qr_embed(
            guild, interaction.user, amount=amount, user_message=user_message
        )
        view = DonateQrActionView(self, guild)
        if file_obj:
            msg = await interaction.followup.send(embed=embed, file=file_obj, view=view, ephemeral=True, wait=True)
        else:
            msg = await interaction.followup.send(embed=embed, view=view, ephemeral=True, wait=True)
        if msg:
            self._active_qr_msgs[code] = msg
        asyncio.create_task(self._expire_ephemeral_qr(msg, code, qr_minutes * 60))

    async def _grant_donate_roles(
        self,
        guild: discord.Guild,
        member: Optional[discord.Member],
        tx_amount: int,
        user_total: int,
    ) -> List[Dict[str, Any]]:
        """Cấp Role Donate chính (có thời hạn) + các gói Role Donate đa mốc trong server_fund_role_tiers."""
        if not member:
            return []
        settings = get_fund_settings(guild.id)
        granted: List[Dict[str, Any]] = []
        seen_rids = set()

        # 1. Các gói Role Donate đa mốc (ưu tiên gói có min_amount cao hơn khớp trước cho cùng 1 role)
        tiers = sorted(get_donate_role_tiers(guild.id), key=lambda x: int(x.get("min_amount") or 0), reverse=True)
        for t in tiers:
            rid = int(t.get("role_id") or 0)
            if not rid or rid in seen_rids:
                continue
            min_amt = int(t.get("min_amount") or 0)
            match_by = str(t.get("match_by") or "single").lower()
            check_val = user_total if match_by == "total" else tx_amount
            if check_val >= min_amt:
                dur_days = int(t.get("duration_days") if t.get("duration_days") is not None else 30)
                s_mode = str(t.get("stack_mode") or "extend").lower()
                res = await self.grant_timed_donate_role(
                    guild,
                    member,
                    role_id=rid,
                    duration_days=dur_days,
                    stack_mode=s_mode,
                    source_note=f"Gói Donate ({format_vnd(tx_amount)} / tổng {format_vnd(user_total)})",
                )
                if res:
                    granted.append(res)
                    seen_rids.add(rid)

        # 2. Role Donate mặc định trong server_fund_settings
        primary_rid = int(settings.get("donate_role_id") or 0)
        primary_min = int(settings.get("min_role_amount") or 0)
        if primary_rid and primary_rid not in seen_rids and user_total >= primary_min:
            dur_days = int(settings.get("role_duration_days") if settings.get("role_duration_days") is not None else 30)
            s_mode = str(settings.get("role_stack_mode") or "extend").lower()
            res = await self.grant_timed_donate_role(
                guild,
                member,
                role_id=primary_rid,
                duration_days=dur_days,
                stack_mode=s_mode,
                source_note=f"Donate tích lũy {format_vnd(user_total)}",
            )
            if res:
                granted.append(res)
                seen_rids.add(primary_rid)

        return granted

    async def update_live_board(self, guild_id: int) -> bool:
        settings = get_fund_settings(guild_id)
        b_ch_id = int(settings.get("board_channel_id") or 0)
        b_msg_id = int(settings.get("board_message_id") or 0)
        if not b_ch_id or not b_msg_id:
            return False
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return False
        ch = guild.get_channel(b_ch_id)
        if not ch:
            try:
                ch = await guild.fetch_channel(b_ch_id)
            except Exception:
                return False
        try:
            msg = await ch.fetch_message(b_msg_id)
            if msg:
                await msg.edit(embed=build_fund_board_embed(guild), view=DonatePanelView(guild))
                return True
        except Exception as e:
            print(f"⚠️ [DONATE] Lỗi cập nhật Panel Live: {e}")
        return False

    async def send_or_update_panel(self, guild: discord.Guild, channel: discord.abc.Messageable, force_new: bool = False) -> discord.Message:
        embed = build_fund_board_embed(guild)
        view = DonatePanelView(guild)
        settings = get_fund_settings(guild.id)

        if not force_new and int(settings.get("board_channel_id") or 0) == channel.id and int(settings.get("board_message_id") or 0):
            try:
                old_msg = await channel.fetch_message(int(settings["board_message_id"]))
                await old_msg.edit(embed=embed, view=view)
                return old_msg
            except Exception:
                pass

        msg = await channel.send(embed=embed, view=view)
        update_fund_settings(guild.id, board_channel_id=channel.id, board_message_id=msg.id)
        return msg

    async def record_donation_and_notify(
        self,
        guild: discord.Guild,
        user_id: int,
        donor_name: str,
        amount: int,
        content: str,
        tx_code: str,
        user_note: str = "",
    ) -> Dict[str, Any]:
        """Ghi nhận donation → Cấp Role Donate → Bắn log kênh → Cập nhật Panel Live."""
        now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m")
        member = guild.get_member(user_id) if user_id else None
        if not member and user_id:
            try:
                member = await guild.fetch_member(user_id)
            except Exception:
                member = None

        final_name = member.display_name if member else (donor_name or "Ẩn danh")
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO server_fund_donations (guild_id, user_id, donor_name, amount, content, tx_code, created_at, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (guild.id, int(user_id or 0), final_name, int(amount), content[:250], tx_code[:40], now_str, time.time()),
            )
            conn.commit()

        user_total, _ = get_user_donate_total(guild.id, user_id)
        if user_total == 0:
            user_total = amount
        stats = get_fund_stats(guild.id)
        granted_roles_info = await self._grant_donate_roles(guild, member, tx_amount=amount, user_total=user_total)
        role_granted = granted_roles_info[0]["role"] if granted_roles_info else None

        settings = get_fund_settings(guild.id)
        log_ch_id = int(settings.get("channel_id") or 0)
        log_ch = guild.get_channel(log_ch_id) if log_ch_id else None
        if not log_ch and log_ch_id:
            try:
                log_ch = await guild.fetch_channel(log_ch_id)
            except Exception:
                log_ch = None

        if log_ch:
            embed = build_donation_log_embed(
                guild=guild,
                donor_user=member,
                donor_name=final_name,
                amount=amount,
                user_total=user_total,
                new_balance=stats["current_balance"],
                role_granted=role_granted,
                granted_roles_info=granted_roles_info,
                note=user_note,
            )
            try:
                await log_ch.send(content=member.mention if member else None, embed=embed)
            except Exception as e:
                print(f"⚠️ [DONATE] Không gửi được log kênh: {e}")

        await self.update_live_board(guild.id)
        return {
            "user_total": user_total,
            "new_balance": stats["current_balance"],
            "role_granted": ", ".join(gr["role"].name for gr in granted_roles_info if gr.get("role")),
        }

    async def process_incoming_bank_tx(self, amt: int, desc: str, tx: dict) -> bool:
        """Nhận giao dịch SePay: khớp mã DONATE/QUY/<prefix> → cộng tích lũy, log kênh, cấp role, update panel."""
        if amt <= 0:
            return False

        desc_upper = (desc or "").upper().strip()
        matched_guild_id: Optional[int] = None
        matched_user_id: int = 0
        matched_code: str = ""
        user_note: str = ""

        # Thu thập tất cả memo_prefix đã cài ở các server
        prefixes = {"DONATE", "QUY"}
        with get_db() as conn:
            for r in conn.execute("SELECT memo_prefix FROM server_fund_settings").fetchall():
                p = re.sub(r"[^A-Z0-9]", "", str(r["memo_prefix"] or "").upper())
                if p:
                    prefixes.add(p)

            pref_pat = "|".join(sorted(prefixes, key=len, reverse=True))
            m_codes = re.findall(rf"((?:{pref_pat})\s*\d+)", desc_upper)
            candidate_codes = [re.sub(r"\s+", "", c) for c in m_codes]
            for n in re.findall(r"\b(\d{4,6})\b", desc_upper):
                for p in prefixes:
                    candidate_codes.append(f"{p}{n}")

            for c in candidate_codes:
                row = conn.execute(
                    "SELECT * FROM pending_payments WHERE code = ? AND note LIKE '%[FUND]%' ORDER BY id DESC LIMIT 1",
                    (c,),
                ).fetchone()
                if row:
                    matched_guild_id = int(row["guild_id"])
                    matched_user_id = int(row["user_id"] or 0)
                    matched_code = row["code"]
                    raw_note = row["note"] or ""
                    if "|" in raw_note:
                        user_note = raw_note.split("|", 1)[1].strip()
                    conn.execute("UPDATE pending_payments SET status = 'paid' WHERE code = ?", (c,))
                    conn.commit()
                    break

        # Fallback theo từ khóa donate (nếu không phải mã TICKET/HD của Store)
        if not matched_guild_id:
            is_store_order = bool(re.search(r"(TICKET\s*\d+|HD\s*\d+)", desc_upper))
            has_kw = any(kw in desc_upper for kw in ("DONATE", "QUY", "UNG HO", "DONG GOP"))
            if has_kw and not is_store_order:
                with get_db() as conn:
                    rows = conn.execute(
                        "SELECT guild_id FROM server_fund_settings WHERE channel_id > 0 OR board_channel_id > 0"
                    ).fetchall()
                if len(rows) == 1:
                    matched_guild_id = int(rows[0]["guild_id"])
                elif len(self.bot.guilds) == 1:
                    matched_guild_id = self.bot.guilds[0].id
                m_uid = re.search(r"\b(\d{17,20})\b", desc or "")
                if m_uid:
                    matched_user_id = int(m_uid.group(1))

        if not matched_guild_id:
            return False

        guild = self.bot.get_guild(matched_guild_id)
        if not guild:
            return False

        fallback_name = "Ẩn danh"
        clean_words = [w for w in (desc or "").split() if not any(w.upper().startswith(p) for p in prefixes) and not w.isdigit()]
        if clean_words:
            fallback_name = " ".join(clean_words[:4])

        await self.record_donation_and_notify(
            guild=guild,
            user_id=matched_user_id,
            donor_name=fallback_name,
            amount=amt,
            content=desc,
            tx_code=matched_code or "SEPAY_DONATE",
            user_note=user_note,
        )
        if matched_code and matched_code in self._active_qr_msgs:
            qr_msg = self._active_qr_msgs.pop(matched_code, None)
            if qr_msg:
                try:
                    done_emb = discord.Embed(
                        title=f"Đã nhận +{format_vnd(amt)}",
                        description=f"Mã `{matched_code}` đã được cộng vào Panel Donate.",
                        color=COLOR_SUCCESS,
                    )
                    await qr_msg.edit(embed=done_emb, attachments=[], view=None)
                except Exception:
                    pass
        return True

    # =========================================================================
    # LỆNH DISCORD LOWKEY: .donate / .quy / .bangquy / .setquychannel
    # =========================================================================
    @commands.group(name="donate", aliases=["quy", "fund"], invoke_without_command=True)
    async def cmd_donate(self, ctx: commands.Context, amount_arg: Optional[str] = None, *, note: str = ""):
        """Hiển thị Panel Donate hoặc tạo nhanh QR Donate 10 phút (.donate [50k])."""
        if not ctx.guild:
            return
        if amount_arg:
            try:
                amt = parse_smart_amount(amount_arg)
                if amt < 1000:
                    return await ctx.reply("Tối thiểu `1.000đ`.")
            except Exception:
                return await ctx.reply("`.donate 50k [lời nhắn]`")
            emb, file_obj, _, _ = await self.create_donation_qr_embed(ctx.guild, ctx.author, amount=amt, user_message=note)
            if file_obj:
                return await ctx.reply(embed=emb, file=file_obj)
            return await ctx.reply(embed=emb)

        await ctx.send(embed=build_fund_board_embed(ctx.guild), view=DonatePanelView(ctx.guild))

    @cmd_donate.command(name="panel", aliases=["board", "bang"])
    async def cmd_donate_panel(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
        if not is_fund_manager(ctx.author):
            return await ctx.reply("Chỉ Admin / Owner.", delete_after=6)
        target = channel or ctx.channel
        msg = await self.send_or_update_panel(ctx.guild, target, force_new=True)
        await ctx.reply(f"Đã tạo Panel Donate tại {target.mention} ({msg.jump_url}).", delete_after=10)

    @cmd_donate.command(name="channel", aliases=["log", "kenh"])
    async def cmd_donate_channel(self, ctx: commands.Context, channel: discord.TextChannel):
        if not is_fund_manager(ctx.author):
            return await ctx.reply("Chỉ Admin / Owner.", delete_after=6)
        update_fund_settings(ctx.guild.id, channel_id=channel.id)
        await ctx.reply(f"Đã đặt kênh log Donate: {channel.mention}.")

    @cmd_donate.command(name="role")
    async def cmd_donate_role(self, ctx: commands.Context, role: discord.Role, min_amount: str = "0", duration_days: int = 30):
        """Cài Role Donate mặc định + mức tối thiểu + số ngày (0 = vĩnh viễn): .donate role @Role 50k 30"""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("Chỉ Admin / Owner.", delete_after=6)
        try:
            min_val = parse_smart_amount(min_amount) if min_amount != "0" else 0
        except Exception:
            min_val = 0
        dur = max(0, min(3650, int(duration_days if duration_days is not None else 30)))
        update_fund_settings(ctx.guild.id, donate_role_id=role.id, min_role_amount=min_val, role_duration_days=dur)
        await self.update_live_board(ctx.guild.id)
        dur_txt = f"`{dur} ngày`" if dur > 0 else "`Vĩnh viễn`"
        await ctx.reply(f"Role Donate: {role.mention} (từ `{format_vnd(min_val)}` · Thời hạn: {dur_txt}).")

    @cmd_donate.command(name="roles", aliases=["dsrole", "roledonate"])
    async def cmd_donate_roles_list(self, ctx: commands.Context):
        """Xem danh sách thành viên đang giữ Role Donate có thời hạn."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("Chỉ Admin / Owner.", delete_after=6)
        rows = get_active_donate_roles(ctx.guild.id)
        if not rows:
            return await ctx.reply("📭 Hiện chưa có thành viên nào giữ Role Donate có thời hạn.")
        lines = []
        for idx, r in enumerate(rows[:25], 1):
            exp = float(r.get("expires_at") or 0)
            exp_txt = f"<t:{int(exp)}:R> (`{r['expires_str']}`)" if exp > 0 else "`Vĩnh viễn`"
            lines.append(f"`{idx}.` <@{r['user_id']}> · <@&{r['role_id']}> — {exp_txt}")
        await ctx.reply(embed=discord.Embed(title=f"⏳ Role Donate đang hiệu lực ({len(rows)})", description="\n".join(lines), color=COLOR_LOWKEY))

    @cmd_donate.command(name="extend", aliases=["giahanrole", "caprole"])
    async def cmd_donate_extend(self, ctx: commands.Context, member: discord.Member, role: discord.Role, days: int = 30):
        """Cấp hoặc cộng thêm số ngày cho Role Donate: .donate extend @user @Role 30"""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("Chỉ Admin / Owner.", delete_after=6)
        dur = max(0, min(3650, int(days)))
        res = await self.grant_timed_donate_role(
            ctx.guild, member, role.id, duration_days=dur, stack_mode="extend", source_note=f"Cấp/gia hạn bởi {ctx.author.name}"
        )
        if not res:
            return await ctx.reply("❌ Không thể cấp Role này (kiểm tra thứ bậc Role của Bot).")
        exp = float(res.get("expires_at") or 0)
        exp_txt = f"<t:{int(exp)}:F> (<t:{int(exp)}:R>)" if exp > 0 else "`Vĩnh viễn`"
        await ctx.reply(f"✅ Đã cấp/gia hạn {role.mention} cho {member.mention} · Hạn: {exp_txt}.")

    @cmd_donate.command(name="add", aliases=["cong"])
    async def cmd_donate_add(self, ctx: commands.Context, amount_str: str, member: discord.Member, *, note: str = ""):
        if not is_fund_manager(ctx.author):
            return await ctx.reply("Chỉ Admin / Owner.", delete_after=6)
        try:
            amt = parse_smart_amount(amount_str)
            if amt <= 0:
                raise ValueError()
        except Exception:
            return await ctx.reply("`.donate add 50k @user [ghi chú]`")
        res = await self.record_donation_and_notify(
            guild=ctx.guild,
            user_id=member.id,
            donor_name=member.display_name,
            amount=amt,
            content=note or f"Manual by {ctx.author.name}",
            tx_code=f"MANUAL_{ctx.author.id}",
            user_note=note,
        )
        await ctx.reply(f"Đã cộng `+{format_vnd(amt)}` cho {member.mention} · Tổng: `{format_vnd(res['new_balance'])}`.")


@commands.command(name="setquychannel", aliases=["setfundchannel", "kenhquy"])
async def shortcut_setquychannel(ctx: commands.Context, channel: discord.TextChannel):
    cog: Optional[ServerFund] = ctx.bot.get_cog("ServerFund")
    if cog:
        return await cog.cmd_donate_channel(ctx, channel)


@commands.command(name="bangquy", aliases=["fundboard", "setupdonate"])
async def shortcut_bangquy(ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
    cog: Optional[ServerFund] = ctx.bot.get_cog("ServerFund")
    if cog:
        return await cog.cmd_donate_panel(ctx, channel)


async def setup(bot: commands.Bot):
    cog = ServerFund(bot)
    await bot.add_cog(cog)
    bot.add_command(shortcut_setquychannel)
    bot.add_command(shortcut_bangquy)
    print("📦 [EXTENSION] Đã tải Module: cogs.server_fund (Lowkey Donate 10p QR + Panel + Role)")
