# -*- coding: utf-8 -*-
"""
=============================================================================
COG: BẢNG BÁN SẢN PHẨM & DỊCH VỤ SỐ TỰ ĐỘNG (INTERACTIVE STORE PRODUCT PANEL)
Phiên bản: discord.py v2.x | Lưu trữ: data/store_products.json & SQLite bot_data.db
Giải pháp chống bị Discord quét cấm chat (Anti-Mute / Anti-Shadowban):
  • Bot tự động đăng Bảng Bán Hàng (Embed sang trọng + Dropdown Menu chọn món).
  • Khách hàng tự chọn sản phẩm trên Menu -> Xem chi tiết, giá tiền, ảnh minh họa.
  • Nút [🛒 Mua Ngay]: Tự động mở Ticket phòng chat riêng tư 1-1 giữa Khách & Shop.
  • Nút [💳 Quét VietQR]: Tự động sinh mã VietQR đúng chuẩn số tiền món hàng.
  • Người bán không cần phải copy-paste tin nhắn chào bán rao vặt ở kênh chung!
=============================================================================
"""

import os
import re
import io
import json
import random
import sqlite3
import asyncio
from urllib.parse import quote
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple

import aiohttp
import discord
from discord.ext import commands
from discord import ui, app_commands

# Múi giờ Việt Nam (UTC+7)
VN_TZ = timezone(timedelta(hours=7))

# Bảng màu chuẩn Lowkey Minimal
COLOR_CYAN = 0x1E1F22
COLOR_GOLD = 0x2B2D31
COLOR_SUCCESS = 0x23A559
COLOR_DANGER = 0xDA373C
COLOR_DARK = 0x1E1F22
COLOR_PURPLE = 0x2B2D31

# Đường dẫn Database SQLite
railway_vol = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
if os.getenv("DB_PATH"):
    DB_PATH = os.getenv("DB_PATH")
elif railway_vol:
    DB_PATH = os.path.join(railway_vol, "bot_data.db")
elif os.path.isdir("/data"):
    DB_PATH = "/data/bot_data.db"
else:
    DB_PATH = "bot_data.db"

# Đường dẫn file JSON lưu trữ danh mục sản phẩm & cấu hình bảng
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
CONFIG_DIR = os.path.join(BASE_DIR, "config")
PRODUCTS_FILE = os.path.join(DATA_DIR, "store_products.json")
PANEL_CONFIG_FILE = os.path.join(CONFIG_DIR, "panel_config.json")

# Cấu hình ngân hàng mặc định
ENV_BANK_CODE = os.getenv("BANK_CODE", "MB")
ENV_ACCOUNT_NO = os.getenv("ACCOUNT_NO", "0000000000")
ENV_ACCOUNT_NAME = os.getenv("ACCOUNT_NAME", "CHU CUA HANG")


# =============================================================================
# I. QUẢN LÝ DỮ LIỆU SẢN PHẨM (data/store_products.json)
# =============================================================================
def get_db():
    """Tạo kết nối tới SQLite database."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_guild_settings(guild_id: int) -> Dict[str, Any]:
    """Lấy thông tin tài khoản ngân hàng của Server."""
    try:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM store_settings WHERE guild_id = ?", (guild_id,)).fetchone()
            if row:
                return dict(row)
    except Exception:
        pass
    return {
        "guild_id": guild_id,
        "bank_code": ENV_BANK_CODE,
        "account_no": ENV_ACCOUNT_NO,
        "account_name": ENV_ACCOUNT_NAME,
        "ticket_log_channel_id": 0,
    }


def get_default_catalog() -> List[Dict[str, Any]]:
    """Bộ danh mục 10 sản phẩm mẫu hot nhất thị trường số."""
    return [
        {
            "id": "nitro_basic",
            "name": "🚀 Discord Nitro Basic (1 Tháng)",
            "category": "Discord Nitro & Boost",
            "price": 45000,
            "price_display": "45.000đ / 1 Tháng",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "🔥 Bán Chạy",
            "description": (
                "• Sử dụng Custom Emoji & Sticker mọi Server.\n"
                "• Huy hiệu Nitro Basic trên trang cá nhân.\n"
                "• Dung lượng upload file lên tới 50MB.\n"
                "• Dạng Gift Link kích hoạt chính hãng hoặc cấp sẵn."
            ),
            "warranty": "Bảo hành 1 đổi 1 trong 30 ngày sử dụng.",
            "image_url": "https://i.postimg.cc/V6Y6xgqd/25e129f1fc122f74a6ba2a1a4db3184f.gif"
        },
        {
            "id": "nitro_boost",
            "name": "💎 Discord Nitro Full Gaming (1 Tháng)",
            "category": "Discord Nitro & Boost",
            "price": 115000,
            "price_display": "115.000đ / 1 Tháng",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "👑 Best Seller",
            "description": (
                "• Tặng kèm 2 Server Boosts + Giảm 30% khi mua thêm Boost.\n"
                "• Stream HD 4K 60FPS mượt mà.\n"
                "• Upload file lớn tới 500MB, tham gia tới 200 Server.\n"
                "• Tùy biến Banner động, Avatar GIF & Chủ đề màu riêng."
            ),
            "warranty": "Bảo hành 1 đổi 1 No Revoke suốt 30 ngày.",
            "image_url": "https://i.postimg.cc/V6Y6xgqd/25e129f1fc122f74a6ba2a1a4db3184f.gif"
        },
        {
            "id": "boost_x14",
            "name": "⚡ Boost Server Discord x14 (Level 3)",
            "category": "Discord Nitro & Boost",
            "price": 90000,
            "price_display": "90.000đ / 1 Tháng",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "⚡ Siêu Tốc",
            "description": (
                "• Đẩy thẳng Server lên Level 3 tối thượng (14 Boosts).\n"
                "• Mở khóa Banner động, Invite link tùy chỉnh (Vanity URL).\n"
                "• 250 Emoji + 60 Sticker Server + Âm thanh 384Kbps.\n"
                "• Bot tự động boost vào server trong 2 phút."
            ),
            "warranty": "Bảo hành giữ Boost đủ 30 ngày không tụt cấp.",
            "image_url": ""
        },
        {
            "id": "gemini_adv",
            "name": "🤖 Gemini Advanced AI Pro (2TB)",
            "category": "Tài Khoản AI & Tiện Ích",
            "price": 45000,
            "price_display": "45.000đ / 1 Tháng",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "🔥 AI Hot",
            "description": (
                "• Model Gemini 1.5 Pro mạnh mẽ nhất của Google.\n"
                "• Kèm 2TB dung lượng lưu trữ Google Drive / Photos / Gmail.\n"
                "• Tích hợp trực tiếp vào Docs, Gmail, Sheets để viết lách & phân tích.\n"
                "• Hình thức: Add Family vào chính tài khoản Google của bạn."
            ),
            "warranty": "Bảo hành 1 đổi 1 suốt 1 tháng.",
            "image_url": ""
        },
        {
            "id": "claude_pro",
            "name": "🧠 Claude 3.5 Sonnet Pro / ChatGPT Plus",
            "category": "Tài Khoản AI & Tiện Ích",
            "price": 350000,
            "price_display": "350.000đ / 1 Tháng",
            "stock": "Còn 10 tài khoản ✅",
            "badge": "👑 Đỉnh Cao Code",
            "description": (
                "• Sử dụng Claude 3.5 Sonnet với tính năng Artifacts siêu đỉnh.\n"
                "• Hạn mức nhắn tin cao gấp 5 lần so với bản miễn phí.\n"
                "• Hỗ trợ viết code, tạo web app, phân tích tài liệu phức tạp.\n"
                "• Acc cấp mới riêng tư 100% full bảo mật."
            ),
            "warranty": "Bảo hành 1 đổi 1 trọn thời gian sử dụng.",
            "image_url": ""
        },
        {
            "id": "youtube_prem",
            "name": "🎬 YouTube Premium + YouTube Music",
            "category": "Phim & Giải Trí",
            "price": 180000,
            "price_display": "180.000đ / 6 Tháng",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "⭐ Tiết Kiệm",
            "description": (
                "• Xem video 100% không quảng cáo trên mọi thiết bị (TV, ĐT, PC).\n"
                "• Tải video xem offline & Phát trong nền khi tắt màn hình.\n"
                "• Miễn phí toàn bộ kho nhạc bản quyền YouTube Music Premium.\n"
                "• Nâng chính chủ qua tài khoản Gmail của bạn."
            ),
            "warranty": "Bảo hành chính chủ trọn vẹn 6 tháng.",
            "image_url": ""
        },
        {
            "id": "netflix_4k",
            "name": "🍿 Netflix Premium 4K Ultra HD",
            "category": "Phim & Giải Trí",
            "price": 65000,
            "price_display": "65.000đ / 1 Tháng",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "🔥 Xem Phim",
            "description": (
                "• Xem phim chuẩn 4K UHD + Âm thanh vòm Dolby Atmos.\n"
                "• Cấp 1 Profile riêng biệt có cài mã PIN bảo mật cá nhân.\n"
                "• Xem mượt mà trên Smart TV, Laptop, Điện thoại, iPad.\n"
                "• Không bị giới hạn hộ gia đình."
            ),
            "warranty": "Bảo hành 1 đổi 1 đổi profile/acc mới ngay nếu có sự cố.",
            "image_url": ""
        },
        {
            "id": "spotify_prem",
            "name": "🎵 Spotify Premium Cá Nhân",
            "category": "Phim & Giải Trí",
            "price": 180000,
            "price_display": "180.000đ / 1 Năm",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "🎧 Âm Nhạc",
            "description": (
                "• Nghe nhạc chất lượng cao Very High (320kbps).\n"
                "• Chuyển bài không giới hạn, không bị chèn quảng cáo.\n"
                "• Tải nhạc nghe Offline không cần mạng.\n"
                "• Nâng chính chủ, giữ nguyên 100% Playlist & Thuật toán gợi ý."
            ),
            "warranty": "Bảo hành 1 năm full thời gian.",
            "image_url": ""
        },
        {
            "id": "canva_pro",
            "name": "🎨 Canva Pro Bản Quyền Vĩnh Viễn",
            "category": "Đồ Họa & Thiết Kế",
            "price": 49000,
            "price_display": "49.000đ / Vĩnh Viễn",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "💎 Giá Hời",
            "description": (
                "• Mở khóa hơn 100 triệu hình ảnh, video, đồ họa và font chữ Pro.\n"
                "• Công cụ tách nền ảnh 1-click & Đổi kích thước thiết kế ma thuật.\n"
                "• 1TB lưu trữ đám mây cho toàn bộ dự án thiết kế.\n"
                "• Add quyền qua Email cá nhân của bạn."
            ),
            "warranty": "Bảo hành kích hoạt 1 năm nếu bị lỗi nhóm.",
            "image_url": ""
        },
        {
            "id": "capcut_pro",
            "name": "📱 CapCut Pro PC & Mobile",
            "category": "Đồ Họa & Thiết Kế",
            "price": 190000,
            "price_display": "190.000đ / 1 Năm",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "⭐ Edit Video",
            "description": (
                "• Mở khóa toàn bộ hiệu ứng, chuyển cảnh, bộ lọc Pro.\n"
                "• Tự động tạo phụ đề AI & Xóa phông thông minh không cần phông xanh.\n"
                "• Xuất video chất lượng cao 4K 60fps không dính Watermark.\n"
                "• Đăng nhập sử dụng được trên cả máy tính (PC) lẫn điện thoại."
            ),
            "warranty": "Bảo hành 1 đổi 1 trong suốt 1 năm.",
            "image_url": ""
        }
    ]


def ensure_products_file():
    """Tạo file data/store_products.json nếu chưa tồn tại."""
    if not os.path.exists(DATA_DIR):
        os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(PRODUCTS_FILE) or os.path.getsize(PRODUCTS_FILE) == 0:
        default_items = get_default_catalog()
        try:
            with open(PRODUCTS_FILE, "w", encoding="utf-8") as f:
                json.dump(default_items, f, ensure_ascii=False, indent=2)
            print("📦 [STORE PANEL] Đã tạo sẵn danh mục 10 sản phẩm mẫu tại data/store_products.json")
        except Exception as e:
            print(f"⚠️ [STORE PANEL] Không thể tạo file catalog: {e}")


def load_products() -> List[Dict[str, Any]]:
    """Đọc danh sách sản phẩm từ file JSON."""
    ensure_products_file()
    try:
        with open(PRODUCTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
    except Exception as e:
        print(f"⚠️ [STORE PANEL] Lỗi đọc {PRODUCTS_FILE}: {e}")
    return get_default_catalog()


def save_products(products: List[Dict[str, Any]]) -> bool:
    """Lưu danh sách sản phẩm vào file JSON."""
    ensure_products_file()
    try:
        with open(PRODUCTS_FILE, "w", encoding="utf-8") as f:
            json.dump(products, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"⚠️ [STORE PANEL] Lỗi ghi {PRODUCTS_FILE}: {e}")
        return False


def get_product_by_id(p_id: str) -> Optional[Dict[str, Any]]:
    """Tìm 1 sản phẩm theo ID."""
    clean_id = p_id.strip().lower()
    for p in load_products():
        if p.get("id", "").strip().lower() == clean_id:
            return p
    return None


# =============================================================================
# II. HÀM TẠO VIETQR & TẠO KÊNH TICKET GIAO DỊCH 1-1
# =============================================================================
async def fetch_qr_bytes(bank_code: str, account_no: str, account_name: str, amount: int, add_info: str) -> Tuple[Optional[bytes], str]:
    """Tải mã VietQR dạng bytes về bộ nhớ để gửi file attachment an toàn."""
    bank_clean = quote(bank_code.strip().upper())
    acc_clean = quote(account_no.strip())
    name_clean = quote(account_name.strip().upper())
    info_clean = quote(add_info.strip())

    sepay_url = f"https://qr.sepay.vn/img?bank={bank_clean}&acc={acc_clean}&template=compact&amount={amount}&des={info_clean}"
    vietqr_url = f"https://img.vietqr.io/image/{bank_clean}-{acc_clean}-compact2.png?accountName={name_clean}&amount={amount}&addInfo={info_clean}"

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "image/*,*/*;q=0.8",
    }
    try:
        timeout = aiohttp.ClientTimeout(total=4)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for url in [sepay_url, vietqr_url]:
                try:
                    async with session.get(url, headers=headers) as resp:
                        if resp.status == 200:
                            data = await resp.read()
                            if len(data) > 1000:
                                return data, url
                except Exception:
                    continue
    except Exception:
        pass
    return None, sepay_url


def register_payment_record(code: str, guild_id: int, channel_id: int, user_id: int, amount: int, note: str):
    """Lưu mã thanh toán vào SQLite pending_payments."""
    try:
        clean_code = re.sub(r"\s+", "", code.strip().upper())
        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        with get_db() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO pending_payments (code, guild_id, channel_id, user_id, amount, note, created_at, status, expires_at, message_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, 0)
                """,
                (clean_code, guild_id, channel_id, user_id, amount, note, now_str),
            )
            conn.commit()
    except Exception as e:
        print(f"⚠️ [STORE PANEL] Lỗi ghi pending_payment: {e}")


async def create_private_purchase_ticket(
    interaction: discord.Interaction,
    product: Dict[str, Any],
    ticket_type: str = "buy",
) -> Optional[discord.TextChannel]:
    """Tự động tạo kênh Ticket riêng tư 1-1 và đưa vào đúng Danh mục (🛒 TICKET MUA HÀNG hoặc ❓ TICKET HỎI ĐÁP - BH)."""
    guild = interaction.guild
    user = interaction.user
    if not guild or not user:
        return None

    target_category = None
    try:
        from bot import get_or_create_ticket_category, TicketControlView
        target_category = await get_or_create_ticket_category(guild, ticket_type)
    except Exception:
        TicketControlView = None

    # Phân quyền kênh kín
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        user: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True, attach_files=True
        ),
        guild.me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, manage_channels=True, manage_messages=True
        ),
    }
    for role in guild.roles:
        if role.permissions.manage_messages or role.permissions.administrator:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

    clean_p_name = re.sub(r"[^a-zA-Z0-9]", "", product.get("id", "item"))[:8]
    clean_username = re.sub(r"[^a-z0-9]", "", user.name.lower())[:8] or "khach"
    ticket_num = random.randint(1000, 9999)
    prefix = "hoi" if ticket_type == "ask" else "mua"
    channel_name = f"{prefix}-{clean_p_name}-{ticket_num}"

    try:
        ticket_channel = await guild.create_text_channel(
            name=channel_name,
            category=target_category,
            overwrites=overwrites,
            topic=f"[{prefix.upper()}] {product['name']} | Khách: {user.display_name} ({user.id}) | Mã: TICKET{ticket_num}",
        )
    except Exception as e:
        print(f"⚠️ [STORE PANEL] Không thể tạo kênh ticket: {e}")
        return None

    # Đăng ký mã thanh toán vào pending_payments
    register_payment_record(
        code=f"TICKET{ticket_num}",
        guild_id=guild.id,
        channel_id=ticket_channel.id,
        user_id=user.id,
        amount=product.get("price", 0),
        note=f"Mua {product['name']}",
    )

    try:
        from cogs.security_ticket_secret import record_ticket_opened
        await record_ticket_opened(guild, ticket_channel, user, product["name"], product.get("price_display", ""))
    except Exception:
        pass

    embed = discord.Embed(
        title=f"#TICKET{ticket_num}",
        description=(
            f"{user.mention} · **{product['name']}**\n"
            f"`{product.get('price_display', str(product.get('price', 0)) + 'đ')}` · Mã: `TICKET{ticket_num}` · Chờ nhận"
        ),
        color=COLOR_DARK,
    )

    view = TicketControlView(guild=guild) if TicketControlView else TicketDetailView(product=product, ticket_code=f"TICKET{ticket_num}")
    await ticket_channel.send(
        content=user.mention,
        embed=embed,
        view=view,
    )
    return ticket_channel


def load_panel_config() -> Dict[str, Any]:
    """Tải cấu hình tiêu đề, mô tả và banner của Bảng Bán Hàng từ config/panel_config.json."""
    if os.path.exists(PANEL_CONFIG_FILE):
        try:
            with open(PANEL_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {
        "title": "✨🛒 GIAN HÀNG SẢN PHẨM & DỊCH VỤ SỐ CHÍNH HÃNG 🛒✨",
        "description": (
            "Chào mừng quý khách đến với Store!\n"
            "Hệ thống cung cấp tài khoản bản quyền, Discord Nitro, tiện ích AI & dịch vụ số uy tín.\n\n"
            "🛡️ **CAM KẾT CHẤT LƯỢNG:**\n"
            "• ✅ **Bảo hành 1 đổi 1 Full thời gian** – Giao hàng siêu tốc trong 1 phút.\n"
            "• 🔒 **Bảo mật tuyệt đối:** Giao dịch qua Ticket riêng tư 1-1, chống lộ thông tin.\n"
            "• ⚡ **Thanh toán tự động:** Hỗ trợ quét mã VietQR tự động xác nhận số dư.\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        "banner_url": "https://i.postimg.cc/V6Y6xgqd/25e129f1fc122f74a6ba2a1a4db3184f.gif",
        "footer": "Hệ Thống Bán Hàng Tự Động 24/7"
    }


def save_panel_config(cfg: Dict[str, Any]) -> bool:
    """Lưu cấu hình tiêu đề, mô tả và banner vào config/panel_config.json."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(PANEL_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"⚠️ [STORE PANEL] Lỗi ghi {PANEL_CONFIG_FILE}: {e}")
        return False


# =============================================================================
# III. GIAO DIỆN UI EMBED & NÚT BẤM (INTERACTIVE VIEWS)
# =============================================================================
def _resolve_server_emojis(guild: Optional[discord.Guild], text: str) -> str:
    """Chuyển đổi :ten_emoji: và tự nâng <:ten:id> động sang <a:ten:id> (hỗ trợ cả App Emojis & đa server)."""
    if not text:
        return ""
    try:
        from bot import resolve_guild_emojis_in_text
        return resolve_guild_emojis_in_text(guild, text)
    except Exception:
        if not guild or not guild.emojis:
            return text or ""
        emoji_map = {e.name.lower(): str(e) for e in guild.emojis}
        return re.sub(
            r"(?<!<a)(?<!<):([a-zA-Z0-9_~-]{1,32}):(?!\d+>)",
            lambda m: emoji_map.get(m.group(1).lower(), m.group(0)),
            text,
        )


def _get_server_emojis_cycle(guild: Optional[discord.Guild]) -> List[str]:
    if not guild or not guild.emojis:
        return ["✨", "💎", "🔥", "⚡"]
    anim = [str(e) for e in guild.emojis if e.animated and e.available]
    stat = [str(e) for e in guild.emojis if not e.animated and e.available]
    res = anim + stat
    return res if res else ["✨", "💎", "🔥", "⚡"]


def build_store_panel_embed(guild: Optional[discord.Guild] = None, category_filter: Optional[str] = None) -> discord.Embed:
    """Embed Gian Hàng lowkey tối giản, ít text nhất."""
    guild_name = guild.name if guild else "Store"
    all_products = load_products()
    panel_cfg = load_panel_config()

    if category_filter:
        clean_filter = category_filter.strip().lower()
        products = [
            p for p in all_products
            if clean_filter in p.get("category", "").lower()
            or clean_filter in p.get("id", "").lower()
            or clean_filter in p.get("name", "").lower()
        ]
        if not products:
            products = all_products
            category_filter = None
    else:
        products = all_products

    categories: Dict[str, List[Dict[str, Any]]] = {}
    for p in products:
        cat = p.get("category", "Khác")
        categories.setdefault(cat, []).append(p)

    if category_filter:
        cat_display = list(categories.keys())[0] if categories else category_filter
        title = _resolve_server_emojis(guild, cat_display)
        desc = None
    else:
        raw_title = (panel_cfg.get("title") or "Store").strip()
        title = _resolve_server_emojis(guild, raw_title)
        desc_raw = (panel_cfg.get("description") or "").strip()
        desc = _resolve_server_emojis(guild, desc_raw.replace("{guild_name}", guild_name)) if desc_raw else None

    embed = discord.Embed(
        title=title,
        description=desc,
        color=COLOR_DARK,
    )

    for cat_name, items in list(categories.items())[:6]:
        item_lines = []
        for it in items[:8]:
            p_emoji = _resolve_server_emojis(guild, str(it.get("emoji") or "").strip())
            p_name = _resolve_server_emojis(guild, it.get("name", "Item"))
            full_name = f"{p_emoji} {p_name}".strip() if p_emoji else p_name
            item_lines.append(f"{full_name} — `{it.get('price_display', str(it.get('price')) + 'đ')}`")
        if len(items) > 8:
            item_lines.append(f"+{len(items) - 8} mục khác")
        embed.add_field(
            name=_resolve_server_emojis(guild, cat_name)[:256],
            value="\n".join(item_lines) if item_lines else "-",
            inline=False,
        )

    banner_url = None
    if guild:
        try:
            settings = get_guild_settings(guild.id)
            custom_b = (settings.get("pricelist_banner") or "").strip()
            if custom_b.lower() == "server" and guild.banner:
                banner_url = guild.banner.url
            elif custom_b.startswith("http"):
                banner_url = custom_b
        except Exception:
            pass
    if not banner_url:
        banner_url = (panel_cfg.get("banner_url") or "").strip() or None
    if not banner_url and guild and guild.banner:
        banner_url = guild.banner.url
    if banner_url:
        embed.set_image(url=banner_url)

    footer_text = (panel_cfg.get("footer") or "").strip()
    if footer_text:
        embed.set_footer(text=footer_text)
    return embed


class ProductSelectMenu(ui.Select):
    """Dropdown Menu cho phép khách chọn xem từng sản phẩm (Hỗ trợ Custom Emoji động & lọc theo danh mục)."""
    def __init__(self, category_filter: Optional[str] = None, guild: Optional[discord.Guild] = None):
        all_products = load_products()
        if category_filter:
            clean_filter = category_filter.strip().lower()
            products = [
                p for p in all_products
                if clean_filter in p.get("category", "").lower()
                or clean_filter in p.get("id", "").lower()
                or clean_filter in p.get("name", "").lower()
            ]
            if not products:
                products = all_products
        else:
            products = all_products

        parse_emj_fn = None
        try:
            from bot import parse_discord_emoji
            parse_emj_fn = parse_discord_emoji
        except Exception:
            parse_emj_fn = None

        products = products[:25]  # Discord giới hạn tối đa 25 options
        options = []
        for p in products:
            p_name = str(p.get("name") or "Sản phẩm").strip()
            p_price = p.get("price_display", str(p.get("price", 0)) + "đ")

            emoji = None
            label_text = p_name

            # 1. Ưu tiên trường emoji riêng nếu có
            raw_field_emj = str(p.get("emoji") or "").strip()
            if raw_field_emj and parse_emj_fn:
                emoji = parse_emj_fn(raw_field_emj, guild)

            # 2. Tách Custom Emoji (<a:ten:id>, <:ten:id>, :ten:) hoặc Unicode ở đầu tên sản phẩm
            m_lead_custom = re.match(r"^(<a?:[A-Za-z0-9_~-]{1,32}:\d{15,25}>|:[A-Za-z0-9_~-]{1,32}:)\s*", p_name)
            if m_lead_custom:
                tok = m_lead_custom.group(1)
                if emoji is None and parse_emj_fn:
                    emoji = parse_emj_fn(tok, guild)
                stripped = p_name[m_lead_custom.end():].strip()
                if stripped:
                    label_text = stripped
            elif emoji is None:
                first_char = p_name.split()[0] if p_name else ""
                if first_char and any(ord(c) > 127 for c in first_char) and len(first_char) <= 8:
                    emoji = first_char
                    stripped = p_name[len(first_char):].strip()
                    if stripped:
                        label_text = stripped

            # Dọn mọi thẻ <a?:ten:id> còn sót trong label dropdown (Discord không render thẻ emoji trong text label)
            label_clean = re.sub(r"<a?:[A-Za-z0-9_~-]{1,32}:\d{15,25}>\s*", "", label_text).strip() or p_name

            options.append(
                discord.SelectOption(
                    label=label_clean[:100],
                    value=p.get("id", "item"),
                    description=f"{p_price} · {p.get('stock', 'Còn hàng')}"[:100],
                    emoji=emoji if emoji else None,
                )
            )

        placeholder_txt = "Chọn sản phẩm..."
        try:
            from bot import load_menus_ui_config
            ph = load_menus_ui_config().get("store_panel_buttons", {}).get("select_placeholder")
            if ph:
                placeholder_txt = str(ph)[:100]
        except Exception:
            pass

        super().__init__(
            placeholder=placeholder_txt,
            min_values=1,
            max_values=1,
            options=options,
            custom_id="store_panel:select_product",
        )

    async def callback(self, interaction: discord.Interaction):
        selected_id = self.values[0]
        product = get_product_by_id(selected_id)
        if not product:
            return await interaction.response.send_message("Sản phẩm không tồn tại.", ephemeral=True)

        desc_lines = [
            f"**`{product.get('price_display', str(product.get('price', 0)) + 'đ')}`** · `{product.get('stock', 'Còn hàng')}`",
        ]
        if product.get("description"):
            desc_lines.append(product["description"])
        if product.get("warranty"):
            desc_lines.append(f"BH: {product['warranty']}")

        embed = discord.Embed(
            title=_resolve_server_emojis(interaction.guild, product["name"])[:256],
            description=_resolve_server_emojis(interaction.guild, "\n".join(desc_lines))[:4096],
            color=COLOR_DARK,
        )
        if product.get("image_url"):
            embed.set_image(url=product["image_url"])

        view = ProductActionView(product_id=selected_id, guild=interaction.guild)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


class ProductPanelMainView(ui.View):
    """View chính Gian Hàng (Lowkey minimal, Persistent 24/7)."""
    def __init__(self, category_filter: Optional[str] = None, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        self.category_filter = category_filter
        self.add_item(ProductSelectMenu(category_filter=category_filter, guild=guild))
        try:
            from bot import load_menus_ui_config, parse_discord_emoji
            spb = load_menus_ui_config().get("store_panel_buttons", {})
            btn_map = {
                "buy_ticket": self.open_buy_ticket_btn,
                "ask_ticket": self.open_general_ticket,
                "qr": self.view_general_qr,
                "warranty": self.view_warranty,
                "refresh": self.refresh_panel,
            }
            for k, btn_obj in btn_map.items():
                bc = spb.get(k)
                if isinstance(bc, dict):
                    lbl = str(bc.get("label") or "").strip()
                    if lbl:
                        btn_obj.label = lbl[:80]
                    raw_em = str(bc.get("emoji") or "").strip()
                    btn_obj.emoji = parse_discord_emoji(raw_em, guild) if raw_em else None
        except Exception:
            pass

    @ui.button(
        label="Mua",
        style=discord.ButtonStyle.secondary,
        custom_id="store_panel:btn_buy_ticket",
        row=1,
    )
    async def open_buy_ticket_btn(self, interaction: discord.Interaction, button: ui.Button):
        try:
            from bot import TicketCreateModal
            await interaction.response.send_modal(TicketCreateModal())
        except Exception:
            await interaction.response.send_modal(GeneralTicketModal())

    @ui.button(
        label="Hỏi / BH",
        style=discord.ButtonStyle.secondary,
        custom_id="store_panel:btn_general_ticket",
        row=1,
    )
    async def open_general_ticket(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(GeneralTicketModal())

    @ui.button(
        label="QR",
        style=discord.ButtonStyle.secondary,
        custom_id="store_panel:btn_general_qr",
        row=1,
    )
    async def view_general_qr(self, interaction: discord.Interaction, button: ui.Button):
        settings = get_guild_settings(interaction.guild_id)
        note = f"MUA HANG {interaction.user.name}"
        img_bytes, fallback_url = await fetch_qr_bytes(
            settings["bank_code"], settings["account_no"], settings["account_name"], 0, note
        )
        try:
            from bot import build_quick_qr_embed
            embed = build_quick_qr_embed(
                guild=interaction.guild,
                settings=settings,
                note=note,
                channel=interaction.channel,
            )
        except Exception:
            embed = discord.Embed(
                title="VietQR",
                description=f"`{settings['bank_code']}` · `{settings['account_no']}` · `{settings['account_name']}`\n```{note}```",
                color=COLOR_DARK,
            )
        if img_bytes:
            file_obj = discord.File(io.BytesIO(img_bytes), filename="vietqr_store.png")
            embed.set_image(url="attachment://vietqr_store.png")
            await interaction.response.send_message(embed=embed, file=file_obj, ephemeral=True)
        else:
            embed.set_image(url=fallback_url)
            await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(
        label="Bảo hành",
        style=discord.ButtonStyle.secondary,
        custom_id="store_panel:btn_warranty_policy",
        row=1,
    )
    async def view_warranty(self, interaction: discord.Interaction, button: ui.Button):
        try:
            from bot import build_warranty_embed
            embed = build_warranty_embed(interaction.guild)
        except Exception:
            embed = discord.Embed(title="Bảo hành", description="Bảo hành 1 đổi 1 qua ticket.", color=COLOR_DARK)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(
        label="Làm mới",
        style=discord.ButtonStyle.secondary,
        custom_id="store_panel:btn_refresh_panel",
        row=1,
    )
    async def refresh_panel(self, interaction: discord.Interaction, button: ui.Button):
        embed = build_store_panel_embed(interaction.guild, category_filter=self.category_filter)
        new_view = ProductPanelMainView(category_filter=self.category_filter, guild=interaction.guild)
        await interaction.response.edit_message(embed=embed, view=new_view)


class ProductActionView(ui.View):
    """Nút hành động sản phẩm lowkey: Mua ngay & VietQR."""
    def __init__(self, product_id: str, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=300)
        self.product_id = product_id
        try:
            from bot import load_menus_ui_config, parse_discord_emoji
            spb = load_menus_ui_config().get("store_panel_buttons", {})
            for k, btn_obj in (("buy_now", self.buy_now_btn), ("qr_now", self.qr_now_btn)):
                bc = spb.get(k)
                if isinstance(bc, dict):
                    lbl = str(bc.get("label") or "").strip()
                    if lbl:
                        btn_obj.label = lbl[:80]
                    raw_em = str(bc.get("emoji") or "").strip()
                    btn_obj.emoji = parse_discord_emoji(raw_em, guild) if raw_em else None
        except Exception:
            pass

    @ui.button(
        label="Mua ngay",
        style=discord.ButtonStyle.secondary,
    )
    async def buy_now_btn(self, interaction: discord.Interaction, button: ui.Button):
        product = get_product_by_id(self.product_id)
        if not product:
            return await interaction.response.send_message("Sản phẩm không tồn tại.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        ticket_ch = await create_private_purchase_ticket(interaction, product)
        if ticket_ch:
            await interaction.followup.send(f"Đã tạo: {ticket_ch.mention}", ephemeral=True)
        else:
            await interaction.followup.send("Không thể tạo ticket.", ephemeral=True)

    @ui.button(
        label="VietQR",
        style=discord.ButtonStyle.secondary,
    )
    async def qr_now_btn(self, interaction: discord.Interaction, button: ui.Button):
        product = get_product_by_id(self.product_id)
        if not product:
            return await interaction.response.send_message("❌ Sản phẩm không tồn tại.", ephemeral=True)

        settings = get_guild_settings(interaction.guild_id)
        amount = int(product.get("price", 0))
        memo_code = f"SP{random.randint(100, 999)}"
        add_info = f"MUA {product['id'][:6].upper()} {memo_code}"

        img_bytes, fallback_url = await fetch_qr_bytes(
            settings["bank_code"], settings["account_no"], settings["account_name"], amount, add_info
        )

        try:
            from bot import build_quick_qr_embed
            embed = build_quick_qr_embed(
                guild=interaction.guild,
                settings=settings,
                note=add_info,
                channel=interaction.channel,
                amount=amount,
                custom_title=f"QUÉT MÃ VIETQR MUA: {product['name']}",
            )
        except Exception:
            embed = discord.Embed(
                title=f"💳 QUÉT MÃ VIETQR MUA: {product['name']}",
                description=(
                    f"```text\nNgân hàng   : {settings['bank_code']}\nSố TK       : {settings['account_no']}\n"
                    f"Chủ TK      : {settings['account_name']}\nSố tiền     : {amount:,} VNĐ\nNội dung CK : {add_info}\n```"
                ),
                color=COLOR_CYAN,
            )
        if img_bytes:
            file_obj = discord.File(io.BytesIO(img_bytes), filename="vietqr_pay.png")
            embed.set_image(url="attachment://vietqr_pay.png")
            await interaction.response.send_message(embed=embed, file=file_obj, ephemeral=True)
        else:
            embed.set_image(url=fallback_url)
            await interaction.response.send_message(embed=embed, ephemeral=True)


class TicketDetailView(ui.View):
    """View thao tác nhanh trong kênh Ticket mua hàng vừa tạo (Hỗ trợ Persistent 24/7)."""
    def __init__(self, product: Optional[Dict[str, Any]] = None, ticket_code: str = ""):
        super().__init__(timeout=None)
        self.product = product or {}
        self.ticket_code = ticket_code

    @ui.button(
        label="💳 Quét VietQR Thanh Toán",
        style=discord.ButtonStyle.primary,
        custom_id="ticket_detail:vietqr",
        row=0,
    )
    async def show_ticket_qr(self, interaction: discord.Interaction, button: ui.Button):
        settings = get_guild_settings(interaction.guild_id)
        channel = interaction.channel

        # Tìm mã ticket từ state, topic hoặc tên kênh
        t_code = self.ticket_code
        if not t_code and channel and hasattr(channel, "topic") and channel.topic:
            m = re.search(r"TICKET\s*(\d+)", channel.topic.upper())
            if m:
                t_code = f"TICKET{m.group(1)}"
        if not t_code and channel and channel.name:
            m = re.search(r"(\d{4})", channel.name)
            if m:
                t_code = f"TICKET{m.group(1)}"
        if not t_code:
            t_code = f"TICKET{random.randint(1000, 9999)}"

        amount = int(self.product.get("price", 0)) if self.product else 0
        p_name = self.product.get("name", "Đơn hàng Store") if self.product else "Đơn hàng Store"

        if amount == 0 and channel:
            try:
                with get_db() as conn:
                    p_row = conn.execute(
                        "SELECT amount, note FROM pending_payments WHERE channel_id = ? ORDER BY id DESC LIMIT 1",
                        (channel.id,),
                    ).fetchone()
                    if p_row:
                        amount = int(p_row["amount"] or 0)
                        if p_row["note"]:
                            p_name = p_row["note"]
            except Exception:
                pass

        add_info = f"{t_code}"
        img_bytes, fallback_url = await fetch_qr_bytes(
            settings["bank_code"], settings["account_no"], settings["account_name"], amount, add_info
        )
        try:
            from bot import build_quick_qr_embed
            embed = build_quick_qr_embed(
                guild=interaction.guild,
                settings=settings,
                note=add_info,
                channel=channel,
                amount=amount,
                custom_title=f"THANH TOÁN: {p_name}",
            )
        except Exception:
            embed = discord.Embed(
                title=f"💳 THANH TOÁN: {p_name}",
                description=(
                    f"```text\nNgân hàng   : {settings['bank_code']}\nSố TK       : {settings['account_no']}\n"
                    f"Chủ TK      : {settings['account_name']}\nSố tiền     : {amount:,} VNĐ\nNội dung CK : {add_info}\n```"
                ),
                color=COLOR_CYAN,
            )
        if img_bytes:
            file_obj = discord.File(io.BytesIO(img_bytes), filename="ticket_qr.png")
            embed.set_image(url="attachment://ticket_qr.png")
            await interaction.response.send_message(embed=embed, file=file_obj, ephemeral=True)
        else:
            embed.set_image(url=fallback_url)
            await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(
        label="✅ Nhận Hỗ Trợ (Claim)",
        style=discord.ButtonStyle.success,
        custom_id="ticket_detail:claim",
        row=0,
    )
    async def claim_btn(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.user.guild_permissions.manage_messages:
            return await interaction.response.send_message("❌ Chỉ Nhân viên / Admin mới có quyền nhận hỗ trợ Ticket này!", ephemeral=True)
        button.disabled = True
        button.label = f"Đã nhận: {interaction.user.display_name}"
        await interaction.response.edit_message(view=self)
        await interaction.channel.send(f"✨ Quản trị viên {interaction.user.mention} đã tiếp nhận đơn hàng. Đang chuẩn bị gửi thông tin cho bạn!")

    @ui.button(
        label="⏹️ Đóng Giao Dịch",
        style=discord.ButtonStyle.danger,
        custom_id="ticket_detail:close",
        row=0,
    )
    async def close_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message("⏳ **Đang hoàn tất và đóng phòng giao dịch sau 5 giây...**")
        await asyncio.sleep(5)
        try:
            await interaction.channel.delete(reason=f"Đóng ticket bởi {interaction.user}")
        except Exception:
            pass


class GeneralTicketModal(ui.Modal, title="❓ Mở Ticket Hỏi Đáp / Bảo Hành"):
    """Modal cho khách mở ticket hỏi đáp / tư vấn / bảo hành (đưa vào danh mục ❓ TICKET HỎI ĐÁP - BH)."""
    service_input = ui.TextInput(
        label="Vấn đề cần hỏi / Sản phẩm cần bảo hành",
        placeholder="VD: Hỏi tư vấn gói Nitro / Bảo hành tài khoản Netflix...",
        required=True,
        max_length=100,
    )
    note_input = ui.TextInput(
        label="Chi tiết câu hỏi / Yêu cầu",
        style=discord.TextStyle.paragraph,
        placeholder="VD: Mình muốn hỏi về gói 1 năm hoặc báo lỗi tài khoản...",
        required=False,
        default="Hỗ trợ tư vấn & bảo hành 1-1",
        max_length=300,
    )

    async def on_submit(self, interaction: discord.Interaction):
        fake_prod = {
            "id": "hoidap",
            "name": self.service_input.value.strip(),
            "price": 0,
            "price_display": "Tư vấn / Bảo hành",
            "stock": "Hỗ trợ 1-1",
            "category": "Hỏi đáp & Bảo hành",
            "description": self.note_input.value.strip(),
            "warranty": "Bảo hành 1 đổi 1",
            "image_url": "",
        }
        await interaction.response.defer(ephemeral=True)
        ticket_ch = await create_private_purchase_ticket(interaction, fake_prod, ticket_type="ask")
        if ticket_ch:
            await interaction.followup.send(
                f"✅ **Đã tạo phòng Hỏi Đáp / Bảo Hành của bạn tại:** {ticket_ch.mention}", ephemeral=True
            )
        else:
            await interaction.followup.send("⚠️ Không thể tạo phòng lúc này.", ephemeral=True)


class AddProductModal(ui.Modal, title="➕ Thêm Sản Phẩm Mới Vào Bảng"):
    """Modal dành cho Chủ Shop thêm sản phẩm mới nhanh chóng."""
    id_input = ui.TextInput(
        label="Mã định danh (ID không dấu, viết liền)",
        placeholder="VD: netflix_3m, spotify_vinhvien, claude_pro...",
        required=True,
        max_length=30,
    )
    name_input = ui.TextInput(
        label="Tên sản phẩm hiển thị (Kèm Emoji)",
        placeholder="VD: 🍿 Netflix 3 Tháng / 🚀 Nitro Gaming...",
        required=True,
        max_length=80,
    )
    price_input = ui.TextInput(
        label="Giá bán (Chỉ nhập số nguyên VNĐ)",
        placeholder="VD: 150000 (tức 150.000 VNĐ)",
        required=True,
        max_length=15,
    )
    category_input = ui.TextInput(
        label="Danh mục sản phẩm",
        placeholder="VD: Discord Nitro / Tài Khoản AI / Phim & Giải Trí...",
        required=True,
        default="Dịch vụ số",
        max_length=50,
    )
    desc_input = ui.TextInput(
        label="Mô tả quyền lợi & Link ảnh (Nếu có)",
        style=discord.TextStyle.paragraph,
        placeholder="VD: Bảo hành 1 đổi 1. Link ảnh: https://i.postimg.cc/...gif",
        required=True,
        max_length=400,
    )

    async def on_submit(self, interaction: discord.Interaction):
        p_id = re.sub(r"[^a-zA-Z0-9_]", "", self.id_input.value.strip().lower())
        if not p_id:
            return await interaction.response.send_message("❌ ID sản phẩm không hợp lệ!", ephemeral=True)

        try:
            price = int(re.sub(r"[^\d]", "", self.price_input.value.strip()))
        except ValueError:
            price = 0

        # Trích xuất link ảnh nếu có trong mô tả
        desc_text = self.desc_input.value.strip()
        m_img = re.search(r"https?://\S+\.(?:gif|png|jpg|jpeg|webp)", desc_text, flags=re.I)
        img_url = m_img.group(0) if m_img else ""
        if img_url:
            desc_text = desc_text.replace(img_url, "").strip()

        new_item = {
            "id": p_id,
            "name": self.name_input.value.strip(),
            "category": self.category_input.value.strip(),
            "price": price,
            "price_display": f"{price:,}đ",
            "stock": "Sẵn sàng giao ngay ✅",
            "badge": "Mới",
            "description": desc_text,
            "warranty": "Bảo hành 1 đổi 1 Full thời gian.",
            "image_url": img_url,
        }

        products = load_products()
        # Nếu ID đã tồn tại thì ghi đè, ngược lại thêm mới
        replaced = False
        for i, item in enumerate(products):
            if item.get("id") == p_id:
                products[i] = new_item
                replaced = True
                break
        if not replaced:
            products.append(new_item)

        save_products(products)
        await interaction.response.send_message(
            f"✅ **Đã {'cập nhật' if replaced else 'thêm'} thành công sản phẩm:** **{new_item['name']}** (Mã: `{p_id}`)!\n"
            f"💡 Gõ `>storepanel` hoặc bấm `[🔄 Làm Mới Bảng]` để bảng bán hàng tự động nạp món mới.",
            ephemeral=True,
        )


# =============================================================================
# IV. COG CLASS & COMMANDS QUẢN LÝ BẢNG BÁN HÀNG
# =============================================================================
class ProductPanelCog(commands.Cog, name="StoreProductPanel"):
    """Module quản lý Bảng Bán Hàng Tự Động & Chống quét cấm chat Discord."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="storepanel", aliases=["taobang", "banhang", "bangbanhang"])
    @commands.has_permissions(manage_messages=True)
    async def cmd_storepanel(self, ctx: commands.Context, *, category: Optional[str] = None):
        """Gửi Bảng Bán Sản Phẩm tương tác tự động vào kênh hiện tại (Có thể lọc riêng theo danh mục)."""
        try:
            await ctx.message.delete()
        except Exception:
            pass

        embed = build_store_panel_embed(ctx.guild, category_filter=category)
        view = ProductPanelMainView(category_filter=category, guild=ctx.guild)
        msg = await ctx.send(embed=embed, view=view)
        filter_str = f" [Danh mục: {category}]" if category else " [Toàn bộ]"
        print(f"🛒 [STORE PANEL] Đã tạo Bảng Bán Hàng tại #{ctx.channel.name} ({ctx.guild.name}){filter_str} - MsgID: {msg.id}")

    @commands.group(name="sanpham", aliases=["sp"], invoke_without_command=True)
    @commands.has_permissions(manage_messages=True)
    async def group_sanpham(self, ctx: commands.Context):
        """Lệnh quản lý kho sản phẩm bán hàng."""
        embed = discord.Embed(
            title="🛍️ HỆ THỐNG QUẢN LÝ BẢNG BÁN SẢN PHẨM",
            description=(
                "**Các lệnh dành cho Chủ Shop:**\n\n"
                "• `>storepanel` (hoặc `>taobang`): **Tạo Bảng Bán Hàng tương tác** ngay trong kênh này!\n"
                "• `>sanpham list`: Xem toàn bộ danh sách sản phẩm & ID.\n"
                "• `>sanpham add`: Mở Modal trên Discord để thêm sản phẩm mới siêu nhanh.\n"
                "• `>sanpham del <id>`: Xóa một sản phẩm khỏi danh mục.\n"
                "• `>sanpham setimg <id> <link_ảnh>`: Đổi ảnh đại diện / GIF cho sản phẩm.\n"
                "• `>sanpham setprice <id> <giá>`: Cập nhật giá sản phẩm.\n"
                "• `>sanpham reset`: Khôi phục lại 10 sản phẩm mẫu ban đầu.\n\n"
                "🛡️ *Khi dùng Bảng Bán Hàng, Bot sẽ tự động trả lời khách & mở Ticket, bạn không lo bị Discord quét cấm chat nữa!*"
            ),
            color=COLOR_CYAN,
        )
        await ctx.reply(embed=embed)

    @group_sanpham.command(name="panel")
    @commands.has_permissions(manage_messages=True)
    async def sp_panel(self, ctx: commands.Context):
        """Tạo bảng bán hàng (alias)."""
        await self.cmd_storepanel(ctx)

    @group_sanpham.command(name="list")
    @commands.has_permissions(manage_messages=True)
    async def sp_list(self, ctx: commands.Context):
        """Xem danh sách toàn bộ sản phẩm hiện tại."""
        products = load_products()
        if not products:
            return await ctx.reply("⚠️ Hiện chưa có sản phẩm nào trong file catalog! Gõ `>sanpham reset` để tạo mẫu.")

        embed = discord.Embed(
            title=f"📋 DANH SÁCH SẢN PHẨM HIỆN CÓ ({len(products)} món)",
            color=COLOR_GOLD,
        )
        for idx, p in enumerate(products, 1):
            p_img = " [Có Ảnh]" if p.get("image_url") else ""
            embed.add_field(
                name=f"{idx}. {p['name']}",
                value=(
                    f"┃ 🔑 **ID:** `{p['id']}`\n"
                    f"┃ 💵 **Giá:** `{p.get('price_display', str(p.get('price', 0)) + 'đ')}`\n"
                    f"┃ 📁 **Danh mục:** `{p.get('category', 'Khác')}`{p_img}\n"
                    f"┃ 📦 **Kho:** `{p.get('stock', 'Có sẵn')}`"
                ),
                inline=True,
            )
        embed.set_footer(text="Dùng >sanpham del <id> để xóa | >sanpham setimg <id> <link> để gắn ảnh")
        await ctx.reply(embed=embed)

    @group_sanpham.command(name="add")
    @commands.has_permissions(manage_messages=True)
    async def sp_add(self, ctx: commands.Context):
        """Mở Modal thêm sản phẩm."""
        # Gửi nút bấm để kích hoạt Modal
        class TriggerAddModalView(ui.View):
            @ui.button(label="➕ Bấm Vào Đây Để Nhập Thông Tin Sản Phẩm", style=discord.ButtonStyle.success)
            async def open_modal(self, interaction: discord.Interaction, button: ui.Button):
                await interaction.response.send_modal(AddProductModal())

        await ctx.reply("👉 Vui lòng bấm nút bên dưới để mở biểu mẫu thêm sản phẩm:", view=TriggerAddModalView())

    @group_sanpham.command(name="del", aliases=["delete", "remove"])
    @commands.has_permissions(manage_messages=True)
    async def sp_del(self, ctx: commands.Context, product_id: str):
        """Xóa sản phẩm theo ID."""
        products = load_products()
        clean_id = product_id.strip().lower()
        new_list = [p for p in products if p.get("id", "").strip().lower() != clean_id]
        if len(new_list) == len(products):
            return await ctx.reply(f"❌ Không tìm thấy sản phẩm nào có ID là `{clean_id}`.")

        save_products(new_list)
        await ctx.reply(f"✅ Đã xóa thành công sản phẩm `{clean_id}` khỏi danh mục Store!")

    @group_sanpham.command(name="setimg")
    @commands.has_permissions(manage_messages=True)
    async def sp_setimg(self, ctx: commands.Context, product_id: str, image_url: str):
        """Gán link ảnh trực tiếp (Direct Link Postimg / Imgur) cho sản phẩm."""
        products = load_products()
        clean_id = product_id.strip().lower()
        clean_url = image_url.strip().strip("<>\"'")

        found = False
        for p in products:
            if p.get("id", "").strip().lower() == clean_id:
                p["image_url"] = clean_url
                found = True
                break

        if not found:
            return await ctx.reply(f"❌ Không tìm thấy sản phẩm có ID `{clean_id}`.")

        save_products(products)
        embed = discord.Embed(
            title="🖼️ ĐÃ CẬP NHẬT ẢNH SẢN PHẨM THÀNH CÔNG",
            description=f"┃ 🔑 **ID:** `{clean_id}`\n┃ 🔗 **Link ảnh:** `{clean_url}`",
            color=COLOR_SUCCESS,
        )
        embed.set_image(url=clean_url)
        await ctx.reply(embed=embed)

    @group_sanpham.command(name="setprice")
    @commands.has_permissions(manage_messages=True)
    async def sp_setprice(self, ctx: commands.Context, product_id: str, new_price: str):
        """Cập nhật giá bán cho sản phẩm."""
        products = load_products()
        clean_id = product_id.strip().lower()
        try:
            price_val = int(re.sub(r"[^\d]", "", new_price))
        except ValueError:
            return await ctx.reply("❌ Giá tiền phải là số nguyên (VD: 50000, 120k...)")

        found = False
        for p in products:
            if p.get("id", "").strip().lower() == clean_id:
                p["price"] = price_val
                p["price_display"] = f"{price_val:,}đ"
                found = True
                break

        if not found:
            return await ctx.reply(f"❌ Không tìm thấy sản phẩm có ID `{clean_id}`.")

        save_products(products)
        await ctx.reply(f"✅ Đã đổi giá sản phẩm `{clean_id}` thành **{price_val:,} VNĐ**!")

    @group_sanpham.command(name="setstock")
    @commands.has_permissions(manage_messages=True)
    async def sp_setstock(self, ctx: commands.Context, product_id: str, *, stock_text: str):
        """Cập nhật trạng thái kho cho sản phẩm (VD: >sanpham setstock nitro_basic Còn 5 cái)."""
        products = load_products()
        clean_id = product_id.strip().lower()
        found = False
        for p in products:
            if p.get("id", "").strip().lower() == clean_id:
                p["stock"] = stock_text.strip()
                found = True
                break

        if not found:
            return await ctx.reply(f"❌ Không tìm thấy sản phẩm có ID `{clean_id}`.")

        save_products(products)
        await ctx.reply(f"✅ Đã đổi trạng thái kho của `{clean_id}` thành: **{stock_text.strip()}**!")

    @group_sanpham.command(name="setbanner")
    @commands.has_permissions(manage_messages=True)
    async def sp_setbanner(self, ctx: commands.Context, image_url: str):
        """Đổi ảnh Banner chính của Bảng Bán Hàng (Dùng Direct Link Postimg/Imgur)."""
        clean_url = image_url.strip().strip("<>\"'")
        cfg = load_panel_config()
        cfg["banner_url"] = clean_url
        save_panel_config(cfg)

        embed = discord.Embed(
            title="🖼️ ĐÃ ĐỔI BANNER BẢNG BÁN HÀNG THÀNH CÔNG",
            description=f"🔗 **Link ảnh:** `{clean_url}`\n👉 *Bấm nút [🔄 Làm Mới Bảng] trên bảng để xem thay đổi!*",
            color=COLOR_SUCCESS,
        )
        embed.set_image(url=clean_url)
        await ctx.reply(embed=embed)

    @group_sanpham.command(name="settitle")
    @commands.has_permissions(manage_messages=True)
    async def sp_settitle(self, ctx: commands.Context, *, new_title: str):
        """Đổi tiêu đề chính của Bảng Bán Hàng."""
        cfg = load_panel_config()
        cfg["title"] = new_title.strip()
        save_panel_config(cfg)
        await ctx.reply(f"✅ Đã đổi tiêu đề bảng thành: **{new_title.strip()}**\n👉 *Bấm [🔄 Làm Mới Bảng] trên bảng để áp dụng!*")

    @group_sanpham.command(name="setdesc")
    @commands.has_permissions(manage_messages=True)
    async def sp_setdesc(self, ctx: commands.Context, *, new_desc: str):
        """Đổi nội dung mô tả / lời chào của Bảng Bán Hàng."""
        cfg = load_panel_config()
        cfg["description"] = new_desc.strip()
        save_panel_config(cfg)
        await ctx.reply("✅ Đã cập nhật mô tả của Bảng Bán Hàng!\n👉 *Bấm [🔄 Làm Mới Bảng] trên bảng để áp dụng!*")

    @group_sanpham.command(name="reset")
    @commands.has_permissions(manage_messages=True)
    async def sp_reset(self, ctx: commands.Context):
        """Khôi phục lại danh mục 10 sản phẩm mẫu ban đầu."""
        default_items = get_default_catalog()
        save_products(default_items)
        await ctx.reply(f"✅ Đã khôi phục danh mục thành công với **{len(default_items)} sản phẩm mẫu**!")

    # Slash Commands
    @app_commands.command(name="storepanel", description="Tạo Bảng Bán Sản Phẩm tương tác tự động vào kênh này (có thể lọc danh mục riêng)")
    @app_commands.describe(category="Lọc riêng theo danh mục hoặc từ khóa (VD: nitro, ai, netflix, học tập)")
    @app_commands.default_permissions(manage_messages=True)
    async def slash_storepanel(self, interaction: discord.Interaction, category: Optional[str] = None):
        embed = build_store_panel_embed(interaction.guild, category_filter=category)
        view = ProductPanelMainView(category_filter=category, guild=interaction.guild)
        await interaction.channel.send(embed=embed, view=view)
        cat_note = f" cho danh mục **{category}**" if category else ""
        await interaction.response.send_message(f"✅ Đã tạo Bảng Bán Hàng{cat_note} thành công!", ephemeral=True)


# =============================================================================
# V. SETUP EXTENSION LOADER
# =============================================================================
async def setup(bot: commands.Bot):
    """Đăng ký Cog và Persistent Views vào Bot."""
    ensure_products_file()
    # Đăng ký Persistent Views để các nút bấm hoạt động mãi mãi sau khi reload
    bot.add_view(ProductPanelMainView())
    bot.add_view(TicketDetailView())
    await bot.add_cog(ProductPanelCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.product_panel (Bảng Bán Sản Phẩm Tự Động)")
