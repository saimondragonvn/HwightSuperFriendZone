# -*- coding: utf-8 -*-
"""
MK Shop Parity Cog (cogs/mk_parity.py)
======================================
100% multi-guild & multi-branch Discord.py Cog implementing all features from
mkbot 08.11.26 styled with core.ui_theme (#2B2D31 / #57F287 / #ED4245):

1. Voucher System (/voucher, .voucher, +voucher, /myvouchers, .myvouchers,
   persistent Claim button, Ticket Payment Card Voucher Modal)
2. Delivery (/dl ephemeral), Persistent Bot Status (/status), Nitro Random (.ncrd)
3. Per-Staff Custom QR (.staffqr, +qr) & Ticket Payment Card (.paybill, +pay)
4. Customer Profile (.me, mk me, /me), Spending (+mon/-mon), Staff Points (+diem/-diem),
   Welcomer Auto-Point (+2 pts), Auto-Updating Leaderboards (.leaderboard)
5. Checklegit (.checklegit), Checktic (.checktic), Form (.form token|login),
   Guides (.hdan / .sethdan), Gmail Generator (.genmail), Product Codes (.sp_list / !sp / .addspcode),
   Interactive Select Help (.mkhelp / mk help)
6. Multi-Branch Management (/branch & .branch: link, sync, status, unlink)
7. Mini-Games (.game Word Chain & Counting, .setcounting, .setnoitu) &
   Optional Trainable AI Assistant (.setai, .day/.train, .listday, .xoaday, .clearday, .clearai, .aimodel)
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import random
import re
import sqlite3
import string
import time
import unicodedata
from collections import defaultdict, deque
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

import aiohttp
import discord
from discord import app_commands, ui
from discord.ext import commands

from core.branch_service import (
    VALID_SYNC_DOMAINS,
    get_branch_info,
    get_linked_guild_ids,
    link_guild_to_branch,
    resolve_scope_key,
    unlink_guild,
    update_branch_settings,
    upsert_branch_group,
)
from core.db_migrations import run_migrations
from core.ui_theme import (
    COLOR_BRAND,
    COLOR_DANGER,
    COLOR_DARK,
    COLOR_INFO,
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

# Built-in mkbot product short-code table: (code, display_label, ui_emoji_key_or_unicode)
BUILTIN_PRODUCT_CODES: List[Tuple[str, str, str]] = [
    ("dc", "Decor / Avatar Decoration (dc66, dc79)", "✨"),
    ("ncrd", "Nitro Random (ncrd)", "🎲"),
    ("nb", "Nitro Boost (nb)", "🚀"),
    ("bút", "Nitro Boost / Bút", "⚡"),
    ("gmnpr0", "Gemini Pro / AI", "🤖"),
    ("ytpr3", "YouTube Premium", "▶️"),
    ("ntf", "Netflix Premium", "🎬"),
    ("capcuck", "CapCut Pro", "✂️"),
    ("clgbt", "ChatGPT Plus / Pro", "💬"),
    ("0rp", "Discord Quest / Orbs", "🪐"),
    ("cờ lau", "Claude Pro", "🧠"),
    ("c4nvar", "Canva Pro", "🎨"),
]

# Fallback Vietnamese 2-syllable words if vietnamese_dictionary.txt is unavailable
FALLBACK_VN_TWO_SYLLABLE_WORDS: Tuple[str, ...] = (
    "học sinh", "sinh viên", "viên chức", "chức năng", "năng lượng", "lượng tử",
    "tử tế", "tế bào", "bào chế", "chế độ", "độ ẩm", "ẩm thực",
    "thực phẩm", "phẩm chất", "chất lượng", "lượng giác", "giác quan", "quan hệ",
    "hệ thống", "thống kê", "kê khai", "khai giảng", "giảng đường", "đường phố",
    "phố phường", "phường xã", "xã hội", "hội nghị", "nghị lực", "lực sĩ",
    "sĩ quan", "quan tâm", "tâm lý", "lý thuyết", "thuyết phục", "phục vụ",
    "vụ mùa", "mùa xuân", "xuân xanh", "xanh biếc", "biếc xanh", "xanh lá",
    "lá cây", "cây cối", "cối xay", "xay lúa", "lúa gạo", "gạo nếp",
    "nếp nhà", "nhà cửa", "cửa hàng", "hàng hóa", "hóa học", "học tập",
    "tập thể", "thể thao", "thao tác", "tác phẩm", "phẩm giá", "giá trị",
    "trị giá", "giá cả", "cả nhà", "nhà nước", "nước ngoài", "ngoài trời",
    "trời đất", "đất đai", "đai ốc", "ốc vít", "vít chặt", "chặt chẽ",
    "bạn bè", "bè bạn", "hòa bình", "bình yên", "yên tĩnh", "tĩnh lặng",
    "lặng lẽ", "lẽ phải", "phải chăng", "trăng sao", "sao băng", "băng giá",
    "mặt trời", "mặt trăng", "ánh sáng", "sáng tạo", "tạo hóa", "hóa đơn",
    "đơn giản", "giản dị", "dị thường", "thường xuyên", "xuyên suốt", "suốt đời",
    "đời sống", "sống động", "động lực", "lực lượng", "công nghệ", "nghệ thuật",
    "thuật toán", "toán học", "học hỏi", "hỏi thăm", "thăm hỏi", "tình yêu",
    "yêu thương", "thương hiệu", "hiệu quả", "quả cảm", "cảm ơn", "ơn nghĩa",
    "nghĩa vụ", "vụ việc", "việc làm", "làm quen", "quen thuộc", "thuộc lòng",
    "lòng tin", "tin tưởng", "tưởng tượng", "tượng đài", "đài sen", "sen hồng",
    "hồng hào", "hào hứng", "hứng thú", "thú vị", "vị trí", "trí tuệ",
    "tuệ giác", "khách hàng", "uy tín", "tín nhiệm", "nhiệm vụ", "bảo hành",
    "hành trình", "trình bày", "bày tỏ", "tỏ tình", "tình bạn", "bạn học",
)

# Vietnamese old/new orthography tone-placement normalization pairs
_VN_TONE_NORMALIZE_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("oà", "òa"), ("oá", "óa"), ("oả", "ỏa"), ("oã", "õa"), ("oạ", "ọa"),
    ("oè", "òe"), ("oé", "óe"), ("oẻ", "ỏe"), ("oẽ", "õe"), ("oẹ", "ọe"),
    ("uỳ", "ùy"), ("uý", "úy"), ("uỷ", "ủy"), ("uỹ", "ũy"), ("uỵ", "ụy"),
    ("qúy", "quý"), ("qùy", "quỳ"), ("qủy", "quỷ"), ("qũy", "quỹ"), ("qụy", "quỵ"),
)

GREETING_PATTERN = re.compile(
    r"(?:^|[\s,!?.~*`\"'()\-])("
    r"chào|chao|welcome|wlc|hello|helo|halo|hi+|hii+|hé\s*lu|he\s*lu|konn?ichiwa|bonjour"
    r")(?:$|[\s,!?.~*`\"'()\-])",
    re.IGNORECASE | re.UNICODE,
)

STATUS_MAP: Dict[str, Tuple[discord.Status, str]] = {
    "online": (discord.Status.online, "🟢 Online (Trực tuyến)"),
    "idle": (discord.Status.idle, "🌙 Idle (Chế độ chờ)"),
    "dnd": (discord.Status.dnd, "🔴 DND (Bận)"),
    "invisible": (discord.Status.invisible, "⚪ Invisible (Ẩn)"),
}

SYNC_DOMAIN_LABELS: Dict[str, str] = {
    "catalog": "Danh mục sản phẩm & Web Menu",
    "vip_spending": "Tích lũy chi tiêu & Hạng VIP",
    "warranties": "Phiếu bảo hành",
    "renewals": "Nhắc gia hạn gói",
    "vouchers": "Kho Voucher",
    "legit_counter": "Bộ đếm Legit",
}


def _normalize_vn_syllable(text: str) -> str:
    s = unicodedata.normalize("NFC", str(text or "").strip().lower())
    for old, new in _VN_TONE_NORMALIZE_PAIRS:
        if old in s:
            s = s.replace(old, new)
    return s


def _safe_component_emoji(
    bot: Any,
    guild: Optional[discord.Guild],
    key: str,
    fallback: str,
) -> Any:
    """Return a Discord component-safe emoji (PartialEmoji or Unicode) that never triggers 400 Invalid Emoji."""
    try:
        resolved = resolve_ui_emoji(bot, guild, key, fallback=fallback)
        if not resolved:
            return fallback
        if resolved.startswith("<"):
            pe = discord.PartialEmoji.from_str(resolved)
            if pe.id:
                return pe
            return fallback
        return resolved
    except Exception:
        return fallback


def _build_stateless_view(items: Sequence[ui.Item]) -> ui.View:
    """
    Build a lightweight component container whose clicks are routed permanently
    through `on_interaction` (zero RAM leak in ViewStore + 100% restart-safe).
    """
    view = ui.View(timeout=1.0)
    for item in items:
        view.add_item(item)
    return view


def _gen_ref_code(prefix: str = "PB", length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return f"{prefix}{''.join(random.choices(alphabet, k=length))}"


def _parse_voucher_expiry(raw: str) -> Tuple[int, str]:
    """
    Parse voucher expiry string into (unix_expiry_timestamp, human_display).
    Supports: 1h, 3d, 1m (month), 30p, 1y, DD/MM/YYYY, D/M/YYYY, D-M-YYYY, D/M, or integer days.
    """
    s = str(raw or "").strip().lower()
    if not s:
        raise ValueError("Hạn dùng không được để trống (VD: `1h`, `3d`, `1m`, `31/12/2026`).")

    now_dt = datetime.now(VN_TZ)
    now_ts = int(now_dt.timestamp())

    # Accept D/M/YYYY, D-M-YYYY, D/M/YY, or D/M
    m_date = re.fullmatch(r"(\d{1,2})[/\-](\d{1,2})(?:[/\-](\d{2,4}))?", s)
    if m_date:
        day = int(m_date.group(1))
        month = int(m_date.group(2))
        year = int(m_date.group(3)) if m_date.group(3) else now_dt.year
        if year < 100:
            year += 2000
        try:
            target = datetime(year, month, day, 23, 59, 59, tzinfo=VN_TZ)
        except ValueError:
            raise ValueError("Ngày/tháng hết hạn không hợp lệ!")
        exp_ts = int(target.timestamp())
        if exp_ts <= now_ts:
            raise ValueError("Ngày hết hạn voucher phải ở trong tương lai!")
        return exp_ts, f"23:59 ngày {day:02d}/{month:02d}/{year}"

    # Pure integer -> days
    if re.fullmatch(r"\d+", s):
        days = int(s)
        if days <= 0:
            raise ValueError("Số ngày phải lớn hơn 0.")
        return now_ts + days * 86400, f"{days} ngày"

    seconds, disp = parse_duration_extended(s, prefer_months=True)
    return now_ts + seconds, disp


def _parse_voucher_discount(raw: str) -> Tuple[str, int, str]:
    """Parse voucher discount (`20k`, `50.000`, `10%`) -> (discount_type, discount_value, display)."""
    s = str(raw or "").strip().lower()
    if not s:
        raise ValueError("Mức giảm giá không được để trống.")
    if "%" in s:
        num_str = s.replace("%", "").strip().replace(",", ".")
        val = int(round(float(num_str)))
        if val <= 0 or val > 100:
            raise ValueError("Phần trăm giảm giá phải nằm trong khoảng `1%` đến `100%`.")
        return "percent", val, f"{val}%"
    amt = parse_money_vnd(s)
    if amt <= 0:
        raise ValueError("Số tiền giảm giá phải lớn hơn 0.")
    return "amount", amt, fmt_vnd(amt)


def _extract_user_id_token(token: str) -> Optional[int]:
    if not token:
        return None
    m = re.fullmatch(r"<@!?(\d{15,22})>", token.strip())
    if m:
        return int(m.group(1))
    if re.fullmatch(r"\d{15,22}", token.strip()):
        return int(token.strip())
    return None


def _build_vietqr_url(bank_code: str, account_no: str, account_name: str, amount: int = 0, add_info: str = "") -> str:
    bank_clean = quote(str(bank_code or "MB").strip().upper())
    acc_clean = quote(str(account_no or "").strip())
    info_clean = quote(str(add_info or "").strip())
    base = f"https://qr.sepay.vn/img?bank={bank_clean}&acc={acc_clean}&template=compact"
    if amount and int(amount) > 0:
        base += f"&amount={int(amount)}"
    if info_clean:
        base += f"&des={info_clean}"
    return base


# =============================================================================
# MODALS (Voucher Apply, Token Form, Login Form)
# =============================================================================
class ApplyVoucherModal(ui.Modal, title="Áp Dụng Voucher Giảm Giá"):
    voucher_code = ui.TextInput(
        label="Mã Voucher bạn đã lụm",
        placeholder="VD: KM50, SALE10...",
        min_length=1,
        max_length=50,
        required=True,
    )

    def __init__(self, cog: "MKParityCog", bill_ref: str, target_message: Optional[discord.Message]):
        super().__init__(timeout=180)
        self.cog = cog
        self.bill_ref = bill_ref
        self.target_message = target_message

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            await self.cog.handle_apply_voucher_submit(
                interaction,
                self.bill_ref,
                str(self.voucher_code.value or "").strip().upper(),
                self.target_message,
            )
        except Exception as e:
            msg = reply_err(self.cog.bot, interaction.guild, f"Lỗi khi áp dụng voucher: `{e}`")
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)


class TokenFormModal(ui.Modal, title="Nhập Token"):
    token_input = ui.TextInput(
        label="Nhập Token",
        placeholder="Dán token vào đây...",
        style=discord.TextStyle.paragraph,
        min_length=5,
        max_length=1000,
        required=True,
    )

    def __init__(self, cog: "MKParityCog", target_message: Optional[discord.Message]):
        super().__init__(timeout=300)
        self.cog = cog
        self.target_message = target_message

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            token_val = str(self.token_input.value or "").strip()
            if not token_val:
                return await interaction.response.send_message(
                    reply_err(self.cog.bot, interaction.guild, "Token không được để trống!"),
                    ephemeral=True,
                )
            embed = build_mk_embed(
                self.cog.bot,
                interaction.guild,
                title="📥 FORM GỬI TOKEN",
                description=(
                    f"Người gửi: {interaction.user.mention}\n\n"
                    f"**Token:**\n```\n{token_val[:1800]}\n```"
                ),
                color=COLOR_DARK,
                timestamp=True,
            )
            if self.target_message:
                try:
                    await self.target_message.edit(embed=embed, view=None)
                except Exception:
                    await interaction.channel.send(embed=embed)
            elif interaction.channel:
                await interaction.channel.send(embed=embed)

            await interaction.response.send_message(
                reply_ok(self.cog.bot, interaction.guild, "Đã lưu thông tin token thành công!"),
                ephemeral=True,
            )
        except Exception as e:
            msg = reply_err(self.cog.bot, interaction.guild, f"Lỗi khi lưu form token: `{e}`")
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)


class LoginFormModal(ui.Modal, title="Nhập Form Đăng Nhập"):
    tk_input = ui.TextInput(
        label="Tài khoản (TK)",
        placeholder="Nhập email / SĐT / username...",
        style=discord.TextStyle.short,
        min_length=2,
        max_length=200,
        required=True,
    )
    mk_input = ui.TextInput(
        label="Mật khẩu (MK)",
        placeholder="Nhập mật khẩu...",
        style=discord.TextStyle.short,
        min_length=1,
        max_length=200,
        required=True,
    )
    two_fa_input = ui.TextInput(
        label="Mã 2FA (Bắt buộc ít nhất 3 mã)",
        placeholder="Nhập ít nhất 3 mã 2FA cách nhau bằng dấu cách hoặc xuống dòng...",
        style=discord.TextStyle.paragraph,
        min_length=3,
        max_length=1000,
        required=True,
    )

    def __init__(self, cog: "MKParityCog", target_message: Optional[discord.Message]):
        super().__init__(timeout=300)
        self.cog = cog
        self.target_message = target_message

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            tk = str(self.tk_input.value or "").strip()
            mk = str(self.mk_input.value or "").strip()
            two_fa = str(self.two_fa_input.value or "").strip()

            codes = re.findall(r"[A-Za-z0-9]+", two_fa)
            if len(codes) < 3:
                return await interaction.response.send_message(
                    reply_err(
                        self.cog.bot,
                        interaction.guild,
                        f"Nhập form không thành công vì số mã 2FA dưới 3 mã! *(Hiện có `{len(codes)}/3` mã hợp lệ)*",
                    ),
                    ephemeral=True,
                )

            embed = build_mk_embed(
                self.cog.bot,
                interaction.guild,
                title="📥 FORM GỬI THÔNG TIN ACC",
                description=(
                    f"Người gửi: {interaction.user.mention}\n\n"
                    f"**TK:**\n```\n{tk[:400]}\n```\n"
                    f"**MK:**\n```\n{mk[:400]}\n```\n"
                    f"**2FA ({len(codes)} mã):**\n```\n{two_fa[:1000]}\n```"
                ),
                color=COLOR_DARK,
                timestamp=True,
            )
            if self.target_message:
                try:
                    await self.target_message.edit(embed=embed, view=None)
                except Exception:
                    await interaction.channel.send(embed=embed)
            elif interaction.channel:
                await interaction.channel.send(embed=embed)

            await interaction.response.send_message(
                reply_ok(self.cog.bot, interaction.guild, "Đã lưu thông tin đăng nhập thành công!"),
                ephemeral=True,
            )
        except Exception as e:
            msg = reply_err(self.cog.bot, interaction.guild, f"Lỗi khi lưu form đăng nhập: `{e}`")
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)


# =============================================================================
# MAIN COG: MKParityCog
# =============================================================================
class MKParityCog(commands.Cog, name="MKParity"):
    """Full mkbot 08.11.26 parity suite for multi-guild & multi-branch Discord servers."""

    branch_group = app_commands.Group(
        name="branch",
        description="Quản lý liên kết Đa Cơ Sở & bật/tắt đồng bộ từng phân hệ",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._presence_restored = False
        # Lazy Vietnamese 2-syllable dictionary cache
        self._vn_dict_loaded = False
        self._vn_words_set: set[str] = set()
        self._vn_words_by_first: Dict[str, List[str]] = defaultdict(list)
        self._vn_all_words: List[str] = []
        # Rolling AI chat memory: (guild_id, user_id) -> deque of {"role": ..., "content": ...}
        self._ai_sessions: Dict[Tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=12))

    # -------------------------------------------------------------------------
    # LIFECYCLE & DB HELPERS
    # -------------------------------------------------------------------------
    async def cog_load(self) -> None:
        try:
            run_migrations(self._db_path(), BASE_DIR)
        except Exception as e:
            print(f"⚠️ [MKParity] Migration check warning: {e}")
        if self.bot.is_ready():
            await self._restore_saved_presence()

    def _helpers(self) -> Dict[str, Any]:
        return getattr(self.bot, "mk_helpers", None) or {}

    def _db_path(self) -> str:
        return str(self._helpers().get("DB_PATH") or os.getenv("DB_PATH") or "bot_data.db")

    def _raw_connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path(), timeout=20.0)
        conn.row_factory = sqlite3.Row
        return conn

    @contextlib.contextmanager
    def _connect(self):
        conn = self._raw_connect()
        try:
            yield conn
        finally:
            conn.close()

    def _get_guild_settings(self, guild_id: int) -> Dict[str, Any]:
        fn = self._helpers().get("get_guild_settings")
        if callable(fn):
            try:
                res = fn(guild_id)
                if isinstance(res, dict):
                    return res
            except Exception:
                pass
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM store_settings WHERE guild_id = ?",
                    (int(guild_id),),
                ).fetchone()
                return dict(row) if row else {}
        except Exception:
            return {}

    def _get_setting(self, scope_key: str, key: str, default: str = "") -> str:
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT value FROM mk_system_settings WHERE scope_key = ? AND key = ?",
                    (scope_key, key),
                ).fetchone()
                if row and row["value"] is not None:
                    return str(row["value"])
        except Exception:
            pass
        return default

    def _set_setting(self, scope_key: str, key: str, value: str) -> None:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO mk_system_settings (scope_key, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(scope_key, key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (scope_key, key, str(value), now),
            )
            conn.commit()

    def _del_setting(self, scope_key: str, key: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM mk_system_settings WHERE scope_key = ? AND key = ?",
                (scope_key, key),
            )
            conn.commit()

    def _get_perm_level(self, member: Any) -> int:
        if member is None:
            return 0
        owners = set(self._helpers().get("DASHBOARD_OWNER_IDS") or set())
        for env_key in ("BOT_OWNER_ID", "CO_OWNER_ID", "OWNER_ID"):
            raw = (os.getenv(env_key) or "").strip()
            if raw.isdigit():
                owners.add(int(raw))
        if getattr(member, "id", 0) in owners:
            return 5

        fn = self._helpers().get("get_user_perm_level")
        if callable(fn) and isinstance(member, discord.Member):
            try:
                return int(fn(member))
            except Exception:
                pass

        if not isinstance(member, discord.Member):
            return 0
        if member.guild and member.id == member.guild.owner_id:
            return 4
        perms = member.guild_permissions
        if perms.administrator or perms.manage_guild:
            return 3
        st = self._get_guild_settings(member.guild.id) if member.guild else {}
        role_ids = {r.id for r in member.roles}
        if st.get("admin_role_id") and int(st["admin_role_id"]) in role_ids:
            return 3
        if st.get("staff_role_id") and int(st["staff_role_id"]) in role_ids:
            return 2
        if perms.manage_messages or perms.manage_channels or perms.kick_members:
            return 2
        if any(k in r.name.lower() for r in member.roles for k in ("staff", "mod", "quản lý", "admin", "nhân viên")):
            return 2
        return 0

    def _is_admin(self, member: Any) -> bool:
        return self._get_perm_level(member) >= 3

    def _is_staff(self, member: Any) -> bool:
        return self._get_perm_level(member) >= 2

    def _get_user_spent_single(self, guild_id: int, user_id: int) -> Tuple[int, int]:
        fn = self._helpers().get("get_user_total_spent")
        if callable(fn):
            try:
                s, c = fn(int(guild_id), int(user_id))
                return int(s or 0), int(c or 0)
            except Exception:
                pass
        try:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT MAX(0, COALESCE(SUM(amount), 0)) AS s,
                           COALESCE(SUM(CASE WHEN amount > 0 THEN 1 ELSE 0 END), 0) AS c
                    FROM (
                        SELECT amount, customer_id, guild_id FROM sales_orders
                        UNION ALL
                        SELECT amount, customer_id, guild_id FROM store_revenues
                    ) WHERE guild_id = ? AND customer_id = ?
                    """,
                    (int(guild_id), int(user_id)),
                ).fetchone()
                if row:
                    return int(row["s"] or 0), int(row["c"] or 0)
        except Exception:
            pass
        return 0, 0

    def _get_user_spent_synced(self, guild_id: int, user_id: int) -> Tuple[int, int, List[int]]:
        """Sum cumulative spend across linked branches when sync_vip_spending=1."""
        linked_ids = get_linked_guild_ids(self._db_path(), int(guild_id), "vip_spending")
        total_s = 0
        total_c = 0
        for gid in linked_ids:
            s, c = self._get_user_spent_single(gid, int(user_id))
            total_s += max(0, s)
            total_c += max(0, c)
        return total_s, total_c, linked_ids

    async def _sync_vip_roles_for_member(
        self,
        guild: discord.Guild,
        member: discord.Member,
        total_spent: int,
    ) -> List[discord.Role]:
        """Synchronize VIP tier roles in `guild` matching `total_spent` and return earned roles."""
        earned_roles: List[discord.Role] = []
        try:
            with self._connect() as conn:
                tiers = conn.execute(
                    "SELECT * FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
                    (guild.id,),
                ).fetchall()
        except Exception:
            tiers = []

        if tiers:
            for t in tiers:
                rid = int(t["role_id"] or 0)
                req = int(t["required_spent"] or 0)
                role = guild.get_role(rid) if rid else None
                if not role:
                    continue
                if total_spent >= req:
                    earned_roles.append(role)
                    if role not in member.roles:
                        try:
                            await member.add_roles(role, reason="MKParity VIP tier sync")
                        except Exception:
                            pass
                else:
                    if role in member.roles:
                        try:
                            await member.remove_roles(role, reason="MKParity VIP tier adjustment")
                        except Exception:
                            pass
            return earned_roles

        sync_fn = self._helpers().get("sync_user_vip_roles")
        if callable(sync_fn):
            try:
                await sync_fn(guild, member)
            except Exception:
                pass
        return [r for r in member.roles if "vip" in r.name.lower()]

    def _get_product_emoji(self, guild: Optional[discord.Guild], product_name: str) -> str:
        if not product_name:
            return ""
        low = product_name.strip().lower()
        if guild is not None:
            scope_key = resolve_scope_key(self._db_path(), guild.id, "catalog")
            scopes = [scope_key] if scope_key == f"guild:{guild.id}" else [scope_key, f"guild:{guild.id}"]
            try:
                with self._connect() as conn:
                    placeholders = ",".join("?" for _ in scopes)
                    rows = conn.execute(
                        f"SELECT code, product_name, emoji FROM custom_product_codes WHERE scope_key IN ({placeholders})",
                        tuple(scopes),
                    ).fetchall()
                    for r in rows:
                        code_l = str(r["code"] or "").lower()
                        pname_l = str(r["product_name"] or "").lower()
                        if (code_l and (code_l == low or code_l in low)) or (pname_l and pname_l in low):
                            em = str(r["emoji"] or "").strip()
                            if em:
                                return em
            except Exception:
                pass

        for code, _, fallback_emoji in BUILTIN_PRODUCT_CODES:
            if code in low:
                return fallback_emoji
        return ""

    def _get_ticket_category_ids(self, guild_id: int) -> set[int]:
        st = self._get_guild_settings(guild_id)
        out: set[int] = set()
        for k in ("cat_buy_id", "cat_ask_id", "cat_order_id", "cat_done_id", "cat_discord_id", "cat_others_id"):
            val = int(st.get(k) or 0)
            if val > 0:
                out.add(val)
        return out

    def _is_ticket_channel(self, channel: discord.abc.GuildChannel) -> bool:
        if not isinstance(channel, discord.TextChannel):
            return False
        cat_ids = self._get_ticket_category_ids(channel.guild.id)
        if channel.category_id and channel.category_id in cat_ids:
            return True
        cname = channel.name.lower()
        if any(cname.startswith(p) for p in ("ticket-", "mua-", "help-", "order-", "don-", "bh-", "baohanh-", "hotro-")):
            return True
        topic = (channel.topic or "").lower()
        if "ticket" in topic or "khách hàng" in topic or "uid:" in topic:
            return True
        return False

    def _detect_ticket_customer_id(self, channel: discord.abc.GuildChannel) -> Optional[int]:
        if not isinstance(channel, discord.TextChannel):
            return None
        # 1. Check channel topic for user ID / mention
        topic = channel.topic or ""
        m_topic = re.search(r"(?:user_id|uid|khách|customer|owner)[^\d]{0,12}(\d{15,22})", topic, re.IGNORECASE)
        if m_topic:
            return int(m_topic.group(1))
        m_mention = re.search(r"<@!?(\d{15,22})>", topic)
        if m_mention:
            return int(m_mention.group(1))

        # 2. Check explicit Member permission overwrites (exclude bots & staff)
        for target, ow in channel.overwrites.items():
            if isinstance(target, discord.Member) and not target.bot:
                if ow.view_channel is True and not self._is_staff(target):
                    return target.id

        # 3. Check legit_orders / pending_payments by channel_id
        try:
            with self._connect() as conn:
                for tbl, col in (("legit_orders", "customer_id"), ("pending_payments", "user_id")):
                    try:
                        row = conn.execute(
                            f"SELECT {col} FROM {tbl} WHERE channel_id = ? AND {col} > 0 ORDER BY rowid DESC LIMIT 1",
                            (channel.id,),
                        ).fetchone()
                        if row and int(row[col] or 0) > 0:
                            return int(row[col])
                    except Exception:
                        continue
        except Exception:
            pass

        # 4. Trailing snowflake in channel name
        m_name = re.search(r"(\d{17,20})$", channel.name)
        if m_name:
            return int(m_name.group(1))
        return None

    async def _restore_saved_presence(self) -> None:
        if self._presence_restored:
            return
        self._presence_restored = True
        try:
            st_key = self._get_setting("global", "presence_status", "").strip().lower()
            msg_txt = self._get_setting("global", "presence_message", "").strip()
            if not st_key and not msg_txt:
                return
            status_enum = STATUS_MAP.get(st_key, (discord.Status.online, ""))[0]
            activity = discord.CustomActivity(name=msg_txt[:128]) if msg_txt else None
            await self.bot.change_presence(status=status_enum, activity=activity)
            print(f"✨ [MKParity] Đã khôi phục trạng thái bot: {st_key or 'online'} | {msg_txt}")
        except Exception as e:
            print(f"⚠️ [MKParity] Không thể khôi phục trạng thái bot: {e}")

    # =========================================================================
    # SECTION 1: VOUCHER SYSTEM
    # =========================================================================
    def _build_voucher_embed(
        self,
        guild: Optional[discord.Guild],
        code: str,
        remaining_qty: int,
        expiry_ts: int,
        expiry_display: str,
        product_restriction: str,
        discount_display: str,
    ) -> discord.Embed:
        boom = resolve_ui_emoji(self.bot, guild, "boom", "🎉")
        prod_text = f"`{product_restriction}`" if product_restriction else "áp dụng với tất cả mặt hàng"
        status_note = "\n\n> *__**⚠️ Voucher này đã hết lượt nhận!**__*" if remaining_qty <= 0 else ""
        return build_mk_embed(
            self.bot,
            guild,
            description=(
                f"## {boom} Thả Boom Voucher!\n"
                f"__**Tên:**__ `{code}`\n"
                f"__**Số lượng còn lại:**__ `{max(0, remaining_qty)}`\n"
                f"__**Hạn dùng:**__ `{expiry_display}` (<t:{expiry_ts}:R>)\n"
                f"__**Dành cho:**__ {prod_text}\n"
                f"__**Giảm:**__ **{discount_display}**"
                f"{status_note}"
            ),
            color=COLOR_DARK,
        )

    def _build_voucher_view(
        self,
        guild: Optional[discord.Guild],
        voucher_id: int,
        disabled: bool = False,
    ) -> ui.View:
        btn = ui.Button(
            label="Hết Lượt" if disabled else "Lụm Voucher",
            style=discord.ButtonStyle.secondary if disabled else discord.ButtonStyle.success,
            custom_id=f"mk:claim_voucher:{voucher_id}",
            emoji=_safe_component_emoji(self.bot, guild, "claim", "🎁"),
            disabled=disabled,
        )
        return _build_stateless_view([btn])

    def _create_voucher_db(
        self,
        guild_id: int,
        code: str,
        quantity: int,
        expiry_raw: str,
        discount_raw: str,
        product_restriction: str,
        channel_id: int,
        created_by: int,
    ) -> Dict[str, Any]:
        clean_code = re.sub(r"\s+", "", str(code or "").strip().upper())[:40]
        if not clean_code:
            raise ValueError("Mã voucher không được để trống!")
        if quantity <= 0 or quantity > 100000:
            raise ValueError("Số lượng voucher phải nằm trong khoảng `1` đến `100.000`!")

        exp_ts, exp_disp = _parse_voucher_expiry(expiry_raw)
        disc_type, disc_val, disc_disp = _parse_voucher_discount(discount_raw)
        clean_prod = str(product_restriction or "").strip()[:120]
        scope_key = resolve_scope_key(self._db_path(), guild_id, "vouchers")
        now = int(time.time())

        with self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO vouchers (
                        guild_id, scope_key, code, initial_quantity, remaining_quantity,
                        expiry_timestamp, expiry_display, discount_type, discount_value,
                        discount_display, product_restriction, channel_id, message_id,
                        created_by, created_at, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 'active')
                    """,
                    (
                        guild_id, scope_key, clean_code, quantity, quantity,
                        exp_ts, exp_disp, disc_type, disc_val, disc_disp,
                        clean_prod, channel_id, created_by, now,
                    ),
                )
                vid = int(cur.lastrowid)
                conn.commit()
            except sqlite3.IntegrityError:
                raise ValueError(f"Mã voucher `{clean_code}` đã tồn tại trong phạm vi này! Vui lòng chọn mã khác.")

        return {
            "voucher_id": vid,
            "code": clean_code,
            "remaining_quantity": quantity,
            "expiry_timestamp": exp_ts,
            "expiry_display": exp_disp,
            "discount_type": disc_type,
            "discount_value": disc_val,
            "discount_display": disc_disp,
            "product_restriction": clean_prod,
        }

    def _claim_voucher_atomic(self, guild_id: int, user_id: int, voucher_id: int) -> Dict[str, Any]:
        """Atomic SQLite voucher claim (fixes mkbot's broken JS destructuring bug cleanly)."""
        now = int(time.time())
        conn = self._raw_connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            v = conn.execute("SELECT * FROM vouchers WHERE voucher_id = ?", (int(voucher_id),)).fetchone()
            if not v:
                conn.rollback()
                return {"ok": False, "message": "Voucher không tồn tại trong hệ thống!"}
            if str(v["status"]) != "active":
                conn.rollback()
                return {"ok": False, "message": "Voucher này đã ngừng hoạt động!"}
            if int(v["expiry_timestamp"]) <= now:
                conn.rollback()
                return {"ok": False, "message": "Voucher này đã hết hạn sử dụng!"}
            if int(v["remaining_quantity"]) <= 0:
                conn.rollback()
                return {"ok": False, "message": "Voucher này đã hết lượt nhận!"}

            dup = conn.execute(
                "SELECT 1 FROM user_vouchers WHERE user_id = ? AND voucher_id = ?",
                (int(user_id), int(voucher_id)),
            ).fetchone()
            if dup:
                conn.rollback()
                return {"ok": False, "message": f"Bạn đã lụm voucher `{v['code']}` trước đó rồi!"}

            cur = conn.execute(
                "UPDATE vouchers SET remaining_quantity = remaining_quantity - 1 WHERE voucher_id = ? AND remaining_quantity > 0",
                (int(voucher_id),),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return {"ok": False, "message": "Voucher này vừa hết lượt nhận!"}

            conn.execute(
                """
                INSERT INTO user_vouchers (guild_id, scope_key, user_id, voucher_id, claimed_at, status)
                VALUES (?, ?, ?, ?, ?, 'claimed')
                """,
                (int(guild_id), str(v["scope_key"]), int(user_id), int(voucher_id), now),
            )
            new_rem = max(0, int(v["remaining_quantity"]) - 1)
            conn.commit()
            return {
                "ok": True,
                "voucher": dict(v),
                "remaining_quantity": new_rem,
            }
        except sqlite3.IntegrityError:
            conn.rollback()
            return {"ok": False, "message": "Bạn đã nhận voucher này rồi!"}
        finally:
            conn.close()

    def _get_user_active_vouchers(self, guild_id: int, user_id: int) -> List[Dict[str, Any]]:
        now = int(time.time())
        scope_key = resolve_scope_key(self._db_path(), guild_id, "vouchers")
        scopes = [scope_key] if scope_key == f"guild:{guild_id}" else [scope_key, f"guild:{guild_id}"]
        placeholders = ",".join("?" for _ in scopes)
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"""
                    SELECT v.*, uv.id AS uv_id, uv.claimed_at, uv.status AS uv_status
                    FROM user_vouchers uv
                    JOIN vouchers v ON uv.voucher_id = v.voucher_id
                    WHERE uv.user_id = ?
                      AND uv.status = 'claimed'
                      AND v.status = 'active'
                      AND v.expiry_timestamp > ?
                      AND v.scope_key IN ({placeholders})
                    ORDER BY v.expiry_timestamp ASC
                    """,
                    (int(user_id), now, *scopes),
                ).fetchall()
                return [dict(r) for r in rows]
        except Exception:
            return []

    @app_commands.command(name="voucher", description="Thả Boom Voucher giảm giá cho thành viên (Admin)")
    @app_commands.describe(
        code="Mã voucher (VD: KM50, SALE10)",
        quantity="Số lượng phát hành",
        expiry="Hạn dùng (VD: 1h, 3d, 1m hoặc 31/12/2026)",
        discount="Mức giảm (VD: 20k hoặc 10%)",
        product_restriction="Chỉ áp dụng cho sản phẩm (bỏ trống = tất cả)",
    )
    async def slash_voucher(
        self,
        interaction: discord.Interaction,
        code: str,
        quantity: app_commands.Range[int, 1, 100000],
        expiry: str,
        discount: str,
        product_restriction: Optional[str] = None,
    ) -> None:
        if not interaction.guild or not self._is_admin(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin mới có quyền tạo voucher!"),
                ephemeral=True,
            )
        try:
            v = self._create_voucher_db(
                interaction.guild.id,
                code,
                int(quantity),
                expiry,
                discount,
                product_restriction or "",
                interaction.channel_id or 0,
                interaction.user.id,
            )
            embed = self._build_voucher_embed(
                interaction.guild,
                v["code"],
                v["remaining_quantity"],
                v["expiry_timestamp"],
                v["expiry_display"],
                v["product_restriction"],
                v["discount_display"],
            )
            view = self._build_voucher_view(interaction.guild, v["voucher_id"])
            await interaction.response.send_message(embed=embed, view=view)
            sent_msg = await interaction.original_response()
            with self._connect() as conn:
                conn.execute(
                    "UPDATE vouchers SET channel_id = ?, message_id = ? WHERE voucher_id = ?",
                    (sent_msg.channel.id, sent_msg.id, v["voucher_id"]),
                )
                conn.commit()
        except ValueError as ve:
            await interaction.response.send_message(reply_err(self.bot, interaction.guild, str(ve)), ephemeral=True)
        except Exception as e:
            msg = reply_err(self.bot, interaction.guild, f"Lỗi khi tạo voucher: `{e}`")
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)

    async def _handle_voucher_create_text(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild,
        author: discord.Member,
        args: List[str],
    ) -> None:
        if not self._is_admin(author):
            await channel.send(reply_err(self.bot, guild, "Chỉ Admin mới có quyền tạo voucher!"))
            return
        if len(args) < 4:
            await channel.send(
                reply_err(
                    self.bot,
                    guild,
                    "Cú pháp sai! Dùng: `.voucher <mã> <số_lượng> <hạn_dùng> <giảm> [sản_phẩm]`",
                    example="`.voucher KM50 10 3d 20k` hoặc `+voucher SALE10 20 31/12/2026 10% Nitro`",
                )
            )
            return
        code = args[0]
        try:
            qty = int(args[1])
        except ValueError:
            await channel.send(reply_err(self.bot, guild, "Số lượng voucher phải là số nguyên dương!"))
            return
        expiry = args[2]
        discount = args[3]
        product_restriction = " ".join(args[4:]).strip()
        try:
            v = self._create_voucher_db(
                guild.id,
                code,
                qty,
                expiry,
                discount,
                product_restriction,
                getattr(channel, "id", 0),
                author.id,
            )
            embed = self._build_voucher_embed(
                guild,
                v["code"],
                v["remaining_quantity"],
                v["expiry_timestamp"],
                v["expiry_display"],
                v["product_restriction"],
                v["discount_display"],
            )
            view = self._build_voucher_view(guild, v["voucher_id"])
            sent_msg = await channel.send(embed=embed, view=view)
            with self._connect() as conn:
                conn.execute(
                    "UPDATE vouchers SET channel_id = ?, message_id = ? WHERE voucher_id = ?",
                    (sent_msg.channel.id, sent_msg.id, v["voucher_id"]),
                )
                conn.commit()
        except ValueError as ve:
            await channel.send(reply_err(self.bot, guild, str(ve)))
        except Exception as e:
            await channel.send(reply_err(self.bot, guild, f"Lỗi khi tạo voucher: `{e}`"))

    @commands.command(name="voucher", aliases=["taovoucher"])
    async def cmd_voucher(self, ctx: commands.Context, *, raw_args: str = "") -> None:
        """Tạo voucher thả boom: .voucher <mã> <số_lượng> <hạn_dùng> <giảm> [sản_phẩm]"""
        if not ctx.guild:
            return
        await self._handle_voucher_create_text(ctx.channel, ctx.guild, ctx.author, raw_args.split())

    def _build_my_vouchers_embed(self, guild: discord.Guild, user: discord.abc.User) -> discord.Embed:
        vouchers = self._get_user_active_vouchers(guild.id, user.id)
        v_em = resolve_ui_emoji(self.bot, guild, "voucher", "🎟️")
        if not vouchers:
            desc = (
                fmt_callout(f"Kho Voucher của {user.display_name}", "Hiện tại chưa có voucher khả dụng nào.")
                + "\n\n*Hãy săn các đợt thả boom voucher tại server và bấm **Lụm Voucher** nhé!*"
            )
        else:
            lines = []
            for v in vouchers[:20]:
                restr = f" · SP: `{v['product_restriction']}`" if v["product_restriction"] else " · Tất cả SP"
                lines.append(
                    f"• {v_em} **`{v['code']}`** — Giảm **`{v['discount_display']}`**{restr} | HSD: <t:{v['expiry_timestamp']}:R>"
                )
            desc = (
                fmt_callout(f"Kho Voucher của {user.display_name}", f"Bạn đang có {len(vouchers)} voucher khả dụng")
                + "\n\n"
                + "\n".join(lines)
                + "\n\n*Bấm nút **Sài voucher** trên thẻ thanh toán trong Ticket để áp mã giảm giá!*"
            )
        return build_mk_embed(
            self.bot,
            guild,
            title=f"{v_em} KHO VOUCHER CÁ NHÂN",
            description=desc,
            color=COLOR_DARK,
            thumbnail_url=user.display_avatar.url,
        )

    @app_commands.command(name="myvouchers", description="Xem danh sách voucher khả dụng bạn đã lụm")
    async def slash_myvouchers(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.bot, None, "Lệnh này chỉ dùng trong máy chủ!"),
                ephemeral=True,
            )
        embed = self._build_my_vouchers_embed(interaction.guild, interaction.user)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.command(name="myvouchers", aliases=["vouchers", "khovoucher"])
    async def cmd_myvouchers(self, ctx: commands.Context, member: Optional[discord.Member] = None) -> None:
        """Xem kho voucher khả dụng: .myvouchers [@user]"""
        if not ctx.guild:
            return
        target = member if (member and self._is_staff(ctx.author)) else ctx.author
        embed = self._build_my_vouchers_embed(ctx.guild, target)
        await ctx.reply(embed=embed, mention_author=False)

    async def handle_apply_voucher_submit(
        self,
        interaction: discord.Interaction,
        bill_ref: str,
        code_input: str,
        target_message: Optional[discord.Message],
    ) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                reply_err(self.bot, None, "Lệnh chỉ dùng trong server!"),
                ephemeral=True,
            )

        meta_raw = self._get_setting(f"guild:{interaction.guild.id}", f"paybill:{bill_ref}", "")
        if not meta_raw:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Không tìm thấy đơn thanh toán `{bill_ref}`!"),
                ephemeral=True,
            )
        try:
            bill = json.loads(meta_raw)
        except Exception:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Dữ liệu đơn thanh toán bị lỗi!"),
                ephemeral=True,
            )

        if bill.get("status") != "pending":
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Đơn thanh toán này đã được xác nhận hoặc hủy trước đó!"),
                ephemeral=True,
            )
        if bill.get("voucher_applied"):
            return await interaction.response.send_message(
                reply_err(
                    self.bot,
                    interaction.guild,
                    f"Đơn này đã áp dụng voucher `{bill['voucher_applied']}` rồi! Mỗi đơn chỉ áp dụng tối đa 1 voucher.",
                ),
                ephemeral=True,
            )

        now = int(time.time())
        scope_key = resolve_scope_key(self._db_path(), interaction.guild.id, "vouchers")
        scopes = [scope_key] if scope_key == f"guild:{interaction.guild.id}" else [scope_key, f"guild:{interaction.guild.id}"]
        placeholders = ",".join("?" for _ in scopes)

        conn = self._raw_connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                f"""
                SELECT v.*, uv.id AS uv_id
                FROM user_vouchers uv
                JOIN vouchers v ON uv.voucher_id = v.voucher_id
                WHERE uv.user_id = ?
                  AND v.code = ?
                  AND uv.status = 'claimed'
                  AND v.status = 'active'
                  AND v.expiry_timestamp > ?
                  AND v.scope_key IN ({placeholders})
                LIMIT 1
                """,
                (interaction.user.id, code_input, now, *scopes),
            ).fetchone()
            if not row:
                conn.rollback()
                return await interaction.response.send_message(
                    reply_err(
                        self.bot,
                        interaction.guild,
                        f"Bạn không sở hữu voucher `{code_input}` khả dụng hoặc voucher đã hết hạn!",
                    ),
                    ephemeral=True,
                )

            prod_restr = str(row["product_restriction"] or "").strip()
            bill_prod = str(bill.get("product_name") or "").strip()
            if prod_restr:
                r_low = prod_restr.lower()
                b_low = bill_prod.lower()
                if r_low not in b_low and b_low not in r_low:
                    conn.rollback()
                    return await interaction.response.send_message(
                        reply_err(
                            self.bot,
                            interaction.guild,
                            f"Voucher `{code_input}` chỉ áp dụng cho sản phẩm **`{prod_restr}`** (đơn hiện tại: `{bill_prod}`)!",
                        ),
                        ephemeral=True,
                    )

            orig_amount = int(bill.get("total_amount") or 0)
            if row["discount_type"] == "percent":
                discount_amt = (orig_amount * int(row["discount_value"])) // 100
            else:
                discount_amt = int(row["discount_value"])
            discount_amt = min(orig_amount, max(0, discount_amt))
            new_amount = max(0, orig_amount - discount_amt)

            conn.execute(
                "UPDATE user_vouchers SET status = 'used', used_at = ?, used_bill_id = ? WHERE id = ?",
                (now, bill_ref, int(row["uv_id"])),
            )
            try:
                conn.execute(
                    "UPDATE pending_payments SET amount = ? WHERE code = ? AND guild_id = ?",
                    (new_amount, bill_ref, interaction.guild.id),
                )
            except Exception:
                pass
            conn.commit()
        finally:
            conn.close()

        bill["original_amount"] = orig_amount
        bill["total_amount"] = new_amount
        bill["voucher_applied"] = code_input
        bill["voucher_discount_display"] = str(row["discount_display"])
        bill["voucher_discount_amount"] = discount_amt
        if not bill.get("customer_id"):
            bill["customer_id"] = interaction.user.id
        self._set_setting(f"guild:{interaction.guild.id}", f"paybill:{bill_ref}", json.dumps(bill, ensure_ascii=False))

        # Update original Payment Embed with strikethrough old price
        msg_to_edit = target_message
        if msg_to_edit is None and interaction.channel and bill.get("message_id"):
            try:
                msg_to_edit = await interaction.channel.fetch_message(int(bill["message_id"]))
            except Exception:
                msg_to_edit = None

        if msg_to_edit:
            try:
                updated_embed = self._build_paybill_embed(interaction.guild, bill)
                await msg_to_edit.edit(embed=updated_embed)
            except Exception:
                pass

        await interaction.response.send_message(
            reply_ok(
                self.bot,
                interaction.guild,
                f"Đã áp dụng voucher **`{code_input}`** (-`{row['discount_display']}`)!\n"
                f"Số tiền cần thanh toán còn lại: ~~`{fmt_vnd(orig_amount)}`~~ ➔ **`{fmt_vnd(new_amount)}`**",
            ),
            ephemeral=True,
        )

    # =========================================================================
    # SECTION 2: DELIVERY (/dl), STATUS (/status), NITRO RANDOM (.ncrd)
    # =========================================================================
    @app_commands.command(name="dl", description="Giao hàng (tài khoản/key/link) cho khách qua DM (ẩn nội dung ở kênh chat)")
    @app_commands.describe(
        user="Khách hàng nhận hàng",
        product="Tên sản phẩm (VD: Netflix, Canva, Nitro...)",
        content="Nội dung tài khoản / key / link giao cho khách (chỉ gửi DM)",
    )
    async def slash_dl(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        product: str,
        content: str,
    ) -> None:
        if not interaction.guild or not self._is_staff(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Staff / Admin mới có quyền dùng lệnh giao hàng `/dl`!"),
                ephemeral=True,
            )
        if user.bot:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Không thể giao hàng cho tài khoản Bot!"),
                ephemeral=True,
            )

        clean_prod = product.strip()
        clean_content = content.strip()
        if not clean_prod or not clean_content:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Tên sản phẩm và nội dung giao hàng không được để trống!"),
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        ship = resolve_ui_emoji(self.bot, interaction.guild, "ship", "📦")
        note = resolve_ui_emoji(self.bot, interaction.guild, "note", "📝")
        prod_em = self._get_product_emoji(interaction.guild, clean_prod)
        prod_disp = f"{prod_em} `{clean_prod}`" if prod_em else f"`{clean_prod}`"
        formatted_body = f"\n```\n{clean_content[:1800]}\n```" if ("\n" in clean_content or len(clean_content) > 80) else f"`{clean_content}`"

        dm_embed = build_mk_embed(
            self.bot,
            interaction.guild,
            description=(
                f"## {ship} __**Sản phẩm của bạn đã được Shipper giao tới rùi nè:**__\n"
                f"• **Sản Phẩm:** {prod_disp}\n"
                f"• **Người giao:** {interaction.user.mention}\n\n"
                f"{note} __**Hàng của bạn:**__ {formatted_body}"
            ),
            color=COLOR_DARK,
            timestamp=True,
        )

        try:
            await user.send(embed=dm_embed)
        except Exception:
            return await interaction.followup.send(
                reply_err(
                    self.bot,
                    interaction.guild,
                    f"Không thể gửi DM cho {user.mention} (khách hàng có thể đang tắt nhận tin nhắn riêng hoặc đã chặn bot)!",
                ),
                ephemeral=True,
            )

        # Public channel confirmation WITHOUT revealing sensitive content
        if interaction.channel:
            try:
                pub_embed = build_mk_embed(
                    self.bot,
                    interaction.guild,
                    description=(
                        f"{ship} **Đã giao hàng {prod_disp} cho {user.mention} qua tin nhắn riêng (DM)!**\n"
                        f"> *__Khách hàng vui lòng kiểm tra hộp thư đến nhé.__*"
                    ),
                    color=COLOR_SUCCESS,
                )
                await interaction.channel.send(content=user.mention, embed=pub_embed)
            except Exception:
                pass

        await interaction.followup.send(
            reply_ok(self.bot, interaction.guild, f"Đã giao hàng {prod_disp} cho {user.mention} qua DM thành công!"),
            ephemeral=True,
        )

    @app_commands.command(name="status", description="Cập nhật trạng thái hiển thị & dòng hoạt động của Bot (Admin/Owner)")
    @app_commands.describe(
        status="Trạng thái hiển thị của Bot",
        message="Nội dung dòng trạng thái hoạt động",
    )
    @app_commands.choices(
        status=[
            app_commands.Choice(name="🟢 Online (Trực tuyến)", value="online"),
            app_commands.Choice(name="🌙 Idle (Chế độ chờ)", value="idle"),
            app_commands.Choice(name="🔴 DND (Bận)", value="dnd"),
            app_commands.Choice(name="⚪ Invisible (Ẩn)", value="invisible"),
        ]
    )
    async def slash_status(
        self,
        interaction: discord.Interaction,
        status: app_commands.Choice[str],
        message: str,
    ) -> None:
        if not self._is_admin(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin / Owner mới có quyền đổi trạng thái Bot!"),
                ephemeral=True,
            )

        clean_msg = message.strip()[:128]
        if not clean_msg:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Nội dung trạng thái không được để trống!"),
                ephemeral=True,
            )

        try:
            status_enum, status_label = STATUS_MAP.get(status.value, (discord.Status.online, "🟢 Online"))
            await self.bot.change_presence(
                status=status_enum,
                activity=discord.CustomActivity(name=clean_msg),
            )
            self._set_setting("global", "presence_status", status.value)
            self._set_setting("global", "presence_message", clean_msg)

            embed = build_mk_embed(
                self.bot,
                interaction.guild,
                title=f"{resolve_ui_emoji(self.bot, interaction.guild, 'star', '✨')} CẬP NHẬT TRẠNG THÁI BOT THÀNH CÔNG",
                description=(
                    f"{fmt_kv('📡', 'Trạng thái', status_label, code=False)}\n"
                    f"{fmt_kv('💬', 'Dòng hoạt động', clean_msg)}\n\n"
                    f"*Đã lưu vào hệ thống (`mk_system_settings`) và sẽ tự động khôi phục khi Bot khởi động lại.*"
                ),
                color=COLOR_SUCCESS,
                timestamp=True,
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Không thể cập nhật trạng thái bot: `{e}`"),
                ephemeral=True,
            )

    @commands.command(name="ncrd", aliases=["nitrorandom"])
    async def cmd_ncrd(
        self,
        ctx: commands.Context,
        prize_type: str = "",
        member: Optional[discord.Member] = None,
    ) -> None:
        """Gửi thẻ trúng thưởng Nitro Random qua DM: .ncrd <bút|basic> <@user>"""
        if not ctx.guild:
            return
        if not self._is_staff(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Staff / Admin mới có quyền dùng `.ncrd`!"))
        if not prize_type or not member:
            return await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    "Thiếu tham số! Cú pháp: `.ncrd <bút|basic> <@user>`",
                    example="`.ncrd bút @KhachHang` hoặc `.ncrd basic @KhachHang`",
                )
            )
        if member.bot:
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Không thể gửi quà cho Bot!"))

        pt = prize_type.strip().lower()
        if pt in ("bút", "but", "boost", "nitroboost"):
            prize_name = "Naich0 Bút (Nitro Boost)"
        elif pt in ("basic", "nitrobasic"):
            prize_name = "Naich0 Basic (Nitro Basic)"
        else:
            return await ctx.reply(
                reply_err(self.bot, ctx.guild, "Loại quà không hợp lệ! Vui lòng chọn `bút` hoặc `basic`.")
            )

        ship = resolve_ui_emoji(self.bot, ctx.guild, "ship", "📦")
        gift = resolve_ui_emoji(self.bot, ctx.guild, "gift", "🎁")
        note = resolve_ui_emoji(self.bot, ctx.guild, "note", "📝")

        guide_img_path = os.path.join(BASE_DIR, "data", "ncrd_guide.png")
        has_img = os.path.isfile(guide_img_path)

        embed = build_mk_embed(
            self.bot,
            ctx.guild,
            description=(
                f"## {ship} Naich0 Rand0m được shipper giao tới bạn rùi nè!\n"
                f"{gift} **Bạn đã trúng:** `{prize_name}`\n\n"
                f"## {note} Cách kiểm tra:\n"
                f"**Vào __Settings__ (biểu tượng bánh răng cưa cạnh profile bạn) ➔ tìm mục __Đăng Ký (Subscriptions)__**"
            ),
            color=COLOR_DARK,
            image_url=("attachment://guide.png" if has_img else None),
            timestamp=True,
        )

        try:
            if has_img:
                await member.send(embed=embed, file=discord.File(guide_img_path, filename="guide.png"))
            else:
                await member.send(embed=embed)
            await ctx.reply(
                reply_ok(self.bot, ctx.guild, f"Đã gửi thẻ quà **`{prize_name}`** qua DM cho {member.mention}!"),
                mention_author=False,
            )
        except Exception:
            await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    f"Không thể gửi DM cho {member.mention} (khách hàng có thể đã tắt nhận tin nhắn từ server).",
                ),
                mention_author=False,
            )

    # =========================================================================
    # SECTION 3: PER-STAFF CUSTOM QR (+qr / .staffqr) & TICKET PAYMENT CARD (.paybill)
    # =========================================================================
    async def _handle_staffqr(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild,
        author: discord.Member,
        args: List[str],
        attachments: Sequence[discord.Attachment],
    ) -> None:
        if not self._is_staff(author):
            await channel.send(reply_err(self.bot, guild, "Chỉ Staff / Admin mới có quyền cài đặt QR cá nhân!"))
            return
        if len(args) < 3:
            await channel.send(
                reply_err(
                    self.bot,
                    guild,
                    "Cú pháp: `.staffqr <stk> <bank> <tên_tk> [link_ảnh_qr]` *(hoặc đính kèm ảnh QR)*",
                    example="`.staffqr 123456789 MB NGUYEN VAN A` hoặc `+qr 123456789 VCB TRAN THI B`",
                )
            )
            return

        stk = args[0].strip()
        bank_code = args[1].strip().upper()
        rest_tokens = list(args[2:])
        qr_url = ""

        # Check explicit image URL at end of args
        if rest_tokens and rest_tokens[-1].startswith(("http://", "https://")):
            qr_url = rest_tokens.pop().strip()

        account_name = " ".join(rest_tokens).strip().upper()
        if not account_name:
            await channel.send(reply_err(self.bot, guild, "Thiếu tên chủ tài khoản ngân hàng!"))
            return

        # Check attached image
        if not qr_url and attachments:
            for att in attachments:
                if (att.content_type and att.content_type.startswith("image/")) or att.filename.lower().endswith(
                    (".png", ".jpg", ".jpeg", ".webp", ".gif")
                ):
                    qr_url = att.url
                    break

        is_auto_qr = False
        if not qr_url:
            qr_url = _build_vietqr_url(bank_code, stk, account_name)
            is_auto_qr = True

        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_qr_setup (guild_id, user_id, bank_code, stk, account_name, qr_image_url, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET
                    bank_code = excluded.bank_code,
                    stk = excluded.stk,
                    account_name = excluded.account_name,
                    qr_image_url = excluded.qr_image_url,
                    updated_at = excluded.updated_at
                """,
                (guild.id, author.id, bank_code, stk, account_name, qr_url, now),
            )
            conn.commit()

        embed = build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title("ĐÃ LƯU QR CÁ NHÂN"),
            description=(
                f"{fmt_kv('👤', 'Nhân viên', author.mention, code=False)}\n"
                f"{fmt_kv('🏦', 'Ngân hàng', bank_code)}\n"
                f"{fmt_kv('💳', 'Số tài khoản', stk)}\n"
                f"{fmt_kv('🪪', 'Chủ tài khoản', account_name)}\n"
                f"{fmt_kv('🖼️', 'Nguồn ảnh QR', 'VietQR tự động' if is_auto_qr else 'Ảnh QR tùy chỉnh')}"
            ),
            color=COLOR_SUCCESS,
            image_url=qr_url,
        )
        await channel.send(embed=embed)

    @commands.command(name="staffqr", aliases=["setstaffqr", "myqr"])
    async def cmd_staffqr(self, ctx: commands.Context, *, raw_args: str = "") -> None:
        """Cài đặt QR thanh toán cá nhân cho Staff: .staffqr <stk> <bank> <tên_tk> [url/ảnh]"""
        if not ctx.guild:
            return
        await self._handle_staffqr(ctx.channel, ctx.guild, ctx.author, raw_args.split(), ctx.message.attachments)

    def _get_staff_or_guild_qr(self, guild_id: int, staff_id: int) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Return (qr_dict, is_custom_static_image). Falls back to guild store_settings QR cleanly."""
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM user_qr_setup WHERE guild_id = ? AND user_id = ?",
                    (guild_id, staff_id),
                ).fetchone()
                if row and str(row["stk"] or "").strip():
                    img = str(row["qr_image_url"] or "").strip()
                    is_static = bool(img) and ("qr.sepay.vn/img" not in img and "img.vietqr.io" not in img)
                    return {
                        "bank_code": str(row["bank_code"] or "MB").strip().upper(),
                        "stk": str(row["stk"]).strip(),
                        "account_name": str(row["account_name"] or "").strip().upper(),
                        "qr_image_url": img,
                        "source": "staff",
                    }, is_static
        except Exception:
            pass

        st = self._get_guild_settings(guild_id)
        acc_no = str(st.get("account_no") or "").strip()
        bank_code = str(st.get("bank_code") or "MB").strip().upper()
        acc_name = str(st.get("account_name") or "CHU CUA HANG").strip().upper()
        if acc_no and acc_no != "0000000000":
            return {
                "bank_code": bank_code,
                "stk": acc_no,
                "account_name": acc_name,
                "qr_image_url": "",
                "source": "guild",
            }, False
        return None, False

    def _build_paybill_embed(self, guild: discord.Guild, bill: Dict[str, Any], confirmed: bool = False) -> discord.Embed:
        uid_em = resolve_ui_emoji(self.bot, guild, "user_id", "🪪")
        ship_em = resolve_ui_emoji(self.bot, guild, "ship", "📦")
        note_em = resolve_ui_emoji(self.bot, guild, "note", "📝")
        money_em = resolve_ui_emoji(self.bot, guild, "money", "💳")

        title_text = ornamental_title("ĐÃ XÁC NHẬN THANH TOÁN") if confirmed else ornamental_title("THANH TOÁN")
        bill_ref = str(bill.get("bill_ref") or "")
        total_amt = int(bill.get("total_amount") or 0)
        orig_amt = int(bill.get("original_amount") or total_amt)
        voucher_code = str(bill.get("voucher_applied") or "")
        voucher_disp = str(bill.get("voucher_discount_display") or "")

        if voucher_code and orig_amt != total_amt:
            amount_value = (
                f"~~`{fmt_vnd(orig_amt)}`~~ ➔ **`{fmt_vnd(total_amt)}`**\n"
                f"*(Áp dụng voucher `{voucher_code}`: -{voucher_disp})*"
            )
        else:
            amount_value = f"**`{fmt_vnd(total_amt)}`**"

        if confirmed:
            desc = fmt_callout(
                "Thanh toán đã được xác nhận thành công!",
                f"Mã đơn: {bill_ref} • Xác nhận bởi Admin/Staff",
            )
        else:
            desc = fmt_callout(
                "Xin vui lòng bạn thanh toán theo phương thức bên dưới!",
                f"Mã đơn / Nội dung CK: {bill_ref}",
            )

        is_static = bool(bill.get("is_static_qr"))
        img_url = str(bill.get("qr_image_url") or "")
        if not is_static:
            img_url = _build_vietqr_url(
                bill.get("bank_code", "MB"),
                bill.get("stk", ""),
                bill.get("account_name", ""),
                amount=total_amt,
                add_info=bill_ref,
            )

        embed = build_mk_embed(
            self.bot,
            guild,
            title=title_text,
            description=desc,
            color=COLOR_SUCCESS if confirmed else COLOR_DARK,
            image_url=img_url if img_url else None,
            timestamp=True,
        )
        embed.add_field(name="🏦 Tên Bank", value=f"`{bill.get('bank_code', 'N/A')}`", inline=True)
        embed.add_field(name=f"{uid_em} Chủ TK", value=f"`{bill.get('account_name', 'N/A')}`", inline=True)
        embed.add_field(name="💳 Số Tài Khoản", value=f"`{bill.get('stk', 'N/A')}`", inline=False)
        embed.add_field(name=f"{ship_em} Sản Phẩm", value=f"`{bill.get('product_name', 'Sản phẩm')}`", inline=True)
        embed.add_field(name=f"{note_em} Số Lượng", value=f"`x{bill.get('quantity', 1)}`", inline=True)
        embed.add_field(name=f"{money_em} Tổng Số Tiền", value=amount_value, inline=False)
        return embed

    def _build_paybill_view(self, guild: discord.Guild, bill_ref: str, confirmed: bool = False) -> ui.View:
        btn_confirm = ui.Button(
            label="Đã Nhận",
            style=discord.ButtonStyle.success,
            custom_id=f"mk:pay_confirm:{bill_ref}",
            emoji=_safe_component_emoji(self.bot, guild, "yes", "✅"),
            disabled=confirmed,
        )
        btn_voucher = ui.Button(
            label="Sài voucher",
            style=discord.ButtonStyle.secondary,
            custom_id=f"mk:apply_voucher:{bill_ref}",
            emoji=_safe_component_emoji(self.bot, guild, "voucher", "🎟️"),
            disabled=confirmed,
        )
        return _build_stateless_view([btn_confirm, btn_voucher])

    async def _handle_paybill(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild,
        author: discord.Member,
        args: List[str],
    ) -> None:
        if not self._is_staff(author):
            await channel.send(reply_err(self.bot, guild, "Chỉ Staff / Admin mới có quyền tạo thẻ thanh toán!"))
            return
        if len(args) < 1:
            await channel.send(
                reply_err(
                    self.bot,
                    guild,
                    "Cú pháp: `.paybill <số_tiền> [số_lượng=1] [@staff] [tên_sản_phẩm]`",
                    example="`.paybill 50k 2 @Staff Nitro Boost` hoặc `.paybill 120k 1 Netflix`",
                )
            )
            return

        tokens = list(args)
        staff_id = author.id
        # Flexible: detect leading @staff mention/ID
        first_uid = _extract_user_id_token(tokens[0])
        if first_uid and guild.get_member(first_uid):
            staff_id = first_uid
            tokens.pop(0)

        if not tokens:
            await channel.send(reply_err(self.bot, guild, "Vui lòng nhập số tiền cần thanh toán!"))
            return

        try:
            unit_amount = parse_money_vnd(tokens[0])
            if unit_amount <= 0:
                raise ValueError()
        except Exception:
            await channel.send(reply_err(self.bot, guild, "Định dạng số tiền không hợp lệ! (VD: `50k`, `150.000`, `1.2m`)"))
            return
        tokens.pop(0)

        quantity = 1
        if tokens:
            qty_raw = tokens[0].strip().lower().lstrip("x")
            if re.fullmatch(r"\d+", qty_raw) and int(qty_raw) <= 9999:
                q_val = int(qty_raw)
                if q_val > 0:
                    quantity = q_val
                    tokens.pop(0)

        product_tokens: List[str] = []
        for tok in tokens:
            uid = _extract_user_id_token(tok)
            if uid and staff_id == author.id and guild.get_member(uid):
                staff_id = uid
                continue
            product_tokens.append(tok)

        product_name = " ".join(product_tokens).strip()[:120] or "Sản phẩm Store"
        qr_info, is_static_qr = self._get_staff_or_guild_qr(guild.id, staff_id)
        if not qr_info:
            await channel.send(
                reply_err(
                    self.bot,
                    guild,
                    f"Chưa có thông tin QR của <@{staff_id}> hoặc QR mặc định của Server! "
                    f"Hãy cài bằng `.staffqr <stk> <bank> <tên_tk>` (hoặc `.setupqr`).",
                )
            )
            return

        total_amount = unit_amount * quantity
        bill_ref = _gen_ref_code("PB", 6)
        customer_id = self._detect_ticket_customer_id(channel) if isinstance(channel, discord.TextChannel) else None

        bill_data: Dict[str, Any] = {
            "bill_ref": bill_ref,
            "guild_id": guild.id,
            "channel_id": getattr(channel, "id", 0),
            "staff_id": staff_id,
            "customer_id": int(customer_id or 0),
            "product_name": product_name,
            "unit_amount": unit_amount,
            "quantity": quantity,
            "original_amount": total_amount,
            "total_amount": total_amount,
            "bank_code": qr_info["bank_code"],
            "stk": qr_info["stk"],
            "account_name": qr_info["account_name"],
            "qr_image_url": qr_info["qr_image_url"],
            "is_static_qr": is_static_qr,
            "status": "pending",
            "voucher_applied": "",
            "created_at": int(time.time()),
            "message_id": 0,
        }

        embed = self._build_paybill_embed(guild, bill_data, confirmed=False)
        view = self._build_paybill_view(guild, bill_ref, confirmed=False)
        sent_msg = await channel.send(embed=embed, view=view)
        bill_data["message_id"] = sent_msg.id

        # Persist in mk_system_settings & pending_payments (compatible with SePay & restarts)
        self._set_setting(f"guild:{guild.id}", f"paybill:{bill_ref}", json.dumps(bill_data, ensure_ascii=False))
        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO pending_payments
                        (code, guild_id, channel_id, user_id, amount, note, created_at, status, expires_at, message_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                    """,
                    (
                        bill_ref,
                        guild.id,
                        sent_msg.channel.id,
                        int(customer_id or 0),
                        total_amount,
                        f"{product_name} x{quantity}",
                        now_str,
                        time.time() + 86400,
                        sent_msg.id,
                    ),
                )
                conn.commit()
        except Exception:
            pass

    @commands.command(name="paybill", aliases=["thanhtoan", "billqr"])
    async def cmd_paybill(self, ctx: commands.Context, *, raw_args: str = "") -> None:
        """Tạo thẻ thanh toán Ticket kèm QR + nút Đã Nhận & Sài voucher: .paybill <tiền> <sl> [@staff] [sản_phẩm]"""
        if not ctx.guild:
            return
        await self._handle_paybill(ctx.channel, ctx.guild, ctx.author, raw_args.split())

    async def _handle_pay_confirm_click(self, interaction: discord.Interaction, bill_ref: str) -> None:
        if not interaction.guild or not self._is_staff(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin / Staff mới có quyền xác nhận thanh toán!"),
                ephemeral=True,
            )

        meta_raw = self._get_setting(f"guild:{interaction.guild.id}", f"paybill:{bill_ref}", "")
        if not meta_raw:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Không tìm thấy dữ liệu đơn `{bill_ref}`!"),
                ephemeral=True,
            )
        bill = json.loads(meta_raw)
        if bill.get("status") != "pending":
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Đơn thanh toán này đã được xác nhận trước đó rồi!"),
                ephemeral=True,
            )

        await interaction.response.defer()
        bill["status"] = "paid"
        bill["confirmed_by"] = interaction.user.id
        bill["confirmed_at"] = int(time.time())
        self._set_setting(f"guild:{interaction.guild.id}", f"paybill:{bill_ref}", json.dumps(bill, ensure_ascii=False))

        final_amount = int(bill.get("total_amount") or 0)
        customer_id = int(bill.get("customer_id") or 0)
        if not customer_id and isinstance(interaction.channel, discord.TextChannel):
            customer_id = int(self._detect_ticket_customer_id(interaction.channel) or 0)

        now_dt = datetime.now(VN_TZ)
        try:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE pending_payments SET status = 'paid' WHERE code = ? AND guild_id = ?",
                    (bill_ref, interaction.guild.id),
                )
                if customer_id > 0 and final_amount > 0:
                    conn.execute(
                        """
                        INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            interaction.guild.id,
                            interaction.user.id,
                            customer_id,
                            final_amount,
                            f"{bill.get('product_name', 'Sản phẩm')} x{bill.get('quantity', 1)} ({bill_ref})",
                            now_dt.strftime("%H:%M %d/%m/%Y"),
                            now_dt.strftime("%Y-%m-%d"),
                            now_dt.strftime("%Y-%m"),
                        ),
                    )
                conn.commit()
        except Exception as e:
            print(f"⚠️ [MKParity] Lỗi ghi nhận đơn paybill {bill_ref}: {e}")

        # Edit original payment card
        try:
            confirmed_embed = self._build_paybill_embed(interaction.guild, bill, confirmed=True)
            disabled_view = self._build_paybill_view(interaction.guild, bill_ref, confirmed=True)
            if interaction.message:
                await interaction.message.edit(embed=confirmed_embed, view=disabled_view)
        except Exception:
            pass

        # Send follow-up confirmation callout embed
        if interaction.channel:
            prod_summary = f"{bill.get('product_name')} (x{bill.get('quantity', 1)})"
            done_embed = build_mk_embed(
                self.bot,
                interaction.guild,
                description=fmt_callout(
                    "Đơn hàng của bạn đã được duyệt!",
                    "💤 Vui lòng đợi đơn hàng được xử lý bởi đội ngũ nhân viên!",
                )
                + f"\n\n{fmt_kv('🧾', 'Mã đơn', bill_ref)}"
                + f"\n{fmt_kv('📦', 'Sản phẩm', prod_summary)}"
                + f"\n{fmt_kv('💰', 'Đã thanh toán', fmt_vnd(final_amount))}",
                color=COLOR_SUCCESS,
                timestamp=True,
            )
            await interaction.channel.send(embed=done_embed)

        # Log to store_settings.order_channel_id if configured
        st = self._get_guild_settings(interaction.guild.id)
        order_ch_id = int(st.get("order_channel_id") or 0)
        if order_ch_id:
            order_ch = interaction.guild.get_channel(order_ch_id)
            if isinstance(order_ch, discord.TextChannel):
                arrow = resolve_ui_emoji(self.bot, interaction.guild, "arrow", "▸")
                loading = resolve_ui_emoji(self.bot, interaction.guild, "loading", "⏳")
                prod_em = self._get_product_emoji(interaction.guild, str(bill.get("product_name") or ""))
                p_disp = f"{prod_em} `{bill.get('product_name')}`" if prod_em else f"`{bill.get('product_name')}`"
                cust_mention = f"<@{customer_id}>" if customer_id else "*Khách Ticket*"
                try:
                    await order_ch.send(
                        f"{arrow} `+` **Bill: `{bill_ref}` của {cust_mention} | Sản phẩm: {p_disp} "
                        f"| Số lượng: `x{bill.get('quantity', 1)}` | Giá: `{fmt_vnd(final_amount)}` | {loading} Đang thực hiện**"
                    )
                except Exception:
                    pass

        # Sync VIP roles + refresh money leaderboards
        if customer_id > 0:
            cust_member = interaction.guild.get_member(customer_id)
            if cust_member:
                total_spent, _, _ = self._get_user_spent_synced(interaction.guild.id, customer_id)
                await self._sync_vip_roles_for_member(interaction.guild, cust_member, total_spent)
        await self.refresh_leaderboards(interaction.guild.id, "money")

    # =========================================================================
    # SECTION 4: PROFILE (mk me / .me), SPENDING (+mon/-mon), STAFF (+diem/-diem),
    #            WELCOMER AUTO-POINT & AUTO-UPDATING LEADERBOARDS
    # =========================================================================
    async def _build_me_embed(self, guild: discord.Guild, target: discord.Member) -> discord.Embed:
        total_spent, total_orders, linked_gids = self._get_user_spent_synced(guild.id, target.id)
        vouchers = self._get_user_active_vouchers(guild.id, target.id)

        # Determine earned VIP roles in current guild
        earned_role_mentions: List[str] = []
        try:
            with self._connect() as conn:
                tiers = conn.execute(
                    "SELECT tier_name, required_spent, role_id FROM vip_tiers WHERE guild_id = ? ORDER BY required_spent ASC",
                    (guild.id,),
                ).fetchall()
            for t in tiers:
                if total_spent >= int(t["required_spent"] or 0):
                    r = guild.get_role(int(t["role_id"] or 0))
                    earned_role_mentions.append(r.mention if r else f"`{t['tier_name']}`")
        except Exception:
            pass

        if not earned_role_mentions:
            vip_roles = [r.mention for r in target.roles if "vip" in r.name.lower()]
            role_display = " ".join(vip_roles) if vip_roles else "*Chưa đạt mốc VIP*"
        else:
            role_display = " ".join(earned_role_mentions)

        lich = resolve_ui_emoji(self.bot, guild, "lich", "📅")
        uid_em = resolve_ui_emoji(self.bot, guild, "user_id", "🪪")
        v_em = resolve_ui_emoji(self.bot, guild, "voucher", "🎟️")
        branch_em = resolve_ui_emoji(self.bot, guild, "branch", "🔗")

        sync_note = f"\n{branch_em} *Đồng bộ chi tiêu liên cơ sở ({len(linked_gids)} cơ sở)*" if len(linked_gids) > 1 else ""

        embed = build_mk_embed(
            self.bot,
            guild,
            title=f"{lich} THÔNG TIN TÍCH LŨY",
            description=f"{uid_em} **Thông tin khách hàng:** {target.mention} (`{target.id}`){sync_note}",
            color=COLOR_DARK,
            thumbnail_url=target.display_avatar.url,
            footer_text="Cảm ơn bạn đã đồng hành và ủng hộ Shop! ❤️",
        )
        embed.add_field(
            name="💰 Tổng tích lũy đã mua",
            value=f"**`{fmt_vnd(total_spent)}`** *(~{total_orders} đơn)*",
            inline=True,
        )
        embed.add_field(name="🎖️ Role VIP hiện tại", value=role_display, inline=True)

        if vouchers:
            v_lines = []
            for v in vouchers[:15]:
                for_p = f" (Dành cho: `{v['product_restriction']}`)" if v["product_restriction"] else ""
                v_lines.append(
                    f"• **`{v['code']}`** — Giảm `{v['discount_display']}`{for_p} | HSD: <t:{v['expiry_timestamp']}:R>"
                )
            embed.add_field(name=f"{v_em} Kho Voucher ({len(vouchers)})", value="\n".join(v_lines)[:1024], inline=False)
        else:
            embed.add_field(name=f"{v_em} Kho Voucher", value="*Chưa có voucher nào khả dụng.*", inline=False)

        return embed

    async def _handle_me_profile(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild,
        author: discord.Member,
        args: List[str],
        mentions: Sequence[discord.abc.User] = (),
    ) -> None:
        target: discord.Member = author
        if args and self._is_staff(author):
            found: Optional[discord.Member] = None
            for m in mentions:
                if isinstance(m, discord.Member):
                    found = m
                    break
            if not found:
                uid = _extract_user_id_token(args[0])
                if uid:
                    found = guild.get_member(uid)
                    if not found:
                        try:
                            found = await guild.fetch_member(uid)
                        except Exception:
                            found = None
            if found:
                target = found
        embed = await self._build_me_embed(guild, target)
        await channel.send(embed=embed)

    @commands.command(name="me", aliases=["mkme"])
    async def cmd_me(self, ctx: commands.Context, member: Optional[discord.Member] = None) -> None:
        """Xem thông tin tích lũy chi tiêu, VIP & kho voucher: .me [@user]"""
        if not ctx.guild:
            return
        target = member if (member and self._is_staff(ctx.author)) else ctx.author
        embed = await self._build_me_embed(ctx.guild, target)
        await ctx.reply(embed=embed, mention_author=False)

    @app_commands.command(name="me", description="Xem thông tin tích lũy chi tiêu, hạng VIP và kho Voucher của bạn")
    @app_commands.describe(user="(Staff/Admin) Xem hồ sơ của khách hàng khác")
    async def slash_me(self, interaction: discord.Interaction, user: Optional[discord.Member] = None) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message(
                reply_err(self.bot, None, "Lệnh chỉ dùng trong server!"),
                ephemeral=True,
            )
        target = user if (user and self._is_staff(interaction.user)) else interaction.user
        embed = await self._build_me_embed(interaction.guild, target)
        await interaction.response.send_message(embed=embed)

    async def _handle_mon(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild,
        author: discord.Member,
        args: List[str],
        is_sub: bool,
        mentions: Sequence[discord.abc.User] = (),
    ) -> None:
        if not self._is_admin(author):
            await channel.send(reply_err(self.bot, guild, "Chỉ Admin mới có quyền cộng/trừ chi tiêu (`+mon`/`-mon`)!"))
            return
        if not args:
            sym = "-mon" if is_sub else "+mon"
            await channel.send(
                reply_err(
                    self.bot,
                    guild,
                    f"Cú pháp: `{sym} <@user> <số_tiền> [sản_phẩm/lý_do]`",
                    example=f"`{sym} @KhachHang 50k Nitro` hoặc `{sym} 50k @KhachHang`",
                )
            )
            return

        target: Optional[discord.Member] = None
        amount: Optional[int] = None
        product_tokens: List[str] = []

        for tok in args:
            uid = _extract_user_id_token(tok)
            if uid and target is None:
                m = guild.get_member(uid)
                if not m:
                    try:
                        m = await guild.fetch_member(uid)
                    except Exception:
                        m = None
                if m:
                    target = m
                    continue
            if amount is None:
                try:
                    val = parse_money_vnd(tok)
                    if val > 0:
                        amount = val
                        continue
                except Exception:
                    pass
            product_tokens.append(tok)

        if target is None and mentions:
            for u in mentions:
                if isinstance(u, discord.Member):
                    target = u
                    break
        if target is None and isinstance(channel, discord.TextChannel):
            cid = self._detect_ticket_customer_id(channel)
            if cid:
                target = guild.get_member(cid)

        if not target:
            await channel.send(
                reply_err(self.bot, guild, "Không tìm thấy khách hàng! Vui lòng tag `@user` hoặc chạy lệnh trong kênh Ticket.")
            )
            return
        if amount is None or amount <= 0:
            await channel.send(reply_err(self.bot, guild, "Số tiền không hợp lệ! (VD: `50k`, `150.000`, `1.5m`)"))
            return

        item_label = " ".join(product_tokens).strip()[:120]
        cur_local, _ = self._get_user_spent_single(guild.id, target.id)
        now_dt = datetime.now(VN_TZ)

        if is_sub:
            deduct = min(amount, cur_local) if cur_local > 0 else amount
            delta = -deduct
            label = f"[TRỪ TIỀN] {item_label or 'Điều chỉnh chi tiêu'}"
        else:
            delta = amount
            label = item_label or "Cộng chi tiêu (+mon)"

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sales_orders (guild_id, staff_id, customer_id, amount, item, created_at, day_str, month_str)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild.id,
                    author.id,
                    target.id,
                    delta,
                    label,
                    now_dt.strftime("%H:%M %d/%m/%Y"),
                    now_dt.strftime("%Y-%m-%d"),
                    now_dt.strftime("%Y-%m"),
                ),
            )
            conn.commit()

        new_total, _, _ = self._get_user_spent_synced(guild.id, target.id)
        earned_roles = await self._sync_vip_roles_for_member(guild, target, new_total)
        role_disp = " ".join(r.mention for r in earned_roles) if earned_roles else "*Chưa có mốc VIP*"

        user_em = resolve_ui_emoji(self.bot, guild, "user", "👤")
        yes_em = resolve_ui_emoji(self.bot, guild, "yes", "✅")
        desc_lines = [f"{fmt_kv(user_em, 'Khách hàng', target.mention, code=False)}"]
        if item_label:
            desc_lines.append(fmt_kv("📦", "Ghi chú / SP", item_label))
        desc_lines.append(
            fmt_kv("💵", f"Số tiền đã {'trừ' if is_sub else 'cộng'}", f"{'-' if is_sub else '+'}{fmt_vnd(abs(delta))}")
        )
        desc_lines.append(fmt_kv("💰", "Tổng chi tiêu hiện tại", fmt_vnd(new_total)))
        desc_lines.append(fmt_kv("🎖️", "Role VIP hiện tại", role_disp, code=False))

        embed = build_mk_embed(
            self.bot,
            guild,
            title="📉 ĐÃ TRỪ TIỀN KHÁCH HÀNG" if is_sub else f"{yes_em} ĐÃ CỘNG TIỀN KHÁCH HÀNG",
            description="\n".join(desc_lines),
            color=COLOR_DANGER if is_sub else COLOR_SUCCESS,
            thumbnail_url=target.display_avatar.url,
            timestamp=True,
        )
        await channel.send(embed=embed)
        await self.refresh_leaderboards(guild.id, "money")

    @commands.command(name="mon", aliases=["addmon"])
    async def cmd_mon(self, ctx: commands.Context, *, raw_args: str = "") -> None:
        """Cộng tiền tích lũy khách hàng: .mon <@user> <số_tiền> [sản_phẩm]"""
        if not ctx.guild:
            return
        await self._handle_mon(ctx.channel, ctx.guild, ctx.author, raw_args.split(), is_sub=False, mentions=ctx.message.mentions)

    @commands.command(name="submon")
    async def cmd_submon(self, ctx: commands.Context, *, raw_args: str = "") -> None:
        """Trừ tiền tích lũy khách hàng: .submon <@user> <số_tiền> [lý_do]"""
        if not ctx.guild:
            return
        await self._handle_mon(ctx.channel, ctx.guild, ctx.author, raw_args.split(), is_sub=True, mentions=ctx.message.mentions)

    def _update_staff_points_db(self, guild_id: int, user_id: int, username: str, delta: int) -> int:
        now = int(time.time())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT points FROM staff_points WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            cur = int(row["points"]) if row else 0
            new_pts = max(0, cur + int(delta))
            conn.execute(
                """
                INSERT INTO staff_points (guild_id, user_id, username, points, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET
                    username = excluded.username,
                    points = excluded.points,
                    updated_at = excluded.updated_at
                """,
                (guild_id, user_id, str(username)[:100], new_pts, now),
            )
            conn.commit()
            return new_pts

    async def _handle_diem(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild,
        author: discord.Member,
        args: List[str],
        is_sub: bool,
        mentions: Sequence[discord.abc.User] = (),
    ) -> None:
        if not self._is_admin(author):
            await channel.send(reply_err(self.bot, guild, "Chỉ Admin mới có quyền cộng/trừ điểm nhân viên (`+diem`/`-diem`)!"))
            return
        if len(args) < 2:
            sym = "-diem" if is_sub else "+diem"
            await channel.send(
                reply_err(
                    self.bot,
                    guild,
                    f"Cú pháp: `{sym} <@user> <số_điểm>`",
                    example=f"`{sym} @Staff 5` hoặc `{sym} 5 @Staff`",
                )
            )
            return

        target: Optional[discord.Member] = None
        points: Optional[int] = None
        for tok in args:
            uid = _extract_user_id_token(tok)
            if uid and target is None:
                m = guild.get_member(uid)
                if not m:
                    try:
                        m = await guild.fetch_member(uid)
                    except Exception:
                        m = None
                if m:
                    target = m
                    continue
            if points is None and re.fullmatch(r"\d+", tok.strip()):
                val = int(tok.strip())
                if val > 0:
                    points = val
                    continue

        if target is None and mentions:
            for u in mentions:
                if isinstance(u, discord.Member):
                    target = u
                    break

        if not target or points is None or points <= 0:
            await channel.send(reply_err(self.bot, guild, "Vui lòng nhập đúng `@nhân_viên` và số điểm nguyên dương!"))
            return

        delta = -points if is_sub else points
        new_total = self._update_staff_points_db(guild.id, target.id, target.display_name, delta)

        yes_em = resolve_ui_emoji(self.bot, guild, "yes", "✅")
        uid_em = resolve_ui_emoji(self.bot, guild, "user_id", "🪪")
        action_verb = "trừ" if is_sub else "cộng"
        sign_str = "-" if is_sub else "+"
        embed = build_mk_embed(
            self.bot,
            guild,
            title="📉 ĐÃ TRỪ ĐIỂM NHÂN VIÊN" if is_sub else f"{yes_em} ĐÃ CỘNG ĐIỂM NHÂN VIÊN",
            description=(
                f"{fmt_kv(uid_em, 'Nhân viên', target.mention, code=False)}\n"
                f"{fmt_kv('⭐', f'Điểm đã {action_verb}', f'{sign_str}{points} điểm')}\n"
                f"{fmt_kv('🏆', 'Tổng điểm tích lũy', f'{new_total} điểm')}"
            ),
            color=COLOR_DANGER if is_sub else COLOR_SUCCESS,
            thumbnail_url=target.display_avatar.url,
            timestamp=True,
        )
        await channel.send(embed=embed)
        await self.refresh_leaderboards(guild.id, "staff")

    @commands.command(name="diem", aliases=["adddiem"])
    async def cmd_diem(self, ctx: commands.Context, *, raw_args: str = "") -> None:
        """Cộng điểm nhân viên: .diem <@user> <số_điểm>"""
        if not ctx.guild:
            return
        await self._handle_diem(ctx.channel, ctx.guild, ctx.author, raw_args.split(), is_sub=False, mentions=ctx.message.mentions)

    @commands.command(name="subdiem")
    async def cmd_subdiem(self, ctx: commands.Context, *, raw_args: str = "") -> None:
        """Trừ điểm nhân viên: .subdiem <@user> <số_điểm>"""
        if not ctx.guild:
            return
        await self._handle_diem(ctx.channel, ctx.guild, ctx.author, raw_args.split(), is_sub=True, mentions=ctx.message.mentions)

    @commands.command(name="setwelcomer")
    async def cmd_setwelcomer(self, ctx: commands.Context, role_arg: str = "") -> None:
        """Cài Role Welcomer nhận +2 điểm tự động khi chào thành viên mới: .setwelcomer <@role|off>"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền cấu hình Welcomer Role!"))
        if role_arg.strip().lower() in ("off", "none", "0", "clear"):
            self._del_setting(f"guild:{ctx.guild.id}", "welcomer_role_id")
            return await ctx.reply(reply_ok(self.bot, ctx.guild, "Đã xóa cấu hình Role Welcomer riêng (mặc định Staff vẫn được tính)."))
        role = ctx.message.role_mentions[0] if ctx.message.role_mentions else None
        if not role and role_arg:
            rid = re.sub(r"\D+", "", role_arg)
            if rid.isdigit():
                role = ctx.guild.get_role(int(rid))
        if not role:
            cur_id = self._get_setting(f"guild:{ctx.guild.id}", "welcomer_role_id", "0")
            cur_disp = f"<@&{cur_id}>" if cur_id.isdigit() and int(cur_id) > 0 else "*Chưa đặt (dùng quyền Staff)*"
            return await ctx.reply(
                reply_warn(self.bot, ctx.guild, f"Welcomer Role hiện tại: {cur_disp}\nDùng `.setwelcomer @Role` hoặc `.setwelcomer off`.")
            )
        self._set_setting(f"guild:{ctx.guild.id}", "welcomer_role_id", str(role.id))
        await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã đặt Role Welcomer là {role.mention} (+2 điểm khi chào member mới trong 10 phút)!"))

    # --- Auto-Updating Leaderboards ---
    def _build_leaderboard_embed(self, guild: discord.Guild, lb_type: str) -> discord.Embed:
        champ = resolve_ui_emoji(self.bot, guild, "champion", "🏆")
        medals = ("🥇", "🥈", "🥉")
        if lb_type == "staff":
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT user_id, points FROM staff_points
                    WHERE guild_id = ? AND points > 0
                    ORDER BY points DESC, updated_at ASC
                    LIMIT 10
                    """,
                    (guild.id,),
                ).fetchall()
            if not rows:
                desc = "*Hiện chưa có dữ liệu điểm nhân viên nào.*"
            else:
                lines = []
                for idx, r in enumerate(rows):
                    m = medals[idx] if idx < 3 else f"`#{idx + 1}`"
                    lines.append(f"{m} **Hạng {idx + 1}:** <@{r['user_id']}> — **`{int(r['points']):,} điểm`**".replace(",", "."))
                desc = "\n".join(lines)
            return build_mk_embed(
                self.bot,
                guild,
                title=f"{champ} BẢNG XẾP HẠNG NHÂN VIÊN ƯU TÚ {champ}",
                description=desc,
                color=COLOR_DARK,
                footer_text="Bảng xếp hạng tự động cập nhật sau mỗi lần cộng/trừ điểm!",
                timestamp=True,
            )

        # Money leaderboard (multi-branch synced if sync_vip_spending=1)
        linked_ids = get_linked_guild_ids(self._db_path(), guild.id, "vip_spending")
        placeholders = ",".join("?" for _ in linked_ids)
        rows = []
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"""
                    SELECT customer_id, SUM(amount) AS total_amount
                    FROM (
                        SELECT guild_id, customer_id, amount FROM sales_orders
                        UNION ALL
                        SELECT guild_id, customer_id, amount FROM store_revenues
                    )
                    WHERE guild_id IN ({placeholders}) AND customer_id > 0
                    GROUP BY customer_id
                    HAVING total_amount > 0
                    ORDER BY total_amount DESC
                    LIMIT 10
                    """,
                    tuple(linked_ids),
                ).fetchall()
        except Exception:
            rows = []

        if not rows:
            desc = "*Hiện chưa có dữ liệu chi tiêu khách hàng nào.*"
        else:
            lines = []
            for idx, r in enumerate(rows):
                m = medals[idx] if idx < 3 else f"`#{idx + 1}`"
                lines.append(f"{m} **Hạng {idx + 1}:** <@{r['customer_id']}> — **`{fmt_vnd(int(r['total_amount']))}`**")
            if len(linked_ids) > 1:
                lines.append(f"\n*🔗 Đồng bộ tổng chi tiêu từ {len(linked_ids)} cơ sở liên kết.*")
            desc = "\n".join(lines)

        return build_mk_embed(
            self.bot,
            guild,
            title=f"{champ} BẢNG XẾP HẠNG KHÁCH HÀNG THÂN THIẾT {champ}",
            description=desc,
            color=COLOR_DARK,
            footer_text="Bảng xếp hạng tự động cập nhật sau mỗi giao dịch!",
            timestamp=True,
        )

    async def refresh_leaderboards(self, guild_id: int, lb_type: str) -> None:
        """Auto-edit all tracked leaderboard messages when spending or staff points change."""
        target_gids = (
            get_linked_guild_ids(self._db_path(), guild_id, "vip_spending")
            if lb_type == "money"
            else [int(guild_id)]
        )
        placeholders = ",".join("?" for _ in target_gids)
        try:
            with self._connect() as conn:
                lb_rows = conn.execute(
                    f"SELECT message_id, guild_id, channel_id FROM leaderboards WHERE guild_id IN ({placeholders}) AND lb_type = ?",
                    (*target_gids, lb_type),
                ).fetchall()
        except Exception:
            return

        for lb in lb_rows:
            g = self.bot.get_guild(int(lb["guild_id"]))
            if not g:
                continue
            ch = g.get_channel(int(lb["channel_id"]))
            if not isinstance(ch, discord.TextChannel):
                continue
            try:
                msg = await ch.fetch_message(int(lb["message_id"]))
                embed = self._build_leaderboard_embed(g, lb_type)
                await msg.edit(embed=embed)
            except discord.NotFound:
                try:
                    with self._connect() as conn:
                        conn.execute("DELETE FROM leaderboards WHERE message_id = ?", (int(lb["message_id"]),))
                        conn.commit()
                except Exception:
                    pass
            except Exception:
                continue

    @commands.command(name="leaderboard", aliases=["mklb"])
    async def cmd_leaderboard(self, ctx: commands.Context, mode: str = "money", sub_type: str = "") -> None:
        """Bảng xếp hạng tự động cập nhật: .leaderboard [money|staff] | .leaderboard reset <money|staff>"""
        if not ctx.guild:
            return
        if not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền tạo/reset Bảng Xếp Hạng tự động!"))

        m = (mode or "money").strip().lower()
        if m == "reset":
            st = (sub_type or "").strip().lower()
            if st not in ("money", "staff"):
                return await ctx.reply(
                    reply_err(
                        self.bot,
                        ctx.guild,
                        "Vui lòng chọn loại cần reset: `money` hoặc `staff`!",
                        example="`.leaderboard reset staff` hoặc `.leaderboard reset money`",
                    )
                )
            with self._connect() as conn:
                if st == "staff":
                    conn.execute("DELETE FROM staff_points WHERE guild_id = ?", (ctx.guild.id,))
                else:
                    conn.execute("DELETE FROM sales_orders WHERE guild_id = ?", (ctx.guild.id,))
                    conn.execute("DELETE FROM store_revenues WHERE guild_id = ?", (ctx.guild.id,))
                conn.commit()
            await ctx.reply(
                reply_ok(
                    self.bot,
                    ctx.guild,
                    f"Đã reset toàn bộ bảng xếp hạng **`{'Nhân viên' if st == 'staff' else 'Chi tiêu khách hàng'}`** của server này!",
                )
            )
            await self.refresh_leaderboards(ctx.guild.id, st)
            return

        if m not in ("money", "staff"):
            return await ctx.reply(
                reply_err(self.bot, ctx.guild, "Loại bảng xếp hạng không hợp lệ! Hãy chọn `money` hoặc `staff`.")
            )

        embed = self._build_leaderboard_embed(ctx.guild, m)
        sent = await ctx.send(embed=embed)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO leaderboards (message_id, guild_id, channel_id, lb_type) VALUES (?, ?, ?, ?)",
                (sent.id, ctx.guild.id, ctx.channel.id, m),
            )
            conn.commit()

    # =========================================================================
    # SECTION 5: CHECKLEGIT, CHECKTIC, FORM, GUIDE, GENMAIL, SP CODES, MKHELP
    # =========================================================================
    @commands.command(name="checklegit", aliases=["quetlegit"])
    async def cmd_checklegit(self, ctx: commands.Context, limit: int = 1000) -> None:
        """Quét lịch sử kênh Legit và lập BXH Top 15 uy tín: .checklegit [limit=1000]"""
        if not ctx.guild:
            return
        if not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền chạy `.checklegit`!"))

        st = self._get_guild_settings(ctx.guild.id)
        legit_ch_id = int(st.get("legit_channel_id") or 0)
        legit_ch = ctx.guild.get_channel(legit_ch_id) if legit_ch_id else None
        if not isinstance(legit_ch, discord.TextChannel):
            return await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    "Server chưa cấu hình kênh Legit! Hãy dùng `.setuplegit <#kênh>` trước.",
                )
            )

        scan_limit = max(10, min(5000, int(limit or 1000)))
        status_embed = build_mk_embed(
            self.bot,
            ctx.guild,
            title="🔍 Đang kiểm tra Legit...",
            description=f"Đang quét tối đa `{scan_limit}` tin nhắn gần nhất tại {legit_ch.mention}. Vui lòng chờ...",
            color=COLOR_DARK,
        )
        status_msg = await ctx.reply(embed=status_embed, mention_author=False)

        try:
            total_legit = 0
            scanned = 0
            scores: Dict[str, int] = defaultdict(int)

            async for msg in legit_ch.history(limit=scan_limit):
                scanned += 1
                counted_embed = False
                if msg.embeds:
                    for emb in msg.embeds:
                        staff_uid: Optional[str] = None
                        if emb.description:
                            m_desc = re.search(
                                r"(?:nhân viên làm đơn|nhân viên|staff|người bán|seller).*?<@!?(\d{15,22})>",
                                emb.description,
                                re.IGNORECASE | re.DOTALL,
                            )
                            if m_desc:
                                staff_uid = m_desc.group(1)
                        if not staff_uid and emb.fields:
                            for f in emb.fields:
                                fname = (f.name or "").lower()
                                if any(k in fname for k in ("nhân viên", "staff", "người bán", "seller")):
                                    m_f = re.search(r"<@!?(\d{15,22})>", f.value or "")
                                    if m_f:
                                        staff_uid = m_f.group(1)
                                        break
                        if staff_uid:
                            scores[staff_uid] += 1
                            total_legit += 1
                            counted_embed = True

                if not counted_embed and msg.content:
                    low = msg.content.lower()
                    if "legit" in low or "uy tín" in low or "uy tin" in low:
                        mult = 1
                        m_pts = re.search(r"(?:\+\s*(\d+)\s*(?:legit|uy\s*t[íi]n)?|legit\s*\+\s*(\d+))", low)
                        if m_pts:
                            raw_n = m_pts.group(1) or m_pts.group(2)
                            if raw_n and raw_n.isdigit():
                                mult = max(1, min(100, int(raw_n)))
                        mentions = re.findall(r"<@!?(\d{15,22})>", msg.content)
                        for uid in mentions:
                            scores[uid] += mult
                            total_legit += mult

            ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            medals = ("🥇", "🥈", "🥉")
            if not ranked:
                lb_text = "*Chưa ghi nhận lượt legit nào trong khoảng tin nhắn đã quét.*"
            else:
                lines = []
                for idx, (uid, cnt) in enumerate(ranked[:15]):
                    icon = medals[idx] if idx < 3 else f"`#{idx + 1}`"
                    lines.append(f"{icon} <@{uid}> — **`{cnt}`** lượt legit")
                lb_text = "\n".join(lines)

            yes_em = resolve_ui_emoji(self.bot, ctx.guild, "yes", "✅")
            champ = resolve_ui_emoji(self.bot, ctx.guild, "champion", "🏆")
            done_embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title=f"{yes_em} KẾT QUẢ CHECK LEGIT THÀNH CÔNG",
                description=f"Đã quét `{scanned}` tin nhắn tại kênh {legit_ch.mention}.",
                color=COLOR_DARK,
                footer_text=f"Yêu cầu bởi {ctx.author.display_name}",
                footer_icon=ctx.author.display_avatar.url,
                timestamp=True,
            )
            done_embed.add_field(name="📊 Tổng lượt Legit đếm được", value=f"**`{total_legit}` Legit**", inline=False)
            done_embed.add_field(name=f"{champ} Bảng Xếp Hạng Top 15 Uy Tín", value=lb_text[:1024], inline=False)
            await status_msg.edit(embed=done_embed)
        except Exception as e:
            err_embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title=f"{resolve_ui_emoji(self.bot, ctx.guild, 'no', '❌')} Lỗi khi quét Legit",
                description=f"Chi tiết: `{e}`",
                color=COLOR_DANGER,
            )
            await status_msg.edit(embed=err_embed)

    @commands.command(name="checktic", aliases=["baoticket"])
    async def cmd_checktic(self, ctx: commands.Context, target: Optional[discord.Member] = None) -> None:
        """Tìm các ticket đang mở của khách & gửi DM thông báo: .checktic [@user]"""
        if not ctx.guild:
            return
        if not self._is_staff(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Staff / Admin mới có quyền dùng `.checktic`!"))

        member = target
        if not member:
            cid = self._detect_ticket_customer_id(ctx.channel)
            if cid:
                member = ctx.guild.get_member(cid)
        if not member:
            return await ctx.reply(
                reply_err(self.bot, ctx.guild, "Vui lòng tag khách hàng hoặc dùng lệnh trong kênh Ticket! VD: `.checktic @user`")
            )

        open_tickets: List[discord.TextChannel] = []
        uname_clean = re.sub(r"[^a-z0-9]", "", member.name.lower())
        for ch in ctx.guild.text_channels:
            if not self._is_ticket_channel(ch):
                continue
            has_member_ow = False
            ow = ch.overwrites.get(member)
            if ow and ow.view_channel is True:
                has_member_ow = True
            in_topic = str(member.id) in (ch.topic or "")
            in_name = (str(member.id) in ch.name) or (len(uname_clean) >= 3 and uname_clean in re.sub(r"[^a-z0-9]", "", ch.name.lower()))
            if has_member_ow or in_topic or in_name:
                open_tickets.append(ch)

        if not open_tickets:
            return await ctx.reply(
                reply_err(self.bot, ctx.guild, f"Không tìm thấy kênh ticket nào đang mở của {member.mention}!")
            )

        mentions_str = " ".join(ch.mention for ch in open_tickets[:10])
        q_em = resolve_ui_emoji(self.bot, ctx.guild, "question", "❓")
        dm_embed = build_mk_embed(
            self.bot,
            ctx.guild,
            description=(
                f"## {q_em} Bạn đã nhận được 1 thông báo quan trọng trong kênh ticket của bạn\n"
                f"**Máy chủ:** `{ctx.guild.name}`\n"
                f"**Ticket của bạn:** {mentions_str}"
            ),
            color=COLOR_DARK,
            timestamp=True,
        )
        try:
            await member.send(embed=dm_embed)
            await ctx.reply(
                reply_ok(self.bot, ctx.guild, f"Đã gửi thông báo kiểm tra ticket ({mentions_str}) qua DM cho {member.mention}!"),
                mention_author=False,
            )
        except Exception:
            await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    f"Không thể gửi DM cho {member.mention} (đã khóa tin nhắn riêng từ server). Ticket đang mở: {mentions_str}",
                ),
                mention_author=False,
            )

    @commands.command(name="form")
    async def cmd_form(self, ctx: commands.Context, mode: str = "") -> None:
        """Gửi form nhập Token hoặc tài khoản đăng nhập (bắt buộc >= 3 mã 2FA): .form <token|login>"""
        if not ctx.guild:
            return
        m = (mode or "").strip().lower()
        if m == "token":
            embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title="📥 FORM GỬI TOKEN",
                description="Hãy bấm nút bên dưới để gửi Token vào đây:\n\n**Token:**\n``` ```",
                color=COLOR_DARK,
            )
            btn = ui.Button(label="Nhập Token", style=discord.ButtonStyle.primary, custom_id="mk:form_token", emoji="🔑")
            await ctx.send(embed=embed, view=_build_stateless_view([btn]))
        elif m == "login":
            embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title="📥 FORM GỬI THÔNG TIN ACC",
                description=(
                    "Hãy bấm nút bên dưới để nhập thông tin đăng nhập *(bắt buộc ít nhất 3 mã 2FA)*:\n\n"
                    "**TK:** ``` ```\n"
                    "**MK:** ``` ```\n"
                    "**2FA:** ``` ```"
                ),
                color=COLOR_DARK,
            )
            btn = ui.Button(label="Nhập Form", style=discord.ButtonStyle.primary, custom_id="mk:form_login", emoji="📝")
            await ctx.send(embed=embed, view=_build_stateless_view([btn]))
        else:
            await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    "Cú pháp: `.form <token|login>`",
                    example="`.form token` hoặc `.form login`",
                ),
                mention_author=False,
            )

    @commands.command(name="hdan", aliases=["huongdan"])
    async def cmd_hdan(self, ctx: commands.Context, topic: str = "") -> None:
        """Xem hướng dẫn lấy Token hoặc mã 2FA của server: .hdan <token|2fa>"""
        if not ctx.guild:
            return
        t = (topic or "").strip().lower()
        if t not in ("token", "2fa"):
            return await ctx.reply(
                reply_err(self.bot, ctx.guild, "Cú pháp: `.hdan <token|2fa>`", example="`.hdan token` hoặc `.hdan 2fa`"),
                mention_author=False,
            )

        saved = self._get_setting(f"guild:{ctx.guild.id}", f"hdan:{t}", "").strip()
        if saved:
            if saved.startswith(("http://", "https://")) and " " not in saved and "\n" not in saved:
                await ctx.send(saved)
                return
            embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title=f"📖 HƯỚNG DẪN {t.upper()}",
                description=saved[:4000],
                color=COLOR_DARK,
            )
            await ctx.send(embed=embed)
            return

        default_text = (
            "**Cách lấy Token Discord (trên trình duyệt):**\n"
            "1. Mở Discord trên trình duyệt (Chrome/Edge) và đăng nhập.\n"
            "2. Nhấn `F12` ➔ tab **Network** ➔ lọc `api` và gửi 1 tin nhắn bất kỳ.\n"
            "3. Chọn request bất kỳ ➔ tab **Headers** ➔ copy giá trị `Authorization`.\n\n"
            "*(Admin có thể gắn link bài hướng dẫn riêng bằng lệnh `.sethdan token <link/nội_dung>`)*"
            if t == "token"
            else (
                "**Cách lấy mã dự phòng 2FA Discord (Backup Codes):**\n"
                "1. Vào **Cài đặt người dùng (User Settings)** ➔ **Tài khoản của tôi (My Account)**.\n"
                "2. Kéo tới mục **Xác thực 2 yếu tố (Two-Factor Auth)** ➔ chọn **Xem mã dự phòng (View Backup Codes)**.\n"
                "3. Copy ít nhất **3 mã chưa sử dụng** và dán vào `.form login`.\n\n"
                "*(Admin có thể gắn link bài hướng dẫn riêng bằng lệnh `.sethdan 2fa <link/nội_dung>`)*"
            )
        )
        embed = build_mk_embed(
            self.bot,
            ctx.guild,
            title=f"📖 HƯỚNG DẪN {t.upper()}",
            description=default_text,
            color=COLOR_DARK,
        )
        await ctx.send(embed=embed)

    @commands.command(name="sethdan")
    async def cmd_sethdan(self, ctx: commands.Context, topic: str = "", *, content: str = "") -> None:
        """Cấu hình bài hướng dẫn Token/2FA cho server: .sethdan <token|2fa> <nội_dung_hoặc_url>"""
        if not ctx.guild:
            return
        if not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền cài đặt hướng dẫn!"))
        t = (topic or "").strip().lower()
        clean_content = (content or "").strip()
        if t not in ("token", "2fa") or not clean_content:
            return await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    "Cú pháp: `.sethdan <token|2fa> <link_hoặc_nội_dung>`",
                    example="`.sethdan token https://discord.com/channels/...`",
                )
            )
        self._set_setting(f"guild:{ctx.guild.id}", f"hdan:{t}", clean_content[:3500])
        await ctx.reply(
            reply_ok(self.bot, ctx.guild, f"Đã cập nhật nội dung hướng dẫn **`.hdan {t}`** cho server thành công!"),
            mention_author=False,
        )

    @commands.command(name="genmail")
    async def cmd_genmail(self, ctx: commands.Context, email: str = "") -> None:
        """Tạo danh sách biến thể Gmail (Dot-Trick + Plus-Trick) gửi kèm file .txt: .genmail <email>"""
        if not ctx.guild:
            return
        if not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền dùng `.genmail`!"))
        raw = (email or "").strip().lower()
        if not raw:
            return await ctx.reply(
                reply_err(self.bot, ctx.guild, "Cú pháp: `.genmail <email>`", example="`.genmail john@gmail.com`")
            )

        if "@" in raw:
            user_part, domain_part = raw.split("@", 1)
        else:
            user_part, domain_part = raw, "gmail.com"
        base_user = re.sub(r"[^a-z0-9]", "", user_part.replace(".", ""))
        domain_clean = re.sub(r"[^a-z0-9.\-]", "", domain_part) or "gmail.com"
        if len(base_user) < 2:
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Tên email quá ngắn (tối thiểu 2 ký tự chữ/số)!"))

        n = len(base_user)
        max_combos = min(32, 1 << min(n - 1, 10))
        dot_list: List[str] = []
        for mask in range(max_combos):
            chars = []
            for j in range(n - 1):
                chars.append(base_user[j])
                if (mask >> j) & 1:
                    chars.append(".")
            chars.append(base_user[-1])
            dot_list.append(f"{''.join(chars)}@{domain_clean}")

        plus_tags = ("1", "2", "3", "shop", "vip", "acc", "sub", "game", "test", "work", "buy", "mail")
        plus_list = [f"{base_user}+{tag}@{domain_clean}" for tag in plus_tags]
        total_count = len(dot_list) + len(plus_list)

        txt_body = (
            f"=== GMAIL GENERATOR FOR {base_user}@{domain_clean} ===\n\n"
            f"[DOT TRICK VARIATIONS ({len(dot_list)})]\n"
            + "\n".join(dot_list)
            + f"\n\n[PLUS TRICK VARIATIONS ({len(plus_list)})]\n"
            + "\n".join(plus_list)
            + "\n"
        )
        file_obj = discord.File(io.BytesIO(txt_body.encode("utf-8")), filename=f"gmail_generator_{base_user}.txt")

        embed = build_mk_embed(
            self.bot,
            ctx.guild,
            title="📧 GMAIL GENERATOR (DOT & PLUS TRICK)",
            description=f"Đã tạo thành công **`{total_count}` biến thể** cho `{base_user}@{domain_clean}`.",
            color=COLOR_DARK,
            footer_text="Danh sách đầy đủ được đính kèm trong tệp .txt bên dưới!",
        )
        embed.add_field(
            name="🔴 Mẫu Dot Trick (Xem trước)",
            value="\n".join(f"• `{m}`" for m in dot_list[:5]),
            inline=False,
        )
        embed.add_field(
            name="🟢 Mẫu Plus Trick (Xem trước)",
            value="\n".join(f"• `{m}`" for m in plus_list[:5]),
            inline=False,
        )
        await ctx.send(embed=embed, file=file_obj)

    async def _handle_sp_list(self, channel: discord.abc.Messageable, guild: discord.Guild) -> None:
        lines: List[str] = []
        for idx, (code, label, emoji) in enumerate(BUILTIN_PRODUCT_CODES, start=1):
            lines.append(f"`{idx:02d}.` {emoji} **`{code}`** — {label}")

        scope_key = resolve_scope_key(self._db_path(), guild.id, "catalog")
        scopes = [scope_key] if scope_key == f"guild:{guild.id}" else [scope_key, f"guild:{guild.id}"]
        custom_rows = []
        try:
            with self._connect() as conn:
                placeholders = ",".join("?" for _ in scopes)
                custom_rows = conn.execute(
                    f"SELECT code, product_name, emoji FROM custom_product_codes WHERE scope_key IN ({placeholders}) ORDER BY code ASC",
                    tuple(scopes),
                ).fetchall()
        except Exception:
            custom_rows = []

        if custom_rows:
            lines.append("\n**[Mã sản phẩm tùy chỉnh của Shop]**")
            for r in custom_rows[:30]:
                em = str(r["emoji"] or "📦").strip()
                lines.append(f"• {em} **`{r['code']}`** — {r['product_name']}")

        note = resolve_ui_emoji(self.bot, guild, "note", "📝")
        embed = build_mk_embed(
            self.bot,
            guild,
            title=f"{note} QUY ƯỚC MÃ SẢN PHẨM & EMOJI",
            description="\n".join(lines)[:4000],
            color=COLOR_DARK,
        )
        await channel.send(embed=embed)

    @commands.command(name="sp_list", aliases=["splist", "spcodes"])
    async def cmd_sp_list(self, ctx: commands.Context) -> None:
        """Xem danh sách mã sản phẩm viết tắt & emoji: .sp_list (hoặc !sp)"""
        if not ctx.guild:
            return
        await self._handle_sp_list(ctx.channel, ctx.guild)

    @commands.command(name="addspcode")
    async def cmd_addspcode(
        self,
        ctx: commands.Context,
        code: str = "",
        emoji: str = "",
        *,
        product_name: str = "",
    ) -> None:
        """Thêm/cập nhật mã sản phẩm & emoji (Admin): .addspcode <mã> <emoji> <tên_sản_phẩm>"""
        if not ctx.guild:
            return
        if not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền thêm/sửa mã sản phẩm!"))
        clean_code = code.strip().lower()[:40]
        clean_emoji = emoji.strip()[:80]
        clean_name = product_name.strip()[:120]
        if not clean_code or not clean_emoji or not clean_name:
            return await ctx.reply(
                reply_err(
                    self.bot,
                    ctx.guild,
                    "Cú pháp: `.addspcode <mã> <emoji> <tên_sản_phẩm>`",
                    example="`.addspcode spf 🎵 Spotify Premium 1 Tháng`",
                )
            )

        scope_key = resolve_scope_key(self._db_path(), ctx.guild.id, "catalog")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO custom_product_codes (scope_key, code, product_name, emoji)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(scope_key, code) DO UPDATE SET
                    product_name = excluded.product_name,
                    emoji = excluded.emoji
                """,
                (scope_key, clean_code, clean_name, clean_emoji),
            )
            conn.commit()
        await ctx.reply(
            reply_ok(
                self.bot,
                ctx.guild,
                f"Đã lưu mã sản phẩm **`{clean_code}`** ({clean_emoji} `{clean_name}`) cho phạm vi `{scope_key}`!",
            ),
            mention_author=False,
        )

    @commands.command(name="delspcode")
    async def cmd_delspcode(self, ctx: commands.Context, code: str = "") -> None:
        """Xóa mã sản phẩm tùy chỉnh (Admin): .delspcode <mã>"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền xóa mã sản phẩm!"))
        clean_code = code.strip().lower()
        if not clean_code:
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Vui lòng nhập mã cần xóa! VD: `.delspcode spf`"))
        scope_key = resolve_scope_key(self._db_path(), ctx.guild.id, "catalog")
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM custom_product_codes WHERE scope_key = ? AND code = ?",
                (scope_key, clean_code),
            )
            conn.commit()
        if cur.rowcount > 0:
            await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã xóa mã sản phẩm `{clean_code}`!"), mention_author=False)
        else:
            await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy mã sản phẩm `{clean_code}`!"), mention_author=False)

    # --- Interactive Select Help (mk help / .mkhelp) ---
    def _build_mkhelp_category_embed(self, guild: discord.Guild, category: str) -> discord.Embed:
        if category == "shop":
            return build_mk_embed(
                self.bot,
                guild,
                title="⭐ SHOP & KHÁCH HÀNG",
                description=(
                    "• **`mk me`** / **`.me`** / **`/me`**: Xem tích lũy chi tiêu, hạng VIP và kho Voucher.\n"
                    "• **`/myvouchers`** / **`.myvouchers`**: Xem các voucher giảm giá bạn đã lụm.\n"
                    "• **`.banggia`** / **`.storepanel`**: Xem bảng giá & danh mục dịch vụ tại Shop.\n"
                    "• **`.form <token|login>`**: Mở form bảo mật gửi Token hoặc TK/MK/2FA (tối thiểu 3 mã 2FA).\n"
                    "• **`.hdan <token|2fa>`**: Xem hướng dẫn lấy Token Discord hoặc mã dự phòng 2FA.\n"
                    "• **`.sp_list`** / **`!sp`**: Tra cứu bảng quy ước mã sản phẩm & emoji.\n"
                    "• **`.game [reset|end]`**: Chơi mini-game Nối Từ Tiếng Việt & Đếm Số.\n"
                    "• **`.clearai`**: Làm mới lịch sử trò chuyện AI của bạn.\n"
                    "• **`mk help`** / **`.mkhelp`**: Mở menu trợ giúp tương tác này."
                ),
                color=COLOR_DARK,
            )
        if category == "ticket":
            return build_mk_embed(
                self.bot,
                guild,
                title="🎫 TICKET & THANH TOÁN",
                description=(
                    "• **`.createticket`** / **`.ticket`**: Tạo kênh Ticket mua hàng hoặc hỗ trợ.\n"
                    "• **`.paybill <tiền> [sl] [@staff] [sp]`** (hoặc `.thanhtoan`, `+pay`): Gửi thẻ thanh toán QR kèm nút **Đã Nhận** & **Sài voucher**.\n"
                    "• **`.staffqr <stk> <bank> <tên_tk> [ảnh/url]`** (hoặc `+qr`): Cài mã QR thanh toán cá nhân cho Staff.\n"
                    "• **`.checktic [@user]`**: Tìm ticket đang mở và gửi DM nhắc khách kiểm tra.\n"
                    "• **`.addtic <@user>`** · **`.rename <tên>`** · **`.chuyenmuc`** · **`.close`**: Tiện ích quản lý kênh Ticket.\n"
                    "• **`.lendon`** · **`.done`** · **`.lg`**: Lên đơn bill, chốt đơn và gửi yêu cầu đánh giá Legit."
                ),
                color=COLOR_DARK,
            )
        if category == "warranty":
            return build_mk_embed(
                self.bot,
                guild,
                title="🛡️ HỆ THỐNG BẢO HÀNH",
                description=(
                    "**Dành cho Khách hàng:**\n"
                    "• **`/baohanh tracuu`** (hoặc **`.bh`**): Tra cứu danh sách phiếu bảo hành & thời hạn còn lại.\n"
                    "• **`/baohanh yeucau [ma_bh]`**: Gửi yêu cầu bảo hành (tự động chặn trùng/hết hạn & mở ticket xử lý).\n\n"
                    "**Dành cho Staff / Admin:**\n"
                    "• **`/baohanh-admin tao`** (hoặc **`.w <30d|6m|1y> [@user] [sp]`**): Cấp phiếu bảo hành mới & gửi thẻ qua DM.\n"
                    "• **`/baohanh-admin tracuu`** / **`sua`** / **`giahan`** / **`huy`** / **`xuly`** / **`setlog`**: Quản trị toàn bộ vòng đời bảo hành."
                ),
                color=COLOR_DARK,
            )
        if category == "renewal":
            return build_mk_embed(
                self.bot,
                guild,
                title="🔔 NHẮC NHỞ GIA HẠN GÓI DỊCH VỤ",
                description=(
                    "**Dành cho Khách hàng:**\n"
                    "• **`/giahan-goi cuatoi`** (hoặc **`.nhacgh`**): Xem các gói dịch vụ sắp đến hạn gia hạn của bạn.\n\n"
                    "**Dành cho Staff / Admin:**\n"
                    "• **`/giahan-goi them`**: Thêm gói theo dõi gia hạn (tự động nhắc mốc `3 ngày`, `1 ngày`, `ngày hết hạn` qua DM + kênh dự phòng).\n"
                    "• **`/giahan-goi danhsach [3d|7d|expired|all]`** & **`tim <@user>`**: Lọc gói sắp hết hạn.\n"
                    "• **`/giahan-goi giahan <mã_gói> <thời_hạn>`**: Gia hạn nhanh & tự động reset chu kỳ nhắc mới.\n"
                    "• **`/giahan-goi huy`** & **`setkenh`**: Hủy gói hoặc chọn kênh nhắc dự phòng khi khách khóa DM."
                ),
                color=COLOR_DARK,
            )
        if category == "branch_web":
            return build_mk_embed(
                self.bot,
                guild,
                title="🌐 ĐA CƠ SỞ & WEB MENU",
                description=(
                    "**Liên kết 2+ Cơ sở (`/branch` & `.branch` — Admin):**\n"
                    "• **`/branch status`**: Kiểm tra trạng thái liên kết và 6 công tắc đồng bộ của server.\n"
                    "• **`/branch link <group_id> <slug> <tên> [invite_url] [order_url]`**: Nối server vào nhóm Đa Cơ Sở.\n"
                    "• **`/branch sync <domain> <on|off>`**: Bật/tắt đồng bộ từng phần (`catalog`, `vip_spending`, `warranties`, `renewals`, `vouchers`, `legit_counter`).\n"
                    "• **`/branch unlink`**: Tách server khỏi nhóm để chạy độc lập.\n\n"
                    "**Web Menu Công Khai & Quản Trị:**\n"
                    "• **`/`** & **`/menu`**: Trang Web Menu sản phẩm công khai (tìm nhanh, lọc danh mục, chuyển cơ sở, copy mẫu đặt Ticket).\n"
                    "• **`/dash`** (lệnh `.dashboard`): Bảng quản trị sản phẩm, bảo hành, gia hạn, SePay và cài đặt server."
                ),
                color=COLOR_DARK,
            )
        # Admin category
        return build_mk_embed(
            self.bot,
            guild,
            title="🛡️ LỆNH QUẢN TRỊ ADMIN",
            description=(
                "**Voucher, Giao Hàng & Trạng Thái:**\n"
                "• **`/voucher`** / **`.voucher`** / **`+voucher`**: Thả boom voucher giảm giá.\n"
                "• **`/dl <user> <product> <content>`**: Giao hàng bí mật qua DM (ẩn hoàn toàn nội dung ở chat chung).\n"
                "• **`/status <online|idle|dnd|invisible> <message>`**: Đổi trạng thái Bot & lưu vĩnh viễn.\n"
                "• **`.ncrd <bút|basic> <@user>`**: Gửi thẻ trúng thưởng Nitro Random qua DM.\n\n"
                "**Chi Tiêu, Điểm Staff & Kiểm Tra:**\n"
                "• **`+mon`** / **`-mon`** (`.mon` / `.submon`): Cộng/trừ tích lũy chi tiêu, tự cập nhật VIP & BXH.\n"
                "• **`+diem`** / **`-diem`** (`.diem` / `.subdiem`): Cộng/trừ điểm nhân viên & BXH.\n"
                "• **`.leaderboard [money|staff]`** & **`.leaderboard reset <money|staff>`**: Treo BXH tự động cập nhật.\n"
                "• **`.setwelcomer <@role|off>`**: Bật tự động `+2` điểm khi Welcomer chào thành viên mới.\n"
                "• **`.checklegit [limit]`** · **`.sethdan <token|2fa>`** · **`.genmail <email>`** · **`.addspcode`**.\n\n"
                "**Mini-Game & Trợ Lý AI:**\n"
                "• **`.setnoitu <#kênh|off>`** · **`.setcounting <#kênh|off>`** · **`.setai <chat|train> <#kênh|off>`**.\n"
                "• **`.day`** / **`.listday`** / **`.xoaday`** / **`.clearday`** / **`.aimodel [model]`**."
            ),
            color=COLOR_DARK,
        )

    async def _handle_mkhelp(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild,
        author: discord.Member,
    ) -> None:
        is_adm = self._is_admin(author)
        options = [
            discord.SelectOption(
                label="Shop & Khách Hàng",
                value="shop",
                description="Tích lũy mk me, Voucher, Form, Hướng dẫn, Mini-game",
                emoji=_safe_component_emoji(self.bot, guild, "star", "⭐"),
            ),
            discord.SelectOption(
                label="Ticket & Thanh Toán",
                value="ticket",
                description="Tạo ticket, thẻ thanh toán .paybill, QR Staff, .checktic",
                emoji=_safe_component_emoji(self.bot, guild, "ticket", "🎫"),
            ),
            discord.SelectOption(
                label="Hệ Thống Bảo Hành",
                value="warranty",
                description="Tra cứu & gửi yêu cầu bảo hành (/baohanh, .bh)",
                emoji=_safe_component_emoji(self.bot, guild, "shield", "🛡️"),
            ),
            discord.SelectOption(
                label="Nhắc Gia Hạn Gói",
                value="renewal",
                description="Theo dõi & tự động nhắc gia hạn (/giahan-goi, .nhacgh)",
                emoji=_safe_component_emoji(self.bot, guild, "bell", "🔔"),
            ),
            discord.SelectOption(
                label="Đa Cơ Sở & Web Menu",
                value="branch_web",
                description="Liên kết nhiều cơ sở (/branch) & trang Web Menu",
                emoji=_safe_component_emoji(self.bot, guild, "web", "🌐"),
            ),
        ]
        if is_adm:
            options.append(
                discord.SelectOption(
                    label="Admin & Quản Trị",
                    value="admin",
                    description="Voucher, /dl, /status, +mon/+diem, Checklegit, AI, Game",
                    emoji=_safe_component_emoji(self.bot, guild, "champion", "🏆"),
                )
            )

        select = ui.Select(
            custom_id=f"mk:help_select:{author.id}",
            placeholder="Chọn danh mục cần xem trợ giúp...",
            min_values=1,
            max_values=1,
            options=options,
        )
        embed = build_mk_embed(
            self.bot,
            guild,
            title="📚 HỆ THỐNG TRỢ GIÚP BOT",
            description=fmt_callout(
                "Chọn danh mục bên dưới để xem hướng dẫn chi tiết!",
                "Menu tự động hiển thị danh mục phù hợp với quyền hạn của bạn.",
            ),
            color=COLOR_DARK,
        )
        await channel.send(embed=embed, view=_build_stateless_view([select]))

    @commands.command(name="mkhelp")
    async def cmd_mkhelp(self, ctx: commands.Context) -> None:
        """Mở bảng trợ giúp tương tác chuẩn MK Shop: .mkhelp (hoặc mk help)"""
        if not ctx.guild:
            return
        await self._handle_mkhelp(ctx.channel, ctx.guild, ctx.author)

    # =========================================================================
    # SECTION 6: MULTI-BRANCH MANAGEMENT (/branch & .branch)
    # =========================================================================
    def _build_branch_status_embed(self, guild: discord.Guild) -> discord.Embed:
        info = get_branch_info(self._db_path(), guild.id)
        group_id = str(info.get("group_id") or "").strip()
        branch_em = resolve_ui_emoji(self.bot, guild, "branch", "🔗")

        linked_lines: List[str] = []
        if group_id:
            try:
                with self._connect() as conn:
                    peers = conn.execute(
                        "SELECT guild_id, branch_slug, branch_name FROM branch_links WHERE group_id = ? ORDER BY updated_at DESC",
                        (group_id,),
                    ).fetchall()
                for p in peers:
                    g_obj = self.bot.get_guild(int(p["guild_id"]))
                    g_label = g_obj.name if g_obj else f"Guild {p['guild_id']}"
                    cur_mark = " *(Hiện tại)*" if int(p["guild_id"]) == guild.id else ""
                    linked_lines.append(f"• **{p['branch_name'] or g_label}** (`{p['branch_slug']}`) — `{p['guild_id']}`{cur_mark}")
            except Exception:
                pass

        sync_lines = []
        for dom_key, col_name in VALID_SYNC_DOMAINS.items():
            enabled = bool(group_id and int(info.get(col_name) or 0) == 1)
            badge = "🟢 Bật (Chung nhóm)" if enabled else "⚫ Tắt (Độc lập)"
            sync_lines.append(f"• **`{dom_key}`** ({SYNC_DOMAIN_LABELS.get(dom_key, dom_key)}): {badge}")

        desc = (
            f"{fmt_kv('🏷️', 'Tên cơ sở', info.get('branch_name') or guild.name)}\n"
            f"{fmt_kv('🔤', 'Slug Web Menu', info.get('branch_slug') or f'server-{guild.id}')}\n"
            f"{fmt_kv(branch_em, 'Nhóm liên kết', group_id if group_id else 'Độc lập (Chưa liên kết)')}\n"
            f"{fmt_kv('🔗', 'Discord Invite', info.get('discord_invite_url') or 'Chưa đặt', code=False)}\n"
            f"{fmt_kv('🛒', 'Link Kênh Đặt Hàng', info.get('order_channel_url') or 'Chưa đặt', code=False)}"
        )

        embed = build_mk_embed(
            self.bot,
            guild,
            title=f"{branch_em} TRẠNG THÁI ĐA CƠ SỞ (MULTI-BRANCH)",
            description=desc,
            color=COLOR_DARK,
            timestamp=True,
        )
        if linked_lines:
            embed.add_field(name=f"🏢 Các cơ sở trong nhóm `{group_id}`", value="\n".join(linked_lines)[:1024], inline=False)
        embed.add_field(name="⚙️ Công tắc đồng bộ dữ liệu", value="\n".join(sync_lines)[:1024], inline=False)
        return embed

    @branch_group.command(name="link", description="Liên kết server hiện tại vào nhóm Đa Cơ Sở")
    @app_commands.describe(
        group_id="Mã nhóm dùng chung giữa các cơ sở (VD: mk-shop)",
        branch_slug="Slug duy nhất cho Web Menu (VD: co-so-1, co-so-2)",
        branch_name="Tên hiển thị cơ sở (VD: MK Shop - Cơ Sở 1)",
        invite_url="Link mời Discord của cơ sở này (tùy chọn)",
        order_url="Link kênh đặt hàng / mở Ticket (tùy chọn)",
    )
    async def slash_branch_link(
        self,
        interaction: discord.Interaction,
        group_id: str,
        branch_slug: str,
        branch_name: str,
        invite_url: Optional[str] = None,
        order_url: Optional[str] = None,
    ) -> None:
        if not interaction.guild or not self._is_admin(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin / Owner mới có quyền liên kết cơ sở!"),
                ephemeral=True,
            )
        try:
            link_guild_to_branch(
                self._db_path(),
                interaction.guild.id,
                group_id,
                branch_slug,
                branch_name,
                discord_invite_url=invite_url or "",
                order_channel_url=order_url or "",
            )
            embed = self._build_branch_status_embed(interaction.guild)
            await interaction.response.send_message(
                content=reply_ok(self.bot, interaction.guild, f"Đã liên kết server vào nhóm **`{group_id}`** thành công!"),
                embed=embed,
            )
        except Exception as e:
            await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Lỗi liên kết cơ sở: `{e}`"),
                ephemeral=True,
            )

    @branch_group.command(name="sync", description="Bật/tắt đồng bộ từng phân hệ dữ liệu cho nhóm Đa Cơ Sở")
    @app_commands.describe(domain="Phân hệ dữ liệu cần chỉnh", state="Bật hoặc Tắt đồng bộ")
    @app_commands.choices(
        domain=[
            app_commands.Choice(name="catalog (Danh mục sản phẩm & Web Menu)", value="catalog"),
            app_commands.Choice(name="vip_spending (Tích lũy chi tiêu & VIP)", value="vip_spending"),
            app_commands.Choice(name="warranties (Phiếu bảo hành)", value="warranties"),
            app_commands.Choice(name="renewals (Nhắc gia hạn gói)", value="renewals"),
            app_commands.Choice(name="vouchers (Kho Voucher)", value="vouchers"),
            app_commands.Choice(name="legit_counter (Bộ đếm Legit)", value="legit_counter"),
        ],
        state=[
            app_commands.Choice(name="🟢 Bật (on)", value="on"),
            app_commands.Choice(name="⚫ Tắt (off)", value="off"),
        ],
    )
    async def slash_branch_sync(
        self,
        interaction: discord.Interaction,
        domain: app_commands.Choice[str],
        state: app_commands.Choice[str],
    ) -> None:
        if not interaction.guild or not self._is_admin(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin / Owner mới có quyền chỉnh đồng bộ cơ sở!"),
                ephemeral=True,
            )
        info = get_branch_info(self._db_path(), interaction.guild.id)
        group_id = str(info.get("group_id") or "").strip()
        if not group_id:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Server này chưa liên kết vào nhóm cơ sở nào! Hãy dùng `/branch link` trước."),
                ephemeral=True,
            )
        flags = {k: bool(int(info.get(col) or 0)) for k, col in VALID_SYNC_DOMAINS.items()}
        flags[domain.value] = (state.value == "on")
        upsert_branch_group(self._db_path(), group_id, info.get("group_name") or group_id.upper(), sync_flags=flags)
        embed = self._build_branch_status_embed(interaction.guild)
        await interaction.response.send_message(
            content=reply_ok(
                self.bot,
                interaction.guild,
                f"Đã **{'BẬT' if state.value == 'on' else 'TẮT'}** đồng bộ **`{domain.value}`** cho nhóm `{group_id}`!",
            ),
            embed=embed,
        )

    @branch_group.command(name="status", description="Xem trạng thái liên kết Đa Cơ Sở của server hiện tại")
    async def slash_branch_status(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not self._is_admin(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin / Owner mới có quyền xem cấu hình cơ sở!"),
                ephemeral=True,
            )
        await interaction.response.send_message(embed=self._build_branch_status_embed(interaction.guild))

    @branch_group.command(name="unlink", description="Hủy liên kết server hiện tại khỏi nhóm Đa Cơ Sở")
    async def slash_branch_unlink(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not self._is_admin(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin / Owner mới có quyền tách cơ sở!"),
                ephemeral=True,
            )
        unlink_guild(self._db_path(), interaction.guild.id)
        await interaction.response.send_message(
            content=reply_ok(self.bot, interaction.guild, "Đã hủy liên kết cơ sở — server hiện chạy dữ liệu hoàn toàn độc lập!"),
            embed=self._build_branch_status_embed(interaction.guild),
        )

    @commands.command(name="branch")
    async def cmd_branch(self, ctx: commands.Context, action: str = "status", *, rest: str = "") -> None:
        """Quản lý Đa Cơ Sở: .branch [status | link <group> <slug> <name> | sync <domain> <on|off> | unlink]"""
        if not ctx.guild:
            return
        if not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin / Owner mới có quyền dùng `.branch`!"))

        act = (action or "status").strip().lower()
        parts = rest.split()

        if act == "status":
            return await ctx.reply(embed=self._build_branch_status_embed(ctx.guild), mention_author=False)
        if act == "unlink":
            unlink_guild(self._db_path(), ctx.guild.id)
            return await ctx.reply(
                content=reply_ok(self.bot, ctx.guild, "Đã hủy liên kết cơ sở thành công!"),
                embed=self._build_branch_status_embed(ctx.guild),
                mention_author=False,
            )
        if act == "link":
            if len(parts) < 3:
                return await ctx.reply(
                    reply_err(
                        self.bot,
                        ctx.guild,
                        "Cú pháp: `.branch link <group_id> <branch_slug> <branch_name> [invite_url] [order_url]`",
                        example="`.branch link mk-shop co-so-2 MK_Shop_CS2`",
                    )
                )
            group_id = parts[0]
            slug = parts[1]
            urls = [p for p in parts[2:] if p.startswith(("http://", "https://"))]
            name_tokens = [p for p in parts[2:] if not p.startswith(("http://", "https://"))]
            b_name = " ".join(name_tokens).strip() or slug
            invite_url = urls[0] if len(urls) >= 1 else ""
            order_url = urls[1] if len(urls) >= 2 else ""
            try:
                link_guild_to_branch(self._db_path(), ctx.guild.id, group_id, slug, b_name, invite_url, order_url)
                return await ctx.reply(
                    content=reply_ok(self.bot, ctx.guild, f"Đã liên kết cơ sở **`{b_name}`** vào nhóm **`{group_id}`**!"),
                    embed=self._build_branch_status_embed(ctx.guild),
                    mention_author=False,
                )
            except Exception as e:
                return await ctx.reply(reply_err(self.bot, ctx.guild, f"Lỗi liên kết: `{e}`"))
        if act == "sync":
            if len(parts) < 2 or parts[0].lower() not in VALID_SYNC_DOMAINS or parts[1].lower() not in ("on", "off"):
                valid_list = ", ".join(f"`{k}`" for k in VALID_SYNC_DOMAINS)
                return await ctx.reply(
                    reply_err(
                        self.bot,
                        ctx.guild,
                        f"Cú pháp: `.branch sync <domain> <on|off>`\nDomain hợp lệ: {valid_list}",
                        example="`.branch sync vip_spending on`",
                    )
                )
            info = get_branch_info(self._db_path(), ctx.guild.id)
            group_id = str(info.get("group_id") or "").strip()
            if not group_id:
                return await ctx.reply(reply_err(self.bot, ctx.guild, "Server chưa liên kết vào nhóm nào! Hãy chạy `.branch link` trước."))
            dom = parts[0].lower()
            enable = parts[1].lower() == "on"
            flags = {k: bool(int(info.get(col) or 0)) for k, col in VALID_SYNC_DOMAINS.items()}
            flags[dom] = enable
            upsert_branch_group(self._db_path(), group_id, info.get("group_name") or group_id.upper(), sync_flags=flags)
            return await ctx.reply(
                content=reply_ok(self.bot, ctx.guild, f"Đã **{'BẬT' if enable else 'TẮT'}** đồng bộ `{dom}` cho nhóm `{group_id}`!"),
                embed=self._build_branch_status_embed(ctx.guild),
                mention_author=False,
            )

        await ctx.reply(
            reply_err(self.bot, ctx.guild, "Thao tác không hợp lệ! Dùng: `.branch status|link|sync|unlink` hoặc `/branch`.")
        )

    # =========================================================================
    # SECTION 7A: MINI-GAMES (WORD CHAIN & COUNTING)
    # =========================================================================
    def _ensure_vn_dictionary(self) -> None:
        if self._vn_dict_loaded:
            return
        self._vn_dict_loaded = True
        dict_path = os.path.join(BASE_DIR, "vietnamese_dictionary.txt")
        loaded_words: List[str] = []
        if os.path.isfile(dict_path):
            try:
                with open(dict_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        w = _normalize_vn_syllable(line)
                        parts = w.split()
                        if len(parts) == 2 and all(re.fullmatch(r"[^\W\d_]+", p, re.UNICODE) for p in parts):
                            joined = f"{parts[0]} {parts[1]}"
                            if joined not in self._vn_words_set:
                                self._vn_words_set.add(joined)
                                self._vn_words_by_first[parts[0]].append(joined)
                                loaded_words.append(joined)
            except Exception as e:
                print(f"⚠️ [MKParity] Lỗi nạp vietnamese_dictionary.txt: {e}")

        if not loaded_words:
            for raw_w in FALLBACK_VN_TWO_SYLLABLE_WORDS:
                w = _normalize_vn_syllable(raw_w)
                parts = w.split()
                if len(parts) == 2:
                    joined = f"{parts[0]} {parts[1]}"
                    if joined not in self._vn_words_set:
                        self._vn_words_set.add(joined)
                        self._vn_words_by_first[parts[0]].append(joined)
                        loaded_words.append(joined)
        self._vn_all_words = loaded_words

    def _pick_random_start_word(self, exclude: str = "") -> str:
        self._ensure_vn_dictionary()
        if not self._vn_all_words:
            return "học sinh"
        for _ in range(40):
            cand = random.choice(self._vn_all_words)
            if cand == exclude:
                continue
            second = cand.split()[1]
            # Pick a starting word that has at least 2 continuations
            if len(self._vn_words_by_first.get(second, ())) >= 2:
                return cand
        return random.choice(self._vn_all_words)

    def _has_continuations(self, last_syllable: str, used_set: set[str]) -> bool:
        self._ensure_vn_dictionary()
        norm = _normalize_vn_syllable(last_syllable)
        for cand in self._vn_words_by_first.get(norm, ()):
            if cand not in used_set:
                return True
        return False

    def _get_noitu_channel_id(self, guild_id: int) -> int:
        st = self._get_guild_settings(guild_id)
        cid = int(st.get("noitu_channel_id") or 0)
        if cid > 0:
            return cid
        raw = self._get_setting(f"guild:{guild_id}", "noitu_channel_id", "0")
        return int(raw) if raw.isdigit() else 0

    def _get_counting_channel_id(self, guild_id: int) -> int:
        raw = self._get_setting(f"guild:{guild_id}", "counting_channel_id", "0")
        return int(raw) if raw.isdigit() else 0

    @commands.command(name="setcounting")
    async def cmd_setcounting(self, ctx: commands.Context, target: str = "") -> None:
        """Cài đặt kênh chơi Đếm Số: .setcounting <#kênh|off>"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền cài kênh Đếm Số!"))
        if target.strip().lower() in ("off", "none", "0", "clear"):
            self._del_setting(f"guild:{ctx.guild.id}", "counting_channel_id")
            return await ctx.reply(reply_ok(self.bot, ctx.guild, "Đã tắt kênh Game Đếm Số!"))
        ch = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else None
        if not ch and target:
            digits = re.sub(r"\D+", "", target)
            if digits.isdigit():
                ch = ctx.guild.get_channel(int(digits))
        if not isinstance(ch, discord.TextChannel):
            cur = self._get_counting_channel_id(ctx.guild.id)
            cur_s = f"<#{cur}>" if cur else "*Chưa cấu hình*"
            return await ctx.reply(reply_warn(self.bot, ctx.guild, f"Kênh Đếm Số hiện tại: {cur_s}\nDùng `.setcounting #kênh` hoặc `.setcounting off`."))
        self._set_setting(f"guild:{ctx.guild.id}", "counting_channel_id", str(ch.id))
        await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã đặt kênh **Game Đếm Số** tại {ch.mention}! Gõ `.game` trong kênh để bắt đầu."))

    @commands.command(name="setnoitu")
    async def cmd_setnoitu(self, ctx: commands.Context, target: str = "") -> None:
        """Cài đặt kênh chơi Nối Từ Tiếng Việt: .setnoitu <#kênh|off>"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền cài kênh Nối Từ!"))
        if target.strip().lower() in ("off", "none", "0", "clear"):
            self._del_setting(f"guild:{ctx.guild.id}", "noitu_channel_id")
            try:
                with self._connect() as conn:
                    conn.execute("UPDATE store_settings SET noitu_channel_id = 0 WHERE guild_id = ?", (ctx.guild.id,))
                    conn.commit()
            except Exception:
                pass
            return await ctx.reply(reply_ok(self.bot, ctx.guild, "Đã tắt kênh Game Nối Từ!"))
        ch = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else None
        if not ch and target:
            digits = re.sub(r"\D+", "", target)
            if digits.isdigit():
                ch = ctx.guild.get_channel(int(digits))
        if not isinstance(ch, discord.TextChannel):
            cur = self._get_noitu_channel_id(ctx.guild.id)
            cur_s = f"<#{cur}>" if cur else "*Chưa cấu hình*"
            return await ctx.reply(reply_warn(self.bot, ctx.guild, f"Kênh Nối Từ hiện tại: {cur_s}\nDùng `.setnoitu #kênh` hoặc `.setnoitu off`."))
        self._set_setting(f"guild:{ctx.guild.id}", "noitu_channel_id", str(ch.id))
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO store_settings (guild_id, noitu_channel_id) VALUES (?, ?) ON CONFLICT(guild_id) DO UPDATE SET noitu_channel_id = excluded.noitu_channel_id",
                    (ctx.guild.id, ch.id),
                )
                conn.commit()
        except Exception:
            pass
        await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã đặt kênh **Game Nối Từ** tại {ch.mention}! Gõ `.game` trong kênh để bắt đầu."))

    def _start_new_word_chain(self, guild_id: int, channel_id: int, exclude: str = "") -> str:
        word = self._pick_random_start_word(exclude=exclude)
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO word_chain_games
                    (channel_id, guild_id, current_word, last_player_id, words_used_json, turn_count, active, created_at, last_activity_at)
                VALUES (?, ?, ?, 0, ?, 0, 1, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    guild_id = excluded.guild_id,
                    current_word = excluded.current_word,
                    last_player_id = 0,
                    words_used_json = excluded.words_used_json,
                    turn_count = 0,
                    active = 1,
                    created_at = excluded.created_at,
                    last_activity_at = excluded.last_activity_at
                """,
                (channel_id, guild_id, word, json.dumps([word], ensure_ascii=False), now, now),
            )
            conn.commit()
        return word

    def _start_new_counting(self, guild_id: int, channel_id: int) -> None:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO counting_games
                    (channel_id, guild_id, current_number, last_player_id, turn_count, active, created_at, last_activity_at)
                VALUES (?, ?, 0, 0, 0, 1, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    guild_id = excluded.guild_id,
                    current_number = 0,
                    last_player_id = 0,
                    turn_count = 0,
                    active = 1,
                    created_at = excluded.created_at,
                    last_activity_at = excluded.last_activity_at
                """,
                (channel_id, guild_id, now, now),
            )
            conn.commit()

    def _build_word_chain_start_embed(self, guild: discord.Guild, word: str) -> discord.Embed:
        next_syl = word.split()[-1]
        return build_mk_embed(
            self.bot,
            guild,
            title="🎮 TRÒ CHƠI NỐI TỪ TIẾNG VIỆT",
            description=(
                f"Trận đấu nối từ mới đã chính thức bắt đầu!\n\n"
                f"• Từ khởi đầu: **`{word}`**\n"
                f"👉 Chữ cần nối tiếp: **`{next_syl}`**\n\n"
                f"**📜 LUẬT CHƠI:**\n"
                f"1. Từ nối gồm đúng **2 tiếng** tiếng Việt có nghĩa.\n"
                f"2. Tiếng đầu trùng với chữ **`{next_syl}`** (hỗ trợ cả dấu cũ & mới).\n"
                f"3. Không lặp lại từ đã dùng và không nối 2 lượt liên tiếp.\n"
                f"4. 💥 **Từ Cụt:** Nối ra từ không còn từ nào nối tiếp được sẽ **CHIẾN THẮNG** ngay!"
            ),
            color=COLOR_DARK,
        )

    def _build_counting_start_embed(self, guild: discord.Guild) -> discord.Embed:
        return build_mk_embed(
            self.bot,
            guild,
            title="🔢 TRÒ CHƠI ĐẾM SỐ (COUNTING)",
            description=(
                "Trận đấu đếm số mới đã chính thức bắt đầu!\n\n"
                "• Số hiện tại: **`0`**\n"
                "👉 Số tiếp theo cần đếm là: **`1`**\n\n"
                "**📜 LUẬT CHƠI:**\n"
                "1. Nhập số tăng dần liên tiếp (`1`, `2`, `3`...).\n"
                "2. Đếm đúng ➔ Bot thả ✅ · Đếm sai ➔ Bot thả ❌ và reset về `0`!"
            ),
            color=COLOR_DARK,
        )

    @commands.command(name="game")
    async def cmd_game(self, ctx: commands.Context, sub: str = "") -> None:
        """Bắt đầu / reset / kết thúc Game Nối Từ hoặc Đếm Số: .game [reset|end]"""
        if not ctx.guild:
            return
        sub_l = (sub or "").strip().lower()
        noitu_ch_id = self._get_noitu_channel_id(ctx.guild.id)
        count_ch_id = self._get_counting_channel_id(ctx.guild.id)

        if ctx.channel.id == noitu_ch_id:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM word_chain_games WHERE channel_id = ?", (ctx.channel.id,)).fetchone()
            active = bool(row and int(row["active"] or 0) == 1)
            if sub_l in ("end", "stop"):
                if not active:
                    return await ctx.reply(reply_warn(self.bot, ctx.guild, "Hiện không có ván nối từ nào đang diễn ra!"))
                with self._connect() as conn:
                    conn.execute("UPDATE word_chain_games SET active = 0 WHERE channel_id = ?", (ctx.channel.id,))
                    conn.commit()
                return await ctx.send(f"🛑 **Ván Nối Từ đã được kết thúc bởi {ctx.author.mention}!** Gõ `.game` để chơi ván mới.")

            if active and sub_l not in ("reset", "new", "restart"):
                last_act = int(row["last_activity_at"] or 0)
                if int(time.time()) - last_act <= 86400 and int(row["turn_count"] or 0) > 0:
                    cur_w = str(row["current_word"])
                    nxt = cur_w.split()[-1]
                    view = _build_stateless_view([
                        ui.Button(label="Tạo ván mới", style=discord.ButtonStyle.primary, custom_id="mk:wc_reset", emoji="🔄"),
                        ui.Button(label="Kết thúc", style=discord.ButtonStyle.danger, custom_id="mk:wc_end", emoji="🛑"),
                    ])
                    return await ctx.send(
                        f"⚠️ **Đang có ván Nối Từ diễn ra!**\n• Từ hiện tại: **`{cur_w}`** ➔ Chữ tiếp theo: **`{nxt}`** (Lượt: `{row['turn_count']}`)",
                        view=view,
                    )

            prev_word = str(row["current_word"]) if row else ""
            start_word = self._start_new_word_chain(ctx.guild.id, ctx.channel.id, exclude=prev_word)
            return await ctx.send(embed=self._build_word_chain_start_embed(ctx.guild, start_word))

        if ctx.channel.id == count_ch_id:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM counting_games WHERE channel_id = ?", (ctx.channel.id,)).fetchone()
            active = bool(row and int(row["active"] or 0) == 1)
            if sub_l in ("end", "stop"):
                if not active:
                    return await ctx.reply(reply_warn(self.bot, ctx.guild, "Hiện không có ván Đếm Số nào đang diễn ra!"))
                with self._connect() as conn:
                    conn.execute("UPDATE counting_games SET active = 0 WHERE channel_id = ?", (ctx.channel.id,))
                    conn.commit()
                return await ctx.send(f"🛑 **Ván Đếm Số đã được kết thúc bởi {ctx.author.mention}!** Gõ `.game` để chơi ván mới.")

            if active and sub_l not in ("reset", "new", "restart"):
                last_act = int(row["last_activity_at"] or 0)
                if int(time.time()) - last_act <= 86400 and int(row["current_number"] or 0) > 0:
                    cur_n = int(row["current_number"])
                    view = _build_stateless_view([
                        ui.Button(label="Đếm lại từ 0", style=discord.ButtonStyle.primary, custom_id="mk:cnt_reset", emoji="🔄"),
                        ui.Button(label="Kết thúc", style=discord.ButtonStyle.danger, custom_id="mk:cnt_end", emoji="🛑"),
                    ])
                    return await ctx.send(
                        f"⚠️ **Đang có ván Đếm Số diễn ra!**\n• Số hiện tại: **`{cur_n}`** ➔ Số tiếp theo: **`{cur_n + 1}`**",
                        view=view,
                    )

            self._start_new_counting(ctx.guild.id, ctx.channel.id)
            return await ctx.send(embed=self._build_counting_start_embed(ctx.guild))

        hint_parts = []
        if noitu_ch_id:
            hint_parts.append(f"Nối Từ: <#{noitu_ch_id}>")
        if count_ch_id:
            hint_parts.append(f"Đếm Số: <#{count_ch_id}>")
        hint = " | ".join(hint_parts) if hint_parts else "Admin hãy dùng `.setnoitu #kênh` hoặc `.setcounting #kênh` để cấu hình!"
        await ctx.reply(reply_err(self.bot, ctx.guild, f"Lệnh `.game` chỉ dùng trong kênh Mini-Game!\n{hint}"), mention_author=False)

    async def _handle_word_chain_message(self, message: discord.Message) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM word_chain_games WHERE channel_id = ? AND active = 1",
                (message.channel.id,),
            ).fetchone()
        if not row:
            return

        now = int(time.time())
        if now - int(row["last_activity_at"] or 0) > 86400:
            with self._connect() as conn:
                conn.execute("UPDATE word_chain_games SET active = 0 WHERE channel_id = ?", (message.channel.id,))
                conn.commit()
            await message.channel.send("⏰ **Ván Nối Từ đã kết thúc do quá 24 giờ không có người chơi!** Gõ `.game` để bắt đầu ván mới.")
            return

        cleaned = re.sub(r"[.,/#!$%^&*;:{}=\-_`~()?\"'<>|]", " ", message.content)
        norm_text = _normalize_vn_syllable(cleaned)
        syllables = [p for p in norm_text.split() if p]
        if len(syllables) != 2:
            return  # Ignore casual multi-word chatter quietly unless clearly 1/3+ word attempt? Wait: give gentle feedback on 1-3 words!

        prev_word = str(row["current_word"])
        expected_first = _normalize_vn_syllable(prev_word.split()[-1])
        first_s, second_s = syllables[0], syllables[1]
        candidate = f"{first_s} {second_s}"

        if first_s != expected_first:
            await self._safe_react(message, "no", "❌")
            await message.reply(
                reply_err(self.bot, message.guild, f"Tiếng đầu phải là **`{expected_first}`**! *(Từ hiện tại: `{prev_word}`)*"),
                mention_author=False,
                delete_after=8,
            )
            return

        if int(row["last_player_id"] or 0) == message.author.id:
            await self._safe_react(message, "warn", "⚠️")
            await message.reply(
                reply_warn(self.bot, message.guild, "Bạn vừa nối lượt trước rồi! Hãy nhường người khác nối tiếp nhé."),
                mention_author=False,
                delete_after=8,
            )
            return

        try:
            used_list = json.loads(row["words_used_json"] or "[]")
        except Exception:
            used_list = [prev_word]
        used_set = {_normalize_vn_syllable(w) for w in used_list}
        if candidate in used_set:
            await self._safe_react(message, "warn", "⚠️")
            await message.reply(
                reply_warn(self.bot, message.guild, f"Từ **`{candidate}`** đã được dùng trong ván này rồi!"),
                mention_author=False,
                delete_after=8,
            )
            return

        self._ensure_vn_dictionary()
        if candidate not in self._vn_words_set:
            await self._safe_react(message, "no", "❌")
            await message.reply(
                reply_err(self.bot, message.guild, f"Từ **`{candidate}`** không có trong từ điển 2 tiếng! Hãy chọn từ khác bắt đầu bằng **`{expected_first}`**."),
                mention_author=False,
                delete_after=8,
            )
            return

        # Valid move!
        await self._safe_react(message, "yes", "✅")
        used_list.append(candidate)
        used_set.add(candidate)
        next_turn = int(row["turn_count"] or 0) + 1

        if not self._has_continuations(second_s, used_set):
            with self._connect() as conn:
                conn.execute(
                    "UPDATE word_chain_games SET current_word = ?, last_player_id = ?, words_used_json = ?, turn_count = ?, active = 0, last_activity_at = ? WHERE channel_id = ?",
                    (candidate, message.author.id, json.dumps(used_list, ensure_ascii=False), next_turn, now, message.channel.id),
                )
                conn.commit()
            champ = resolve_ui_emoji(self.bot, message.guild, "champion", "🏆")
            win_embed = build_mk_embed(
                self.bot,
                message.guild,
                title="💥 TỪ CỤT — KẾT THÚC TRẬN ĐẤU!",
                description=(
                    f"✨ {message.author.mention} đã nối **`{candidate}`** *(Lượt thứ {next_turn})*\n\n"
                    f"🚫 Không còn từ nào bắt đầu bằng **`{second_s}`** để nối tiếp!\n"
                    f"{champ} **Người chiến thắng:** {message.author.mention}!\n"
                    f"👉 Gõ `.game` để bắt đầu ván mới!"
                ),
                color=COLOR_SUCCESS,
            )
            await message.channel.send(embed=win_embed)
            return

        with self._connect() as conn:
            conn.execute(
                "UPDATE word_chain_games SET current_word = ?, last_player_id = ?, words_used_json = ?, turn_count = ?, last_activity_at = ? WHERE channel_id = ?",
                (candidate, message.author.id, json.dumps(used_list, ensure_ascii=False), next_turn, now, message.channel.id),
            )
            conn.commit()
        await message.channel.send(f"✨ {message.author.mention} nối: **`{candidate}`** ➔ Chữ tiếp theo: **`{second_s}`** *(Lượt {next_turn})*")

    async def _handle_counting_message(self, message: discord.Message) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM counting_games WHERE channel_id = ? AND active = 1",
                (message.channel.id,),
            ).fetchone()
        if not row:
            return

        now = int(time.time())
        if now - int(row["last_activity_at"] or 0) > 86400:
            with self._connect() as conn:
                conn.execute("UPDATE counting_games SET active = 0 WHERE channel_id = ?", (message.channel.id,))
                conn.commit()
            await message.channel.send("⏰ **Ván Đếm Số đã kết thúc do quá 24 giờ không hoạt động!** Gõ `.game` để bắt đầu ván mới.")
            return

        text = message.content.strip()
        expected = int(row["current_number"] or 0) + 1
        if re.fullmatch(r"\d+", text) and int(text) == expected:
            await self._safe_react(message, "yes", "✅")
            with self._connect() as conn:
                conn.execute(
                    "UPDATE counting_games SET current_number = ?, last_player_id = ?, turn_count = turn_count + 1, last_activity_at = ? WHERE channel_id = ?",
                    (expected, message.author.id, now, message.channel.id),
                )
                conn.commit()
        else:
            await self._safe_react(message, "no", "❌")
            with self._connect() as conn:
                conn.execute(
                    "UPDATE counting_games SET current_number = 0, last_player_id = ?, turn_count = 0, last_activity_at = ? WHERE channel_id = ?",
                    (message.author.id, now, message.channel.id),
                )
                conn.commit()
            fail_embed = build_mk_embed(
                self.bot,
                message.guild,
                title="💥 ĐẾM SAI THỨ TỰ — RESET VỀ 0!",
                description=(
                    f"{message.author.mention} đã đếm sai!\n\n"
                    f"• Bạn đã nhập: **`{text[:40]}`**\n"
                    f"• Số đúng phải là: **`{expected}`**\n\n"
                    f"👉 Trò chơi bắt đầu lại từ **`0`** — Số tiếp theo là **`1`**!"
                ),
                color=COLOR_DANGER,
            )
            await message.channel.send(embed=fail_embed)

    async def _safe_react(self, message: discord.Message, key: str, fallback: str) -> None:
        try:
            em = _safe_component_emoji(self.bot, message.guild, key, fallback)
            await message.add_reaction(em)
        except Exception:
            try:
                await message.add_reaction(fallback)
            except Exception:
                pass

    # =========================================================================
    # SECTION 7B: OPTIONAL TRAINABLE AI ASSISTANT
    # =========================================================================
    @commands.command(name="setai")
    async def cmd_setai(self, ctx: commands.Context, mode: str = "", target: str = "") -> None:
        """Cài kênh AI Chat hoặc AI Train (Admin): .setai <chat|train> <#kênh|off>"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền cấu hình kênh AI!"))
        m = (mode or "").strip().lower()
        if m not in ("chat", "train"):
            chat_id = self._get_setting(f"guild:{ctx.guild.id}", "ai_chat_channel_id", "0")
            train_id = self._get_setting(f"guild:{ctx.guild.id}", "ai_train_channel_id", "0")
            c_disp = f"<#{chat_id}>" if chat_id.isdigit() and int(chat_id) > 0 else "*Chưa đặt*"
            t_disp = f"<#{train_id}>" if train_id.isdigit() and int(train_id) > 0 else "*Chưa đặt*"
            return await ctx.reply(
                reply_warn(
                    self.bot,
                    ctx.guild,
                    f"Cấu hình AI hiện tại: Chat={c_disp} | Train={t_disp}\nDùng `.setai chat #kênh` hoặc `.setai train #kênh` (hoặc `off`).",
                )
            )

        setting_key = "ai_chat_channel_id" if m == "chat" else "ai_train_channel_id"
        if target.strip().lower() in ("off", "none", "0", "clear"):
            self._del_setting(f"guild:{ctx.guild.id}", setting_key)
            return await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã tắt kênh AI `{m}`!"))

        ch = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else None
        if not ch and target:
            digits = re.sub(r"\D+", "", target)
            if digits.isdigit():
                ch = ctx.guild.get_channel(int(digits))
        if not isinstance(ch, discord.TextChannel):
            return await ctx.reply(reply_err(self.bot, ctx.guild, f"Vui lòng tag kênh hợp lệ! VD: `.setai {m} #kenh-ai`"))

        self._set_setting(f"guild:{ctx.guild.id}", setting_key, str(ch.id))
        has_key = bool((os.getenv("GEMINI_API_KEY") or "").strip() or (os.getenv("OPENROUTER_API_KEY") or "").strip())
        note = "" if has_key else "\n⚠️ *Lưu ý: Chưa phát hiện `GEMINI_API_KEY` hoặc `OPENROUTER_API_KEY` trong `.env`.*"
        await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã đặt kênh **AI {m.upper()}** tại {ch.mention}!{note}"))

    def _add_ai_rule(self, guild_id: int, instruction: str, author_id: int) -> int:
        now = int(time.time())
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO ai_training_rules (scope_key, instruction, created_by, created_at) VALUES (?, ?, ?, ?)",
                (f"guild:{guild_id}", instruction.strip()[:1000], author_id, now),
            )
            conn.commit()
            return int(cur.lastrowid)

    @commands.command(name="day", aliases=["train", "teach"])
    async def cmd_day(self, ctx: commands.Context, *, rule: str = "") -> None:
        """Dạy thêm quy tắc cho Trợ Lý AI (Admin): .day <quy_tắc>"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền huấn luyện AI!"))
        clean = rule.strip()
        if not clean:
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Cú pháp: `.day <quy_tắc>`", example="`.day Luôn xưng hô thân thiện và giới thiệu bảng giá .banggia`"))
        rule_id = self._add_ai_rule(ctx.guild.id, clean, ctx.author.id)
        embed = build_mk_embed(
            self.bot,
            ctx.guild,
            title="🎓 ĐÃ LƯU BÀI HỌC AI MỚI",
            description=f"**Mã bài học:** `#{rule_id}`\n**Nội dung:**\n> {clean[:1500]}\n\n*Quy tắc đã có hiệu lực ngay lập tức!*",
            color=COLOR_SUCCESS,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @commands.command(name="listday", aliases=["listteach", "listrules"])
    async def cmd_listday(self, ctx: commands.Context) -> None:
        """Xem danh sách bài học đã dạy cho AI (Admin): .listday"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền xem danh sách bài học AI!"))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, instruction FROM ai_training_rules WHERE scope_key = ? ORDER BY id ASC",
                (f"guild:{ctx.guild.id}",),
            ).fetchall()
        if not rows:
            return await ctx.reply(reply_warn(self.bot, ctx.guild, "Chưa có bài học huấn luyện AI nào. Dùng `.day <quy_tắc>` để thêm!"))
        lines = [f"• **`#{r['id']}`**: {r['instruction']}" for r in rows]
        embed = build_mk_embed(
            self.bot,
            ctx.guild,
            title=f"📚 DANH SÁCH BÀI HỌC AI ({len(rows)})",
            description="\n".join(lines)[:4000],
            color=COLOR_DARK,
            footer_text="Dùng .xoaday <id> để xóa từng bài học.",
        )
        await ctx.reply(embed=embed, mention_author=False)

    @commands.command(name="xoaday", aliases=["unteach", "deleterule"])
    async def cmd_xoaday(self, ctx: commands.Context, rule_id: int = 0) -> None:
        """Xóa một bài học AI theo ID (Admin): .xoaday <id>"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền xóa bài học AI!"))
        if rule_id <= 0:
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Vui lòng nhập ID bài học hợp lệ! VD: `.xoaday 1`"))
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM ai_training_rules WHERE id = ? AND scope_key = ?",
                (rule_id, f"guild:{ctx.guild.id}"),
            )
            conn.commit()
        if cur.rowcount > 0:
            await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã xóa bài học AI `#{rule_id}`!"), mention_author=False)
        else:
            await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy bài học `#{rule_id}` trong server này!"), mention_author=False)

    @commands.command(name="clearday", aliases=["clearteach"])
    async def cmd_clearday(self, ctx: commands.Context) -> None:
        """Xóa toàn bộ bài học huấn luyện AI của server (Admin): .clearday"""
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền xóa toàn bộ bài học AI!"))
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM ai_training_rules WHERE scope_key = ?", (f"guild:{ctx.guild.id}",))
            conn.commit()
        await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã xóa toàn bộ `{cur.rowcount}` bài học huấn luyện AI!"), mention_author=False)

    @commands.command(name="clearai", aliases=["resetai"])
    async def cmd_clearai(self, ctx: commands.Context) -> None:
        """Làm mới lịch sử trò chuyện AI của riêng bạn: .clearai"""
        if not ctx.guild:
            return
        key = (ctx.guild.id, ctx.author.id)
        if key in self._ai_sessions and self._ai_sessions[key]:
            self._ai_sessions[key].clear()
            await ctx.reply(reply_ok(self.bot, ctx.guild, "Đã làm mới lịch sử trò chuyện AI của bạn!"), mention_author=False)
        else:
            await ctx.reply(reply_warn(self.bot, ctx.guild, "Bạn hiện chưa có lịch sử trò chuyện AI nào cần xóa."), mention_author=False)

    @commands.command(name="aimodel")
    async def cmd_aimodel(self, ctx: commands.Context, *, model_name: str = "") -> None:
        """Xem hoặc đổi model AI ưu tiên: .aimodel [tên_model]"""
        if not ctx.guild:
            return
        clean = model_name.strip()
        if not clean:
            cur_model = self._get_setting(f"guild:{ctx.guild.id}", "ai_model", "") or (
                os.getenv("GEMINI_MODEL") or os.getenv("OPENROUTER_MODEL") or "gemini-2.0-flash"
            )
            has_gem = bool((os.getenv("GEMINI_API_KEY") or "").strip())
            has_or = bool((os.getenv("OPENROUTER_API_KEY") or "").strip())
            embed = build_mk_embed(
                self.bot,
                ctx.guild,
                title="🤖 CẤU HÌNH MÔ HÌNH TRỢ LÝ AI",
                description=(
                    f"{fmt_kv('🧠', 'Model hiện tại', cur_model)}\n"
                    f"{fmt_kv('🔑', 'Google Gemini API', '🟢 Đã cấu hình' if has_gem else '⚫ Chưa cấu hình', code=False)}\n"
                    f"{fmt_kv('🔑', 'OpenRouter API', '🟢 Đã cấu hình' if has_or else '⚫ Chưa cấu hình', code=False)}\n\n"
                    f"*Admin đổi model bằng `.aimodel <tên_model>` (VD: `gemini-2.0-flash`, `deepseek/deepseek-chat`)*"
                ),
                color=COLOR_DARK,
            )
            return await ctx.reply(embed=embed, mention_author=False)

        if not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền đổi model AI!"))
        self._set_setting(f"guild:{ctx.guild.id}", "ai_model", clean[:100])
        await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã đặt model AI ưu tiên thành **`{clean}`**!"), mention_author=False)

    async def _call_ai_providers(
        self,
        system_prompt: str,
        history: List[Dict[str, str]],
        preferred_model: str,
    ) -> Tuple[Optional[str], str]:
        gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        openrouter_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
        if not gemini_key and not openrouter_key:
            return None, "NO_API_KEY"

        use_openrouter_first = ("/" in preferred_model and bool(openrouter_key)) or (not gemini_key and bool(openrouter_key))
        providers = (["openrouter", "gemini"] if use_openrouter_first else ["gemini", "openrouter"])

        timeout = aiohttp.ClientTimeout(total=22)
        last_err = "Không thể kết nối AI."
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for prov in providers:
                if prov == "gemini" and gemini_key:
                    model = preferred_model if "/" not in preferred_model else "gemini-2.0-flash"
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{quote(model)}:generateContent?key={quote(gemini_key)}"
                    contents = [
                        {"role": ("model" if m["role"] == "assistant" else "user"), "parts": [{"text": m["content"]}]}
                        for m in history
                    ]
                    payload = {
                        "system_instruction": {"parts": [{"text": system_prompt}]},
                        "contents": contents,
                        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 900},
                    }
                    try:
                        async with session.post(url, json=payload) as resp:
                            if resp.status == 200:
                                data = await resp.json()
                                cands = data.get("candidates") or []
                                if cands:
                                    parts = (cands[0].get("content") or {}).get("parts") or []
                                    text = "".join(str(p.get("text") or "") for p in parts).strip()
                                    if text:
                                        return text, ""
                            else:
                                last_err = f"Gemini HTTP {resp.status}"
                    except Exception as e:
                        last_err = f"Gemini error: {e}"

                elif prov == "openrouter" and openrouter_key:
                    model = preferred_model if "/" in preferred_model else (os.getenv("OPENROUTER_MODEL") or "deepseek/deepseek-chat")
                    url = "https://openrouter.ai/api/v1/chat/completions"
                    headers = {
                        "Authorization": f"Bearer {openrouter_key}",
                        "Content-Type": "application/json",
                    }
                    msgs = [{"role": "system", "content": system_prompt}] + history
                    payload = {"model": model, "messages": msgs, "max_tokens": 900}
                    try:
                        async with session.post(url, headers=headers, json=payload) as resp:
                            if resp.status == 200:
                                data = await resp.json()
                                choices = data.get("choices") or []
                                if choices:
                                    text = str((choices[0].get("message") or {}).get("content") or "").strip()
                                    if text:
                                        return text, ""
                            else:
                                last_err = f"OpenRouter HTTP {resp.status}"
                    except Exception as e:
                        last_err = f"OpenRouter error: {e}"
        return None, last_err

    async def _handle_ai_chat_message(self, message: discord.Message) -> None:
        if not message.guild:
            return
        text = message.content.strip()
        if not text:
            return

        # Fetch guild training rules
        rules_text = ""
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT instruction FROM ai_training_rules WHERE scope_key = ? ORDER BY id ASC LIMIT 50",
                    (f"guild:{message.guild.id}",),
                ).fetchall()
            if rows:
                rules_text = "\n".join(f"- {r['instruction']}" for r in rows)
        except Exception:
            pass

        st = self._get_guild_settings(message.guild.id)
        brand = str(st.get("store_name") or message.guild.name)
        system_prompt = (
            f"Bạn là trợ lý AI thân thiện của {brand} trên Discord. "
            f"Hãy trả lời ngắn gọn, tự nhiên bằng tiếng Việt, rõ ràng và lịch sự.\n"
        )
        if rules_text:
            system_prompt += f"\nQuy tắc huấn luyện từ Admin (bắt buộc tuân thủ):\n{rules_text}\n"

        sess_key = (message.guild.id, message.author.id)
        sess = self._ai_sessions[sess_key]
        sess.append({"role": "user", "content": text[:1500]})

        preferred_model = self._get_setting(f"guild:{message.guild.id}", "ai_model", "") or (
            os.getenv("GEMINI_MODEL") or os.getenv("OPENROUTER_MODEL") or "gemini-2.0-flash"
        )

        async with message.channel.typing():
            reply_text, err = await self._call_ai_providers(system_prompt, list(sess), preferred_model)

        if err == "NO_API_KEY":
            sess.pop()
            await message.reply(
                reply_warn(
                    self.bot,
                    message.guild,
                    "Trợ lý AI chưa được kích hoạt vì chưa cấu hình `GEMINI_API_KEY` hoặc `OPENROUTER_API_KEY` trong `.env`! "
                    "*(Admin vui lòng thêm API key rồi khởi động lại bot.)*",
                ),
                mention_author=False,
            )
            return

        if not reply_text:
            sess.pop()
            await message.reply(
                reply_err(self.bot, message.guild, f"Trợ lý AI tạm thời bận (`{err}`). Vui lòng thử lại sau ít giây!"),
                mention_author=False,
            )
            return

        sess.append({"role": "assistant", "content": reply_text[:1500]})
        await message.reply(reply_text[:1950], mention_author=False, allowed_mentions=discord.AllowedMentions.none())

    # =========================================================================
    # SECTION 8: EVENT LISTENERS (on_ready, on_member_join, on_message, on_interaction)
    # =========================================================================
    @commands.Cog.listener("on_ready")
    async def on_ready_restore(self) -> None:
        await self._restore_saved_presence()

    @commands.Cog.listener("on_member_join")
    async def on_member_join_track(self, member: discord.Member) -> None:
        if member.bot or not member.guild:
            return
        now = int(time.time())
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO recent_joins (guild_id, user_id, joined_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(guild_id, user_id) DO UPDATE SET joined_at = excluded.joined_at
                    """,
                    (member.guild.id, member.id, now),
                )
                conn.commit()
        except Exception:
            pass

    async def _handle_welcomer_greeting(self, message: discord.Message) -> None:
        if not message.guild or not isinstance(message.author, discord.Member):
            return

        # Eligible if author has configured welcomer_role_id OR is Staff/Admin
        welcomer_rid_raw = self._get_setting(f"guild:{message.guild.id}", "welcomer_role_id", "0")
        welcomer_rid = int(welcomer_rid_raw) if welcomer_rid_raw.isdigit() else 0
        has_wlc_role = bool(welcomer_rid and any(r.id == welcomer_rid for r in message.author.roles))
        if not (has_wlc_role or self._is_staff(message.author)):
            return

        content_norm = unicodedata.normalize("NFC", message.content)
        if not GREETING_PATTERN.search(content_norm):
            return

        now = int(time.time())
        window_seconds = 600  # 10 minutes
        candidate_ids: List[int] = []

        # 1. Explicit mentioned non-bot non-self users
        for u in message.mentions:
            if not u.bot and u.id != message.author.id:
                candidate_ids.append(u.id)

        # 2. If replying to a newly joined member
        if not candidate_ids and message.reference and isinstance(message.reference.resolved, discord.Message):
            ref_author = message.reference.resolved.author
            if ref_author and not ref_author.bot and ref_author.id != message.author.id:
                candidate_ids.append(ref_author.id)

        if not candidate_ids:
            return

        awarded_users: List[int] = []
        with self._connect() as conn:
            for target_uid in dict.fromkeys(candidate_ids):
                # Check join time (DB recent_joins first, fallback Member.joined_at)
                row_j = conn.execute(
                    "SELECT joined_at FROM recent_joins WHERE guild_id = ? AND user_id = ?",
                    (message.guild.id, target_uid),
                ).fetchone()
                joined_at = int(row_j["joined_at"]) if row_j else 0
                if not joined_at:
                    m_obj = message.guild.get_member(target_uid)
                    if m_obj and m_obj.joined_at:
                        joined_at = int(m_obj.joined_at.timestamp())
                if not joined_at or (now - joined_at) < 0 or (now - joined_at) > window_seconds:
                    continue

                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO member_welcomes (guild_id, welcomer_id, new_member_id, welcomed_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (message.guild.id, message.author.id, target_uid, now),
                )
                if cur.rowcount > 0:
                    awarded_users.append(target_uid)
            conn.commit()

        if awarded_users:
            pts = len(awarded_users) * 2
            new_total = self._update_staff_points_db(message.guild.id, message.author.id, message.author.display_name, pts)
            await self.refresh_leaderboards(message.guild.id, "staff")
            await self._safe_react(message, "yes", "✅")
            pings = ", ".join(f"<@{u}>" for u in awarded_users)
            await message.reply(
                reply_ok(
                    self.bot,
                    message.guild,
                    f"**+{pts} điểm** chào mừng thành viên mới ({pings}) cho {message.author.mention}! *(Tổng: `{new_total} điểm`)*",
                ),
                mention_author=False,
                allowed_mentions=discord.AllowedMentions(users=False),
            )

    @commands.Cog.listener("on_message")
    async def on_message_parity(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
            return

        content_raw = (message.content or "").strip()
        if not content_raw:
            return
        content_low = content_raw.lower()

        # 1. Welcomer auto-point check (non-blocking)
        try:
            await self._handle_welcomer_greeting(message)
        except Exception:
            pass

        # 2. Special non-dot prefix shorthands (mk me, mk help, !sp, +mon/-mon, +diem/-diem, +qr, +voucher, +pay)
        try:
            if content_low == "mk me" or content_low.startswith("mk me "):
                args = content_raw[5:].strip().split()
                await self._handle_me_profile(message.channel, message.guild, message.author, args, message.mentions)
                return
            if content_low == "mkme" or content_low.startswith("mkme "):
                args = content_raw[4:].strip().split()
                await self._handle_me_profile(message.channel, message.guild, message.author, args, message.mentions)
                return
            if content_low in ("mk help", "mkhelp") or content_low.startswith(("mk help ", "mkhelp ")):
                await self._handle_mkhelp(message.channel, message.guild, message.author)
                return
            if content_low == "!sp":
                await self._handle_sp_list(message.channel, message.guild)
                return
            if content_low.startswith("+voucher ") or content_low == "+voucher":
                args = content_raw[8:].strip().split()
                await self._handle_voucher_create_text(message.channel, message.guild, message.author, args)
                return
            if content_low.startswith("+mon ") or content_low == "+mon":
                args = content_raw[4:].strip().split()
                await self._handle_mon(message.channel, message.guild, message.author, args, is_sub=False, mentions=message.mentions)
                return
            if content_low.startswith("-mon ") or content_low == "-mon":
                args = content_raw[4:].strip().split()
                await self._handle_mon(message.channel, message.guild, message.author, args, is_sub=True, mentions=message.mentions)
                return
            if content_low.startswith("+diem ") or content_low == "+diem":
                args = content_raw[5:].strip().split()
                await self._handle_diem(message.channel, message.guild, message.author, args, is_sub=False, mentions=message.mentions)
                return
            if content_low.startswith("-diem ") or content_low == "-diem":
                args = content_raw[5:].strip().split()
                await self._handle_diem(message.channel, message.guild, message.author, args, is_sub=True, mentions=message.mentions)
                return
            if content_low.startswith("+qr ") or content_low == "+qr":
                args = content_raw[3:].strip().split()
                await self._handle_staffqr(message.channel, message.guild, message.author, args, message.attachments)
                return
            if content_low.startswith("+pay ") or content_low == "+pay":
                args = content_raw[4:].strip().split()
                await self._handle_paybill(message.channel, message.guild, message.author, args)
                return
        except Exception as e:
            print(f"⚠️ [MKParity] Shorthand dispatch error: {e}")
            return

        # Skip standard bot prefixes (. and >) so bot.process_commands handles them cleanly
        if content_raw.startswith((".", ">", "/")):
            return

        # 3. Mini-Game channels (Word Chain & Counting)
        try:
            noitu_ch_id = self._get_noitu_channel_id(message.guild.id)
            if noitu_ch_id and message.channel.id == noitu_ch_id:
                await self._handle_word_chain_message(message)
                return
            count_ch_id = self._get_counting_channel_id(message.guild.id)
            if count_ch_id and message.channel.id == count_ch_id:
                await self._handle_counting_message(message)
                return
        except Exception as e:
            print(f"⚠️ [MKParity] Mini-game error: {e}")
            return

        # 4. AI Chat / AI Train channels
        try:
            ai_chat_id = int(self._get_setting(f"guild:{message.guild.id}", "ai_chat_channel_id", "0") or 0)
            ai_train_id = int(self._get_setting(f"guild:{message.guild.id}", "ai_train_channel_id", "0") or 0)
            if ai_train_id and message.channel.id == ai_train_id:
                m_teach = re.match(r"^(?:dạy|day)\s*:\s*(.+)$", content_raw, re.IGNORECASE | re.DOTALL)
                if m_teach:
                    if self._is_admin(message.author):
                        rid = self._add_ai_rule(message.guild.id, m_teach.group(1), message.author.id)
                        await message.reply(reply_ok(self.bot, message.guild, f"Đã nạp bài học AI mới **`#{rid}`**!"), mention_author=False)
                    else:
                        await message.reply(reply_err(self.bot, message.guild, "Chỉ Admin mới được dạy quy tắc cho AI!"), mention_author=False)
                    return
                await self._handle_ai_chat_message(message)
                return
            if ai_chat_id and message.channel.id == ai_chat_id:
                await self._handle_ai_chat_message(message)
                return
        except Exception as e:
            print(f"⚠️ [MKParity] AI chat error: {e}")

    @commands.Cog.listener("on_interaction")
    async def on_interaction_persistent(self, interaction: discord.Interaction) -> None:
        """Persistent dispatcher for all mk:* buttons and select menus (100% restart-safe)."""
        if interaction.type != discord.InteractionType.component:
            return
        data = interaction.data or {}
        custom_id = str(data.get("custom_id") or "")
        if not custom_id.startswith("mk:"):
            return

        try:
            # 1. Voucher Claim Button
            if custom_id.startswith("mk:claim_voucher:"):
                if not interaction.guild:
                    return await interaction.response.send_message(
                        reply_err(self.bot, None, "Chỉ dùng trong máy chủ!"),
                        ephemeral=True,
                    )
                vid_str = custom_id.split(":", 2)[2]
                if not vid_str.isdigit():
                    return await interaction.response.send_message(
                        reply_err(self.bot, interaction.guild, "Mã voucher không hợp lệ!"),
                        ephemeral=True,
                    )
                res = self._claim_voucher_atomic(interaction.guild.id, interaction.user.id, int(vid_str))
                if not res["ok"]:
                    return await interaction.response.send_message(
                        reply_err(self.bot, interaction.guild, res["message"]),
                        ephemeral=True,
                    )
                v = res["voucher"]
                new_rem = int(res["remaining_quantity"])
                if interaction.message:
                    try:
                        updated_embed = self._build_voucher_embed(
                            interaction.guild,
                            v["code"],
                            new_rem,
                            int(v["expiry_timestamp"]),
                            str(v["expiry_display"]),
                            str(v["product_restriction"] or ""),
                            str(v["discount_display"]),
                        )
                        updated_view = self._build_voucher_view(interaction.guild, int(v["voucher_id"]), disabled=(new_rem <= 0))
                        await interaction.message.edit(embed=updated_embed, view=updated_view)
                    except Exception:
                        pass
                await interaction.response.send_message(
                    reply_ok(
                        self.bot,
                        interaction.guild,
                        f"Bạn đã lụm thành công voucher **`{v['code']}`** (-`{v['discount_display']}`)! "
                        f"Gõ `mk me` hoặc `/myvouchers` để kiểm tra kho voucher của bạn.",
                    ),
                    ephemeral=True,
                )
                return

            # 2. Payment Card Confirm Button
            if custom_id.startswith("mk:pay_confirm:"):
                bill_ref = custom_id.split(":", 2)[2]
                await self._handle_pay_confirm_click(interaction, bill_ref)
                return

            # 3. Payment Card Apply Voucher Button -> Open Modal
            if custom_id.startswith("mk:apply_voucher:"):
                bill_ref = custom_id.split(":", 2)[2]
                await interaction.response.send_modal(ApplyVoucherModal(self, bill_ref, interaction.message))
                return

            # 4. Form Buttons -> Open Modal
            if custom_id == "mk:form_token":
                await interaction.response.send_modal(TokenFormModal(self, interaction.message))
                return
            if custom_id == "mk:form_login":
                await interaction.response.send_modal(LoginFormModal(self, interaction.message))
                return

            # 5. Interactive Help Select Menu
            if custom_id.startswith("mk:help_select:"):
                caller_str = custom_id.split(":", 2)[2]
                if caller_str.isdigit() and interaction.user.id != int(caller_str):
                    return await interaction.response.send_message(
                        reply_err(self.bot, interaction.guild, "Bạn không phải người mở menu trợ giúp này! Hãy gõ `mk help` để mở bảng riêng."),
                        ephemeral=True,
                    )
                values = data.get("values") or []
                choice = str(values[0]) if values else "shop"
                if choice == "admin" and not self._is_admin(interaction.user):
                    return await interaction.response.send_message(
                        reply_err(self.bot, interaction.guild, "Bạn không có quyền xem danh mục Admin!"),
                        ephemeral=True,
                    )
                if interaction.guild:
                    embed = self._build_mkhelp_category_embed(interaction.guild, choice)
                    await interaction.response.edit_message(embed=embed)
                return

            # 6. Mini-Game Buttons
            if custom_id == "mk:wc_reset" and interaction.guild and interaction.channel:
                start_word = self._start_new_word_chain(interaction.guild.id, interaction.channel.id)
                await interaction.response.send_message(embed=self._build_word_chain_start_embed(interaction.guild, start_word))
                return
            if custom_id == "mk:wc_end" and interaction.guild and interaction.channel:
                with self._connect() as conn:
                    conn.execute("UPDATE word_chain_games SET active = 0 WHERE channel_id = ?", (interaction.channel.id,))
                    conn.commit()
                await interaction.response.send_message(f"🛑 **Ván Nối Từ đã kết thúc bởi {interaction.user.mention}!** Gõ `.game` để chơi ván mới.")
                return
            if custom_id == "mk:cnt_reset" and interaction.guild and interaction.channel:
                self._start_new_counting(interaction.guild.id, interaction.channel.id)
                await interaction.response.send_message(embed=self._build_counting_start_embed(interaction.guild))
                return
            if custom_id == "mk:cnt_end" and interaction.guild and interaction.channel:
                with self._connect() as conn:
                    conn.execute("UPDATE counting_games SET active = 0 WHERE channel_id = ?", (interaction.channel.id,))
                    conn.commit()
                await interaction.response.send_message(f"🛑 **Ván Đếm Số đã kết thúc bởi {interaction.user.mention}!** Gõ `.game` để chơi ván mới.")
                return
        except Exception as e:
            err_msg = reply_err(self.bot, interaction.guild, f"Đã xảy ra lỗi khi xử lý tương tác: `{e}`")
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(err_msg, ephemeral=True)
                else:
                    await interaction.response.send_message(err_msg, ephemeral=True)
            except Exception:
                pass

    # =========================================================================
    # 8. KHO ICON TOÀN BOT (.icons / .seticon / /icons) — TÙY CHỈNH MỌI ICON
    # =========================================================================
    def _build_icons_overview_embed(self, guild: discord.Guild) -> discord.Embed:
        from core.ui_theme import get_effective_icons_catalog
        items = get_effective_icons_catalog(self.bot, guild, self._db_path)
        groups: Dict[str, List[str]] = {}
        custom_count = 0
        for it in items:
            tag = " *(custom)*" if it["custom"] else ""
            if it["custom"]:
                custom_count += 1
            eff = it["effective"] or "`(tắt)`"
            groups.setdefault(it["group"], []).append(
                f"{eff} `{it['key']}` — {it['label']}{tag}"
            )
        embed = build_mk_embed(
            self.bot,
            guild,
            title=ornamental_title("KHO ICON TOÀN BOT"),
            description=(
                fmt_callout(
                    f"Đang tùy chỉnh `{custom_count}/{len(items)}` icon cho server **{guild.name}**",
                    "Dùng `.seticon <tên_key> <emoji|off|reset>` hoặc mở Web `/dash` → Menu & Bảng → Kho Icon Toàn Bot",
                )
            ),
            color=COLOR_DARK,
        )
        for gname, lines in groups.items():
            embed.add_field(name=f"▸ {gname}", value="\n".join(lines)[:1024], inline=False)
        return embed

    @commands.command(name="icons", aliases=["iconpack", "xemicon", "dsicon"])
    async def cmd_icons(self, ctx: commands.Context):
        """Xem toàn bộ 26 Icon hệ thống đang dùng cho server (Admin/Staff)."""
        if not ctx.guild or not self._is_staff(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Staff / Admin mới được xem bảng cấu hình Icon!"))
        await ctx.send(embed=self._build_icons_overview_embed(ctx.guild))

    @commands.command(name="seticon", aliases=["doiicon", "customicon"])
    async def cmd_seticon(self, ctx: commands.Context, key: str = "", *, emoji_val: str = ""):
        """
        Đổi bất kỳ Icon nào trên toàn bot cho server này (áp dụng ngay lập tức):
          .seticon <key> <emoji | :shortcode: | off | reset>
          .seticon resetall   -> Khôi phục toàn bộ về tự động
        """
        if not ctx.guild or not self._is_admin(ctx.author):
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Chỉ Admin mới có quyền tùy chỉnh Icon hệ thống!"))
        from core.ui_theme import MK_EMOJI_META, save_custom_icons, resolve_ui_emoji
        k = (key or "").strip().lower()
        if not k:
            return await ctx.send(embed=self._build_icons_overview_embed(ctx.guild))
        if k in ("resetall", "reset_all", "clear"):
            save_custom_icons(self._db_path, ctx.guild.id, {}, merge=False)
            return await ctx.reply(reply_ok(self.bot, ctx.guild, "Đã khôi phục toàn bộ 26 Icon hệ thống về chế độ tự động nhận diện!"))
        if k not in MK_EMOJI_META:
            keys_str = ", ".join(f"`{x}`" for x in sorted(MK_EMOJI_META.keys()))
            return await ctx.reply(reply_err(self.bot, ctx.guild, f"Không tìm thấy key icon `{k}`!\nCác key hợp lệ: {keys_str}"))
        val = (emoji_val or "").strip()
        if not val:
            return await ctx.reply(reply_err(self.bot, ctx.guild, "Vui lòng nhập emoji mới (hoặc `off` để tắt, `reset` để về mặc định).", example=f"`.seticon {k} <a:ten:id>` hoặc `.seticon {k} reset`"))
        save_custom_icons(self._db_path, ctx.guild.id, {k: val}, merge=True)
        eff = resolve_ui_emoji(self.bot, ctx.guild, k)
        disp = eff if eff else "`(đã tắt)`"
        await ctx.reply(reply_ok(self.bot, ctx.guild, f"Đã cập nhật Icon `{k}` thành {disp} — áp dụng ngay toàn server!"))

    @app_commands.command(name="icons", description="Xem hoặc đổi bất kỳ Icon/Emoji tùy chỉnh nào trên toàn bot")
    @app_commands.describe(
        key="Tên key icon muốn đổi (để trống để xem toàn bộ 26 key, hoặc nhập 'resetall')",
        emoji="Emoji mới (<a:ten:id>, :shortcode:, Unicode, 'off' để ẩn, hoặc 'reset')",
    )
    async def slash_icons(self, interaction: discord.Interaction, key: Optional[str] = None, emoji: Optional[str] = None):
        if not interaction.guild or not self._is_admin(interaction.user):
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, "Chỉ Admin mới có quyền tùy chỉnh Kho Icon hệ thống!"),
                ephemeral=True,
            )
        from core.ui_theme import MK_EMOJI_META, save_custom_icons, resolve_ui_emoji
        k = (key or "").strip().lower()
        if not k:
            return await interaction.response.send_message(embed=self._build_icons_overview_embed(interaction.guild), ephemeral=True)
        if k in ("resetall", "reset_all", "clear"):
            save_custom_icons(self._db_path, interaction.guild.id, {}, merge=False)
            return await interaction.response.send_message(
                reply_ok(self.bot, interaction.guild, "Đã khôi phục toàn bộ 26 Icon hệ thống về mặc định!"),
                ephemeral=True,
            )
        if k not in MK_EMOJI_META:
            return await interaction.response.send_message(
                reply_err(self.bot, interaction.guild, f"Key `{k}` không hợp lệ! Chạy `/icons` (để trống) để xem danh sách 26 key."),
                ephemeral=True,
            )
        val = (emoji or "").strip()
        if not val:
            eff = resolve_ui_emoji(self.bot, interaction.guild, k)
            return await interaction.response.send_message(
                f"Icon `{k}` hiện tại: {eff or '`(đã tắt)`'}\nDùng `/icons key:{k} emoji:<emoji mới>` để đổi.",
                ephemeral=True,
            )
        save_custom_icons(self._db_path, interaction.guild.id, {k: val}, merge=True)
        eff = resolve_ui_emoji(self.bot, interaction.guild, k)
        await interaction.response.send_message(
            reply_ok(self.bot, interaction.guild, f"Đã đổi Icon `{k}` thành {eff or '`(đã tắt)`'} — áp dụng ngay lập tức!"),
            ephemeral=True,
        )


def _release_alias_if_shadowed(bot: commands.Bot, alias_name: str) -> None:
    """
    Safely release a secondary alias (e.g. `me` on `profile`, `leaderboard` on `top`)
    without removing the primary command (`profile`/`top`), preventing CommandRegistrationError.
    """
    existing = bot.all_commands.get(alias_name)
    if existing is not None and existing.name != alias_name:
        bot.all_commands.pop(alias_name, None)
        if alias_name in existing.aliases:
            existing.aliases = [a for a in existing.aliases if a != alias_name]


async def setup(bot: commands.Bot) -> None:
    _release_alias_if_shadowed(bot, "me")
    _release_alias_if_shadowed(bot, "leaderboard")
    await bot.add_cog(MKParityCog(bot))
