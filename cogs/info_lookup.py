# -*- coding: utf-8 -*-
"""
=============================================================================
COG: TRA CỨU THÔNG TIN DISCORD LOWKEY & BASIC (.info / /info)
- Phong cách tối giản, gọn chữ, ít icon nhưng vẫn đầy đủ thông tin cốt lõi.
- Hỗ trợ: Server (.info sv), User trong & ngoài server (.info @user / <ID>),
  Role (.info @Role), Kênh (.info #kênh), Invite Server ngoài (.info discord.gg/code),
  Custom Emoji (.info <a:ten:id>), Bot (.info bot) + Slash Command /info.
=============================================================================
"""
from __future__ import annotations

import platform
import re
import time
from datetime import datetime, timezone, timedelta
from typing import Any, List, Optional, Tuple, Union

import discord
from discord import app_commands, ui
from discord.ext import commands

VN_TZ = timezone(timedelta(hours=7))
COLOR_LOWKEY = 0x1E1F22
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
    ("staff", "Staff"),
    ("partner", "Partner"),
    ("hypesquad", "HypeSquad"),
    ("bug_hunter", "Bug Hunter"),
    ("bug_hunter_level_2", "Bug Hunter II"),
    ("hypesquad_bravery", "Bravery"),
    ("hypesquad_brilliance", "Brilliance"),
    ("hypesquad_balance", "Balance"),
    ("early_supporter", "Early Supporter"),
    ("early_verified_bot_developer", "Bot Dev"),
    ("discord_certified_moderator", "Mod Alumni"),
    ("active_developer", "Active Dev"),
    ("verified_bot", "Verified Bot"),
    ("spammer", "Spammer"),
]

VERIFICATION_VI = {
    discord.VerificationLevel.none: "Tắt",
    discord.VerificationLevel.low: "Thấp",
    discord.VerificationLevel.medium: "Trung bình",
    discord.VerificationLevel.high: "Cao",
    discord.VerificationLevel.highest: "Rất cao",
}

STATUS_VI = {
    discord.Status.online: "Online",
    discord.Status.idle: "Idle",
    discord.Status.dnd: "DND",
    discord.Status.offline: "Offline",
    discord.Status.invisible: "Offline",
}

FEATURE_VI = {
    "COMMUNITY": "Community",
    "VANITY_URL": "Vanity",
    "BANNER": "Banner",
    "ANIMATED_ICON": "Icon động",
    "ANIMATED_BANNER": "Banner động",
    "DISCOVERABLE": "Discoverable",
    "VERIFIED": "Verified",
    "PARTNERED": "Partner",
    "ROLE_ICONS": "Role Icons",
    "AUTO_MODERATION": "AutoMod",
}

KEY_PERM_VI = [
    ("administrator", "Admin"),
    ("manage_guild", "Manage Server"),
    ("manage_roles", "Manage Roles"),
    ("manage_channels", "Manage Channels"),
    ("manage_messages", "Manage Msgs"),
    ("ban_members", "Ban"),
    ("kick_members", "Kick"),
    ("moderate_members", "Timeout"),
    ("mention_everyone", "@everyone"),
    ("manage_webhooks", "Webhooks"),
    ("view_audit_log", "Audit Log"),
]

CHANNEL_TYPE_VI = {
    discord.ChannelType.text: "Text",
    discord.ChannelType.voice: "Voice",
    discord.ChannelType.category: "Category",
    discord.ChannelType.news: "News",
    discord.ChannelType.stage_voice: "Stage",
    discord.ChannelType.forum: "Forum",
    discord.ChannelType.public_thread: "Thread",
    discord.ChannelType.private_thread: "Private Thread",
    discord.ChannelType.news_thread: "News Thread",
}


def fmt_ts(dt: Optional[datetime]) -> str:
    if not dt:
        return "—"
    unix = int(dt.timestamp())
    return f"<t:{unix}:d> (<t:{unix}:R>)"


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
        return ["Admin"]
    return [label for attr, label in KEY_PERM_VI if getattr(perms, attr, False)]


def extract_all_perms(perms: discord.Permissions) -> List[str]:
    return [name.replace("_", " ").title() for name, val in perms if val]


def _safe_asset_url(asset: Optional[discord.Asset], size: int = 1024) -> str:
    if not asset:
        return ""
    try:
        fmt = "gif" if asset.is_animated() else "png"
        return asset.replace(format=fmt, size=size).url
    except Exception:
        return str(asset.url)


def _get_store_quick_stats(bot: commands.Bot, guild_id: int, user_id: int) -> Tuple[int, int, int]:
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
# I. EMBED BUILDERS LOWKEY & INTERACTIVE VIEWS
# =============================================================================
def build_server_info_embed(guild: discord.Guild) -> discord.Embed:
    """Embed thông tin Server kiểu Lowkey Basic: gọn, ít chữ, đủ toàn bộ dữ liệu."""
    owner_txt = guild.owner.mention if guild.owner else (f"<@{guild.owner_id}>" if guild.owner_id else "—")
    members = list(guild.members) if guild.members else []
    total_m = guild.member_count or len(members)
    bots_cnt = sum(1 for m in members if m.bot)
    humans_cnt = max(0, total_m - bots_cnt) if members else total_m
    active_cnt = sum(
        1 for m in members
        if not m.bot and m.status in (discord.Status.online, discord.Status.idle, discord.Status.dnd)
    )

    anim_e = sum(1 for e in guild.emojis if e.animated)
    stat_e = len(guild.emojis) - anim_e
    boosters = len(guild.premium_subscribers) if getattr(guild, "premium_subscribers", None) else 0
    role_cnt = max(0, len(guild.roles) - 1)

    lines: List[str] = []
    if guild.description:
        lines.append(f"> {guild.description[:180]}")

    vanity = f" · `discord.gg/{guild.vanity_url_code}`" if getattr(guild, "vanity_url_code", None) else ""
    lines.append(f"Owner {owner_txt} · ID `{guild.id}`{vanity}")
    lines.append(f"Tạo {fmt_ts(guild.created_at)} · `{guild.preferred_locale}`")

    onl_txt = f" · `{active_cnt:,}` online" if active_cnt > 0 else ""
    lines.append(f"Thành viên **`{total_m:,}`** (`{humans_cnt:,}` người · `{bots_cnt:,}` bot{onl_txt})")

    ch_bits = [f"`{len(guild.text_channels)}` text", f"`{len(guild.voice_channels)}` voice", f"`{len(guild.categories)}` mục"]
    if getattr(guild, "forums", None):
        ch_bits.append(f"`{len(guild.forums)}` forum")
    if getattr(guild, "stage_channels", None):
        ch_bits.append(f"`{len(guild.stage_channels)}` stage")
    if getattr(guild, "threads", None):
        ch_bits.append(f"`{len(guild.threads)}` thread")
    lines.append(f"Kênh **`{len(guild.channels)}`** (" + " · ".join(ch_bits) + ")")

    lines.append(
        f"Boost **`Lv.{guild.premium_tier}`** (`{guild.premium_subscription_count}` · `{boosters}` người) · Role **`{role_cnt}`**"
    )
    lines.append(
        f"Emoji **`{len(guild.emojis)}/{guild.emoji_limit}`** (`{stat_e}` tĩnh · `{anim_e}` động) · Sticker `{len(guild.stickers)}/{guild.sticker_limit}`"
    )

    ver_txt = VERIFICATION_VI.get(guild.verification_level, str(guild.verification_level))
    mfa_txt = "2FA" if guild.mfa_level == discord.MFALevel.require_2fa else "No 2FA"
    feats = [FEATURE_VI[f] for f in (guild.features or ()) if f in FEATURE_VI]
    feat_tail = (" · " + ", ".join(feats[:5])) if feats else ""
    lines.append(f"Bảo mật `{ver_txt}` · `{mfa_txt}`{feat_tail}")

    embed = discord.Embed(
        title=guild.name,
        description="\n".join(lines),
        color=COLOR_LOWKEY,
    )
    if guild.icon:
        embed.set_thumbnail(url=_safe_asset_url(guild.icon, 512))
    if guild.banner:
        embed.set_image(url=_safe_asset_url(guild.banner, 1024))
    elif guild.splash:
        embed.set_image(url=_safe_asset_url(guild.splash, 1024))
    return embed


class ServerInfoView(ui.View):
    """Nút phụ gọn Lowkey cho .info sv."""

    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=180)
        self.guild = guild

    @ui.button(label="Icon / Banner", style=discord.ButtonStyle.secondary)
    async def btn_assets(self, interaction: discord.Interaction, button: ui.Button):
        g = self.guild
        links = []
        if g.icon:
            links.append(f"[Icon]({_safe_asset_url(g.icon, 4096)})")
        if g.banner:
            links.append(f"[Banner]({_safe_asset_url(g.banner, 4096)})")
        if g.splash:
            links.append(f"[Splash]({_safe_asset_url(g.splash, 4096)})")
        if g.discovery_splash:
            links.append(f"[Discovery]({_safe_asset_url(g.discovery_splash, 4096)})")
        emb = discord.Embed(
            title=g.name,
            description=" · ".join(links) if links else "Chưa cài Icon hoặc Banner.",
            color=COLOR_LOWKEY,
        )
        if g.icon:
            emb.set_thumbnail(url=_safe_asset_url(g.icon, 512))
        if g.banner:
            emb.set_image(url=_safe_asset_url(g.banner, 1024))
        elif g.icon:
            emb.set_image(url=_safe_asset_url(g.icon, 1024))
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Roles", style=discord.ButtonStyle.secondary)
    async def btn_roles(self, interaction: discord.Interaction, button: ui.Button):
        roles = [r for r in reversed(self.guild.roles) if not r.is_default()]
        lines = [f"{r.mention} · `{len(r.members)}`" for r in roles[:30]]
        if len(roles) > 30:
            lines.append(f"+{len(roles) - 30} role khác")
        emb = discord.Embed(
            title=f"Roles ({len(roles)})",
            description="\n".join(lines) if lines else "Không có role.",
            color=COLOR_LOWKEY,
        )
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Emoji", style=discord.ButtonStyle.secondary)
    async def btn_emojis(self, interaction: discord.Interaction, button: ui.Button):
        g = self.guild
        anim = [e for e in g.emojis if e.animated and e.available]
        stat = [e for e in g.emojis if not e.animated and e.available]
        lines = [f"`{len(g.emojis)}/{g.emoji_limit}` (`{len(stat)}` tĩnh · `{len(anim)}` động) · Sticker `{len(g.stickers)}/{g.sticker_limit}`"]
        if anim:
            lines.append(" ".join(str(e) for e in anim[:20]))
        if stat:
            lines.append(" ".join(str(e) for e in stat[:20]))
        emb = discord.Embed(
            title=f"Emoji · {g.name}",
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
    """Embed thông tin User kiểu Lowkey Basic (hỗ trợ cả Member trong server & ID ngoài server)."""
    is_member = isinstance(target, discord.Member)
    u_ref = fetched_user or target
    accent = getattr(u_ref, "accent_color", None)
    if is_member and target.color.value:
        emb_color = target.color
    elif accent and accent.value:
        emb_color = accent
    else:
        emb_color = COLOR_LOWKEY

    suffix = " · Bot" if target.bot else (" · Ngoài server" if not is_member else "")
    handle = f"@{target.name}" if getattr(target, "discriminator", "0") in ("0", "", None) else str(target)

    lines: List[str] = [f"{target.mention} · `{handle}` · `{target.id}`"]

    meta_bits: List[str] = []
    if is_member:
        meta_bits.append(f"`{STATUS_VI.get(target.status, 'Offline')}`")
        if target.nick:
            meta_bits.append(f"Nick `{target.nick}`")
    elif getattr(target, "global_name", None) and target.global_name != target.name:
        meta_bits.append(f"`{target.global_name}`")
    if accent and accent.value:
        meta_bits.append(f"`{accent}`")
    if meta_bits:
        lines.append(" · ".join(meta_bits))

    badges = extract_badges(u_ref)
    if is_member and guild and target.id == guild.owner_id:
        badges.insert(0, "Owner")
    if is_member and target.premium_since:
        badges.append("Booster")
    if badges:
        lines.append("Huy hiệu " + " · ".join(f"`{b}`" for b in badges))

    lines.append(f"Tạo {fmt_ts(target.created_at)}")
    if is_member and target.joined_at:
        pos_txt = ""
        if guild and guild.members:
            try:
                sorted_m = sorted((m for m in guild.members if m.joined_at), key=lambda m: m.joined_at)
                idx = next((i + 1 for i, m in enumerate(sorted_m) if m.id == target.id), None)
                if idx:
                    pos_txt = f" · `#{idx}/{len(sorted_m)}`"
            except Exception:
                pass
        lines.append(f"Vào {fmt_ts(target.joined_at)}{pos_txt}")

    extra_time: List[str] = []
    if is_member and target.premium_since:
        extra_time.append(f"Boost <t:{int(target.premium_since.timestamp())}:R>")
    if is_member and target.is_timed_out() and target.timed_out_until:
        extra_time.append(f"Timeout hết <t:{int(target.timed_out_until.timestamp())}:R>")
    if extra_time:
        lines.append(" · ".join(extra_time))

    if is_member:
        roles = [r for r in reversed(target.roles) if not r.is_default()]
        if roles:
            shown, used = [], 0
            for r in roles[:20]:
                tok = r.mention
                if used + len(tok) + 1 > 650:
                    break
                shown.append(tok)
                used += len(tok) + 1
            more = len(roles) - len(shown)
            role_txt = " ".join(shown) + (f" `+{more}`" if more > 0 else "")
            lines.append(f"Role (`{len(roles)}`) {role_txt}")

        kperms = extract_key_perms(target.guild_permissions)
        if kperms:
            lines.append("Quyền " + " · ".join(f"`{p}`" for p in kperms[:6]))

        if guild:
            spent, orders, donated = _get_store_quick_stats(bot, guild.id, target.id)
            st_bits = []
            if spent > 0:
                st_bits.append(f"Chi tiêu `{_fmt_vnd(spent)}` (`{orders}` đơn)")
            if donated > 0:
                st_bits.append(f"Donate `{_fmt_vnd(donated)}`")
            if st_bits:
                lines.append(" · ".join(st_bits))

    embed = discord.Embed(
        title=f"{target.display_name}{suffix}",
        description="\n".join(lines)[:4096],
        color=emb_color,
    )
    embed.set_thumbnail(url=_safe_asset_url(target.display_avatar, 512))
    banner_asset = getattr(u_ref, "banner", None)
    if banner_asset:
        embed.set_image(url=_safe_asset_url(banner_asset, 1024))
    return embed


class UserInfoView(ui.View):
    """Nút phụ gọn Lowkey cho .info @user / <ID>."""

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

    @ui.button(label="Avatar", style=discord.ButtonStyle.secondary)
    async def btn_avatar(self, interaction: discord.Interaction, button: ui.Button):
        t = self.target
        disp_url = _safe_asset_url(t.display_avatar, 4096)
        glob_url = _safe_asset_url(t.avatar, 4096) if getattr(t, "avatar", None) else ""
        links = [f"[Avatar]({disp_url})"]
        if glob_url and glob_url != disp_url:
            links.append(f"[Global]({glob_url})")
        emb = discord.Embed(title=t.display_name, description=" · ".join(links), color=COLOR_LOWKEY)
        emb.set_image(url=_safe_asset_url(t.display_avatar, 1024))
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Banner", style=discord.ButtonStyle.secondary)
    async def btn_banner(self, interaction: discord.Interaction, button: ui.Button):
        u = self.fetched_user
        banner = getattr(u, "banner", None)
        accent = getattr(u, "accent_color", None)
        if not banner:
            txt = f"Không có Banner · Màu `{accent}`" if (accent and accent.value) else "Chưa cài Banner."
            return await interaction.response.send_message(txt, ephemeral=True)
        emb = discord.Embed(
            title=u.display_name,
            description=f"[Tải Banner]({_safe_asset_url(banner, 4096)})",
            color=accent if (accent and accent.value) else COLOR_LOWKEY,
        )
        emb.set_image(url=_safe_asset_url(banner, 1024))
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(label="Quyền", style=discord.ButtonStyle.secondary)
    async def btn_perms(self, interaction: discord.Interaction, button: ui.Button):
        if not isinstance(self.target, discord.Member):
            return await interaction.response.send_message("Không thuộc server này.", ephemeral=True)
        all_p = extract_all_perms(self.target.guild_permissions)
        emb = discord.Embed(
            title=f"Quyền ({len(all_p)}) · {self.target.display_name}",
            description=", ".join(f"`{p}`" for p in all_p) if all_p else "Không có.",
            color=COLOR_LOWKEY,
        )
        await interaction.response.send_message(embed=emb, ephemeral=True)


def build_role_info_embed(role: discord.Role) -> discord.Embed:
    guild = role.guild
    hex_c = str(role.color) if role.color.value else "#99AAB5"
    total_r = max(1, len(guild.roles) - 1)
    rank = max(1, len(guild.roles) - role.position)

    lines = [
        f"{role.mention} · `{role.id}` · `{hex_c}`",
        f"Vị trí `#{rank}/{total_r}` · Thành viên **`{len(role.members)}`** · Tạo {fmt_ts(role.created_at)}",
        f"Hoist `{'Có' if role.hoist else 'Không'}` · Tag `{'Có' if role.mentionable else 'Không'}` · Bot/Boost `{'Có' if role.managed else 'Không'}`",
    ]
    kperms = extract_key_perms(role.permissions)
    if kperms:
        lines.append("Quyền " + " · ".join(f"`{p}`" for p in kperms[:8]))
    if role.members:
        sample = [m.mention for m in role.members[:15]]
        more = len(role.members) - len(sample)
        lines.append("Thành viên " + " ".join(sample) + (f" `+{more}`" if more > 0 else ""))

    embed = discord.Embed(
        title=role.name,
        description="\n".join(lines)[:4096],
        color=role.color if role.color.value else COLOR_LOWKEY,
    )
    if getattr(role, "display_icon", None) and isinstance(role.display_icon, discord.Asset):
        embed.set_thumbnail(url=_safe_asset_url(role.display_icon, 512))
    return embed


def build_channel_info_embed(channel: Any) -> discord.Embed:
    ctype = CHANNEL_TYPE_VI.get(getattr(channel, "type", None), str(getattr(channel, "type", "Channel")))
    cat_name = channel.category.name if getattr(channel, "category", None) else "—"
    lines = [
        f"{channel.mention} · `{channel.id}` · `{ctype}`",
        f"Mục `{cat_name}` · Tạo {fmt_ts(getattr(channel, 'created_at', None))}",
    ]
    flags: List[str] = []
    if hasattr(channel, "slowmode_delay"):
        sm = int(channel.slowmode_delay or 0)
        flags.append(f"Slowmode `{sm}s`" if sm else "Slowmode `Tắt`")
    if hasattr(channel, "nsfw") and channel.nsfw:
        flags.append("`NSFW`")
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        flags.append(f"`{channel.bitrate // 1000}kbps` · `{len(channel.members)}/{channel.user_limit or '∞'}`")
    if isinstance(channel, discord.CategoryChannel):
        flags.append(f"`{len(channel.channels)}` kênh con")
    if flags:
        lines.append(" · ".join(flags))
    topic = getattr(channel, "topic", None)
    if topic:
        lines.append(f"> {str(topic)[:400]}")

    return discord.Embed(
        title=f"#{channel.name}",
        description="\n".join(lines)[:4096],
        color=COLOR_LOWKEY,
    )


def build_invite_info_embed(inv: discord.Invite) -> discord.Embed:
    g = inv.guild
    g_name = getattr(g, "name", None) or "Discord Server"
    g_id = getattr(g, "id", None)
    lines: List[str] = []
    if getattr(g, "description", None):
        lines.append(f"> {g.description[:180]}")
    lines.append(f"`discord.gg/{inv.code}` · ID `{g_id or '—'}`")
    if g_id:
        try:
            lines.append(f"Tạo {fmt_ts(discord.utils.snowflake_time(g_id))}")
        except Exception:
            pass
    if inv.approximate_member_count is not None:
        onl = f" · `{inv.approximate_presence_count:,}` online" if inv.approximate_presence_count is not None else ""
        lines.append(f"Thành viên **`{inv.approximate_member_count:,}`**{onl}")
    meta: List[str] = []
    if inv.channel:
        meta.append(f"Kênh `#{inv.channel.name}`")
    if inv.inviter:
        meta.append(f"Bởi `{inv.inviter}`")
    meta.append(f"Hạn {fmt_ts(inv.expires_at)}" if inv.expires_at else "Hạn `Vĩnh viễn`")
    lines.append(" · ".join(meta))
    if g and getattr(g, "features", None):
        feats = [FEATURE_VI[f] for f in g.features if f in FEATURE_VI]
        if feats:
            lines.append("Tính năng " + " · ".join(f"`{x}`" for x in feats[:6]))

    embed = discord.Embed(title=g_name, description="\n".join(lines)[:4096], color=COLOR_LOWKEY)
    if g and getattr(g, "icon", None):
        embed.set_thumbnail(url=_safe_asset_url(g.icon, 512))
    if g and getattr(g, "banner", None):
        embed.set_image(url=_safe_asset_url(g.banner, 1024))
    elif g and getattr(g, "splash", None):
        embed.set_image(url=_safe_asset_url(g.splash, 1024))
    return embed


def build_emoji_info_embed(name: str, eid: int, animated: bool) -> discord.Embed:
    ext = "gif" if animated else "png"
    cdn_url = f"https://cdn.discordapp.com/emojis/{eid}.{ext}?size=512"
    webp_url = f"https://cdn.discordapp.com/emojis/{eid}.webp?size=512&animated=true" if animated else cdn_url
    created_dt = None
    try:
        created_dt = discord.utils.snowflake_time(eid)
    except Exception:
        pass
    tag = f"<{'a' if animated else ''}:{name}:{eid}>"
    dl = f"[{ext.upper()}]({cdn_url})" + (f" · [WebP]({webp_url})" if animated else "")
    embed = discord.Embed(
        title=f":{name}:",
        description=(
            f"{tag} · `{tag}`\n"
            f"ID `{eid}` · `{'GIF' if animated else 'PNG'}` · Tạo {fmt_ts(created_dt)}\n"
            f"Tải: {dl}"
        ),
        color=COLOR_LOWKEY,
    )
    embed.set_image(url=cdn_url)
    return embed


def build_bot_info_embed(bot: commands.Bot) -> discord.Embed:
    lat_ms = 0
    try:
        if bot.latency is not None:
            lat_ms = max(0, round(bot.latency * 1000))
    except Exception:
        lat_ms = 0
    total_users = sum((g.member_count or 0) for g in bot.guilds)
    exts = sorted(bot.extensions.keys())
    embed = discord.Embed(
        title=bot.user.display_name if bot.user else "Bot",
        description=(
            f"ID `{bot.user.id if bot.user else 0}` · Ping `{lat_ms}ms` · Uptime `{fmt_uptime(int(time.time() - COG_STARTED_AT))}`\n"
            f"`{len(bot.guilds)}` server · `{total_users:,}` thành viên · `Py {platform.python_version()}` · `d.py {discord.__version__}`\n"
            f"Cogs (`{len(exts)}`): " + ", ".join(f"`{e.replace('cogs.', '')}`" for e in exts)
        ),
        color=COLOR_LOWKEY,
    )
    if bot.user and bot.user.display_avatar:
        embed.set_thumbnail(url=_safe_asset_url(bot.user.display_avatar, 512))
    return embed


def build_info_help_embed() -> discord.Embed:
    return discord.Embed(
        title="Tra cứu .info",
        description=(
            "`.info` — Bản thân\n"
            "`.info sv` — Server hiện tại (`.svinfo`, `.serverinfo`)\n"
            "`.info @user` / `<ID>` — User trong hoặc ngoài server (`.ui`)\n"
            "`.info @Role` — Role (`.ri`)\n"
            "`.info #kênh` — Kênh (`.ci`)\n"
            "`.info discord.gg/<code>` — Server ngoài qua Invite (`.checksv`)\n"
            "`.info <emoji>` — Custom Emoji & link tải gốc\n"
            "`.info bot` — Trạng thái Bot (`.bi`)"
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

    if guild and guild.members:
        ql = q.lstrip("@").lower()
        exact, starts, contains = None, None, None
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
    """Tra cứu thông tin Discord lowkey: Server, User, Role, Kênh, Invite, Emoji, Bot."""

    info_slash = app_commands.Group(
        name="info",
        description="Tra cứu thông tin Server, User, Role, Kênh, Invite, Bot",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="info", aliases=["tt", "thongtin", "checkinfo"])
    async def cmd_info(self, ctx: commands.Context, *, target: str = ""):
        """.info [sv | @user | UserID | @Role | #kênh | discord.gg/code | bot | emoji]"""
        guild = ctx.guild
        raw = (target or "").strip()
        low = raw.lower()

        if low in ("help", "?", "hd", "huongdan"):
            return await ctx.reply(embed=build_info_help_embed(), mention_author=False)

        if not raw:
            fetched = None
            try:
                fetched = await self.bot.fetch_user(ctx.author.id)
            except Exception:
                fetched = None
            emb = build_user_info_embed(self.bot, ctx.author, fetched, guild)
            return await ctx.reply(embed=emb, view=UserInfoView(ctx.author, fetched), mention_author=False)

        if low in ("server", "sv", "guild", "maychu", "máy chủ"):
            if not guild:
                return await ctx.reply("Chỉ dùng trong Server.", mention_author=False)
            return await ctx.reply(embed=build_server_info_embed(guild), view=ServerInfoView(guild), mention_author=False)

        if low in ("bot", "system", "hethong"):
            return await ctx.reply(embed=build_bot_info_embed(self.bot), mention_author=False)

        parts = raw.split(None, 1)
        head = parts[0].lower()
        rest = parts[1].strip() if len(parts) > 1 else ""

        if head in ("role", "r", "vaitro") and rest:
            r_obj = resolve_role_in_guild(guild, rest)
            if not r_obj:
                return await ctx.reply(f"Không tìm thấy Role `{rest}`.", mention_author=False)
            return await ctx.reply(embed=build_role_info_embed(r_obj), mention_author=False)

        if head in ("channel", "ch", "kenh", "kênh"):
            ch_obj = resolve_channel_in_guild(guild, rest) if rest else ctx.channel
            if not ch_obj:
                return await ctx.reply(f"Không tìm thấy kênh `{rest}`.", mention_author=False)
            return await ctx.reply(embed=build_channel_info_embed(ch_obj), mention_author=False)

        if head in ("invite", "inv", "link", "checksv") and rest:
            code = extract_invite_code(rest)
            if not code:
                return await ctx.reply("Invite không hợp lệ.", mention_author=False)
            return await self._reply_invite(ctx, code)

        if head in ("user", "u", "member", "mem", "nguoidung") and rest:
            return await self._reply_user(ctx, rest)

        if head in ("emoji", "emj") and rest:
            return await self._reply_emoji(ctx, rest)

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

        u_obj, fetched = await resolve_user_or_member(self.bot, guild, raw)
        if u_obj:
            emb = build_user_info_embed(self.bot, u_obj, fetched, guild)
            return await ctx.reply(embed=emb, view=UserInfoView(u_obj, fetched), mention_author=False)

        r_obj = resolve_role_in_guild(guild, raw)
        if r_obj:
            return await ctx.reply(embed=build_role_info_embed(r_obj), mention_author=False)
        ch_obj = resolve_channel_in_guild(guild, raw)
        if ch_obj:
            return await ctx.reply(embed=build_channel_info_embed(ch_obj), mention_author=False)

        await ctx.reply(
            "Không tìm thấy. Dùng `.info sv` · `.info @user` · `.info <ID>` · `.info @Role` · `.info #kênh` · `.info discord.gg/<code>`",
            mention_author=False,
        )

    async def _reply_user(self, ctx: commands.Context, query: str):
        u_obj, fetched = await resolve_user_or_member(self.bot, ctx.guild, query)
        if not u_obj:
            return await ctx.reply(f"Không tìm thấy user `{query}`.", mention_author=False)
        emb = build_user_info_embed(self.bot, u_obj, fetched, ctx.guild)
        await ctx.reply(embed=emb, view=UserInfoView(u_obj, fetched), mention_author=False)

    async def _reply_invite(self, ctx: commands.Context, code: str):
        try:
            inv = await self.bot.fetch_invite(code, with_counts=True, with_expiration=True)
        except discord.NotFound:
            return await ctx.reply(f"Invite `discord.gg/{code}` không tồn tại hoặc đã hết hạn.", mention_author=False)
        except Exception as e:
            return await ctx.reply(f"Lỗi tra cứu Invite `{code}`: {e}", mention_author=False)
        await ctx.reply(embed=build_invite_info_embed(inv), mention_author=False)

    async def _reply_emoji(self, ctx: commands.Context, raw: str):
        m = CUSTOM_EMOJI_RE.match(raw.strip())
        if not m:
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
            return await ctx.reply("Nhập Custom Emoji hợp lệ (VD: `.info <a:ten:id>`).", mention_author=False)
        is_anim = bool(m.group(1))
        ename = m.group(2)
        eid = int(m.group(3))
        try:
            from bot import parse_discord_emoji
            pe = parse_discord_emoji(raw.strip(), ctx.guild)
            if isinstance(pe, discord.PartialEmoji) and pe.id:
                is_anim = bool(pe.animated)
                ename = pe.name
        except Exception:
            pass
        await ctx.reply(embed=build_emoji_info_embed(ename, eid, is_anim), mention_author=False)

    @commands.command(name="svinfo", aliases=["sv", "server"])
    async def cmd_svinfo(self, ctx: commands.Context):
        if not ctx.guild:
            return await ctx.reply("Chỉ dùng trong Server.", mention_author=False)
        await ctx.reply(embed=build_server_info_embed(ctx.guild), view=ServerInfoView(ctx.guild), mention_author=False)

    @commands.command(name="userinfo", aliases=["ui", "whois", "uinfo"])
    async def cmd_userinfo(self, ctx: commands.Context, *, target: str = ""):
        if not target.strip():
            return await self._reply_user(ctx, str(ctx.author.id))
        await self._reply_user(ctx, target.strip())

    @commands.command(name="roleinfo", aliases=["ri", "rinfo"])
    async def cmd_roleinfo(self, ctx: commands.Context, *, role_query: str = ""):
        if not ctx.guild or not role_query.strip():
            return await ctx.reply("`.roleinfo @Role`", mention_author=False)
        r_obj = resolve_role_in_guild(ctx.guild, role_query)
        if not r_obj:
            return await ctx.reply(f"Không tìm thấy Role `{role_query}`.", mention_author=False)
        await ctx.reply(embed=build_role_info_embed(r_obj), mention_author=False)

    @commands.command(name="channelinfo", aliases=["ci", "cinfo"])
    async def cmd_channelinfo(self, ctx: commands.Context, *, channel_query: str = ""):
        ch_obj = resolve_channel_in_guild(ctx.guild, channel_query) if channel_query.strip() else ctx.channel
        if not ch_obj:
            return await ctx.reply(f"Không tìm thấy kênh `{channel_query}`.", mention_author=False)
        await ctx.reply(embed=build_channel_info_embed(ch_obj), mention_author=False)

    @commands.command(name="inviteinfo", aliases=["invinfo", "checksv"])
    async def cmd_inviteinfo(self, ctx: commands.Context, *, invite_raw: str = ""):
        code = extract_invite_code(invite_raw)
        if not code:
            return await ctx.reply("`.inviteinfo discord.gg/<code>`", mention_author=False)
        await self._reply_invite(ctx, code)

    @commands.command(name="botinfo", aliases=["bi", "binfo"])
    async def cmd_botinfo(self, ctx: commands.Context):
        await ctx.reply(embed=build_bot_info_embed(self.bot), mention_author=False)

    # ---------------- Slash Commands /info ----------------
    @info_slash.command(name="server", description="Xem thông tin Server hiện tại")
    async def slash_info_server(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message("Chỉ dùng trong Server.", ephemeral=True)
        await interaction.response.send_message(
            embed=build_server_info_embed(interaction.guild),
            view=ServerInfoView(interaction.guild),
        )

    @info_slash.command(name="user", description="Xem thông tin User (trong hoặc ngoài Server)")
    @app_commands.describe(member="Thành viên trong Server", user_id="Hoặc User ID Discord bất kỳ")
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
                return await interaction.followup.send(f"Không tìm thấy User `{user_id}`.", ephemeral=True)
        else:
            u_obj = member or interaction.user
            fetched = None
            try:
                fetched = await self.bot.fetch_user(u_obj.id)
            except Exception:
                fetched = None
        emb = build_user_info_embed(self.bot, u_obj, fetched, interaction.guild)
        await interaction.followup.send(embed=emb, view=UserInfoView(u_obj, fetched))

    @info_slash.command(name="role", description="Xem thông tin Role")
    @app_commands.describe(role="Role cần tra cứu")
    async def slash_info_role(self, interaction: discord.Interaction, role: discord.Role):
        await interaction.response.send_message(embed=build_role_info_embed(role))

    @info_slash.command(name="channel", description="Xem thông tin Kênh")
    @app_commands.describe(channel="Kênh (trống = kênh hiện tại)")
    async def slash_info_channel(
        self,
        interaction: discord.Interaction,
        channel: Optional[Union[discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.ForumChannel, discord.CategoryChannel]] = None,
    ):
        target_ch = channel or interaction.channel
        if not target_ch:
            return await interaction.response.send_message("Không xác định được kênh.", ephemeral=True)
        await interaction.response.send_message(embed=build_channel_info_embed(target_ch))

    @info_slash.command(name="invite", description="Tra cứu Server ngoài qua link Invite")
    @app_commands.describe(invite="Link discord.gg/xxx hoặc mã Invite")
    async def slash_info_invite(self, interaction: discord.Interaction, invite: str):
        code = extract_invite_code(invite)
        if not code:
            return await interaction.response.send_message("Invite không hợp lệ.", ephemeral=True)
        await interaction.response.defer()
        try:
            inv = await self.bot.fetch_invite(code, with_counts=True, with_expiration=True)
        except discord.NotFound:
            return await interaction.followup.send(f"Invite `discord.gg/{code}` không tồn tại hoặc đã hết hạn.", ephemeral=True)
        except Exception as e:
            return await interaction.followup.send(f"Lỗi tra cứu Invite: {e}", ephemeral=True)
        await interaction.followup.send(embed=build_invite_info_embed(inv))

    @info_slash.command(name="bot", description="Xem trạng thái Bot")
    async def slash_info_bot(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=build_bot_info_embed(self.bot))


async def setup(bot: commands.Bot):
    await bot.add_cog(InfoLookupCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.info_lookup (Lowkey .info / /info)")
