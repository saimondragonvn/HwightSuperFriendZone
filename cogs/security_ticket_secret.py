# -*- coding: utf-8 -*-
"""
=============================================================================
COG: HỆ THỐNG BẢO MẬT ANTI-RAID/NUKE, TICKET HTML TRANSCRIPT & KÊNH BÍ MẬT
Phiên bản: discord.py v2.x | Cấu hình đồng bộ: config/config.json + bot_data.db
Bao gồm 3 Module cốt lõi:
  1. MODULE 1: Owner-Strict Security (Anti-Bot Add, Anti-Mass Ban + Auto-Unban,
               Khóa cứng lệnh nguy hiểm, Cảnh báo Log & DM Chủ Server).
  2. MODULE 2: Nâng cấp Ticket (Persistent View Close & Close Request, Xuất lịch
               sử HTML Transcript chuẩn giao diện tối Discord, Gửi DM & Log động).
  3. MODULE 3: Kênh Bí Mật Độc Quyền Chủ Server (Owner-Only Secret Channel,
               Khóa PermissionOverwrite chống Quản lý xem trộm, Anti-Bypass).
=============================================================================
"""

import os
import re
import io
import json
import time
import html
import sqlite3
import asyncio
from datetime import datetime, timezone, timedelta
from collections import defaultdict, deque
from typing import Optional, List, Dict, Any, Tuple, Set

import discord
from discord.ext import commands
from discord import ui, app_commands

# Múi giờ Việt Nam (UTC+7)
VN_TZ = timezone(timedelta(hours=7))

# Danh sách Chủ Sở Hữu Bot (Đọc từ ENV: BOT_OWNER_ID, CO_OWNER_ID; chỉ fallback nếu chưa set ENV)
def _parse_env_owner_id(var_name: str) -> int:
    raw = (os.getenv(var_name) or "").strip()
    return int(raw) if raw.isdigit() else 0


_ENV_BOT_OWNER_ID = _parse_env_owner_id("BOT_OWNER_ID")
_ENV_CO_OWNER_ID = _parse_env_owner_id("CO_OWNER_ID")
BOT_OWNER_IDS: Set[int] = {uid for uid in (_ENV_BOT_OWNER_ID, _ENV_CO_OWNER_ID) if uid > 0}
if not BOT_OWNER_IDS:
    BOT_OWNER_IDS = {944428607642664972}
PRIMARY_BOT_OWNER_ID: int = _ENV_BOT_OWNER_ID or next(iter(BOT_OWNER_IDS))

# Mặc định KHÔNG tự thoát khi mời bot vào server/branch mới (chỉ bật khi ENV BLOCK_NON_OWNER_BOT_INVITE=1 hoặc Admin bật qua .antibot)
DEFAULT_BLOCK_NON_OWNER_BOT_INVITE: bool = (
    os.getenv("BLOCK_NON_OWNER_BOT_INVITE", "0").strip().lower() in ("1", "true", "yes")
)

# Bảng màu chuẩn mkbot 08.11.26 (Seamless Dark Discord)
try:
    from core.ui_theme import (
        COLOR_DARK,
        COLOR_SUCCESS,
        COLOR_DANGER,
        COLOR_WARNING,
        COLOR_BRAND as COLOR_BLURPLE,
        ornamental_title,
        fmt_callout,
        fmt_kv,
    )
except Exception:
    COLOR_DARK = 0x2B2D31
    COLOR_SUCCESS = 0x57F287
    COLOR_DANGER = 0xED4245
    COLOR_WARNING = 0xFEE75C
    COLOR_BLURPLE = 0x5865F2

    def ornamental_title(text: str) -> str:
        return f"✦•┈๑⋅⋯ {text.strip().upper()} ⋯⋅๑┈·✦"

    def fmt_callout(headline: str, subline: str = "") -> str:
        base = f"**`୧` ⋅ {headline}**"
        return f"{base}\n> * __**{subline}**__" if subline else base

    def fmt_kv(icon: str, label: str, value: Any, code: bool = True) -> str:
        val_str = f"`{value}`" if code else str(value)
        return f"• {icon} **{label}:** {val_str}" if icon else f"• **{label}:** {val_str}"

COLOR_CYAN = COLOR_DARK

# Đường dẫn file cấu hình JSON & SQLite Database
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

railway_vol = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
if os.getenv("DB_PATH"):
    DB_PATH = os.getenv("DB_PATH")
elif railway_vol:
    DB_PATH = os.path.join(railway_vol, "bot_data.db")
elif os.path.isdir("/data"):
    DB_PATH = "/data/bot_data.db"
else:
    DB_PATH = os.path.join(BASE_DIR, "bot_data.db")

# Set khóa chống bấm đúp nút Đóng Ticket
_closing_ticket_channels: Set[int] = set()
# Set khóa chống vòng lặp vô hạn khi Bot tự khôi phục PermissionOverwrite của Kênh Bí Mật
_restoring_secret_channels: Set[int] = set()


# =============================================================================
# I. QUẢN LÝ FILE CẤU HÌNH (config/config.json) & ĐỒNG BỘ DATABASE
# =============================================================================
DEFAULT_CONFIG: Dict[str, Any] = {
    "security": {
        "anti_bot_add": True,
        "block_non_owner_bot_invite": DEFAULT_BLOCK_NON_OWNER_BOT_INVITE,
        "bot_action": "kick",             # Mặc định chỉ kick bot lạ ra khỏi server
        "offender_punishment": "none",    # Không ban/hạ role/kick người thêm, chỉ báo DM cho Chủ Server
        "anti_mass_ban": True,
        "mass_ban_threshold": 3,          # Số lượng ban tối đa cho phép trong cửa sổ thời gian
        "mass_ban_window_seconds": 10,    # Thời gian cửa sổ trượt (giây)
        "mass_ban_punishment": "strip_roles",  # "strip_roles" hoặc "ban"
        "auto_unban_victims": True,       # Tự động unban các nạn nhân bị ban hàng loạt
        "security_log_channels": {}       # { "guild_id": channel_id }
    },
    "tickets": {
        "log_channels": {},               # { "guild_id": channel_id }
        "active_tickets": {}              # { "channel_id": { "opener_id": int, "opened_at": str, "topic": str } }
    },
    "secret_channels": {}                 # { "channel_id": { "guild_id": int, "owner_id": int, "allowed_users": [int], "name": str } }
}


def load_system_config() -> Dict[str, Any]:
    """Đọc cấu hình từ config/config.json, tự động khởi tạo nếu chưa tồn tại."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_FILE):
        save_system_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Đảm bảo đầy đủ các nhánh key mặc định
        for k, v in DEFAULT_CONFIG.items():
            if k not in data or not isinstance(data[k], dict):
                data[k] = json.loads(json.dumps(v))
            else:
                for sub_k, sub_v in v.items():
                    if sub_k not in data[k]:
                        data[k][sub_k] = json.loads(json.dumps(sub_v))
        return data
    except Exception as e:
        print(f"⚠️ [Config] Lỗi đọc config.json: {e}")
        return json.loads(json.dumps(DEFAULT_CONFIG))


def save_system_config(data: Dict[str, Any]) -> None:
    """Lưu cấu hình xuống config/config.json an toàn (atomic-like write)."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        temp_file = f"{CONFIG_FILE}.tmp"
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(temp_file, CONFIG_FILE)
    except Exception as e:
        print(f"⚠️ [Config] Lỗi ghi config.json: {e}")


def sync_ticket_log_to_sqlite(guild_id: int, channel_id: int) -> None:
    """Đồng bộ ID kênh Log Ticket vào bảng store_settings (bảng chính của bot) trong bot_data.db."""
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("INSERT OR IGNORE INTO store_settings (guild_id) VALUES (?)", (guild_id,))
        conn.execute(
            "UPDATE store_settings SET ticket_log_channel_id = ? WHERE guild_id = ?",
            (channel_id, guild_id),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"⚠️ [SQLite Sync] Không thể đồng bộ ticket_log_channel_id: {e}")


def get_ticket_log_channel_id(guild_id: int) -> int:
    """Lấy ID kênh Log Ticket: config.json -> store_settings (bảng chính) -> guild_settings (cũ)."""
    cfg = load_system_config()
    ch_id = cfg["tickets"]["log_channels"].get(str(guild_id), 0)
    if ch_id:
        return int(ch_id)
    for table in ("store_settings", "guild_settings"):
        try:
            conn = sqlite3.connect(DB_PATH)
            row = conn.execute(
                f"SELECT ticket_log_channel_id FROM {table} WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
            conn.close()
            if row and row[0]:
                return int(row[0])
        except Exception:
            continue
    return 0


async def resolve_ticket_log_channel(guild: discord.Guild) -> Optional[discord.TextChannel]:
    """Tìm kênh Log Ticket đã setup (có fetch API dự phòng) hoặc kênh tên ticket-logs / transcript."""
    log_ch_id = get_ticket_log_channel_id(guild.id)
    if log_ch_id:
        ch = guild.get_channel(log_ch_id)
        if ch is None:
            try:
                ch = await guild.fetch_channel(log_ch_id)
            except Exception:
                ch = None
        if isinstance(ch, discord.TextChannel):
            return ch
    return discord.utils.find(
        lambda c: any(k in c.name.lower() for k in ("ticket-log", "ticket_log", "transcript")),
        guild.text_channels,
    )


async def record_ticket_opened(
    guild: discord.Guild,
    ticket_channel: discord.TextChannel,
    user: discord.abc.User,
    category_name: str,
    duration_name: str = "1 Tháng",
) -> None:
    """Lưu thông tin người mở Ticket vào config/config.json và gửi thông báo vào kênh Log Ticket."""
    try:
        cfg = load_system_config()
        cfg["tickets"]["active_tickets"][str(ticket_channel.id)] = {
            "opener_id": user.id,
            "opened_at": datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y"),
            "category": category_name,
            "duration": duration_name,
        }
        save_system_config(cfg)

        log_ch = await resolve_ticket_log_channel(guild)
        if log_ch:
            open_log_embed = discord.Embed(
                title=ornamental_title("MỞ TICKET MỚI"),
                description=(
                    f"{fmt_callout('Một phiên hỗ trợ mới vừa được tạo.', f'Kênh: #{ticket_channel.name}')}\n\n"
                    f"{fmt_kv('🏷️', 'Kênh Ticket', f'{ticket_channel.mention} (`#{ticket_channel.name}`)', code=False)}\n"
                    f"{fmt_kv('👤', 'Khách hàng', f'{user.mention} (`{user.id}`)', code=False)}\n"
                    f"{fmt_kv('✨', 'Danh mục', category_name)}\n"
                    f"{fmt_kv('💎', 'Thời hạn', duration_name)}\n"
                    f"{fmt_kv('🕒', 'Thời gian mở', datetime.now(VN_TZ).strftime('%H:%M:%S %d/%m/%Y'))}"
                ),
                color=COLOR_DARK,
                timestamp=datetime.now(VN_TZ),
            )
            open_log_embed.set_footer(text=f"{guild.name} - Uy Tín Tạo Nên Thương Hiệu")
            await log_ch.send(embed=open_log_embed)
    except Exception as e:
        print(f"⚠️ [Ticket Open Log] {e}")


def is_strict_guild_owner(user: discord.abc.User, guild: Optional[discord.Guild]) -> bool:
    """Kiểm tra cứng: Chỉ duy nhất Chủ Server (guild.owner_id) hoặc Bot Owner / Co-Owner."""
    if not user or not guild:
        return False
    return user.id == guild.owner_id or user.id in BOT_OWNER_IDS


# =============================================================================
# II. DECORATOR / MIDDLEWARE KHÓA CỨNG LỆNH NGUY HIỂM (CHỈ CHỦ SERVER)
# =============================================================================
def owner_only_strict():
    """
    Decorator khóa cứng lệnh nguy hiểm cho Prefix Commands (@commands.command).
    Chỉ duy nhất Chủ Server (guild.owner_id) được phép thực thi.
    """
    async def predicate(ctx: commands.Context) -> bool:
        if not ctx.guild:
            raise commands.CheckFailure("❌ Lệnh này chỉ có thể sử dụng trong máy chủ (Server)!")
        if not is_strict_guild_owner(ctx.author, ctx.guild):
            embed = discord.Embed(
                title="🛑 TRUY CẬP BỊ TỪ CHỐI (OWNER-STRICT LOCK)",
                description=(
                    f"Lệnh `{ctx.command.qualified_name}` là **lệnh cấp độ tối mật/nguy hiểm**.\n"
                    f"Chỉ duy nhất **Chủ Sở Hữu Máy Chủ (<@{ctx.guild.owner_id}>)** mới có quyền thực thi!"
                ),
                color=COLOR_DANGER,
                timestamp=datetime.now(VN_TZ),
            )
            await ctx.reply(embed=embed, mention_author=False)
            return False
        return True
    return commands.check(predicate)


def slash_owner_only_strict():
    """
    Decorator khóa cứng lệnh nguy hiểm/bí mật cho Slash Commands (@app_commands.command).
    Chỉ duy nhất Chủ Server (guild.owner_id) được phép thực thi.
    """
    async def predicate(interaction: discord.Interaction) -> bool:
        if not interaction.guild:
            await interaction.response.send_message(
                "❌ Lệnh này chỉ hoạt động trong máy chủ (Server)!", ephemeral=True
            )
            return False
        if not is_strict_guild_owner(interaction.user, interaction.guild):
            embed = discord.Embed(
                title="🛑 QUYỀN HẠN TỐI MẬT — CHỈ DÀNH CHO CHỦ SERVER",
                description=(
                    f"❌ Mọi Quản trị viên (kể cả `Administrator`) đều **không có quyền** gọi lệnh này.\n"
                    f"👑 Chỉ duy nhất **Chủ Server (<@{interaction.guild.owner_id}>)** mới được phép sử dụng!"
                ),
                color=COLOR_DANGER,
                timestamp=datetime.now(VN_TZ),
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return False
        return True
    return app_commands.check(predicate)


# =============================================================================
# III. HỆ THỐNG XUẤT HTML TRANSCRIPT & XỬ LÝ ĐÓNG TICKET (MODULE 2)
# =============================================================================
def extract_ticket_opener_id(channel: discord.TextChannel) -> Optional[int]:
    """
    Trích xuất chính xác ID của người mở Ticket theo 4 lớp ưu tiên:
    1. Từ config/config.json (active_tickets)
    2. Từ channel.topic (ví dụ: 'Ticket của User (123456789012345678)')
    3. Từ bảng pending_payments trong SQLite bot_data.db
    4. Từ PermissionOverwrites của kênh (thành viên cụ thể có view_channel=True)
    """
    cfg = load_system_config()
    ticket_info = cfg["tickets"]["active_tickets"].get(str(channel.id))
    if ticket_info and ticket_info.get("opener_id"):
        return int(ticket_info["opener_id"])

    # Lớp 2: Quét từ channel.topic
    if channel.topic:
        m = re.search(r"\((\d{15,21})\)", channel.topic)
        if m:
            return int(m.group(1))

    # Lớp 3: Quét từ SQLite pending_payments
    try:
        conn = sqlite3.connect(DB_PATH)
        row = conn.execute(
            "SELECT user_id FROM pending_payments WHERE channel_id = ? ORDER BY id DESC LIMIT 1",
            (channel.id,),
        ).fetchone()
        conn.close()
        if row and row[0]:
            return int(row[0])
    except Exception:
        pass

    # Lớp 4: Quét từ PermissionOverwrites của kênh
    for target, overwrite in channel.overwrites.items():
        if isinstance(target, discord.Member) and not target.bot:
            if overwrite.view_channel is True and target.id != channel.guild.owner_id:
                return target.id

    return None


async def generate_discord_html_transcript(
    channel: discord.TextChannel,
    closed_by: discord.abc.User,
    reason: str = "Hoàn tất hỗ trợ giao dịch",
    opener_user: Optional[discord.abc.User] = None,
) -> Tuple[bytes, int]:
    """
    Quét toàn bộ lịch sử tin nhắn trong kênh Ticket từ cũ đến mới và tạo file HTML
    hoàn chỉnh với CSS Dark Mode chuẩn Discord (Avatar, Tên, Badge, Nội dung, Ảnh, File, Embeds).
    """
    messages: List[discord.Message] = []
    try:
        messages = [msg async for msg in channel.history(limit=None, oldest_first=True)]
    except Exception as e:
        print(f"⚠️ [Transcript] Lỗi đọc lịch sử kênh #{channel.name}: {e}")

    guild_name = html.escape(channel.guild.name)
    guild_icon = channel.guild.icon.url if channel.guild.icon else "https://cdn.discordapp.com/embed/avatars/0.png"
    ch_name = html.escape(channel.name)
    opener_str = html.escape(f"{opener_user.display_name} (@{opener_user.name} - ID: {opener_user.id})") if opener_user else "Không xác định"
    closer_str = html.escape(f"{closed_by.display_name} (@{closed_by.name} - ID: {closed_by.id})")
    reason_str = html.escape(reason or "Không có lý do cụ thể")
    export_time = datetime.now(VN_TZ).strftime("%H:%M:%S — %d/%m/%Y")

    css_styles = """
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            background-color: #313338;
            color: #dbdee1;
            font-family: 'gg sans', 'Noto Sans', 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            font-size: 15px;
            line-height: 1.45;
            padding: 0;
        }
        .header-banner {
            background-color: #2b2d31;
            border-bottom: 2px solid #1e1f22;
            padding: 24px 32px;
            display: flex;
            align-items: center;
            gap: 18px;
        }
        .guild-icon {
            width: 64px;
            height: 64px;
            border-radius: 50%;
            object-fit: cover;
            border: 2px solid #5865f2;
        }
        .header-info h1 {
            color: #ffffff;
            font-size: 22px;
            margin-bottom: 6px;
        }
        .meta-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
            gap: 8px 24px;
            margin-top: 10px;
            font-size: 13.5px;
            color: #b5bac1;
        }
        .meta-item strong { color: #f2f3f5; }
        .chat-container {
            padding: 20px 32px;
            max-width: 1150px;
            margin: 0 auto;
        }
        .msg-row {
            display: flex;
            gap: 16px;
            padding: 10px 12px;
            border-radius: 6px;
            transition: background 0.1s;
        }
        .msg-row:hover { background-color: #2e3035; }
        .avatar {
            width: 42px;
            height: 42px;
            border-radius: 50%;
            flex-shrink: 0;
            object-fit: cover;
            margin-top: 2px;
        }
        .msg-body { flex: 1; min-width: 0; }
        .msg-header {
            display: flex;
            align-items: baseline;
            gap: 8px;
            margin-bottom: 4px;
        }
        .author-name {
            font-weight: 600;
            color: #f2f3f5;
            font-size: 15.5px;
        }
        .author-owner { color: #f1c40f; }
        .bot-badge {
            background-color: #5865f2;
            color: #ffffff;
            font-size: 10px;
            font-weight: 700;
            padding: 1px 5px;
            border-radius: 4px;
            text-transform: uppercase;
        }
        .timestamp {
            color: #949ba4;
            font-size: 12px;
        }
        .msg-content {
            color: #dbdee1;
            white-space: pre-wrap;
            word-wrap: break-word;
        }
        .attachment-box {
            margin-top: 8px;
        }
        .attachment-img {
            max-width: 420px;
            max-height: 320px;
            border-radius: 8px;
            border: 1px solid #1e1f22;
            display: block;
            margin-top: 4px;
        }
        .attachment-link {
            display: inline-block;
            background: #2b2d31;
            border: 1px solid #1e1f22;
            padding: 8px 14px;
            border-radius: 6px;
            color: #00a8fc;
            text-decoration: none;
            font-size: 13.5px;
            margin-top: 4px;
        }
        .embed-card {
            background-color: #2b2d31;
            border-left: 4px solid #5865f2;
            border-radius: 4px;
            padding: 12px 16px;
            margin-top: 8px;
            max-width: 560px;
        }
        .embed-title {
            color: #ffffff;
            font-weight: 700;
            font-size: 15px;
            margin-bottom: 6px;
        }
        .embed-desc {
            color: #dcddde;
            font-size: 14px;
            white-space: pre-wrap;
            word-wrap: break-word;
        }
        .embed-field {
            margin-top: 8px;
        }
        .embed-field-name {
            color: #f2f3f5;
            font-weight: 600;
            font-size: 13.5px;
        }
        .embed-field-val {
            color: #b5bac1;
            font-size: 13.5px;
            white-space: pre-wrap;
        }
        .embed-footer {
            color: #949ba4;
            font-size: 12px;
            margin-top: 8px;
            border-top: 1px solid #383a40;
            padding-top: 6px;
        }
        .footer-note {
            text-align: center;
            padding: 28px;
            color: #949ba4;
            font-size: 13px;
            border-top: 1px solid #2b2d31;
            margin-top: 30px;
        }
    """

    html_parts = [
        "<!DOCTYPE html>",
        "<html lang='vi'>",
        "<head>",
        "<meta charset='UTF-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1.0'>",
        f"<title>Transcript #{ch_name} - {guild_name}</title>",
        f"<style>{css_styles}</style>",
        "</head>",
        "<body>",
        "<div class='header-banner'>",
        f"  <img class='guild-icon' src='{html.escape(guild_icon)}' alt='Server Icon'>",
        "  <div class='header-info' style='flex:1'>",
        f"    <h1>🪽 Lịch Sử Giao Dịch & Hỗ Trợ Ticket: #{ch_name}</h1>",
        "    <div class='meta-grid'>",
        f"      <div class='meta-item'><strong>Máy chủ:</strong> {guild_name}</div>",
        f"      <div class='meta-item'><strong>Người mở Ticket:</strong> {opener_str}</div>",
        f"      <div class='meta-item'><strong>Người đóng Ticket:</strong> {closer_str}</div>",
        f"      <div class='meta-item'><strong>Lý do đóng:</strong> {reason_str}</div>",
        f"      <div class='meta-item'><strong>Tổng số tin nhắn:</strong> {len(messages)} tin nhắn</div>",
        f"      <div class='meta-item'><strong>Thời gian xuất:</strong> {export_time} (GMT+7)</div>",
        "    </div>",
        "  </div>",
        "</div>",
        "<div class='chat-container'>",
    ]

    for m in messages:
        avatar_url = m.author.display_avatar.url if m.author.display_avatar else "https://cdn.discordapp.com/embed/avatars/0.png"
        author_disp = html.escape(m.author.display_name)
        author_tag = html.escape(f"@{m.author.name}")
        t_str = m.created_at.astimezone(VN_TZ).strftime("%d/%m/%Y %H:%M:%S")
        is_owner_msg = (m.author.id == channel.guild.owner_id or m.author.id in BOT_OWNER_IDS)
        name_cls = "author-name author-owner" if is_owner_msg else "author-name"
        bot_badge_html = "<span class='bot-badge'>BOT</span>" if m.author.bot else ""

        content_escaped = html.escape(m.content or "")

        html_parts.append("<div class='msg-row'>")
        html_parts.append(f"  <img class='avatar' src='{html.escape(avatar_url)}' alt='Avatar'>")
        html_parts.append("  <div class='msg-body'>")
        html_parts.append(
            f"    <div class='msg-header'>"
            f"<span class='{name_cls}' title='{author_tag}'>{author_disp}</span>"
            f"{bot_badge_html}"
            f"<span class='timestamp'>{t_str}</span>"
            f"</div>"
        )
        if content_escaped:
            html_parts.append(f"    <div class='msg-content'>{content_escaped}</div>")

        # Hiển thị Attachments (Hình ảnh hoặc File đính kèm)
        for att in m.attachments:
            att_url = html.escape(att.url)
            att_name = html.escape(att.filename)
            ctype = (att.content_type or "").lower()
            if ctype.startswith("image/"):
                html_parts.append(
                    f"    <div class='attachment-box'>"
                    f"<a href='{att_url}' target='_blank'><img class='attachment-img' src='{att_url}' alt='{att_name}'></a>"
                    f"</div>"
                )
            else:
                html_parts.append(
                    f"    <div class='attachment-box'>"
                    f"<a class='attachment-link' href='{att_url}' target='_blank'>📎 Tải tệp đính kèm: {att_name} ({att.size // 1024} KB)</a>"
                    f"</div>"
                )

        # Hiển thị Embeds
        for emb in m.embeds:
            border_hex = f"#{emb.color.value:06x}" if emb.color else "#5865f2"
            html_parts.append(f"    <div class='embed-card' style='border-left-color: {border_hex};'>")
            if emb.title:
                html_parts.append(f"      <div class='embed-title'>{html.escape(str(emb.title))}</div>")
            if emb.description:
                html_parts.append(f"      <div class='embed-desc'>{html.escape(str(emb.description))}</div>")
            for field in emb.fields:
                html_parts.append(
                    f"      <div class='embed-field'>"
                    f"<div class='embed-field-name'>{html.escape(str(field.name))}</div>"
                    f"<div class='embed-field-val'>{html.escape(str(field.value))}</div>"
                    f"</div>"
                )
            if emb.footer and emb.footer.text:
                html_parts.append(f"      <div class='embed-footer'>{html.escape(str(emb.footer.text))}</div>")
            html_parts.append("    </div>")

        html_parts.append("  </div>")
        html_parts.append("</div>")

    html_parts.append("</div>")
    html_parts.append(
        f"<div class='footer-note'>"
        f"Bản lưu trữ HTML Transcript được xuất tự động bởi hệ thống bảo mật {guild_name} • {export_time}"
        f"</div>"
    )
    html_parts.append("</body></html>")

    return "\n".join(html_parts).encode("utf-8"), len(messages)


async def execute_ticket_close_workflow(
    channel: discord.TextChannel,
    closed_by: discord.abc.User,
    reason: str = "Hoàn tất hỗ trợ giao dịch",
    bot: Optional[commands.Bot] = None,
) -> None:
    """
    Quy trình đóng Ticket chuẩn:
    1. Chống gọi trùng lặp trên cùng 1 kênh.
    2. Đếm ngược 5 giây & Xuất toàn bộ lịch sử tin nhắn ra HTML Transcript.
    3. Gửi DM (Embed tóm tắt + File .html) cho người mở Ticket (bắt lỗi Forbidden an toàn).
    4. Gửi Embed + File .html vào kênh Log Ticket đã cài đặt.
    5. Xóa kênh Ticket.
    """
    if channel.id in _closing_ticket_channels:
        return
    _closing_ticket_channels.add(channel.id)

    try:
        guild = channel.guild
        opener_id = extract_ticket_opener_id(channel)
        opener_user: Optional[discord.abc.User] = None
        if opener_id:
            opener_user = guild.get_member(opener_id)
            if not opener_user and bot:
                try:
                    opener_user = await bot.fetch_user(opener_id)
                except Exception:
                    opener_user = None

        # 1. Xuất file HTML Transcript
        transcript_bytes, msg_count = await generate_discord_html_transcript(
            channel=channel,
            closed_by=closed_by,
            reason=reason,
            opener_user=opener_user,
        )
        safe_ch_name = re.sub(r"[^a-zA-Z0-9_-]", "-", channel.name).strip("-") or f"ticket-{channel.id}"
        filename = f"transcript-{safe_ch_name}.html"
        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")

        summary_embed = discord.Embed(
            title=ornamental_title("TICKET TRANSCRIPT"),
            description=(
                f"{fmt_callout(f'Phiên hỗ trợ tại {guild.name} đã hoàn tất.', 'Toàn bộ lịch sử đã được lưu trữ trong tệp .html bên dưới.')}\n\n"
                f"{fmt_kv('🏷️', 'Tên Ticket', f'#{channel.name}')}\n"
                f"{fmt_kv('👤', 'Người mở', f'<@{opener_id}> (`{opener_id}`)' if opener_id else '`Không xác định`', code=False)}\n"
                f"{fmt_kv('🔒', 'Người đóng', f'{closed_by.mention} (`{closed_by.id}`)', code=False)}\n"
                f"{fmt_kv('📝', 'Lý do đóng', reason)}\n"
                f"{fmt_kv('💬', 'Tổng số tin nhắn', f'{msg_count} tin nhắn')}\n"
                f"{fmt_kv('🕒', 'Thời gian đóng', now_str)}\n\n"
                f"> *Tải tệp `.html` đính kèm và mở bằng trình duyệt để xem lại đầy đủ lịch sử cuộc trò chuyện.*"
            ),
            color=COLOR_DARK,
            timestamp=datetime.now(VN_TZ),
        )
        summary_embed.set_footer(text=f"{guild.name} - Uy Tín Tạo Nên Thương Hiệu • HTML Transcript")

        # 2. Gửi DM cho người mở Ticket (Bắt lỗi Forbidden / HTTPException an toàn)
        dm_status_text = "⚠️ Không xác định được người mở Ticket"
        if opener_user:
            try:
                dm_file = discord.File(io.BytesIO(transcript_bytes), filename=filename)
                await opener_user.send(embed=summary_embed, file=dm_file)
                dm_status_text = f"✅ Đã gửi file HTML qua DM cho <@{opener_user.id}>"
            except discord.Forbidden:
                dm_status_text = f"⚠️ Không thể gửi DM cho <@{opener_user.id}> (Người dùng khóa tin nhắn riêng)"
            except Exception as e:
                dm_status_text = f"⚠️ Lỗi gửi DM cho <@{opener_user.id}>: `{e}`"

        # 3. Gửi vào kênh Log Ticket đã cài đặt (báo lỗi rõ ràng, không nuốt lỗi im lặng)
        log_channel = await resolve_ticket_log_channel(guild)
        log_sent = False
        log_error = ""

        if log_channel:
            try:
                log_embed = summary_embed.copy()
                log_embed.add_field(name="📩 Trạng thái gửi DM Khách hàng", value=dm_status_text, inline=False)
                log_file = discord.File(io.BytesIO(transcript_bytes), filename=filename)
                await log_channel.send(embed=log_embed, file=log_file)
                log_sent = True
            except discord.Forbidden:
                log_error = f"Bot thiếu quyền Gửi tin nhắn / Đính kèm file trong #{log_channel.name}"
            except Exception as e:
                log_error = f"Lỗi gửi vào #{log_channel.name}: {e}"
        else:
            log_error = "Server chưa cài kênh Log Ticket (dùng /ticketlog hoặc Dashboard để cài)"

        if not log_sent:
            print(f"⚠️ [Ticket Log] {log_error}")
            # Dự phòng: gửi bản transcript cho người đóng ticket để không mất lịch sử
            try:
                fallback_file = discord.File(io.BytesIO(transcript_bytes), filename=filename)
                await closed_by.send(
                    content=f"⚠️ **Không gửi được transcript vào kênh Log:** {log_error}\n📎 Đây là bản lưu dự phòng của `#{channel.name}`:",
                    file=fallback_file,
                )
            except Exception:
                try:
                    await channel.send(f"⚠️ **Không gửi được transcript vào kênh Log:** {log_error}")
                except Exception:
                    pass

        # Xóa khỏi danh sách active_tickets trong config.json
        cfg = load_system_config()
        if str(channel.id) in cfg["tickets"]["active_tickets"]:
            del cfg["tickets"]["active_tickets"][str(channel.id)]
            save_system_config(cfg)

        # 4. Đếm ngược 5 giây rồi xóa kênh
        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"Ticket đóng bởi {closed_by} | Lý do: {reason}")
        except Exception as e:
            print(f"⚠️ [Ticket Close] Không thể xóa kênh #{channel.name}: {e}")
    finally:
        _closing_ticket_channels.discard(channel.id)


# =============================================================================
# IV. PERSISTENT VIEWS CHO TICKET (CLOSE REQUEST & CONFIRMATION)
# =============================================================================
class TicketCloseReasonModal(ui.Modal, title="🔔 Yêu Cầu Đóng Ticket"):
    reason_input = ui.TextInput(
        label="Lý do yêu cầu đóng Ticket",
        placeholder="VD: Đã bàn giao xong tài khoản và hướng dẫn bảo hành đầy đủ...",
        default="Đã hoàn tất hỗ trợ giao dịch / Bàn giao thành công",
        required=True,
        max_length=250,
    )

    async def on_submit(self, interaction: discord.Interaction):
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("❌ Chỉ sử dụng được trong kênh Ticket!", ephemeral=True)

        reason = self.reason_input.value.strip()
        await send_close_request_prompt(
            channel=channel,
            requester=interaction.user,
            reason=reason,
            interaction=interaction,
        )


async def send_close_request_prompt(
    channel: discord.TextChannel,
    requester: discord.abc.User,
    reason: str,
    interaction: Optional[discord.Interaction] = None,
) -> None:
    """Gửi bảng xác nhận Yêu cầu đóng Ticket và tag người mở Ticket."""
    opener_id = extract_ticket_opener_id(channel)
    mention_target = f"<@{opener_id}>" if opener_id else "Quý khách"

    embed = discord.Embed(
        title=ornamental_title("YÊU CẦU ĐÓNG TICKET"),
        description=(
            f"{fmt_callout(f'{requester.mention} gửi yêu cầu đóng phòng hỗ trợ này.', 'Vui lòng xác nhận để lưu HTML Transcript và đóng kênh.')}\n\n"
            f"{fmt_kv('👤', 'Người mở Ticket', mention_target, code=False)}\n"
            f"{fmt_kv('📝', 'Lý do đóng', reason)}\n\n"
            f"• Bấm **`✅ Đồng Ý Đóng & Xuất HTML`** để hoàn tất & lưu lịch sử.\n"
            f"• Bấm **`❌ Hủy Bỏ`** nếu bạn vẫn cần hỗ trợ thêm."
        ),
        color=COLOR_DARK,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_footer(text=f"{channel.guild.name} - Yêu cầu bởi {requester.display_name}")

    content_ping = f"📩 {mention_target} | Vui lòng xác nhận yêu cầu đóng Ticket!"
    view = TicketCloseConfirmView()

    if interaction:
        if interaction.response.is_done():
            await interaction.followup.send(content=content_ping, embed=embed, view=view)
        else:
            await interaction.response.send_message(content=content_ping, embed=embed, view=view)
    else:
        await channel.send(content=content_ping, embed=embed, view=view)

    # Ghi log sự kiện Yêu cầu đóng vào kênh Log Ticket (nếu có)
    log_ch = await resolve_ticket_log_channel(channel.guild)
    if log_ch:
        try:
            req_log_embed = discord.Embed(
                title=ornamental_title("YÊU CẦU ĐÓNG TICKET"),
                description=(
                    f"{fmt_kv('🏷️', 'Kênh', f'{channel.mention} (`#{channel.name}`)', code=False)}\n"
                    f"{fmt_kv('👤', 'Người yêu cầu', f'{requester.mention} (`{requester.id}`)', code=False)}\n"
                    f"{fmt_kv('👥', 'Khách hàng', mention_target, code=False)}\n"
                    f"{fmt_kv('📝', 'Lý do', reason)}"
                ),
                color=COLOR_DARK,
                timestamp=datetime.now(VN_TZ),
            )
            req_log_embed.set_footer(text=f"{channel.guild.name} - Ticket Close Request")
            await log_ch.send(embed=req_log_embed)
        except Exception:
            pass


class TicketCloseConfirmView(ui.View):
    """
    Persistent View xác nhận đóng Ticket (Hoạt động bền bỉ ngay cả sau khi Bot khởi động lại).
    """
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="✅ Đồng Ý Đóng & Xuất HTML",
        style=discord.ButtonStyle.danger,
        custom_id="ticket:confirm_close",
        row=0,
    )
    async def confirm_close_btn(self, interaction: discord.Interaction, button: ui.Button):
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("❌ Kênh không hợp lệ!", ephemeral=True)

        if channel.id in _closing_ticket_channels:
            return await interaction.response.send_message(
                "⏳ Ticket này đang trong quá trình xuất Transcript và đóng...", ephemeral=True
            )

        # Trích xuất lý do từ Embed của bảng xác nhận (nếu có)
        reason = "Khách hàng / Quản trị viên đã xác nhận đồng ý đóng Ticket"
        if interaction.message and interaction.message.embeds:
            desc = interaction.message.embeds[0].description or ""
            m_reason = re.search(r"\*\*Lý do đóng:\*\*\s*`([^`]+)`", desc)
            if m_reason:
                reason = m_reason.group(1)

        # Vô hiệu hóa các nút để tránh bấm nhiều lần
        for child in self.children:
            if isinstance(child, ui.Button):
                child.disabled = True
        try:
            await interaction.response.edit_message(view=self)
        except Exception:
            pass

        await channel.send(
            f"✅ **{interaction.user.mention} đã xác nhận đóng Ticket!**\n"
            f"⏳ *Đang xuất lịch sử trò chuyện ra file `.html` (gửi DM + lưu Log) và xóa kênh sau **5 giây**...*"
        )
        await execute_ticket_close_workflow(
            channel=channel,
            closed_by=interaction.user,
            reason=reason,
            bot=interaction.client,
        )

    @ui.button(
        label="❌ Hủy Bỏ (Giữ Kênh Mở)",
        style=discord.ButtonStyle.secondary,
        custom_id="ticket:cancel_close",
        row=0,
    )
    async def cancel_close_btn(self, interaction: discord.Interaction, button: ui.Button):
        for child in self.children:
            if isinstance(child, ui.Button):
                child.disabled = True

        cancel_embed = discord.Embed(
            title=ornamental_title("ĐÃ HỦY YÊU CẦU ĐÓNG"),
            description=fmt_callout(
                f"Yêu cầu đóng Ticket đã được hủy bởi {interaction.user.mention}.",
                "Kênh Ticket vẫn tiếp tục mở để hỗ trợ quý khách!",
            ),
            color=COLOR_DARK,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.response.edit_message(content=None, embed=cancel_embed, view=self)


# =============================================================================
# V. COG CHÍNH: SECURITY, TICKET & OWNER-ONLY SECRET CHANNEL
# =============================================================================
class SecurityTicketSecretCog(commands.Cog):
    """
    Quản lý 3 Module bảo mật và vận hành trọng yếu:
    - Module 1: Chống Raid & Nuke (Anti-Bot Add, Anti-Mass Ban + Auto-Unban).
    - Module 2: Hệ thống Ticket nâng cao (Close Request, HTML Transcript, Dynamic Log).
    - Module 3: Kênh Bí Mật Độc Quyền Chủ Server (Owner-Only Secret Channel + Anti-Bypass).
    """

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # Bộ đếm Sliding Window cho Anti-Mass Ban:
        # key: (guild_id, executor_id) -> deque[(timestamp, banned_user_obj)]
        self.mass_ban_tracker: Dict[Tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=25))

    async def cog_load(self):
        """Đăng ký Persistent Views khi nạp Cog để hoạt động xuyên suốt sau khi khởi động lại."""
        self.bot.add_view(TicketCloseConfirmView())
        print("🛡️ [SECURITY & TICKET & SECRET] Đã kích hoạt Persistent Views & Anti-Nuke Guard!")

    # =========================================================================
    # TIỆN ÍCH CẢNH BÁO KHẨN CẤP & GỠ QUYỀN QUẢN TRỊ (STRIP ROLES)
    # =========================================================================
    async def strip_dangerous_roles(
        self,
        guild: discord.Guild,
        member: discord.Member,
        reason: str,
    ) -> List[str]:
        """
        Gỡ bỏ lập tức toàn bộ các Role có quyền quản trị nguy hiểm khỏi thành viên vi phạm.
        Nếu một Role không thể gỡ (do cao hơn Role của Bot), cố gắng thu hồi quyền của Role đó.
        """
        stripped_role_names: List[str] = []
        roles_to_remove: List[discord.Role] = []

        for role in member.roles:
            if role == guild.default_role:
                continue
            perms = role.permissions
            is_dangerous = any([
                perms.administrator,
                perms.ban_members,
                perms.kick_members,
                perms.manage_guild,
                perms.manage_roles,
                perms.manage_channels,
                perms.manage_webhooks,
            ])
            if is_dangerous:
                if guild.me and role < guild.me.top_role and not role.managed:
                    roles_to_remove.append(role)
                    stripped_role_names.append(role.name)

        if roles_to_remove:
            try:
                await member.remove_roles(*roles_to_remove, reason=reason)
            except discord.HTTPException as e:
                print(f"⚠️ [Strip Roles] Không thể gỡ một số role của {member}: {e}")

        return stripped_role_names

    async def send_security_alert(
        self,
        guild: discord.Guild,
        embed: discord.Embed,
    ) -> None:
        """
        Gửi cảnh báo bảo mật khẩn cấp vào:
        1. Kênh Log Bảo Mật (hoặc kênh Log Ticket / Audit Log)
        2. Tin nhắn riêng (DM) trực tiếp cho Chủ Server (guild.owner)
        """
        cfg = load_system_config()
        sec_ch_id = cfg["security"]["security_log_channels"].get(str(guild.id), 0)
        if not sec_ch_id:
            sec_ch_id = get_ticket_log_channel_id(guild.id)

        log_ch = guild.get_channel(int(sec_ch_id)) if sec_ch_id else None
        if not log_ch:
            for ch in guild.text_channels:
                if any(k in ch.name.lower() for k in ["security", "anti-nuke", "audit", "ticket-logs", "log"]):
                    log_ch = ch
                    break

        if log_ch:
            try:
                await log_ch.send(content=f"🚨 **CẢNH BÁO BẢO MẬT KHẨN CẤP** | <@{guild.owner_id}>", embed=embed)
            except Exception as e:
                print(f"⚠️ [Security Alert] Lỗi gửi vào kênh log #{log_ch.name}: {e}")

        # Gửi DM cho Chủ Server
        owner = guild.owner
        if not owner:
            try:
                owner = await self.bot.fetch_user(guild.owner_id)
            except Exception:
                owner = None

        if owner:
            try:
                await owner.send(embed=embed)
            except Exception:
                pass

    # =========================================================================
    # MODULE 1.1: CHẶN THÊM BOT TRÁI PHÉP (ANTI-BOT ADD)
    # =========================================================================
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """
        Lắng nghe tài khoản mới vào server.
        Nếu là Bot (member.bot == True):
          - Kiểm tra Audit Log (AuditLogAction.bot_add).
          - Chỉ duy nhất Chủ Server (guild.owner_id) mới được phép thêm Bot.
          - Nếu người thêm KHÔNG phải Chủ Server:
            + Chỉ Kick con bot vừa được thêm ra khỏi server.
            + KHÔNG ban, KHÔNG hạ role, KHÔNG kick người đã thêm bot.
            + Chỉ gửi thông báo riêng vào DM của Chủ Server.
        """
        if not member.bot:
            return

        guild = member.guild
        cfg = load_system_config()
        if not cfg["security"].get("anti_bot_add", True):
            return

        # Chờ ngắn 0.8s để Discord Audit Log ghi nhận mục bot_add
        await asyncio.sleep(0.8)

        inviter: Optional[discord.abc.User] = None
        try:
            async for entry in guild.audit_logs(limit=6, action=discord.AuditLogAction.bot_add):
                if entry.target and entry.target.id == member.id:
                    age = (datetime.now(timezone.utc) - entry.created_at).total_seconds()
                    if age <= 45:
                        inviter = entry.user
                        break
        except discord.Forbidden:
            print(f"⚠️ [Anti-Bot Add] Bot thiếu quyền View Audit Log tại server {guild.name}!")
        except Exception as e:
            print(f"⚠️ [Anti-Bot Add] Lỗi truy xuất Audit Log: {e}")

        # Nếu người thêm chính là Chủ Server -> Hợp lệ, cho phép
        if inviter and is_strict_guild_owner(inviter, guild):
            return

        # Nếu KHÔNG phải Chủ Server -> Kick con bot vừa thêm ra khỏi server (Không phạt người thêm)
        bot_handled_str = "Chưa xử lý (Thiếu quyền Kick)"
        try:
            await guild.kick(member, reason="Bot được thêm bởi người không phải Chủ Server")
            bot_handled_str = "Đã Kick Bot đó ra khỏi Server"
        except Exception as e:
            bot_handled_str = f"Không thể Kick Bot (Lỗi: {e})"

        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        dm_embed = discord.Embed(
            title="THÔNG BÁO: CÓ NGƯỜI THÊM BOT VÀO SERVER",
            description=(
                f"Một quản lý/thành viên không phải Chủ Server vừa thêm Bot vào **{guild.name}**.\n\n"
                f"**Bot vừa thêm:** {member.mention} (`{member.name}` • ID: `{member.id}`)\n"
                f"**Người thêm:** {f'{inviter.mention} (`{inviter.name}` • ID: `{inviter.id}`)' if inviter else '`Không rõ (Audit Log ẩn)`'}\n"
                f"**Xử lý Bot:** `{bot_handled_str}`\n"
                f"**Xử lý người thêm:** `Giữ nguyên Role (Chỉ báo cáo DM cho Chủ Server)`\n"
                f"**Thời gian:** `{now_str}`"
            ),
            color=COLOR_DARK,
        )
        dm_embed.set_footer(text=f"{guild.name} • Bảo mật Chủ Server")

        # Chỉ gửi thông báo vào DM của Chủ Server
        owner = guild.owner
        if not owner:
            try:
                owner = await self.bot.fetch_user(guild.owner_id)
            except Exception:
                owner = None

        if owner:
            try:
                await owner.send(embed=dm_embed)
            except Exception as e:
                print(f"⚠️ [Anti-Bot Add] Không thể gửi DM cho Chủ Server {guild.owner_id}: {e}")

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        """
        Kiểm tra quyền mời Bot vào Server mới (chỉ chặn khi BLOCK_NON_OWNER_BOT_INVITE=1 hoặc bật qua .antibot).
        Mặc định cho phép mời Bot vào Cơ sở 2 / Server mới không bị tự động rời.
        """
        cfg = load_system_config()
        allowed_guilds = [int(x) for x in cfg["security"].get("allowed_guilds", []) if str(x).isdigit()]

        await asyncio.sleep(0.8)
        inviter: Optional[discord.abc.User] = None
        try:
            async for entry in guild.audit_logs(limit=5, action=discord.AuditLogAction.bot_add):
                if entry.target and entry.target.id == self.bot.user.id:
                    inviter = entry.user
                    break
        except Exception:
            pass

        is_authorized = (
            guild.owner_id in BOT_OWNER_IDS
            or (inviter and inviter.id in BOT_OWNER_IDS)
            or guild.id in allowed_guilds
            or any(guild.get_member(oid) is not None for oid in BOT_OWNER_IDS)
        )

        block_non_owner_invite = cfg["security"].get(
            "block_non_owner_bot_invite", DEFAULT_BLOCK_NON_OWNER_BOT_INVITE
        )

        owner_user = self.bot.get_user(PRIMARY_BOT_OWNER_ID)
        if not owner_user:
            try:
                owner_user = await self.bot.fetch_user(PRIMARY_BOT_OWNER_ID)
            except Exception:
                owner_user = None

        if not is_authorized and block_non_owner_invite:
            if owner_user:
                try:
                    dm_embed = discord.Embed(
                        title="🚫 PHÁT HIỆN NGƯỜI LẠ TỰ Ý ADD BOT VÀO SERVER KHÁC!",
                        description=(
                            f"Một người **không phải Owner** vừa thêm Bot của bạn vào máy chủ lạ!\n\n"
                            f"┃ 🏠 **Tên Server:** `{guild.name}` (`{guild.id}`)\n"
                            f"┃ 👑 **Chủ Server đó:** <@{guild.owner_id}> (`{guild.owner_id}`)\n"
                            f"┃ 👤 **Người thêm Bot:** {f'{inviter.mention} (`{inviter.name}` - `{inviter.id}`)' if inviter else '`Không rõ`'}\n"
                            f"┃ 👥 **Số thành viên:** `{guild.member_count}`\n"
                            f"┃ 🛡️ **Hành động tự động:** ✅ **Bot đã tự động rời khỏi Server đó ngay lập tức!**\n\n"
                            f"💡 *Nếu đây là Server khách hàng bạn muốn cho phép, hãy gõ `>allowserver {guild.id}` rồi mời lại.*"
                        ),
                        color=COLOR_DANGER,
                        timestamp=datetime.now(VN_TZ),
                    )
                    await owner_user.send(embed=dm_embed)
                except Exception:
                    pass
            try:
                await guild.leave()
            except Exception:
                pass

    @commands.command(name="antibot", aliases=["chanbot", "antiaddbot"])
    @owner_only_strict()
    async def prefix_antibot_config(self, ctx: commands.Context, mode: str = "status"):
        """
        [Chỉ Chủ Server] Xem hoặc cấu hình chế độ Chặn Quản lý tự ý Add Bot lạ vào Server:
        .antibot [status | on | off | ban | kick | invite_on | invite_off]
        """
        cfg = load_system_config()
        sec = cfg["security"]
        m = mode.strip().lower()

        if m in ("on", "bat", "enable"):
            sec["anti_bot_add"] = True
            save_system_config(cfg)
        elif m in ("off", "tat", "disable"):
            sec["anti_bot_add"] = False
            save_system_config(cfg)
        elif m in ("ban", "kick"):
            sec["anti_bot_add"] = True
            sec["bot_action"] = m
            save_system_config(cfg)
        elif m in ("invite_on", "blockinvite_on", "lockinvite"):
            sec["block_non_owner_bot_invite"] = True
            save_system_config(cfg)
        elif m in ("invite_off", "blockinvite_off", "unlockinvite"):
            sec["block_non_owner_bot_invite"] = False
            save_system_config(cfg)

        block_invite_active = sec.get("block_non_owner_bot_invite", DEFAULT_BLOCK_NON_OWNER_BOT_INVITE)
        embed = discord.Embed(
            title=ornamental_title("CẤU HÌNH ANTI-BOT GUARD"),
            description=(
                f"{fmt_kv('🛡️', 'Chặn thêm Bot lạ vào Server', 'Đang bật' if sec.get('anti_bot_add', True) else 'Đang tắt')}\n"
                f"{fmt_kv('⚡', 'Xử lý Bot vừa được thêm', 'Kick ra khỏi Server')}\n"
                f"{fmt_kv('👤', 'Xử lý người thêm', 'Giữ nguyên Role (Chỉ báo DM Chủ Server)')}\n"
                f"{fmt_kv('🔒', 'Chặn mời Bot sang Server lạ', 'Đang bật (Tự động thoát & báo DM)' if block_invite_active else 'Đang tắt (Cho phép đa Server)')}\n\n"
                f"**Cách dùng:**\n"
                f"• `.antibot on` / `.antibot off` : Bật / Tắt chặn thêm Bot lạ\n"
                f"• `.antibot invite_on` / `.antibot invite_off` : Bật / Tắt tự thoát server lạ\n"
                f"• `.allowserver <guild_id>` : Cho phép Bot hoạt động ở 1 Server cụ thể"
            ),
            color=COLOR_DARK,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @commands.command(name="allowserver", aliases=["whitelistserver", "chophepserver"])
    @owner_only_strict()
    async def prefix_allow_server(self, ctx: commands.Context, guild_id: int):
        """[Chỉ Chủ Bot] Cho phép Bot ở lại một Server cụ thể (VD: Server khách thuê AutoBoost)."""
        cfg = load_system_config()
        allowed = cfg["security"].setdefault("allowed_guilds", [])
        if guild_id not in allowed:
            allowed.append(guild_id)
            save_system_config(cfg)
            await ctx.reply(f"✅ Đã thêm Server ID `{guild_id}` vào danh sách cho phép mời Bot!", mention_author=False)
        else:
            allowed.remove(guild_id)
            save_system_config(cfg)
            await ctx.reply(f"🗑️ Đã gỡ Server ID `{guild_id}` khỏi danh sách cho phép!", mention_author=False)

    # =========================================================================
    # MODULE 1.2: CHỐNG BAN HÀNG LOẠT & TỰ ĐỘNG UNBAN (ANTI-MASS BAN)
    # =========================================================================
    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        """
        Giám sát sự kiện Ban thành viên qua Audit Log với thuật toán Sliding Window.
        Nếu một Quản trị viên (không phải Owner và không phải Bot) ban vượt quá ngưỡng
        (mặc định: 3 người trong 10 giây):
          - Gỡ toàn bộ Role quản trị (hoặc Ban thẳng kẻ tấn công).
          - Tự động Unban toàn bộ các thành viên vừa bị người đó ban trong đợt tấn công.
          - Gửi cảnh báo khẩn cấp cho Chủ Server và kênh Log.
        """
        cfg = load_system_config()
        sec_cfg = cfg["security"]
        if not sec_cfg.get("anti_mass_ban", True):
            return

        # Chờ ngắn 0.6s để Audit Log của Discord cập nhật
        await asyncio.sleep(0.6)

        executor: Optional[discord.abc.User] = None
        try:
            async for entry in guild.audit_logs(limit=6, action=discord.AuditLogAction.ban):
                if entry.target and entry.target.id == user.id:
                    age = (datetime.now(timezone.utc) - entry.created_at).total_seconds()
                    if age <= 30:
                        executor = entry.user
                        break
        except Exception as e:
            print(f"⚠️ [Anti-Mass Ban] Lỗi đọc Audit Log: {e}")
            return

        if not executor:
            return
        # Miễn trừ cho chính Bot và Chủ Server
        if executor.id == self.bot.user.id or is_strict_guild_owner(executor, guild):
            return

        threshold = int(sec_cfg.get("mass_ban_threshold", 3))
        window_sec = float(sec_cfg.get("mass_ban_window_seconds", 10.0))
        now = time.time()

        key = (guild.id, executor.id)
        tracker = self.mass_ban_tracker[key]
        tracker.append((now, user))

        # Lọc các lần ban nằm trong cửa sổ trượt window_sec giây gần nhất
        recent_bans = [(ts, victim) for ts, victim in tracker if (now - ts) <= window_sec]
        self.mass_ban_tracker[key] = deque(recent_bans, maxlen=25)

        if len(recent_bans) >= threshold:
            # KÍCH HOẠT CHỐNG MASS BAN!
            victims_to_unban = [victim for _, victim in recent_bans]
            self.mass_ban_tracker[key].clear()

            executor_member = guild.get_member(executor.id)
            punish_mode = sec_cfg.get("mass_ban_punishment", "strip_roles").lower()
            punish_result_str = "Không tìm thấy thành viên trong Server"

            if executor_member:
                stripped = await self.strip_dangerous_roles(
                    guild,
                    executor_member,
                    reason=f"⛔ Anti-Mass Ban: Ban liên tiếp {len(victims_to_unban)} thành viên trong {window_sec}s",
                )
                role_txt = f"Đã gỡ {len(stripped)} Role quản trị ({', '.join(stripped[:5])})" if stripped else "Đã tước quyền quản trị"

                if punish_mode == "ban":
                    try:
                        await guild.ban(
                            executor_member,
                            reason=f"⛔ Anti-Mass Ban: Ban hàng loạt {len(victims_to_unban)} thành viên trong {window_sec}s",
                        )
                        punish_result_str = f"🔨 {role_txt} + **Đã Ban kẻ phá hoại**"
                    except Exception:
                        punish_result_str = f"🛡️ {role_txt}"
                else:
                    punish_result_str = f"🛡️ **{role_txt}**"

            # Tự động Unban toàn bộ các nạn nhân vừa bị ban trong đợt tấn công
            unbanned_list: List[str] = []
            if sec_cfg.get("auto_unban_victims", True):
                for victim in victims_to_unban:
                    try:
                        await guild.unban(
                            victim,
                            reason=f"🔄 Anti-Mass Ban Recovery: Khôi phục thành viên bị {executor} ban hàng loạt",
                        )
                        unbanned_list.append(f"`{victim.name}` (`{victim.id}`)")
                    except Exception:
                        pass

            unban_summary = ", ".join(unbanned_list) if unbanned_list else "Không có (Hoặc đã được gỡ ban)"

            alert_embed = discord.Embed(
                title="🚨 CẢNH BÁO KHẨN CẤP: CHẶN ĐỨNG TẤN CÔNG MASS BAN!",
                description=(
                    f"Hệ thống **Anti-Mass Ban** phát hiện một Quản trị viên đang thực hiện Ban hàng loạt vượt ngưỡng cho phép!\n\n"
                    f"┃ 👤 **Kẻ thực hiện:** {executor.mention} (`{executor.name}` — ID: `{executor.id}`)\n"
                    f"┃ ⚡ **Tốc độ vi phạm:** Ban `{len(victims_to_unban)}` thành viên trong vòng `{window_sec}s` (Ngưỡng: `{threshold}`)\n"
                    f"┃ ⚖️ **Biện pháp chế tài:** {punish_result_str}\n"
                    f"┃ 🔄 **Khôi phục (Auto-Unban):** Đã tự động Unban `{len(unbanned_list)}/{len(victims_to_unban)}` nạn nhân:\n"
                    f"┃ ➡️ {unban_summary}\n"
                    f"┃ 🕒 **Thời gian:** `{datetime.now(VN_TZ).strftime('%H:%M:%S %d/%m/%Y')}`"
                ),
                color=COLOR_DANGER,
                timestamp=datetime.now(VN_TZ),
            )
            alert_embed.set_footer(text=f"{guild.name} • Anti-Mass Ban & Auto Recovery")
            await self.send_security_alert(guild, alert_embed)

    # =========================================================================
    # MODULE 2: LỆNH QUẢN LÝ & CÀI ĐẶT KÊNH LOG TICKET ĐỘNG
    # =========================================================================
    @app_commands.command(
        name="ticket-setup-log",
        description="Cài đặt kênh nhận Log Ticket và lưu trữ file HTML Transcript tự động",
    )
    @app_commands.describe(channel="Chọn kênh Text để nhận Log đóng/mở Ticket và file HTML Transcript")
    async def slash_ticket_setup_log(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ):
        """Slash Command: Cài đặt kênh Log Ticket động (Chỉ Admin hoặc Chủ Server)."""
        if not interaction.guild:
            return await interaction.response.send_message("❌ Chỉ dùng trong Server!", ephemeral=True)

        is_admin = (
            is_strict_guild_owner(interaction.user, interaction.guild)
            or interaction.user.guild_permissions.administrator
        )
        if not is_admin:
            return await interaction.response.send_message(
                "❌ Chỉ **Chủ Server** hoặc **Administrator** mới có quyền cài đặt kênh Log Ticket!",
                ephemeral=True,
            )

        cfg = load_system_config()
        cfg["tickets"]["log_channels"][str(interaction.guild.id)] = channel.id
        save_system_config(cfg)
        sync_ticket_log_to_sqlite(interaction.guild.id, channel.id)

        embed = discord.Embed(
            title="✅ ĐÃ CÀI ĐẶT KÊNH LOG TICKET & HTML TRANSCRIPT",
            description=(
                f"Hệ thống đã cập nhật kênh lưu trữ lịch sử Ticket thành công!\n\n"
                f"┃ 📁 **Kênh Log mới:** {channel.mention} (`{channel.id}`)\n"
                f"┃ 👤 **Cài đặt bởi:** {interaction.user.mention}\n"
                f"┃ 💾 **Đồng bộ lưu trữ:** `config/config.json` & `bot_data.db`\n\n"
                f"✨ *Từ giờ, mọi sự kiện Mở Ticket, Yêu cầu đóng và File `.html` Transcript khi đóng Ticket sẽ tự động gửi về {channel.mention}!*"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.response.send_message(embed=embed)

    @commands.command(name="ticketlog", aliases=["setticketlog", "ticket-setup-log"])
    @commands.has_permissions(administrator=True)
    async def prefix_ticket_setup_log(self, ctx: commands.Context, channel: discord.TextChannel):
        """Prefix Command: >ticketlog #kênh — Cài đặt kênh Log Ticket động."""
        cfg = load_system_config()
        cfg["tickets"]["log_channels"][str(ctx.guild.id)] = channel.id
        save_system_config(cfg)
        sync_ticket_log_to_sqlite(ctx.guild.id, channel.id)

        embed = discord.Embed(
            title="✅ ĐÃ CẬP NHẬT KÊNH LOG TICKET",
            description=f"Mọi bản lưu trữ **HTML Transcript** và thông báo Ticket sẽ được gửi về {channel.mention}!",
            color=COLOR_SUCCESS,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @app_commands.command(
        name="ticket-close-request",
        description="Gửi yêu cầu đóng Ticket kèm bảng xác nhận và tag người mở Ticket",
    )
    @app_commands.describe(reason="Lý do yêu cầu đóng Ticket")
    async def slash_ticket_close_request(
        self,
        interaction: discord.Interaction,
        reason: str = "Đã hoàn tất hỗ trợ giao dịch / Bàn giao thành công",
    ):
        """Slash Command: Yêu cầu đóng Ticket."""
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel) or "ticket" not in channel.name.lower() and not extract_ticket_opener_id(channel):
            return await interaction.response.send_message(
                "❌ Lệnh này chỉ có thể sử dụng bên trong kênh Ticket!", ephemeral=True
            )
        await send_close_request_prompt(
            channel=channel,
            requester=interaction.user,
            reason=reason,
            interaction=interaction,
        )

    @commands.command(name="closerequest", aliases=["yeucaudong", "tcr"])
    async def prefix_ticket_close_request(
        self,
        ctx: commands.Context,
        *,
        reason: str = "Đã hoàn tất hỗ trợ giao dịch / Bàn giao thành công",
    ):
        """Prefix Command: >closerequest [lý do] — Gửi bảng yêu cầu đóng Ticket."""
        channel = ctx.channel
        if not isinstance(channel, discord.TextChannel):
            return
        await send_close_request_prompt(
            channel=channel,
            requester=ctx.author,
            reason=reason,
            interaction=None,
        )

    @app_commands.command(
        name="ticket-close",
        description="Đóng Ticket ngay lập tức, tự động xuất file HTML Transcript gửi DM và lưu Log",
    )
    @app_commands.describe(reason="Lý do đóng Ticket")
    async def slash_ticket_close(
        self,
        interaction: discord.Interaction,
        reason: str = "Đóng bởi Quản trị viên / Hoàn tất giao dịch",
    ):
        """Slash Command: Đóng Ticket ngay lập tức kèm HTML Transcript."""
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("❌ Kênh không hợp lệ!", ephemeral=True)

        if channel.id in _closing_ticket_channels:
            return await interaction.response.send_message(
                "⏳ Ticket này đang được đóng...", ephemeral=True
            )

        await interaction.response.send_message(
            f"⏳ **Đang xuất lịch sử ra file HTML Transcript (gửi DM + lưu Log) và xóa kênh sau 5 giây...**\n"
            f"┃ 📝 **Lý do:** `{reason}`"
        )
        await execute_ticket_close_workflow(
            channel=channel,
            closed_by=interaction.user,
            reason=reason,
            bot=self.bot,
        )

    @commands.command(name="closeticket", aliases=["close", "dongticketngay"])
    async def prefix_ticket_close(
        self,
        ctx: commands.Context,
        *,
        reason: str = "Đóng bởi Quản trị viên / Hoàn tất giao dịch",
    ):
        """Prefix Command: >closeticket [lý do] — Đóng Ticket ngay kèm HTML Transcript."""
        channel = ctx.channel
        if not isinstance(channel, discord.TextChannel):
            return
        if channel.id in _closing_ticket_channels:
            return await ctx.reply("⏳ Ticket này đang được đóng...", mention_author=False)

        await ctx.send(
            f"⏳ **Đang xuất lịch sử ra file HTML Transcript (gửi DM + lưu Log) và xóa kênh sau 5 giây...**\n"
            f"┃ 📝 **Lý do:** `{reason}`"
        )
        await execute_ticket_close_workflow(
            channel=channel,
            closed_by=ctx.author,
            reason=reason,
            bot=self.bot,
        )

    # =========================================================================
    # MODULE 3: KÊNH BÍ MẬT ĐỘC QUYỀN CHỦ SERVER (OWNER-ONLY SECRET CHANNEL)
    # =========================================================================
    secret_group = app_commands.Group(
        name="secret-channel",
        description="Hệ thống Kênh Bí Mật Độc Quyền Chủ Server (Mọi Quản lý khác không thể xem)",
    )

    async def build_secret_channel_overwrites(
        self,
        guild: discord.Guild,
        allowed_user_ids: List[int],
    ) -> Dict[discord.abc.Snowflake, discord.PermissionOverwrite]:
        """
        Xây dựng bộ PermissionOverwrite khóa chặt 100% cho Kênh Bí Mật & Kênh Log Dyno:
        1. Ẩn hoàn toàn với @everyone.
        2. Quét toàn bộ các Role quản lý của người thật (`not role.managed`) trong Server
           (Manage Guild, Manage Channels, Manage Roles, Kick/Ban Members, Manage Messages,
           View Audit Log, Moderate Members, Administrator) và ép:
           view_channel=False, send_messages=False, read_message_history=False,
           manage_channels=False, manage_permissions=False.
        3. Giữ nguyên/Cấp quyền cho các Role tích hợp của Bot (`role.managed == True`, VD: Dyno Bot)
           để Bot Log (Dyno) vẫn gửi Log & Webhook bình thường 100%.
        4. Chỉ cấp view_channel=True cho Bot, Chủ Server và các thành viên trong allowed_user_ids.
        """
        overwrites: Dict[discord.abc.Snowflake, discord.PermissionOverwrite] = {
            guild.default_role: discord.PermissionOverwrite(
                view_channel=False,
                send_messages=False,
                read_message_history=False,
                connect=False,
            )
        }

        for role in guild.roles:
            if role == guild.default_role:
                continue
            # Cho phép các Role tích hợp của Bot (VD: Dyno, Carl-bot...) tiếp tục gửi Log & Webhook
            if role.managed:
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    embed_links=True,
                    attach_files=True,
                    manage_webhooks=True,
                    use_external_emojis=True,
                )
                continue

            p = role.permissions
            if any([
                p.administrator,
                p.manage_guild,
                p.manage_channels,
                p.manage_roles,
                p.kick_members,
                p.ban_members,
                p.manage_messages,
                p.view_audit_log,
                p.moderate_members,
            ]):
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=False,
                    send_messages=False,
                    read_message_history=False,
                    manage_channels=False,
                    manage_permissions=False,
                    manage_messages=False,
                    connect=False,
                )

        # Cấp quyền cho chính Bot để quản lý và bảo vệ kênh
        if guild.me:
            overwrites[guild.me] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_permissions=True,
                manage_messages=True,
                manage_webhooks=True,
                attach_files=True,
                embed_links=True,
            )

        # Cấp quyền cho Chủ Server
        if guild.owner:
            overwrites[guild.owner] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            )

        # Cấp quyền cho các thành viên (hoặc Bot phụ) được Chủ Server cho phép
        for uid in set(allowed_user_ids):
            mem = guild.get_member(int(uid))
            if mem:
                overwrites[mem] = discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    attach_files=True,
                    embed_links=True,
                )

        return overwrites

    async def normalize_human_admin_roles(self, guild: discord.Guild) -> Tuple[List[str], List[str]]:
        """
        Chuyển các Role Quản lý của người thật (`not role.managed`) đang bật cờ `Administrator`
        sang bộ quyền Quản lý chi tiết (`administrator=False` + đầy đủ Manage Server/Channels/Roles/Kick/Ban...)
        để họ không thể dùng quyền Administrator vượt rào nhìn thấy Kênh Log Dyno / Kênh Bí Mật.
        """
        converted: List[str] = []
        skipped: List[str] = []
        for role in guild.roles:
            if role == guild.default_role or role.managed:
                continue
            if role.permissions.administrator:
                if guild.me and role < guild.me.top_role:
                    new_perms = discord.Permissions.all()
                    new_perms.administrator = False
                    try:
                        await role.edit(
                            permissions=new_perms,
                            reason="Chuẩn hóa quyền Quản lý để ẩn Kênh Log Dyno / Kênh Bí Mật 100%",
                        )
                        converted.append(role.name)
                    except Exception:
                        skipped.append(role.name)
                else:
                    skipped.append(f"{role.name} (Cao hơn Role của Bot)")
        return converted, skipped

    async def lock_existing_channel_as_secret(
        self,
        guild: discord.Guild,
        target_ch: discord.TextChannel,
        actor: discord.abc.User,
        auto_convert_admin_roles: bool = True,
    ) -> Tuple[List[str], List[str]]:
        """
        Biến một kênh sẵn có (VD: Kênh Log của Bot Dyno) thành Kênh Bí Mật Độc Quyền Chủ Server:
        - Tự động chuẩn hóa các Role Quản lý người thật có cờ Administrator.
        - Giữ nguyên quyền gửi Log & Webhook cho Bot Dyno (`role.managed == True`).
        - Khóa toàn bộ quyền xem kênh của mọi Quản lý/Mod/Staff khác.
        - Lưu vào `config/config.json` để Anti-Bypass Guard bảo vệ 24/7.
        """
        converted, skipped = ([], [])
        if auto_convert_admin_roles:
            converted, skipped = await self.normalize_human_admin_roles(guild)

        cfg = load_system_config()
        existing_info = cfg["secret_channels"].get(str(target_ch.id), {})
        allowed_users = list(set(existing_info.get("allowed_users", []) + [guild.owner_id, actor.id]))

        overwrites = await self.build_secret_channel_overwrites(guild, allowed_user_ids=allowed_users)

        _restoring_secret_channels.add(target_ch.id)
        try:
            await target_ch.edit(
                overwrites=overwrites,
                reason=f"Ẩn kênh Log/Bí mật khỏi các Quản lý bởi Chủ Server {actor}",
            )
        finally:
            await asyncio.sleep(0.5)
            _restoring_secret_channels.discard(target_ch.id)

        cfg["secret_channels"][str(target_ch.id)] = {
            "guild_id": guild.id,
            "owner_id": guild.owner_id,
            "name": target_ch.name,
            "allowed_users": allowed_users,
            "created_at": datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y"),
        }
        save_system_config(cfg)
        return converted, skipped

    @secret_group.command(
        name="create",
        description="[CHỈ CHỦ SERVER] Tạo Kênh Bí Mật ẩn hoàn toàn khỏi các Quản lý khác",
    )
    @app_commands.describe(
        name="Tên kênh bí mật muốn tạo (VD: phong-hop-mat-owner)",
        category="Danh mục (Category) muốn đặt kênh vào (tùy chọn)",
    )
    @slash_owner_only_strict()
    async def secret_create(
        self,
        interaction: discord.Interaction,
        name: str,
        category: Optional[discord.CategoryChannel] = None,
    ):
        """Tạo Kênh Bí Mật Độc Quyền Chủ Server."""
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        clean_name = re.sub(r"[\s#@:/\\]+", "-", name.strip().lower()).strip("-") or "kenh-bi-mat-owner"
        if not clean_name.startswith("🔒"):
            clean_name = f"🔒-{clean_name}"

        overwrites = await self.build_secret_channel_overwrites(guild, allowed_user_ids=[interaction.user.id])

        try:
            secret_ch = await guild.create_text_channel(
                name=clean_name,
                category=category,
                overwrites=overwrites,
                topic=f"🔒 Kênh Bí Mật Độc Quyền Chủ Server ({guild.owner_id}) | Anti-Bypass Guard Active",
                reason=f"Tạo Kênh Bí Mật bởi Chủ Server {interaction.user}",
            )
        except Exception as e:
            return await interaction.followup.send(f"❌ Không thể tạo kênh bí mật: `{e}`", ephemeral=True)

        # Lưu vào config/config.json
        cfg = load_system_config()
        cfg["secret_channels"][str(secret_ch.id)] = {
            "guild_id": guild.id,
            "owner_id": guild.owner_id,
            "name": secret_ch.name,
            "allowed_users": [guild.owner_id, interaction.user.id],
            "created_at": datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y"),
        }
        save_system_config(cfg)

        # Kiểm tra xem có Role nào trong server đang bật quyền Administrator gốc hay không
        admin_roles = [
            r for r in guild.roles
            if r != guild.default_role and not r.managed and r.permissions.administrator
        ]
        admin_note = ""
        if admin_roles:
            role_mentions = ", ".join(r.mention for r in admin_roles[:8])
            admin_note = (
                f"\n\n⚠️ **Lưu ý kỹ thuật Discord API về quyền `Administrator`:**\n"
                f"Hiện có các Role đang bật cờ `Administrator` toàn cục: {role_mentions}.\n"
                f"• Trên Discord, cờ `Administrator` sẽ bỏ qua mọi thiết lập ẩn kênh cấp độ Channel.\n"
                f"• **Lá chắn Anti-Bypass của Bot đã bật:** Nếu bất kỳ ai có Role đó nhắn tin hoặc sửa kênh này mà chưa được bạn `/secret-channel add`, Bot sẽ **xóa tin nhắn tức thì, tước Role Admin của họ và báo động cho bạn**.\n"
                f"• Để ẩn 100% kênh này khỏi danh sách kênh của họ trên màn hình Discord, hãy gõ lệnh `/secret-channel convert-admin-roles` để chuyển các Role quản lý đó sang quyền Quản lý chi tiết (Manage Server/Channels/Roles/Ban/Kick) mà không bật cờ `Administrator`."
            )

        welcome_embed = discord.Embed(
            title="🔒 KÊNH BÍ MẬT ĐỘC QUYỀN CHỦ SERVER",
            description=(
                f"Kênh này được bảo vệ bởi **Owner-Only Anti-Bypass Guard**.\n\n"
                f"┃ 👑 **Chủ sở hữu tối cao:** <@{guild.owner_id}>\n"
                f"┃ 🛡️ **Trạng thái bảo vệ:** `Đang kích hoạt 24/7`\n"
                f"┃ ➕ **Thêm thành viên:** `/secret-channel add @user`\n"
                f"┃ ➖ **Gỡ thành viên:** `/secret-channel remove @user`\n"
                f"┃ 📋 **Xem danh sách được phép:** `/secret-channel list`"
                f"{admin_note}"
            ),
            color=COLOR_BLURPLE,
            timestamp=datetime.now(VN_TZ),
        )
        await secret_ch.send(embed=welcome_embed)

        await interaction.followup.send(
            f"✅ Đã khởi tạo **Kênh Bí Mật** thành công tại: {secret_ch.mention}!",
            ephemeral=True,
        )

    @secret_group.command(
        name="add",
        description="[CHỦ SERVER] Cấp quyền cho thành viên xem và chat trong Kênh Bí Mật",
    )
    @app_commands.describe(
        user="Thành viên được Chủ Server tin tưởng thêm vào kênh",
        channel="Kênh bí mật (Bỏ trống nếu bạn đang gõ lệnh ngay trong kênh bí mật đó)",
    )
    @slash_owner_only_strict()
    async def secret_add_user(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        channel: Optional[discord.TextChannel] = None,
    ):
        """Thêm thành viên vào Kênh Bí Mật."""
        target_ch = channel or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            return await interaction.response.send_message("❌ Kênh không hợp lệ!", ephemeral=True)

        cfg = load_system_config()
        sec_info = cfg["secret_channels"].get(str(target_ch.id))
        if not sec_info:
            return await interaction.response.send_message(
                f"❌ Kênh {target_ch.mention} không phải là Kênh Bí Mật đã đăng ký! Hãy tạo bằng `/secret-channel create`.",
                ephemeral=True,
            )

        allowed: List[int] = sec_info.get("allowed_users", [])
        if user.id not in allowed:
            allowed.append(user.id)
        sec_info["allowed_users"] = list(set(allowed))
        save_system_config(cfg)

        _restoring_secret_channels.add(target_ch.id)
        try:
            await target_ch.set_permissions(
                user,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                reason=f"Chủ Server cấp quyền truy cập Kênh Bí Mật cho {user}",
            )
        finally:
            await asyncio.sleep(0.5)
            _restoring_secret_channels.discard(target_ch.id)

        embed = discord.Embed(
            title="✅ ĐÃ CẤP QUYỀN TRUY CẬP KÊNH BÍ MẬT",
            description=(
                f"┃ 🔒 **Kênh bí mật:** {target_ch.mention}\n"
                f"┃ 👤 **Thành viên được thêm:** {user.mention} (`{user.id}`)\n"
                f"┃ 👑 **Phê duyệt bởi:** {interaction.user.mention}"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        await target_ch.send(f"🔓 Chủ Server {interaction.user.mention} vừa cấp quyền cho {user.mention} tham gia Kênh Bí Mật này.")

    @secret_group.command(
        name="remove",
        description="[CHỦ SERVER] Thu hồi quyền truy cập Kênh Bí Mật của một thành viên",
    )
    @app_commands.describe(
        user="Thành viên cần thu hồi quyền xem Kênh Bí Mật",
        channel="Kênh bí mật (Bỏ trống nếu đang ở trong kênh bí mật đó)",
    )
    @slash_owner_only_strict()
    async def secret_remove_user(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        channel: Optional[discord.TextChannel] = None,
    ):
        """Gỡ thành viên khỏi Kênh Bí Mật."""
        target_ch = channel or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            return await interaction.response.send_message("❌ Kênh không hợp lệ!", ephemeral=True)

        if is_strict_guild_owner(user, interaction.guild):
            return await interaction.response.send_message(
                "❌ Không thể gỡ Chủ Server khỏi Kênh Bí Mật!", ephemeral=True
            )

        cfg = load_system_config()
        sec_info = cfg["secret_channels"].get(str(target_ch.id))
        if not sec_info:
            return await interaction.response.send_message(
                f"❌ Kênh {target_ch.mention} không phải là Kênh Bí Mật!", ephemeral=True
            )

        allowed: List[int] = sec_info.get("allowed_users", [])
        if user.id in allowed:
            allowed.remove(user.id)
        sec_info["allowed_users"] = allowed
        save_system_config(cfg)

        _restoring_secret_channels.add(target_ch.id)
        try:
            await target_ch.set_permissions(
                user,
                overwrite=None,
                reason=f"Chủ Server thu hồi quyền truy cập Kênh Bí Mật của {user}",
            )
        finally:
            await asyncio.sleep(0.5)
            _restoring_secret_channels.discard(target_ch.id)

        embed = discord.Embed(
            title="🔒 ĐÃ THU HỒI QUYỀN TRUY CẬP KÊNH BÍ MẬT",
            description=(
                f"┃ 🔒 **Kênh bí mật:** {target_ch.mention}\n"
                f"┃ 👤 **Thành viên bị gỡ:** {user.mention} (`{user.id}`)\n"
                f"┃ 👑 **Thực hiện bởi:** {interaction.user.mention}"
            ),
            color=COLOR_WARNING,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @secret_group.command(
        name="list",
        description="[CHỦ SERVER] Xem danh sách Kênh Bí Mật và người được phép truy cập",
    )
    @slash_owner_only_strict()
    async def secret_list(self, interaction: discord.Interaction):
        """Liệt kê danh sách Kênh Bí Mật và thành viên được phép."""
        cfg = load_system_config()
        secret_map = cfg.get("secret_channels", {})
        guild_secrets = {
            cid: info for cid, info in secret_map.items()
            if info.get("guild_id") == interaction.guild.id
        }

        if not guild_secrets:
            return await interaction.response.send_message(
                "ℹ️ Máy chủ hiện chưa có Kênh Bí Mật nào. Hãy dùng `/secret-channel create` để tạo!",
                ephemeral=True,
            )

        lines = []
        for cid, info in guild_secrets.items():
            ch_obj = interaction.guild.get_channel(int(cid))
            ch_label = ch_obj.mention if ch_obj else f"`#{info.get('name', cid)} (Đã xóa)`"
            users_mentions = ", ".join(f"<@{uid}>" for uid in info.get("allowed_users", []))
            lines.append(f"• {ch_label} — **Được phép:** {users_mentions}")

        embed = discord.Embed(
            title="🔒 DANH SÁCH KÊNH BÍ MẬT ĐỘC QUYỀN CHỦ SERVER",
            description="\n".join(lines),
            color=COLOR_CYAN,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @secret_group.command(
        name="hide",
        description="[CHỦ SERVER] Ẩn kênh có sẵn (VD: Kênh Log Dyno) khỏi các Quản lý khác",
    )
    @app_commands.describe(
        channel="Kênh muốn ẩn khỏi các Quản lý (Bỏ trống nếu đang đứng ngay trong kênh đó)",
    )
    @slash_owner_only_strict()
    async def secret_hide_existing_channel(
        self,
        interaction: discord.Interaction,
        channel: Optional[discord.TextChannel] = None,
    ):
        """Ẩn một kênh có sẵn (như kênh Log của Bot Dyno) để chỉ Chủ Server và Bot mới xem được."""
        await interaction.response.defer(ephemeral=True)
        target_ch = channel or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            return await interaction.followup.send("❌ Kênh không hợp lệ!", ephemeral=True)

        try:
            converted, skipped = await self.lock_existing_channel_as_secret(
                guild=interaction.guild,
                target_ch=target_ch,
                actor=interaction.user,
                auto_convert_admin_roles=True,
            )
        except Exception as e:
            return await interaction.followup.send(f"❌ Lỗi khi khóa ẩn kênh {target_ch.mention}: `{e}`", ephemeral=True)

        embed = discord.Embed(
            title="🔒 ĐÃ ẨN KÊNH LOG / KÊNH NỘI BỘ KHỎI CÁC QUẢN LÝ KHÁC",
            description=(
                f"Kênh {target_ch.mention} đã được chuyển thành **Kênh Bí Mật Độc Quyền Chủ Server**!\n\n"
                f"┃ 👑 **Người duy nhất xem được:** <@{interaction.guild.owner_id}> (và những ai được bạn thêm)\n"
                f"┃ 🤖 **Bot Log (Dyno / Bot hệ thống):** ✅ Vẫn giữ nguyên quyền gửi Log & Webhook 100%\n"
                f"┃ 🚫 **Các Quản lý / Mod / Staff khác:** Đã bị khóa `view_channel = False` & `read_message_history = False`\n"
                f"┃ 🛡️ **Đã chuẩn hóa Role Admin người thật:** {', '.join(f'`{r}`' for r in converted) or 'Không cần chuyển đổi thêm'}\n"
                f"{f'┃ ⚠️ **Role cao hơn Bot (Cần kéo Role Bot lên trên cùng):** {', '.join(f'`{r}`' for r in skipped)}' if skipped else ''}\n\n"
                f"💡 *Từ giờ nếu bất kỳ Quản lý nào cố tình chỉnh quyền kênh này để xem trộm, **Anti-Bypass Guard** sẽ tự động khóa lại ngay lập tức và tước Role của họ!*"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @secret_group.command(
        name="unhide",
        description="[CHỦ SERVER] Gỡ chế độ Kênh Bí Mật khỏi một kênh",
    )
    @app_commands.describe(
        channel="Kênh muốn gỡ chế độ bảo vệ bí mật (Bỏ trống nếu đang ở trong kênh đó)",
    )
    @slash_owner_only_strict()
    async def secret_unhide_channel(
        self,
        interaction: discord.Interaction,
        channel: Optional[discord.TextChannel] = None,
    ):
        """Gỡ chế độ bảo vệ Kênh Bí Mật."""
        target_ch = channel or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            return await interaction.response.send_message("❌ Kênh không hợp lệ!", ephemeral=True)

        cfg = load_system_config()
        if str(target_ch.id) not in cfg.get("secret_channels", {}):
            return await interaction.response.send_message(
                f"ℹ️ Kênh {target_ch.mention} hiện không nằm trong danh sách Kênh Bí Mật.",
                ephemeral=True,
            )

        del cfg["secret_channels"][str(target_ch.id)]
        save_system_config(cfg)
        await interaction.response.send_message(
            f"🔓 Đã gỡ {target_ch.mention} khỏi danh sách Kênh Bí Mật Anti-Bypass.",
            ephemeral=True,
        )

    @secret_group.command(
        name="convert-admin-roles",
        description="[CHỦ SERVER] Chuyển Role Admin sang quyền chi tiết để ẩn Kênh Bí Mật 100%",
    )
    @slash_owner_only_strict()
    async def secret_convert_admin_roles(self, interaction: discord.Interaction):
        """
        Tự động tắt cờ Administrator toàn cục trên các Role Quản lý dưới quyền Bot và bật đầy đủ
        các quyền quản lý chi tiết (Manage Guild, Manage Roles, Manage Channels, Kick, Ban, Manage Messages...)
        để họ vẫn quản lý Server bình thường nhưng TUYỆT ĐỐI KHÔNG THỂ NHÌN THẤY Kênh Bí Mật.
        """
        await interaction.response.defer(ephemeral=True)
        converted, skipped = await self.normalize_human_admin_roles(interaction.guild)

        embed = discord.Embed(
            title="🛡️ ĐÃ CHUẨN HÓA ROLE QUẢN LÝ (ẨN KÊNH BÍ MẬT & KÊNH LOG DYNO 100%)",
            description=(
                f"┃ ✅ **Đã chuyển đổi ({len(converted)} Role):** {', '.join(f'`{r}`' for r in converted) or 'Không có'}\n"
                f"┃ ⚠️ **Bỏ qua ({len(skipped)} Role):** {', '.join(f'`{r}`' for r in skipped) or 'Không có'}\n\n"
                f"💡 *Các Role đã chuyển đổi vẫn giữ đầy đủ quyền Quản lý Server/Kênh/Role/Ban/Kick nhưng không còn cờ `Administrator` gốc nên Kênh Bí Mật và Kênh Log Dyno sẽ biến mất 100% khỏi màn hình của họ!*"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    # =========================================================================
    # LỆNH PREFIX TIỆN LỢI ĐỂ ẨN NHANH KÊNH LOG DYNO (>ankenh / >hidelog)
    # =========================================================================
    @commands.command(
        name="ankenh",
        aliases=["hidelog", "locklog", "andynolog", "lockchannel", "ankenhlog"],
        help="[Chỉ Chủ Server] Ẩn ngay một kênh có sẵn (VD: Kênh Log của Bot Dyno) khỏi mọi Quản lý khác",
    )
    @owner_only_strict()
    async def prefix_hide_existing_channel(
        self,
        ctx: commands.Context,
        channel: Optional[discord.TextChannel] = None,
    ):
        """Lệnh Prefix giúp Chủ Server gõ `>ankenh #kênh-log-dyno` (hoặc gõ `>ankenh` ngay trong kênh đó) để ẩn tức thì."""
        target_ch = channel or ctx.channel
        if not isinstance(target_ch, discord.TextChannel):
            return await ctx.send("❌ Kênh không hợp lệ!")

        try:
            await ctx.message.delete()
        except Exception:
            pass

        try:
            converted, skipped = await self.lock_existing_channel_as_secret(
                guild=ctx.guild,
                target_ch=target_ch,
                actor=ctx.author,
                auto_convert_admin_roles=True,
            )
        except Exception as e:
            return await ctx.send(f"❌ Không thể khóa ẩn kênh {target_ch.mention}: `{e}`", delete_after=10)

        embed = discord.Embed(
            title="🔒 ĐÃ ẨN KÊNH LOG DYNO / KÊNH BÍ MẬT THÀNH CÔNG",
            description=(
                f"Kênh {target_ch.mention} hiện đã **ẩn hoàn toàn** khỏi toàn bộ Quản lý / Mod / Staff khác!\n\n"
                f"┃ 👑 **Quyền xem kênh:** Chỉ duy nhất Chủ Server (<@{ctx.guild.owner_id}>)\n"
                f"┃ 🤖 **Bot Dyno & Bot hệ thống:** ✅ Vẫn ghi Log & Webhook bình thường 100%\n"
                f"┃ 🛡️ **Đã chuẩn hóa Role Admin:** {', '.join(f'`{r}`' for r in converted) or 'Đã chuẩn hóa'}\n"
                f"{f'┃ ⚠️ **Lưu ý kéo Role Bot lên cao hơn:** {', '.join(f'`{r}`' for r in skipped)}' if skipped else ''}\n"
                f"┃ ➕ **Thêm người xem cùng:** `>themnguoikenh @user {target_ch.mention}` hoặc `/secret-channel add`\n"
                f"┃ ➖ **Gỡ người xem:** `>xoanguoikenh @user {target_ch.mention}` hoặc `/secret-channel remove`"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ),
        )
        await target_ch.send(embed=embed)

    @commands.command(
        name="themnguoikenh",
        aliases=["secretadd", "addloguser"],
        help="[Chỉ Chủ Server] Cho phép 1 người xem Kênh Log Dyno / Kênh Bí Mật",
    )
    @owner_only_strict()
    async def prefix_secret_add_user(
        self,
        ctx: commands.Context,
        user: discord.Member,
        channel: Optional[discord.TextChannel] = None,
    ):
        target_ch = channel or ctx.channel
        if not isinstance(target_ch, discord.TextChannel):
            return await ctx.send("❌ Kênh không hợp lệ!", delete_after=8)

        cfg = load_system_config()
        sec_info = cfg["secret_channels"].get(str(target_ch.id))
        if not sec_info:
            return await ctx.send(
                f"❌ Kênh {target_ch.mention} chưa được bật chế độ Kênh Bí Mật! Hãy gõ `>ankenh {target_ch.mention}` trước.",
                delete_after=10,
            )

        allowed: List[int] = sec_info.get("allowed_users", [])
        if user.id not in allowed:
            allowed.append(user.id)
        sec_info["allowed_users"] = list(set(allowed))
        save_system_config(cfg)

        _restoring_secret_channels.add(target_ch.id)
        try:
            await target_ch.set_permissions(
                user,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                reason=f"Chủ Server cấp quyền xem Kênh Bí Mật cho {user}",
            )
        finally:
            await asyncio.sleep(0.5)
            _restoring_secret_channels.discard(target_ch.id)

        await ctx.send(f"✅ Đã cấp quyền cho {user.mention} xem và sử dụng kênh {target_ch.mention}!", delete_after=10)

    @commands.command(
        name="xoanguoikenh",
        aliases=["secretremove", "removeloguser"],
        help="[Chỉ Chủ Server] Thu hồi quyền xem Kênh Log Dyno / Kênh Bí Mật của 1 người",
    )
    @owner_only_strict()
    async def prefix_secret_remove_user(
        self,
        ctx: commands.Context,
        user: discord.Member,
        channel: Optional[discord.TextChannel] = None,
    ):
        target_ch = channel or ctx.channel
        if not isinstance(target_ch, discord.TextChannel):
            return await ctx.send("❌ Kênh không hợp lệ!", delete_after=8)

        cfg = load_system_config()
        sec_info = cfg["secret_channels"].get(str(target_ch.id))
        if not sec_info:
            return await ctx.send(f"❌ Kênh {target_ch.mention} không phải là Kênh Bí Mật!", delete_after=8)

        allowed: List[int] = sec_info.get("allowed_users", [])
        if user.id in allowed:
            allowed.remove(user.id)
        sec_info["allowed_users"] = allowed
        save_system_config(cfg)

        _restoring_secret_channels.add(target_ch.id)
        try:
            await target_ch.set_permissions(user, overwrite=None)
        finally:
            await asyncio.sleep(0.5)
            _restoring_secret_channels.discard(target_ch.id)

        await ctx.send(f"🔒 Đã thu hồi quyền xem kênh {target_ch.mention} của {user.mention}!", delete_after=10)

    # =========================================================================
    # SỰ KIỆN BẢO VỆ KÊNH BÍ MẬT THỜI GIAN THỰC (ANTI-BYPASS GUARD)
    # =========================================================================
    @commands.Cog.listener()
    async def on_guild_channel_update(
        self,
        before: discord.abc.GuildChannel,
        after: discord.abc.GuildChannel,
    ):
        """
        Lắng nghe sự kiện chỉnh sửa kênh:
        Nếu Kênh Bí Mật bị bất kỳ Quản lý nào tự ý thay đổi PermissionOverwrites:
          - Khôi phục ngay lập tức bộ PermissionOverwrites chuẩn của Chủ Server.
          - Gỡ Role quản trị của kẻ tự ý sửa quyền.
          - Cảnh báo khẩn cấp cho Chủ Server.
        """
        if not isinstance(after, discord.TextChannel):
            return
        if after.id in _restoring_secret_channels:
            return

        cfg = load_system_config()
        sec_info = cfg.get("secret_channels", {}).get(str(after.id))
        if not sec_info:
            return

        if before.overwrites == after.overwrites:
            return

        guild = after.guild
        await asyncio.sleep(0.5)

        editor: Optional[discord.abc.User] = None
        try:
            async for entry in guild.audit_logs(limit=5) :
                if entry.action in (
                    discord.AuditLogAction.channel_update,
                    discord.AuditLogAction.overwrite_create,
                    discord.AuditLogAction.overwrite_update,
                    discord.AuditLogAction.overwrite_delete,
                ):
                    if entry.target and getattr(entry.target, "id", None) == after.id:
                        age = (datetime.now(timezone.utc) - entry.created_at).total_seconds()
                        if age <= 20:
                            editor = entry.user
                            break
        except Exception:
            pass

        # Nếu người sửa là chính Bot hoặc Chủ Server -> Cập nhật hợp lệ
        if editor and (editor.id == self.bot.user.id or is_strict_guild_owner(editor, guild)):
            return

        # KÍCH HOẠT KHÔI PHỤC QUYỀN KÊNH BÍ MẬT TỨC THÌ
        _restoring_secret_channels.add(after.id)
        try:
            allowed_ids = sec_info.get("allowed_users", [guild.owner_id])
            correct_overwrites = await self.build_secret_channel_overwrites(guild, allowed_ids)
            await after.edit(
                overwrites=correct_overwrites,
                reason="🛡️ Anti-Bypass: Khôi phục quyền Kênh Bí Mật do bị chỉnh sửa trái phép",
            )
        except Exception as e:
            print(f"⚠️ [Secret Guard] Lỗi khôi phục quyền kênh #{after.name}: {e}")
        finally:
            await asyncio.sleep(0.5)
            _restoring_secret_channels.discard(after.id)

        # Phạt kẻ tự ý sửa quyền kênh bí mật
        punish_txt = "Không xác định được người sửa trong Audit Log"
        if editor:
            ed_member = guild.get_member(editor.id)
            if ed_member:
                stripped = await self.strip_dangerous_roles(
                    guild,
                    ed_member,
                    reason=f"⛔ Anti-Bypass: Tự ý sửa quyền Kênh Bí Mật #{after.name}",
                )
                punish_txt = f"Đã tước {len(stripped)} Role quản trị ({', '.join(stripped[:5])})" if stripped else "Đã khóa quyền truy cập"

        alert_embed = discord.Embed(
            title="🚨 CẢNH BÁO XÂM NHẬP KÊNH BÍ MẬT (ANTI-BYPASS)",
            description=(
                f"Phát hiện hành vi tự ý thay đổi phân quyền trên **Kênh Bí Mật Độc Quyền Chủ Server**!\n\n"
                f"┃ 🔒 **Kênh bị tác động:** {after.mention} (`#{after.name}`)\n"
                f"┃ 👤 **Kẻ thực hiện:** {f'{editor.mention} (`{editor.id}`)' if editor else '`Không rõ`'}\n"
                f"┃ 🛡️ **Khôi phục tự động:** ✅ Đã khóa lại toàn bộ `PermissionOverwrites` về trạng thái gốc\n"
                f"┃ ⚖️ **Xử lý kẻ vi phạm:** {punish_txt}"
            ),
            color=COLOR_DANGER,
            timestamp=datetime.now(VN_TZ),
        )
        await self.send_security_alert(guild, alert_embed)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """
        Giám sát tin nhắn trong Kênh Bí Mật:
        Nếu bất kỳ Quản lý nào (dù có quyền Administrator) tự ý nhắn tin trong Kênh Bí Mật
        mà không nằm trong danh sách allowed_users của Chủ Server:
          - Xóa ngay lập tức tin nhắn đó.
          - Gỡ Role quản trị của kẻ xem trộm.
          - Cảnh báo khẩn cấp cho Chủ Server.
        """
        if not message.guild or message.author.bot:
            return

        cfg = load_system_config()
        sec_info = cfg.get("secret_channels", {}).get(str(message.channel.id))
        if not sec_info:
            return

        if is_strict_guild_owner(message.author, message.guild):
            return

        allowed_ids = [int(x) for x in sec_info.get("allowed_users", [])]
        if message.author.id in allowed_ids:
            return

        # PHÁT HIỆN XÂM NHẬP TRÁI PHÉP TRONG KÊNH BÍ MẬT!
        try:
            await message.delete()
        except Exception:
            pass

        stripped: List[str] = []
        if isinstance(message.author, discord.Member):
            stripped = await self.strip_dangerous_roles(
                message.guild,
                message.author,
                reason=f"⛔ Anti-Bypass: Xem trộm và nhắn tin trái phép trong Kênh Bí Mật #{message.channel.name}",
            )
            # Ép chặn trực tiếp trên kênh
            _restoring_secret_channels.add(message.channel.id)
            try:
                await message.channel.set_permissions(
                    message.author,
                    view_channel=False,
                    send_messages=False,
                    read_message_history=False,
                )
            except Exception:
                pass
            finally:
                await asyncio.sleep(0.5)
                _restoring_secret_channels.discard(message.channel.id)

        alert_embed = discord.Embed(
            title="🚨 PHÁT HIỆN QUẢN LÝ XEM TRỘM KÊNH BÍ MẬT!",
            description=(
                f"Một thành viên chưa được Chủ Server cấp phép vừa cố gắng nhắn tin trong **Kênh Bí Mật**!\n\n"
                f"┃ 🔒 **Kênh bí mật:** {message.channel.mention}\n"
                f"┃ 👤 **Kẻ xâm nhập:** {message.author.mention} (`{message.author.id}`)\n"
                f"┃ 💬 **Nội dung đã xóa:** `{message.content[:200]}`\n"
                f"┃ ⚖️ **Chế tài tức thì:** {'Đã gỡ Role Quản trị: ' + ', '.join(stripped) if stripped else 'Đã xóa tin nhắn & khóa quyền kênh'}"
            ),
            color=COLOR_DANGER,
            timestamp=datetime.now(VN_TZ),
        )
        await self.send_security_alert(message.guild, alert_embed)


async def setup(bot: commands.Bot):
    cog = SecurityTicketSecretCog(bot)
    await bot.add_cog(cog)
    print("📦 [EXTENSION] Đã tải Module: cogs.security_ticket_secret (Anti-Nuke, HTML Ticket & Secret Channel)")
