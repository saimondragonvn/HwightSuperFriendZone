# -*- coding: utf-8 -*-
"""
=============================================================================
COG: NHẮC GIA HẠN HOST ĐỊNH KỲ (MỖI 4 NGÀY — KATABUMP / PTERODACTYL)
- Tự động đếm ngược tới hạn gia hạn (mặc định chu kỳ 4 ngày, mốc 2026-12-18).
- Gửi thông báo qua DM cho Owner (và kênh Discord riêng nếu cài) trước 24h, 6h, 1h
  và nhắc lại khi sát/quá hạn cho đến khi Owner bấm nút "✅ Đã gia hạn (+4 ngày)".
- Persistent View nút bấm hoạt động xuyên suốt sau khi restart bot.
- Tích hợp 2 chiều với Web Dashboard (tab Host & Backup) và Host MCP Bridge.
=============================================================================
"""

import os
import json
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

VN_TZ = timezone(timedelta(hours=7))
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
RENEWAL_FILE = os.path.join(CONFIG_DIR, "host_renewal.json")

PRIMARY_BOT_OWNER_ID = int(os.getenv("BOT_OWNER_ID", "944428607642664972") or "944428607642664972")
ENV_OWNER_ID = int(os.getenv("OWNER_ID", "0") or "0") if str(os.getenv("OWNER_ID", "")).strip().isdigit() else 0
CO_OWNER_ID = int(os.getenv("CO_OWNER_ID", "1034425910327259136") or "1034425910327259136")

DEFAULT_RENEWAL_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "host_name": "KataBump Host",
    "panel_url": "https://dashboard.katabump.com/",
    "cycle_days": 4,
    "last_renewed_at": "2026-12-14 19:50:00",
    "next_due_at": "2026-12-18 19:50:00",
    "remind_before_hours": [24, 6, 1],
    "sent_milestones": [],
    "last_overdue_ping_at": "",
    "snooze_until": "",
    "dm_owner": True,
    "channel_id": "0",
}


def _parse_vn_dt(raw: str) -> Optional[datetime]:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=19, minute=50, second=0)
            return dt.replace(tzinfo=VN_TZ)
        except Exception:
            continue
    return None


def _fmt_vn_dt(dt: datetime) -> str:
    return dt.astimezone(VN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def load_renewal_config() -> Dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_RENEWAL_CONFIG))
    try:
        with open(RENEWAL_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
            if isinstance(raw, dict):
                cfg.update(raw)
    except FileNotFoundError:
        save_renewal_config(cfg)
    except Exception as e:
        print(f"⚠️ [HostRenewal] Lỗi đọc host_renewal.json: {e}")
    return cfg


def save_renewal_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    cur = json.loads(json.dumps(DEFAULT_RENEWAL_CONFIG))
    try:
        if os.path.exists(RENEWAL_FILE):
            with open(RENEWAL_FILE, "r", encoding="utf-8") as f:
                old = json.load(f)
                if isinstance(old, dict):
                    cur.update(old)
    except Exception:
        pass
    cur.update(raw)
    try:
        cur["cycle_days"] = max(1, min(365, int(cur.get("cycle_days") or 4)))
    except Exception:
        cur["cycle_days"] = 4
    cur["enabled"] = bool(cur.get("enabled", True))
    cur["dm_owner"] = bool(cur.get("dm_owner", True))
    ch_val = str(cur.get("channel_id") or "0").strip()
    cur["channel_id"] = ch_val if ch_val.isdigit() else "0"
    cur["host_name"] = str(cur.get("host_name") or "KataBump Host").strip()[:80]
    cur["panel_url"] = str(cur.get("panel_url") or "https://dashboard.katabump.com/").strip()[:300]
    if not isinstance(cur.get("remind_before_hours"), list):
        cur["remind_before_hours"] = [24, 6, 1]
    if not isinstance(cur.get("sent_milestones"), list):
        cur["sent_milestones"] = []

    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = RENEWAL_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    os.replace(tmp, RENEWAL_FILE)
    return cur


def get_renewal_status() -> Dict[str, Any]:
    cfg = load_renewal_config()
    now = datetime.now(VN_TZ)
    due_dt = _parse_vn_dt(cfg.get("next_due_at", ""))
    if not due_dt:
        due_dt = now + timedelta(days=int(cfg.get("cycle_days") or 4))
    delta_sec = int((due_dt - now).total_seconds())
    abs_sec = abs(delta_sec)
    days = abs_sec // 86400
    hours = (abs_sec % 86400) // 3600
    mins = (abs_sec % 3600) // 60
    human_left = f"{days} ngày {hours} giờ {mins} phút" if delta_sec >= 0 else f"Quá hạn {days} ngày {hours} giờ"
    return {
        **cfg,
        "due_unix": int(due_dt.timestamp()),
        "seconds_left": delta_sec,
        "hours_left": round(delta_sec / 3600.0, 2),
        "is_overdue": delta_sec <= 0,
        "is_urgent": delta_sec <= 24 * 3600,
        "human_left": human_left,
        "now_vn": _fmt_vn_dt(now),
    }


def mark_host_renewed(cycle_days: Optional[int] = None, explicit_due_date: str = "") -> Dict[str, Any]:
    cfg = load_renewal_config()
    days = max(1, min(365, int(cycle_days or cfg.get("cycle_days") or 4)))
    now = datetime.now(VN_TZ)
    due_dt = _parse_vn_dt(explicit_due_date) if explicit_due_date else (now + timedelta(days=days))
    if not due_dt:
        due_dt = now + timedelta(days=days)
    save_renewal_config({
        "cycle_days": days,
        "last_renewed_at": _fmt_vn_dt(now),
        "next_due_at": _fmt_vn_dt(due_dt),
        "sent_milestones": [],
        "last_overdue_ping_at": "",
        "snooze_until": "",
    })
    return get_renewal_status()


def _is_renewal_owner(user: Any, guild: Optional[discord.Guild] = None) -> bool:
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
    return False


def build_renewal_embed(status: Dict[str, Any], header_label: str = "⏰ LỊCH GIA HẠN HOST (CHU KỲ 4 NGÀY)") -> discord.Embed:
    due_unix = int(status.get("due_unix") or int(time.time()))
    color = 0xED4245 if status.get("is_overdue") else (0xFEE75C if status.get("is_urgent") else 0x23A559)
    state_txt = (
        "🚨 **ĐÃ ĐẾN HẠN / QUÁ HẠN GIA HẠN!**" if status.get("is_overdue")
        else ("⚠️ **SẮP HẾT HẠN (< 24 GIỜ)!**" if status.get("is_urgent") else "🟢 **Đang an toàn**")
    )
    embed = discord.Embed(
        title=header_label,
        description=(
            f"• 🖥️ **Dịch vụ:** `{status.get('host_name', 'KataBump Host')}`\n"
            f"• 🔄 **Chu kỳ gia hạn:** Mỗi **`{status.get('cycle_days', 4)} ngày`**\n"
            f"• ✅ **Lần gia hạn gần nhất:** `{status.get('last_renewed_at', '-')}`\n"
            f"• 📅 **Hạn kế tiếp:** <t:{due_unix}:F> (<t:{due_unix}:R>)\n"
            f"• ⏳ **Thời gian còn lại:** `{status.get('human_left', '-')}`\n"
            f"• 📌 **Trạng thái:** {state_txt}\n\n"
            "👉 Sau khi bấm **Gia hạn** trên KataBump xong, hãy bấm nút **`✅ Đã Gia Hạn (+4 ngày)`** bên dưới để bot tự động đặt lại chu kỳ mới!"
        ),
        color=color,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_footer(text="Host Renewal Reminder • Tự nhắc trước 24h, 6h, 1h & khi đến hạn")
    return embed


class HostRenewalView(ui.View):
    """Persistent buttons đi kèm lời nhắc gia hạn Host."""

    def __init__(self, panel_url: str = "https://dashboard.katabump.com/"):
        super().__init__(timeout=None)
        if panel_url and panel_url.startswith(("http://", "https://")):
            self.add_item(
                ui.Button(
                    style=discord.ButtonStyle.link,
                    label="🌐 Mở Trang Gia Hạn Host",
                    url=panel_url,
                )
            )

    @ui.button(
        label="✅ Đã Gia Hạn (+4 ngày)",
        style=discord.ButtonStyle.success,
        custom_id="hostrenew:confirm",
    )
    async def confirm_renew_btn(self, interaction: discord.Interaction, button: ui.Button):
        if not _is_renewal_owner(interaction.user, interaction.guild):
            return await interaction.response.send_message("⛔ Chỉ Owner mới được xác nhận gia hạn host.", ephemeral=True)
        st = mark_host_renewed()
        emb = build_renewal_embed(st, header_label="✅ ĐÃ CẬP NHẬT GIA HẠN HOST THÀNH CÔNG!")
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @ui.button(
        label="⏰ Nhắc lại sau 2 giờ",
        style=discord.ButtonStyle.secondary,
        custom_id="hostrenew:snooze2h",
    )
    async def snooze_btn(self, interaction: discord.Interaction, button: ui.Button):
        if not _is_renewal_owner(interaction.user, interaction.guild):
            return await interaction.response.send_message("⛔ Chỉ Owner mới thao tác được.", ephemeral=True)
        until = datetime.now(VN_TZ) + timedelta(hours=2)
        save_renewal_config({"snooze_until": _fmt_vn_dt(until)})
        await interaction.response.send_message(
            f"⏰ Đã tạm hoãn lời nhắc đến `<t:{int(until.timestamp())}:t>` (2 giờ nữa).",
            ephemeral=True,
        )


class HostRenewalCog(commands.Cog, name="HostRenewal"):
    """Hệ thống tự động nhắc gia hạn Host 4 ngày (KataBump)."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        cfg = load_renewal_config()
        self.bot.add_view(HostRenewalView(cfg.get("panel_url") or "https://dashboard.katabump.com/"))
        if not self.renewal_check_loop.is_running():
            self.renewal_check_loop.start()

    def cog_unload(self):
        if self.renewal_check_loop.is_running():
            self.renewal_check_loop.cancel()

    async def send_renewal_reminder(self, header_label: str, force: bool = False) -> Tuple[bool, str]:
        status = get_renewal_status()
        embed = build_renewal_embed(status, header_label=header_label)
        view = HostRenewalView(status.get("panel_url") or "https://dashboard.katabump.com/")
        sent_to: List[str] = []

        # 1. Kênh Discord riêng (nếu đã cấu hình)
        ch_id = int(status.get("channel_id") or 0)
        if ch_id:
            ch = self.bot.get_channel(ch_id)
            if ch is None:
                try:
                    ch = await self.bot.fetch_channel(ch_id)
                except Exception:
                    ch = None
            if ch:
                try:
                    await ch.send(content=f"<@{PRIMARY_BOT_OWNER_ID}>", embed=embed, view=view)
                    sent_to.append(f"#{getattr(ch, 'name', ch_id)}")
                except Exception as e:
                    print(f"⚠️ [HostRenewal] Không gửi được vào kênh {ch_id}: {e}")

        # 2. Gửi DM trực tiếp cho Owner
        if status.get("dm_owner", True) or force:
            try:
                owner = self.bot.get_user(PRIMARY_BOT_OWNER_ID) or await self.bot.fetch_user(PRIMARY_BOT_OWNER_ID)
                if owner:
                    await owner.send(embed=embed, view=view)
                    sent_to.append("DM Owner")
            except Exception as e:
                print(f"⚠️ [HostRenewal] Không gửi DM được cho Owner: {e}")

        if sent_to:
            return True, f"Đã gửi lời nhắc tới {', '.join(sent_to)}"
        return False, "Không gửi được DM hoặc kênh nhắc gia hạn."

    @tasks.loop(minutes=15)
    async def renewal_check_loop(self):
        await self.bot.wait_until_ready()
        try:
            st = get_renewal_status()
            if not st.get("enabled", True):
                return

            now = datetime.now(VN_TZ)
            snooze_dt = _parse_vn_dt(st.get("snooze_until", ""))
            if snooze_dt and now < snooze_dt:
                return

            hours_left = float(st.get("hours_left") or 999.0)
            sent_ms = list(st.get("sent_milestones") or [])

            # 1. Quá hạn hoặc đúng giờ hết hạn -> nhắc mỗi 3 giờ cho tới khi bấm Đã gia hạn
            if hours_left <= 0:
                last_ping = _parse_vn_dt(st.get("last_overdue_ping_at", ""))
                if not last_ping or (now - last_ping).total_seconds() >= 3 * 3600:
                    ok, info = await self.send_renewal_reminder(
                        header_label="🚨 KHẨN CẤP: ĐÃ ĐẾN HẠN GIA HẠN HOST KATABUMP!",
                    )
                    if ok:
                        save_renewal_config({"last_overdue_ping_at": _fmt_vn_dt(now)})
                        print(f"⏰ [HostRenewal] {info}")
                return

            # 2. Nhắc theo các mốc trước hạn (24h, 6h, 1h)
            milestones = sorted(
                [int(x) for x in (st.get("remind_before_hours") or [24, 6, 1]) if int(x) > 0]
            )
            for mh in milestones:
                tag = f"before_{mh}h"
                if hours_left <= mh and tag not in sent_ms:
                    ok, info = await self.send_renewal_reminder(
                        header_label=f"⏰ NHẮC GIA HẠN HOST — CÒN DƯỚI {mh} GIỜ!",
                    )
                    if ok:
                        sent_ms.append(tag)
                        save_renewal_config({"sent_milestones": sent_ms})
                        print(f"⏰ [HostRenewal] Mốc {tag}: {info}")
                    break
        except Exception as e:
            print(f"⚠️ [HostRenewal] Lỗi vòng lặp kiểm tra gia hạn: {e}")

    @app_commands.command(name="host-renewal", description="Xem lịch đếm ngược gia hạn Host (4 ngày) hoặc đánh dấu đã gia hạn")
    @app_commands.describe(action="status = xem hạn | done = xác nhận vừa gia hạn (+4 ngày) | test = gửi nhắc thử")
    @app_commands.choices(action=[
        app_commands.Choice(name="Xem lịch đếm ngược", value="status"),
        app_commands.Choice(name="✅ Xác nhận đã gia hạn (+4 ngày)", value="done"),
        app_commands.Choice(name="🔔 Gửi thử lời nhắc qua DM", value="test"),
    ])
    async def slash_host_renewal(self, interaction: discord.Interaction, action: str = "status"):
        if not _is_renewal_owner(interaction.user, interaction.guild):
            return await interaction.response.send_message("⛔ Chỉ Owner mới dùng được lệnh này.", ephemeral=True)
        if action == "done":
            st = mark_host_renewed()
            return await interaction.response.send_message(
                embed=build_renewal_embed(st, "✅ ĐÃ XÁC NHẬN GIA HẠN HOST (+4 NGÀY)!"),
                view=HostRenewalView(st.get("panel_url") or ""),
                ephemeral=True,
            )
        if action == "test":
            await interaction.response.defer(ephemeral=True)
            ok, info = await self.send_renewal_reminder("🔔 TEST LỜI NHẮC GIA HẠN HOST", force=True)
            return await interaction.followup.send(f"{'✅' if ok else '⚠️'} {info}", ephemeral=True)

        st = get_renewal_status()
        await interaction.response.send_message(
            embed=build_renewal_embed(st),
            view=HostRenewalView(st.get("panel_url") or ""),
            ephemeral=True,
        )

    @commands.command(name="giahan", aliases=["renew", "hostrenew", "nhacgiahan"])
    async def cmd_giahan(self, ctx: commands.Context, action: str = "", *, extra: str = ""):
        """
        Quản lý nhắc gia hạn Host 4 ngày:
          .giahan                  -> Xem đếm ngược & nút bấm
          .giahan done             -> Đánh dấu vừa gia hạn (+4 ngày)
          .giahan set 4 2026-12-18 -> Đặt chu kỳ & ngày hết hạn
          .giahan channel #kênh    -> Chọn thêm kênh nhận nhắc (hoặc off để tắt)
          .giahan test             -> Gửi thử lời nhắc DM ngay
        """
        if not _is_renewal_owner(ctx.author, ctx.guild):
            return await ctx.reply("⛔ Chỉ Owner mới dùng được lệnh quản lý gia hạn host.")

        sub = (action or "").strip().lower()
        if sub in ("done", "xong", "ok", "renewed"):
            st = mark_host_renewed()
            return await ctx.reply(
                embed=build_renewal_embed(st, "✅ ĐÃ XÁC NHẬN GIA HẠN HOST (+4 NGÀY)!"),
                view=HostRenewalView(st.get("panel_url") or ""),
            )

        if sub in ("test", "thu"):
            ok, info = await self.send_renewal_reminder("🔔 TEST LỜI NHẮC GIA HẠN HOST", force=True)
            return await ctx.reply(f"{'✅' if ok else '⚠️'} {info}")

        if sub in ("channel", "kenh"):
            if extra.strip().lower() in ("off", "0", "none", "tat"):
                save_renewal_config({"channel_id": "0"})
                return await ctx.reply("✅ Đã tắt gửi nhắc vào kênh (chỉ giữ gửi DM Owner).")
            target_ch = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else ctx.channel
            save_renewal_config({"channel_id": str(target_ch.id)})
            return await ctx.reply(f"✅ Đã gắn kênh nhận nhắc gia hạn Host: {target_ch.mention}")

        if sub == "set":
            parts = extra.strip().split()
            if not parts:
                return await ctx.reply("📌 Cú pháp: `.giahan set <số_ngày> [YYYY-MM-DD]` (VD: `.giahan set 4 2026-12-18`)")
            days = int(parts[0]) if parts[0].isdigit() else 4
            due_str = parts[1] if len(parts) >= 2 else ""
            st = mark_host_renewed(cycle_days=days, explicit_due_date=due_str)
            return await ctx.reply(
                embed=build_renewal_embed(st, f"✅ ĐÃ CẬP NHẬT LỊCH GIA HẠN ({days} NGÀY)"),
                view=HostRenewalView(st.get("panel_url") or ""),
            )

        st = get_renewal_status()
        await ctx.reply(
            embed=build_renewal_embed(st),
            view=HostRenewalView(st.get("panel_url") or ""),
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(HostRenewalCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.host_renewal (Nhắc Gia Hạn Host 4 Ngày)")
