# -*- coding: utf-8 -*-
"""
=============================================================================
COG: HỆ THỐNG BẢO HÀNH CHUYÊN NGHIỆP (WARRANTY SYSTEM)
- Đa Server & Đa Cơ Sở (scoped qua core.branch_service.resolve_scope_key)
- Mã bảo hành chuẩn BH-YYYYMMDD-XXXX tự sinh & kiểm tra duy nhất trong SQLite
- Tự động đồng bộ trạng thái hết hạn (active -> expired)
- Chặn tuyệt đối gửi trùng yêu cầu đang xử lý, hết hạn, hoặc đã hủy hiệu lực
- Luồng Khách hàng: /baohanh tracuu, /baohanh yeucau, .bh / .baohanh
- Luồng Staff/Admin: /baohanh-admin (tao, tracuu, sua, giahan, huy, xuly, setlog), .w, .bhadmin
- Persistent Staff Action Buttons qua on_interaction (Tiếp nhận / Hoàn tất / Từ chối)
- Giao diện chuẩn 100% core.ui_theme (mkbot 08.11.26 Dark Seamless #2B2D31)
=============================================================================
"""

from __future__ import annotations

import os
import re
import random
import string
import sqlite3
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
    ornamental_title,
    parse_duration_extended,
    reply_err,
    reply_ok,
    reply_warn,
    resolve_ui_emoji,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

WARRANTY_STATUS_META: Dict[str, Tuple[str, int]] = {
    "active": ("🟢 Còn hạn", COLOR_SUCCESS),
    "processing": ("🟡 Đang xử lý", COLOR_WARNING),
    "completed": ("✅ Đã bảo hành", COLOR_SUCCESS),
    "expired": ("⚫ Hết hạn", COLOR_DARK),
    "void": ("🔴 Đã hủy", COLOR_DANGER),
}

CLAIM_STATUS_META: Dict[str, str] = {
    "processing": "🟡 Đang xử lý",
    "accepted": "🔵 Đã tiếp nhận",
    "completed": "✅ Đã hoàn tất",
    "rejected": "❌ Đã từ chối",
}

OPEN_CLAIM_STATUSES = ("processing", "accepted")

TICKET_NAME_PREFIXES = (
    "mua-",
    "hoi-",
    "don-",
    "xong-",
    "discord-",
    "others-",
    "ticket-",
    "bh-",
    "baohanh-",
    "warranty-",
)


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


def _status_badge(status: str) -> str:
    return WARRANTY_STATUS_META.get(str(status or "").lower(), ("⚪ Không rõ", COLOR_DARK))[0]


def _claim_status_badge(status: str, staff_id: int = 0) -> str:
    st = str(status or "").lower()
    if st == "processing" and int(staff_id or 0) > 0:
        return "🔵 Đã tiếp nhận (Đang xử lý)"
    return CLAIM_STATUS_META.get(st, f"⚪ {st}")


def _truncate(text: str, limit: int) -> str:
    s = str(text or "").strip()
    if len(s) <= limit:
        return s
    return s[: max(0, limit - 1)] + "…"


def _is_ticket_channel(channel: Any) -> bool:
    if not isinstance(channel, discord.TextChannel):
        return False
    cname = (channel.name or "").lower()
    topic = (channel.topic or "").lower()
    if cname.startswith(TICKET_NAME_PREFIXES):
        return True
    if "ticket" in topic or "bảo hành" in topic or "bao hanh" in topic:
        return True
    return False


# =============================================================================
# MODALS & PERSISTENT VIEWS
# =============================================================================
class WarrantyLookupView(ui.View):
    """Persistent customer view attached to /baohanh tracuu and .bh."""

    def __init__(self, cog: "WarrantyCog"):
        super().__init__(timeout=None)
        self.cog = cog

    @ui.button(
        label="Gửi Yêu Cầu Bảo Hành",
        emoji="🛡️",
        style=discord.ButtonStyle.primary,
        custom_id="warranty:open_claim_picker",
    )
    async def open_claim_picker_btn(self, interaction: discord.Interaction, button: ui.Button):
        await self.cog.handle_open_claim_picker(interaction)


class WarrantyClaimModal(ui.Modal):
    """Modal for customers to describe the issue on a specific warranty."""

    def __init__(self, cog: "WarrantyCog", warranty_row: Dict[str, Any]):
        code = str(warranty_row["warranty_code"])
        super().__init__(title=_truncate(f"Yêu Cầu Bảo Hành · {code}", 45))
        self.cog = cog
        self.warranty_code = code
        self.issue_input = ui.TextInput(
            label="Mô tả chi tiết lỗi / Thông tin cần hỗ trợ",
            style=discord.TextStyle.paragraph,
            placeholder="VD: Tài khoản báo sai mật khẩu / hết hạn sớm / lỗi đăng nhập... (Kèm email hoặc thông tin cần kiểm tra)",
            required=True,
            min_length=5,
            max_length=1500,
        )
        self.contact_input = ui.TextInput(
            label="Thông tin bổ sung (Email / Tài khoản / Ảnh lỗi)",
            style=discord.TextStyle.short,
            placeholder="Không bắt buộc — có thể gửi thêm ảnh trực tiếp trong kênh ticket",
            required=False,
            max_length=300,
        )
        self.add_item(self.issue_input)
        self.add_item(self.contact_input)

    async def on_submit(self, interaction: discord.Interaction):
        issue = self.issue_input.value.strip()
        extra = self.contact_input.value.strip()
        full_issue = f"{issue}\n\n[Thông tin bổ sung]: {extra}" if extra else issue
        await self.cog.submit_warranty_claim(interaction, self.warranty_code, full_issue)


class WarrantyClaimSelect(ui.Select):
    """Ephemeral select menu listing ONLY eligible warranties for the customer."""

    def __init__(self, cog: "WarrantyCog", eligible_rows: List[Dict[str, Any]]):
        self.cog = cog
        options: List[discord.SelectOption] = []
        for row in eligible_rows[:25]:
            code = str(row["warranty_code"])
            prod = _truncate(str(row["product_name"]), 60)
            exp_dt = datetime.fromtimestamp(int(row["expires_at"]), tz=VN_TZ).strftime("%d/%m/%Y")
            desc = _truncate(f"Sản phẩm: {prod} · Hạn đến {exp_dt}", 100)
            options.append(
                discord.SelectOption(
                    label=_truncate(f"{code} — {prod}", 100),
                    value=code,
                    description=desc,
                    emoji="🛡️",
                )
            )
        super().__init__(
            placeholder="🛡️ Chọn phiếu bảo hành cần gửi yêu cầu...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.cog.bot, None, "Vui lòng thực hiện thao tác này trong server."),
                ephemeral=True,
            )
        code = self.values[0]
        ok, reason, wrow = self.cog.validate_claim_eligibility(interaction.guild.id, interaction.user.id, code)
        if not ok or not wrow:
            return await interaction.response.send_message(
                reply_err(self.cog.bot, interaction.guild, reason),
                ephemeral=True,
            )
        await interaction.response.send_modal(WarrantyClaimModal(self.cog, wrow))


class WarrantyClaimPickerView(ui.View):
    def __init__(self, cog: "WarrantyCog", eligible_rows: List[Dict[str, Any]]):
        super().__init__(timeout=180)
        self.add_item(WarrantyClaimSelect(cog, eligible_rows))


class WarrantyPrefixOpenModalView(ui.View):
    """Helper button for prefix `.bh yeucau <code_without_reason>` to launch the modal."""

    def __init__(self, cog: "WarrantyCog", owner_id: int, warranty_code: str):
        super().__init__(timeout=180)
        self.cog = cog
        self.owner_id = owner_id
        self.warranty_code = warranty_code

    @ui.button(label="Điền Mô Tả Lỗi Bảo Hành", emoji="📝", style=discord.ButtonStyle.primary)
    async def open_modal_btn(self, interaction: discord.Interaction, button: ui.Button):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message(
                reply_err(self.cog.bot, interaction.guild, "Chỉ người tạo lệnh mới được bấm nút này."),
                ephemeral=True,
            )
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.cog.bot, None, "Chỉ sử dụng trong server."),
                ephemeral=True,
            )
        ok, reason, wrow = self.cog.validate_claim_eligibility(
            interaction.guild.id, interaction.user.id, self.warranty_code
        )
        if not ok or not wrow:
            return await interaction.response.send_message(
                reply_err(self.cog.bot, interaction.guild, reason),
                ephemeral=True,
            )
        await interaction.response.send_modal(WarrantyClaimModal(self.cog, wrow))


class WarrantyResolutionModal(ui.Modal):
    """Modal opened by Staff when completing or rejecting a warranty claim."""

    def __init__(
        self,
        cog: "WarrantyCog",
        claim_id: int,
        action: str,
        source_message: Optional[discord.Message] = None,
    ):
        is_complete = action == "complete"
        super().__init__(title="✅ Hoàn Tất Bảo Hành" if is_complete else "❌ Từ Chối Yêu Cầu Bảo Hành")
        self.cog = cog
        self.claim_id = int(claim_id)
        self.action = action
        self.source_message = source_message
        self.note_input = ui.TextInput(
            label="Kết quả xử lý / Ghi chú gửi khách" if is_complete else "Lý do từ chối yêu cầu bảo hành",
            style=discord.TextStyle.paragraph,
            placeholder=(
                "VD: Đã đổi tài khoản mới 1-1 / Đã gia hạn bù thời gian lỗi..."
                if is_complete
                else "VD: Tài khoản bị đổi thông tin vi phạm điều khoản bảo hành..."
            ),
            required=True,
            min_length=3,
            max_length=1000,
        )
        self.add_item(self.note_input)

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.handle_staff_resolution_submit(
            interaction=interaction,
            claim_id=self.claim_id,
            action=self.action,
            note=self.note_input.value.strip(),
            source_message=self.source_message,
        )


def build_staff_action_view(
    claim_id: int,
    *,
    accepted: bool = False,
    disabled_all: bool = False,
) -> ui.View:
    """
    Build Staff Action buttons with deterministic custom_ids handled persistently
    via `WarrantyCog.on_interaction` across bot restarts.
    """
    view = ui.View(timeout=None)
    view.add_item(
        ui.Button(
            label="Đã Tiếp Nhận" if accepted else "Tiếp Nhận",
            emoji="🔧",
            style=discord.ButtonStyle.secondary if accepted else discord.ButtonStyle.primary,
            custom_id=f"warranty:staff_accept:{claim_id}",
            disabled=(disabled_all or accepted),
        )
    )
    view.add_item(
        ui.Button(
            label="Đã Bảo Hành Xong",
            emoji="✅",
            style=discord.ButtonStyle.success,
            custom_id=f"warranty:staff_complete:{claim_id}",
            disabled=disabled_all,
        )
    )
    view.add_item(
        ui.Button(
            label="Từ Chối",
            emoji="❌",
            style=discord.ButtonStyle.danger,
            custom_id=f"warranty:staff_reject:{claim_id}",
            disabled=disabled_all,
        )
    )
    return view


# =============================================================================
# MAIN COG
# =============================================================================
class WarrantyCog(commands.Cog):
    """Hệ thống Quản lý & Xử lý Bảo Hành đa cơ sở."""

    baohanh_group = app_commands.Group(
        name="baohanh",
        description="Tra cứu phiếu bảo hành & gửi yêu cầu bảo hành của bạn",
    )
    baohanh_admin_group = app_commands.Group(
        name="baohanh-admin",
        description="Quản trị phiếu bảo hành & xử lý yêu cầu (Staff/Admin)",
    )

    def __init__(self, bot: commands.Bot, db_path: Optional[str] = None):
        self.bot = bot
        self.db_path = _resolve_db_path(bot, db_path)
        try:
            run_migrations(self.db_path, BASE_DIR)
        except Exception as e:
            print(f"⚠️ [Warranty] Lỗi chạy migration DB: {e}")

    async def cog_load(self) -> None:
        try:
            self.bot.add_view(WarrantyLookupView(self))
        except Exception as e:
            print(f"⚠️ [Warranty] Không thể đăng ký WarrantyLookupView: {e}")
        if not self.warranty_expiry_loop.is_running():
            self.warranty_expiry_loop.start()

    async def cog_unload(self) -> None:
        if self.warranty_expiry_loop.is_running():
            self.warranty_expiry_loop.cancel()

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
        return resolve_scope_key(self.db_path, int(guild_id), "warranties")

    def _scope_where_clause(self, guild_id: int, alias: str = "") -> Tuple[str, List[Any]]:
        """
        Build scope filter SQL for multi-branch warranty sharing vs per-guild isolation:
        - Linked with sync_warranties=1 -> shares group scope AND member guilds' legacy guild scopes
        - Unlinked / sync_warranties=0 -> strictly isolated to this guild only
        """
        prefix = f"{alias}." if alias else ""
        scope = self._scope_for_guild(guild_id)
        if scope.startswith("group:"):
            linked_gids = get_linked_guild_ids(self.db_path, int(guild_id), "warranties")
            scopes = [scope] + [f"guild:{gid}" for gid in linked_gids]
            placeholders = ", ".join("?" for _ in scopes)
            return f"{prefix}scope_key IN ({placeholders})", scopes
        return f"({prefix}scope_key = ? OR ({prefix}guild_id = ? AND {prefix}scope_key LIKE 'group:%'))", [
            scope,
            int(guild_id),
        ]

    def sync_expired_warranties(self) -> int:
        """Auto-transition active warranties whose expires_at < now to expired."""
        now = int(time.time())
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE warranties
                    SET status = 'expired', updated_at = ?
                    WHERE status = 'active' AND expires_at < ?
                    """,
                    (now, now),
                )
                conn.commit()
                return int(cur.rowcount or 0)
        except Exception as e:
            print(f"⚠️ [Warranty] Lỗi đồng bộ hết hạn: {e}")
            return 0

    @tasks.loop(minutes=15)
    async def warranty_expiry_loop(self):
        self.sync_expired_warranties()

    @warranty_expiry_loop.before_loop
    async def _before_expiry_loop(self):
        await self.bot.wait_until_ready()

    def generate_warranty_code(self, conn: Optional[sqlite3.Connection] = None) -> str:
        """Generate unique BH-YYYYMMDD-XXXX code verified against DB."""
        date_str = datetime.now(VN_TZ).strftime("%Y%m%d")
        alphabet = string.ascii_uppercase + string.digits

        def _pick(c: sqlite3.Connection) -> str:
            for _ in range(40):
                suffix = "".join(random.choices(alphabet, k=4))
                code = f"BH-{date_str}-{suffix}"
                exists = c.execute(
                    "SELECT 1 FROM warranties WHERE warranty_code = ?",
                    (code,),
                ).fetchone()
                if not exists:
                    return code
            suffix = "".join(random.choices(alphabet, k=6))
            return f"BH-{date_str}-{suffix}"

        if conn is not None:
            return _pick(conn)
        with self._connect() as c:
            return _pick(c)

    def create_warranty_record(
        self,
        *,
        guild_id: int,
        user_id: int,
        product_name: str,
        duration_seconds: int,
        order_code: str = "",
        terms_note: str = "",
        created_by: int = 0,
    ) -> Dict[str, Any]:
        now = int(time.time())
        duration_days = max(1, (int(duration_seconds) + 86399) // 86400)
        expires_at = now + int(duration_seconds)
        scope_key = self._scope_for_guild(guild_id)
        with self._connect() as conn:
            code = self.generate_warranty_code(conn)
            conn.execute(
                """
                INSERT INTO warranties (
                    warranty_code, guild_id, scope_key, user_id, order_code,
                    product_name, purchased_at, duration_days, expires_at,
                    terms_note, status, created_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    code,
                    int(guild_id),
                    scope_key,
                    int(user_id),
                    str(order_code or "").strip()[:60],
                    str(product_name or "").strip()[:200],
                    now,
                    duration_days,
                    expires_at,
                    str(terms_note or "").strip()[:500],
                    int(created_by),
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (code,)).fetchone()
            return dict(row)

    def get_warranty_in_scope(self, guild_id: int, warranty_code: str) -> Optional[Dict[str, Any]]:
        self.sync_expired_warranties()
        where_sql, params = self._scope_where_clause(guild_id)
        code = str(warranty_code or "").strip().upper()
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT * FROM warranties WHERE warranty_code = ? AND {where_sql}",
                [code, *params],
            ).fetchone()
            return dict(row) if row else None

    def get_user_warranties(self, guild_id: int, user_id: int) -> List[Dict[str, Any]]:
        self.sync_expired_warranties()
        where_sql, params = self._scope_where_clause(guild_id, alias="w")
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT w.*,
                       (SELECT COUNT(*) FROM warranty_claims wc WHERE wc.warranty_code = w.warranty_code) AS claim_count,
                       (SELECT COUNT(*) FROM warranty_claims wc
                        WHERE wc.warranty_code = w.warranty_code AND wc.status IN ('processing', 'accepted')) AS open_claims
                FROM warranties w
                WHERE w.user_id = ? AND {where_sql}
                ORDER BY
                    CASE w.status
                        WHEN 'processing' THEN 0
                        WHEN 'active' THEN 1
                        WHEN 'completed' THEN 2
                        WHEN 'expired' THEN 3
                        ELSE 4
                    END,
                    w.expires_at DESC
                """,
                [int(user_id), *params],
            ).fetchall()
            return [dict(r) for r in rows]

    def get_warranty_claims(self, warranty_code: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM warranty_claims WHERE warranty_code = ? ORDER BY created_at DESC, id DESC",
                (str(warranty_code or "").strip().upper(),),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_claim_by_id(self, claim_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM warranty_claims WHERE id = ?",
                (int(claim_id),),
            ).fetchone()
            return dict(row) if row else None

    def validate_claim_eligibility(
        self,
        guild_id: int,
        user_id: int,
        warranty_code: str,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Strict duplicate, ownership, void, and expiry validation."""
        self.sync_expired_warranties()
        now = int(time.time())
        wrow = self.get_warranty_in_scope(guild_id, warranty_code)
        if not wrow:
            return False, f"Không tìm thấy phiếu bảo hành `{str(warranty_code).strip().upper()}` trong hệ thống.", None
        if int(wrow["user_id"]) != int(user_id):
            return False, "Phiếu bảo hành này không thuộc quyền sở hữu của bạn.", wrow

        st = str(wrow["status"] or "").lower()
        exp = int(wrow["expires_at"] or 0)

        if st == "void":
            return False, f"Phiếu bảo hành `{wrow['warranty_code']}` đã bị hủy hiệu lực.", wrow
        if st == "processing":
            return (
                False,
                "Đơn này đang có yêu cầu bảo hành đang được xử lý, vui lòng chờ Staff phản hồi!",
                wrow,
            )
        if st == "expired" or now > exp:
            return (
                False,
                f"Phiếu bảo hành `{wrow['warranty_code']}` đã hết hạn vào <t:{exp}:F> (<t:{exp}:R>).",
                wrow,
            )

        with self._connect() as conn:
            open_row = conn.execute(
                """
                SELECT id FROM warranty_claims
                WHERE warranty_code = ? AND status IN ('processing', 'accepted')
                LIMIT 1
                """,
                (wrow["warranty_code"],),
            ).fetchone()
            if open_row:
                return (
                    False,
                    "Đơn này đang có yêu cầu bảo hành đang được xử lý, vui lòng chờ Staff phản hồi!",
                    wrow,
                )

        return True, "", wrow

    # -------------------------------------------------------------------------
    # CHANNEL & NOTIFICATION HELPERS
    # -------------------------------------------------------------------------
    def _get_warranty_log_channel(self, guild: Optional[discord.Guild]) -> Optional[discord.TextChannel]:
        if guild is None:
            return None
        info = get_branch_info(self.db_path, guild.id)
        log_id = int(info.get("warranty_log_channel_id") or 0)
        if log_id:
            ch = guild.get_channel(log_id)
            if isinstance(ch, discord.TextChannel):
                return ch
        helpers = getattr(self.bot, "mk_helpers", None) or {}
        get_settings = helpers.get("get_guild_settings")
        if callable(get_settings):
            try:
                st = get_settings(guild.id) or {}
                tlog = int(st.get("ticket_log_channel_id") or 0)
                if tlog:
                    ch = guild.get_channel(tlog)
                    if isinstance(ch, discord.TextChannel):
                        return ch
            except Exception:
                pass
        return None

    async def _send_warranty_log(
        self,
        guild: Optional[discord.Guild],
        embed: discord.Embed,
        *,
        skip_channel_id: int = 0,
        content: Optional[str] = None,
    ) -> None:
        ch = self._get_warranty_log_channel(guild)
        if ch is None or ch.id == skip_channel_id:
            return
        try:
            await ch.send(content=content, embed=embed)
        except Exception as e:
            print(f"⚠️ [Warranty] Không thể gửi log bảo hành vào #{ch.id}: {e}")

    async def _dm_user(
        self,
        user_id: int,
        embed: discord.Embed,
        *,
        guild: Optional[discord.Guild] = None,
    ) -> bool:
        user: Optional[discord.abc.User] = None
        if guild is not None:
            user = guild.get_member(int(user_id))
        if user is None:
            user = self.bot.get_user(int(user_id))
        if user is None:
            try:
                user = await self.bot.fetch_user(int(user_id))
            except Exception:
                return False
        try:
            await user.send(embed=embed)
            return True
        except Exception:
            return False

    def _detect_ticket_customer(self, channel: discord.abc.GuildChannel, author: discord.Member) -> Optional[discord.Member]:
        if not isinstance(channel, discord.TextChannel):
            return None
        guild = channel.guild
        # 1. Check channel topic for user ID pattern like "(123456789012345678)"
        topic = channel.topic or ""
        for uid_str in re.findall(r"\b(\d{17,20})\b", topic):
            m = guild.get_member(int(uid_str))
            if m and not m.bot:
                return m
        # 2. Check pending_payments table if present
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT user_id FROM pending_payments WHERE channel_id = ? ORDER BY rowid DESC LIMIT 1",
                    (channel.id,),
                ).fetchone()
                if row and row["user_id"]:
                    m = guild.get_member(int(row["user_id"]))
                    if m and not m.bot:
                        return m
        except Exception:
            pass
        # 3. Check explicit member permission overwrites (non-staff customer)
        for target, ow in channel.overwrites.items():
            if isinstance(target, discord.Member) and not target.bot and target.id != author.id:
                if ow.view_channel is True and not _is_staff(self.bot, target):
                    return target
        return None

    # -------------------------------------------------------------------------
    # EMBED BUILDERS (100% mkbot 08.11.26 via core.ui_theme)
    # -------------------------------------------------------------------------
    def _build_warranty_card_embed(
        self,
        guild: Optional[discord.Guild],
        wrow: Dict[str, Any],
        *,
        title: str = "PHIẾU BẢO HÀNH ĐIỆN TỬ",
        headline: str = "Thông tin chi tiết phiếu bảo hành",
        color: Optional[int] = None,
        claims: Optional[List[Dict[str, Any]]] = None,
    ) -> discord.Embed:
        e_shield = resolve_ui_emoji(self.bot, guild, "shield")
        e_ship = resolve_ui_emoji(self.bot, guild, "ship")
        e_user = resolve_ui_emoji(self.bot, guild, "user")
        e_clock = resolve_ui_emoji(self.bot, guild, "clock")
        e_lich = resolve_ui_emoji(self.bot, guild, "lich")
        e_note = resolve_ui_emoji(self.bot, guild, "note")
        e_star = resolve_ui_emoji(self.bot, guild, "star")

        code = str(wrow["warranty_code"])
        st = str(wrow["status"] or "active")
        exp = int(wrow["expires_at"] or 0)
        purchased = int(wrow["purchased_at"] or 0)
        embed_color = color if color is not None else COLOR_DARK

        lines = [
            fmt_callout(headline, f"Mã bảo hành: {code}"),
            "",
            fmt_kv(e_shield, "Mã bảo hành", code),
            fmt_kv(e_user, "Khách hàng", f"<@{int(wrow['user_id'])}>", code=False),
            fmt_kv(e_ship, "Sản phẩm", wrow["product_name"]),
            fmt_kv(e_star, "Trạng thái", _status_badge(st), code=False),
            fmt_kv(e_lich, "Ngày kích hoạt", f"<t:{purchased}:d>", code=False),
            fmt_kv(e_clock, "Hạn bảo hành", f"<t:{exp}:F> (<t:{exp}:R>)", code=False),
            fmt_kv(e_clock, "Thời hạn", f"{int(wrow['duration_days'])} ngày"),
        ]
        if wrow.get("order_code"):
            lines.append(fmt_kv(e_note, "Mã đơn hàng", wrow["order_code"]))
        if wrow.get("terms_note"):
            lines.append(fmt_kv(e_note, "Ghi chú / Điều khoản", _truncate(wrow["terms_note"], 350), code=False))

        embed = build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title(title),
            description="\n".join(lines),
            color=embed_color,
            timestamp=True,
        )

        if claims is not None:
            if not claims:
                embed.add_field(
                    name=f"{e_note} Lịch sử yêu cầu bảo hành (0)",
                    value="> *Chưa có yêu cầu bảo hành nào.*",
                    inline=False,
                )
            else:
                hist_lines: List[str] = []
                for cl in claims[:8]:
                    cid = int(cl["id"])
                    cst = _claim_status_badge(cl["status"], int(cl.get("staff_id") or 0))
                    created_ts = int(cl["created_at"] or 0)
                    staff_part = f" · Staff: <@{int(cl['staff_id'])}>" if int(cl.get("staff_id") or 0) else ""
                    res_part = (
                        f"\n  └ *Kết quả:* {_truncate(cl['staff_resolution'], 120)}"
                        if cl.get("staff_resolution")
                        else ""
                    )
                    hist_lines.append(
                        f"**#{cid}** · {cst} · <t:{created_ts}:d>{staff_part}\n"
                        f"  └ *Lỗi:* {_truncate(cl['issue_description'], 120)}{res_part}"
                    )
                embed.add_field(
                    name=f"{e_note} Lịch sử yêu cầu bảo hành ({len(claims)})",
                    value=_truncate("\n".join(hist_lines), 1024),
                    inline=False,
                )
        return embed

    def _build_customer_list_embed(
        self,
        guild: Optional[discord.Guild],
        target_user: discord.abc.User,
        warranties: List[Dict[str, Any]],
    ) -> discord.Embed:
        e_shield = resolve_ui_emoji(self.bot, guild, "shield")
        e_clock = resolve_ui_emoji(self.bot, guild, "clock")
        e_note = resolve_ui_emoji(self.bot, guild, "note")
        e_arrow = resolve_ui_emoji(self.bot, guild, "arrow")

        if not warranties:
            desc = "\n".join([
                fmt_callout(
                    f"Xin chào {target_user.display_name}!",
                    "Bạn chưa có phiếu bảo hành nào được ghi nhận tại cơ sở này.",
                ),
                "",
                f"{e_arrow} Khi mua sản phẩm có bảo hành, Staff sẽ kích hoạt phiếu bảo hành gửi thẳng qua DM cho bạn.",
            ])
            return build_mk_embed(
                self.bot,
                guild,
                title=ornamental_title("PHIẾU BẢO HÀNH CỦA BẠN"),
                description=desc,
                color=COLOR_DARK,
                thumbnail_url=target_user.display_avatar.url,
                timestamp=True,
            )

        active_cnt = sum(1 for w in warranties if w["status"] == "active")
        proc_cnt = sum(1 for w in warranties if w["status"] == "processing")

        header = fmt_callout(
            f"Danh sách bảo hành của {target_user.display_name}",
            f"Tổng: {len(warranties)} phiếu · Còn hạn: {active_cnt} · Đang xử lý: {proc_cnt}",
        )
        embed = build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title("PHIẾU BẢO HÀNH CỦA BẠN"),
            description=header,
            color=COLOR_DARK,
            thumbnail_url=target_user.display_avatar.url,
            timestamp=True,
        )

        for w in warranties[:10]:
            code = str(w["warranty_code"])
            st_badge = _status_badge(w["status"])
            exp = int(w["expires_at"] or 0)
            ccount = int(w.get("claim_count") or 0)
            note_txt = _truncate(w.get("terms_note") or "", 110)
            val_lines = [
                f"{e_arrow} **Sản phẩm:** `{_truncate(w['product_name'], 80)}`",
                f"{e_clock} **Hạn:** <t:{exp}:R> (<t:{exp}:d>) · **Lần BH:** `{ccount}`",
            ]
            if w.get("order_code"):
                val_lines.append(f"{e_note} **Mã đơn:** `{w['order_code']}`")
            if note_txt:
                val_lines.append(f"{e_note} **Ghi chú:** {note_txt}")
            embed.add_field(
                name=f"{e_shield} `{code}` — {st_badge}",
                value="\n".join(val_lines),
                inline=False,
            )

        if len(warranties) > 10:
            embed.add_field(
                name="…",
                value=f"*Hiển thị 10/{len(warranties)} phiếu gần nhất. Dùng `/baohanh yeucau <mã_bh>` để gửi yêu cầu cụ thể.*",
                inline=False,
            )
        return embed

    def _build_staff_claim_embed(
        self,
        guild: Optional[discord.Guild],
        wrow: Dict[str, Any],
        claim: Dict[str, Any],
        *,
        color: int = COLOR_DARK,
        headline: str = "Có yêu cầu bảo hành mới cần xử lý!",
    ) -> discord.Embed:
        e_shield = resolve_ui_emoji(self.bot, guild, "shield")
        e_user = resolve_ui_emoji(self.bot, guild, "user")
        e_ship = resolve_ui_emoji(self.bot, guild, "ship")
        e_clock = resolve_ui_emoji(self.bot, guild, "clock")
        e_note = resolve_ui_emoji(self.bot, guild, "note")
        e_star = resolve_ui_emoji(self.bot, guild, "star")

        cid = int(claim["id"])
        staff_id = int(claim.get("staff_id") or 0)
        lines = [
            fmt_callout(headline, f"Yêu cầu #{cid} · Mã BH: {wrow['warranty_code']}"),
            "",
            fmt_kv(e_shield, "Mã bảo hành", wrow["warranty_code"]),
            fmt_kv(e_user, "Khách hàng", f"<@{int(wrow['user_id'])}> (`{int(wrow['user_id'])}`)", code=False),
            fmt_kv(e_ship, "Sản phẩm", wrow["product_name"]),
            fmt_kv(e_clock, "Hạn bảo hành", f"<t:{int(wrow['expires_at'])}:F> (<t:{int(wrow['expires_at'])}:R>)", code=False),
            fmt_kv(e_star, "Trạng thái yêu cầu", _claim_status_badge(claim["status"], staff_id), code=False),
            fmt_kv(e_user, "Staff phụ trách", f"<@{staff_id}>" if staff_id else "`Chưa tiếp nhận`", code=False),
        ]
        if wrow.get("order_code"):
            lines.append(fmt_kv(e_note, "Mã đơn hàng", wrow["order_code"]))
        if int(claim.get("ticket_channel_id") or 0):
            lines.append(fmt_kv(e_note, "Kênh hỗ trợ", f"<#{int(claim['ticket_channel_id'])}>", code=False))
        lines.append("")
        lines.append(f"**{e_note} Mô tả lỗi từ khách hàng:**\n>>> {_truncate(claim['issue_description'], 1200)}")
        if claim.get("staff_resolution"):
            lines.append(f"\n**{e_star} Ghi chú xử lý của Staff:**\n>>> {_truncate(claim['staff_resolution'], 800)}")

        return build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title(f"YÊU CẦU BẢO HÀNH #{cid}"),
            description="\n".join(lines),
            color=color,
            timestamp=True,
        )

    # -------------------------------------------------------------------------
    # CORE CLAIM WORKFLOW (USED BY SLASH, PREFIX, MODAL & BUTTONS)
    # -------------------------------------------------------------------------
    async def handle_open_claim_picker(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.bot, None, "Vui lòng dùng tính năng bảo hành trong server."),
                ephemeral=True,
            )
        warranties = self.get_user_warranties(interaction.guild.id, interaction.user.id)
        if not warranties:
            return await interaction.response.send_message(
                reply_warn(
                    self.bot,
                    interaction.guild,
                    "Bạn chưa có phiếu bảo hành nào trong hệ thống. Vui lòng liên hệ Staff nếu bạn đã mua hàng.",
                ),
                ephemeral=True,
            )

        now = int(time.time())
        eligible: List[Dict[str, Any]] = []
        ineligible_reasons: List[str] = []
        for w in warranties:
            code = str(w["warranty_code"])
            st = str(w["status"] or "").lower()
            exp = int(w["expires_at"] or 0)
            open_cnt = int(w.get("open_claims") or 0)
            if st == "void":
                ineligible_reasons.append(f"• `{code}` ({w['product_name']}): 🔴 Đã bị hủy hiệu lực.")
            elif st == "processing" or open_cnt > 0:
                ineligible_reasons.append(f"• `{code}` ({w['product_name']}): 🟡 Đang có yêu cầu bảo hành chờ Staff xử lý.")
            elif st == "expired" or now > exp:
                ineligible_reasons.append(f"• `{code}` ({w['product_name']}): ⚫ Đã hết hạn vào <t:{exp}:d>.")
            else:
                eligible.append(w)

        if not eligible:
            msg = "\n".join([
                reply_warn(self.bot, interaction.guild, "Hiện tại bạn không có phiếu bảo hành nào đủ điều kiện gửi yêu cầu:"),
                *ineligible_reasons[:10],
            ])
            return await interaction.response.send_message(msg, ephemeral=True)

        view = WarrantyClaimPickerView(self, eligible)
        embed = build_mk_embed(
            self.bot,
            interaction.guild,
            title=ornamental_title("CHỌN PHIẾU BẢO HÀNH"),
            description=(
                fmt_callout(
                    "Chọn sản phẩm cần bảo hành bên dưới",
                    f"Có {len(eligible)} phiếu đủ điều kiện bảo hành.",
                )
                + "\n\n*Sau khi chọn phiếu, biểu mẫu mô tả lỗi sẽ hiện ra để bạn điền thông tin cho Staff.*"
            ),
            color=COLOR_DARK,
        )
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    async def _create_claim_record_atomic(
        self,
        *,
        guild_id: int,
        user_id: int,
        warranty_code: str,
        issue_description: str,
        ticket_channel_id: int = 0,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Atomically validate eligibility, insert warranty_claims, and mark warranty as processing."""
        ok, reason, wrow = self.validate_claim_eligibility(guild_id, user_id, warranty_code)
        if not ok or not wrow:
            return False, reason, None, None

        now = int(time.time())
        code = str(wrow["warranty_code"])
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur_w = conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (code,)).fetchone()
            if not cur_w:
                conn.rollback()
                return False, "Không tìm thấy phiếu bảo hành.", None, None
            if cur_w["status"] == "void":
                conn.rollback()
                return False, f"Phiếu bảo hành `{code}` đã bị hủy hiệu lực.", None, None
            if cur_w["status"] == "processing":
                conn.rollback()
                return False, "Đơn này đang có yêu cầu bảo hành đang được xử lý, vui lòng chờ Staff phản hồi!", None, None
            if cur_w["status"] == "expired" or now > int(cur_w["expires_at"] or 0):
                conn.rollback()
                return False, f"Phiếu bảo hành `{code}` đã hết hạn vào <t:{int(cur_w['expires_at'])}:F>.", None, None
            open_cl = conn.execute(
                "SELECT id FROM warranty_claims WHERE warranty_code = ? AND status IN ('processing', 'accepted') LIMIT 1",
                (code,),
            ).fetchone()
            if open_cl:
                conn.rollback()
                return False, "Đơn này đang có yêu cầu bảo hành đang được xử lý, vui lòng chờ Staff phản hồi!", None, None

            cur = conn.execute(
                """
                INSERT INTO warranty_claims (
                    warranty_code, guild_id, user_id, ticket_channel_id,
                    issue_description, status, staff_id, staff_resolution,
                    created_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, 'processing', 0, '', ?, 0)
                """,
                (
                    code,
                    int(guild_id),
                    int(user_id),
                    int(ticket_channel_id),
                    str(issue_description).strip()[:2000],
                    now,
                ),
            )
            claim_id = int(cur.lastrowid)
            conn.execute(
                "UPDATE warranties SET status = 'processing', updated_at = ? WHERE warranty_code = ?",
                (now, code),
            )
            conn.commit()
            claim_row = dict(conn.execute("SELECT * FROM warranty_claims WHERE id = ?", (claim_id,)).fetchone())
            updated_w = dict(conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (code,)).fetchone())
            return True, "", updated_w, claim_row

    async def _find_or_create_support_channel(
        self,
        interaction: discord.Interaction,
        wrow: Dict[str, Any],
        issue_description: str,
    ) -> Tuple[Optional[discord.TextChannel], bool]:
        """
        Returns (target_channel, helper_already_replied_to_interaction).
        - Inside an existing ticket channel -> reuses it directly.
        - Otherwise -> invokes bot.mk_helpers['create_store_ticket_channel'] if available,
          else falls back to warranty_log_channel_id / ticket_log_channel_id / current channel.
        """
        guild = interaction.guild
        cur_ch = interaction.channel
        if isinstance(cur_ch, discord.TextChannel) and _is_ticket_channel(cur_ch):
            return cur_ch, False

        helpers = getattr(self.bot, "mk_helpers", None) or {}
        create_ticket_fn = helpers.get("create_store_ticket_channel")
        if guild is not None and callable(create_ticket_fn):
            before_ids = {ch.id for ch in guild.text_channels}
            try:
                res = await create_ticket_fn(
                    interaction=interaction,
                    category_name=f"Bảo Hành {wrow['warranty_code']}",
                    duration_name=_truncate(str(wrow["product_name"]), 80),
                    extra_note=_truncate(issue_description, 500),
                    ticket_type="ask",
                )
                created_ch: Optional[discord.TextChannel] = res if isinstance(res, discord.TextChannel) else None
                if created_ch is None:
                    # Locate newly created channel for this user
                    uid_str = str(interaction.user.id)
                    new_channels = [ch for ch in guild.text_channels if ch.id not in before_ids]
                    for ch in new_channels:
                        if uid_str in (ch.topic or ""):
                            created_ch = ch
                            break
                    if created_ch is None and new_channels:
                        created_ch = new_channels[-1]
                if created_ch is None:
                    try:
                        with self._connect() as conn:
                            prow = conn.execute(
                                "SELECT channel_id FROM pending_payments WHERE guild_id = ? AND user_id = ? ORDER BY rowid DESC LIMIT 1",
                                (guild.id, interaction.user.id),
                            ).fetchone()
                            if prow and prow["channel_id"]:
                                ch_obj = guild.get_channel(int(prow["channel_id"]))
                                if isinstance(ch_obj, discord.TextChannel):
                                    created_ch = ch_obj
                    except Exception:
                        pass
                if created_ch is not None:
                    return created_ch, True
            except Exception as e:
                print(f"⚠️ [Warranty] Không thể tự tạo ticket qua create_store_ticket_channel: {e}")

        log_ch = self._get_warranty_log_channel(guild)
        if log_ch is not None:
            return log_ch, False
        if isinstance(cur_ch, discord.TextChannel):
            return cur_ch, False
        return None, False

    async def submit_warranty_claim(
        self,
        interaction: discord.Interaction,
        warranty_code: str,
        issue_description: str,
    ) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.bot, None, "Chỉ sử dụng lệnh này trong server."),
                ephemeral=True,
            )

        ok, reason, wrow, claim = await self._create_claim_record_atomic(
            guild_id=interaction.guild.id,
            user_id=interaction.user.id,
            warranty_code=warranty_code,
            issue_description=issue_description,
            ticket_channel_id=interaction.channel.id if isinstance(interaction.channel, discord.TextChannel) else 0,
        )
        if not ok or not wrow or not claim:
            if not interaction.response.is_done():
                await interaction.response.send_message(reply_err(self.bot, interaction.guild, reason), ephemeral=True)
            else:
                await interaction.followup.send(reply_err(self.bot, interaction.guild, reason), ephemeral=True)
            return

        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

        target_ch, helper_replied = await self._find_or_create_support_channel(
            interaction, wrow, issue_description
        )
        claim_id = int(claim["id"])
        if target_ch is not None and target_ch.id != int(claim.get("ticket_channel_id") or 0):
            with self._connect() as conn:
                conn.execute(
                    "UPDATE warranty_claims SET ticket_channel_id = ? WHERE id = ?",
                    (target_ch.id, claim_id),
                )
                conn.commit()
            claim["ticket_channel_id"] = target_ch.id

        staff_embed = self._build_staff_claim_embed(interaction.guild, wrow, claim)
        staff_view = build_staff_action_view(claim_id, accepted=False, disabled_all=False)

        posted_target = False
        if target_ch is not None:
            try:
                await target_ch.send(
                    content=f"🛡️ Yêu cầu bảo hành mới từ {interaction.user.mention} · Mã `{wrow['warranty_code']}`",
                    embed=staff_embed,
                    view=staff_view,
                )
                posted_target = True
            except Exception as e:
                print(f"⚠️ [Warranty] Không thể gửi Staff Action Embed vào #{target_ch.id}: {e}")

        # Mirror to warranty_log_channel if different from target_ch
        await self._send_warranty_log(
            interaction.guild,
            staff_embed,
            skip_channel_id=target_ch.id if (target_ch and posted_target) else 0,
        )

        ch_hint = f" tại {target_ch.mention}" if target_ch else ""
        confirm_msg = reply_ok(
            self.bot,
            interaction.guild,
            f"Đã gửi yêu cầu bảo hành **#{claim_id}** cho mã `{wrow['warranty_code']}` (`{wrow['product_name']}`){ch_hint}. Vui lòng chờ Staff tiếp nhận và hỗ trợ!",
        )
        await interaction.followup.send(confirm_msg, ephemeral=True)

    async def process_staff_claim_action(
        self,
        *,
        guild: Optional[discord.Guild],
        claim_id: int,
        staff: discord.abc.User,
        action: str,
        note: str = "",
        source_message: Optional[discord.Message] = None,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """
        Shared core workflow for accept / complete / reject used by BOTH
        Staff Action Buttons and `/baohanh-admin xuly`!
        """
        now = int(time.time())
        action_norm = str(action or "").strip().lower()
        if action_norm in ("tiepnhan", "accept"):
            action_norm = "accept"
        elif action_norm in ("hoantat", "complete", "done"):
            action_norm = "complete"
        elif action_norm in ("tuchoi", "reject", "deny"):
            action_norm = "reject"
        else:
            return False, "Hành động không hợp lệ (chỉ nhận `tiepnhan`, `hoantat`, `tuchoi`).", None, None

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            claim_row = conn.execute("SELECT * FROM warranty_claims WHERE id = ?", (int(claim_id),)).fetchone()
            if not claim_row:
                conn.rollback()
                return False, f"Không tìm thấy yêu cầu bảo hành `#{claim_id}`.", None, None
            claim = dict(claim_row)
            w_row = conn.execute(
                "SELECT * FROM warranties WHERE warranty_code = ?",
                (claim["warranty_code"],),
            ).fetchone()
            if not w_row:
                conn.rollback()
                return False, f"Không tìm thấy phiếu bảo hành `{claim['warranty_code']}`.", None, None
            wrow = dict(w_row)

            if str(claim["status"]).lower() not in OPEN_CLAIM_STATUSES:
                conn.rollback()
                return (
                    False,
                    f"Yêu cầu bảo hành `#{claim_id}` đã được xử lý trước đó (`{claim['status']}`).",
                    wrow,
                    claim,
                )

            if action_norm == "accept":
                res_text = note.strip() or (claim.get("staff_resolution") or "Staff đã tiếp nhận xử lý")
                conn.execute(
                    """
                    UPDATE warranty_claims
                    SET staff_id = ?, staff_resolution = ?
                    WHERE id = ?
                    """,
                    (int(staff.id), res_text[:1000], int(claim_id)),
                )
                conn.commit()
                claim["staff_id"] = int(staff.id)
                claim["staff_resolution"] = res_text[:1000]
            elif action_norm == "complete":
                res_text = note.strip() or "Đã bảo hành thành công."
                new_w_status = "active" if int(wrow["expires_at"]) > now else "completed"
                conn.execute(
                    """
                    UPDATE warranty_claims
                    SET status = 'completed', staff_id = ?, staff_resolution = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (int(staff.id), res_text[:1000], now, int(claim_id)),
                )
                conn.execute(
                    "UPDATE warranties SET status = ?, updated_at = ? WHERE warranty_code = ?",
                    (new_w_status, now, wrow["warranty_code"]),
                )
                conn.commit()
                claim["status"] = "completed"
                claim["staff_id"] = int(staff.id)
                claim["staff_resolution"] = res_text[:1000]
                claim["resolved_at"] = now
                wrow["status"] = new_w_status
            else:  # reject
                res_text = note.strip() or "Yêu cầu không đạt điều kiện bảo hành."
                new_w_status = "active" if int(wrow["expires_at"]) > now else "expired"
                conn.execute(
                    """
                    UPDATE warranty_claims
                    SET status = 'rejected', staff_id = ?, staff_resolution = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (int(staff.id), res_text[:1000], now, int(claim_id)),
                )
                conn.execute(
                    "UPDATE warranties SET status = ?, updated_at = ? WHERE warranty_code = ?",
                    (new_w_status, now, wrow["warranty_code"]),
                )
                conn.commit()
                claim["status"] = "rejected"
                claim["staff_id"] = int(staff.id)
                claim["staff_resolution"] = res_text[:1000]
                claim["resolved_at"] = now
                wrow["status"] = new_w_status

        # Update original staff action embed message if available
        if action_norm == "accept":
            updated_embed = self._build_staff_claim_embed(
                guild,
                wrow,
                claim,
                color=COLOR_WARNING,
                headline=f"{staff.display_name} đã tiếp nhận yêu cầu bảo hành!",
            )
            updated_view = build_staff_action_view(int(claim_id), accepted=True, disabled_all=False)
        elif action_norm == "complete":
            updated_embed = self._build_staff_claim_embed(
                guild,
                wrow,
                claim,
                color=COLOR_SUCCESS,
                headline="Yêu cầu bảo hành đã được hoàn tất!",
            )
            updated_view = build_staff_action_view(int(claim_id), accepted=True, disabled_all=True)
        else:
            updated_embed = self._build_staff_claim_embed(
                guild,
                wrow,
                claim,
                color=COLOR_DANGER,
                headline="Yêu cầu bảo hành đã bị từ chối.",
            )
            updated_view = build_staff_action_view(int(claim_id), accepted=True, disabled_all=True)

        if source_message is not None:
            try:
                await source_message.edit(embed=updated_embed, view=updated_view)
            except Exception as e:
                print(f"⚠️ [Warranty] Không thể cập nhật tin nhắn Staff Action: {e}")

        # Notify customer via DM on complete / reject (and optional info on accept)
        dm_ok = False
        if action_norm in ("complete", "reject"):
            e_shield = resolve_ui_emoji(self.bot, guild, "shield")
            e_ship = resolve_ui_emoji(self.bot, guild, "ship")
            e_note = resolve_ui_emoji(self.bot, guild, "note")
            e_clock = resolve_ui_emoji(self.bot, guild, "clock")
            e_star = resolve_ui_emoji(self.bot, guild, "star")
            is_ok = action_norm == "complete"
            dm_embed = build_mk_embed(
                self.bot,
                guild,
                title=ornamental_title("HOÀN TẤT BẢO HÀNH" if is_ok else "TỪ CHỐI YÊU CẦU BẢO HÀNH"),
                description="\n".join([
                    fmt_callout(
                        "Yêu cầu bảo hành của bạn đã được xử lý xong!" if is_ok else "Yêu cầu bảo hành của bạn bị từ chối.",
                        f"Mã bảo hành: {wrow['warranty_code']} · Yêu cầu #{claim_id}",
                    ),
                    "",
                    fmt_kv(e_shield, "Mã bảo hành", wrow["warranty_code"]),
                    fmt_kv(e_ship, "Sản phẩm", wrow["product_name"]),
                    fmt_kv(e_star, "Trạng thái phiếu", _status_badge(wrow["status"]), code=False),
                    fmt_kv(e_clock, "Hạn còn lại", f"<t:{int(wrow['expires_at'])}:R>", code=False),
                    fmt_kv(e_note, "Kết quả từ Staff" if is_ok else "Lý do từ chối", claim["staff_resolution"], code=False),
                ]),
                color=COLOR_SUCCESS if is_ok else COLOR_DANGER,
                timestamp=True,
            )
            dm_ok = await self._dm_user(int(wrow["user_id"]), dm_embed, guild=guild)
        elif action_norm == "accept":
            dm_embed = build_mk_embed(
                self.bot,
                guild,
                title=ornamental_title("ĐÃ TIẾP NHẬN BẢO HÀNH"),
                description=fmt_callout(
                    f"Staff {staff.display_name} đã tiếp nhận yêu cầu #{claim_id} của bạn!",
                    f"Mã bảo hành: {wrow['warranty_code']} · {wrow['product_name']}",
                ),
                color=COLOR_DARK,
                timestamp=True,
            )
            dm_ok = await self._dm_user(int(wrow["user_id"]), dm_embed, guild=guild)

        # Log to warranty_log_channel_id
        skip_id = source_message.channel.id if source_message is not None else 0
        await self._send_warranty_log(guild, updated_embed, skip_channel_id=skip_id)

        dm_note = " (Đã gửi DM cho khách)" if dm_ok else " (Khách tắt DM)"
        if action_norm == "accept":
            return True, f"Đã tiếp nhận yêu cầu bảo hành **#{claim_id}** (`{wrow['warranty_code']}`).{dm_note}", wrow, claim
        if action_norm == "complete":
            return True, f"Đã hoàn tất yêu cầu bảo hành **#{claim_id}** (`{wrow['warranty_code']}`). Trạng thái phiếu: {_status_badge(wrow['status'])}.{dm_note}", wrow, claim
        return True, f"Đã từ chối yêu cầu bảo hành **#{claim_id}** (`{wrow['warranty_code']}`). Trạng thái phiếu: {_status_badge(wrow['status'])}.{dm_note}", wrow, claim

    async def handle_staff_resolution_submit(
        self,
        *,
        interaction: discord.Interaction,
        claim_id: int,
        action: str,
        note: str,
        source_message: Optional[discord.Message],
    ) -> None:
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được xử lý yêu cầu bảo hành."),
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True)
        ok, msg, _, _ = await self.process_staff_claim_action(
            guild=interaction.guild,
            claim_id=claim_id,
            staff=interaction.user,
            action=action,
            note=note,
            source_message=source_message,
        )
        if ok:
            await interaction.followup.send(reply_ok(self.bot, interaction.guild, msg), ephemeral=True)
        else:
            await interaction.followup.send(reply_err(self.bot, interaction.guild, msg), ephemeral=True)

    # -------------------------------------------------------------------------
    # PERSISTENT STAFF BUTTON LISTENER (on_interaction)
    # -------------------------------------------------------------------------
    @commands.Cog.listener("on_interaction")
    async def on_warranty_interaction(self, interaction: discord.Interaction) -> None:
        if interaction.type != discord.InteractionType.component:
            return
        data = interaction.data or {}
        cid = str(data.get("custom_id") or "")
        if not cid.startswith(("warranty:staff_accept:", "warranty:staff_complete:", "warranty:staff_reject:")):
            return

        parts = cid.split(":")
        if len(parts) != 3 or not parts[2].isdigit():
            return
        action_key = parts[1]
        claim_id = int(parts[2])

        if not _is_staff(self.bot, interaction.user):
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới có quyền thao tác xử lý bảo hành."),
                    ephemeral=True,
                )
            return

        claim = self.get_claim_by_id(claim_id)
        if not claim:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    reply_err(self.bot, interaction.guild, f"Không tìm thấy yêu cầu bảo hành `#{claim_id}`."),
                    ephemeral=True,
                )
            return

        if str(claim["status"]).lower() not in OPEN_CLAIM_STATUSES:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    reply_warn(
                        self.bot,
                        interaction.guild,
                        f"Yêu cầu bảo hành `#{claim_id}` đã được xử lý trước đó (`{claim['status']}`).",
                    ),
                    ephemeral=True,
                )
            return

        if action_key == "staff_accept":
            await interaction.response.defer(ephemeral=True)
            ok, msg, _, _ = await self.process_staff_claim_action(
                guild=interaction.guild,
                claim_id=claim_id,
                staff=interaction.user,
                action="accept",
                note="",
                source_message=interaction.message,
            )
            if ok:
                await interaction.followup.send(reply_ok(self.bot, interaction.guild, msg), ephemeral=True)
            else:
                await interaction.followup.send(reply_err(self.bot, interaction.guild, msg), ephemeral=True)
        elif action_key == "staff_complete":
            await interaction.response.send_modal(
                WarrantyResolutionModal(self, claim_id, action="complete", source_message=interaction.message)
            )
        elif action_key == "staff_reject":
            await interaction.response.send_modal(
                WarrantyResolutionModal(self, claim_id, action="reject", source_message=interaction.message)
            )

    # -------------------------------------------------------------------------
    # CUSTOMER SLASH COMMANDS (/baohanh)
    # -------------------------------------------------------------------------
    @baohanh_group.command(name="tracuu", description="Xem danh sách phiếu bảo hành của bạn")
    async def slash_bh_tracuu(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.bot, None, "Vui lòng dùng lệnh này trong server."),
                ephemeral=True,
            )
        warranties = self.get_user_warranties(interaction.guild.id, interaction.user.id)
        embed = self._build_customer_list_embed(interaction.guild, interaction.user, warranties)
        await interaction.response.send_message(
            embed=embed,
            view=WarrantyLookupView(self),
            ephemeral=True,
        )

    @baohanh_group.command(name="yeucau", description="Gửi yêu cầu bảo hành sản phẩm")
    @app_commands.describe(ma_bh="Mã phiếu bảo hành (bỏ trống để chọn từ danh sách phiếu còn hạn)")
    async def slash_bh_yeucau(self, interaction: discord.Interaction, ma_bh: Optional[str] = None):
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.bot, None, "Vui lòng dùng lệnh này trong server."),
                ephemeral=True,
            )
        if not ma_bh or not ma_bh.strip():
            return await self.handle_open_claim_picker(interaction)

        ok, reason, wrow = self.validate_claim_eligibility(interaction.guild.id, interaction.user.id, ma_bh.strip())
        if not ok or not wrow:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, reason),
                ephemeral=True,
            )
        await interaction.response.send_modal(WarrantyClaimModal(self, wrow))

    # -------------------------------------------------------------------------
    # ADMIN/STAFF SLASH COMMANDS (/baohanh-admin)
    # -------------------------------------------------------------------------
    @baohanh_admin_group.command(name="tao", description="Tạo & kích hoạt phiếu bảo hành mới cho khách")
    @app_commands.describe(
        user="Khách hàng nhận phiếu bảo hành",
        san_pham="Tên sản phẩm / dịch vụ",
        thoi_han="Thời hạn bảo hành (VD: 30d, 3th, 6m, 1y hoặc 31/12/2026)",
        ma_don="Mã đơn hàng / Bill (tùy chọn)",
        ghi_chu="Điều khoản / ghi chú bảo hành (tùy chọn)",
    )
    async def slash_admin_tao(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        san_pham: str,
        thoi_han: str,
        ma_don: Optional[str] = None,
        ghi_chu: Optional[str] = None,
    ):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được tạo phiếu bảo hành."),
                ephemeral=True,
            )
        try:
            seconds, human_dur = parse_duration_extended(thoi_han, prefer_months=True)
        except ValueError as e:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, str(e), example="`30d`, `3th`, `6m`, `1y`"),
                ephemeral=True,
            )

        await interaction.response.defer()
        wrow = self.create_warranty_record(
            guild_id=interaction.guild.id,
            user_id=user.id,
            product_name=san_pham,
            duration_seconds=seconds,
            order_code=ma_don or "",
            terms_note=ghi_chu or "",
            created_by=interaction.user.id,
        )

        dm_embed = self._build_warranty_card_embed(
            interaction.guild,
            wrow,
            title="KÍCH HOẠT BẢO HÀNH THÀNH CÔNG",
            headline=f"Cảm ơn bạn đã tin tưởng! Phiếu bảo hành ({human_dur}) đã được kích hoạt.",
            color=COLOR_DARK,
        )
        dm_embed.add_field(
            name="💡 Cách gửi yêu cầu bảo hành",
            value="Gõ `/baohanh tracuu` hoặc `.bh` tại server để xem phiếu và bấm **🛡️ Gửi Yêu Cầu Bảo Hành** khi cần hỗ trợ.",
            inline=False,
        )
        dm_ok = await self._dm_user(user.id, dm_embed, guild=interaction.guild)

        card_embed = self._build_warranty_card_embed(
            interaction.guild,
            wrow,
            title="ĐÃ TẠO PHIẾU BẢO HÀNH",
            headline=f"Tạo bởi {interaction.user.display_name} · Thời hạn: {human_dur}",
            color=COLOR_SUCCESS,
        )
        card_embed.add_field(
            name="📬 Thông báo khách hàng",
            value="✅ Đã gửi thẻ bảo hành qua DM." if dm_ok else "⚠️ Khách đang tắt DM — đã lưu phiếu trên hệ thống.",
            inline=False,
        )
        await interaction.followup.send(content=user.mention, embed=card_embed)
        await self._send_warranty_log(
            interaction.guild,
            card_embed,
            skip_channel_id=interaction.channel.id if interaction.channel else 0,
        )

    @baohanh_admin_group.command(name="tracuu", description="Tra cứu nhanh phiếu bảo hành theo mã hoặc khách hàng")
    @app_commands.describe(
        ma_bh="Mã bảo hành cần xem chi tiết + lịch sử yêu cầu",
        user="Khách hàng cần tra cứu tất cả phiếu",
    )
    async def slash_admin_tracuu(
        self,
        interaction: discord.Interaction,
        ma_bh: Optional[str] = None,
        user: Optional[discord.Member] = None,
    ):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được dùng lệnh này."),
                ephemeral=True,
            )

        if ma_bh and ma_bh.strip():
            wrow = self.get_warranty_in_scope(interaction.guild.id, ma_bh.strip())
            if not wrow:
                return await interaction.response.send_message(
                    reply_err(self.bot, interaction.guild, f"Không tìm thấy mã bảo hành `{ma_bh.strip().upper()}`."),
                    ephemeral=True,
                )
            claims = self.get_warranty_claims(wrow["warranty_code"])
            embed = self._build_warranty_card_embed(
                interaction.guild,
                wrow,
                title="TRA CỨU PHIẾU BẢO HÀNH",
                headline=f"Chi tiết & lịch sử yêu cầu ({len(claims)} lần)",
                claims=claims,
            )
            return await interaction.response.send_message(embed=embed, ephemeral=True)

        if user is not None:
            warranties = self.get_user_warranties(interaction.guild.id, user.id)
            embed = self._build_customer_list_embed(interaction.guild, user, warranties)
            return await interaction.response.send_message(embed=embed, ephemeral=True)

        # List recent warranties in this scope
        self.sync_expired_warranties()
        where_sql, params = self._scope_where_clause(interaction.guild.id, alias="w")
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT w.*,
                       (SELECT COUNT(*) FROM warranty_claims wc WHERE wc.warranty_code = w.warranty_code) AS claim_count
                FROM warranties w
                WHERE {where_sql}
                ORDER BY CASE w.status WHEN 'processing' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, w.updated_at DESC
                LIMIT 12
                """,
                params,
            ).fetchall()
        if not rows:
            return await interaction.response.send_message(
                reply_warn(self.bot, interaction.guild, "Chưa có phiếu bảo hành nào trong phạm vi server/cơ sở này."),
                ephemeral=True,
            )
        lines: List[str] = []
        for r in rows:
            lines.append(
                f"• `{r['warranty_code']}` · {_status_badge(r['status'])} · <@{int(r['user_id'])}> · "
                f"`{_truncate(r['product_name'], 35)}` · Hạn <t:{int(r['expires_at'])}:R> · BH: `{int(r['claim_count'])}`"
            )
        embed = build_mk_embed(
            self.bot,
            interaction.guild,
            title=ornamental_title("DANH SÁCH BẢO HÀNH GẦN ĐÂY"),
            description=fmt_callout("Tổng hợp phiếu bảo hành", f"Hiển thị {len(rows)} phiếu gần nhất") + "\n\n" + "\n".join(lines),
            color=COLOR_DARK,
            timestamp=True,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @baohanh_admin_group.command(name="sua", description="Chỉnh sửa thông tin phiếu bảo hành")
    @app_commands.describe(
        ma_bh="Mã bảo hành cần sửa",
        san_pham="Tên sản phẩm mới (tùy chọn)",
        ghi_chu="Ghi chú / điều khoản mới (tùy chọn)",
        trang_thai="Trạng thái mới (tùy chọn)",
    )
    @app_commands.choices(
        trang_thai=[
            app_commands.Choice(name="🟢 Còn hạn (active)", value="active"),
            app_commands.Choice(name="🟡 Đang xử lý (processing)", value="processing"),
            app_commands.Choice(name="✅ Đã bảo hành (completed)", value="completed"),
            app_commands.Choice(name="⚫ Hết hạn (expired)", value="expired"),
            app_commands.Choice(name="🔴 Đã hủy (void)", value="void"),
        ]
    )
    async def slash_admin_sua(
        self,
        interaction: discord.Interaction,
        ma_bh: str,
        san_pham: Optional[str] = None,
        ghi_chu: Optional[str] = None,
        trang_thai: Optional[str] = None,
    ):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được sửa phiếu bảo hành."),
                ephemeral=True,
            )
        wrow = self.get_warranty_in_scope(interaction.guild.id, ma_bh)
        if not wrow:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Không tìm thấy mã bảo hành `{ma_bh.strip().upper()}`."),
                ephemeral=True,
            )

        updates: Dict[str, Any] = {}
        if san_pham is not None and san_pham.strip():
            updates["product_name"] = san_pham.strip()[:200]
        if ghi_chu is not None:
            updates["terms_note"] = ghi_chu.strip()[:500]
        if trang_thai is not None and trang_thai in WARRANTY_STATUS_META:
            updates["status"] = trang_thai

        if not updates:
            return await interaction.response.send_message(
                reply_warn(self.bot, interaction.guild, "Vui lòng nhập ít nhất 1 trường cần thay đổi (`san_pham`, `ghi_chu`, `trang_thai`)."),
                ephemeral=True,
            )

        now = int(time.time())
        set_sql = ", ".join(f"{k} = ?" for k in updates.keys()) + ", updated_at = ?"
        with self._connect() as conn:
            conn.execute(
                f"UPDATE warranties SET {set_sql} WHERE warranty_code = ?",
                [*updates.values(), now, wrow["warranty_code"]],
            )
            conn.commit()
            updated = dict(
                conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (wrow["warranty_code"],)).fetchone()
            )

        embed = self._build_warranty_card_embed(
            interaction.guild,
            updated,
            title="CẬP NHẬT PHIẾU BẢO HÀNH",
            headline=f"Đã chỉnh sửa bởi {interaction.user.display_name}",
            color=COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed)
        await self._send_warranty_log(
            interaction.guild,
            embed,
            skip_channel_id=interaction.channel.id if interaction.channel else 0,
        )

    @baohanh_admin_group.command(name="giahan", description="Gia hạn thêm thời gian bảo hành cho phiếu")
    @app_commands.describe(
        ma_bh="Mã bảo hành cần gia hạn",
        them_thoi_han="Thời gian cộng thêm (VD: 15d, 1th, 3m, 1y)",
    )
    async def slash_admin_giahan(
        self,
        interaction: discord.Interaction,
        ma_bh: str,
        them_thoi_han: str,
    ):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được gia hạn phiếu bảo hành."),
                ephemeral=True,
            )
        wrow = self.get_warranty_in_scope(interaction.guild.id, ma_bh)
        if not wrow:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Không tìm thấy mã bảo hành `{ma_bh.strip().upper()}`."),
                ephemeral=True,
            )
        if str(wrow["status"]).lower() == "void":
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Phiếu `{wrow['warranty_code']}` đã bị hủy hiệu lực (`void`), không thể gia hạn trực tiếp."),
                ephemeral=True,
            )
        try:
            seconds, human_dur = parse_duration_extended(them_thoi_han, prefer_months=True)
        except ValueError as e:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, str(e), example="`15d`, `1th`, `3m`"),
                ephemeral=True,
            )

        await interaction.response.defer()
        now = int(time.time())
        added_days = max(1, (seconds + 86399) // 86400)
        base_ts = max(now, int(wrow["expires_at"] or 0))
        new_exp = base_ts + seconds
        new_dur = int(wrow["duration_days"] or 0) + added_days
        new_status = "active" if str(wrow["status"]).lower() in ("expired", "completed", "active") else wrow["status"]

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE warranties
                SET expires_at = ?, duration_days = ?, status = ?, updated_at = ?
                WHERE warranty_code = ?
                """,
                (new_exp, new_dur, new_status, now, wrow["warranty_code"]),
            )
            conn.commit()
            updated = dict(
                conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (wrow["warranty_code"],)).fetchone()
            )

        dm_embed = self._build_warranty_card_embed(
            interaction.guild,
            updated,
            title="GIA HẠN BẢO HÀNH THÀNH CÔNG",
            headline=f"Phiếu bảo hành của bạn vừa được cộng thêm {human_dur}!",
            color=COLOR_SUCCESS,
        )
        dm_ok = await self._dm_user(int(updated["user_id"]), dm_embed, guild=interaction.guild)

        resp_embed = self._build_warranty_card_embed(
            interaction.guild,
            updated,
            title="ĐÃ GIA HẠN BẢO HÀNH",
            headline=f"Cộng thêm {human_dur} bởi {interaction.user.display_name}",
            color=COLOR_SUCCESS,
        )
        resp_embed.add_field(
            name="📬 Thông báo DM",
            value="✅ Đã gửi thông báo gia hạn qua DM." if dm_ok else "⚠️ Khách đang tắt DM.",
            inline=False,
        )
        await interaction.followup.send(embed=resp_embed)
        await self._send_warranty_log(
            interaction.guild,
            resp_embed,
            skip_channel_id=interaction.channel.id if interaction.channel else 0,
        )

    @baohanh_admin_group.command(name="huy", description="Hủy hiệu lực phiếu bảo hành (void)")
    @app_commands.describe(ma_bh="Mã bảo hành cần hủy", ly_do="Lý do hủy phiếu bảo hành")
    async def slash_admin_huy(self, interaction: discord.Interaction, ma_bh: str, ly_do: str):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được hủy phiếu bảo hành."),
                ephemeral=True,
            )
        wrow = self.get_warranty_in_scope(interaction.guild.id, ma_bh)
        if not wrow:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Không tìm thấy mã bảo hành `{ma_bh.strip().upper()}`."),
                ephemeral=True,
            )

        await interaction.response.defer()
        now = int(time.time())
        reason = ly_do.strip()[:300]
        old_note = str(wrow.get("terms_note") or "").strip()
        new_note = f"{old_note} | Hủy BH: {reason}".strip(" |")[:500]
        with self._connect() as conn:
            conn.execute(
                "UPDATE warranties SET status = 'void', terms_note = ?, updated_at = ? WHERE warranty_code = ?",
                (new_note, now, wrow["warranty_code"]),
            )
            conn.execute(
                """
                UPDATE warranty_claims
                SET status = 'rejected', staff_id = ?, staff_resolution = ?, resolved_at = ?
                WHERE warranty_code = ? AND status IN ('processing', 'accepted')
                """,
                (interaction.user.id, f"Phiếu bảo hành đã bị hủy: {reason}", now, wrow["warranty_code"]),
            )
            conn.commit()
            updated = dict(
                conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (wrow["warranty_code"],)).fetchone()
            )

        dm_embed = self._build_warranty_card_embed(
            interaction.guild,
            updated,
            title="THÔNG BÁO HỦY PHIẾU BẢO HÀNH",
            headline=f"Lý do: {reason}",
            color=COLOR_DANGER,
        )
        dm_ok = await self._dm_user(int(updated["user_id"]), dm_embed, guild=interaction.guild)

        resp_embed = self._build_warranty_card_embed(
            interaction.guild,
            updated,
            title="ĐÃ HỦY PHIẾU BẢO HÀNH",
            headline=f"Thực hiện bởi {interaction.user.display_name} · Lý do: {reason}",
            color=COLOR_DANGER,
        )
        resp_embed.add_field(
            name="📬 Thông báo DM",
            value="✅ Đã gửi thông báo cho khách qua DM." if dm_ok else "⚠️ Khách đang tắt DM.",
            inline=False,
        )
        await interaction.followup.send(embed=resp_embed)
        await self._send_warranty_log(
            interaction.guild,
            resp_embed,
            skip_channel_id=interaction.channel.id if interaction.channel else 0,
        )

    @baohanh_admin_group.command(name="xuly", description="Xử lý yêu cầu bảo hành đang mở của một mã bảo hành")
    @app_commands.describe(
        ma_bh="Mã bảo hành có yêu cầu đang mở",
        hanh_dong="Hành động xử lý",
        ghi_chu="Ghi chú kết quả hoặc lý do từ chối",
    )
    @app_commands.choices(
        hanh_dong=[
            app_commands.Choice(name="🔧 Tiếp nhận", value="tiepnhan"),
            app_commands.Choice(name="✅ Đã bảo hành xong (Hoàn tất)", value="hoantat"),
            app_commands.Choice(name="❌ Từ chối", value="tuchoi"),
        ]
    )
    async def slash_admin_xuly(
        self,
        interaction: discord.Interaction,
        ma_bh: str,
        hanh_dong: str,
        ghi_chu: str,
    ):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_staff(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff/Admin mới được xử lý yêu cầu bảo hành."),
                ephemeral=True,
            )
        wrow = self.get_warranty_in_scope(interaction.guild.id, ma_bh)
        if not wrow:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Không tìm thấy mã bảo hành `{ma_bh.strip().upper()}`."),
                ephemeral=True,
            )
        with self._connect() as conn:
            open_cl = conn.execute(
                """
                SELECT id FROM warranty_claims
                WHERE warranty_code = ? AND status IN ('processing', 'accepted')
                ORDER BY id DESC LIMIT 1
                """,
                (wrow["warranty_code"],),
            ).fetchone()
        if not open_cl:
            return await interaction.response.send_message(
                reply_warn(
                    self.bot,
                    interaction.guild,
                    f"Phiếu `{wrow['warranty_code']}` hiện không có yêu cầu bảo hành nào đang chờ xử lý.",
                ),
                ephemeral=True,
            )

        await interaction.response.defer()
        ok, msg, _, _ = await self.process_staff_claim_action(
            guild=interaction.guild,
            claim_id=int(open_cl["id"]),
            staff=interaction.user,
            action=hanh_dong,
            note=ghi_chu,
        )
        if ok:
            await interaction.followup.send(reply_ok(self.bot, interaction.guild, msg))
        else:
            await interaction.followup.send(reply_err(self.bot, interaction.guild, msg))

    @baohanh_admin_group.command(name="setlog", description="Đặt kênh nhận log bảo hành cho cơ sở này")
    @app_commands.describe(channel="Kênh nhận log sự kiện bảo hành")
    async def slash_admin_setlog(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if not interaction.guild:
            return await interaction.response.send_message(reply_err(self.bot, None, "Chỉ dùng trong server."), ephemeral=True)
        if not _is_admin(self.bot, interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin/Owner mới được cấu hình kênh log bảo hành."),
                ephemeral=True,
            )
        update_branch_settings(self.db_path, interaction.guild.id, warranty_log_channel_id=channel.id)
        await interaction.response.send_message(
            reply_ok(self.bot, interaction.guild, f"Đã đặt kênh log bảo hành của server thành {channel.mention}."),
            ephemeral=True,
        )

    # -------------------------------------------------------------------------
    # PREFIX COMMANDS (.bh / .baohanh, .w, .bhadmin)
    # -------------------------------------------------------------------------
    @commands.command(name="bh", aliases=["baohanh"])
    async def prefix_bh(self, ctx: commands.Context, action: str = "", *, rest: str = ""):
        """
        Khách hàng tra cứu & gửi yêu cầu bảo hành:
          .bh                          -> Xem các phiếu bảo hành của bạn
          .bh yeucau [mã_bh] [mô_tả]   -> Gửi yêu cầu bảo hành
        """
        if not ctx.guild:
            return await ctx.reply(reply_err(self.bot, None, "Vui lòng dùng lệnh này trong server."))

        sub = action.strip().lower()
        if sub in ("", "tracuu", "list", "me", "cuatoi"):
            warranties = self.get_user_warranties(ctx.guild.id, ctx.author.id)
            embed = self._build_customer_list_embed(ctx.guild, ctx.author, warranties)
            return await ctx.reply(embed=embed, view=WarrantyLookupView(self))

        if sub in ("yeucau", "claim", "yc"):
            parts = rest.strip().split(None, 1) if rest.strip() else []
            if not parts:
                warranties = self.get_user_warranties(ctx.guild.id, ctx.author.id)
                now = int(time.time())
                eligible = [
                    w
                    for w in warranties
                    if str(w["status"]).lower() in ("active", "completed")
                    and int(w["expires_at"]) > now
                    and int(w.get("open_claims") or 0) == 0
                ]
                if not eligible:
                    return await ctx.reply(
                        reply_warn(
                            self.bot,
                            ctx.guild,
                            "Bạn hiện không có phiếu bảo hành nào đủ điều kiện gửi yêu cầu. Gõ `.bh` để xem chi tiết trạng thái từng phiếu.",
                        )
                    )
                embed = build_mk_embed(
                    self.bot,
                    ctx.guild,
                    title=ornamental_title("CHỌN PHIẾU BẢO HÀNH"),
                    description=fmt_callout(
                        "Chọn phiếu bảo hành cần hỗ trợ ở menu bên dưới",
                        f"Có {len(eligible)} phiếu đủ điều kiện.",
                    ),
                    color=COLOR_DARK,
                )
                return await ctx.reply(embed=embed, view=WarrantyClaimPickerView(self, eligible))

            code = parts[0].strip().upper()
            issue_text = parts[1].strip() if len(parts) > 1 else ""
            ok, reason, wrow = self.validate_claim_eligibility(ctx.guild.id, ctx.author.id, code)
            if not ok or not wrow:
                return await ctx.reply(reply_err(self.bot, ctx.guild, reason))

            if not issue_text:
                embed = build_mk_embed(
                    self.bot,
                    ctx.guild,
                    title=ornamental_title("GỬI YÊU CẦU BẢO HÀNH"),
                    description=fmt_callout(
                        f"Phiếu `{wrow['warranty_code']}` ({wrow['product_name']}) hợp lệ!",
                        "Bấm nút bên dưới để điền mô tả lỗi cho Staff, hoặc gõ `.bh yeucau <mã_bh> <mô_tả_lỗi>`.",
                    ),
                    color=COLOR_DARK,
                )
                return await ctx.reply(
                    embed=embed,
                    view=WarrantyPrefixOpenModalView(self, ctx.author.id, wrow["warranty_code"]),
                )

            ok2, reason2, uw, claim = await self._create_claim_record_atomic(
                guild_id=ctx.guild.id,
                user_id=ctx.author.id,
                warranty_code=code,
                issue_description=issue_text,
                ticket_channel_id=ctx.channel.id,
            )
            if not ok2 or not uw or not claim:
                return await ctx.reply(reply_err(self.bot, ctx.guild, reason2))

            claim_id = int(claim["id"])
            staff_embed = self._build_staff_claim_embed(ctx.guild, uw, claim)
            staff_view = build_staff_action_view(claim_id, accepted=False, disabled_all=False)
            target_ch = ctx.channel if _is_ticket_channel(ctx.channel) else (self._get_warranty_log_channel(ctx.guild) or ctx.channel)
            if target_ch.id != ctx.channel.id:
                with self._connect() as conn:
                    conn.execute("UPDATE warranty_claims SET ticket_channel_id = ? WHERE id = ?", (target_ch.id, claim_id))
                    conn.commit()
                claim["ticket_channel_id"] = target_ch.id
                staff_embed = self._build_staff_claim_embed(ctx.guild, uw, claim)
            await target_ch.send(
                content=f"🛡️ Yêu cầu bảo hành mới từ {ctx.author.mention} · Mã `{uw['warranty_code']}`",
                embed=staff_embed,
                view=staff_view,
            )
            await self._send_warranty_log(ctx.guild, staff_embed, skip_channel_id=target_ch.id)
            return await ctx.reply(
                reply_ok(
                    self.bot,
                    ctx.guild,
                    f"Đã gửi yêu cầu bảo hành **#{claim_id}** cho mã `{uw['warranty_code']}` tại {target_ch.mention}!",
                )
            )

        # Shorthand: `.bh BH-20261220-XXXX` -> lookup specific code if owned or staff
        if action.strip().upper().startswith("BH-"):
            wrow = self.get_warranty_in_scope(ctx.guild.id, action.strip())
            if not wrow:
                return await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy mã bảo hành `{action.strip().upper()}`."))
            if int(wrow["user_id"]) != ctx.author.id and not _is_staff(self.bot, ctx.author):
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Bạn không có quyền xem phiếu bảo hành của người khác."))
            claims = self.get_warranty_claims(wrow["warranty_code"])
            embed = self._build_warranty_card_embed(ctx.guild, wrow, claims=claims)
            return await ctx.reply(embed=embed, view=WarrantyLookupView(self))

        await ctx.reply(
            reply_err(
                self.bot,
                ctx.guild,
                "Cú pháp không hợp lệ.",
                example="`.bh` · `.bh yeucau` · `.bh yeucau BH-YYYYMMDD-XXXX <mô tả lỗi>`",
            )
        )

    @commands.command(name="w")
    async def prefix_quick_warranty(self, ctx: commands.Context, thoi_han: str = "", *, rest: str = ""):
        """
        Tạo nhanh phiếu bảo hành trong Ticket (Staff/Admin):
          .w <30d|6m|1y> [@user] [tên sản phẩm]
        """
        if not ctx.guild:
            return await ctx.reply(reply_err(self.bot, None, "Chỉ dùng trong server."))
        if not _is_staff(self.bot, ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Staff/Admin mới được tạo phiếu bảo hành nhanh."))
        if not thoi_han:
            return await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    "Thiếu thời hạn bảo hành.",
                    example="`.w 30d @khach Nitro Boost 1 Tháng` hoặc `.w 6m Netflix 4K` (trong ticket)",
                )
            )

        try:
            seconds, human_dur = parse_duration_extended(thoi_han, prefer_months=True)
        except ValueError as e:
            return await ctx.reply(reply_err(self.bot, ctx.guild, str(e), example="`.w 30d @khach Nitro Boost`"))

        target_member: Optional[discord.Member] = None
        product_text = rest.strip()

        # Check leading @mention or raw user ID
        if product_text:
            tokens = product_text.split(None, 1)
            m_id = re.fullmatch(r"<@!?(\d+)>|(\d{17,20})", tokens[0])
            if m_id:
                uid = int(m_id.group(1) or m_id.group(2))
                found = ctx.guild.get_member(uid)
                if found is not None:
                    target_member = found
                    product_text = tokens[1].strip() if len(tokens) > 1 else ""

        if target_member is None and ctx.message.mentions:
            target_member = ctx.message.mentions[0]
            product_text = re.sub(rf"<@!?{target_member.id}>", "", product_text).strip()

        if target_member is None:
            target_member = self._detect_ticket_customer(ctx.channel, ctx.author)

        if target_member is None:
            return await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    "Không tự nhận diện được khách hàng từ kênh này. Vui lòng tag `@khach`!",
                    example="`.w 30d @khach Nitro Boost 1 Tháng`",
                )
            )

        if not product_text:
            product_text = "Sản phẩm / Dịch vụ Shop"

        wrow = self.create_warranty_record(
            guild_id=ctx.guild.id,
            user_id=target_member.id,
            product_name=product_text,
            duration_seconds=seconds,
            created_by=ctx.author.id,
        )

        dm_embed = self._build_warranty_card_embed(
            ctx.guild,
            wrow,
            title="KÍCH HOẠT BẢO HÀNH THÀNH CÔNG",
            headline=f"Phiếu bảo hành ({human_dur}) của bạn đã sẵn sàng!",
            color=COLOR_DARK,
        )
        dm_ok = await self._dm_user(target_member.id, dm_embed, guild=ctx.guild)

        card_embed = self._build_warranty_card_embed(
            ctx.guild,
            wrow,
            title="ĐÃ TẠO PHIẾU BẢO HÀNH",
            headline=f"Tạo nhanh bởi {ctx.author.display_name} · Thời hạn: {human_dur}",
            color=COLOR_SUCCESS,
        )
        card_embed.add_field(
            name="📬 Thông báo khách hàng",
            value="✅ Đã gửi thẻ bảo hành qua DM." if dm_ok else "⚠️ Khách tắt DM — có thể tra cứu bằng `.bh`.",
            inline=False,
        )
        await ctx.send(content=target_member.mention, embed=card_embed)
        await self._send_warranty_log(ctx.guild, card_embed, skip_channel_id=ctx.channel.id)

    @commands.command(name="bhadmin", aliases=["baohanhadmin"])
    async def prefix_bhadmin(self, ctx: commands.Context, action: str = "", *, rest: str = ""):
        """
        Quản trị bảo hành bằng prefix (Staff/Admin):
          .bhadmin tao <@user> <thoi_han> <san_pham>
          .bhadmin tracuu [mã_bh | @user]
          .bhadmin giahan <mã_bh> <thêm_thời_hạn>
          .bhadmin huy <mã_bh> <lý_do>
          .bhadmin xuly <mã_bh> <tiepnhan|hoantat|tuchoi> <ghi_chú>
          .bhadmin setlog [#kênh]
        """
        if not ctx.guild:
            return await ctx.reply(reply_err(self.bot, None, "Chỉ dùng trong server."))
        if not _is_staff(self.bot, ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Staff/Admin mới được dùng lệnh quản trị bảo hành."))

        sub = action.strip().lower()
        if sub in ("", "help"):
            embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title=ornamental_title("QUẢN TRỊ BẢO HÀNH"),
                description="\n".join([
                    fmt_callout("Danh sách lệnh quản trị bảo hành", "Có thể dùng Slash `/baohanh-admin` hoặc Prefix `.bhadmin` / `.w`"),
                    "",
                    "• `.w <30d|6m|1y> [@user] [sản_phẩm]` — Tạo nhanh phiếu bảo hành",
                    "• `.bhadmin tao <@user> <thời_hạn> <sản_phẩm>` — Tạo phiếu chi tiết",
                    "• `.bhadmin tracuu [mã_bh | @user]` — Tra cứu & lịch sử claim",
                    "• `.bhadmin sua <mã_bh> <sanpham|ghichu|trangthai> <giá_trị>` — Sửa thông tin",
                    "• `.bhadmin giahan <mã_bh> <thêm_thời_hạn>` — Gia hạn thêm thời gian",
                    "• `.bhadmin huy <mã_bh> <lý_do>` — Hủy hiệu lực phiếu",
                    "• `.bhadmin xuly <mã_bh> <tiepnhan|hoantat|tuchoi> <ghi_chú>` — Xử lý yêu cầu",
                    "• `.bhadmin setlog [#kênh]` — Đặt kênh log bảo hành (Admin)",
                ]),
                color=COLOR_DARK,
            )
            return await ctx.reply(embed=embed)

        if sub == "tao":
            parts = rest.strip().split(None, 2)
            if len(parts) < 3:
                return await ctx.reply(
                    reply_err(self.bot, ctx.guild, "Thiếu tham số.", example="`.bhadmin tao @khach 30d Nitro Boost`")
                )
            m_id = re.fullmatch(r"<@!?(\d+)>|(\d{17,20})", parts[0])
            target = ctx.guild.get_member(int(m_id.group(1) or m_id.group(2))) if m_id else None
            if target is None:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Không tìm thấy khách hàng được tag."))
            try:
                seconds, human_dur = parse_duration_extended(parts[1], prefer_months=True)
            except ValueError as e:
                return await ctx.reply(reply_err(self.bot, ctx.guild, str(e)))
            wrow = self.create_warranty_record(
                guild_id=ctx.guild.id,
                user_id=target.id,
                product_name=parts[2],
                duration_seconds=seconds,
                created_by=ctx.author.id,
            )
            dm_embed = self._build_warranty_card_embed(ctx.guild, wrow, title="KÍCH HOẠT BẢO HÀNH THÀNH CÔNG")
            await self._dm_user(target.id, dm_embed, guild=ctx.guild)
            embed = self._build_warranty_card_embed(
                ctx.guild,
                wrow,
                title="ĐÃ TẠO PHIẾU BẢO HÀNH",
                headline=f"Tạo bởi {ctx.author.display_name} · Thời hạn: {human_dur}",
                color=COLOR_SUCCESS,
            )
            await ctx.reply(content=target.mention, embed=embed)
            return await self._send_warranty_log(ctx.guild, embed, skip_channel_id=ctx.channel.id)

        if sub == "tracuu":
            arg = rest.strip()
            if arg.upper().startswith("BH-"):
                wrow = self.get_warranty_in_scope(ctx.guild.id, arg)
                if not wrow:
                    return await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy mã `{arg.upper()}`."))
                claims = self.get_warranty_claims(wrow["warranty_code"])
                return await ctx.reply(embed=self._build_warranty_card_embed(ctx.guild, wrow, claims=claims))
            if ctx.message.mentions:
                u = ctx.message.mentions[0]
                return await ctx.reply(embed=self._build_customer_list_embed(ctx.guild, u, self.get_user_warranties(ctx.guild.id, u.id)))
            m_id = re.fullmatch(r"(\d{17,20})", arg)
            if m_id:
                u = ctx.guild.get_member(int(m_id.group(1)))
                if u:
                    return await ctx.reply(embed=self._build_customer_list_embed(ctx.guild, u, self.get_user_warranties(ctx.guild.id, u.id)))
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Vui lòng nhập mã `BH-...` hoặc tag `@user`."))

        if sub == "sua":
            parts = rest.strip().split(None, 2)
            if len(parts) < 3:
                return await ctx.reply(
                    reply_err(
                        self.bot,
                        ctx.guild,
                        "Thiếu tham số.",
                        example="`.bhadmin sua BH-YYYYMMDD-XXXX sanpham Nitro Boost 3M` hoặc `trangthai active`",
                    )
                )
            wrow = self.get_warranty_in_scope(ctx.guild.id, parts[0])
            if not wrow:
                return await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy mã `{parts[0].upper()}`."))
            field_key = parts[1].strip().lower()
            val = parts[2].strip()
            col_map = {
                "sanpham": "product_name",
                "san_pham": "product_name",
                "sp": "product_name",
                "ghichu": "terms_note",
                "ghi_chu": "terms_note",
                "note": "terms_note",
                "trangthai": "status",
                "trang_thai": "status",
                "status": "status",
            }
            col = col_map.get(field_key)
            if not col:
                return await ctx.reply(
                    reply_err(self.bot, ctx.guild, "Trường sửa không hợp lệ (chỉ nhận `sanpham`, `ghichu`, `trangthai`).")
                )
            if col == "status" and val.lower() not in WARRANTY_STATUS_META:
                return await ctx.reply(
                    reply_err(self.bot, ctx.guild, f"Trạng thái `{val}` không hợp lệ (chỉ nhận: `active`, `processing`, `completed`, `expired`, `void`).")
                )
            val_clean = val.lower() if col == "status" else val[:500]
            now = int(time.time())
            with self._connect() as conn:
                conn.execute(
                    f"UPDATE warranties SET {col} = ?, updated_at = ? WHERE warranty_code = ?",
                    (val_clean, now, wrow["warranty_code"]),
                )
                conn.commit()
                updated = dict(
                    conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (wrow["warranty_code"],)).fetchone()
                )
            embed = self._build_warranty_card_embed(
                ctx.guild,
                updated,
                title="CẬP NHẬT PHIẾU BẢO HÀNH",
                headline=f"Đã chỉnh sửa bởi {ctx.author.display_name}",
                color=COLOR_SUCCESS,
            )
            await ctx.reply(embed=embed)
            return await self._send_warranty_log(ctx.guild, embed, skip_channel_id=ctx.channel.id)

        if sub == "giahan":
            parts = rest.strip().split(None, 1)
            if len(parts) < 2:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Thiếu tham số.", example="`.bhadmin giahan BH-YYYYMMDD-XXXX 30d`"))
            wrow = self.get_warranty_in_scope(ctx.guild.id, parts[0])
            if not wrow:
                return await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy mã `{parts[0].upper()}`."))
            if str(wrow["status"]).lower() == "void":
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Phiếu đã bị hủy hiệu lực (`void`)."))
            try:
                seconds, human_dur = parse_duration_extended(parts[1], prefer_months=True)
            except ValueError as e:
                return await ctx.reply(reply_err(self.bot, ctx.guild, str(e)))
            now = int(time.time())
            added_days = max(1, (seconds + 86399) // 86400)
            new_exp = max(now, int(wrow["expires_at"])) + seconds
            new_dur = int(wrow["duration_days"]) + added_days
            new_st = "active" if str(wrow["status"]).lower() in ("expired", "completed", "active") else wrow["status"]
            with self._connect() as conn:
                conn.execute(
                    "UPDATE warranties SET expires_at = ?, duration_days = ?, status = ?, updated_at = ? WHERE warranty_code = ?",
                    (new_exp, new_dur, new_st, now, wrow["warranty_code"]),
                )
                conn.commit()
                updated = dict(conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (wrow["warranty_code"],)).fetchone())
            embed = self._build_warranty_card_embed(
                ctx.guild,
                updated,
                title="ĐÃ GIA HẠN BẢO HÀNH",
                headline=f"Cộng thêm {human_dur} bởi {ctx.author.display_name}",
                color=COLOR_SUCCESS,
            )
            await self._dm_user(int(updated["user_id"]), embed, guild=ctx.guild)
            await ctx.reply(embed=embed)
            return await self._send_warranty_log(ctx.guild, embed, skip_channel_id=ctx.channel.id)

        if sub == "huy":
            parts = rest.strip().split(None, 1)
            if len(parts) < 2:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Thiếu mã hoặc lý do hủy.", example="`.bhadmin huy BH-YYYYMMDD-XXXX Vi phạm điều khoản`"))
            wrow = self.get_warranty_in_scope(ctx.guild.id, parts[0])
            if not wrow:
                return await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy mã `{parts[0].upper()}`."))
            now = int(time.time())
            reason = parts[1].strip()[:300]
            new_note = f"{wrow.get('terms_note') or ''} | Hủy BH: {reason}".strip(" |")[:500]
            with self._connect() as conn:
                conn.execute(
                    "UPDATE warranties SET status = 'void', terms_note = ?, updated_at = ? WHERE warranty_code = ?",
                    (new_note, now, wrow["warranty_code"]),
                )
                conn.execute(
                    "UPDATE warranty_claims SET status = 'rejected', staff_id = ?, staff_resolution = ?, resolved_at = ? WHERE warranty_code = ? AND status IN ('processing', 'accepted')",
                    (ctx.author.id, f"Phiếu bảo hành đã bị hủy: {reason}", now, wrow["warranty_code"]),
                )
                conn.commit()
                updated = dict(conn.execute("SELECT * FROM warranties WHERE warranty_code = ?", (wrow["warranty_code"],)).fetchone())
            embed = self._build_warranty_card_embed(
                ctx.guild,
                updated,
                title="ĐÃ HỦY PHIẾU BẢO HÀNH",
                headline=f"Lý do: {reason}",
                color=COLOR_DANGER,
            )
            await self._dm_user(int(updated["user_id"]), embed, guild=ctx.guild)
            await ctx.reply(embed=embed)
            return await self._send_warranty_log(ctx.guild, embed, skip_channel_id=ctx.channel.id)

        if sub == "xuly":
            parts = rest.strip().split(None, 2)
            if len(parts) < 2:
                return await ctx.reply(
                    reply_err(
                        self.bot,
                        ctx.guild,
                        "Thiếu tham số.",
                        example="`.bhadmin xuly BH-YYYYMMDD-XXXX hoantat Đã đổi acc mới`",
                    )
                )
            code = parts[0]
            act = parts[1]
            note = parts[2] if len(parts) > 2 else ""
            wrow = self.get_warranty_in_scope(ctx.guild.id, code)
            if not wrow:
                return await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy mã `{code.upper()}`."))
            with self._connect() as conn:
                open_cl = conn.execute(
                    "SELECT id FROM warranty_claims WHERE warranty_code = ? AND status IN ('processing', 'accepted') ORDER BY id DESC LIMIT 1",
                    (wrow["warranty_code"],),
                ).fetchone()
            if not open_cl:
                return await ctx.reply(reply_warn(self.bot, ctx.guild, f"Phiếu `{wrow['warranty_code']}` không có yêu cầu nào đang chờ xử lý."))
            ok, msg, _, _ = await self.process_staff_claim_action(
                guild=ctx.guild,
                claim_id=int(open_cl["id"]),
                staff=ctx.author,
                action=act,
                note=note,
            )
            return await ctx.reply(reply_ok(self.bot, ctx.guild, msg) if ok else reply_err(self.bot, ctx.guild, msg))

        if sub == "setlog":
            if not _is_admin(self.bot, ctx.author):
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin/Owner mới được đặt kênh log bảo hành."))
            target_ch = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else ctx.channel
            update_branch_settings(self.db_path, ctx.guild.id, warranty_log_channel_id=target_ch.id)
            return await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã đặt kênh log bảo hành thành {target_ch.mention}."))

        await ctx.reply(reply_err(self.bot, ctx.guild, "Nhánh lệnh không hợp lệ. Gõ `.bhadmin help` để xem hướng dẫn."))


async def setup(bot: commands.Bot):
    await bot.add_cog(WarrantyCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.warranty (Hệ thống Bảo Hành Đa Cơ Sở)")
