# -*- coding: utf-8 -*-
"""
=============================================================================
COG: HỆ THỐNG CHỐNG SPAM / ANTI-RAID / BẪY BOT MRBEAST (HONEYPOT + MULTI-CHANNEL)
- Kênh bẫy chống Raid/Spam (Honeypot Trap Channel):
  + Lệnh /setup-antiraid, /create-trap-channel, .setup_antiraid, .setup_baybot
  + Tạo kênh bẫy đặt ở đầu server + ghim cảnh báo đỏ rõ ràng.
  + Ai (trừ Owner & Whitelist) nhắn vào kênh bẫy -> Xóa sạch tin nhắn gần đây
    trên TOÀN SERVER (5-10 phút) + xử phạt (Ban xóa 1 ngày / Kick / Timeout 24h).
- Bộ lọc Anti-Spam & Chống Raid MrBeast Đa Kênh:
  + Bắt các mẫu MrBeast tặng tiền/casino/crypto/Steam/Nitro giả (text + link + ảnh).
  + Bắt tài khoản xả tin/ảnh trùng lặp sang >= 3 kênh trong 10 giây.
  + Bắt Mass Mention (>= 5 tag hoặc @everyone/@here trái phép).
  + Tự động bật Slowmode / Raid Mode khi nhiều tài khoản raid cùng lúc.
- Miễn trừ Owner cố định:
  + Bot Owner (944428607642664972), OWNER_ID trong .env, Co-Owner & Chủ Server.
=============================================================================
"""

import os
import re
import json
import time
import hashlib
import asyncio
from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

import discord
from discord import app_commands, ui
from discord.ext import commands

VN_TZ = timezone(timedelta(hours=7))
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
ANTI_RAID_FILE = os.path.join(DATA_DIR, "anti_raid_config.json")

PRIMARY_BOT_OWNER_ID = int(os.getenv("BOT_OWNER_ID", "944428607642664972") or "944428607642664972")
ENV_OWNER_ID = int(os.getenv("OWNER_ID", "0") or "0") if str(os.getenv("OWNER_ID", "")).strip().isdigit() else 0
CO_OWNER_ID = int(os.getenv("CO_OWNER_ID", "1034425910327259136") or "1034425910327259136")

COLOR_DANGER = 0xED4245
COLOR_WARNING = 0xFEE75C
COLOR_SUCCESS = 0x23A559
COLOR_DARK = 0x1E1F22

VALID_ACTIONS = ("ban", "kick", "timeout")

# Các từ khóa/mẫu lừa đảo MrBeast / Casino / Crypto / Fake Nitro / Steam phishing
HIGH_RISK_SCAM_PHRASES = [
    "mrbeast", "mr. beast", "mr beast", "beast casino", "promo code beast",
    "code: beast", "code beast", "claim $2500", "claim $1000", "2500$ bonus",
    "$2500 bonus", "free $2500", "free $1000", "giveaway $", "elon musk giveaway",
    "crypto giveaway", "withdraw instantly", "stake bonus", "roobet promo",
    "free nitro", "nitro free", "claim nitro", "gift nitro", "tặng nitro",
    "nhận nitro miễn phí", "discord-nitro", "discorcl", "dlscord", "disc0rd-gift",
    "steamcommnunity", "steamcommunity-trade", "steam-nitro", "trade-offer",
    "free steam gift", "50$ steam", "$50 steam",
]

SCAM_COMBO_TRIGGERS = [
    "mrbeast", "mr beast", "mr.beast", "casino", "promo code", "bonus",
    "withdraw", "claim your", "deposit", "crypto", "bitcoin", "usdt", "eth",
    "free nitro", "steam gift", "airdrop",
]

SCAM_DOMAIN_PATTERNS = [
    re.compile(r"https?://[^\s]*(?:discorcl|dlscord|disc0rd|discord-?nitro|discord-?gift|nitro-?free|steamcommnunity|steamcommunity-)", re.I),
    re.compile(r"https?://[^\s]*(?:mrbeast|beast-?casino|beast-?drop|beast-?gift|claim-?bonus|free-?crypto)", re.I),
]

DEFAULT_GUILD_ANTIRAID: Dict[str, Any] = {
    "enabled": True,
    "trap_channel_id": "0",
    "log_channel_id": "0",
    "trap_action": "ban",              # "ban" (xóa 1 ngày), "kick", "timeout"
    "scam_action": "timeout",          # "timeout", "kick", "ban"
    "timeout_hours": 24,
    "purge_minutes": 10,
    "detect_mrbeast_scam": True,
    "detect_cross_channel_spam": True,
    "cross_channel_count": 3,
    "cross_channel_window_sec": 10,
    "detect_mass_mention": True,
    "mass_mention_threshold": 5,
    "detect_join_raid": True,
    "join_raid_count": 6,
    "join_raid_window_sec": 15,
    "auto_slowmode_on_raid": True,
    "raid_slowmode_sec": 15,
    "exempt_admins": True,
    "whitelist_user_ids": [],
    "whitelist_role_ids": [],
    "extra_scam_keywords": [],
    "raid_mode_active": False,
    "recent_incidents": [],
}


def _load_all() -> Dict[str, Any]:
    try:
        with open(ANTI_RAID_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"⚠️ [AntiRaid] Lỗi đọc anti_raid_config.json: {e}")
        return {}


def _save_all(data: Dict[str, Any]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = ANTI_RAID_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ANTI_RAID_FILE)


def get_antiraid_config(guild_id: int) -> Dict[str, Any]:
    all_cfg = _load_all()
    raw = all_cfg.get(str(guild_id))
    cfg = json.loads(json.dumps(DEFAULT_GUILD_ANTIRAID))
    if isinstance(raw, dict):
        cfg.update(raw)
    # Đồng bộ baybot_channel_id cũ từ SQLite nếu trap_channel_id chưa được đặt
    if str(cfg.get("trap_channel_id") or "0") in ("", "0"):
        try:
            from bot import get_guild_settings
            s = get_guild_settings(guild_id)
            legacy_id = int(s.get("baybot_channel_id") or 0)
            if legacy_id:
                cfg["trap_channel_id"] = str(legacy_id)
        except Exception:
            pass
    return cfg


def save_antiraid_config(guild_id: int, raw: Dict[str, Any]) -> Dict[str, Any]:
    cur = get_antiraid_config(guild_id)
    clean = dict(cur)
    for bkey in (
        "enabled", "detect_mrbeast_scam", "detect_cross_channel_spam",
        "detect_mass_mention", "detect_join_raid", "auto_slowmode_on_raid",
        "exempt_admins", "raid_mode_active",
    ):
        if bkey in raw:
            clean[bkey] = bool(raw[bkey])

    for idkey in ("trap_channel_id", "log_channel_id"):
        if idkey in raw:
            v = str(raw.get(idkey) or "0").strip()
            clean[idkey] = v if v.isdigit() else "0"

    for akey in ("trap_action", "scam_action"):
        if akey in raw:
            v = str(raw.get(akey) or "").strip().lower()
            if v in VALID_ACTIONS:
                clean[akey] = v

    int_bounds = {
        "timeout_hours": (1, 168, 24),
        "purge_minutes": (1, 60, 10),
        "cross_channel_count": (2, 10, 3),
        "cross_channel_window_sec": (3, 60, 10),
        "mass_mention_threshold": (3, 30, 5),
        "join_raid_count": (3, 30, 6),
        "join_raid_window_sec": (5, 60, 15),
        "raid_slowmode_sec": (5, 120, 15),
    }
    for ikey, (lo, hi, default_v) in int_bounds.items():
        if ikey in raw:
            try:
                clean[ikey] = max(lo, min(hi, int(raw.get(ikey) or default_v)))
            except Exception:
                clean[ikey] = default_v

    for lkey in ("whitelist_user_ids", "whitelist_role_ids"):
        if lkey in raw:
            vals = raw.get(lkey) or []
            if isinstance(vals, str):
                vals = re.split(r"[\s,;]+", vals)
            clean[lkey] = [str(x).strip() for x in vals if str(x).strip().isdigit()][:100]

    if "extra_scam_keywords" in raw:
        vals = raw.get("extra_scam_keywords") or []
        if isinstance(vals, str):
            vals = re.split(r"[\r\n,;]+", vals)
        clean["extra_scam_keywords"] = [str(x).strip().lower()[:80] for x in vals if str(x).strip()][:100]

    if "recent_incidents" in raw and isinstance(raw["recent_incidents"], list):
        clean["recent_incidents"] = raw["recent_incidents"][:40]

    all_cfg = _load_all()
    all_cfg[str(guild_id)] = clean
    _save_all(all_cfg)

    # Đồng bộ ngược trap_channel_id sang store_settings.baybot_channel_id
    try:
        from bot import get_db
        tid = int(clean.get("trap_channel_id") or 0)
        with get_db() as conn:
            conn.execute("INSERT OR IGNORE INTO store_settings (guild_id) VALUES (?)", (guild_id,))
            conn.execute("UPDATE store_settings SET baybot_channel_id = ? WHERE guild_id = ?", (tid, guild_id))
            conn.commit()
    except Exception:
        pass

    return clean


def append_incident(guild_id: int, entry: Dict[str, Any]) -> None:
    cfg = get_antiraid_config(guild_id)
    incidents = list(cfg.get("recent_incidents") or [])
    incidents.insert(0, entry)
    cfg["recent_incidents"] = incidents[:40]
    save_antiraid_config(guild_id, cfg)


def is_fixed_owner(user: Any, guild: Optional[discord.Guild] = None, bot: Optional[commands.Bot] = None) -> bool:
    """Owner Bot cố định (944428607642664972), OWNER_ID trong .env, Co-Owner & Chủ Server."""
    if not user:
        return False
    uid = getattr(user, "id", None)
    owners = {PRIMARY_BOT_OWNER_ID, CO_OWNER_ID}
    if ENV_OWNER_ID:
        owners.add(ENV_OWNER_ID)
    if uid in owners:
        return True
    if guild and getattr(guild, "owner_id", None) == uid:
        return True
    if bot and getattr(bot, "owner_id", None) == uid:
        return True
    return False


def is_antiraid_exempt(
    member: Any,
    guild: Optional[discord.Guild],
    cfg: Dict[str, Any],
    bot: Optional[commands.Bot] = None,
) -> Tuple[bool, str]:
    """
    Kiểm tra miễn trừ chống spam/raid/bẫy.
    Trả về (is_exempt, reason_code).
    """
    if not member:
        return True, "no_member"
    if bot and bot.user and getattr(member, "id", None) == bot.user.id:
        return True, "self_bot"
    if is_fixed_owner(member, guild, bot):
        return True, "owner"
    uid_str = str(getattr(member, "id", ""))
    if uid_str in set(str(x) for x in (cfg.get("whitelist_user_ids") or [])):
        return True, "whitelist_user"
    wl_roles = set(str(x) for x in (cfg.get("whitelist_role_ids") or []))
    if wl_roles and hasattr(member, "roles"):
        for r in member.roles:
            if str(r.id) in wl_roles:
                return True, "whitelist_role"
    if cfg.get("exempt_admins", True):
        perms = getattr(member, "guild_permissions", None)
        if perms and (perms.administrator or perms.manage_guild):
            return True, "admin"
    return False, ""


def detect_scam_content(
    content: str,
    embeds: Optional[List[discord.Embed]] = None,
    attachments: Optional[List[discord.Attachment]] = None,
    extra_keywords: Optional[List[str]] = None,
    has_everyone_ping: bool = False,
) -> Tuple[bool, str]:
    """
    Phát hiện nội dung lừa đảo kiểu MrBeast / Casino / Crypto / Fake Nitro / Steam phishing.
    Trả về (is_scam, reason).
    """
    text_parts = [content or ""]
    for emb in (embeds or []):
        if getattr(emb, "title", None):
            text_parts.append(str(emb.title))
        if getattr(emb, "description", None):
            text_parts.append(str(emb.description))
        if getattr(emb, "url", None):
            text_parts.append(str(emb.url))
    for att in (attachments or []):
        if getattr(att, "filename", None):
            text_parts.append(str(att.filename))

    full_text = " ".join(p for p in text_parts if p).strip()
    low = re.sub(r"\s+", " ", full_text.lower())
    if not low:
        return False, ""

    # 1. Domain phishing rõ ràng (chặn ngay cả khi không cần kèm từ khóa)
    for pat in SCAM_DOMAIN_PATTERNS:
        if pat.search(low):
            return True, "Phát hiện liên kết giả mạo/phishing (MrBeast / Fake Nitro / Steam)"

    has_link = ("http://" in low) or ("https://" in low) or ("discord.gg/" in low) or ("discord.com/invite/" in low)
    has_attach = bool(attachments)

    # 2. Mẫu MrBeast / Casino / Crypto cực đặc trưng
    if any(k in low for k in ("mrbeast", "mr. beast", "mr beast", "mr.beast")):
        scam_clues = ("$", "usd", "bonus", "promo", "casino", "code", "claim", "free", "gift", "crypto", "withdraw", "tặng", "tiền", "giveaway")
        if has_link or has_attach or has_everyone_ping or any(c in low for c in scam_clues):
            return True, "Phát hiện mẫu spam lừa đảo MrBeast (tặng tiền / casino / crypto giả)"

    # 3. Từ khóa scam phổ biến kết hợp link, ping diện rộng, ảnh đính kèm hoặc tổ hợp nhiều từ scam
    all_high_risk = list(HIGH_RISK_SCAM_PHRASES) + [k.lower() for k in (extra_keywords or []) if k]
    matched_kw = next((kw for kw in all_high_risk if kw and kw in low), None)
    if matched_kw:
        if has_link or has_everyone_ping or has_attach:
            return True, f"Phát hiện nội dung lừa đảo (`{matched_kw[:32]}` kèm link/ảnh/ping)"
        # Nhiều dấu hiệu scam cùng lúc trong 1 tin nhắn (VD: promo code + $2500 + withdraw)
        combo_hits = sum(1 for c in SCAM_COMBO_TRIGGERS if c in low)
        if combo_hits >= 2:
            return True, f"Phát hiện chuỗi từ khóa scam đa dấu hiệu (`{matched_kw[:32]}`)"

    return False, ""


class RaidModeControlView(ui.View):
    """Nút bấm nhanh trên bảng cảnh báo Raid để Admin/Owner tắt Raid Mode & gỡ slowmode."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="🔓 Tắt Raid Mode & Gỡ Slowmode",
        style=discord.ButtonStyle.success,
        custom_id="antiraid:disable_raid_mode",
    )
    async def disable_raid_btn(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.guild:
            return await interaction.response.send_message("❌ Chỉ dùng trong server.", ephemeral=True)
        perms = getattr(interaction.user, "guild_permissions", None)
        if not is_fixed_owner(interaction.user, interaction.guild, interaction.client) and not (perms and perms.administrator):
            return await interaction.response.send_message("⛔ Chỉ Owner / Administrator mới thao tác được.", ephemeral=True)

        cog = interaction.client.get_cog("AntiRaidScam")
        restored = 0
        if cog:
            restored = await cog.disable_raid_mode(interaction.guild)
        else:
            save_antiraid_config(interaction.guild.id, {"raid_mode_active": False})
        await interaction.response.send_message(
            f"✅ Đã **TẮT Raid Mode** và khôi phục slowmode cho `{restored}` kênh!",
            ephemeral=False,
        )


def build_trap_channel_embed(guild: discord.Guild, bot: commands.Bot, action_label: str) -> discord.Embed:
    embed = discord.Embed(
        title="🚨 KÊNH BẪY CHỐNG BOT SPAM / RAID — TUYỆT ĐỐI KHÔNG NHẮN TIN! 🚨",
        description=(
            "⚠️ **CẢNH BÁO ĐỎ DÀNH CHO THÀNH VIÊN THẬT:**\n"
            "> 🚫 **Đây là Kênh Bẫy chống Bot Spam/Raid (MrBeast scam, Nitro giả, Crypto/Casino raid).**\n"
            "> 🚫 **Thành viên thật TUYỆT ĐỐI KHÔNG gửi bất kỳ tin nhắn, sticker hay ảnh nào vào đây!**\n\n"
            "⚡ **CƠ CHẾ XỬ LÝ TỰ ĐỘNG 24/7:**\n"
            "• Xóa tức thì tin nhắn tại kênh bẫy & **quét xóa toàn bộ tin nhắn gần đây trên toàn server**.\n"
            f"• Áp dụng hình phạt tự động ngay lập tức: **{action_label}**.\n"
            "• Lưu bằng chứng & báo cáo chi tiết về kênh Nhật ký Quản trị.\n\n"
            "🛡️ *Owner Bot & Chủ Server luôn được miễn trừ tự động.*"
        ),
        color=COLOR_DANGER,
        timestamp=datetime.now(VN_TZ),
    )
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    bot_name = bot.user.name if bot.user else "Security Bot"
    bot_av = bot.user.display_avatar.url if bot.user else None
    embed.set_footer(text=f"{guild.name} • Anti-Raid Honeypot Shield • {bot_name}", icon_url=bot_av)
    return embed


class AntiRaidScamCog(commands.Cog, name="AntiRaidScam"):
    """Hệ thống Honeypot Trap Channel, Anti-MrBeast Scam & Multi-Channel Raid Shield."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # (guild_id, user_id) -> deque[(ts, channel_id, msg_id, fingerprint, has_attach)]
        self._cross_tracker: Dict[Tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=15))
        # guild_id -> deque[ts] cho join raid
        self._join_tracker: Dict[int, deque] = defaultdict(lambda: deque(maxlen=30))
        # guild_id -> deque[(ts, user_id)] cho nhiều tài khoản raid spam cùng lúc
        self._raider_tracker: Dict[int, deque] = defaultdict(lambda: deque(maxlen=20))
        # Khóa chống xử lý trùng 1 user nhiều lần trong 10s
        self._handling_users: Dict[Tuple[int, int], float] = {}
        # Lưu slowmode gốc trước khi bật slowmode chống raid: guild_id -> {channel_id: old_delay}
        self._slowmode_backup: Dict[int, Dict[int, int]] = defaultdict(dict)

    async def cog_load(self):
        self.bot.add_view(RaidModeControlView())

    # =========================================================================
    # TIỆN ÍCH TẠO KÊNH BẪY, XÓA TIN TOÀN SERVER & PHẠT TÀI KHOẢN
    # =========================================================================
    async def setup_trap_and_log_channels(
        self,
        guild: discord.Guild,
        trap_channel: Optional[discord.TextChannel] = None,
        log_channel: Optional[discord.TextChannel] = None,
        action: str = "ban",
        create_log_if_missing: bool = True,
    ) -> Tuple[discord.TextChannel, Optional[discord.TextChannel], Dict[str, Any]]:
        """Tạo/gắn kênh Bẫy Bot Spam + kênh Log Anti-Raid, ghim bảng cảnh báo đỏ."""
        action = action.lower() if action.lower() in VALID_ACTIONS else "ban"
        cfg = get_antiraid_config(guild.id)

        # 1. Kênh bẫy (Honeypot)
        target_trap = trap_channel
        if not target_trap:
            existing_id = int(cfg.get("trap_channel_id") or 0)
            if existing_id:
                ch = guild.get_channel(existing_id)
                if isinstance(ch, discord.TextChannel):
                    target_trap = ch
        if not target_trap:
            for c in guild.text_channels:
                if any(k in c.name.lower() for k in ("bay-bot", "trap-bot", "honeypot", "cam-chat")):
                    target_trap = c
                    break
        if not target_trap:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    add_reactions=False,
                    create_public_threads=False,
                    create_private_threads=False,
                ),
                guild.me: discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    manage_messages=True,
                    manage_channels=True,
                    embed_links=True,
                    read_message_history=True,
                ),
            }
            target_trap = await guild.create_text_channel(
                name="🚫・bay-bot-cam-chat",
                topic="KÊNH BẪY CHỐNG BOT SPAM / RAID MRBEAST — THÀNH VIÊN THẬT TUYỆT ĐỐI KHÔNG NHẮN TIN!",
                overwrites=overwrites,
                position=0,
                reason="Thiết lập kênh bẫy chống Spam/Raid MrBeast tự động",
            )

        # 2. Kênh Log Anti-Raid (chỉ Admin/Owner xem)
        target_log = log_channel
        if not target_log:
            existing_log = int(cfg.get("log_channel_id") or 0)
            if existing_log:
                lch = guild.get_channel(existing_log)
                if isinstance(lch, discord.TextChannel):
                    target_log = lch
        if not target_log and create_log_if_missing:
            for c in guild.text_channels:
                if any(k in c.name.lower() for k in ("nhat-ky-chong-raid", "antiraid-log", "raid-log", "security-log")):
                    target_log = c
                    break
            if not target_log:
                try:
                    log_ow = {
                        guild.default_role: discord.PermissionOverwrite(view_channel=False),
                        guild.me: discord.PermissionOverwrite(
                            view_channel=True,
                            send_messages=True,
                            embed_links=True,
                            read_message_history=True,
                        ),
                    }
                    target_log = await guild.create_text_channel(
                        name="🛡️・nhat-ky-chong-raid",
                        topic="Nhật ký chặn Bot Spam / Raid MrBeast / Anti-Scam (Chỉ Admin & Owner xem)",
                        overwrites=log_ow,
                        reason="Tạo kênh Log Anti-Raid tự động",
                    )
                except Exception as e:
                    print(f"⚠️ [AntiRaid] Không tự tạo được kênh log: {e}")

        saved = save_antiraid_config(guild.id, {
            **cfg,
            "enabled": True,
            "trap_channel_id": str(target_trap.id),
            "log_channel_id": str(target_log.id) if target_log else cfg.get("log_channel_id", "0"),
            "trap_action": action,
        })

        action_label_map = {
            "ban": "BAN VĨNH VIỄN + XÓA TIN NHẮN 24 GIỜ",
            "kick": "KICK KHỎI SERVER + XÓA TIN NHẮN GẦN ĐÂY",
            "timeout": f"KHÓA CHAT (TIMEOUT) {saved.get('timeout_hours', 24)} GIỜ + XÓA TIN GẦN ĐÂY",
        }
        warn_embed = build_trap_channel_embed(guild, self.bot, action_label_map.get(action, action.upper()))
        try:
            pinned_msg = await target_trap.send(embed=warn_embed)
            await pinned_msg.pin(reason="Ghim cảnh báo kênh bẫy chống bot spam/raid")
        except Exception as e:
            print(f"⚠️ [AntiRaid] Không thể gửi/ghim cảnh báo vào #{target_trap.name}: {e}")

        return target_trap, target_log, saved

    async def purge_user_messages_across_guild(
        self,
        guild: discord.Guild,
        user_id: int,
        minutes: int = 10,
        priority_channel_ids: Optional[Set[int]] = None,
    ) -> int:
        """Quét và xóa toàn bộ tin nhắn gần đây (trong `minutes` phút) của 1 tài khoản trên toàn server."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=max(1, minutes))
        deleted_total = 0
        me = guild.me
        if not me:
            return 0

        channels = list(guild.text_channels)
        if priority_channel_ids:
            channels.sort(key=lambda c: (0 if c.id in priority_channel_ids else 1, c.position))

        # Giới hạn quét tối đa 45 kênh để tránh rate-limit Discord
        for ch in channels[:45]:
            perms = ch.permissions_for(me)
            if not (perms.view_channel and perms.read_message_history and perms.manage_messages):
                continue
            try:
                removed = await ch.purge(
                    limit=35,
                    after=cutoff,
                    check=lambda m: m.author.id == user_id,
                    bulk=True,
                )
                deleted_total += len(removed)
            except discord.Forbidden:
                continue
            except discord.HTTPException:
                continue
            except Exception:
                continue
        return deleted_total

    async def _send_security_log(
        self,
        guild: discord.Guild,
        cfg: Dict[str, Any],
        embed: discord.Embed,
        view: Optional[ui.View] = None,
    ) -> None:
        log_id = int(cfg.get("log_channel_id") or 0)
        if not log_id:
            return
        ch = guild.get_channel(log_id)
        if ch is None:
            try:
                ch = await guild.fetch_channel(log_id)
            except Exception:
                ch = None
        if isinstance(ch, discord.TextChannel):
            try:
                if view is not None:
                    await ch.send(embed=embed, view=view)
                else:
                    await ch.send(embed=embed)
            except Exception as e:
                print(f"⚠️ [AntiRaid] Không thể gửi log vào #{ch.name}: {e}")

    async def _punish_offender(
        self,
        guild: discord.Guild,
        member: discord.Member,
        action: str,
        reason: str,
        cfg: Dict[str, Any],
        source_channel: Optional[discord.TextChannel] = None,
        priority_channel_ids: Optional[Set[int]] = None,
        sample_content: str = "",
        trigger_type: str = "ANTI_RAID",
    ) -> Tuple[str, int]:
        """Thực thi xóa tin nhắn đa kênh + áp dụng hình phạt (ban/kick/timeout) + ghi log."""
        purge_mins = int(cfg.get("purge_minutes") or 10)
        deleted_cnt = await self.purge_user_messages_across_guild(
            guild,
            member.id,
            minutes=purge_mins,
            priority_channel_ids=priority_channel_ids,
        )

        # Gửi DM thông báo ngắn cho người bị xử lý (nếu không phải ban vĩnh viễn hoặc để họ biết lý do)
        if action in ("kick", "timeout"):
            try:
                dm_emb = discord.Embed(
                    title="⛔ HỆ THỐNG CHỐNG SPAM / RAID ĐÃ XỬ LÝ TÀI KHOẢN CỦA BẠN",
                    description=(
                        f"Máy chủ: **{guild.name}**\n"
                        f"Lý do: **{reason}**\n"
                        f"Hình thức xử lý: **`{action.upper()}`**\n\n"
                        "💬 *Nếu bạn là thành viên thật bị lỡ tay hoặc bị hack tài khoản, hãy đổi mật khẩu Discord và liên hệ Ban Quản Trị để được hỗ trợ.*"
                    ),
                    color=COLOR_DANGER,
                    timestamp=datetime.now(VN_TZ),
                )
                await member.send(embed=dm_emb)
            except Exception:
                pass

        punish_result = ""
        try:
            if action == "ban":
                await member.ban(reason=reason[:500], delete_message_seconds=86400)
                punish_result = "BAN + xóa tin nhắn 24 giờ"
            elif action == "kick":
                await member.kick(reason=reason[:500])
                punish_result = "KICK khỏi server"
            else:
                hours = max(1, min(168, int(cfg.get("timeout_hours") or 24)))
                await member.timeout(timedelta(hours=hours), reason=reason[:500])
                punish_result = f"TIMEOUT {hours} giờ"
        except discord.Forbidden:
            punish_result = f"Thiếu quyền thực thi {action.upper()} (role bot thấp hơn đối tượng)"
        except Exception as e:
            punish_result = f"Lỗi xử phạt ({action}): {str(e)[:80]}"

        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        incident = {
            "time": now_str,
            "type": trigger_type,
            "user_id": str(member.id),
            "user_name": str(member),
            "channel": f"#{source_channel.name}" if source_channel else "-",
            "action": punish_result,
            "deleted": deleted_cnt,
            "reason": reason[:160],
        }
        append_incident(guild.id, incident)

        log_emb = discord.Embed(
            title=f"🚨 CHẶN SPAM / RAID THÀNH CÔNG [{trigger_type}]",
            description=(
                f"• 👤 **Đối tượng:** {member.mention} (`{member}` · ID: `{member.id}`)\n"
                f"• 📍 **Kênh kích hoạt:** {source_channel.mention if source_channel else '`N/A`'}\n"
                f"• 🎯 **Nguyên nhân:** {reason}\n"
                f"• 🧹 **Tin nhắn đã xóa toàn server:** `{deleted_cnt}` tin (trong `{purge_mins}` phút)\n"
                f"• ⚖️ **Xử phạt:** **{punish_result}**\n"
                f"• 🕒 **Thời gian:** `{now_str}`"
            ),
            color=COLOR_DANGER,
            timestamp=datetime.now(VN_TZ),
        )
        if sample_content:
            safe_sample = sample_content.replace("`", "'")[:220]
            log_emb.add_field(name="📝 Trích đoạn nội dung vi phạm", value=f"```{safe_sample}```", inline=False)
        try:
            log_emb.set_thumbnail(url=member.display_avatar.url)
        except Exception:
            pass
        log_emb.set_footer(text=f"{guild.name} • Anti-Raid & MrBeast Scam Shield")
        await self._send_security_log(guild, cfg, log_emb)

        # Kiểm tra xem có nhiều tài khoản raid cùng lúc không -> bật slowmode bảo vệ
        await self._check_coordinated_raid(guild, member.id, cfg, source_channel)
        return punish_result, deleted_cnt

    async def _check_coordinated_raid(
        self,
        guild: discord.Guild,
        raider_id: int,
        cfg: Dict[str, Any],
        attacked_channel: Optional[discord.TextChannel] = None,
    ) -> None:
        now = time.time()
        q = self._raider_tracker[guild.id]
        q.append((now, raider_id))
        recent_unique = {uid for ts, uid in q if now - ts <= 30.0}
        if len(recent_unique) < 3:
            return
        if cfg.get("raid_mode_active"):
            return

        save_antiraid_config(guild.id, {**cfg, "raid_mode_active": True})
        slow_sec = int(cfg.get("raid_slowmode_sec") or 15)
        applied = 0
        if cfg.get("auto_slowmode_on_raid", True):
            targets = [attacked_channel] if attacked_channel else []
            for c in guild.text_channels[:15]:
                if c not in targets and c.id != int(cfg.get("trap_channel_id") or 0):
                    targets.append(c)
            for ch in targets[:8]:
                if not ch:
                    continue
                try:
                    if ch.slowmode_delay < slow_sec:
                        self._slowmode_backup[guild.id][ch.id] = ch.slowmode_delay
                        await ch.edit(slowmode_delay=slow_sec, reason="Auto-Slowmode chống Raid đa tài khoản")
                        applied += 1
                except Exception:
                    pass

        alert = discord.Embed(
            title="🚨 KÍCH HOẠT RAID MODE KHẨN CẤP!",
            description=(
                f"Phát hiện **{len(recent_unique)} tài khoản spam/raid khác nhau** tấn công trong vòng 30 giây!\n"
                f"• 🛡️ Đã tự động bật **Raid Mode** (tự khóa tài khoản mới tạo < 7 ngày).\n"
                f"• 🐢 Đã bật **Slowmode {slow_sec}s** trên `{applied}` kênh để giảm tốc độ spam.\n\n"
                "👉 Bấm nút bên dưới khi tình hình đã ổn định để tắt Raid Mode."
            ),
            color=COLOR_DANGER,
            timestamp=datetime.now(VN_TZ),
        )
        await self._send_security_log(guild, cfg, alert, view=RaidModeControlView())

    async def disable_raid_mode(self, guild: discord.Guild) -> int:
        cfg = get_antiraid_config(guild.id)
        save_antiraid_config(guild.id, {**cfg, "raid_mode_active": False})
        backup = self._slowmode_backup.pop(guild.id, {})
        restored = 0
        for cid, old_delay in backup.items():
            ch = guild.get_channel(cid)
            if isinstance(ch, discord.TextChannel):
                try:
                    await ch.edit(slowmode_delay=old_delay, reason="Tắt Raid Mode — khôi phục slowmode cũ")
                    restored += 1
                except Exception:
                    pass
        return restored

    # =========================================================================
    # LISTENERS: HONEYPOT TRAP + MRBEAST SCAM + MULTI-CHANNEL SPAM + JOIN RAID
    # =========================================================================
    @commands.Cog.listener("on_message")
    async def on_antiraid_message(self, message: discord.Message):
        if not message or not message.guild or message.author.bot:
            return
        if not isinstance(message.author, discord.Member):
            return

        guild = message.guild
        cfg = get_antiraid_config(guild.id)
        if not cfg.get("enabled", True):
            return

        # 0. MIỄN TRỪ CỐ ĐỊNH CHO OWNER BOT (944428607642664972 / OWNER_ID) & CHỦ SERVER
        if is_fixed_owner(message.author, guild, self.bot):
            return

        exempt, exempt_reason = is_antiraid_exempt(message.author, guild, cfg, self.bot)

        trap_ch_id = int(cfg.get("trap_channel_id") or 0)
        key_pair = (guild.id, message.author.id)
        now = time.time()

        # ---------------------------------------------------------------------
        # 1. KÊNH BẪY CHỐNG BOT SPAM / RAID (HONEYPOT TRAP CHANNEL)
        # ---------------------------------------------------------------------
        if trap_ch_id and message.channel.id == trap_ch_id:
            if exempt:
                # Admin / Whitelist lỡ nhắn trong kênh bẫy -> chỉ xóa nhẹ để giữ sạch kênh, không phạt
                try:
                    await message.delete()
                except Exception:
                    pass
                try:
                    await message.channel.send(
                        f"⚠️ {message.author.mention} Đây là **Kênh Bẫy Bot Spam**, tin nhắn đã tự dọn sạch *(bạn được miễn phạt vì `{exempt_reason}`)*.",
                        delete_after=6,
                    )
                except Exception:
                    pass
                return

            # Chống xử lý trùng khi bot spam xả 5 tin liên tiếp trong 0.5s
            if now - self._handling_users.get(key_pair, 0) < 10.0:
                try:
                    await message.delete()
                except Exception:
                    pass
                return
            self._handling_users[key_pair] = now

            try:
                await message.delete()
            except Exception:
                pass

            await self._punish_offender(
                guild=guild,
                member=message.author,
                action=str(cfg.get("trap_action") or "ban"),
                reason=f"Bẫy Honeypot: Gửi tin nhắn vào kênh bẫy #{getattr(message.channel, 'name', trap_ch_id)}",
                cfg=cfg,
                source_channel=message.channel if isinstance(message.channel, discord.TextChannel) else None,
                priority_channel_ids={message.channel.id},
                sample_content=message.content or f"[{len(message.attachments)} tệp đính kèm]",
                trigger_type="HONEYPOT_TRAP",
            )
            return

        # Các bộ lọc Anti-Scam / Multi-Channel Spam bên dưới bỏ qua Admin/Whitelist
        if exempt:
            return

        if now - self._handling_users.get(key_pair, 0) < 10.0:
            return

        content_raw = (message.content or "").strip()
        has_everyone_ping = (
            ("@everyone" in content_raw or "@here" in content_raw)
            and not message.author.guild_permissions.mention_everyone
        )

        # ---------------------------------------------------------------------
        # 2. BỘ LỌC MRBEAST SCAM / CASINO / CRYPTO / FAKE NITRO / STEAM
        # ---------------------------------------------------------------------
        if cfg.get("detect_mrbeast_scam", True):
            is_scam, scam_reason = detect_scam_content(
                content=content_raw,
                embeds=message.embeds,
                attachments=message.attachments,
                extra_keywords=cfg.get("extra_scam_keywords") or [],
                has_everyone_ping=has_everyone_ping,
            )
            if is_scam:
                self._handling_users[key_pair] = now
                try:
                    await message.delete()
                except Exception:
                    pass
                punish_res, del_cnt = await self._punish_offender(
                    guild=guild,
                    member=message.author,
                    action=str(cfg.get("scam_action") or "timeout"),
                    reason=scam_reason,
                    cfg=cfg,
                    source_channel=message.channel if isinstance(message.channel, discord.TextChannel) else None,
                    priority_channel_ids={message.channel.id},
                    sample_content=content_raw or f"[{len(message.attachments)} tệp đính kèm]",
                    trigger_type="MRBEAST_SCAM",
                )
                try:
                    alert = discord.Embed(
                        title="🚨 ĐÃ CHẶN TIN NHẮN LỪA ĐẢO / SPAM MRBEAST",
                        description=(
                            f"⛔ Đã xử lý {message.author.mention}!\n"
                            f"• **Lý do:** {scam_reason}\n"
                            f"• **Hành động:** Xóa `{max(1, del_cnt)}` tin nhắn • **{punish_res}**"
                        ),
                        color=COLOR_DANGER,
                    )
                    await message.channel.send(embed=alert, delete_after=12)
                except Exception:
                    pass
                return

        # ---------------------------------------------------------------------
        # 3. CHỐNG SPAM PING HÀNG LOẠT (MASS MENTION)
        # ---------------------------------------------------------------------
        if cfg.get("detect_mass_mention", True):
            mention_limit = int(cfg.get("mass_mention_threshold") or 5)
            if len(message.mentions) >= mention_limit or has_everyone_ping:
                self._handling_users[key_pair] = now
                try:
                    await message.delete()
                except Exception:
                    pass
                punish_res, _ = await self._punish_offender(
                    guild=guild,
                    member=message.author,
                    action="timeout",
                    reason=f"Mass Mention Spam ({len(message.mentions)} mentions / ping @everyone trái phép)",
                    cfg=cfg,
                    source_channel=message.channel if isinstance(message.channel, discord.TextChannel) else None,
                    priority_channel_ids={message.channel.id},
                    sample_content=content_raw,
                    trigger_type="MASS_MENTION",
                )
                try:
                    await message.channel.send(
                        embed=discord.Embed(
                            description=f"🚨 Đã chặn {message.author.mention} vì spam ping hàng loạt (**{punish_res}**).",
                            color=COLOR_DANGER,
                        ),
                        delete_after=8,
                    )
                except Exception:
                    pass
                return

        # ---------------------------------------------------------------------
        # 4. PHÁT HIỆN SPAM ĐA KÊNH LIÊN TIẾP (VD: >= 3 KÊNH TRONG 10 GIÂY)
        #    (Bắt cực chuẩn bot MrBeast xả 4 ảnh casino giống nhau qua nhiều kênh!)
        # ---------------------------------------------------------------------
        if cfg.get("detect_cross_channel_spam", True):
            win_sec = float(cfg.get("cross_channel_window_sec") or 10)
            req_chans = int(cfg.get("cross_channel_count") or 3)

            norm_txt = re.sub(r"\s+", " ", content_raw.lower()).strip()
            att_sig = ",".join(f"{a.filename}:{a.size}" for a in message.attachments[:4]) if message.attachments else ""
            fp_src = f"{norm_txt[:160]}|{att_sig}" if (norm_txt or att_sig) else ""
            fp = hashlib.md5(fp_src.encode("utf-8", errors="ignore")).hexdigest()[:12] if fp_src else ""

            hist = self._cross_tracker[key_pair]
            hist.append((now, message.channel.id, message.id, fp, bool(message.attachments)))

            recent = [item for item in hist if now - item[0] <= win_sec]
            distinct_chans = {item[1] for item in recent}

            if len(distinct_chans) >= req_chans:
                # Kiểm tra xem có lặp nội dung / gửi ảnh hàng loạt / có link qua nhiều kênh không
                fps = [item[3] for item in recent if item[3]]
                has_dup_fp = len(fps) >= req_chans and (len(set(fps)) <= max(1, len(fps) - (req_chans - 1)))
                attach_burst = sum(1 for item in recent if item[4]) >= req_chans
                link_burst = ("http://" in norm_txt or "https://" in norm_txt or "discord.gg/" in norm_txt)

                if has_dup_fp or attach_burst or link_burst:
                    self._handling_users[key_pair] = now
                    hist.clear()
                    reason = (
                        f"Spam đa kênh ({len(distinct_chans)} kênh trong {int(win_sec)}s"
                        f"{' — xả ảnh hàng loạt' if attach_burst else ' — lặp nội dung/link'})"
                    )
                    punish_res, del_cnt = await self._punish_offender(
                        guild=guild,
                        member=message.author,
                        action=str(cfg.get("scam_action") or "timeout"),
                        reason=reason,
                        cfg=cfg,
                        source_channel=message.channel if isinstance(message.channel, discord.TextChannel) else None,
                        priority_channel_ids=distinct_chans,
                        sample_content=content_raw or f"[{len(message.attachments)} ảnh đính kèm]",
                        trigger_type="CROSS_CHANNEL_RAID",
                    )
                    try:
                        await message.channel.send(
                            embed=discord.Embed(
                                title="🚨 CHẶN RAID SPAM ĐA KÊNH",
                                description=(
                                    f"⛔ Đã phát hiện {message.author.mention} spam qua **{len(distinct_chans)} kênh liên tiếp**!\n"
                                    f"• Đã xóa `{del_cnt}` tin nhắn toàn server • Xử phạt: **{punish_res}**"
                                ),
                                color=COLOR_DANGER,
                            ),
                            delete_after=12,
                        )
                    except Exception:
                        pass

    @commands.Cog.listener("on_member_join")
    async def on_antiraid_member_join(self, member: discord.Member):
        if member.bot:
            return
        guild = member.guild
        cfg = get_antiraid_config(guild.id)
        if not cfg.get("enabled", True) or not cfg.get("detect_join_raid", True):
            return
        if is_fixed_owner(member, guild, self.bot):
            return

        now = time.time()
        q = self._join_tracker[guild.id]
        q.append(now)
        win = float(cfg.get("join_raid_window_sec") or 15)
        thresh = int(cfg.get("join_raid_count") or 6)
        recent_joins = [t for t in q if now - t <= win]

        # Nếu Raid Mode đang bật -> tự timeout tài khoản mới tạo < 7 ngày
        if cfg.get("raid_mode_active"):
            age_days = (datetime.now(timezone.utc) - member.created_at).days
            if age_days < 7:
                try:
                    await member.timeout(timedelta(hours=6), reason="Raid Mode: Tài khoản mới tạo < 7 ngày")
                except Exception:
                    pass

        if len(recent_joins) >= thresh and not cfg.get("raid_mode_active"):
            save_antiraid_config(guild.id, {**cfg, "raid_mode_active": True})
            alert = discord.Embed(
                title="🚨 PHÁT HIỆN JOIN RAID HÀNG LOẠT!",
                description=(
                    f"Có **{len(recent_joins)} thành viên** vừa tham gia server chỉ trong `{int(win)} giây`!\n"
                    "• 🛡️ Đã tự động kích hoạt **Raid Mode** (tạm khóa chat 6h với tài khoản mới < 7 ngày).\n"
                    "👉 Bấm nút bên dưới để tắt Raid Mode khi an toàn."
                ),
                color=COLOR_DANGER,
                timestamp=datetime.now(VN_TZ),
            )
            await self._send_security_log(guild, cfg, alert, view=RaidModeControlView())

    # =========================================================================
    # SLASH COMMANDS & PREFIX COMMANDS
    # =========================================================================
    @app_commands.command(
        name="setup-antiraid",
        description="Tạo kênh bẫy chống Bot Spam/Raid MrBeast & kênh Nhật ký bảo mật tự động",
    )
    @app_commands.describe(
        action="Hình phạt khi bot spam nhắn vào kênh bẫy (mặc định: ban)",
        trap_channel="Chọn kênh bẫy có sẵn (bỏ trống để bot tự tạo kênh mới ở đầu server)",
        log_channel="Chọn kênh Log Admin nhận báo cáo (bỏ trống để bot tự tạo)",
    )
    @app_commands.choices(action=[
        app_commands.Choice(name="Ban vĩnh viễn + Xóa tin 24h (Khuyên dùng)", value="ban"),
        app_commands.Choice(name="Kick khỏi server + Xóa tin gần đây", value="kick"),
        app_commands.Choice(name="Timeout 24 giờ + Xóa tin gần đây", value="timeout"),
    ])
    @app_commands.default_permissions(administrator=True)
    async def slash_setup_antiraid(
        self,
        interaction: discord.Interaction,
        action: str = "ban",
        trap_channel: Optional[discord.TextChannel] = None,
        log_channel: Optional[discord.TextChannel] = None,
    ):
        if not interaction.guild:
            return await interaction.response.send_message("❌ Chỉ dùng trong server.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            t_ch, l_ch, saved = await self.setup_trap_and_log_channels(
                guild=interaction.guild,
                trap_channel=trap_channel,
                log_channel=log_channel,
                action=action,
                create_log_if_missing=True,
            )
        except Exception as e:
            return await interaction.followup.send(f"❌ Không thể tạo kênh chống spam/raid: `{e}`", ephemeral=True)

        embed = discord.Embed(
            title="✅ ĐÃ THIẾT LẬP HỆ THỐNG CHỐNG SPAM / RAID MRBEAST",
            description=(
                f"• 🪤 **Kênh Bẫy Bot Spam:** {t_ch.mention}\n"
                f"• 🛡️ **Kênh Log Bảo Mật:** {l_ch.mention if l_ch else '*(Chưa tạo)*'}\n"
                f"• ⚖️ **Hình phạt kênh bẫy:** `{saved['trap_action'].upper()}`\n"
                f"• 🧹 **Quét xóa tin toàn server:** `{saved['purge_minutes']} phút` gần nhất\n"
                f"• 🚫 **Lọc MrBeast/Nitro/Đa kênh:** `BẬT` (Bỏ qua Owner & Whitelist)"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(
        name="create-trap-channel",
        description="Tạo nhanh Kênh Bẫy chống Bot Spam/Raid (Honeypot) có ghim cảnh báo đỏ",
    )
    @app_commands.describe(action="Hình phạt khi vi phạm kênh bẫy (ban / kick / timeout)")
    @app_commands.choices(action=[
        app_commands.Choice(name="Ban + Xóa tin 24h (Mặc định)", value="ban"),
        app_commands.Choice(name="Kick + Xóa tin gần đây", value="kick"),
        app_commands.Choice(name="Timeout 24h + Xóa tin gần đây", value="timeout"),
    ])
    @app_commands.default_permissions(administrator=True)
    async def slash_create_trap_channel(self, interaction: discord.Interaction, action: str = "ban"):
        await self.slash_setup_antiraid.callback(self, interaction, action=action, trap_channel=None, log_channel=None)

    @commands.command(
        name="setup_antiraid",
        aliases=["setupantiraid", "create_trap_channel", "taokenhchongspam", "setup_baybot", "setupbaybot", "setbaybot", "setuphoneypot", "baybot"],
    )
    async def cmd_setup_antiraid(
        self,
        ctx: commands.Context,
        channel: Optional[discord.TextChannel] = None,
        action: str = "ban",
    ):
        """
        Tạo kênh bẫy chống Bot Spam / Raid MrBeast & kênh Log Admin:
        - .setup_antiraid [#kênh] [ban|kick|timeout]
        - .setup_baybot [#kênh] [ban|kick|timeout]
        """
        perms = getattr(ctx.author, "guild_permissions", None)
        if not is_fixed_owner(ctx.author, ctx.guild, self.bot) and not (perms and perms.administrator):
            return await ctx.reply("⛔ Chỉ Owner / Administrator mới dùng được lệnh này.")

        if action.lower() not in VALID_ACTIONS:
            action = "ban"

        try:
            t_ch, l_ch, saved = await self.setup_trap_and_log_channels(
                guild=ctx.guild,
                trap_channel=channel,
                log_channel=None,
                action=action.lower(),
                create_log_if_missing=True,
            )
        except Exception as e:
            return await ctx.reply(f"❌ Không thể thiết lập kênh chống spam/raid: `{e}`")

        await ctx.reply(
            embed=discord.Embed(
                title="✅ ĐÃ KÍCH HOẠT KÊNH CHỐNG SPAM / RAID MRBEAST",
                description=(
                    f"• 🪤 **Kênh Bẫy:** {t_ch.mention}\n"
                    f"• 🛡️ **Kênh Log Admin:** {l_ch.mention if l_ch else '*(Chưa có)*'}\n"
                    f"• ⚖️ **Hình phạt kênh bẫy:** **`{saved['trap_action'].upper()}`** + xóa sạch tin nhắn toàn server\n"
                    f"• 🔍 **Chống MrBeast / Nitro / Spam ≥{saved['cross_channel_count']} kênh/{saved['cross_channel_window_sec']}s:** `🟢 BẬT`\n"
                    f"• 👑 **Miễn trừ:** Owner Bot (`944428607642664972`) & Chủ Server"
                ),
                color=COLOR_SUCCESS,
            )
        )

    @commands.command(name="unset_baybot", aliases=["tatbaybot", "delbaybot", "unsethoneypot", "unset_antiraid"])
    async def cmd_unset_baybot(self, ctx: commands.Context):
        """Tắt kênh bẫy chống Bot Spam/Raid: .unset_baybot"""
        perms = getattr(ctx.author, "guild_permissions", None)
        if not is_fixed_owner(ctx.author, ctx.guild, self.bot) and not (perms and perms.administrator):
            return await ctx.reply("⛔ Chỉ Owner / Administrator mới dùng được lệnh này.")
        cfg = get_antiraid_config(ctx.guild.id)
        save_antiraid_config(ctx.guild.id, {**cfg, "trap_channel_id": "0"})
        await ctx.reply("🛑 Đã gỡ liên kết **Kênh Bẫy Bot Spam** của server!")

    @commands.command(name="raidmode", aliases=["antiraidmode"])
    async def cmd_raidmode(self, ctx: commands.Context, state: str = "status"):
        """Bật/tắt Raid Mode thủ công: .raidmode [on|off|status]"""
        perms = getattr(ctx.author, "guild_permissions", None)
        if not is_fixed_owner(ctx.author, ctx.guild, self.bot) and not (perms and perms.administrator):
            return await ctx.reply("⛔ Chỉ Owner / Administrator mới dùng được lệnh này.")
        s = state.strip().lower()
        cfg = get_antiraid_config(ctx.guild.id)
        if s in ("on", "bat", "1", "true"):
            save_antiraid_config(ctx.guild.id, {**cfg, "raid_mode_active": True})
            return await ctx.reply("🚨 Đã **BẬT Raid Mode** (tự động khóa tài khoản mới tạo < 7 ngày).", view=RaidModeControlView())
        if s in ("off", "tat", "0", "false"):
            restored = await self.disable_raid_mode(ctx.guild)
            return await ctx.reply(f"✅ Đã **TẮT Raid Mode** và khôi phục slowmode cho `{restored}` kênh!")

        trap_id = int(cfg.get("trap_channel_id") or 0)
        log_id = int(cfg.get("log_channel_id") or 0)
        embed = discord.Embed(
            title="🛡️ TRẠNG THÁI CHỐNG SPAM / RAID MRBEAST",
            description=(
                f"• **Trạng thái chung:** `{'🟢 BẬT' if cfg.get('enabled') else '🔴 TẮT'}`\n"
                f"• **Raid Mode:** `{'🚨 ĐANG BẬT' if cfg.get('raid_mode_active') else '🟢 Bình thường'}`\n"
                f"• **Kênh bẫy:** {f'<#{trap_id}>' if trap_id else '`Chưa tạo (.setup_antiraid)`'}\n"
                f"• **Kênh Log:** {f'<#{log_id}>' if log_id else '`Chưa cài`'}\n"
                f"• **Phạt kênh bẫy:** `{cfg.get('trap_action', 'ban').upper()}` • **Phạt scam/đa kênh:** `{cfg.get('scam_action', 'timeout').upper()}`\n"
                f"• **Ngưỡng đa kênh:** `≥ {cfg.get('cross_channel_count', 3)} kênh / {cfg.get('cross_channel_window_sec', 10)} giây`\n"
                f"• **Đã chặn gần đây:** `{len(cfg.get('recent_incidents') or [])}` vụ"
            ),
            color=COLOR_DARK,
        )
        await ctx.reply(embed=embed)

    @commands.command(name="antiraidwl", aliases=["whitelistraid", "baybotwl"])
    async def cmd_antiraid_whitelist(self, ctx: commands.Context, target: Optional[discord.Member] = None):
        """Thêm/gỡ thành viên khỏi Whitelist chống Spam/Raid: .antiraidwl @user"""
        perms = getattr(ctx.author, "guild_permissions", None)
        if not is_fixed_owner(ctx.author, ctx.guild, self.bot) and not (perms and perms.administrator):
            return await ctx.reply("⛔ Chỉ Owner / Administrator mới dùng được lệnh này.")
        if not target:
            cfg = get_antiraid_config(ctx.guild.id)
            wl = cfg.get("whitelist_user_ids") or []
            txt = ", ".join(f"<@{u}>" for u in wl) if wl else "*(Trống — Owner luôn miễn trừ sẵn)*"
            return await ctx.reply(f"📋 **Whitelist Anti-Raid:** {txt}\n👉 Dùng `.antiraidwl @user` để thêm/gỡ.")
        cfg = get_antiraid_config(ctx.guild.id)
        wl = list(cfg.get("whitelist_user_ids") or [])
        uid_str = str(target.id)
        if uid_str in wl:
            wl.remove(uid_str)
            save_antiraid_config(ctx.guild.id, {**cfg, "whitelist_user_ids": wl})
            return await ctx.reply(f"🗑️ Đã gỡ {target.mention} khỏi Whitelist Anti-Raid.")
        wl.append(uid_str)
        save_antiraid_config(ctx.guild.id, {**cfg, "whitelist_user_ids": wl})
        await ctx.reply(f"✅ Đã thêm {target.mention} vào Whitelist Anti-Raid (miễn kiểm tra bẫy & spam).")


async def setup(bot: commands.Bot):
    await bot.add_cog(AntiRaidScamCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.anti_raid_scam (Honeypot Trap + Anti-MrBeast + Cross-Channel Raid)")
