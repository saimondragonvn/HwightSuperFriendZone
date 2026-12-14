# -*- coding: utf-8 -*-
"""
=============================================================================
COG: TRA CỨU THÔNG TIN DISCORD TOÀN DIỆN (.info / /info)
- .info                 : Xem thông tin bản thân
- .info sv / server     : Xem thông tin chi tiết Server + nút Icon/Banner/Roles/Emoji
- .info @user / <ID>    : Xem thông tin Thành viên hoặc User Discord bất kỳ (kể cả ngoài server)
- .info @Role / role    : Xem chi tiết Role (màu, thứ bậc, thành viên, quyền)
- .info #kênh / channel : Xem chi tiết Kênh / Thread / Voice
- .info discord.gg/xxx  : Tra cứu Server ngoài qua link Invite Discord
- .info <a:emoji:id>    : Tra cứu Custom Emoji (động/tĩnh, ngày tạo, link tải gốc)
- .info bot             : Xem thông tin & trạng thái hoạt động của Bot
- Kèm Slash Command /info (server | user | role | channel | invite | bot)
  và các lệnh viết tắt: .svinfo, .userinfo (.ui, .whois), .roleinfo (.ri),
  .channelinfo (.ci), .inviteinfo (.checksv), .botinfo.
=============================================================================
"""
from __future__ import annotations

import platform
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from typing import Any, List, Optional, Tuple, Union

import discord
from discord import app_commands, ui
from discord.ext import commands

VN_TZ = timezone(timedelta(hours=7))
COLOR_LOWKEY = 0x1E1F22
COLOR_ACCENT = 0x2B2D31
COG_STARTED_AT = time.time()

INVITE_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:discord\.gg|discord(?:app)?\.com/invite)/([A-Za-z0-9-]+)",
    re.IGNORECASE,
)
CUSTOM_EMOJI_RE = re.compile(r"^<(a?):([A-Za-z0-9_~-]{1,32}):(\d{15,25})>$")
USER_MENTION_RE = re.compile(r"^<@!?(\d{15,25})>$")
ROLE_MENTION_RE = re.compile(r"^<@&(\d{15,25})>$")
CHANNEL_MENTION_RE = re.compile(r"^<#(\d{15,25})>$")

BADGE_LABELS = [
    ("staff", "🛡️ Discord Staff"),
    ("partner", "🤝 Discord Partner"),
    ("hypesquad", "🎪 HypeSquad Events"),
    ("bug_hunter", "🐛 Bug Hunter Lv1"),
    ("bug_hunter_level_2", "🐞 Bug Hunter Lv2"),
    ("hypesquad_bravery", "🟣 HypeSquad Bravery"),
    ("hypesquad_brilliance", "🔴 HypeSquad Brilliance"),
    ("hypesquad_balance", "🟢 HypeSquad Balance"),
    ("early_supporter", "💎 Early Supporter"),
    ("early_verified_bot_developer", "👨‍💻 Early Verified Bot Dev"),
    ("discord_certified_moderator", "⚖️ Moderator Alumni"),
    ("active_developer", "⚡ Active Developer"),
    ("verified_bot", "✅ Verified Bot"),
    ("spammer", "⚠️ Flagged Spammer"),
]

VERIFICATION_VI = {
    discord.VerificationLevel.none: "Không giới hạn",
    discord.VerificationLevel.low: "Thấp (Xác minh Email)",
    discord.VerificationLevel.medium: "Trung bình (Tài khoản > 5 phút)",
    discord.VerificationLevel.high: "Cao (Thành viên > 10 phút)",
    discord.VerificationLevel.highest: "Rất cao (Xác minh SĐT)",
}

CONTENT_FILTER_VI = {
    discord.ContentFilter.disabled: "Tắt",
    discord.ContentFilter.no_role: "Quét thành viên chưa có Role",
    discord.ContentFilter.all_members: "Quét toàn bộ thành viên",
}

STATUS_VI = {
    discord.Status.online: "🟢 Trực tuyến",
    discord.Status.idle: "🟡 Chờ (Idle)",
    discord.Status.dnd: "🔴 Không làm phiền",
    discord.Status.offline: "⚫ Ngoại tuyến",
    discord.Status.invisible: "⚫ Ẩn danh",
}

FEATURE_VI = {
    "COMMUNITY": "Cộng đồng",
    "VANITY_URL": "Link Vanity",
    "BANNER": "Banner Server",
    "ANIMATED_ICON": "Icon Động",
    "ANIMATED_BANNER": "Banner Động",
    "INVITE_SPLASH": "Ảnh nền Invite",
    "DISCOVERABLE": "Khám phá",
    "VERIFIED": "Đã xác minh",
    "PARTNERED": "Đối tác Discord",
    "WELCOME_SCREEN_ENABLED": "Màn hình chào",
    "NEWS": "Kênh Thông báo",
    "ROLE_ICONS": "Icon Role",
    "AUTO_MODERATION": "AutoMod",
}

KEY_PERM_VI = [
    ("administrator", "Quản trị viên (Admin)"),
    ("manage_guild", "Quản lý Server"),
    ("manage_roles", "Quản lý Role"),
    ("manage_channels", "Quản lý Kênh"),
    ("manage_messages", "Quản lý Tin nhắn"),
    ("ban_members", "Ban thành viên"),
    ("kick_members", "Kick thành viên"),
    ("moderate_members", "Timeout thành viên"),
    ("mention_everyone", "Ping @everyone"),
    ("manage_webhooks", "Quản lý Webhook"),
    ("manage_nicknames", "Đổi biệt danh"),
    ("view_audit_log", "Xem Nhật ký Audit"),
    ("move_members", "Di chuyển Voice"),
    ("mute_members", "Mute Voice"),
]

CHANNEL_TYPE_VI = {
    discord.ChannelType.text: "💬 Kênh văn bản (Text)",
    discord.ChannelType.voice: "🔊 Kênh thoại (Voice)",
    discord.ChannelType.category: "📁 Danh mục (Category)",
    discord.ChannelType.news: "📢 Kênh thông báo (News)",
    discord.ChannelType.stage_voice: "🎙️ Sân khấu (Stage)",
    discord.ChannelType.forum: "🗂️ Diễn đàn (Forum)",
    discord.ChannelType.public_thread: "🧵 Luồng công khai (Thread)",
    discord.ChannelType.private_thread: "🔒 Luồng riêng tư (Thread)",
    discord.ChannelType.news_thread: "🧵 Luồng thông báo",
}


def fmt_ts(dt: Optional[datetime]) -> str:
    if not dt:
        return "Không rõ"
    unix = int(dt.timestamp())
    return f"<t:{unix}:F> (<t:{unix}:R>)"


def fmt_uptime(seconds: int) -> str:
    s = max(0, int(seconds))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h or parts:
        parts.append(f"{h}h")
    if m or parts:
        parts.append(f"{m}m")
    parts.append(f"{sec}s")
    return " ".join(parts)


def extract_badges(user: Union[discord.User, discord.Member]) -> List[str]:
    flags = getattr(user, "public_flags", None)
    if not flags:
        return []
    out: List[str] = []
    for attr, label in BADGE_LABELS:
        try:
            if getattr(flags, attr, False):
                out.append(label)
        except Exception:
            continue
    return out


def extract_key_perms(perms: discord.Permissions) -> List[str]:
    if perms.administrator:
        return ["👑 Quản trị viên (Toàn quyền)"]
    found = [label for attr, label in KEY_PERM_VI if getattr(perms, attr, False)]
    return found


def extract_all_perms(perms: discord.Permissions) -> List[str]:
    nice = []
    for name, val in perms:
        if val:
            nice.append(name.replace("_", " ").title())
    return nice


def _safe_asset_url(asset: Optional[discord.Asset], size: int = 1024) -> str:
    if not asset:
        return ""
    try:
        if asset.is_animated():
            return asset.replace(format="gif", size=size).url
        return asset.replace(format="png", size=size).url
    except Exception:
        return str(asset.url)


def _get_store_quick_stats(bot: commands.Bot, guild_id: int, user_id: int) -> Tuple[int, int, int]:
    """Đọc nhanh (tổng chi tiêu, số đơn, tổng donate) từ DB nếu có; trả (0, 0, 0) nếu không có."""
    spent, orders, donated = 0, 0, 0
    helpers = getattr(bot, "mk_helpers", None) or {}
    get_db = helpers.get("get_db")
    if not get_db:
        return 0, 0, 0
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM vip_spending WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            if row:
                spent = int(row[0] or 0)
                orders = int(row[1] or 0)
    except Exception:
        pass
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM server_fund_donations WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            if row:
                donated = int(row[0] or 0)
    except Exception:
        pass
    return spent, orders, donated


def _fmt_vnd(n: int) -> str:
    return f"{int(n or 0):,}".replace(",", ".") + "đ"


# =============================================================================
# I. EMBED BUILDERS + INTERACTIVE VIEWS
# =============================================================================
def build_server_info_embed(guild: discord.Guild) -> discord.Embed:
    """Tạo Embed thông tin Server toàn diện (Thành viên, Kênh, Emoji, Boost, Bảo mật, Banner)."""
    owner_txt = guild.owner.mention if guild.owner else (f"<@{guild.owner_id}>" if guild.owner_id else "Không rõ")
    members = list(guild.members) if guild.members else []
    total_members = guild.member_count or len(members)
    bots_cnt = sum(1 for m in members if m.bot)
    humans_cnt = max(0, total_members - bots_cnt) if members else total_members

    online_cnt = sum(1 for m in members if not m.bot and m.status == discord.Status.online)
    idle_cnt = sum(1 for m in members if not m.bot and m.status == discord.Status.idle)
    dnd_cnt = sum(1 for m in members if not m.bot and m.status == discord.Status.dnd)
    active_cnt = online_cnt + idle_cnt + dnd_cnt

    anim_emojis = sum(1 for e in guild.emojis if e.animated)
    static_emojis = len(guild.emojis) - anim_emojis
    boosters_cnt = len(guild.premium_subscribers) if getattr(guild, "premium_subscribers", None) else 0

    desc_parts: List[str] = []
    if guild.description:
        desc_parts.append(f"> {guild.description}")
    if getattr(guild, "vanity_url_code", None):
        desc_parts.append(f"🔗 **Link Vanity:** `discord.gg/{guild.vanity_url_code}`")

    embed = discord.Embed(
        title=f"🏠 THÔNG TIN SERVER · {guild.name}",
        description="\n".join(desc_parts) if desc_parts else None,
        color=COLOR_LOWKEY,
        timestamp=datetime.now(VN_TZ),
    )

    if guild.icon:
        embed.set_thumbnail(url=_safe_asset_url(guild.icon, 512))
    if guild.banner:
        embed.set_image(url=_safe_asset_url(guild.banner, 1024))
    elif guild.splash:
        embed.set_image(url=_safe_asset_url(guild.splash, 1024))

    embed.add_field(
        name="📋 Tổng quan",
        value=(
            f"• **ID:** `{guild.id}`\n"
            f"• **Chủ Server:** {owner_txt}\n"
            f"• **Ngôn ngữ:** `{guild.preferred_locale}`\n"
            f"• **Ngày tạo:** {fmt_ts(guild.created_at)}"
        ),
        inline=False,
    )

    mem_lines = [
        f"• **Tổng:** `{total_members:,}`",
        f"• **Người thật:** `{humans_cnt:,}` · **Bot:** `{bots_cnt:,}`",
    ]
    if active_cnt > 0:
        mem_lines.append(f"• 🟢 `{online_cnt}` · 🟡 `{idle_cnt}` · 🔴 `{dnd_cnt}`")
    embed.add_field(name="👥 Thành viên", value="\n".join(mem_lines), inline=True)

    ch_lines = [
        f"• **Danh mục:** `{len(guild.categories)}`",
        f"• **Text:** `{len(guild.text_channels)}` · **Voice:** `{len(guild.voice_channels)}`",
    ]
    extra_ch = []
    if getattr(guild, "forums", None):
        extra_ch.append(f"Forum: `{len(guild.forums)}`")
    if getattr(guild, "stage_channels", None):
        extra_ch.append(f"Stage: `{len(guild.stage_channels)}`")
    if getattr(guild, "threads", None):
        extra_ch.append(f"Thread: `{len(guild.threads)}`")
    if extra_ch:
        ch_lines.append("• " + " · ".join(extra_ch))
    embed.add_field(
        name=f"💬 Kênh ({len(guild.channels)})",
        value="\n".join(ch_lines),
        inline=True,
    )

    embed.add_field(
        name="🚀 Boost & Tài nguyên",
        value=(
            f"• **Boost:** `Level {guild.premium_tier}` (`{guild.premium_subscription_count}` boost · `{boosters_cnt}` người)\n"
            f"• **Role:** `{max(0, len(guild.roles) - 1)}` role\n"
            f"• **Emoji:** `{len(guild.emojis)}/{guild.emoji_limit}` (`{static_emojis}` tĩnh · `{anim_emojis}` động GIF)\n"
            f"• **Sticker:** `{len(guild.stickers)}/{guild.sticker_limit}`"
        ),
        inline=False,
    )

    ver_txt = VERIFICATION_VI.get(guild.verification_level, str(guild.verification_level))
    flt_txt = CONTENT_FILTER_VI.get(guild.explicit_content_filter, str(guild.explicit_content_filter))
    mfa_txt = "Bật (2FA)" if guild.mfa_level == discord.MFALevel.require_2fa else "Tắt"
    sec_lines = [
        f"• **Xác minh:** `{ver_txt}`",
        f"• **Lọc nội dung:** `{flt_txt}` · **2FA Mod:** `{mfa_txt}`",
    ]
    feats = [FEATURE_VI[f] for f in (guild.features or ()) if f in FEATURE_VI]
    if feats:
        sec_lines.append(f"• **Tính năng:** {', '.join(f'`{x}`' for x in feats[:8])}")
    embed.add_field(name="🛡️ Bảo mật & Tính năng", value="\n".join(sec_lines), inline=False)

    embed.set_footer(text=f"Server ID: {guild.id} · Bấm nút bên dưới để xem Icon/Banner, Roles & Emoji")
    return embed


class ServerInfoView(ui.View):
    """Nút tương tác đính kèm bảng .info sv (Icon/Banner, Top Roles, Emoji/Sticker)."""

    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=180)
        self.guild = guild

    @ui.button(label="Icon & Banner", emoji="🖼️", style=discord.ButtonStyle.secondary)
    async def btn_assets(self, interaction: discord.Interaction, button: ui.Button):
        g = self.guild
        links = []
        if g.icon:
            links.append(f"• **Icon:** [Tải gốc (4096px)]({_safe_asset_url(g.icon, 4096)})")
        if g.banner:
            links.append(f"• **Banner:** [Tải gốc (4096px)]({_safe_asset_url(g.banner, 4096)})")
        if g.splash:
            links.append(f"• **Invite Splash:** [Tải gốc (4096px)]({_safe_asset_url(g.splash, 4096)})")
        if g.discovery_splash:
            links.append(f"• **Discovery Splash:** [Tải gốc (4096px)]({_safe_asset_url(g.discovery_splash, 4096)})")
        emb = discord.Embed(
            title=f"🖼️ Ảnh & Tài nguyên · {g.name}",
            description="\n".join(links) if links else "Server chưa cài Icon hoặc Banner.",
            color=COLOR_LOWKEY,
        )
        if g.icon:
            emb.set_thumbnail(url=_safe_asset_url(g.icon, 512))
        if g.banner:
            emb.set_image(url=_safe_asset_url(g.banner, 1024))
        elif g.icon:
            emb.set_image(url=_safe_asset_url(g.icon, 1024))
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Danh sách Roles", emoji="🛡️", style=discord.ButtonStyle.secondary)
    async def btn_roles(self, interaction: discord.Interaction, button: ui.Button):
        roles = [r for r in reversed(self.guild.roles) if not r.is_default()]
        lines = []
        for r in roles[:30]:
            hex_c = str(r.color) if r.color.value else "#99AAB5"
            lines.append(f"{r.mention} · `{len(r.members)}` tv · `{hex_c}`")
        if len(roles) > 30:
            lines.append(f"*...và {len(roles) - 30} role khác.*")
        emb = discord.Embed(
            title=f"🛡️ Danh sách Role ({len(roles)}) · {self.guild.name}",
            description="\n".join(lines) if lines else "Chưa có role nào.",
            color=COLOR_LOWKEY,
        )
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Emoji & GIF", emoji="✨", style=discord.ButtonStyle.secondary)
    async def btn_emojis(self, interaction: discord.Interaction, button: ui.Button):
        g = self.guild
        anim = [e for e in g.emojis if e.animated and e.available]
        stat = [e for e in g.emojis if not e.animated and e.available]
        lines = [
            f"• **Tổng Emoji:** `{len(g.emojis)}/{g.emoji_limit}`",
            f"• **Động (GIF):** `{len(anim)}` · **Tĩnh (PNG):** `{len(stat)}`",
            f"• **Sticker:** `{len(g.stickers)}/{g.sticker_limit}`",
        ]
        if anim:
            lines.append("\n**Mẫu Emoji động:**\n" + " ".join(str(e) for e in anim[:20]))
        if stat:
            lines.append("\n**Mẫu Emoji tĩnh:**\n" + " ".join(str(e) for e in stat[:20]))
        emb = discord.Embed(
            title=f"✨ Kho Emoji · {g.name}",
            description="\n".join(lines)[:4096],
            color=COLOR_LOWKEY,
        )
        await interaction.response.send_message(embed=emb, ephemeral=True)


def build_user_info_embed(
    bot: commands.Bot,
    target: Union[discord.Member, discord.User],
    fetched_user: Optional[discord.User] = None,
    guild: Optional[discord.Guild] = None,
) -> discord.Embed:
    """Tạo Embed thông tin Người dùng Discord (hỗ trợ cả Member trong server lẫn User ngoài server qua ID)."""
    is_member = isinstance(target, discord.Member)
    u_ref = fetched_user or target
    accent = getattr(u_ref, "accent_color", None)
    if is_member and target.color.value:
        emb_color = target.color
    elif accent and accent.value:
        emb_color = accent
    else:
        emb_color = COLOR_LOWKEY

    display_title = target.display_name
    badge_tag = "🤖 BOT" if target.bot else ("🌐 NGOÀI SERVER" if not is_member else "👤 THÀNH VIÊN")
    embed = discord.Embed(
        title=f"{badge_tag} · {display_title}",
        color=emb_color,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_thumbnail(url=_safe_asset_url(target.display_avatar, 512))

    banner_asset = getattr(u_ref, "banner", None)
    if banner_asset:
        embed.set_image(url=_safe_asset_url(banner_asset, 1024))

    # 1. Thông tin tài khoản
    handle = f"@{target.name}" if getattr(target, "discriminator", "0") in ("0", "", None) else str(target)
    global_name = getattr(target, "global_name", None)
    acc_lines = [
        f"• **Mention:** {target.mention}",
        f"• **Username:** `{handle}`",
        f"• **ID:** `{target.id}`",
    ]
    if global_name and global_name != target.name:
        acc_lines.append(f"• **Tên hiển thị:** `{global_name}`")
    if is_member and target.nick:
        acc_lines.append(f"• **Biệt danh Server:** `{target.nick}`")
    if accent and accent.value:
        acc_lines.append(f"• **Màu Profile:** `{accent}`")
    if is_member:
        st_label = STATUS_VI.get(target.status, "⚫ Ngoại tuyến")
        acc_lines.append(f"• **Trạng thái:** {st_label}")
        if target.is_timed_out() and target.timed_out_until:
            acc_lines.append(f"• **Đang Timeout đến:** <t:{int(target.timed_out_until.timestamp())}:R>")
    embed.add_field(name="🪪 Tài khoản Discord", value="\n".join(acc_lines), inline=False)

    # 2. Huy hiệu (Badges)
    badges = extract_badges(u_ref)
    if is_member and guild and target.id == guild.owner_id:
        badges.insert(0, "👑 Chủ Server")
    if is_member and target.premium_since:
        badges.append("🚀 Server Booster")
    if badges:
        embed.add_field(name="🏅 Huy hiệu", value=" · ".join(badges), inline=False)

    # 3. Mốc thời gian
    time_lines = [f"• **Tạo tài khoản:** {fmt_ts(target.created_at)}"]
    if is_member and target.joined_at:
        join_pos_str = ""
        if guild and guild.members:
            try:
                sorted_m = sorted(
                    (m for m in guild.members if m.joined_at),
                    key=lambda m: m.joined_at,
                )
                idx = next((i + 1 for i, m in enumerate(sorted_m) if m.id == target.id), None)
                if idx:
                    join_pos_str = f" · Thứ tự `#{idx}/{len(sorted_m)}`"
            except Exception:
                pass
        time_lines.append(f"• **Vào Server:** {fmt_ts(target.joined_at)}{join_pos_str}")
    if is_member and target.premium_since:
        time_lines.append(f"• **Boost từ:** {fmt_ts(target.premium_since)}")
    embed.add_field(name="📅 Thời gian", value="\n".join(time_lines), inline=False)

    # 4. Vai trò & Quyền (khi là Member trong Server)
    if is_member:
        roles = [r for r in reversed(target.roles) if not r.is_default()]
        if roles:
            role_mentions = []
            char_sum = 0
            for r in roles[:25]:
                token = r.mention
                if char_sum + len(token) + 1 > 950:
                    break
                role_mentions.append(token)
                char_sum += len(token) + 1
            extra_cnt = len(roles) - len(role_mentions)
            role_val = " ".join(role_mentions) + (f" *+{extra_cnt}*" if extra_cnt > 0 else "")
        else:
            role_val = "Không có role"
        embed.add_field(
            name=f"🎭 Vai trò ({len(roles)}) · Cao nhất: {target.top_role.name if roles else 'None'}",
            value=role_val,
            inline=False,
        )

        key_perms = extract_key_perms(target.guild_permissions)
        if key_perms:
            embed.add_field(
                name="🔑 Quyền nổi bật",
                value=" · ".join(f"`{p}`" for p in key_perms[:8]),
                inline=False,
            )

        # Thống kê Store / Donate nhanh (nếu có giao dịch)
        if guild:
            spent, orders, donated = _get_store_quick_stats(bot, guild.id, target.id)
            if spent > 0 or donated > 0:
                st_bits = []
                if spent > 0:
                    st_bits.append(f"Chi tiêu: **`{_fmt_vnd(spent)}`** (`{orders}` đơn)")
                if donated > 0:
                    st_bits.append(f"Donate: **`{_fmt_vnd(donated)}`**")
                embed.add_field(name="💎 Hồ sơ tại Server", value=" · ".join(st_bits), inline=False)

    embed.set_footer(text=f"User ID: {target.id}" + (" · Không ở trong server này" if not is_member else ""))
    return embed


class UserInfoView(ui.View):
    """Nút tương tác đính kèm .info @user / .info <ID> (Avatar, Banner, Quyền)."""

    def __init__(
        self,
        target: Union[discord.Member, discord.User],
        fetched_user: Optional[discord.User] = None,
    ):
        super().__init__(timeout=180)
        self.target = target
        self.fetched_user = fetched_user or target
        if not isinstance(target, discord.Member):
            self.remove_item(self.btn_perms)

    @ui.button(label="Avatar gốc", emoji="🖼️", style=discord.ButtonStyle.secondary)
    async def btn_avatar(self, interaction: discord.Interaction, button: ui.Button):
        t = self.target
        disp_url = _safe_asset_url(t.display_avatar, 4096)
        glob_url = _safe_asset_url(t.avatar, 4096) if getattr(t, "avatar", None) else ""
        lines = [f"• **Avatar hiện tại:** [Tải ảnh gốc 4096px]({disp_url})"]
        if glob_url and glob_url != disp_url:
            lines.append(f"• **Avatar toàn cục (Global):** [Tải ảnh gốc 4096px]({glob_url})")
        emb = discord.Embed(
            title=f"🖼️ Avatar · {t.display_name}",
            description="\n".join(lines),
            color=COLOR_LOWKEY,
        )
        emb.set_image(url=_safe_asset_url(t.display_avatar, 1024))
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Banner", emoji="🎨", style=discord.ButtonStyle.secondary)
    async def btn_banner(self, interaction: discord.Interaction, button: ui.Button):
        u = self.fetched_user
        banner = getattr(u, "banner", None)
        accent = getattr(u, "accent_color", None)
        if not banner:
            color_txt = f"Màu nền profile: `{accent}`" if (accent and accent.value) else "Người dùng này chưa cài đặt Banner."
            return await interaction.response.send_message(f"🎨 {color_txt}", ephemeral=True)
        emb = discord.Embed(
            title=f"🎨 Banner · {u.display_name}",
            description=f"[Tải Banner gốc 4096px]({_safe_asset_url(banner, 4096)})",
            color=accent if (accent and accent.value) else COLOR_LOWKEY,
        )
        emb.set_image(url=_safe_asset_url(banner, 1024))
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Quyền chi tiết", emoji="🛡️", style=discord.ButtonStyle.secondary)
    async def btn_perms(self, interaction: discord.Interaction, button: ui.Button):
        if not isinstance(self.target, discord.Member):
            return await interaction.response.send_message("Người dùng không thuộc server này.", ephemeral=True)
        all_p = extract_all_perms(self.target.guild_permissions)
        emb = discord.Embed(
            title=f"🛡️ Quyền Server · {self.target.display_name} ({len(all_p)})",
            description=", ".join(f"`{p}`" for p in all_p) if all_p else "Không có quyền đặc biệt.",
            color=COLOR_LOWKEY,
        )
        await interaction.response.send_message(embed=emb, ephemeral=True)


def build_role_info_embed(role: discord.Role) -> discord.Embed:
    """Tạo Embed chi tiết Role."""
    guild = role.guild
    hex_color = str(role.color) if role.color.value else "#99AAB5"
    total_roles = max(1, len(guild.roles) - 1)
    rank_from_top = max(1, len(guild.roles) - role.position)
    embed = discord.Embed(
        title=f"🎭 THÔNG TIN ROLE · {role.name}",
        color=role.color if role.color.value else COLOR_LOWKEY,
        timestamp=datetime.now(VN_TZ),
    )
    if getattr(role, "display_icon", None) and isinstance(role.display_icon, discord.Asset):
        embed.set_thumbnail(url=_safe_asset_url(role.display_icon, 512))

    embed.add_field(
        name="📋 Chi tiết",
        value=(
            f"• **Mention:** {role.mention}\n"
            f"• **ID:** `{role.id}`\n"
            f"• **Mã màu:** `{hex_color}`\n"
            f"• **Vị trí:** `#{rank_from_top}/{total_roles}` (pos `{role.position}`)\n"
            f"• **Ngày tạo:** {fmt_ts(role.created_at)}"
        ),
        inline=False,
    )
    embed.add_field(
        name="⚙️ Thuộc tính",
        value=(
            f"• **Thành viên sở hữu:** `{len(role.members)}`\n"
            f"• **Hiển thị riêng (Hoist):** `{'Có' if role.hoist else 'Không'}`\n"
            f"• **Cho phép tag:** `{'Có' if role.mentionable else 'Không'}`\n"
            f"• **Quản lý bởi Bot/Boost:** `{'Có' if role.managed else 'Không'}`"
        ),
        inline=False,
    )

    kperms = extract_key_perms(role.permissions)
    if kperms:
        embed.add_field(name="🔑 Quyền nổi bật", value=" · ".join(f"`{p}`" for p in kperms[:10]), inline=False)

    if role.members:
        sample = [m.mention for m in role.members[:15]]
        more = len(role.members) - len(sample)
        embed.add_field(
            name=f"👥 Thành viên giữ Role ({len(role.members)})",
            value=" ".join(sample) + (f" *+{more} người khác*" if more > 0 else ""),
            inline=False,
        )
    embed.set_footer(text=f"Role ID: {role.id}")
    return embed


def build_channel_info_embed(channel: Any) -> discord.Embed:
    """Tạo Embed chi tiết Kênh / Thread / Voice / Category."""
    ctype = CHANNEL_TYPE_VI.get(getattr(channel, "type", None), str(getattr(channel, "type", "Kênh")))
    embed = discord.Embed(
        title=f"📺 THÔNG TIN KÊNH · #{channel.name}",
        color=COLOR_LOWKEY,
        timestamp=datetime.now(VN_TZ),
    )
    cat_name = channel.category.name if getattr(channel, "category", None) else "Không có"
    lines = [
        f"• **Mention:** {channel.mention}",
        f"• **ID:** `{channel.id}`",
        f"• **Loại:** {ctype}",
        f"• **Danh mục:** `{cat_name}`",
        f"• **Ngày tạo:** {fmt_ts(getattr(channel, 'created_at', None))}",
    ]
    if hasattr(channel, "slowmode_delay"):
        sm = int(channel.slowmode_delay or 0)
        lines.append(f"• **Slowmode:** `{sm}s`" if sm else "• **Slowmode:** `Tắt`")
    if hasattr(channel, "nsfw"):
        lines.append(f"• **NSFW (18+):** `{'Có' if channel.nsfw else 'Không'}`")
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        lines.append(f"• **Bitrate:** `{channel.bitrate // 1000} kbps` · **Giới hạn:** `{channel.user_limit or 'Không giới hạn'}`")
        lines.append(f"• **Đang trong Voice:** `{len(channel.members)}` người")
    if isinstance(channel, discord.CategoryChannel):
        lines.append(f"• **Số kênh con:** `{len(channel.channels)}` kênh")
    embed.add_field(name="📋 Thông số kênh", value="\n".join(lines), inline=False)

    topic = getattr(channel, "topic", None)
    if topic:
        embed.add_field(name="📝 Chủ đề (Topic)", value=str(topic)[:1000], inline=False)
    embed.set_footer(text=f"Channel ID: {channel.id}")
    return embed


def build_invite_info_embed(inv: discord.Invite) -> discord.Embed:
    """Tạo Embed tra cứu thông tin Server bên ngoài từ link Invite Discord."""
    g = inv.guild
    g_name = getattr(g, "name", None) or "Discord Server"
    g_id = getattr(g, "id", None)
    embed = discord.Embed(
        title=f"🌐 TRA CỨU SERVER QUA INVITE · {g_name}",
        description=f"> {g.description}" if getattr(g, "description", None) else None,
        color=COLOR_LOWKEY,
        timestamp=datetime.now(VN_TZ),
    )
    if g and getattr(g, "icon", None):
        embed.set_thumbnail(url=_safe_asset_url(g.icon, 512))
    if g and getattr(g, "banner", None):
        embed.set_image(url=_safe_asset_url(g.banner, 1024))
    elif g and getattr(g, "splash", None):
        embed.set_image(url=_safe_asset_url(g.splash, 1024))

    info_lines = [
        f"• **Mã Invite:** `discord.gg/{inv.code}`",
        f"• **ID Server:** `{g_id or 'Không rõ'}`",
    ]
    if g_id:
        try:
            info_lines.append(f"• **Ngày tạo Server:** {fmt_ts(discord.utils.snowflake_time(g_id))}")
        except Exception:
            pass
    if inv.approximate_member_count is not None:
        online_part = f" · 🟢 `{inv.approximate_presence_count:,}` online" if inv.approximate_presence_count is not None else ""
        info_lines.append(f"• **Thành viên:** `{inv.approximate_member_count:,}`{online_part}")
    if inv.channel:
        info_lines.append(f"• **Kênh đích:** `#{inv.channel.name}` (`{inv.channel.id}`)")
    if inv.inviter:
        info_lines.append(f"• **Người tạo link:** `{inv.inviter}` (`{inv.inviter.id}`)")
    if inv.expires_at:
        info_lines.append(f"• **Hết hạn link:** {fmt_ts(inv.expires_at)}")
    else:
        info_lines.append("• **Hết hạn link:** `Vĩnh viễn`")
    embed.add_field(name="📋 Chi tiết Invite", value="\n".join(info_lines), inline=False)

    if g and getattr(g, "features", None):
        feats = [FEATURE_VI[f] for f in g.features if f in FEATURE_VI]
        if feats:
            embed.add_field(name="✨ Tính năng nổi bật", value=", ".join(f"`{x}`" for x in feats[:10]), inline=False)

    embed.set_footer(text=f"Invite Code: {inv.code}")
    return embed


def build_emoji_info_embed(name: str, eid: int, animated: bool) -> discord.Embed:
    """Tạo Embed tra cứu Custom Emoji (động GIF hoặc tĩnh PNG) kèm link tải gốc."""
    ext = "gif" if animated else "png"
    cdn_url = f"https://cdn.discordapp.com/emojis/{eid}.{ext}?size=512"
    webp_url = f"https://cdn.discordapp.com/emojis/{eid}.webp?size=512&animated=true" if animated else cdn_url
    created_dt = None
    try:
        created_dt = discord.utils.snowflake_time(eid)
    except Exception:
        pass
    tag = f"<{'a' if animated else ''}:{name}:{eid}>"
    embed = discord.Embed(
        title=f"✨ THÔNG TIN EMOJI · :{name}:",
        description=(
            f"• **Hiển thị:** {tag}\n"
            f"• **Mã thô:** `{tag}`\n"
            f"• **ID:** `{eid}`\n"
            f"• **Loại:** `{'Động (GIF)' if animated else 'Tĩnh (PNG)'}`\n"
            f"• **Ngày tạo:** {fmt_ts(created_dt)}\n"
            f"• **Tải gốc:** [{ext.upper()}]({cdn_url})" + (f" · [WebP động]({webp_url})" if animated else "")
        ),
        color=COLOR_LOWKEY,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_image(url=cdn_url)
    return embed


def build_bot_info_embed(bot: commands.Bot) -> discord.Embed:
    """Tạo Embed thông tin & trạng thái Bot."""
    lat_ms = 0
    try:
        if bot.latency is not None:
            lat_ms = max(0, round(bot.latency * 1000))
    except Exception:
        lat_ms = 0
    total_users = sum((g.member_count or 0) for g in bot.guilds)
    exts = sorted(bot.extensions.keys())
    embed = discord.Embed(
        title=f"🤖 THÔNG TIN BOT · {bot.user.display_name if bot.user else 'Bot'}",
        color=COLOR_LOWKEY,
        timestamp=datetime.now(VN_TZ),
    )
    if bot.user and bot.user.display_avatar:
        embed.set_thumbnail(url=_safe_asset_url(bot.user.display_avatar, 512))
    embed.add_field(
        name="📊 Hệ thống",
        value=(
            f"• **Bot ID:** `{bot.user.id if bot.user else 0}`\n"
            f"• **Ping Gateway:** `{lat_ms}ms`\n"
            f"• **Uptime:** `{fmt_uptime(int(time.time() - COG_STARTED_AT))}`\n"
            f"• **Máy chủ:** `{len(bot.guilds)}` server · `{total_users:,}` thành viên\n"
            f"• **Môi trường:** `Python {platform.python_version()}` · `discord.py {discord.__version__}`"
        ),
        inline=False,
    )
    embed.add_field(
        name=f"📦 Modules đang chạy ({len(exts)})",
        value=", ".join(f"`{e.replace('cogs.', '')}`" for e in exts) or "Không có",
        inline=False,
    )
    embed.set_footer(text="Dùng .info sv | .info @user | .info <UserID> | .info @Role | .info #kênh | .info discord.gg/...")
    return embed


def build_info_help_embed() -> discord.Embed:
    return discord.Embed(
        title="🔎 HƯỚNG DẪN TRA CỨU `.info` / `/info`",
        description=(
            "• `.info` — Xem thông tin của chính bạn\n"
            "• `.info sv` (hoặc `.svinfo`, `.serverinfo`) — Xem chi tiết **Server hiện tại**\n"
            "• `.info @user` / `.info <UserID>` — Xem thông tin **Người dùng Discord** (kể cả ID ngoài server!)\n"
            "• `.info @Role` / `.roleinfo <Role>` — Xem chi tiết **Role**\n"
            "• `.info #kênh` / `.channelinfo <#kênh>` — Xem chi tiết **Kênh / Voice / Thread**\n"
            "• `.info discord.gg/<code>` / `.inviteinfo <code>` — Tra cứu **Server ngoài** từ link Invite\n"
            "• `.info <emoji>` — Xem chi tiết & link tải gốc của **Custom Emoji động/tĩnh**\n"
            "• `.info bot` (hoặc `.botinfo`) — Xem trạng thái & thông số của **Bot**"
        ),
        color=COLOR_LOWKEY,
    )


# =============================================================================
# II. HELPER PHÂN GIẢI ĐỐI TƯỢNG THÔNG MINH
# =============================================================================
async def resolve_user_or_member(
    bot: commands.Bot,
    guild: Optional[discord.Guild],
    query: str,
) -> Tuple[Optional[Union[discord.Member, discord.User]], Optional[discord.User]]:
    """Tìm Member trong server hoặc User toàn cầu theo mention / ID / tên."""
    q = (query or "").strip()
    if not q:
        return None, None

    uid: Optional[int] = None
    m_men = USER_MENTION_RE.match(q)
    if m_men:
        uid = int(m_men.group(1))
    elif q.isdigit() and 15 <= len(q) <= 25:
        uid = int(q)

    if uid is not None:
        member = guild.get_member(uid) if guild else None
        if not member and guild:
            try:
                member = await guild.fetch_member(uid)
            except Exception:
                member = None
        fetched_u: Optional[discord.User] = None
        try:
            fetched_u = await bot.fetch_user(uid)
        except Exception:
            fetched_u = bot.get_user(uid)
        if member:
            return member, fetched_u
        if fetched_u:
            return fetched_u, fetched_u
        return None, None

    # Tìm theo tên trong Server (exact -> startswith -> contains)
    if guild and guild.members:
        ql = q.lstrip("@").lower()
        exact = None
        starts = None
        contains = None
        for m in guild.members:
            names = [m.name.lower(), m.display_name.lower()]
            if getattr(m, "global_name", None):
                names.append(m.global_name.lower())
            if any(n == ql for n in names):
                exact = m
                break
            if starts is None and any(n.startswith(ql) for n in names):
                starts = m
            if contains is None and any(ql in n for n in names):
                contains = m
        chosen = exact or starts or contains
        if chosen:
            fetched_u = None
            try:
                fetched_u = await bot.fetch_user(chosen.id)
            except Exception:
                fetched_u = None
            return chosen, fetched_u
    return None, None


def resolve_role_in_guild(guild: Optional[discord.Guild], query: str) -> Optional[discord.Role]:
    if not guild or not query:
        return None
    q = query.strip()
    m = ROLE_MENTION_RE.match(q)
    if m:
        return guild.get_role(int(m.group(1)))
    if q.isdigit() and 15 <= len(q) <= 25:
        return guild.get_role(int(q))
    ql = q.lstrip("@").lower()
    for r in guild.roles:
        if r.name.lower() == ql:
            return r
    for r in guild.roles:
        if ql in r.name.lower():
            return r
    return None


def resolve_channel_in_guild(guild: Optional[discord.Guild], query: str):
    if not guild or not query:
        return None
    q = query.strip()
    m = CHANNEL_MENTION_RE.match(q)
    if m:
        cid = int(m.group(1))
        return guild.get_channel(cid) or guild.get_thread(cid)
    if q.isdigit() and 15 <= len(q) <= 25:
        cid = int(q)
        return guild.get_channel(cid) or guild.get_thread(cid)
    ql = q.lstrip("#").lower()
    for ch in guild.channels:
        if ch.name.lower() == ql:
            return ch
    for ch in guild.channels:
        if ql in ch.name.lower():
            return ch
    return None


def extract_invite_code(raw: str) -> Optional[str]:
    s = (raw or "").strip()
    if not s:
        return None
    m = INVITE_RE.search(s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9-]{2,32}", s):
        return s
    return None


# =============================================================================
# III. COG CHÍNH: PREFIX COMMANDS + SLASH COMMAND GROUP /info
# =============================================================================
class InfoLookupCog(commands.Cog, name="InfoLookup"):
    """Tra cứu thông tin Discord: Server, User (trong & ngoài server), Role, Kênh, Invite, Emoji, Bot."""

    info_slash = app_commands.Group(
        name="info",
        description="Tra cứu thông tin Server, Người dùng Discord, Role, Kênh, Invite, Bot",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ---------------- Lệnh tổng hợp .info ----------------
    @commands.command(name="info", aliases=["tt", "thongtin", "checkinfo"])
    async def cmd_info(self, ctx: commands.Context, *, target: str = ""):
        """.info [sv | @user | UserID | @Role | #kênh | discord.gg/code | bot | emoji]"""
        guild = ctx.guild
        raw = (target or "").strip()
        low = raw.lower()

        # 0. Hướng dẫn
        if low in ("help", "?", "hd", "huongdan"):
            return await ctx.reply(embed=build_info_help_embed(), mention_author=False)

        # 1. Không truyền tham số -> thông tin chính người gọi
        if not raw:
            fetched = None
            try:
                fetched = await self.bot.fetch_user(ctx.author.id)
            except Exception:
                fetched = None
            emb = build_user_info_embed(self.bot, ctx.author, fetched, guild)
            return await ctx.reply(embed=emb, view=UserInfoView(ctx.author, fetched), mention_author=False)

        # 2. Server hiện tại
        if low in ("server", "sv", "guild", "maychu", "máy chủ"):
            if not guild:
                return await ctx.reply("❌ Lệnh này chỉ dùng trong Server.", mention_author=False)
            return await ctx.reply(embed=build_server_info_embed(guild), view=ServerInfoView(guild), mention_author=False)

        # 3. Bot info
        if low in ("bot", "system", "hethong"):
            return await ctx.reply(embed=build_bot_info_embed(self.bot), mention_author=False)

        # 4. Các sub-prefix tường minh: role / channel / invite / user / emoji
        parts = raw.split(None, 1)
        head = parts[0].lower()
        rest = parts[1].strip() if len(parts) > 1 else ""

        if head in ("role", "r", "vaitro") and rest:
            r_obj = resolve_role_in_guild(guild, rest)
            if not r_obj:
                return await ctx.reply(f"❌ Không tìm thấy Role `{rest}`.", mention_author=False)
            return await ctx.reply(embed=build_role_info_embed(r_obj), mention_author=False)

        if head in ("channel", "ch", "kenh", "kênh"):
            ch_obj = resolve_channel_in_guild(guild, rest) if rest else ctx.channel
            if not ch_obj:
                return await ctx.reply(f"❌ Không tìm thấy kênh `{rest}`.", mention_author=False)
            return await ctx.reply(embed=build_channel_info_embed(ch_obj), mention_author=False)

        if head in ("invite", "inv", "link", "checksv") and rest:
            code = extract_invite_code(rest)
            if not code:
                return await ctx.reply("❌ Link hoặc mã Invite không hợp lệ.", mention_author=False)
            return await self._reply_invite(ctx, code)

        if head in ("user", "u", "member", "mem", "nguoidung") and rest:
            return await self._reply_user(ctx, rest)

        if head in ("emoji", "emj") and rest:
            return await self._reply_emoji(ctx, rest)

        # 5. Tự động nhận diện thông minh (Invite URL -> Emoji -> Role -> Channel -> User/ID)
        m_inv = INVITE_RE.search(raw)
        if m_inv:
            return await self._reply_invite(ctx, m_inv.group(1))

        m_emj = CUSTOM_EMOJI_RE.match(raw)
        if m_emj:
            return await self._reply_emoji(ctx, raw)

        if ROLE_MENTION_RE.match(raw):
            r_obj = resolve_role_in_guild(guild, raw)
            if r_obj:
                return await ctx.reply(embed=build_role_info_embed(r_obj), mention_author=False)

        if CHANNEL_MENTION_RE.match(raw):
            ch_obj = resolve_channel_in_guild(guild, raw)
            if ch_obj:
                return await ctx.reply(embed=build_channel_info_embed(ch_obj), mention_author=False)

        # Nếu là ID số: kiểm tra Role / Channel trong server trước, nếu không khớp thì tra User (trong + ngoài server)
        if raw.isdigit() and 15 <= len(raw) <= 25:
            rid_int = int(raw)
            if guild:
                r_hit = guild.get_role(rid_int)
                if r_hit:
                    return await ctx.reply(embed=build_role_info_embed(r_hit), mention_author=False)
                ch_hit = guild.get_channel(rid_int) or guild.get_thread(rid_int)
                if ch_hit:
                    return await ctx.reply(embed=build_channel_info_embed(ch_hit), mention_author=False)
            return await self._reply_user(ctx, raw)

        # Thử tìm User/Member theo mention hoặc tên
        u_obj, fetched = await resolve_user_or_member(self.bot, guild, raw)
        if u_obj:
            emb = build_user_info_embed(self.bot, u_obj, fetched, guild)
            return await ctx.reply(embed=emb, view=UserInfoView(u_obj, fetched), mention_author=False)

        # Fallback tìm Role hoặc Channel theo tên
        r_obj = resolve_role_in_guild(guild, raw)
        if r_obj:
            return await ctx.reply(embed=build_role_info_embed(r_obj), mention_author=False)
        ch_obj = resolve_channel_in_guild(guild, raw)
        if ch_obj:
            return await ctx.reply(embed=build_channel_info_embed(ch_obj), mention_author=False)

        await ctx.reply(
            "❌ Không tìm thấy đối tượng phù hợp. Dùng:\n"
            "`.info sv` · `.info @user` · `.info <UserID>` · `.info @Role` · `.info #kênh` · `.info discord.gg/<code>` · `.info bot`",
            mention_author=False,
        )

    async def _reply_user(self, ctx: commands.Context, query: str):
        u_obj, fetched = await resolve_user_or_member(self.bot, ctx.guild, query)
        if not u_obj:
            return await ctx.reply(f"❌ Không tìm thấy người dùng `{query}` trên Discord.", mention_author=False)
        emb = build_user_info_embed(self.bot, u_obj, fetched, ctx.guild)
        await ctx.reply(embed=emb, view=UserInfoView(u_obj, fetched), mention_author=False)

    async def _reply_invite(self, ctx: commands.Context, code: str):
        try:
            inv = await self.bot.fetch_invite(code, with_counts=True, with_expiration=True)
        except discord.NotFound:
            return await ctx.reply(f"❌ Link mời `discord.gg/{code}` không tồn tại hoặc đã hết hạn.", mention_author=False)
        except Exception as e:
            return await ctx.reply(f"❌ Không thể tra cứu Invite `{code}`: {e}", mention_author=False)
        await ctx.reply(embed=build_invite_info_embed(inv), mention_author=False)

    async def _reply_emoji(self, ctx: commands.Context, raw: str):
        m = CUSTOM_EMOJI_RE.match(raw.strip())
        if not m:
            # Thử phân giải shortcode :name:
            try:
                from bot import parse_discord_emoji
                pe = parse_discord_emoji(raw.strip(), ctx.guild)
                if isinstance(pe, discord.PartialEmoji) and pe.id:
                    return await ctx.reply(
                        embed=build_emoji_info_embed(pe.name, int(pe.id), bool(pe.animated)),
                        mention_author=False,
                    )
            except Exception:
                pass
            return await ctx.reply("❌ Hãy nhập một Custom Emoji hợp lệ (VD: `.info <a:ten:id>`).", mention_author=False)
        is_anim = bool(m.group(1))
        ename = m.group(2)
        eid = int(m.group(3))
        # Tự kiểm tra nếu ID này thực chất là emoji động
        try:
            from bot import parse_discord_emoji
            pe = parse_discord_emoji(raw.strip(), ctx.guild)
            if isinstance(pe, discord.PartialEmoji) and pe.id:
                is_anim = bool(pe.animated)
                ename = pe.name
        except Exception:
            pass
        await ctx.reply(embed=build_emoji_info_embed(ename, eid, is_anim), mention_author=False)

    # ---------------- Các lệnh viết tắt nhanh ----------------
    @commands.command(name="svinfo", aliases=["sv", "server"])
    async def cmd_svinfo(self, ctx: commands.Context):
        """Xem thông tin đầy đủ Server hiện tại (.svinfo / .info sv)."""
        if not ctx.guild:
            return await ctx.reply("❌ Lệnh này chỉ dùng trong Server.", mention_author=False)
        await ctx.reply(embed=build_server_info_embed(ctx.guild), view=ServerInfoView(ctx.guild), mention_author=False)

    @commands.command(name="userinfo", aliases=["ui", "whois", "uinfo"])
    async def cmd_userinfo(self, ctx: commands.Context, *, target: str = ""):
        """Xem thông tin người dùng Discord trong hoặc ngoài Server (.ui [@user | UserID])."""
        if not target.strip():
            return await self._reply_user(ctx, str(ctx.author.id))
        await self._reply_user(ctx, target.strip())

    @commands.command(name="roleinfo", aliases=["ri", "rinfo"])
    async def cmd_roleinfo(self, ctx: commands.Context, *, role_query: str = ""):
        """Xem thông tin chi tiết Role (.roleinfo @Role)."""
        if not ctx.guild or not role_query.strip():
            return await ctx.reply("❌ Cú pháp: `.roleinfo @Role` hoặc `.roleinfo <ID/tên role>`", mention_author=False)
        r_obj = resolve_role_in_guild(ctx.guild, role_query)
        if not r_obj:
            return await ctx.reply(f"❌ Không tìm thấy Role `{role_query}`.", mention_author=False)
        await ctx.reply(embed=build_role_info_embed(r_obj), mention_author=False)

    @commands.command(name="channelinfo", aliases=["ci", "cinfo"])
    async def cmd_channelinfo(self, ctx: commands.Context, *, channel_query: str = ""):
        """Xem thông tin chi tiết Kênh (.channelinfo [#kênh])."""
        ch_obj = resolve_channel_in_guild(ctx.guild, channel_query) if channel_query.strip() else ctx.channel
        if not ch_obj:
            return await ctx.reply(f"❌ Không tìm thấy kênh `{channel_query}`.", mention_author=False)
        await ctx.reply(embed=build_channel_info_embed(ch_obj), mention_author=False)

    @commands.command(name="inviteinfo", aliases=["invinfo", "checksv"])
    async def cmd_inviteinfo(self, ctx: commands.Context, *, invite_raw: str = ""):
        """Tra cứu Server ngoài qua link/mã Invite Discord (.inviteinfo discord.gg/xxx)."""
        code = extract_invite_code(invite_raw)
        if not code:
            return await ctx.reply("❌ Cú pháp: `.inviteinfo discord.gg/<code>`", mention_author=False)
        await self._reply_invite(ctx, code)

    @commands.command(name="botinfo", aliases=["bi", "binfo"])
    async def cmd_botinfo(self, ctx: commands.Context):
        """Xem trạng thái và thông tin Bot (.botinfo)."""
        await ctx.reply(embed=build_bot_info_embed(self.bot), mention_author=False)

    # ---------------- Slash Commands /info ----------------
    @info_slash.command(name="server", description="Xem toàn bộ thông tin chi tiết Server hiện tại")
    async def slash_info_server(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message("❌ Chỉ dùng được trong Server.", ephemeral=True)
        await interaction.response.send_message(
            embed=build_server_info_embed(interaction.guild),
            view=ServerInfoView(interaction.guild),
        )

    @info_slash.command(name="user", description="Xem thông tin Thành viên hoặc bất kỳ User ID Discord nào")
    @app_commands.describe(member="Chọn thành viên trong Server", user_id="Hoặc nhập User ID Discord bất kỳ (kể cả ngoài server)")
    async def slash_info_user(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
        user_id: Optional[str] = None,
    ):
        await interaction.response.defer()
        if user_id and user_id.strip():
            u_obj, fetched = await resolve_user_or_member(self.bot, interaction.guild, user_id.strip())
            if not u_obj:
                return await interaction.followup.send(f"❌ Không tìm thấy User `{user_id}` trên Discord.", ephemeral=True)
        else:
            u_obj = member or interaction.user
            fetched = None
            try:
                fetched = await self.bot.fetch_user(u_obj.id)
            except Exception:
                fetched = None
        emb = build_user_info_embed(self.bot, u_obj, fetched, interaction.guild)
        await interaction.followup.send(embed=emb, view=UserInfoView(u_obj, fetched))

    @info_slash.command(name="role", description="Xem thông tin chi tiết của một Role")
    @app_commands.describe(role="Chọn Role cần tra cứu")
    async def slash_info_role(self, interaction: discord.Interaction, role: discord.Role):
        await interaction.response.send_message(embed=build_role_info_embed(role))

    @info_slash.command(name="channel", description="Xem thông tin chi tiết của một Kênh")
    @app_commands.describe(channel="Chọn kênh (để trống = kênh hiện tại)")
    async def slash_info_channel(
        self,
        interaction: discord.Interaction,
        channel: Optional[Union[discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.ForumChannel, discord.CategoryChannel]] = None,
    ):
        target_ch = channel or interaction.channel
        if not target_ch:
            return await interaction.response.send_message("❌ Không xác định được kênh.", ephemeral=True)
        await interaction.response.send_message(embed=build_channel_info_embed(target_ch))

    @info_slash.command(name="invite", description="Tra cứu thông tin một Server Discord bên ngoài qua link Invite")
    @app_commands.describe(invite="Link discord.gg/xxx hoặc mã Invite")
    async def slash_info_invite(self, interaction: discord.Interaction, invite: str):
        code = extract_invite_code(invite)
        if not code:
            return await interaction.response.send_message("❌ Link hoặc mã Invite không hợp lệ.", ephemeral=True)
        await interaction.response.defer()
        try:
            inv = await self.bot.fetch_invite(code, with_counts=True, with_expiration=True)
        except discord.NotFound:
            return await interaction.followup.send(f"❌ Link mời `discord.gg/{code}` không tồn tại hoặc đã hết hạn.", ephemeral=True)
        except Exception as e:
            return await interaction.followup.send(f"❌ Lỗi tra cứu Invite: {e}", ephemeral=True)
        await interaction.followup.send(embed=build_invite_info_embed(inv))

    @info_slash.command(name="bot", description="Xem thông tin và trạng thái hoạt động của Bot")
    async def slash_info_bot(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=build_bot_info_embed(self.bot))


async def setup(bot: commands.Bot):
    await bot.add_cog(InfoLookupCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.info_lookup (.info / /info Server, User, Role, Channel, Invite, Bot)")
