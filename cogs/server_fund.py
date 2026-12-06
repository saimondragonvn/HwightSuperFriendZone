# -*- coding: utf-8 -*-
"""
=============================================================================
COG: SERVER FUND & DONATION LEADERBOARD (MÃ QR QUỸ & THÔNG BÁO TING TING)
Phiên bản: discord.py v2.x | SQLite Database: bot_data.db
Tính năng chính:
  • Tạo mã VietQR ủng hộ Quỹ Server (hỗ trợ số tiền động & cố định).
  • Tích hợp Auto Check Bill (qua Webhook ngân hàng SePay / Casso).
  • Tự động cộng tiền vào Bảng Quỹ (Bảng vàng Top Donate & Tổng số dư).
  • Bắn thông báo Ting Ting kèm nội dung chuyển khoản chi tiết vào kênh riêng đã setup.
  • Bảng Quỹ Live tự động cập nhật số dư theo thời gian thực (Live Board).
  • Hỗ trợ quản lý thu - chi quỹ minh bạch (Sao kê công khai).
=============================================================================
"""

import os
import re
import io
import time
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

# Bảng màu
COLOR_STORE = 0x2B2D31
COLOR_GOLD = 0xF1C40F       # Màu vàng hoàng kim cho Bảng Quỹ
COLOR_SUCCESS = 0x2ECC71    # Màu xanh lá nhận tiền thành công
COLOR_CYAN = 0x00FFFF       # Màu xanh viền
COLOR_DANGER = 0xE74C3C     # Màu đỏ chi tiêu/hủy

# Xác định đường dẫn Database SQLite
railway_vol = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
if os.getenv("DB_PATH"):
    DB_PATH = os.getenv("DB_PATH")
elif railway_vol:
    DB_PATH = os.path.join(railway_vol, "bot_data.db")
elif os.path.isdir("/data"):
    DB_PATH = "/data/bot_data.db"
else:
    DB_PATH = "bot_data.db"

# Cấu hình ngân hàng mặc định từ môi trường
ENV_BANK_CODE = os.getenv("BANK_CODE", "MB")
ENV_ACCOUNT_NO = os.getenv("ACCOUNT_NO", "0000000000")
ENV_ACCOUNT_NAME = os.getenv("ACCOUNT_NAME", "CHU QUY SERVER")


# =============================================================================
# I. KHỞI TẠO VÀ QUẢN LÝ DATABASE QUỸ (SQLite)
# =============================================================================
def get_db():
    """Tạo kết nối tới SQLite database với row_factory dict."""
    db_dir = os.path.dirname(DB_PATH)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_fund_db():
    """Khởi tạo các bảng dữ liệu cho tính năng Quỹ Server."""
    with get_db() as conn:
        c = conn.cursor()
        # 1. Bảng cấu hình Quỹ của từng Server
        c.execute("""
            CREATE TABLE IF NOT EXISTS server_fund_settings (
                guild_id INTEGER PRIMARY KEY,
                channel_id INTEGER DEFAULT 0,
                board_channel_id INTEGER DEFAULT 0,
                board_message_id INTEGER DEFAULT 0,
                bank_code TEXT DEFAULT '',
                account_no TEXT DEFAULT '',
                account_name TEXT DEFAULT '',
                goal_amount INTEGER DEFAULT 5000000,
                goal_title TEXT DEFAULT 'Quỹ Duy Trì Server & Phát Triển Bot',
                memo_prefix TEXT DEFAULT 'QUY',
                fund_name TEXT DEFAULT 'QUỸ SERVER & COMMUNITY'
            )
        """)
        # Migration an toàn nếu bảng đã tồn tại
        cols = [r["name"] for r in c.execute("PRAGMA table_info(server_fund_settings)").fetchall()]
        if "board_channel_id" not in cols:
            c.execute("ALTER TABLE server_fund_settings ADD COLUMN board_channel_id INTEGER DEFAULT 0")
        if "board_message_id" not in cols:
            c.execute("ALTER TABLE server_fund_settings ADD COLUMN board_message_id INTEGER DEFAULT 0")
        if "goal_amount" not in cols:
            c.execute("ALTER TABLE server_fund_settings ADD COLUMN goal_amount INTEGER DEFAULT 5000000")
        if "goal_title" not in cols:
            c.execute("ALTER TABLE server_fund_settings ADD COLUMN goal_title TEXT DEFAULT 'Quỹ Duy Trì Server & Phát Triển Bot'")

        # 2. Bảng lưu trữ lịch sử các khoản đóng góp (Donations)
        c.execute("""
            CREATE TABLE IF NOT EXISTS server_fund_donations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                user_id INTEGER DEFAULT 0,
                donor_name TEXT DEFAULT 'Nhà Hảo Tâm Ẩn Danh',
                amount INTEGER DEFAULT 0,
                content TEXT DEFAULT '',
                tx_code TEXT DEFAULT '',
                created_at TEXT,
                timestamp REAL
            )
        """)

        # 3. Bảng lưu trữ các khoản chi tiêu từ Quỹ (Expenses)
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


# =============================================================================
# II. HÀM TIỆN ÍCH
# =============================================================================
def parse_smart_amount(val_str: str) -> int:
    """Chuyển đổi các định dạng 50k, 1m, 2tr5 sang số nguyên VNĐ."""
    s = val_str.strip().lower().replace(",", "").replace("_", "")
    m_mid = re.match(r"^(\d+)(tr|m|k)(\d+)$", s)
    if m_mid:
        main_part, unit, sub_part = m_mid.groups()
        mult = 1_000_000 if unit in ("tr", "m") else 1_000
        sub_val = int(sub_part) * (mult // (10 ** len(sub_part)))
        return int(main_part) * mult + sub_val

    m_suffix = re.match(r"^(\d+(?:\.\d+)?)\s*(k|m|tr|b|ty)?$", s)
    if not m_suffix:
        raise ValueError("Số tiền không hợp lệ.")
    num_str, unit = m_suffix.groups()
    num = float(num_str)
    multipliers = {
        None: 1,
        "k": 1_000,
        "m": 1_000_000,
        "tr": 1_000_000,
        "b": 1_000_000_000,
        "ty": 1_000_000_000,
    }
    return int(num * multipliers[unit])


def format_vnd(amount: int) -> str:
    """Định dạng số tiền VNĐ."""
    return f"{amount:,}".replace(",", ".") + " VNĐ"


def render_progress_bar(current: int, goal: int, length: int = 16) -> str:
    """Tạo thanh tiến trình phần trăm dạng thanh ký tự."""
    if goal <= 0:
        return "100.0%"
    ratio = min(max(current / goal, 0.0), 1.0)
    percent = (current / goal) * 100
    filled = int(round(length * ratio))
    bar = "█" * filled + "░" * (length - filled)
    return f"`[{bar}]` **{percent:.1f}%**"


async def fetch_qr_bytes(bank_code: str, account_no: str, account_name: str, amount: int, add_info: str) -> Tuple[Optional[bytes], str]:
    """Tải trực tiếp ảnh QR từ SePay / VietQR về RAM gửi đính kèm Discord."""
    bank_clean = quote(bank_code.strip().upper())
    acc_clean = quote(account_no.strip())
    name_clean = quote(account_name.strip().upper())
    info_clean = quote(add_info.strip())

    sepay_url = f"https://qr.sepay.vn/img?bank={bank_clean}&acc={acc_clean}&template=compact&amount={amount}&des={info_clean}"
    vietqr_url = f"https://img.vietqr.io/image/{bank_clean}-{acc_clean}-compact2.png?accountName={name_clean}&amount={amount}&addInfo={info_clean}"

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    }
    async with aiohttp.ClientSession() as session:
        for url in [sepay_url, vietqr_url]:
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=4)) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        if len(data) > 1000:
                            return data, url
            except Exception:
                continue

    return None, sepay_url


# =============================================================================
# III. TRUY VẤN VÀ CẬP NHẬT DỮ LIỆU QUỸ
# =============================================================================
def get_fund_settings(guild_id: int) -> Dict[str, Any]:
    """Lấy thông tin cấu hình Quỹ của server."""
    with get_db() as conn:
        row = conn.execute("SELECT * FROM server_fund_settings WHERE guild_id = ?", (guild_id,)).fetchone()
        if row:
            return dict(row)

        # Nếu chưa có, thử lấy bank_code, account_no từ store_settings của bot.py
        store_row = conn.execute("SELECT bank_code, account_no, account_name FROM store_settings WHERE guild_id = ?", (guild_id,)).fetchone()
        b_code = (store_row["bank_code"] if store_row and store_row["bank_code"] else ENV_BANK_CODE)
        a_no = (store_row["account_no"] if store_row and store_row["account_no"] else ENV_ACCOUNT_NO)
        a_name = (store_row["account_name"] if store_row and store_row["account_name"] else ENV_ACCOUNT_NAME)

        conn.execute("""
            INSERT OR IGNORE INTO server_fund_settings (guild_id, bank_code, account_no, account_name)
            VALUES (?, ?, ?, ?)
        """, (guild_id, b_code, a_no, a_name))
        conn.commit()

        row = conn.execute("SELECT * FROM server_fund_settings WHERE guild_id = ?", (guild_id,)).fetchone()
        return dict(row) if row else {
            "guild_id": guild_id,
            "channel_id": 0,
            "board_channel_id": 0,
            "board_message_id": 0,
            "bank_code": b_code,
            "account_no": a_no,
            "account_name": a_name,
            "goal_amount": 5000000,
            "goal_title": "Quỹ Duy Trì Server & Phát Triển Bot",
            "memo_prefix": "QUY",
            "fund_name": "QUỸ SERVER & COMMUNITY"
        }


def update_fund_settings(guild_id: int, **kwargs):
    """Cập nhật các trường cấu hình Quỹ."""
    settings = get_fund_settings(guild_id)
    fields = []
    values = []
    for k, v in kwargs.items():
        fields.append(f"{k} = ?")
        values.append(v)
    values.append(guild_id)
    with get_db() as conn:
        conn.execute(f"UPDATE server_fund_settings SET {', '.join(fields)} WHERE guild_id = ?", values)
        conn.commit()


def get_fund_stats(guild_id: int) -> Dict[str, Any]:
    """Tính toán toàn bộ số liệu thống kê thu chi của Quỹ."""
    with get_db() as conn:
        # Tổng ủng hộ
        r_donations = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) as total, COUNT(*) as cnt FROM server_fund_donations WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()
        total_donated = r_donations["total"]
        donation_count = r_donations["cnt"]

        # Tổng chi tiêu
        r_expenses = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) as total FROM server_fund_expenses WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()
        total_spent = r_expenses["total"]

        # Số dư thực tế
        current_balance = total_donated - total_spent

        # Top 10 Nhà Hảo Tâm
        top_rows = conn.execute("""
            SELECT user_id, donor_name, SUM(amount) as user_total, COUNT(*) as times
            FROM server_fund_donations
            WHERE guild_id = ?
            GROUP BY CASE WHEN user_id > 0 THEN user_id ELSE donor_name END
            ORDER BY user_total DESC
            LIMIT 10
        """, (guild_id,)).fetchall()
        top_donors = [dict(r) for r in top_rows]

        # 5 Giao dịch gần nhất
        recent_rows = conn.execute("""
            SELECT * FROM server_fund_donations
            WHERE guild_id = ?
            ORDER BY id DESC
            LIMIT 5
        """, (guild_id,)).fetchall()
        recent_donations = [dict(r) for r in recent_rows]

        return {
            "total_donated": total_donated,
            "donation_count": donation_count,
            "total_spent": total_spent,
            "current_balance": current_balance,
            "top_donors": top_donors,
            "recent_donations": recent_donations
        }


# =============================================================================
# IV. GIAO DIỆN EMBED BẢNG QUỸ & THÔNG BÁO TING TING
# =============================================================================
def build_fund_board_embed(guild: discord.Guild) -> discord.Embed:
    """Tạo Embed Bảng Vàng Quỹ Server hoàn chỉnh, đẹp mắt và chi tiết."""
    settings = get_fund_settings(guild.id)
    stats = get_fund_stats(guild.id)

    curr_bal = stats["current_balance"]
    goal_amt = settings.get("goal_amount", 5000000) or 5000000
    goal_title = settings.get("goal_title", "Quỹ Duy Trì Server & Phát Triển Bot")
    fund_name = settings.get("fund_name", "QUỸ SERVER & COMMUNITY")

    bank_code = settings.get("bank_code") or ENV_BANK_CODE
    account_no = settings.get("account_no") or ENV_ACCOUNT_NO
    account_name = settings.get("account_name") or ENV_ACCOUNT_NAME
    memo_prefix = settings.get("memo_prefix", "QUY")

    prog_str = render_progress_bar(curr_bal, goal_amt, length=16)

    desc = (
        f"**Chào mừng bạn đến với {fund_name}!**\n"
        f"Mọi khoản đóng góp của bạn đều được tự động ghi nhận, tích lũy vào Bảng Vàng vinh danh "
        f"và sử dụng 100% minh bạch để phát triển cộng đồng.\n"
        f"──────────────────────────────────────────\n"
        f"💰 **Số Dư Quỹ Hiện Tại :** `{format_vnd(curr_bal)}`\n"
        f"🎯 **Mục Tiêu:** `{format_vnd(goal_amt)}` ({goal_title})\n"
        f"📊 **Tiến Độ:** {prog_str}\n"
        f"📈 **Thống kê:** Đã nhận `{format_vnd(stats['total_donated'])}` ({stats['donation_count']} lượt) "
        f"| Đã chi `{format_vnd(stats['total_spent'])}`\n"
        f"──────────────────────────────────────────"
    )

    embed = discord.Embed(
        title=f"🏛️ BẢNG VÀNG QUỸ SERVER — {guild.name.upper()}",
        description=desc,
        color=COLOR_GOLD,
        timestamp=datetime.now(VN_TZ)
    )

    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    # 1. BẢNG VÀNG TOP NHÀ HẢO TÂM
    top_lines = []
    medals = ["🥇", "🥈", "🥉", "🎖️", "🎖️", "🎖️", "🎖️", "🎖️", "🎖️", "🎖️"]
    for idx, d in enumerate(stats["top_donors"]):
        medal = medals[idx] if idx < len(medals) else "▫️"
        u_id = d.get("user_id", 0)
        u_mention = f"<@{u_id}>" if u_id > 0 else f"`{d.get('donor_name')}`"
        u_amt = format_vnd(d.get("user_total", 0))
        u_times = d.get("times", 1)
        top_lines.append(f"{medal} **Hạng {idx + 1}:** {u_mention} — `{u_amt}` *({u_times} lần)*")

    if not top_lines:
        top_lines.append("*(Chưa có nhà hảo tâm nào. Hãy là người đầu tiên ủng hộ quỹ nhé!)*")

    embed.add_field(
        name="🏆 TOP NHÀ HẢO TÂM HÀNG ĐẦU",
        value="\n".join(top_lines),
        inline=False
    )

    # 2. LỊCH SỬ ĐÓNG GÓP GẦN ĐÂY
    recent_lines = []
    for r in stats["recent_donations"]:
        u_id = r.get("user_id", 0)
        u_str = f"<@{u_id}>" if u_id > 0 else f"`{r.get('donor_name')}`"
        amt_str = format_vnd(r.get("amount", 0))
        t_str = r.get("created_at", "")
        # Lấy nội dung ngắn gọn
        c_str = r.get("content", "").strip()
        c_short = f" — *\"{c_str[:40]}\"*" if c_str else ""
        recent_lines.append(f"• `+{amt_str}` từ {u_str}{c_short} `({t_str})`")

    if not recent_lines:
        recent_lines.append("*(Chưa có giao dịch gần đây)*")

    embed.add_field(
        name="🕒 ĐÓNG GÓP MỚI NHẤT",
        value="\n".join(recent_lines),
        inline=False
    )

    # 3. THÔNG TIN CHUYỂN KHOẢN TỰ ĐỘNG
    embed.add_field(
        name="💳 THÔNG TIN TÀI KHOẢN QUỸ (AUTO CHECK BILL)",
        value=(
            f"• **Ngân hàng:** `{bank_code}`\n"
            f"• **Số tài khoản:** `{account_no}` *(Bấm để copy)*\n"
            f"• **Chủ tài khoản:** `{account_name}`\n"
            f"• **Cú pháp chuyển khoản:** `{memo_prefix} [Tên hoặc Lời nhắn]`\n"
            f"*(Hệ thống tự động duyệt bill và cộng tiền vào Bảng Quỹ sau 3 - 5 giây)*"
        ),
        inline=False
    )

    # Hiển thị trực tiếp mã VietQR Quỹ trên Bảng để thành viên quét ngay
    bank_clean = quote(bank_code.strip().upper())
    acc_clean = quote(account_no.strip())
    name_clean = quote(account_name.strip().upper())
    info_clean = quote(memo_prefix.strip())
    qr_img_url = f"https://img.vietqr.io/image/{bank_clean}-{acc_clean}-compact2.png?accountName={name_clean}&addInfo={info_clean}"
    embed.set_image(url=qr_img_url)

    embed.set_footer(
        text=f"HwightSuperFriendZone • Quỹ Server Minh Bạch • Cập nhật lúc {datetime.now(VN_TZ).strftime('%H:%M:%S %d/%m/%Y')}"
    )
    return embed


def build_donation_success_embed(
    guild: discord.Guild,
    donor_user: Optional[discord.User],
    donor_name: str,
    amount: int,
    content: str,
    tx_code: str,
    new_balance: int,
    goal: int
) -> discord.Embed:
    """Tạo Embed thông báo Ting Ting khi nhận được khoản tiền donate mới."""
    prog_str = render_progress_bar(new_balance, goal, length=14)
    donor_display = donor_user.mention if donor_user else f"**{donor_name}**"

    desc = (
        f"💖 **LỜI CẢM ƠN CHÂN THÀNH TỪ BAN QUẢN TRỊ {guild.name.upper()}!**\n"
        f"Hệ thống vừa ghi nhận một khoản đóng góp vô cùng quý báu từ {donor_display}!\n\n"
        f"```text\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 SỐ TIỀN ỦNG HỘ : +{format_vnd(amount)}\n"
        f"👤 NHÀ HẢO TÂM    : {donor_user.name if donor_user else donor_name}\n"
        f"📝 NỘI DUNG CK    : {content}\n"
        f"🔖 MÃ GIAO DỊCH   : {tx_code or 'AUTO_VIETQR'}\n"
        f"⏰ THỜI GIAN      : {datetime.now(VN_TZ).strftime('%H:%M:%S %d/%m/%Y')}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"```\n"
        f"📊 **Tổng Số Dư Quỹ Mới :** `{format_vnd(new_balance)}`\n"
        f"🎯 **Tiến Độ Mục Tiêu   :** {prog_str}\n\n"
        f"✨ *Khoản ủng hộ này đã được tự động cộng vào Bảng Vàng Quỹ Server. Cảm ơn bạn rất nhiều!* ❤️"
    )

    embed = discord.Embed(
        title="🎉 TING TING! SERVER VỪA NHẬN ĐƯỢC KHOẢN DONATE MỚI!",
        description=desc,
        color=COLOR_SUCCESS,
        timestamp=datetime.now(VN_TZ)
    )

    if donor_user:
        embed.set_thumbnail(url=donor_user.display_avatar.url)
    elif guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    embed.set_footer(text=f"HwightSuperFriendZone • Quỹ Server Tự Động 24/7 • ID: {donor_user.id if donor_user else 'Anonymous'}")
    return embed


# =============================================================================
# V. MODAL VÀ VIEW TƯƠNG TÁC
# =============================================================================
class DonateCustomAmountModal(ui.Modal, title="Tạo Mã VietQR Ủng Hộ Quỹ Server"):
    amount_input = ui.TextInput(
        label="Số tiền muốn ủng hộ (VNĐ)",
        placeholder="Ví dụ: 20k, 50k, 100k, 200k, 1tr...",
        min_length=2,
        max_length=15,
        required=True
    )
    message_input = ui.TextInput(
        label="Lời nhắn gửi đến Server / Bạn bè",
        placeholder="Nhập lời nhắn gửi gắm của bạn (hoặc để trống)...",
        min_length=0,
        max_length=60,
        required=False
    )

    def __init__(self, cog: "ServerFund", guild: discord.Guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        raw_amount = self.amount_input.value.strip()
        raw_msg = self.message_input.value.strip()

        try:
            amount = parse_smart_amount(raw_amount)
            if amount < 1000:
                return await interaction.followup.send("❌ Số tiền tối thiểu để tạo mã QR chuyển khoản là 1.000 VNĐ!", ephemeral=True)
        except Exception:
            return await interaction.followup.send("❌ Số tiền không hợp lệ! Vui lòng nhập số tiền như: `50k`, `100k`, `200000`.", ephemeral=True)

        embed, file = await self.cog.create_donation_qr_embed(
            self.guild,
            interaction.user,
            amount=amount,
            user_message=raw_msg
        )
        if file:
            await interaction.followup.send(embed=embed, file=file, ephemeral=True)
        else:
            await interaction.followup.send(embed=embed, ephemeral=True)


class FundBoardView(ui.View):
    """View gắn dưới Bảng Quỹ Server: Tạo mã QR, xem Top Donate, xem sao kê."""
    def __init__(self, cog: "ServerFund", guild: discord.Guild):
        super().__init__(timeout=None)
        self.cog = cog
        self.guild = guild

    @ui.button(label="Ủng Hộ Quỹ (Tạo QR)", style=discord.ButtonStyle.success, emoji="💸", row=1)
    async def btn_create_qr(self, interaction: discord.Interaction, button: ui.Button):
        modal = DonateCustomAmountModal(self.cog, self.guild)
        await interaction.response.send_modal(modal)

    @ui.button(label="Top Nhà Hảo Tâm", style=discord.ButtonStyle.primary, emoji="🏆", row=1)
    async def btn_top_donors(self, interaction: discord.Interaction, button: ui.Button):
        stats = get_fund_stats(self.guild.id)
        embed = discord.Embed(
            title=f"🏆 BẢNG VÀNG TOP 10 NHÀ HẢO TÂM — {self.guild.name.upper()}",
            description="Vinh danh những thành viên có đóng góp tích cực nhất cho Quỹ Server ❤️",
            color=COLOR_GOLD,
            timestamp=datetime.now(VN_TZ)
        )
        lines = []
        medals = ["🥇", "🥈", "🥉", "🎖️", "🎖️", "🎖️", "🎖️", "🎖️", "🎖️", "🎖️"]
        for idx, d in enumerate(stats["top_donors"]):
            medal = medals[idx] if idx < len(medals) else "▫️"
            u_id = d.get("user_id", 0)
            u_mention = f"<@{u_id}>" if u_id > 0 else f"`{d.get('donor_name')}`"
            amt_str = format_vnd(d.get("user_total", 0))
            times = d.get("times", 1)
            lines.append(f"{medal} **#{idx + 1}** {u_mention} ➔ **{amt_str}** *({times} lần ủng hộ)*")

        if not lines:
            lines.append("*(Hiện chưa có lượt ủng hộ nào)*")

        embed.add_field(name="DANH SÁCH VINH DANH", value="\n".join(lines), inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(label="Lịch Sử & Sao Kê", style=discord.ButtonStyle.secondary, emoji="📜", row=1)
    async def btn_history(self, interaction: discord.Interaction, button: ui.Button):
        with get_db() as conn:
            donations = conn.execute(
                "SELECT * FROM server_fund_donations WHERE guild_id = ? ORDER BY id DESC LIMIT 10",
                (self.guild.id,)
            ).fetchall()
            expenses = conn.execute(
                "SELECT * FROM server_fund_expenses WHERE guild_id = ? ORDER BY id DESC LIMIT 5",
                (self.guild.id,)
            ).fetchall()

        embed = discord.Embed(
            title=f"📜 SAO KÊ & LỊCH SỬ THU CHI QUỸ — {self.guild.name.upper()}",
            description="Toàn bộ lịch sử thu nhận donate và chi tiêu quỹ được công khai minh bạch.",
            color=COLOR_CYAN,
            timestamp=datetime.now(VN_TZ)
        )

        d_lines = []
        for r in donations:
            u_id = r.get("user_id", 0)
            u_str = f"<@{u_id}>" if u_id > 0 else f"`{r.get('donor_name')}`"
            amt = format_vnd(r.get("amount", 0))
            t = r.get("created_at", "")
            d_lines.append(f"• `+{amt}` | {u_str} `({t})`\n  *\"{r.get('content', '')}\"*")

        embed.add_field(
            name="📥 10 KHOẢN ĐÓNG GÓP GẦN NHẤT",
            value="\n".join(d_lines) if d_lines else "*(Chưa có)*",
            inline=False
        )

        e_lines = []
        for e in expenses:
            adm = f"<@{e.get('admin_id')}>" if e.get("admin_id") else "`Admin`"
            amt = format_vnd(e.get("amount", 0))
            r = e.get("reason", "Chi tiêu quỹ")
            t = e.get("created_at", "")
            e_lines.append(f"• `-{amt}` | Lý do: **{r}** *(Bởi {adm} lúc {t})*")

        embed.add_field(
            name="📤 CÁC KHOẢN ĐÃ CHI TIÊU",
            value="\n".join(e_lines) if e_lines else "*(Chưa có khoản chi nào)*",
            inline=False
        )

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @ui.button(label="Làm Mới", style=discord.ButtonStyle.secondary, emoji="🔄", row=1)
    async def btn_refresh(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer()
        embed = build_fund_board_embed(self.guild)
        try:
            await interaction.message.edit(embed=embed, view=self)
        except Exception:
            pass


# =============================================================================
# VI. COG CHÍNH: SERVER FUND
# =============================================================================
class ServerFund(commands.Cog):
    """Cog Quản lý Quỹ Server, Tạo mã QR Donate và Nhận thông báo Ting Ting."""
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        init_fund_db()

    async def create_donation_qr_embed(
        self,
        guild: discord.Guild,
        user: discord.User,
        amount: int = 0,
        user_message: str = ""
    ) -> Tuple[discord.Embed, Optional[discord.File]]:
        """Tạo mã VietQR riêng biệt cho người dùng với mã giao dịch định danh."""
        settings = get_fund_settings(guild.id)
        bank_code = settings.get("bank_code") or ENV_BANK_CODE
        account_no = settings.get("account_no") or ENV_ACCOUNT_NO
        account_name = settings.get("account_name") or ENV_ACCOUNT_NAME
        memo_prefix = settings.get("memo_prefix", "QUY")

        # Tạo mã giao dịch ngẫu nhiên duy nhất: QUY + 5 chữ số
        random_suffix = random.randint(10000, 99999)
        code = f"{memo_prefix}{random_suffix}"

        # Nội dung chuyển khoản ngân hàng (chuẩn không dấu để app ngân hàng không bị lỗi)
        safe_msg = re.sub(r"[^a-zA-Z0-9 ]", "", user_message).strip()[:20]
        memo_content = f"{code} {safe_msg}".strip() if safe_msg else code

        # Đăng ký vào bảng pending_payments trong SQLite để webhook ngân hàng nhận diện
        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        expires_at = time.time() + 1800  # Hạn 30 phút cho mã QR donate
        note_str = f"[FUND] {user.id} | {user_message}"

        with get_db() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO pending_payments (code, guild_id, channel_id, user_id, amount, note, created_at, status, expires_at, message_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, 0)
            """, (code, guild.id, settings.get("channel_id", 0), user.id, amount, note_str, now_str, expires_at))
            conn.commit()

        # Tải ảnh QR trực tiếp
        img_bytes, fallback_url = await fetch_qr_bytes(bank_code, account_no, account_name, amount, memo_content)

        amount_display = format_vnd(amount) if amount > 0 else "Tùy tâm (Tự nhập trên App Ngân Hàng)"
        desc = (
            f"Cảm ơn bạn **{user.name}** đã có lòng hảo tâm ủng hộ Quỹ phát triển Server!\n\n"
            f"```text\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🏦 NGÂN HÀNG     : {bank_code}\n"
            f"💳 SỐ TÀI KHOẢN  : {account_no}\n"
            f"👤 CHỦ TÀI KHOẢN : {account_name}\n"
            f"💰 SỐ TIỀN       : {amount_display}\n"
            f"📝 NỘI DUNG CK   : {memo_content}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"```\n"
            f"⚠️ **LƯU Ý QUAN TRỌNG:**\n"
            f"• Vui lòng giữ nguyên nội dung chuyển khoản là `{memo_content}` để hệ thống nhận diện tự động.\n"
            f"• Sau khi bạn chuyển khoản thành công, hệ thống sẽ **bắn thông báo Ting Ting kèm lời cảm ơn** "
            f"vào kênh thông báo và tự động cộng vào Bảng Quỹ Server sau vài giây!"
        )

        embed = discord.Embed(
            title=f"💸 MÃ VIETQR ỦNG HỘ QUỸ SERVER — {guild.name.upper()}",
            description=desc,
            color=COLOR_GOLD,
            timestamp=datetime.now(VN_TZ)
        )
        if user.display_avatar:
            embed.set_thumbnail(url=user.display_avatar.url)

        file = None
        if img_bytes:
            file = discord.File(io.BytesIO(img_bytes), filename="vietqr_donate.png")
            embed.set_image(url="attachment://vietqr_donate.png")
        else:
            embed.set_image(url=fallback_url)

        embed.set_footer(text=f"Mã giao dịch: {code} • Quét mã bằng app ngân hàng bất kỳ")
        return embed, file

    async def update_live_board(self, guild_id: int):
        """Cập nhật lại tin nhắn Bảng Quỹ đang ghim trên kênh nếu có."""
        settings = get_fund_settings(guild_id)
        b_ch_id = settings.get("board_channel_id", 0)
        b_msg_id = settings.get("board_message_id", 0)
        if not b_ch_id or not b_msg_id:
            return

        guild = self.bot.get_guild(guild_id)
        if not guild:
            return

        ch = guild.get_channel(b_ch_id)
        if not ch:
            try:
                ch = await guild.fetch_channel(b_ch_id)
            except Exception:
                return

        if ch:
            try:
                msg = await ch.fetch_message(b_msg_id)
                if msg:
                    embed = build_fund_board_embed(guild)
                    view = FundBoardView(self, guild)
                    await msg.edit(embed=embed, view=view)
                    print(f"📊 [SERVER FUND] Đã cập nhật Bảng Quỹ trực tiếp tại kênh #{ch.name} (Msg ID: {b_msg_id})")
            except Exception as e:
                print(f"⚠️ [SERVER FUND] Không thể cập nhật Bảng Quỹ: {e}")

    async def process_incoming_bank_tx(self, amt: int, desc: str, tx: dict) -> bool:
        """
        Xử lý khi có giao dịch ngân hàng gửi về qua Webhook SePay / Casso.
        Trả về True nếu đây là giao dịch đóng góp Quỹ (để bot.py không báo lỗi 'chưa rõ kênh').
        """
        if amt <= 0:
            return False

        desc_upper = desc.upper().strip()
        print(f"🔍 [SERVER FUND] Đang kiểm tra giao dịch: +{format_vnd(amt)} | Nội dung: '{desc}'")

        matched_guild_id: Optional[int] = None
        matched_user_id: int = 0
        matched_code: str = ""
        user_message: str = ""

        # 1. Tra cứu theo mã pending_payments đã đăng ký (VD: QUY12345)
        with get_db() as conn:
            # Tìm xem có mã QUYxxxx trong desc không
            m_codes = re.findall(r"(QUY\s*\d+|DONATE\s*\d+)", desc_upper)
            candidate_codes = [re.sub(r"\s+", "", c) for c in m_codes]
            # Hoặc tìm dãy số 4-6 chữ số
            num_matches = re.findall(r"\b(\d{4,6})\b", desc_upper)
            for n in num_matches:
                candidate_codes.append(f"QUY{n}")
                candidate_codes.append(f"DONATE{n}")

            for c in candidate_codes:
                row = conn.execute(
                    "SELECT * FROM pending_payments WHERE code = ? AND note LIKE '%[FUND]%' ORDER BY id DESC LIMIT 1",
                    (c,)
                ).fetchone()
                if row:
                    matched_guild_id = row["guild_id"]
                    matched_user_id = row["user_id"]
                    matched_code = row["code"]
                    # Tách lời nhắn từ note nếu có: "[FUND] 123456 | Lời nhắn"
                    raw_note = row["note"] or ""
                    if "|" in raw_note:
                        user_message = raw_note.split("|", 1)[1].strip()
                    # Đánh dấu đã thanh toán
                    conn.execute("UPDATE pending_payments SET status = 'paid' WHERE code = ?", (c,))
                    conn.commit()
                    break

        # 2. Nếu không khớp mã trong pending, kiểm tra từ khóa donate: QUY, DONATE, UNG HO, DONG GOP
        if not matched_guild_id:
            donation_keywords = ["QUY", "DONATE", "UNG HO", "UNGO", "DONG GOP", "DONGGOP", "HO TRO"]
            has_keyword = any(kw in desc_upper for kw in donation_keywords)

            # Đảm bảo không phải đơn hàng của store (TICKETxxxx hoặc HDxxxx)
            is_store_ticket = bool(re.search(r"(TICKET\s*\d+|HD\s*\d+)", desc_upper))

            if has_keyword and not is_store_ticket:
                # Tìm server có cài đặt channel_id để nhận thông báo
                with get_db() as conn:
                    settings_rows = conn.execute(
                        "SELECT guild_id, channel_id FROM server_fund_settings WHERE channel_id > 0"
                    ).fetchall()

                if len(settings_rows) == 1:
                    matched_guild_id = settings_rows[0]["guild_id"]
                elif len(settings_rows) > 1 and len(self.bot.guilds) == 1:
                    matched_guild_id = self.bot.guilds[0].id
                elif len(self.bot.guilds) == 1:
                    matched_guild_id = self.bot.guilds[0].id

                # Thử tìm Discord User ID nếu người dùng ghi vào nội dung CK
                m_uid = re.search(r"\b(1\d{16,19})\b", desc)
                if m_uid:
                    matched_user_id = int(m_uid.group(1))

        # Nếu không xác định được là giao dịch Quỹ, trả về False để bot.py xử lý store
        if not matched_guild_id:
            return False

        guild = self.bot.get_guild(matched_guild_id)
        if not guild:
            return False

        # 3. Ghi nhận khoản đóng góp vào Database Quỹ
        now_dt = datetime.now(VN_TZ)
        now_str = now_dt.strftime("%H:%M:%S %d/%m/%Y")
        donor_member = guild.get_member(matched_user_id) if matched_user_id else None

        donor_name = donor_member.display_name if donor_member else "Nhà Hảo Tâm Ẩn Danh"
        # Nếu chưa có donor_name, thử lấy tên từ nội dung chuyển khoản
        if donor_name == "Nhà Hảo Tâm Ẩn Danh":
            clean_words = [w for w in desc.split() if not w.upper().startswith("QUY") and not w.isdigit()]
            if clean_words:
                donor_name = " ".join(clean_words[:4])

        with get_db() as conn:
            conn.execute("""
                INSERT INTO server_fund_donations (guild_id, user_id, donor_name, amount, content, tx_code, created_at, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                matched_guild_id,
                matched_user_id,
                donor_name,
                amt,
                desc,
                matched_code or "AUTO_BANK",
                now_str,
                time.time()
            ))
            conn.commit()

        # 4. Lấy số dư mới và mục tiêu để chuẩn bị thông báo
        stats = get_fund_stats(matched_guild_id)
        settings = get_fund_settings(matched_guild_id)
        goal_amt = settings.get("goal_amount", 5000000) or 5000000

        # 5. Gửi thông báo Ting Ting vào kênh riêng đã setup
        notify_ch_id = settings.get("channel_id", 0)
        notify_ch = guild.get_channel(notify_ch_id) if notify_ch_id else None
        if not notify_ch and notify_ch_id:
            try:
                notify_ch = await guild.fetch_channel(notify_ch_id)
            except Exception:
                notify_ch = None

        if notify_ch:
            embed = build_donation_success_embed(
                guild=guild,
                donor_user=donor_member,
                donor_name=donor_name,
                amount=amt,
                content=desc,
                tx_code=matched_code,
                new_balance=stats["current_balance"],
                goal=goal_amt
            )
            mention_str = donor_member.mention if donor_member else "@here"
            try:
                await notify_ch.send(
                    content=f"🎉 {mention_str} | **Ting Ting! Vừa có khoản ủng hộ mới cho Quỹ Server!**",
                    embed=embed
                )
                print(f"✅ [SERVER FUND] Đã gửi thông báo Ting Ting vào kênh #{notify_ch.name}")
            except Exception as e:
                print(f"⚠️ [SERVER FUND] Lỗi khi gửi thông báo vào #{notify_ch.name}: {e}")

        # 6. Tự động cập nhật Bảng Quỹ Live nếu có
        await self.update_live_board(matched_guild_id)

        return True

    # =========================================================================
    # LỆNH PREFIX: >quy, >donate, >fund
    # =========================================================================
    @commands.group(name="quy", aliases=["donate", "fund", "ungquy"], invoke_without_command=True)
    async def cmd_quy(self, ctx: commands.Context, amount_arg: Optional[str] = None, *, message_arg: Optional[str] = None):
        """Lệnh tạo mã QR ủng hộ Quỹ hoặc mở Bảng Vàng Quỹ Server."""
        if not ctx.guild:
            return await ctx.reply("❌ Lệnh này chỉ có thể sử dụng bên trong Server!")

        # Nếu người dùng truyền số tiền: tạo mã QR cá nhân hóa ngay lập tức
        if amount_arg:
            try:
                amt = parse_smart_amount(amount_arg)
                if amt < 1000:
                    return await ctx.reply("❌ Số tiền tối thiểu để tạo mã QR chuyển khoản là 1.000 VNĐ!")
            except Exception:
                return await ctx.reply("❌ Số tiền không hợp lệ! Ví dụ đúng: `>quy 50k`, `>quy 100k [lời nhắn]`, `>quy 200000`.")

            msg_wait = await ctx.reply("⏳ **Đang khởi tạo mã VietQR ủng hộ Quỹ Server...**")
            embed, file = await self.create_donation_qr_embed(
                ctx.guild,
                ctx.author,
                amount=amt,
                user_message=message_arg or ""
            )
            if file:
                await msg_wait.delete()
                return await ctx.send(embed=embed, file=file)
            else:
                return await msg_wait.edit(content=None, embed=embed)

        # Nếu không truyền số tiền: Hiển thị Bảng Vàng Quỹ Server
        embed = build_fund_board_embed(ctx.guild)
        view = FundBoardView(self, ctx.guild)
        await ctx.send(embed=embed, view=view)

# =============================================================================
# KIỂM TRA QUYỀN HẠN QUẢN LÝ QUỸ (HỖ TRỢ CẢ QUYỀN QUẢN LÝ MÁY CHỦ MANAGE_GUILD)
# =============================================================================
def is_fund_manager(member: discord.Member) -> bool:
    """Kiểm tra quyền quản lý Quỹ: Server Owner, Administrator, hoặc Manage Server (Quản lý máy chủ)."""
    if not isinstance(member, discord.Member):
        return False
    if member.guild and member.id == member.guild.owner_id:
        return True
    perms = member.guild_permissions
    if perms.administrator or perms.manage_guild or perms.manage_channels:
        return True
    for r in member.roles:
        r_name = r.name.lower()
        if any(kw in r_name for kw in ["admin", "qtv", "quản lý", "quan ly", "mod", "staff"]):
            return True
    return False


    # -------------------------------------------------------------------------
    # CÁC LỆNH SETUP CỦA ADMIN: >quy setup ...
    # -------------------------------------------------------------------------
    @cmd_quy.group(name="setup", aliases=["caidat"], invoke_without_command=True)
    async def cmd_quy_setup(self, ctx: commands.Context):
        """Hướng dẫn cài đặt hệ thống Quỹ Server."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để dùng lệnh này!")

        settings = get_fund_settings(ctx.guild.id)
        ch_id = settings.get("channel_id", 0)
        ch_str = f"<#{ch_id}> (`{ch_id}`)" if ch_id else "🔴 *Chưa cài đặt*"

        b_ch_id = settings.get("board_channel_id", 0)
        b_str = f"<#{b_ch_id}> (`{b_ch_id}`)" if b_ch_id else "⚪ *Chưa tạo*"

        embed = discord.Embed(
            title="⚙️ BẢNG CÀI ĐẶT TÍNH NĂNG QUỸ SERVER & AUTO DONATE",
            description=(
                f"**Trạng thái cấu hình hiện tại:**\n"
                f"• 📢 **Kênh thông báo Ting Ting:** {ch_str}\n"
                f"• 📌 **Kênh đặt Bảng Quỹ Live:** {b_str}\n"
                f"• 🏦 **Ngân hàng nhận tiền:** `{settings.get('bank_code') or ENV_BANK_CODE}`\n"
                f"• 💳 **Số tài khoản:** `{settings.get('account_no') or ENV_ACCOUNT_NO}`\n"
                f"• 👤 **Chủ tài khoản:** `{settings.get('account_name') or ENV_ACCOUNT_NAME}`\n"
                f"• 🎯 **Mục tiêu Quỹ:** `{format_vnd(settings.get('goal_amount', 5000000))}`\n"
                f"• 🏷️ **Cú pháp chuyển khoản:** `{settings.get('memo_prefix', 'QUY')}`\n\n"
                f"**Các lệnh thiết lập nhanh:**\n"
                f"1. `>quy setup channel #kênh` : Cài đặt kênh nhận thông báo Ting Ting khi có ai chuyển khoản.\n"
                f"2. `>quy setup board [#kênh]` : Triển khai Bảng Quỹ tự động cập nhật số dư live.\n"
                f"3. `>quy setup bank <mã_nh> <stk> <tên_chủ_tk>` : Thiết lập STK nhận tiền quỹ riêng.\n"
                f"4. `>quy setup goal <số_tiền> [tiêu_đề]` : Thiết lập mục tiêu của quỹ.\n"
                f"5. `>quy setup prefix <từ_khóa>` : Đổi cú pháp chuyển khoản (Mặc định: QUY).\n"
                f"6. `>quy add <số_tiền> <@user/tên> [lời_nhắn]` : Cộng thêm tiền quỹ thủ công.\n"
                f"7. `>quy deduct <số_tiền> <lý_do>` : Ghi nhận chi tiêu từ Quỹ."
            ),
            color=COLOR_GOLD
        )
        await ctx.reply(embed=embed)

    @cmd_quy_setup.command(name="channel", aliases=["kenh", "notify"])
    async def cmd_setup_channel(self, ctx: commands.Context, channel: discord.TextChannel):
        """Cài đặt kênh riêng để thông báo Ting Ting khi có người donate."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")

        update_fund_settings(ctx.guild.id, channel_id=channel.id)
        embed = discord.Embed(
            title="✅ ĐÃ THIẾT LẬP KÊNH THÔNG BÁO QUỸ THÀNH CÔNG!",
            description=(
                f"Từ bây giờ, mỗi khi có thành viên quét mã VietQR hoặc chuyển khoản với cú pháp Quỹ, "
                f"hệ thống sẽ **tự động bắn thông báo Ting Ting kèm nội dung chuyển khoản chi tiết** vào kênh {channel.mention}!\n\n"
                f"👉 *Mẹo: Bạn có thể gõ `>quy setup board {channel.mention}` để đặt Bảng Quỹ Live luôn vào kênh này!*"
            ),
            color=COLOR_SUCCESS
        )
        await ctx.reply(embed=embed)

    @cmd_quy_setup.command(name="board", aliases=["bang", "liveboard"])
    async def cmd_setup_board(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
        """Tạo Bảng Quỹ Live tự động cập nhật số dư khi có người donate."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")

        target_ch = channel or ctx.channel
        embed = build_fund_board_embed(ctx.guild)
        view = FundBoardView(self, ctx.guild)
        board_msg = await target_ch.send(embed=embed, view=view)

        # Thử pin tin nhắn nếu có quyền
        try:
            await board_msg.pin(reason="Bảng Vàng Quỹ Server Tự Động")
        except Exception:
            pass

        update_fund_settings(ctx.guild.id, board_channel_id=target_ch.id, board_message_id=board_msg.id)

        await ctx.reply(
            f"✅ **Đã triển khai thành công Bảng Quỹ Live tại kênh {target_ch.mention}!**\n"
            f"Tin nhắn này sẽ tự động cập nhật số dư và người donate mới theo thời gian thực mỗi khi có giao dịch ngân hàng."
        )

    @cmd_quy_setup.command(name="bank", aliases=["taikhoan"])
    async def cmd_setup_bank(self, ctx: commands.Context, bank_code: str, account_no: str, *, account_name: str):
        """Cài đặt số tài khoản ngân hàng nhận tiền Quỹ."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")

        b_clean = bank_code.strip().upper()
        a_clean = account_no.strip()
        name_clean = account_name.strip().upper()

        update_fund_settings(ctx.guild.id, bank_code=b_clean, account_no=a_clean, account_name=name_clean)
        await ctx.reply(
            f"✅ **Đã cập nhật tài khoản nhận Quỹ Server:**\n"
            f"• Ngân hàng: `{b_clean}`\n"
            f"• Số tài khoản: `{a_clean}`\n"
            f"• Chủ tài khoản: `{name_clean}`"
        )
        await self.update_live_board(ctx.guild.id)

    @cmd_quy_setup.command(name="goal", aliases=["muctieu"])
    async def cmd_setup_goal(self, ctx: commands.Context, amount_str: str, *, title_str: Optional[str] = None):
        """Thiết lập mục tiêu số tiền cần gây quỹ."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")

        try:
            goal_val = parse_smart_amount(amount_str)
            if goal_val <= 0:
                return await ctx.reply("❌ Mục tiêu quỹ phải lớn hơn 0 VNĐ!")
        except Exception:
            return await ctx.reply("❌ Số tiền không hợp lệ! Ví dụ: `>quy setup goal 5m Quỹ duy trì Bot VPS`.")

        title_val = title_str.strip() if title_str else "Quỹ Duy Trì Server & Phát Triển Bot"
        update_fund_settings(ctx.guild.id, goal_amount=goal_val, goal_title=title_val)
        await ctx.reply(
            f"🎯 **Đã cập nhật mục tiêu Quỹ Server:** `{format_vnd(goal_val)}`\n"
            f"• Tiêu đề mục tiêu: **{title_val}**"
        )
        await self.update_live_board(ctx.guild.id)

    # -------------------------------------------------------------------------
    # CÁC LỆNH QUẢN TRỊ VIÊN: >quy add, >quy deduct
    # -------------------------------------------------------------------------
    @cmd_quy.command(name="add", aliases=["cong", "nap"])
    async def cmd_quy_add(self, ctx: commands.Context, amount_str: str, target: str, *, note: Optional[str] = None):
        """Cộng tiền vào Quỹ thủ công (tiền mặt, thẻ cào, Momo riêng)."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")

        try:
            amt = parse_smart_amount(amount_str)
            if amt <= 0:
                return await ctx.reply("❌ Số tiền phải lớn hơn 0 VNĐ!")
        except Exception:
            return await ctx.reply("❌ Số tiền không hợp lệ! Ví dụ: `>quy add 100k @User Ủng hộ tiền mặt`.")

        target_user_id = 0
        donor_name = target.strip()
        # Kiểm tra xem có mention user không
        if ctx.message.mentions:
            m = ctx.message.mentions[0]
            target_user_id = m.id
            donor_name = m.display_name
        else:
            m_id = re.search(r"\b(\d{16,21})\b", target)
            if m_id:
                u = ctx.guild.get_member(int(m_id.group(1)))
                if u:
                    target_user_id = u.id
                    donor_name = u.display_name

        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        content_str = note or f"Đóng góp thủ công qua Admin {ctx.author.name}"

        with get_db() as conn:
            conn.execute("""
                INSERT INTO server_fund_donations (guild_id, user_id, donor_name, amount, content, tx_code, created_at, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ctx.guild.id,
                target_user_id,
                donor_name,
                amt,
                content_str,
                f"MANUAL_ADD_{ctx.author.id}",
                now_str,
                time.time()
            ))
            conn.commit()

        stats = get_fund_stats(ctx.guild.id)
        settings = get_fund_settings(ctx.guild.id)

        # Gửi thông báo về kênh setup
        notify_ch_id = settings.get("channel_id", 0)
        notify_ch = ctx.guild.get_channel(notify_ch_id) if notify_ch_id else None
        donor_user = ctx.guild.get_member(target_user_id) if target_user_id else None

        if notify_ch:
            embed = build_donation_success_embed(
                guild=ctx.guild,
                donor_user=donor_user,
                donor_name=donor_name,
                amount=amt,
                content=content_str,
                tx_code=f"MANUAL_{ctx.author.id}",
                new_balance=stats["current_balance"],
                goal=settings.get("goal_amount", 5000000)
            )
            try:
                await notify_ch.send(
                    content=f"🎉 **Đã ghi nhận khoản ủng hộ mới cho Quỹ Server!**",
                    embed=embed
                )
            except Exception:
                pass

        await self.update_live_board(ctx.guild.id)
        await ctx.reply(
            f"✅ **Đã cộng thành công +{format_vnd(amt)} vào Quỹ Server!**\n"
            f"• Người đóng góp: {donor_user.mention if donor_user else f'`{donor_name}`'}\n"
            f"• Nội dung: *\"{content_str}\"*\n"
            f"• Số dư Quỹ mới: **{format_vnd(stats['current_balance'])}**"
        )

    @cmd_quy.command(name="deduct", aliases=["tru", "chi", "chitieudung"])
    async def cmd_quy_deduct(self, ctx: commands.Context, amount_str: str, *, reason: str):
        """Ghi nhận chi tiêu từ Quỹ (Minh bạch tài chính)."""
        if not is_fund_manager(ctx.author):
            return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")

        try:
            amt = parse_smart_amount(amount_str)
            if amt <= 0:
                return await ctx.reply("❌ Số tiền chi tiêu phải lớn hơn 0 VNĐ!")
        except Exception:
            return await ctx.reply("❌ Số tiền không hợp lệ! Ví dụ: `>quy deduct 500k Gia hạn bot host tháng 11`.")

        now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
        with get_db() as conn:
            conn.execute("""
                INSERT INTO server_fund_expenses (guild_id, admin_id, amount, reason, created_at, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (ctx.guild.id, ctx.author.id, amt, reason.strip(), now_str, time.time()))
            conn.commit()

        stats = get_fund_stats(ctx.guild.id)
        await self.update_live_board(ctx.guild.id)

        embed = discord.Embed(
            title="📤 GHI NHẬN KHOẢN CHI TIÊU TỪ QUỸ SERVER",
            description=(
                f"• **Số tiền chi:** `-{format_vnd(amt)}`\n"
                f"• **Lý do chi:** {reason.strip()}\n"
                f"• **Người thực hiện:** {ctx.author.mention}\n"
                f"• **Thời gian:** `{now_str}`\n"
                f"• **Số dư Quỹ còn lại:** `{format_vnd(stats['current_balance'])}`"
            ),
            color=COLOR_DANGER,
            timestamp=datetime.now(VN_TZ)
        )
        await ctx.reply(embed=embed)

    # -------------------------------------------------------------------------
    # LỆNH SAO KÊ & LỊCH SỬ: >quy history, >bangquy, >setquychannel
    # -------------------------------------------------------------------------
    @cmd_quy.command(name="history", aliases=["saoke", "lichsu"])
    async def cmd_quy_history(self, ctx: commands.Context):
        """Xem sao kê thu chi công khai của Quỹ Server."""
        view = FundBoardView(self, ctx.guild)
        # Tận dụng method của view
        class DummyInteraction:
            async def response(self): pass
        # Gọi trực tiếp logic view
        stats = get_fund_stats(ctx.guild.id)
        embed = discord.Embed(
            title=f"📜 SAO KÊ THU CHI QUỸ — {ctx.guild.name.upper()}",
            description=(
                f"• **Tổng số tiền đã nhận :** `{format_vnd(stats['total_donated'])}` ({stats['donation_count']} lượt)\n"
                f"• **Tổng số tiền đã chi :** `{format_vnd(stats['total_spent'])}`\n"
                f"• **Số dư thực tế hiện tại :** `{format_vnd(stats['current_balance'])}`\n"
                f"──────────────────────────────────────────"
            ),
            color=COLOR_CYAN,
            timestamp=datetime.now(VN_TZ)
        )
        with get_db() as conn:
            donations = conn.execute(
                "SELECT * FROM server_fund_donations WHERE guild_id = ? ORDER BY id DESC LIMIT 10",
                (ctx.guild.id,)
            ).fetchall()
            expenses = conn.execute(
                "SELECT * FROM server_fund_expenses WHERE guild_id = ? ORDER BY id DESC LIMIT 5",
                (ctx.guild.id,)
            ).fetchall()

        d_lines = []
        for r in donations:
            u_id = r.get("user_id", 0)
            u_str = f"<@{u_id}>" if u_id > 0 else f"`{r.get('donor_name')}`"
            amt = format_vnd(r.get("amount", 0))
            t = r.get("created_at", "")
            d_lines.append(f"• `+{amt}` | {u_str} `({t})`\n  *\"{r.get('content', '')}\"*")

        embed.add_field(name="📥 10 KHOẢN ĐÓNG GÓP GẦN NHẤT", value="\n".join(d_lines) if d_lines else "*(Chưa có)*", inline=False)

        e_lines = []
        for e in expenses:
            adm = f"<@{e.get('admin_id')}>" if e.get("admin_id") else "`Admin`"
            amt = format_vnd(e.get("amount", 0))
            r = e.get("reason", "Chi tiêu quỹ")
            t = e.get("created_at", "")
            e_lines.append(f"• `-{amt}` | Lý do: **{r}** *(Bởi {adm} lúc {t})*")

        embed.add_field(name="📤 CÁC KHOẢN ĐÃ CHI TIÊU", value="\n".join(e_lines) if e_lines else "*(Chưa có khoản chi nào)*", inline=False)
        await ctx.reply(embed=embed)


# =============================================================================
# LỆNH SHORTCUT TIỆN LỢI TOÀN CỤC: >setquychannel, >bangquy
# =============================================================================
@commands.command(name="setquychannel", aliases=["setfundchannel", "kenhquy"])
async def shortcut_setquychannel(ctx: commands.Context, channel: discord.TextChannel):
    """Lệnh nhanh: Cài đặt kênh nhận thông báo Quỹ (>setquychannel #kênh)."""
    if not is_fund_manager(ctx.author):
        return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")
    cog: ServerFund = ctx.bot.get_cog("ServerFund")
    if cog:
        return await cog.cmd_setup_channel(ctx, channel)
    await ctx.reply("❌ Module Quỹ Server chưa sẵn sàng!")


@commands.command(name="bangquy", aliases=["fundboard"])
async def shortcut_bangquy(ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
    """Lệnh nhanh: Triển khai Bảng Quỹ Live tự động cập nhật (>bangquy [#kênh])."""
    if not is_fund_manager(ctx.author):
        return await ctx.reply("❌ Bạn cần quyền Quản lý máy chủ (Manage Server) hoặc Administrator để thực hiện lệnh này!")
    cog: ServerFund = ctx.bot.get_cog("ServerFund")
    if cog:
        return await cog.cmd_setup_board(ctx, channel)
    await ctx.reply("❌ Module Quỹ Server chưa sẵn sàng!")


# =============================================================================
# SETUP EXTENSION
# =============================================================================
async def setup(bot: commands.Bot):
    cog = ServerFund(bot)
    await bot.add_cog(cog)
    bot.add_command(shortcut_setquychannel)
    bot.add_command(shortcut_bangquy)
    print("📦 [EXTENSION] Đã tải Module: cogs.server_fund (Hệ thống Quỹ Server & Auto Donate)")
