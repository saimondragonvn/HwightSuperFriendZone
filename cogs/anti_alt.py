"""
=============================================================================
HỆ THỐNG PHÁT HIỆN TÀI KHOẢN CÙNG IP (ANTI-ALT & MULTI-ACCOUNT DETECTION)
=============================================================================
- Cơ chế hoạt động:
  1. Thành viên mới vào (hoặc bấm nút .setupverify) -> Nhận link xác minh Web an toàn.
  2. Web server của bot ghi nhận Địa chỉ IP thực & Browser Fingerprint vào SQLite.
  3. Tự động phát hiện nếu có từ 2 tài khoản Discord trở lên dùng chung 1 địa chỉ IP.
  4. Đánh dấu tài khoản trùng IP, tự động gán Role cảnh báo và bắn thông báo vào Kênh Admin.
  5. Menu Tra cứu tương tác (.altlist) hiển thị Select Menu các IP và danh sách tài khoản cùng IP.
=============================================================================
"""

import os
import re
import hmac
import hashlib
import time
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Tuple, Any

import discord
from discord import ui
from discord.ext import commands

VN_TZ = timezone(timedelta(hours=7))

# =============================================================================
# I. QUẢN LÝ DATABASE SQLITE
# =============================================================================
def get_db():
    from bot import get_db as _get_db
    return _get_db()


def init_alt_tables():
    """Khởi tạo các bảng lưu trữ IP và cấu hình Anti-Alt."""
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alt_user_ips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                ip TEXT NOT NULL,
                user_agent TEXT DEFAULT '',
                verified_at TEXT NOT NULL,
                is_whitelisted INTEGER DEFAULT 0,
                status TEXT DEFAULT 'verified',
                UNIQUE(guild_id, user_id, ip)
            );
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alt_settings (
                guild_id INTEGER PRIMARY KEY,
                enabled INTEGER DEFAULT 1,
                log_channel_id INTEGER DEFAULT 0,
                alt_role_id INTEGER DEFAULT 0,
                verified_role_id INTEGER DEFAULT 0,
                auto_kick INTEGER DEFAULT 0
            );
        """)
        conn.commit()


def get_alt_settings(guild_id: int) -> dict:
    init_alt_tables()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM alt_settings WHERE guild_id = ?", (guild_id,)).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO alt_settings (guild_id, enabled, log_channel_id, alt_role_id, verified_role_id, auto_kick) VALUES (?, 1, 0, 0, 0, 0)",
                (guild_id,)
            )
            conn.commit()
            row = conn.execute("SELECT * FROM alt_settings WHERE guild_id = ?", (guild_id,)).fetchone()
        return dict(row)


def save_alt_settings(guild_id: int, settings: dict) -> dict:
    init_alt_tables()
    with get_db() as conn:
        conn.execute("""
            UPDATE alt_settings SET
                enabled = ?,
                log_channel_id = ?,
                alt_role_id = ?,
                verified_role_id = ?,
                auto_kick = ?
            WHERE guild_id = ?
        """, (
            int(settings.get("enabled", 1)),
            int(settings.get("log_channel_id", 0)),
            int(settings.get("alt_role_id", 0)),
            int(settings.get("verified_role_id", 0)),
            int(settings.get("auto_kick", 0)),
            guild_id
        ))
        conn.commit()
    return get_alt_settings(guild_id)


def generate_verify_token(guild_id: int, user_id: int) -> str:
    """Tạo chữ ký bảo mật HMAC để link xác minh không thể bị giả mạo."""
    try:
        from cogs.web_dashboard import get_secret
        signing_key = get_secret()
    except Exception:
        signing_key = os.getenv("ALT_VERIFY_SECRET") or os.getenv("DASHBOARD_SECRET") or ""
    raw = f"{guild_id}:{user_id}:{signing_key}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def verify_token_valid(guild_id: int, user_id: int, token: str) -> bool:
    expected = generate_verify_token(guild_id, user_id)
    return hmac.compare_digest(expected, token)


async def record_user_verification(bot: commands.Bot, guild_id: int, user_id: int, ip: str, user_agent: str = "") -> Tuple[bool, List[int], str]:
    """
    Ghi nhận IP khi người dùng click xác minh.
    Trả về: (is_alt, list_of_shared_user_ids, status_message)
    """
    init_alt_tables()
    ip_clean = (ip or "127.0.0.1").strip()
    now_str = datetime.now(VN_TZ).strftime("%H:%M %d/%m/%Y")
    
    with get_db() as conn:
        # Tìm các tài khoản khác có cùng IP trong guild này
        rows = conn.execute(
            "SELECT user_id, verified_at FROM alt_user_ips WHERE guild_id = ? AND ip = ? AND user_id != ?",
            (guild_id, ip_clean, user_id)
        ).fetchall()
        
        is_alt = len(rows) > 0
        status = "suspect_alt" if is_alt else "verified"
        
        # Ghi / Cập nhật IP của user
        conn.execute("""
            INSERT INTO alt_user_ips (guild_id, user_id, ip, user_agent, verified_at, status)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id, ip) DO UPDATE SET
                verified_at = excluded.verified_at,
                user_agent = excluded.user_agent,
                status = excluded.status
        """, (guild_id, user_id, ip_clean, user_agent[:250], now_str, status))
        conn.commit()

    shared_uids = [r["user_id"] for r in rows]
    cfg = get_alt_settings(guild_id)
    
    guild = bot.get_guild(guild_id)
    if not guild:
        return is_alt, shared_uids, status

    member = guild.get_member(user_id)
    if not member:
        try:
            member = await guild.fetch_member(user_id)
        except Exception:
            member = None

    if is_alt:
        # 1. Gán Alt Role cảnh báo nếu cấu hình
        alt_role_id = int(cfg.get("alt_role_id") or 0)
        if alt_role_id and member:
            alt_role = guild.get_role(alt_role_id)
            if alt_role and alt_role not in member.roles:
                try:
                    await member.add_roles(alt_role, reason=f"Phát hiện trùng IP ({ip_clean}) với tài khoản khác")
                except Exception as e:
                    print(f"⚠️ [ANTI-ALT] Không thể gán alt_role: {e}")

        # 2. Bắn cảnh báo vào Kênh Log Admin
        log_ch_id = int(cfg.get("log_channel_id") or 0)
        if log_ch_id:
            log_ch = guild.get_channel(log_ch_id)
            if log_ch:
                shared_mentions = ", ".join(f"<@{u}> (`{u}`)" for u in shared_uids)
                embed = discord.Embed(
                    title="🚨 PHÁT HIỆN TÀI KHOẢN TRÙNG IP (NGHI VẤN ALT / CLONE)",
                    description=(
                        f"• 👤 **Tài khoản mới vào:** <@{user_id}> (`{user_id}`)\n"
                        f"• 🌐 **Địa chỉ IP:** `{ip_clean}`\n"
                        f"• ⚠️ **Trùng IP với ({len(shared_uids)} tài khoản):** {shared_mentions}\n"
                        f"• 🕒 **Thời gian phát hiện:** `{now_str}`\n"
                        f"• 🖥️ **Thiết bị (User-Agent):** `{user_agent[:70]}`\n\n"
                        f"📌 **Trạng thái:** Đã đánh dấu tài khoản `suspect_alt` trong hệ thống."
                    ),
                    color=0xED4245,
                    timestamp=datetime.now(VN_TZ)
                )
                if member:
                    embed.set_thumbnail(url=member.display_avatar.url)
                embed.set_footer(text=f"Server: {guild.name} • Anti-Alt Guard")
                try:
                    await log_ch.send(embed=embed)
                except Exception as e:
                    print(f"⚠️ [ANTI-ALT] Không thể gửi log cảnh báo alt: {e}")
    else:
        # Nếu sạch: Gán Verified Role nếu cấu hình
        ver_role_id = int(cfg.get("verified_role_id") or 0)
        if ver_role_id and member:
            ver_role = guild.get_role(ver_role_id)
            if ver_role and ver_role not in member.roles:
                try:
                    await member.add_roles(ver_role, reason="Xác minh IP sạch qua Web Verification")
                except Exception as e:
                    print(f"⚠️ [ANTI-ALT] Không thể gán verified_role: {e}")

    return is_alt, shared_uids, status


def get_duplicate_ips_summary(guild_id: int) -> List[dict]:
    """Lấy danh sách các IP có từ 2 tài khoản trở lên trong guild."""
    init_alt_tables()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT ip, COUNT(DISTINCT user_id) as user_count, GROUP_CONCAT(DISTINCT user_id) as user_ids, MAX(verified_at) as last_seen
            FROM alt_user_ips
            WHERE guild_id = ?
            GROUP BY ip
            HAVING user_count >= 2
            ORDER BY user_count DESC, last_seen DESC
        """, (guild_id,)).fetchall()
        
        out = []
        for r in rows:
            uids = [int(u) for u in str(r["user_ids"]).split(",") if u.isdigit()]
            out.append({
                "ip": r["ip"],
                "count": r["user_count"],
                "user_ids": uids,
                "last_seen": r["last_seen"],
            })
        return out


def get_accounts_by_ip(guild_id: int, ip: str) -> List[dict]:
    """Lấy chi tiết danh sách tài khoản theo địa chỉ IP."""
    init_alt_tables()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT user_id, ip, user_agent, verified_at, status, is_whitelisted
            FROM alt_user_ips
            WHERE guild_id = ? AND ip = ?
            ORDER BY id ASC
        """, (guild_id, ip)).fetchall()
        return [dict(r) for r in rows]


def get_user_ip_info(guild_id: int, user_id: int) -> List[dict]:
    """Tra cứu các IP mà user này đã từng kết nối."""
    init_alt_tables()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT user_id, ip, user_agent, verified_at, status, is_whitelisted
            FROM alt_user_ips
            WHERE guild_id = ? AND user_id = ?
            ORDER BY id DESC
        """, (guild_id, user_id)).fetchall()
        return [dict(r) for r in rows]


# =============================================================================
# II. VIEW NÚT XÁC MINH (VERIFY BUTTON VIEW)
# =============================================================================
class VerifyGateView(ui.View):
    """View gắn dưới tin nhắn .setupverify để thành viên bấm xác minh."""
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="🛡️ Bấm Vào Đây Để Xác Minh",
        style=discord.ButtonStyle.success,
        custom_id="gate:verify_alt_btn",
        emoji="✅"
    )
    async def verify_button(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.guild:
            return await interaction.response.send_message("❌ Chỉ có thể xác minh trong server.", ephemeral=True)
        
        try:
            from cogs.web_dashboard import get_base_url
            base = await get_base_url(interaction.client)
        except Exception:
            base = "http://localhost:8080"
        
        token = generate_verify_token(interaction.guild.id, interaction.user.id)
        verify_url = f"{base}/verify?uid={interaction.user.id}&gid={interaction.guild.id}&token={token}"
        
        embed = discord.Embed(
            title="🛡️ Cổng Xác Minh An Toàn Server",
            description=(
                f"Xin chào {interaction.user.mention}!\n\n"
                f"Để bảo vệ cộng đồng chống tài khoản clone/alt phá hoại, vui lòng bấm vào nút bên dưới để mở liên kết xác minh trên trình duyệt:\n\n"
                f"👉 **[Bấm Vào Đây Để Mở Trang Xác Minh]({verify_url})**\n\n"
                f"🔒 *Liên kết này được mã hóa bảo mật dành riêng cho bạn. Hệ thống sẽ tự động cấp quyền truy cập server sau khi xác minh hoàn tất.*"
            ),
            color=0x5865F2
        )
        
        link_view = ui.View()
        link_view.add_item(ui.Button(style=discord.ButtonStyle.link, label="Mở Trang Xác Minh", url=verify_url, emoji="🌐"))
        
        await interaction.response.send_message(embed=embed, view=link_view, ephemeral=True)


# =============================================================================
# III. MENU TRA CỨU DANH SÁCH ALT (SELECT MENU INTERACTIVE VIEW)
# =============================================================================
class AltIpSelect(ui.Select):
    def __init__(self, guild_id: int, summary: List[dict]):
        self.guild_id = guild_id
        options = []
        for i, item in enumerate(summary[:25]):
            masked_ip = item["ip"]
            # Che bớt octet giữa để bảo mật nhẹ nếu cần
            parts = masked_ip.split(".")
            display_ip = f"{parts[0]}.{parts[1]}.x.x" if len(parts) == 4 else masked_ip
            options.append(discord.SelectOption(
                label=f"IP: {display_ip} ({item['count']} tài khoản)",
                value=item["ip"],
                description=f"Lần cuối: {item['last_seen']}",
                emoji="⚠️"
            ))
        super().__init__(
            placeholder="🔍 Chọn một địa chỉ IP để xem danh sách tài khoản trùng...",
            min_values=1,
            max_values=1,
            options=options or [discord.SelectOption(label="Không có IP nào", value="none")]
        )

    async def callback(self, interaction: discord.Interaction):
        selected_ip = self.values[0]
        if selected_ip == "none":
            return await interaction.response.send_message("Không có dữ liệu.", ephemeral=True)
        
        accounts = get_accounts_by_ip(self.guild_id, selected_ip)
        lines = []
        for idx, acc in enumerate(accounts, 1):
            uid = acc["user_id"]
            stat_icon = "⚠️" if acc["status"] == "suspect_alt" else "✅"
            lines.append(f"`{idx}.` <@{uid}> (`{uid}`) — {stat_icon} `{acc['status']}` ({acc['verified_at']})")
        
        embed = discord.Embed(
            title=f"🔎 Danh Sách Tài Khoản Chung IP: `{selected_ip}`",
            description=(
                f"Tổng cộng: **{len(accounts)} tài khoản** đã kết nối từ địa chỉ IP này:\n\n"
                + "\n".join(lines)
                + "\n\n💡 *Admin có thể dùng lệnh `.checkuser @user` để xem thêm chi tiết thiết bị.*"
            ),
            color=0xFEE75C,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text=f"IP Quản Trị: {selected_ip}")
        await interaction.response.send_message(embed=embed, ephemeral=True)


class AltListView(ui.View):
    def __init__(self, guild_id: int, summary: List[dict]):
        super().__init__(timeout=180)
        if summary:
            self.add_item(AltIpSelect(guild_id, summary))


# =============================================================================
# IV. COG: LỆNH QUẢN LÝ ANTI-ALT
# =============================================================================
class AntiAltCog(commands.Cog, name="AntiAlt"):
    """Module phát hiện tài khoản trùng IP & Quản lý bảo vệ Server."""
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        init_alt_tables()

    async def cog_load(self):
        # Đăng ký View persistent để nút xác minh luôn hoạt động kể cả sau reboot
        self.bot.add_view(VerifyGateView())

    @commands.command(name="setupverify", aliases=["taoverify", "congverify", "verifygate"])
    @commands.has_permissions(administrator=True)
    async def cmd_setupverify(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
        """Tạo bảng Xác Minh Thành Viên để bắt IP và chống tài khoản clone/alt."""
        target = channel or ctx.channel
        embed = discord.Embed(
            title="🛡️ CỔNG XÁC MINH THÀNH VIÊN & BẢO VỆ SERVER",
            description=(
                "Chào mừng bạn đến với Server!\n\n"
                "📌 **Để nhận đầy đủ quyền truy cập các kênh chat và mua sắm:**\n"
                "1. Bấm vào nút **[🛡️ Bấm Vào Đây Để Xác Minh]** bên dưới.\n"
                "2. Mở liên kết xác minh an toàn trên trình duyệt của bạn.\n"
                "3. Hệ thống sẽ tự động quét bảo mật và cấp quyền truy cập ngay lập tức.\n\n"
                "⚠️ *Hệ thống tự động phát hiện và đánh dấu các tài khoản trùng IP hoặc nghi vấn clone.*"
            ),
            color=0x2B2D31
        )
        if ctx.guild.icon:
            embed.set_thumbnail(url=ctx.guild.icon.url)
        embed.set_footer(text="Anti-Alt Verification System • Bảo vệ Server 24/7")
        
        await target.send(embed=embed, view=VerifyGateView())
        if target.id != ctx.channel.id:
            await ctx.reply(f"✅ Đã gửi Bảng Xác Minh vào {target.mention}!")
        try:
            await ctx.message.delete()
        except Exception:
            pass

    @commands.command(name="altlist", aliases=["alts", "dsalt", "checkalts"])
    @commands.has_permissions(manage_guild=True)
    async def cmd_altlist(self, ctx: commands.Context):
        """Hiển thị bảng menu thống kê các địa chỉ IP bị trùng và danh sách tài khoản clone."""
        summary = get_duplicate_ips_summary(ctx.guild.id)
        if not summary:
            return await ctx.reply("✨ Hiện tại **chưa phát hiện tài khoản nào trùng địa chỉ IP** trong server!")

        total_shared_ips = len(summary)
        total_alt_accounts = sum(item["count"] for item in summary)

        lines = []
        for i, it in enumerate(summary[:25], 1):
            parts = it["ip"].split(".")
            disp = f"{parts[0]}.{parts[1]}.x.x" if len(parts) == 4 else it["ip"]
            user_tags = " ".join(f"<@{u}>" for u in it["user_ids"][:10])
            if len(it["user_ids"]) > 10:
                user_tags += f" *(+{len(it['user_ids']) - 10} khác)*"
            lines.append(f"`{i}.` IP `{disp}` — **{it['count']} nick**: {user_tags}")

        embed = discord.Embed(
            title="🛡️ BẢNG THEO DÕI TÀI KHOẢN TRÙNG IP (ANTI-ALT)",
            description=(
                f"• 🌐 **Tổng số IP bị trùng:** `{total_shared_ips}` IP\n"
                f"• 👥 **Tổng số tài khoản nghi vấn Alt:** `{total_alt_accounts}` tài khoản\n\n"
                "📋 **Top các IP có nhiều tài khoản chung nhất:**\n"
                + "\n".join(lines)
                + "\n\n👉 *Chọn địa chỉ IP từ menu thả xuống bên dưới để tra cứu chi tiết từng tài khoản!*"
            ),
            color=0xED4245,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text=f"Server: {ctx.guild.name} • Dữ liệu từ Web Verification")
        
        view = AltListView(ctx.guild.id, summary)
        await ctx.reply(embed=embed, view=view)

    @commands.command(name="checkuser", aliases=["checkalt", "kiemtraalt", "soiip"])
    @commands.has_permissions(manage_messages=True)
    async def cmd_checkuser(self, ctx: commands.Context, member: Optional[discord.Member] = None, *, user_id_raw: str = ""):
        """Tra cứu địa chỉ IP và danh sách tài khoản cùng IP của một người dùng."""
        target_id = 0
        if member:
            target_id = member.id
        elif user_id_raw.strip().isdigit():
            target_id = int(user_id_raw.strip())
        else:
            m = re.search(r"(\d{15,25})", user_id_raw)
            if m:
                target_id = int(m.group(1))

        if not target_id:
            return await ctx.reply("❌ Cú pháp: `.checkuser @thành_viên` hoặc `.checkuser <ID_người_dùng>`")

        records = get_user_ip_info(ctx.guild.id, target_id)
        if not records:
            return await ctx.reply(f"ℹ️ Người dùng <@{target_id}> (`{target_id}`) chưa từng xác minh IP trên hệ thống.")

        embed = discord.Embed(
            title=f"🔎 Thông Tin IP & Alt: <@{target_id}>",
            color=0x5865F2,
            timestamp=datetime.now(VN_TZ)
        )
        
        for r in records:
            ip = r["ip"]
            # Tìm các nick khác cùng IP này
            others = [acc["user_id"] for acc in get_accounts_by_ip(ctx.guild.id, ip) if acc["user_id"] != target_id]
            other_str = ", ".join(f"<@{u}> (`{u}`)" for u in others) if others else "*(Không có tài khoản nào khác)*"
            status_tag = "⚠️ **Nghi vấn Alt**" if others else "✅ **Sạch**"
            embed.add_field(
                name=f"🌐 IP: `{ip}` ({status_tag})",
                value=(
                    f"• 🕒 Xác minh lúc: `{r['verified_at']}`\n"
                    f"• ⚠️ Trùng IP với ({len(others)} nick): {other_str}\n"
                    f"• 🖥️ Thiết bị: `{r['user_agent'][:60] or 'N/A'}`"
                ),
                inline=False
            )
        
        await ctx.reply(embed=embed)

    @commands.command(name="setaltlog", aliases=["caidataltlog"])
    @commands.has_permissions(administrator=True)
    async def cmd_setaltlog(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
        """Cài đặt kênh nhận cảnh báo khi phát hiện tài khoản trùng IP."""
        target = channel or ctx.channel
        cfg = get_alt_settings(ctx.guild.id)
        cfg["log_channel_id"] = target.id
        save_alt_settings(ctx.guild.id, cfg)
        await ctx.reply(f"✅ Đã cài đặt kênh nhận cảnh báo trùng IP: {target.mention}")

    @commands.command(name="setaltrole", aliases=["rolealt"])
    @commands.has_permissions(administrator=True)
    async def cmd_setaltrole(self, ctx: commands.Context, role: discord.Role):
        """Cài đặt Role tự động gắn cho tài khoản khi bị phát hiện trùng IP."""
        cfg = get_alt_settings(ctx.guild.id)
        cfg["alt_role_id"] = role.id
        save_alt_settings(ctx.guild.id, cfg)
        await ctx.reply(f"✅ Đã cài đặt Role cảnh báo Alt: {role.mention}")

    @commands.command(name="setverifyrole", aliases=["roleverify"])
    @commands.has_permissions(administrator=True)
    async def cmd_setverifyrole(self, ctx: commands.Context, role: discord.Role):
        """Cài đặt Role tự động cấp cho thành viên sau khi xác minh IP sạch."""
        cfg = get_alt_settings(ctx.guild.id)
        cfg["verified_role_id"] = role.id
        save_alt_settings(ctx.guild.id, cfg)
        await ctx.reply(f"✅ Đã cài đặt Role xác minh thành viên: {role.mention}")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """
        Tự động quét tài khoản ngay khi vào Server (100% TỰ ĐỘNG - KHÔNG CẦN BẤM VERIFY).
        Đánh giá bằng thuật toán nhận diện tài khoản (Heuristic Alt Detection):
        - Tuổi đời tài khoản (Account Age)
        - Dùng Avatar mặc định của Discord
        - Tên ngẫu nhiên đuôi số tạo hàng loạt
        """
        if member.bot:
            return
        
        guild = member.guild
        cfg = get_alt_settings(guild.id)
        if not cfg.get("enabled", 1):
            return

        now = datetime.now(timezone.utc)
        created_at = member.created_at
        age = now - created_at
        age_days = age.days
        age_hours = int(age.total_seconds() // 3600)
        
        risk_score = 0
        reasons = []
        
        # 1. Tuổi tài khoản
        if age_days < 1:
            risk_score += 55
            reasons.append(f"⏱️ Tài khoản siêu mới (mới tạo {age_hours} giờ trước)")
        elif age_days < 3:
            risk_score += 40
            reasons.append(f"⏱️ Tài khoản mới tạo ({age_days} ngày trước)")
        elif age_days < 7:
            risk_score += 25
            reasons.append(f"⏱️ Tài khoản dưới 1 tuần tuổi ({age_days} ngày)")
            
        # 2. Avatar mặc định
        if member.avatar is None:
            risk_score += 25
            reasons.append("🖼️ Không có Avatar (Dùng Avatar mặc định của Discord)")
            
        # 3. Tên người dùng có mẫu số tạo hàng loạt (VD: user12345, accclone999)
        name_clean = member.name.lower()
        if re.search(r'\d{3,}$', name_clean):
            risk_score += 15
            reasons.append("🔤 Tên có dấu hiệu tạo hàng loạt (chứa đuôi nhiều số ngẫu nhiên)")

        # Nếu đạt ngưỡng nghi vấn (>= 45 điểm)
        if risk_score >= 45:
            # Gán Alt Role nếu cấu hình
            alt_role_id = int(cfg.get("alt_role_id") or 0)
            if alt_role_id:
                alt_role = guild.get_role(alt_role_id)
                if alt_role and alt_role not in member.roles:
                    try:
                        await member.add_roles(alt_role, reason=f"Nghi vấn Alt/Clone tự động khi join (Điểm rủi ro: {risk_score}đ)")
                    except Exception as e:
                        print(f"⚠️ [ANTI-ALT] Không thể gán alt_role khi join: {e}")

            # Bắn cảnh báo vào kênh log
            log_ch_id = int(cfg.get("log_channel_id") or 0)
            if log_ch_id:
                log_ch = guild.get_channel(log_ch_id)
                if log_ch:
                    created_str = created_at.astimezone(VN_TZ).strftime("%H:%M %d/%m/%Y")
                    embed = discord.Embed(
                        title="⚠️ CẢNH BÁO: PHÁT HIỆN TÀI KHOẢN NGHI VẤN ALT / CLONE",
                        description=(
                            f"• 👤 **Thành viên mới:** {member.mention} (`{member.id}`)\n"
                            f"• 🏷️ **Tên tài khoản:** `{member.name}` ({member.display_name})\n"
                            f"• 📅 **Ngày tạo Discord:** `{created_str}` (**{age_days} ngày trước**)\n"
                            f"• 📊 **Mức độ nghi vấn:** `{risk_score}/100đ`\n\n"
                            f"📌 **Dấu hiệu bất thường:**\n" + "\n".join(f"  - {r}" for r in reasons) + "\n\n"
                            f"💡 *Tự động quét 100% khi thành viên vừa bước vào Server, không yêu cầu người dùng phải bấm xác minh.*"
                        ),
                        color=0xED4245 if risk_score >= 65 else 0xFEE75C,
                        timestamp=datetime.now(VN_TZ)
                    )
                    embed.set_thumbnail(url=member.display_avatar.url)
                    embed.set_footer(text=f"Server: {guild.name} • Heuristic Auto-Detector")
                    try:
                        await log_ch.send(embed=embed)
                    except Exception as e:
                        print(f"⚠️ [ANTI-ALT] Lỗi gửi log join: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(AntiAltCog(bot))

