# -*- coding: utf-8 -*-
"""
Unified UI/UX Design System matching D:\\giahoai\\mkbot 08.11.26 (Branch 2).
- Seamless Dark palette (#2B2D31 primary, #57F287 success, #ED4245 danger, #5865F2 CTA)
- Ornamental titles, callout blocks, inline-code value formatting
- Multi-guild safe Emoji Registry (Branch-2 ID -> Guild matching name -> Unicode fallback)
"""

from __future__ import annotations

import re
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional, Tuple

import discord

VN_TZ = timezone(timedelta(hours=7))

# Exact mkbot 08.11.26 semantic palette
COLOR_DARK = 0x2B2D31
COLOR_SUCCESS = 0x57F287
COLOR_DANGER = 0xED4245
COLOR_WARNING = 0xFEE75C
COLOR_BRAND = 0x5865F2
COLOR_INFO = 0x3498DB

# Emoji registry: key -> (branch2_custom_id, candidate_names, unicode_fallback)
MK_EMOJI_META: Dict[str, Tuple[int, Tuple[str, ...], str]] = {
    "yes":       (1543661941606719542, ("icon_yes", "yes", "check", "tick"), "✅"),
    "no":        (1543662184335147038, ("icon_no", "no", "cross", "error"), "❌"),
    "arrow":     (1514162445516406934, ("arrow2", "arrow", "mui_ten"), "▸"),
    "loading":   (1514162467964260372, ("loading", "load", "spin"), "⏳"),
    "gift":      (1514162401442791427, ("gift", "giveaway", "ga"), "🎁"),
    "ga":        (1532424897710522368, ("ga", "tada", "party", "gift"), "🎉"),
    "voucher":   (1544694202049363989, ("voucher", "coupon", "ticket_tag"), "🎟️"),
    "claim":     (1543664691237359777, ("claim", "lum", "gift"), "🎁"),
    "money":     (1446734536502415503, ("money", "coin", "cash", "pay"), "💳"),
    "ship":      (1543661119129157733, ("icon_ship", "ship", "delivery", "box"), "📦"),
    "boom":      (1514162426461667458, ("boom", "fire", "spark"), "🎉"),
    "champion":  (1554130813358968832, ("champion", "trophy", "crown", "top"), "🏆"),
    "clock":     (1525734822180552785, ("clock", "time", "timer"), "⏰"),
    "star":      (1526884229688983592, ("adecorate_star", "star", "sparkle"), "✨"),
    "user":      (1535343261454041098, ("user", "member", "profile"), "👤"),
    "user_id":   (1538452605309689976, ("user_id", "id", "badge"), "🪪"),
    "note":      (1543660943849033858, ("big_note", "note", "bill", "doc"), "📝"),
    "download":  (1543664732303523911, ("download", "transcript", "file"), "📄"),
    "question":  (1514162497865912452, ("question", "help", "support"), "❓"),
    "lich":      (1514162483747430430, ("lich", "calendar", "date"), "📅"),
    "shield":    (0, ("shield", "warranty", "baohanh", "protect"), "🛡️"),
    "bell":      (0, ("bell", "remind", "notify", "alarm"), "🔔"),
    "ticket":    (0, ("ticket", "cart", "buy"), "🎫"),
    "warn":      (0, ("warn", "warning", "alert"), "⚠️"),
    "web":       (0, ("web", "globe", "menu", "link"), "🌐"),
    "branch":    (0, ("branch", "link", "sync", "network"), "🔗"),
}


def _collect_emoji_maps(bot: Any, guild: Optional[discord.Guild]) -> Tuple[Dict[int, Tuple[str, bool]], Dict[str, Tuple[str, int, bool]]]:
    by_id: Dict[int, Tuple[str, bool]] = {}
    by_name: Dict[str, Tuple[str, int, bool]] = {}
    name_rank: Dict[str, int] = {}

    def _add(emojis: Any, base_rank: int) -> None:
        if not emojis:
            return
        for em in emojis:
            eid = getattr(em, "id", None)
            ename = getattr(em, "name", None)
            if not eid or not ename:
                continue
            if getattr(em, "available", True) is False:
                continue
            eid_int = int(eid)
            is_anim = bool(getattr(em, "animated", False))
            prev = by_id.get(eid_int)
            if prev is None or (is_anim and not prev[1]):
                by_id[eid_int] = (ename, is_anim)
            rank = base_rank + (1 if is_anim else 0)
            k = ename.lower()
            if k not in name_rank or rank > name_rank[k]:
                name_rank[k] = rank
                by_name[k] = (ename, eid_int, is_anim)

    try:
        if bot is not None:
            _add(getattr(bot, "_app_emojis_cache", None), 0)
            _add(getattr(bot, "emojis", None), 2)
    except Exception:
        pass
    if guild is not None:
        _add(getattr(guild, "emojis", None), 4)
    return by_id, by_name


def resolve_ui_emoji(
    bot: Any,
    guild: Optional[discord.Guild],
    key: str,
    fallback: Optional[str] = None,
) -> str:
    """Resolve an icon cleanly across guilds: Branch-2 ID -> Guild matching emoji -> Unicode fallback."""
    pref_id, pref_names, uni_fb = MK_EMOJI_META.get(key, (0, (key.lower(),), fallback or ""))
    by_id, by_name = _collect_emoji_maps(bot, guild)
    if pref_id and pref_id in by_id:
        rname, ranim = by_id[pref_id]
        return f"<{'a' if ranim else ''}:{rname}:{pref_id}>"
    for pname in pref_names:
        hit = by_name.get(pname)
        if hit:
            return f"<{'a' if hit[2] else ''}:{hit[0]}:{hit[1]}>"
    return fallback if fallback is not None else uni_fb


def ornamental_title(text: str) -> str:
    """Symmetric ornamental title matching mkbot 08.11.26."""
    return f"✦•┈๑⋅⋯ {text.strip().upper()} ⋯⋅๑┈·✦"


def ribbon_divider() -> str:
    """Decorative separator ribbon from mkbot 08.11.26."""
    return "**₊˚ ✧ ‿︵‿୨୧‿︵‿ ✧ ₊˚‿︵‿୨୧‿︵‿ ✧ ₊˚**"


def fmt_callout(headline: str, subline: str = "") -> str:
    """Callout greeting/status block matching mkbot 08.11.26."""
    base = f"**`୧` ⋅ {headline}**"
    if subline:
        return f"{base}\n> * __**{subline}**__"
    return base


def fmt_kv(icon: str, label: str, value: Any, code: bool = True) -> str:
    """Bullet key-value line with backtick-wrapped value."""
    val_str = f"`{value}`" if code else str(value)
    prefix = f"• {icon} " if icon else "• "
    return f"{prefix}**{label}:** {val_str}"


def fmt_vnd(amount: int) -> str:
    """Format VND integer with dot thousands separator (e.g. 150.000đ)."""
    try:
        return f"{int(amount):,}đ".replace(",", ".")
    except Exception:
        return "0đ"


def parse_money_vnd(raw: str) -> int:
    """Parse flexible Vietnamese money amounts: 50k, 1.5m, 2tr, 150.000, 200000."""
    s = str(raw or "").strip().lower().replace(",", ".").replace("đ", "").replace("vnd", "").replace(" ", "")
    if not s:
        raise ValueError("empty")
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(k|m|tr)?", s)
    if m:
        num = float(m.group(1))
        unit = m.group(2)
        if unit == "k":
            return int(round(num * 1_000))
        if unit in ("m", "tr"):
            return int(round(num * 1_000_000))
        # Handle dot-grouped integers like 150.000
        if "." in m.group(1) and len(m.group(1).split(".")[-1]) == 3:
            return int(m.group(1).replace(".", ""))
        return int(round(num))
    digits = re.sub(r"\D+", "", s)
    if digits:
        return int(digits)
    raise ValueError(f"Invalid money format: {raw}")


def parse_duration_extended(raw: str, prefer_months: bool = True) -> Tuple[int, str]:
    """
    Parse duration strings into (seconds, human_vi_display):
    - Supports: 30s, 10m (minutes when prefer_months=False; months when prefer_months=True for warranty/renewal),
      2h, 3d, 30d, 1th/3th/6th, 1mo/6mo, 1y/1n, or explicit date DD/MM/YYYY.
    """
    s = str(raw or "").strip().lower()
    if not s:
        raise ValueError("Thời hạn không được để trống.")

    # Explicit date DD/MM/YYYY
    m_date = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m_date:
        d, mo, y = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        target = datetime(y, mo, d, 23, 59, 59, tzinfo=VN_TZ)
        now = datetime.now(VN_TZ)
        diff = int((target - now).total_seconds())
        if diff <= 0:
            raise ValueError("Ngày hết hạn phải ở trong tương lai.")
        days = max(1, (diff + 86399) // 86400)
        return diff, f"{days} ngày (đến {d:02d}/{mo:02d}/{y})"

    m = re.fullmatch(r"(\d+)\s*(s|giay|m|p|phut|h|gio|d|ngay|w|tuan|mo|th|thang|y|nam|n)", s)
    if not m:
        raise ValueError("Định dạng thời hạn không hợp lệ (VD: `30d`, `3th`, `6m`, `1y` hoặc `31/12/2026`).")

    val = int(m.group(1))
    unit = m.group(2)
    if val <= 0:
        raise ValueError("Giá trị thời hạn phải lớn hơn 0.")

    if unit in ("s", "giay"):
        return val, f"{val} giây"
    if unit in ("p", "phut"):
        return val * 60, f"{val} phút"
    if unit in ("h", "gio"):
        return val * 3600, f"{val} giờ"
    if unit in ("d", "ngay"):
        return val * 86400, f"{val} ngày"
    if unit in ("w", "tuan"):
        return val * 7 * 86400, f"{val} tuần ({val * 7} ngày)"
    if unit in ("mo", "th", "thang"):
        return val * 30 * 86400, f"{val} tháng"
    if unit in ("y", "nam", "n"):
        return val * 365 * 86400, f"{val} năm"
    if unit == "m":
        if prefer_months:
            return val * 30 * 86400, f"{val} tháng"
        return val * 60, f"{val} phút"
    raise ValueError("Đơn vị thời hạn không hợp lệ.")


def _get_guild_brand_name(bot: Any, guild: Optional[discord.Guild]) -> str:
    try:
        if bot is not None and guild is not None:
            helpers = getattr(bot, "mk_helpers", None) or {}
            get_settings = helpers.get("get_guild_settings")
            if get_settings:
                st = get_settings(guild.id)
                name = str(st.get("store_name") or "").strip() if isinstance(st, dict) else ""
                if name:
                    return name
    except Exception:
        pass
    if guild is not None and getattr(guild, "name", None):
        return guild.name
    return "MK Shop"


def build_mk_embed(
    bot: Any = None,
    guild: Optional[discord.Guild] = None,
    *,
    title: Optional[str] = None,
    description: Optional[str] = None,
    color: int = COLOR_DARK,
    footer_text: Optional[str] = None,
    footer_icon: Optional[str] = None,
    show_footer: bool = True,
    thumbnail_url: Optional[str] = None,
    image_url: Optional[str] = None,
    author_name: Optional[str] = None,
    author_icon: Optional[str] = None,
    timestamp: bool = False,
) -> discord.Embed:
    """Build a Discord Embed adhering 100% to mkbot 08.11.26 visual conventions."""
    embed = discord.Embed(
        title=(title[:256] if title else None),
        description=(description[:4096] if description else None),
        color=color,
        timestamp=(datetime.now(VN_TZ) if timestamp else None),
    )
    if author_name:
        embed.set_author(name=author_name[:256], icon_url=author_icon or None)
    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)
    if image_url and str(image_url).startswith(("http://", "https://", "attachment://")):
        embed.set_image(url=image_url)
    if show_footer:
        ft = footer_text
        if not ft:
            brand = _get_guild_brand_name(bot, guild)
            ft = f"{brand} - Uy Tín Tạo Nên Thương Hiệu"
        embed.set_footer(text=ft[:2048], icon_url=footer_icon or None)
    return embed


def reply_ok(bot: Any, guild: Optional[discord.Guild], msg: str) -> str:
    return f"{resolve_ui_emoji(bot, guild, 'yes')} {msg}"


def reply_err(bot: Any, guild: Optional[discord.Guild], msg: str, example: Optional[str] = None) -> str:
    base = f"{resolve_ui_emoji(bot, guild, 'no')} {msg}"
    if example:
        return f"{base}\n*Ví dụ: {example}*"
    return base


def reply_warn(bot: Any, guild: Optional[discord.Guild], msg: str) -> str:
    return f"{resolve_ui_emoji(bot, guild, 'warn')} {msg}"
