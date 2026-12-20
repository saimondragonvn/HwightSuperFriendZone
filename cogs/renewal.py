# -*- coding: utf-8 -*-
"""
=============================================================================
COG: HỆ THỐNG NHẮC NHỞ GIA HẠN GÓI DỊCH VỤ (RENEWAL REMINDER SYSTEM)
- Đa Server & Đa Cơ Sở (scoped qua core.branch_service.resolve_scope_key)
- Mã gói chuẩn GH-YYYYMMDD-XXXX tự sinh & kiểm tra duy nhất trong SQLite
- Persistent Scheduler @tasks.loop(minutes=5) đọc trực tiếp từ SQLite (chống mất lịch khi restart)
- Chống gửi trùng (idempotent sent_milestones_json) & chống spam khi bot offline lâu (catch-up gộp mốc)
- Safe DM-Blocked Fallback: DM -> fallback_channel_id -> branch_links.renewal_channel_id ->
  store_settings.order_channel_id -> store_settings.ticket_log_channel_id -> log_only
- Luồng Khách hàng & Staff/Admin: /giahan-goi (cuatoi, them, danhsach, tim, giahan, huy, setkenh, testrun)
  & prefix .nhacgh / .sub
- Giao diện chuẩn 100% core.ui_theme (mkbot 08.11.26 Dark Seamless #2B2D31)
=============================================================================
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import sqlite3
import string
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from core.branch_service import (
    get_branch_info,
    get_linked_guild_ids,
    resolve_scope_key,
    update_branch_settings,
)
from core.db_migrations import run_migrations
from core.ui_theme import (
    COLOR_DARK,
    COLOR_DANGER,
    COLOR_SUCCESS,
    COLOR_WARNING,
    VN_TZ,
    build_mk_embed,
    fmt_callout,
    fmt_kv,
    fmt_vnd,
    ornamental_title,
    parse_duration_extended,
    parse_money_vnd,
    reply_err,
    reply_ok,
    reply_warn,
    resolve_ui_emoji,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_REMIND_CSV = "3,1,0"


def _resolve_db_path(bot: Any, explicit_path: Optional[str] = None) -> str:
    if explicit_path:
        return explicit_path
    helpers = getattr(bot, "mk_helpers", None) or {}
    if helpers.get("DB_PATH"):
        return str(helpers["DB_PATH"])
    if os.getenv("DB_PATH"):
        return str(os.getenv("DB_PATH"))
    railway_vol = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
    if railway_vol:
        return os.path.join(railway_vol, "bot_data.db")
    if os.path.isdir("/data"):
        return "/data/bot_data.db"
    return os.path.join(BASE_DIR, "bot_data.db")


def _get_perm_level(bot: Any, member: Any) -> int:
    """Resolve member permission level via bot.mk_helpers with clean standalone fallback."""
    if member is None:
        return 0
    helpers = getattr(bot, "mk_helpers", None) or {}
    owner_ids = set(helpers.get("DASHBOARD_OWNER_IDS") or set())
    try:
        env_owner = int(os.getenv("BOT_OWNER_ID", "0") or "0")
        env_co = int(os.getenv("CO_OWNER_ID", "0") or "0")
        if env_owner:
            owner_ids.add(env_owner)
        if env_co:
            owner_ids.add(env_co)
    except Exception:
        pass
    if getattr(member, "id", 0) in owner_ids:
        return 5

    fn = helpers.get("get_user_perm_level")
    if callable(fn) and isinstance(member, discord.Member):
        try:
            return int(fn(member))
        except Exception:
            pass

    guild = getattr(member, "guild", None)
    if guild is not None and getattr(member, "id", 0) == getattr(guild, "owner_id", -1):
        return 4
    perms = getattr(member, "guild_permissions", None)
    if perms is not None:
        if getattr(perms, "administrator", False) or getattr(perms, "manage_guild", False):
            return 3
        if (
            getattr(perms, "manage_messages", False)
            or getattr(perms, "manage_channels", False)
            or getattr(perms, "kick_members", False)
        ):
            return 2

    if guild is not None:
        get_settings = helpers.get("get_guild_settings")
        if callable(get_settings):
            try:
                st = get_settings(guild.id) or {}
                rids = {r.id for r in getattr(member, "roles", [])}
                if st.get("admin_role_id") and int(st["admin_role_id"]) in rids:
                    return 3
                if st.get("staff_role_id") and int(st["staff_role_id"]) in rids:
                    return 2
            except Exception:
                pass
        for r in getattr(member, "roles", []):
            rname = str(getattr(r, "name", "") or "").lower()
            if any(k in rname for k in ("admin", "qtv", "quản lý", "quan ly")):
                return 3
            if any(k in rname for k in ("staff", "mod", "nhân viên", "nhan vien")):
                return 2
    return 0


def _is_staff(bot: Any, member: Any) -> bool:
    return _get_perm_level(bot, member) >= 2


def _is_admin(bot: Any, member: Any) -> bool:
    return _get_perm_level(bot, member) >= 3


def _truncate(text: str, limit: int) -> str:
    s = str(text or "").strip()
    if len(s) <= limit:
        return s
    return s[: max(0, limit - 1)] + "…"


def parse_remind_days_csv(raw: Optional[str]) -> Tuple[List[int], str]:
    """
    Validate and normalize remind milestone CSV such as '3,1,0' or '7,3,1,0'.
    Returns (sorted_descending_days, normalized_csv).
    """
    s = str(raw or "").strip()
    if not s:
        return [3, 1, 0], DEFAULT_REMIND_CSV

    parts = [p.strip() for p in re.split(r"[,;\s]+", s) if p.strip()]
    if not parts:
        raise ValueError("Mốc nhắc không hợp lệ (VD: `3,1,0` hoặc `7,3,1,0`).")

    days_set = set()
    for p in parts:
        clean = p.lower().rstrip("d").strip()
        if not clean.isdigit():
            raise ValueError(f"Mốc nhắc `{p}` không hợp lệ (chỉ nhập số ngày, VD: `3,1,0` hoặc `7,3,1,0`).")
        val = int(clean)
        if val < 0 or val > 365:
            raise ValueError(f"Mốc nhắc `{val}` phải nằm trong khoảng `0..365` ngày.")
        days_set.add(val)

    days_sorted = sorted(days_set, reverse=True)
    if len(days_sorted) > 10:
        raise ValueError("Tối đa 10 mốc nhắc cho mỗi gói dịch vụ.")
    return days_sorted, ",".join(str(d) for d in days_sorted)


def _parse_sent_milestones(raw_json: Any) -> List[str]:
    if isinstance(raw_json, list):
        return [str(x) for x in raw_json if str(x).strip()]
    try:
        parsed = json.loads(str(raw_json or "[]"))
        if isinstance(parsed, list):
            return [str(x) for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


def _sub_status_badge(status: str, expires_at: int, now: Optional[int] = None) -> str:
    now_ts = int(now if now is not None else time.time())
    st = str(status or "active").lower()
    if st == "cancelled":
        return "🔴 Đã hủy"
    if st == "expired":
        return "⚫ Hết hạn"
    rem = int(expires_at or 0) - now_ts
    if rem <= 0:
        return "🚨 Quá hạn"
    if rem <= 3 * 86400:
        return "🟡 Sắp hết hạn"
    return "🟢 Đang hoạt động"


def build_renewal_cta_view(
    sub_code: str,
    *,
    order_url: str = "",
    invite_url: str = "",
) -> ui.View:
    """
    CTA View attached to customer renewal reminders.
    Button custom_id `renewal:request_renew:<sub_code>` is handled persistently via `on_interaction`.
    """
    view = ui.View(timeout=None)
    view.add_item(
        ui.Button(
            label="Yêu Cầu Gia Hạn Ngay",
            emoji="🔄",
            style=discord.ButtonStyle.success,
            custom_id=f"renewal:request_renew:{sub_code}",
        )
    )
    link_target = (order_url or "").strip() or (invite_url or "").strip()
    if link_target.startswith(("http://", "https://")):
        view.add_item(
            ui.Button(
                label="Mở Kênh Đặt Hàng",
                emoji="🎫",
                style=discord.ButtonStyle.link,
                url=link_target,
            )
        )
    return view


# =============================================================================
# MAIN COG
# =============================================================================
class RenewalCog(commands.Cog):
    """Hệ thống Nhắc Nhở Gia Hạn Gói Dịch Vụ bền bỉ qua SQLite & Đa Cơ Sở."""

    giahan_goi_group = app_commands.Group(
        name="giahan-goi",
        description="Quản lý & nhắc nhở gia hạn gói dịch vụ của khách hàng",
    )

    def __init__(self, bot: commands.Bot, db_path: Optional[str] = None):
        self.bot = bot
        self.db_path = _resolve_db_path(bot, db_path)
        self._check_lock = asyncio.Lock()
        try:
            run_migrations(self.db_path, BASE_DIR)
        except Exception as e:
            print(f"⚠️ [Renewal] Lỗi chạy migration DB: {e}")

    async def cog_load(self) -> None:
        if not self.renewal_scheduler_loop.is_running():
            self.renewal_scheduler_loop.start()

    async def cog_unload(self) -> None:
        if self.renewal_scheduler_loop.is_running():
            self.renewal_scheduler_loop.cancel()

    # -------------------------------------------------------------------------
    # DATABASE & SCOPE HELPERS
    # -------------------------------------------------------------------------
    @contextmanager
    def _connect(self):
        db_dir = os.path.dirname(os.path.abspath(self.db_path))
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=20.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _scope_for_guild(self, guild_id: int) -> str:
        return resolve_scope_key(self.db_path, int(guild_id), "renewals")

    def _scope_where_clause(self, guild_id: int, alias: str = "") -> Tuple[str, List[Any]]:
        """
        Build scope filter SQL for multi-branch renewal sharing vs per-guild isolation:
        - Linked with sync_renewals=1 -> shares group scope AND member guilds' legacy scopes
        - Unlinked / sync_renewals=0 -> strictly isolated to this guild
        """
        prefix = f"{alias}." if alias else ""
        scope = self._scope_for_guild(guild_id)
        if scope.startswith("group:"):
            linked_gids = get_linked_guild_ids(self.db_path, int(guild_id), "renewals")
            scopes = [scope] + [f"guild:{gid}" for gid in linked_gids]
            placeholders = ", ".join("?" for _ in scopes)
            return f"{prefix}scope_key IN ({placeholders})", scopes
        return f"({prefix}scope_key = ? OR ({prefix}guild_id = ? AND {prefix}scope_key LIKE 'group:%'))", [
            scope,
            int(guild_id),
        ]

    def generate_sub_code(self, conn: Optional[sqlite3.Connection] = None) -> str:
        """Generate unique GH-YYYYMMDD-XXXX subscription code verified against DB."""
        date_str = datetime.now(VN_TZ).strftime("%Y%m%d")
        alphabet = string.ascii_uppercase + string.digits

        def _pick(c: sqlite3.Connection) -> str:
            for _ in range(40):
                suffix = "".join(random.choices(alphabet, k=4))
                code = f"GH-{date_str}-{suffix}"
                exists = c.execute(
                    "SELECT 1 FROM renewal_subscriptions WHERE sub_code = ?",
                    (code,),
                ).fetchone()
                if not exists:
                    return code
            suffix = "".join(random.choices(alphabet, k=6))
            return f"GH-{date_str}-{suffix}"

        if conn is not None:
            return _pick(conn)
        with self._connect() as c:
            return _pick(c)

    def create_subscription_record(
        self,
        *,
        guild_id: int,
        user_id: int,
        package_name: str,
        duration_seconds: int,
        price: int = 0,
        remind_days_csv: str = DEFAULT_REMIND_CSV,
        fallback_channel_id: int = 0,
        note: str = "",
        created_by: int = 0,
    ) -> Dict[str, Any]:
        _, norm_csv = parse_remind_days_csv(remind_days_csv)
        now = int(time.time())
        cycle_days = max(1, (int(duration_seconds) + 86399) // 86400)
        expires_at = now + int(duration_seconds)
        scope_key = self._scope_for_guild(guild_id)

        with self._connect() as conn:
            code = self.generate_sub_code(conn)
            conn.execute(
                """
                INSERT INTO renewal_subscriptions (
                    sub_code, guild_id, scope_key, user_id, package_name, price,
                    cycle_days, start_at, expires_at, remind_days_csv,
                    sent_milestones_json, status, fallback_channel_id, note,
                    created_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'active', ?, ?, ?, ?)
                """,
                (
                    code,
                    int(guild_id),
                    scope_key,
                    int(user_id),
                    str(package_name or "").strip()[:200],
                    max(0, int(price or 0)),
                    cycle_days,
                    now,
                    expires_at,
                    norm_csv,
                    int(fallback_channel_id or 0),
                    str(note or "").strip()[:500],
                    int(created_by or 0),
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM renewal_subscriptions WHERE sub_code = ?", (code,)).fetchone()
            return dict(row)

    def get_subscription_in_scope(self, guild_id: int, sub_code: str) -> Optional[Dict[str, Any]]:
        where_sql, params = self._scope_where_clause(guild_id)
        code = str(sub_code or "").strip().upper()
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT * FROM renewal_subscriptions WHERE sub_code = ? AND {where_sql}",
                [code, *params],
            ).fetchone()
            return dict(row) if row else None

    def get_user_subscriptions(self, guild_id: int, user_id: int) -> List[Dict[str, Any]]:
        where_sql, params = self._scope_where_clause(guild_id)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM renewal_subscriptions
                WHERE user_id = ? AND {where_sql}
                ORDER BY
                    CASE status WHEN 'active' THEN 0 WHEN 'expired' THEN 1 ELSE 2 END,
                    expires_at ASC
                """,
                [int(user_id), *params],
            ).fetchall()
            return [dict(r) for r in rows]

    def list_subscriptions_filtered(self, guild_id: int, filter_key: str = "all") -> List[Dict[str, Any]]:
        where_sql, params = self._scope_where_clause(guild_id)
        now = int(time.time())
        fk = str(filter_key or "all").strip().lower()

        extra_sql = ""
        extra_params: List[Any] = []
        if fk == "3d":
            extra_sql = "AND status = 'active' AND expires_at <= ?"
            extra_params.append(now + 3 * 86400)
        elif fk == "7d":
            extra_sql = "AND status = 'active' AND expires_at <= ?"
            extra_params.append(now + 7 * 86400)
        elif fk == "expired":
            extra_sql = "AND (status = 'expired' OR (status = 'active' AND expires_at <= ?))"
            extra_params.append(now)

        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM renewal_subscriptions
                WHERE {where_sql} {extra_sql}
                ORDER BY
                    CASE status WHEN 'active' THEN 0 WHEN 'expired' THEN 1 ELSE 2 END,
                    expires_at ASC
                LIMIT 30
                """,
                [*params, *extra_params],
            ).fetchall()
            return [dict(r) for r in rows]

    def renew_subscription_record(
        self,
        guild_id: int,
        sub_code: str,
        add_seconds: int,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]], int]:
        """
        Extend expires_at from max(now, old_expires_at), restore status='active',
        and AUTOMATICALLY RESET sent_milestones_json='[]' for the new billing cycle!
        """
        sub = self.get_subscription_in_scope(guild_id, sub_code)
        if not sub:
            return False, f"Không tìm thấy mã gói `{str(sub_code).strip().upper()}`.", None, 0

        now = int(time.time())
        old_exp = int(sub["expires_at"] or 0)
        base_ts = max(now, old_exp)
        new_exp = base_ts + int(add_seconds)
        added_days = max(1, (int(add_seconds) + 86399) // 86400)

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE renewal_subscriptions
                SET expires_at = ?,
                    cycle_days = ?,
                    status = 'active',
                    sent_milestones_json = '[]',
                    updated_at = ?
                WHERE sub_code = ?
                """,
                (new_exp, added_days, now, sub["sub_code"]),
            )
            conn.commit()
            updated = dict(
                conn.execute(
                    "SELECT * FROM renewal_subscriptions WHERE sub_code = ?",
                    (sub["sub_code"],),
                ).fetchone()
            )
            return True, "", updated, old_exp

    def cancel_subscription_record(
        self,
        guild_id: int,
        sub_code: str,
        reason: str = "",
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        sub = self.get_subscription_in_scope(guild_id, sub_code)
        if not sub:
            return False, f"Không tìm thấy mã gói `{str(sub_code).strip().upper()}`.", None

        now = int(time.time())
        reason_clean = str(reason or "").strip()[:300]
        old_note = str(sub.get("note") or "").strip()
        new_note = f"{old_note} | Hủy gói: {reason_clean}".strip(" |")[:500] if reason_clean else old_note

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE renewal_subscriptions
                SET status = 'cancelled', note = ?, updated_at = ?
                WHERE sub_code = ?
                """,
                (new_note, now, sub["sub_code"]),
            )
            conn.commit()
            updated = dict(
                conn.execute(
                    "SELECT * FROM renewal_subscriptions WHERE sub_code = ?",
                    (sub["sub_code"],),
                ).fetchone()
            )
            return True, "", updated

    def _log_renewal_delivery(
        self,
        *,
        sub_code: str,
        guild_id: int,
        user_id: int,
        milestone_key: str,
        delivery_method: str,
        delivery_status: str,
        error_detail: str = "",
        sent_at: Optional[int] = None,
    ) -> None:
        ts = int(sent_at if sent_at is not None else time.time())
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO renewal_logs (
                        sub_code, guild_id, user_id, milestone_key,
                        delivery_method, delivery_status, error_detail, sent_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(sub_code),
                        int(guild_id),
                        int(user_id),
                        str(milestone_key),
                        str(delivery_method),
                        str(delivery_status),
                        str(error_detail or "")[:500],
                        ts,
                    ),
                )
                conn.commit()
        except Exception as e:
            print(f"⚠️ [Renewal] Lỗi ghi renewal_logs cho {sub_code}: {e}")

    # -------------------------------------------------------------------------
    # CHANNEL & DELIVERY FALLBACK RESOLUTION
    # -------------------------------------------------------------------------
    def _resolve_fallback_channel(
        self,
        guild_id: int,
        sub_fallback_channel_id: int = 0,
    ) -> Optional[discord.abc.Messageable]:
        """
        Priority:
          1. subscription.fallback_channel_id
          2. branch_links.renewal_channel_id
          3. store_settings.order_channel_id
          4. store_settings.ticket_log_channel_id
        """
        guild = self.bot.get_guild(int(guild_id)) if guild_id else None
        candidate_ids: List[int] = []

        if int(sub_fallback_channel_id or 0) > 0:
            candidate_ids.append(int(sub_fallback_channel_id))

        try:
            binfo = get_branch_info(self.db_path, int(guild_id))
            rcid = int(binfo.get("renewal_channel_id") or 0)
            if rcid > 0:
                candidate_ids.append(rcid)
        except Exception:
            pass

        # Read store_settings via mk_helpers or direct SQLite fallback
        st: Dict[str, Any] = {}
        helpers = getattr(self.bot, "mk_helpers", None) or {}
        get_settings = helpers.get("get_guild_settings")
        if callable(get_settings):
            try:
                st = get_settings(int(guild_id)) or {}
            except Exception:
                st = {}
        if not st:
            try:
                with self._connect() as conn:
                    row = conn.execute(
                        "SELECT order_channel_id, ticket_log_channel_id FROM store_settings WHERE guild_id = ?",
                        (int(guild_id),),
                    ).fetchone()
                    if row:
                        st = dict(row)
            except Exception:
                st = {}

        for key in ("order_channel_id", "ticket_log_channel_id"):
            cid = int(st.get(key) or 0)
            if cid > 0:
                candidate_ids.append(cid)

        seen = set()
        for cid in candidate_ids:
            if cid in seen:
                continue
            seen.add(cid)
            ch = guild.get_channel(cid) if guild is not None else None
            if ch is None:
                ch = self.bot.get_channel(cid)
            if ch is not None and hasattr(ch, "send"):
                return ch
        return None

    async def _get_or_fetch_user(self, guild_id: int, user_id: int) -> Optional[discord.abc.User]:
        guild = self.bot.get_guild(int(guild_id)) if guild_id else None
        user: Optional[discord.abc.User] = guild.get_member(int(user_id)) if guild is not None else None
        if user is None:
            user = self.bot.get_user(int(user_id))
        if user is None:
            try:
                user = await self.bot.fetch_user(int(user_id))
            except Exception:
                return None
        return user

    # -------------------------------------------------------------------------
    # EMBED BUILDERS (100% mkbot 08.11.26 via core.ui_theme)
    # -------------------------------------------------------------------------
    def _build_sub_card_embed(
        self,
        guild: Optional[discord.Guild],
        sub: Dict[str, Any],
        *,
        title: str = "THÔNG TIN GÓI DỊCH VỤ",
        headline: str = "Chi tiết lịch nhắc gia hạn gói dịch vụ",
        color: int = COLOR_DARK,
        extra_lines: Optional[List[str]] = None,
    ) -> discord.Embed:
        e_bell = resolve_ui_emoji(self.bot, guild, "bell")
        e_ship = resolve_ui_emoji(self.bot, guild, "ship")
        e_user = resolve_ui_emoji(self.bot, guild, "user")
        e_money = resolve_ui_emoji(self.bot, guild, "money")
        e_clock = resolve_ui_emoji(self.bot, guild, "clock")
        e_note = resolve_ui_emoji(self.bot, guild, "note")
        e_star = resolve_ui_emoji(self.bot, guild, "star")

        code = str(sub["sub_code"])
        exp = int(sub["expires_at"] or 0)
        price = int(sub.get("price") or 0)
        remind_csv = str(sub.get("remind_days_csv") or DEFAULT_REMIND_CSV)

        lines = [
            fmt_callout(headline, f"Mã gói: {code}"),
            "",
            fmt_kv(e_bell, "Mã gói", code),
            fmt_kv(e_user, "Khách hàng", f"<@{int(sub['user_id'])}>", code=False),
            fmt_kv(e_ship, "Tên gói dịch vụ", sub["package_name"]),
            fmt_kv(e_star, "Trạng thái", _sub_status_badge(sub["status"], exp), code=False),
            fmt_kv(e_clock, "Hạn sử dụng", f"<t:{exp}:F> (<t:{exp}:R>)", code=False),
            fmt_kv(e_clock, "Chu kỳ", f"{int(sub.get('cycle_days') or 30)} ngày"),
            fmt_kv(e_bell, "Mốc nhắc (ngày)", remind_csv),
        ]
        if price > 0:
            lines.append(fmt_kv(e_money, "Giá gia hạn", fmt_vnd(price)))
        if int(sub.get("fallback_channel_id") or 0) > 0:
            lines.append(fmt_kv(e_note, "Kênh fallback", f"<#{int(sub['fallback_channel_id'])}>", code=False))
        if sub.get("note"):
            lines.append(fmt_kv(e_note, "Ghi chú", _truncate(sub["note"], 350), code=False))
        if extra_lines:
            lines.append("")
            lines.extend(extra_lines)

        return build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title(title),
            description="\n".join(lines),
            color=color,
            timestamp=True,
        )

    def _build_reminder_embed(
        self,
        guild: Optional[discord.Guild],
        sub: Dict[str, Any],
        milestone_days: int,
        rem_seconds: int,
    ) -> discord.Embed:
        e_bell = resolve_ui_emoji(self.bot, guild, "bell")
        e_ship = resolve_ui_emoji(self.bot, guild, "ship")
        e_clock = resolve_ui_emoji(self.bot, guild, "clock")
        e_money = resolve_ui_emoji(self.bot, guild, "money")
        e_note = resolve_ui_emoji(self.bot, guild, "note")
        e_arrow = resolve_ui_emoji(self.bot, guild, "arrow")

        exp = int(sub["expires_at"] or 0)
        price = int(sub.get("price") or 0)
        if rem_seconds <= 0 or milestone_days == 0:
            title = "GÓI DỊCH VỤ ĐẾN HẠN GIA HẠN"
            headline = (
                "Gói dịch vụ của bạn đã đến hạn hôm nay!"
                if rem_seconds > -3600
                else "Gói dịch vụ của bạn đã quá hạn sử dụng!"
            )
            color = COLOR_DANGER
        elif milestone_days <= 1:
            title = "NHẮC GIA HẠN KHẨN — CÒN 1 NGÀY"
            headline = "Gói dịch vụ của bạn chỉ còn khoảng 1 ngày nữa là hết hạn!"
            color = COLOR_WARNING
        else:
            title = f"NHẮC NHỞ GIA HẠN — CÒN {milestone_days} NGÀY"
            headline = f"Gói dịch vụ của bạn sắp hết hạn trong {milestone_days} ngày tới."
            color = COLOR_DARK

        lines = [
            fmt_callout(headline, f"Mã gói: {sub['sub_code']} · {sub['package_name']}"),
            "",
            fmt_kv(e_bell, "Mã gói", sub["sub_code"]),
            fmt_kv(e_ship, "Gói dịch vụ", sub["package_name"]),
            fmt_kv(e_clock, "Hạn sử dụng", f"<t:{exp}:F> (<t:{exp}:R>)", code=False),
        ]
        if price > 0:
            lines.append(fmt_kv(e_money, "Phí gia hạn dự kiến", fmt_vnd(price)))
        if sub.get("note"):
            lines.append(fmt_kv(e_note, "Ghi chú", _truncate(sub["note"], 300), code=False))
        lines.extend([
            "",
            f"{e_arrow} Bấm nút **🔄 Yêu Cầu Gia Hạn Ngay** bên dưới hoặc mở Ticket tại server để gia hạn liền mạch không gián đoạn!",
        ])

        return build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title(title),
            description="\n".join(lines),
            color=color,
            timestamp=True,
        )

    def _build_user_subs_embed(
        self,
        guild: Optional[discord.Guild],
        target_user: discord.abc.User,
        subs: List[Dict[str, Any]],
    ) -> discord.Embed:
        e_bell = resolve_ui_emoji(self.bot, guild, "bell")
        e_clock = resolve_ui_emoji(self.bot, guild, "clock")
        e_money = resolve_ui_emoji(self.bot, guild, "money")
        e_arrow = resolve_ui_emoji(self.bot, guild, "arrow")

        if not subs:
            return build_mk_embed(
                self.bot,
                guild,
                title=ornamental_title("GÓI DỊCH VỤ CỦA BẠN"),
                description=fmt_callout(
                    f"Xin chào {target_user.display_name}!",
                    "Hiện tại bạn chưa có gói dịch vụ gia hạn định kỳ nào đang theo dõi.",
                ),
                color=COLOR_DARK,
                thumbnail_url=target_user.display_avatar.url,
                timestamp=True,
            )

        now = int(time.time())
        active_cnt = sum(1 for s in subs if str(s["status"]).lower() == "active")
        embed = build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title("GÓI DỊCH VỤ CỦA BẠN"),
            description=fmt_callout(
                f"Danh sách gói dịch vụ của {target_user.display_name}",
                f"Tổng: {len(subs)} gói · Đang hoạt động: {active_cnt}",
            ),
            color=COLOR_DARK,
            thumbnail_url=target_user.display_avatar.url,
            timestamp=True,
        )

        for s in subs[:10]:
            exp = int(s["expires_at"] or 0)
            badge = _sub_status_badge(s["status"], exp, now)
            price = int(s.get("price") or 0)
            price_part = f" · {e_money} `{fmt_vnd(price)}`" if price > 0 else ""
            val = [
                f"{e_arrow} **Gói:** `{_truncate(s['package_name'], 80)}`{price_part}",
                f"{e_clock} **Hạn:** <t:{exp}:R> (<t:{exp}:d>) · **Nhắc trước:** `{s['remind_days_csv']}` ngày",
            ]
            if s.get("note"):
                val.append(f"• **Ghi chú:** {_truncate(s['note'], 110)}")
            embed.add_field(
                name=f"{e_bell} `{s['sub_code']}` — {badge}",
                value="\n".join(val),
                inline=False,
            )
        return embed

    # -------------------------------------------------------------------------
    # PERSISTENT SCHEDULER CORE (SQLite-backed, Restart-Resilient, Idempotent)
    # -------------------------------------------------------------------------
    def _evaluate_due_milestone(
        self,
        remind_days: List[int],
        sent_set: set[str],
        rem_seconds: int,
    ) -> Tuple[Optional[int], List[int]]:
        """
        Determine the single most urgent unsent milestone due now and all reached unsent milestones.
        - For d > 0: reached when rem_seconds <= d * 86400
        - For d == 0: reached when rem_seconds <= 0 (or rem_seconds <= 86400 if 1 not in remind_days)
        Returns (target_milestone_day_or_None, all_reached_unsent_days).
        """
        has_one_day = 1 in remind_days
        reached_unsent: List[int] = []
        for d in remind_days:
            mkey = f"{d}d"
            if mkey in sent_set:
                continue
            if d > 0:
                if rem_seconds <= d * 86400:
                    reached_unsent.append(d)
            else:
                if rem_seconds <= 0 or (not has_one_day and rem_seconds <= 86400):
                    reached_unsent.append(d)

        if not reached_unsent:
            return None, []
        # Send ONLY the most urgent milestone (smallest d) and mark skipped earlier milestones caught-up
        target_d = min(reached_unsent)
        return target_d, reached_unsent

    def _claim_milestones_atomic(
        self,
        sub_code: str,
        reached_days: List[int],
        now: int,
    ) -> Tuple[bool, List[str]]:
        """
        Idempotently claim all reached milestones in SQLite BEFORE dispatch so
        overlapping loops or bot restarts can NEVER send duplicate reminders.
        """
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT status, sent_milestones_json FROM renewal_subscriptions WHERE sub_code = ?",
                (sub_code,),
            ).fetchone()
            if not row or str(row["status"]).lower() != "active":
                conn.rollback()
                return False, []
            current_sent = _parse_sent_milestones(row["sent_milestones_json"])
            sent_set = set(current_sent)
            new_keys = [f"{d}d" for d in reached_days if f"{d}d" not in sent_set]
            if not new_keys:
                conn.rollback()
                return False, current_sent
            merged = list(current_sent)
            for k in sorted(new_keys, key=lambda x: int(x[:-1]), reverse=True):
                if k not in sent_set:
                    merged.append(k)
                    sent_set.add(k)
            conn.execute(
                "UPDATE renewal_subscriptions SET sent_milestones_json = ?, updated_at = ? WHERE sub_code = ?",
                (json.dumps(merged, ensure_ascii=False), now, sub_code),
            )
            conn.commit()
            return True, merged

    async def _deliver_reminder_safe(
        self,
        sub: Dict[str, Any],
        milestone_days: int,
        rem_seconds: int,
        now: int,
    ) -> Tuple[str, str, str]:
        """
        Deliver reminder safely:
          1. DM customer
          2. On Forbidden / HTTPException / user not found -> fallback channel pinging <@user_id>
          3. If no fallback channel or send fails -> log_only (NEVER crashes scheduler!)
        Returns (delivery_method, delivery_status, error_detail).
        """
        guild_id = int(sub["guild_id"] or 0)
        user_id = int(sub["user_id"] or 0)
        sub_code = str(sub["sub_code"])
        mkey = f"{milestone_days}d"

        guild = self.bot.get_guild(guild_id) if guild_id else None
        binfo = get_branch_info(self.db_path, guild_id) if guild_id else {}
        embed = self._build_reminder_embed(guild, sub, milestone_days, rem_seconds)
        cta_view = build_renewal_cta_view(
            sub_code,
            order_url=str(binfo.get("order_channel_url") or ""),
            invite_url=str(binfo.get("discord_invite_url") or ""),
        )

        # 1. Try DM first
        dm_error = ""
        user = await self._get_or_fetch_user(guild_id, user_id)
        if user is not None:
            try:
                await user.send(embed=embed, view=cta_view)
                self._log_renewal_delivery(
                    sub_code=sub_code,
                    guild_id=guild_id,
                    user_id=user_id,
                    milestone_key=mkey,
                    delivery_method="dm",
                    delivery_status="sent",
                    error_detail="",
                    sent_at=now,
                )
                return "dm", "sent", ""
            except (discord.Forbidden, discord.HTTPException) as e:
                dm_error = f"DM {type(e).__name__}: {e}"
            except Exception as e:
                dm_error = f"DM Error: {e}"
        else:
            dm_error = f"User {user_id} not found"

        # 2. Safe channel fallback
        fb_ch = self._resolve_fallback_channel(guild_id, int(sub.get("fallback_channel_id") or 0))
        if fb_ch is not None:
            try:
                await fb_ch.send(
                    content=f"🔔 <@{user_id}> Nhắc nhở gia hạn gói **{sub['package_name']}** (`{sub_code}`)",
                    embed=embed,
                    view=cta_view,
                )
                self._log_renewal_delivery(
                    sub_code=sub_code,
                    guild_id=guild_id,
                    user_id=user_id,
                    milestone_key=mkey,
                    delivery_method="channel_fallback",
                    delivery_status="sent",
                    error_detail=dm_error,
                    sent_at=now,
                )
                return "channel_fallback", "sent", dm_error
            except Exception as fb_err:
                full_err = f"{dm_error} | Fallback #{getattr(fb_ch, 'id', 0)} failed: {fb_err}"
        else:
            full_err = f"{dm_error} | No fallback channel configured"

        # 3. Log only — never crash
        self._log_renewal_delivery(
            sub_code=sub_code,
            guild_id=guild_id,
            user_id=user_id,
            milestone_key=mkey,
            delivery_method="log_only",
            delivery_status="failed",
            error_detail=full_err,
            sent_at=now,
        )
        return "log_only", "failed", full_err

    async def run_renewal_check_once(self) -> Dict[str, Any]:
        """
        Run a full, deterministic, restart-resilient renewal reminder cycle from SQLite.
        Exposed for both @tasks.loop(minutes=5), `.nhacgh testrun`, and automated tests.
        """
        async with self._check_lock:
            now = int(time.time())
            stats: Dict[str, Any] = {
                "checked": 0,
                "sent_dm": 0,
                "sent_fallback": 0,
                "log_only": 0,
                "expired": 0,
                "skipped": 0,
                "details": [],
            }

            with self._connect() as conn:
                rows = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM renewal_subscriptions WHERE status = 'active' ORDER BY expires_at ASC"
                    ).fetchall()
                ]

            stats["checked"] = len(rows)

            for sub in rows:
                sub_code = str(sub["sub_code"])
                expires_at = int(sub["expires_at"] or 0)
                rem = expires_at - now

                try:
                    remind_days, _ = parse_remind_days_csv(sub.get("remind_days_csv"))
                except Exception:
                    remind_days = [3, 1, 0]

                sent_set = set(_parse_sent_milestones(sub.get("sent_milestones_json")))
                target_d, reached_unsent = self._evaluate_due_milestone(remind_days, sent_set, rem)

                sent_this_sub = False
                if target_d is not None and reached_unsent:
                    claimed, _ = self._claim_milestones_atomic(sub_code, reached_unsent, now)
                    if claimed:
                        sent_this_sub = True
                        method, status_str, err = await self._deliver_reminder_safe(sub, target_d, rem, now)
                        if method == "dm":
                            stats["sent_dm"] += 1
                        elif method == "channel_fallback":
                            stats["sent_fallback"] += 1
                        else:
                            stats["log_only"] += 1
                        stats["details"].append({
                            "sub_code": sub_code,
                            "user_id": int(sub["user_id"]),
                            "milestone": f"{target_d}d",
                            "caught_up": [f"{d}d" for d in reached_unsent if d != target_d],
                            "delivery_method": method,
                            "delivery_status": status_str,
                            "error": err,
                        })

                # Transition to expired cleanly after expiry day (+24h past expires_at)
                if now > expires_at + 86400:
                    try:
                        with self._connect() as conn:
                            conn.execute(
                                "UPDATE renewal_subscriptions SET status = 'expired', updated_at = ? WHERE sub_code = ? AND status = 'active'",
                                (now, sub_code),
                            )
                            conn.commit()
                        stats["expired"] += 1
                    except Exception as e:
                        print(f"⚠️ [Renewal] Không thể cập nhật expired cho {sub_code}: {e}")
                elif not sent_this_sub:
                    stats["skipped"] += 1

            return stats

    @tasks.loop(minutes=5)
    async def renewal_scheduler_loop(self):
        try:
            await self.run_renewal_check_once()
        except Exception as e:
            print(f"⚠️ [Renewal] Lỗi vòng lặp scheduler nhắc gia hạn: {e}")

    @renewal_scheduler_loop.before_loop
    async def _before_renewal_loop(self):
        await self.bot.wait_until_ready()

    # -------------------------------------------------------------------------
    # PERSISTENT CTA BUTTON HANDLER (on_interaction)
    # -------------------------------------------------------------------------
    @commands.Cog.listener("on_interaction")
    async def on_renewal_interaction(self, interaction: discord.Interaction) -> None:
        if interaction.type != discord.InteractionType.component:
            return
        data = interaction.data or {}
        cid = str(data.get("custom_id") or "")
        if not cid.startswith("renewal:request_renew:"):
            return

        sub_code = cid.split(":", 2)[2].strip().upper()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM renewal_subscriptions WHERE sub_code = ?",
                (sub_code,),
            ).fetchone()
        if not row:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    reply_err(self.bot, interaction.guild, f"Không tìm thấy gói dịch vụ `{sub_code}`."),
                    ephemeral=True,
                )
            return

        sub = dict(row)
        if int(sub["user_id"]) != interaction.user.id and not _is_staff(self.bot, interaction.user):
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    reply_err(self.bot, interaction.guild, "Chỉ chủ sở hữu gói dịch vụ này mới có thể bấm nút yêu cầu gia hạn."),
                    ephemeral=True,
                )
            return

        guild_id = int(sub["guild_id"] or 0)
        guild = self.bot.get_guild(guild_id) if guild_id else interaction.guild
        fb_ch = self._resolve_fallback_channel(guild_id, int(sub.get("fallback_channel_id") or 0))
        notified_ch = False
        if fb_ch is not None:
            try:
                notify_embed = self._build_sub_card_embed(
                    guild,
                    sub,
                    title="KHÁCH YÊU CẦU GIA HẠN GÓI",
                    headline=f"{interaction.user.display_name} vừa bấm yêu cầu gia hạn ngay!",
                    color=COLOR_SUCCESS,
                    extra_lines=[f"• Staff gia hạn nhanh bằng: `/giahan-goi giahan {sub_code} <thời_hạn>`"],
                )
                await fb_ch.send(
                    content=f"🔄 Khách <@{int(sub['user_id'])}> yêu cầu gia hạn gói `{sub_code}` (**{sub['package_name']}**)!",
                    embed=notify_embed,
                )
                notified_ch = True
            except Exception as e:
                print(f"⚠️ [Renewal] Không thể gửi yêu cầu gia hạn vào kênh fallback: {e}")

        binfo = get_branch_info(self.db_path, guild_id) if guild_id else {}
        order_url = str(binfo.get("order_channel_url") or "").strip()
        extra_hint = f"\n👉 Bạn cũng có thể mở Ticket trực tiếp tại: {order_url}" if order_url else ""
        msg = (
            f"Đã gửi yêu cầu gia hạn gói **`{sub['package_name']}`** (`{sub_code}`) tới bộ phận Staff!"
            if notified_ch
            else f"Vui lòng mở Ticket tại server và cung cấp mã gói **`{sub_code}`** để Staff gia hạn ngay cho bạn!"
        )
        if not interaction.response.is_done():
            await interaction.response.send_message(
                reply_ok(self.bot, guild, msg + extra_hint),
                ephemeral=True,
            )

    # -------------------------------------------------------------------------
    # SLASH COMMANDS (/giahan-goi)
    # -------------------------------------------------------------------------
    @giahan_goi_group.command(name="cuatoi", description="Xem các gói dịch vụ & lịch gia hạn của bạn")
    async def slash_sub_cuatoi(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng lệnh này trong server."), ephemeral=True)
        subs = self.get_user_subscriptions(interaction.guild.id, interaction.user.id)
        embed = self._build_user_subs_embed(interaction.guild, interaction.user, subs)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @giahan_goi_group.command(name="them", description="Thêm gói dịch vụ theo dõi nhắc gia hạn cho khách (Staff/Admin)")
    @app_commands.describe(
        user="Khách hàng sử dụng gói",
        ten_goi="Tên gói dịch vụ (VD: Netflix 4K, Nitro Boost, ChatGPT Plus)",
        thoi_han="Thời hạn gói (VD: 30d, 1m, 3th, 1y hoặc 31/12/2026)",
        gia="Giá gia hạn (VD: 79k, 150000 — tùy chọn)",
        moc_nhac="Các mốc ngày nhắc trước khi hết hạn (VD: 3,1,0 hoặc 7,3,1,0)",
        kenh_fallback="Kênh tag dự phòng nếu khách tắt DM (tùy chọn)",
        ghi_chu="Ghi chú thêm (tùy chọn)",
    )
    async def slash_sub_them(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        ten_goi: str,
        thoi_han: str,
        gia: Optional[str] = None,
        moc_nhac: Optional[str] = None,
        kenh_fallback: Optional[discord.TextChannel] = None,
        ghi_chu: Optional[str] = None,
    ):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được thêm gói nhắc gia hạn."),
                ephemeral=True,
            )

        try:
            seconds, human_dur = parse_duration_extended(thoi_han, prefer_months=True)
        except ValueError as e:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, str(e), example="`30d`, `1m`, `3th`, `1y`"),
                ephemeral=True,
            )

        price_val = 0
        if gia and gia.strip():
            try:
                price_val = parse_money_vnd(gia.strip())
            except ValueError as e:
                return await interaction.response.send_message(
                    reply_err(self.bot, interaction.guild, f"Giá không hợp lệ: {e}", example="`79k`, `150000`"),
                    ephemeral=True,
                )

        try:
            _, norm_csv = parse_remind_days_csv(moc_nhac)
        except ValueError as e:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, str(e), example="`3,1,0` hoặc `7,3,1,0`"),
                ephemeral=True,
            )

        await interaction.response.defer()
        sub = self.create_subscription_record(
            guild_id=interaction.guild.id,
            user_id=user.id,
            package_name=ten_goi,
            duration_seconds=seconds,
            price=price_val,
            remind_days_csv=norm_csv,
            fallback_channel_id=kenh_fallback.id if kenh_fallback else 0,
            note=ghi_chu or "",
            created_by=interaction.user.id,
        )

        # Send DM confirmation to customer
        dm_embed = self._build_sub_card_embed(
            interaction.guild,
            sub,
            title="ĐĂNG KÝ NHẮC GIA HẠN THÀNH CÔNG",
            headline=f"Bot sẽ tự động nhắc bạn trước {norm_csv} ngày khi gói sắp hết hạn!",
            color=COLOR_DARK,
        )
        dm_ok = False
        try:
            await user.send(embed=dm_embed)
            dm_ok = True
        except Exception:
            dm_ok = False

        resp_embed = self._build_sub_card_embed(
            interaction.guild,
            sub,
            title="ĐÃ THÊM GÓI NHẮC GIA HẠN",
            headline=f"Tạo bởi {interaction.user.display_name} · Thời hạn: {human_dur}",
            color=COLOR_SUCCESS,
            extra_lines=[
                "• **Thông báo khách:** "
                + ("✅ Đã gửi xác nhận qua DM." if dm_ok else "⚠️ Khách đang tắt DM — sẽ tự động nhắc qua kênh fallback khi đến mốc.")
            ],
        )
        await interaction.followup.send(content=user.mention, embed=resp_embed)

    @giahan_goi_group.command(name="danhsach", description="Xem danh sách gói dịch vụ theo bộ lọc hết hạn (Staff/Admin)")
    @app_commands.describe(bo_loc="Lọc theo thời gian còn lại")
    @app_commands.choices(
        bo_loc=[
            app_commands.Choice(name="🟡 Sắp hết hạn ≤ 3 ngày (3d)", value="3d"),
            app_commands.Choice(name="📅 Sắp hết hạn ≤ 7 ngày (7d)", value="7d"),
            app_commands.Choice(name="🚨 Quá hạn / Đã hết hạn (expired)", value="expired"),
            app_commands.Choice(name="📋 Tất cả gói (all)", value="all"),
        ]
    )
    async def slash_sub_danhsach(self, interaction: discord.Interaction, bo_loc: str = "all"):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được xem danh sách gói."),
                ephemeral=True,
            )

        subs = self.list_subscriptions_filtered(interaction.guild.id, bo_loc)
        label_map = {
            "3d": "Sắp hết hạn ≤ 3 ngày",
            "7d": "Sắp hết hạn ≤ 7 ngày",
            "expired": "Quá hạn / Đã hết hạn",
            "all": "Tất cả gói đang theo dõi",
        }
        title_label = label_map.get(bo_loc, "Tất cả gói")
        if not subs:
            return await interaction.response.send_message(
                reply_warn(self.bot, interaction.guild, f"Không có gói dịch vụ nào trong mục **{title_label}**."),
                ephemeral=True,
            )

        now = int(time.time())
        lines: List[str] = []
        for s in subs[:20]:
            exp = int(s["expires_at"] or 0)
            badge = _sub_status_badge(s["status"], exp, now)
            price_str = f" · `{fmt_vnd(int(s['price']))}`" if int(s.get("price") or 0) > 0 else ""
            lines.append(
                f"• `{s['sub_code']}` · {badge} · <@{int(s['user_id'])}> · "
                f"**{_truncate(s['package_name'], 35)}**{price_str} · Hạn <t:{exp}:R>"
            )

        embed = build_mk_embed(
            self.bot,
            interaction.guild,
            title=ornamental_title("DANH SÁCH NHẮC GIA HẠN"),
            description=fmt_callout(title_label, f"Tìm thấy {len(subs)} gói dịch vụ") + "\n\n" + "\n".join(lines),
            color=COLOR_DARK,
            timestamp=True,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @giahan_goi_group.command(name="tim", description="Tìm tất cả gói dịch vụ của một khách hàng (Staff/Admin)")
    @app_commands.describe(user="Khách hàng cần tra cứu")
    async def slash_sub_tim(self, interaction: discord.Interaction, user: discord.Member):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được tìm gói của khách."),
                ephemeral=True,
            )
        subs = self.get_user_subscriptions(interaction.guild.id, user.id)
        embed = self._build_user_subs_embed(interaction.guild, user, subs)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @giahan_goi_group.command(name="giahan", description="Gia hạn nhanh gói dịch vụ & reset chu kỳ nhắc (Staff/Admin)")
    @app_commands.describe(
        ma_goi="Mã gói cần gia hạn (VD: GH-20261220-XXXX)",
        them_thoi_han="Thời gian gia hạn thêm (VD: 30d, 1m, 3th, 1y)",
    )
    async def slash_sub_giahan(self, interaction: discord.Interaction, ma_goi: str, them_thoi_han: str):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được gia hạn gói dịch vụ."),
                ephemeral=True,
            )

        try:
            seconds, human_dur = parse_duration_extended(them_thoi_han, prefer_months=True)
        except ValueError as e:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, str(e), example="`30d`, `1m`, `3th`, `1y`"),
                ephemeral=True,
            )

        await interaction.response.defer()
        ok, err_msg, updated, old_exp = self.renew_subscription_record(interaction.guild.id, ma_goi, seconds)
        if not ok or not updated:
            return await interaction.followup.send(reply_err(self.bot, interaction.guild, err_msg), ephemeral=True)

        # DM receipt to customer
        receipt_embed = self._build_sub_card_embed(
            interaction.guild,
            updated,
            title="BIÊN LAI GIA HẠN THÀNH CÔNG",
            headline=f"Gói dịch vụ của bạn đã được gia hạn thêm {human_dur}!",
            color=COLOR_SUCCESS,
            extra_lines=[
                f"• **Hạn cũ:** <t:{old_exp}:d> → **Hạn mới:** <t:{int(updated['expires_at'])}:F>",
                "• **Chu kỳ nhắc:** Đã làm mới tự động cho chu kỳ kế tiếp.",
            ],
        )
        dm_ok = False
        user_obj = await self._get_or_fetch_user(interaction.guild.id, int(updated["user_id"]))
        if user_obj is not None:
            try:
                await user_obj.send(embed=receipt_embed)
                dm_ok = True
            except Exception:
                dm_ok = False

        resp_embed = self._build_sub_card_embed(
            interaction.guild,
            updated,
            title="GIA HẠN GÓI THÀNH CÔNG",
            headline=f"Cộng thêm {human_dur} bởi {interaction.user.display_name} · Đã reset mốc nhắc!",
            color=COLOR_SUCCESS,
            extra_lines=[
                f"• **Hạn cũ:** <t:{old_exp}:d> → **Hạn mới:** <t:{int(updated['expires_at'])}:F>",
                "• **Biên lai DM:** " + ("✅ Đã gửi cho khách." if dm_ok else "⚠️ Khách đang tắt DM."),
            ],
        )
        await interaction.followup.send(content=f"<@{int(updated['user_id'])}>", embed=resp_embed)

    @giahan_goi_group.command(name="huy", description="Hủy gói nhắc gia hạn & dừng mọi thông báo tương lai (Staff/Admin)")
    @app_commands.describe(ma_goi="Mã gói cần hủy", ly_do="Lý do hủy gói (tùy chọn)")
    async def slash_sub_huy(self, interaction: discord.Interaction, ma_goi: str, ly_do: Optional[str] = None):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được hủy gói gia hạn."),
                ephemeral=True,
            )

        ok, err_msg, updated = self.cancel_subscription_record(interaction.guild.id, ma_goi, ly_do or "")
        if not ok or not updated:
            return await interaction.response.send_message(reply_err(self.bot, interaction.guild, err_msg), ephemeral=True)

        embed = self._build_sub_card_embed(
            interaction.guild,
            updated,
            title="ĐÃ HỦY GÓI NHẮC GIA HẠN",
            headline=f"Đã dừng toàn bộ lịch nhắc tự động · Bởi {interaction.user.display_name}",
            color=COLOR_DANGER,
        )
        await interaction.response.send_message(embed=embed)

    @giahan_goi_group.command(name="setkenh", description="Đặt kênh nhắc gia hạn dự phòng mặc định cho cơ sở này (Admin)")
    @app_commands.describe(channel="Kênh nhận thông báo nhắc gia hạn khi khách tắt DM")
    async def slash_sub_setkenh(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_admin(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin/Owner mới được cấu hình kênh nhắc gia hạn."),
                ephemeral=True,
            )
        update_branch_settings(self.db_path, interaction.guild.id, renewal_channel_id=channel.id)
        await interaction.response.send_message(
            reply_ok(self.bot, interaction.guild, f"Đã đặt kênh nhắc gia hạn dự phòng mặc định thành {channel.mention}."),
            ephemeral=True,
        )

    @giahan_goi_group.command(name="testrun", description="Chạy ngay 1 chu kỳ quét & gửi nhắc gia hạn từ SQLite (Admin/Staff)")
    async def slash_sub_testrun(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được kích hoạt quét nhắc gia hạn."),
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True)
        res = await self.run_renewal_check_once()
        embed = self._build_testrun_embed(interaction.guild, res)
        await interaction.followup.send(embed=embed, ephemeral=True)

    def _build_testrun_embed(self, guild: Optional[discord.Guild], res: Dict[str, Any]) -> discord.Embed:
        e_bell = resolve_ui_emoji(self.bot, guild, "bell")
        e_yes = resolve_ui_emoji(self.bot, guild, "yes")
        e_warn = resolve_ui_emoji(self.bot, guild, "warn")
        e_clock = resolve_ui_emoji(self.bot, guild, "clock")

        lines = [
            fmt_callout("Đã chạy xong 1 chu kỳ kiểm tra nhắc gia hạn", "Đọc trực tiếp từ bảng SQLite renewal_subscriptions"),
            "",
            fmt_kv(e_bell, "Tổng gói active đã quét", res["checked"]),
            fmt_kv(e_yes, "Đã gửi qua DM", res["sent_dm"]),
            fmt_kv(e_warn, "Đã gửi qua kênh fallback", res["sent_fallback"]),
            fmt_kv(e_warn, "Chỉ ghi log (lỗi/thiếu kênh)", res["log_only"]),
            fmt_kv(e_clock, "Chuyển sang hết hạn (expired)", res["expired"]),
            fmt_kv(e_clock, "Chưa đến mốc / đã gửi trước đó", res["skipped"]),
        ]
        if res.get("details"):
            detail_lines = [
                f"• `{d['sub_code']}` (<@{d['user_id']}>) · Mốc `{d['milestone']}` · `{d['delivery_method']}` (`{d['delivery_status']}`)"
                for d in res["details"][:8]
            ]
            lines.append("\n**Chi tiết lượt gửi:**\n" + "\n".join(detail_lines))

        return build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title("KẾT QUẢ QUÉT NHẮC GIA HẠN"),
            description="\n".join(lines),
            color=COLOR_SUCCESS if (res["sent_dm"] + res["sent_fallback"]) > 0 else COLOR_DARK,
            timestamp=True,
        )

    # -------------------------------------------------------------------------
    # PREFIX COMMANDS (.nhacgh / .sub)
    # -------------------------------------------------------------------------
    @commands.command(name="nhacgh", aliases=["sub"])
    async def prefix_nhacgh(self, ctx: commands.Context, action: str = "", *, rest: str = ""):
        """
        Hệ thống nhắc nhở gia hạn gói dịch vụ:
          .nhacgh                                            -> Xem gói của bạn
          .nhacgh them <@user> <thời_hạn> <tên_gói> [| giá] [| mốc] -> Thêm gói (Staff)
          .nhacgh danhsach [3d|7d|expired|all]               -> Danh sách gói (Staff)
          .nhacgh tim <@user>                                -> Tìm gói của khách (Staff)
          .nhacgh giahan <mã_gói> <thêm_thời_hạn>            -> Gia hạn nhanh & reset mốc (Staff)
          .nhacgh huy <mã_gói> [lý_do]                       -> Hủy gói (Staff)
          .nhacgh setkenh [#kênh]                            -> Đặt kênh fallback mặc định (Admin)
          .nhacgh testrun                                    -> Chạy kiểm tra nhắc gia hạn ngay (Staff)
        """
        if not ctx.guild:
            return await ctx.reply(reply_err(self.bot, None, "Vui lòng dùng lệnh này trong server."))

        sub = action.strip().lower()
        if sub in ("", "cuatoi", "me"):
            subs = self.get_user_subscriptions(ctx.guild.id, ctx.author.id)
            return await ctx.reply(embed=self._build_user_subs_embed(ctx.guild, ctx.author, subs))

        if sub == "help":
            embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title=ornamental_title("HƯỚNG DẪN NHẮC GIA HẠN"),
                description="\n".join([
                    fmt_callout("Cú pháp Slash `/giahan-goi` hoặc Prefix `.nhacgh` / `.sub`"),
                    "",
                    "• `.nhacgh` — Khách xem gói dịch vụ của mình",
                    "• `.nhacgh them <@user> <thời_hạn> <tên_gói> [| giá] [| mốc]` — Thêm gói (Staff)",
                    "• `.nhacgh danhsach [3d|7d|expired|all]` — Lọc danh sách sắp hết hạn (Staff)",
                    "• `.nhacgh tim <@user>` — Tra cứu tất cả gói của khách (Staff)",
                    "• `.nhacgh giahan <mã_gói> <thêm_thời_hạn>` — Gia hạn & reset mốc nhắc (Staff)",
                    "• `.nhacgh huy <mã_gói> [lý_do]` — Hủy gói & dừng nhắc (Staff)",
                    "• `.nhacgh setkenh [#kênh]` — Đặt kênh dự phòng khi tắt DM (Admin)",
                    "• `.nhacgh testrun` — Chạy 1 chu kỳ quét nhắc gia hạn ngay (Staff)",
                ]),
                color=COLOR_DARK,
            )
            return await ctx.reply(embed=embed)

        if not _is_staff(self.bot, ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Staff/Admin mới được dùng nhánh quản trị này."))

        if sub == "testrun":
            res = await self.run_renewal_check_once()
            return await ctx.reply(embed=self._build_testrun_embed(ctx.guild, res))

        if sub in ("danhsach", "ds", "list"):
            flt = rest.strip().lower() or "all"
            if flt not in ("3d", "7d", "expired", "all"):
                flt = "all"
            subs = self.list_subscriptions_filtered(ctx.guild.id, flt)
            if not subs:
                return await ctx.reply(reply_warn(self.bot, ctx.guild, f"Không có gói nào phù hợp bộ lọc `{flt}`."))
            now = int(time.time())
            lines = [
                f"• `{s['sub_code']}` · {_sub_status_badge(s['status'], int(s['expires_at']), now)} · <@{int(s['user_id'])}> · **{_truncate(s['package_name'], 35)}** · Hạn <t:{int(s['expires_at'])}:R>"
                for s in subs[:20]
            ]
            embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title=ornamental_title(f"DANH SÁCH GÓI ({flt.upper()})"),
                description=fmt_callout(f"Bộ lọc: {flt}", f"Tìm thấy {len(subs)} gói") + "\n\n" + "\n".join(lines),
                color=COLOR_DARK,
                timestamp=True,
            )
            return await ctx.reply(embed=embed)

        if sub in ("tim", "find"):
            target = ctx.message.mentions[0] if ctx.message.mentions else None
            if target is None:
                m_id = re.fullmatch(r"(\d{17,20})", rest.strip())
                if m_id:
                    target = ctx.guild.get_member(int(m_id.group(1)))
            if target is None:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Vui lòng tag `@user` hoặc nhập ID khách hàng.", example="`.nhacgh tim @khach`"))
            subs = self.get_user_subscriptions(ctx.guild.id, target.id)
            return await ctx.reply(embed=self._build_user_subs_embed(ctx.guild, target, subs))

        if sub in ("them", "add"):
            # Supports: .nhacgh them @user 30d Netflix 4K | 79k | 3,1,0
            pipe_parts = [p.strip() for p in rest.split("|")]
            head_tokens = pipe_parts[0].split(None, 2) if pipe_parts and pipe_parts[0] else []
            if len(head_tokens) < 3:
                return await ctx.reply(
                    reply_err(
                        self.bot,
                        ctx.guild,
                        "Thiếu tham số.",
                        example="`.nhacgh them @khach 30d Netflix 4K | 79k | 3,1,0`",
                    )
                )
            m_id = re.fullmatch(r"<@!?(\d+)>|(\d{17,20})", head_tokens[0])
            target = ctx.guild.get_member(int(m_id.group(1) or m_id.group(2))) if m_id else None
            if target is None:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Không tìm thấy khách hàng được tag."))
            try:
                seconds, human_dur = parse_duration_extended(head_tokens[1], prefer_months=True)
            except ValueError as e:
                return await ctx.reply(reply_err(self.bot, ctx.guild, str(e)))
            pkg_name = head_tokens[2].strip()
            price_val = 0
            remind_csv = DEFAULT_REMIND_CSV
            if len(pipe_parts) >= 2 and pipe_parts[1]:
                try:
                    price_val = parse_money_vnd(pipe_parts[1])
                except ValueError as e:
                    return await ctx.reply(reply_err(self.bot, ctx.guild, f"Giá không hợp lệ: {e}"))
            if len(pipe_parts) >= 3 and pipe_parts[2]:
                try:
                    _, remind_csv = parse_remind_days_csv(pipe_parts[2])
                except ValueError as e:
                    return await ctx.reply(reply_err(self.bot, ctx.guild, str(e)))

            sub_row = self.create_subscription_record(
                guild_id=ctx.guild.id,
                user_id=target.id,
                package_name=pkg_name,
                duration_seconds=seconds,
                price=price_val,
                remind_days_csv=remind_csv,
                created_by=ctx.author.id,
            )
            dm_embed = self._build_sub_card_embed(ctx.guild, sub_row, title="ĐĂNG KÝ NHẮC GIA HẠN THÀNH CÔNG")
            try:
                await target.send(embed=dm_embed)
            except Exception:
                pass
            embed = self._build_sub_card_embed(
                ctx.guild,
                sub_row,
                title="ĐÃ THÊM GÓI NHẮC GIA HẠN",
                headline=f"Tạo bởi {ctx.author.display_name} · Thời hạn: {human_dur}",
                color=COLOR_SUCCESS,
            )
            return await ctx.reply(content=target.mention, embed=embed)

        if sub in ("giahan", "renew"):
            parts = rest.strip().split(None, 1)
            if len(parts) < 2:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Thiếu mã gói hoặc thời hạn.", example="`.nhacgh giahan GH-YYYYMMDD-XXXX 30d`"))
            try:
                seconds, human_dur = parse_duration_extended(parts[1], prefer_months=True)
            except ValueError as e:
                return await ctx.reply(reply_err(self.bot, ctx.guild, str(e)))
            ok, err_msg, updated, old_exp = self.renew_subscription_record(ctx.guild.id, parts[0], seconds)
            if not ok or not updated:
                return await ctx.reply(reply_err(self.bot, ctx.guild, err_msg))
            embed = self._build_sub_card_embed(
                ctx.guild,
                updated,
                title="GIA HẠN GÓI THÀNH CÔNG",
                headline=f"Cộng thêm {human_dur} bởi {ctx.author.display_name} · Đã reset mốc nhắc!",
                color=COLOR_SUCCESS,
                extra_lines=[f"• **Hạn cũ:** <t:{old_exp}:d> → **Hạn mới:** <t:{int(updated['expires_at'])}:F>"],
            )
            user_obj = await self._get_or_fetch_user(ctx.guild.id, int(updated["user_id"]))
            if user_obj is not None:
                try:
                    await user_obj.send(embed=embed)
                except Exception:
                    pass
            return await ctx.reply(content=f"<@{int(updated['user_id'])}>", embed=embed)

        if sub in ("huy", "cancel"):
            parts = rest.strip().split(None, 1)
            if not parts:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Thiếu mã gói cần hủy.", example="`.nhacgh huy GH-YYYYMMDD-XXXX Khách dừng dùng`"))
            code = parts[0]
            reason = parts[1] if len(parts) > 1 else ""
            ok, err_msg, updated = self.cancel_subscription_record(ctx.guild.id, code, reason)
            if not ok or not updated:
                return await ctx.reply(reply_err(self.bot, ctx.guild, err_msg))
            embed = self._build_sub_card_embed(
                ctx.guild,
                updated,
                title="ĐÃ HỦY GÓI NHẮC GIA HẠN",
                headline=f"Đã dừng mọi thông báo gia hạn · Bởi {ctx.author.display_name}",
                color=COLOR_DANGER,
            )
            return await ctx.reply(embed=embed)

        if sub == "setkenh":
            if not _is_admin(self.bot, ctx.author):
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin/Owner mới được đặt kênh nhắc gia hạn."))
            target_ch = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else ctx.channel
            update_branch_settings(self.db_path, ctx.guild.id, renewal_channel_id=target_ch.id)
            return await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã đặt kênh nhắc gia hạn dự phòng thành {target_ch.mention}."))

        await ctx.reply(reply_err(self.bot, ctx.guild, "Nhánh lệnh không hợp lệ. Gõ `.nhacgh help` để xem hướng dẫn."))


async def setup(bot: commands.Bot):
    await bot.add_cog(RenewalCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.renewal (Hệ thống Nhắc Nhở Gia Hạn Đa Cơ Sở)")
