# -*- coding: utf-8 -*-
"""
=============================================================================
WEB DASHBOARD LOWKEY & SELECT MENU PERSISTENT
- Giao diện web quản trị lowkey tối giản (Monochrome Dark), đọc template từ web/dashboard.html.
- Quản lý: Tổng quan, SePay Bank Webhook, Sản phẩm, Menu/Panel, Bill/Legit, Kênh/Tự động,
  Bảo mật (Anti-Alt + WordGuard), và Host & Backup (.zip / .db).
- Bảo mật: Secret Key -> HttpOnly Cookie, Rate Limit, CSRF header X-Dash, constant-time hmac.
=============================================================================
"""
import io
import os
import re
import sys
import json
import time
import hmac
import base64
import shutil
import zipfile
import asyncio
import hashlib
import secrets
import math
import sqlite3
import string
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
from aiohttp import web
import discord
from discord import ui
from discord.ext import commands

from core.branch_service import (
    get_branch_info,
    get_products_for_scope,
    link_guild_to_branch,
    list_public_branches,
    resolve_scope_key,
    sync_products_to_json_backup,
    unlink_guild,
    update_branch_settings,
    upsert_branch_group,
)
from core.db_migrations import run_migrations
from core.ui_theme import VN_TZ, fmt_vnd, parse_duration_extended

from core_services import (
    load_sepay_config,
    save_sepay_config,
    get_sepay_webhook_secret,
    set_sepay_webhook_secret,
    rotate_sepay_webhook_secret,
    mask_secret,
    get_recent_bank_txs,
    get_sepay_summary,
    apply_lowkey_preset,
    load_backup_config,
    save_backup_config,
    build_backup_zip_bytes,
    restore_backup_bytes,
    get_host_storage_info,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
CONFIG_DIR = os.path.join(BASE_DIR, "config")
WEB_DIR = os.path.join(BASE_DIR, "web")
DASH_HTML_FILE = os.path.join(WEB_DIR, "dashboard.html")

MENUS_FILE = os.path.join(DATA_DIR, "menus.json")
STATE_FILE = os.path.join(DATA_DIR, "dashboard_state.json")
CONFIG_FILE = os.path.join(CONFIG_DIR, "dashboard_config.json")
LEGIT_CONFIG_FILE = os.path.join(CONFIG_DIR, "legit_config.json")
BILL_CONFIG_FILE = os.path.join(CONFIG_DIR, "bill_config.json")
QR_UI_CONFIG_FILE = os.path.join(CONFIG_DIR, "qr_ui_config.json")
MENUS_UI_CONFIG_FILE = os.path.join(CONFIG_DIR, "menus_ui_config.json")
BANGGIA_CONFIG_FILE = os.path.join(CONFIG_DIR, "banggia_config.json")
PANEL_CONFIG_FILE = os.path.join(CONFIG_DIR, "panel_config.json")

OWNER_ID = int(os.getenv("BOT_OWNER_ID", "944428607642664972") or "944428607642664972")
CO_OWNER_ID = int(os.getenv("CO_OWNER_ID", "1034425910327259136") or "1034425910327259136")
DEFAULT_OWNER_IDS = {OWNER_ID, CO_OWNER_ID}

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
DEFAULT_PLACEHOLDER = "Chọn một mục..."
STARTED_AT = time.time()


def owner_ids(bot: Optional[commands.Bot] = None) -> set:
    ids = set(DEFAULT_OWNER_IDS)
    helpers = getattr(bot, "mk_helpers", None) or {}
    ids |= set(helpers.get("DASHBOARD_OWNER_IDS", set()))
    return ids


# =============================================================================
# I. LƯU TRỮ JSON
# =============================================================================
def _read_json(path: str, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:
        print(f"⚠️ [Dashboard] Lỗi đọc {os.path.basename(path)}: {e}")
        return default


def _write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_menus() -> Dict[str, dict]:
    data = _read_json(MENUS_FILE, {})
    menus = data.get("menus", {}) if isinstance(data, dict) else {}
    return menus if isinstance(menus, dict) else {}


def save_menus(menus: Dict[str, dict]) -> None:
    _write_json(MENUS_FILE, {"menus": menus})


def _clip(v: Any, n: int) -> str:
    return str(v or "").strip()[:n]


def valid_url(url: Any) -> bool:
    if not url or not isinstance(url, str):
        return False
    u = url.strip()
    return u.startswith(("http://", "https://")) and len(u) < 4000


def sanitize_menu(name: str, raw: Dict[str, Any], old: Optional[dict] = None) -> dict:
    old = old or {}
    color = _clip(raw.get("color"), 7)
    if not re.match(r"^#[0-9a-fA-F]{6}$", color):
        color = "#1E1F22"
    layout_mode = _clip(raw.get("layout_mode") or "classic", 24).lower()
    if layout_mode not in ("classic", "container_v2"):
        layout_mode = "classic"
    try:
        bpr = max(1, min(5, int(raw.get("buttons_per_row") or 3)))
    except Exception:
        bpr = 3
    options: List[dict] = []
    for o in (raw.get("options") or [])[:25]:
        if not isinstance(o, dict):
            continue
        label = _clip(o.get("label"), 100)
        if not label:
            continue
        options.append({
            "label": label,
            "emoji": _normalize_emoji_str(o.get("emoji")),
            "description": _clip(o.get("description"), 100),
            "content": str(o.get("content") or "")[:4000],
            "image": str(o.get("image") or "").strip()[:4000],
        })
    buttons: List[dict] = []
    for b in (raw.get("buttons") or [])[:20]:
        if not isinstance(b, dict):
            continue
        label = _clip(b.get("label"), 80)
        if not label:
            continue
        buttons.append({
            "label": label,
            "emoji": _normalize_emoji_str(b.get("emoji")),
            "style": _clip(b.get("style") or "secondary", 20),
            "action": _clip(b.get("action") or "msg", 20),
            "url": str(b.get("url") or "").strip()[:4000],
            "content": str(b.get("content") or "")[:4000],
            "image": str(b.get("image") or "").strip()[:4000],
        })
    return {
        "name": name,
        "layout_mode": layout_mode,
        "use_accent": bool(raw.get("use_accent", False)),
        "show_dividers": bool(raw.get("show_dividers", True)),
        "buttons_per_row": bpr,
        "mid_content": str(raw.get("mid_content") or "")[:1500],
        "title": _clip(raw.get("title"), 256),
        "description": str(raw.get("description") or "")[:4000],
        "color": color,
        "image": str(raw.get("image") or "").strip()[:4000],
        "thumbnail": str(raw.get("thumbnail") or "").strip()[:4000],
        "footer": _clip(raw.get("footer"), 200),
        "placeholder": _clip(raw.get("placeholder"), 150) or DEFAULT_PLACEHOLDER,
        "options": options,
        "buttons": buttons,
        "last_guild_id": old.get("last_guild_id", "0"),
        "last_channel_id": old.get("last_channel_id", "0"),
        "last_message_id": old.get("last_message_id", "0"),
    }


# =============================================================================
# II. EMOJI & EMBED
# =============================================================================
def _normalize_emoji_str(raw: str, guild: Optional[discord.Guild] = None) -> str:
    s = _clip(raw, 80)
    if not s:
        return ""
    try:
        from bot import normalize_emoji_code
        return normalize_emoji_code(s, guild)[:80]
    except Exception:
        return s


def parse_emoji(raw: str, guild: Optional[discord.Guild] = None):
    try:
        from bot import parse_discord_emoji
        res = parse_discord_emoji(raw, guild)
        if res is not None:
            return res
    except Exception:
        pass
    raw = (raw or "").strip()
    if not raw or raw.lower() in ("none", "null"):
        return None
    m = re.match(r"^<(a?):([A-Za-z0-9_~-]{1,32}):(\d{15,25})>$", raw)
    if m:
        eid = int(m.group(3))
        is_anim = bool(m.group(1))
        name = m.group(2)
        if guild and getattr(guild, "emojis", None):
            for e in guild.emojis:
                if e.id == eid:
                    is_anim = is_anim or bool(e.animated)
                    name = e.name
                    break
        return discord.PartialEmoji(name=name, id=eid, animated=is_anim)
    m = re.match(r"^:([A-Za-z0-9_~-]{1,32}):$", raw)
    if m and guild:
        best = None
        for e in guild.emojis:
            if e.name.lower() == m.group(1).lower():
                if e.animated:
                    return discord.PartialEmoji(name=e.name, id=e.id, animated=True)
                best = best or discord.PartialEmoji(name=e.name, id=e.id, animated=False)
        return best
    if any(ord(c) > 127 for c in raw):
        return raw[:8]
    return None


def resolve_shortcodes(guild: Optional[discord.Guild], text: str) -> str:
    if not text:
        return ""
    try:
        from bot import resolve_guild_emojis_in_text
        return resolve_guild_emojis_in_text(guild, text)
    except Exception:
        if not guild or not guild.emojis:
            return text
        emoji_map = {e.name.lower(): str(e) for e in guild.emojis}
        return re.sub(
            r"(?<!<a)(?<!<):([A-Za-z0-9_]{2,32}):(?!\d+>)",
            lambda m: emoji_map.get(m.group(1).lower(), m.group(0)),
            text,
        )


def _color_int(menu: dict) -> int:
    try:
        return int(str(menu.get("color", "#1E1F22")).lstrip("#"), 16)
    except ValueError:
        return 0x1E1F22


def build_menu_embed(menu: dict, guild: Optional[discord.Guild]) -> discord.Embed:
    title = resolve_shortcodes(guild, menu.get("title", "")) or None
    desc = resolve_shortcodes(guild, menu.get("description", "")) or None
    embed = discord.Embed(title=title, description=desc, color=_color_int(menu))
    if not title and not desc:
        embed.description = "\u200b"
    img = str(menu.get("image") or "").strip()
    if valid_url(img):
        embed.set_image(url=img)
    thumb = str(menu.get("thumbnail") or "").strip()
    if valid_url(thumb):
        embed.set_thumbnail(url=thumb)
    if menu.get("footer"):
        embed.set_footer(text=menu["footer"])
    return embed


def build_select_options(menu: dict, guild: Optional[discord.Guild]) -> List[discord.SelectOption]:
    opts: List[discord.SelectOption] = []
    for i, o in enumerate(menu.get("options", [])[:25]):
        kw: Dict[str, Any] = {"label": o["label"][:100], "value": str(i)}
        if o.get("description"):
            kw["description"] = o["description"][:100]
        try:
            em = parse_emoji(o.get("emoji", ""), guild)
        except Exception:
            em = None
        if em:
            kw["emoji"] = em
        opts.append(discord.SelectOption(**kw))
    return opts


# =============================================================================
# III. SELECT MENU PERSISTENT
# =============================================================================
class MenuSelect(ui.Select):
    def __init__(self, name: str, menu: Optional[dict] = None, guild: Optional[discord.Guild] = None):
        options = build_select_options(menu, guild) if menu else []
        if not options:
            options = [discord.SelectOption(label="Trống", value="0")]
        super().__init__(
            custom_id=f"mkmenu:{name}",
            placeholder=((menu or {}).get("placeholder") or DEFAULT_PLACEHOLDER)[:150],
            min_values=1,
            max_values=1,
            options=options,
        )
        self.menu_name = name

    async def callback(self, interaction: discord.Interaction):
        await handle_menu_select(interaction, self.menu_name, self.values[0])


class MenuActionButton(ui.Button):
    def __init__(self, menu_name: str, idx: int, b_data: dict, guild: Optional[discord.Guild] = None):
        style_map = {
            "primary": discord.ButtonStyle.primary,
            "secondary": discord.ButtonStyle.secondary,
            "success": discord.ButtonStyle.success,
            "danger": discord.ButtonStyle.danger,
            "link": discord.ButtonStyle.link,
        }
        btn_style = style_map.get(b_data.get("style", "secondary"), discord.ButtonStyle.secondary)
        action = b_data.get("action", "msg")
        if action == "link" or btn_style == discord.ButtonStyle.link:
            btn_style = discord.ButtonStyle.link

        label = str(b_data.get("label") or "Nút")[:80]
        kw: Dict[str, Any] = {"label": label, "style": btn_style}
        em = parse_emoji(b_data.get("emoji", ""), guild)
        if em:
            kw["emoji"] = em

        if btn_style == discord.ButtonStyle.link:
            kw["url"] = (b_data.get("url") or "https://discord.com").strip()
            super().__init__(**kw)
        else:
            kw["custom_id"] = f"mkbtn:{menu_name}:{idx}"
            super().__init__(**kw)
            self.menu_name = menu_name
            self.idx = idx

    async def callback(self, interaction: discord.Interaction):
        await handle_menu_button_click(interaction, self.menu_name, self.idx)


class MenuView(ui.View):
    def __init__(self, name: str, menu: Optional[dict] = None, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        menu = menu or {}
        if menu.get("options"):
            self.add_item(MenuSelect(name, menu, guild))
        max_btn = 15 if menu.get("options") else 20
        for i, b in enumerate((menu.get("buttons") or [])[:max_btn]):
            if isinstance(b, dict) and b.get("label"):
                btn = MenuActionButton(name, i, b, guild)
                btn.row = (1 if menu.get("options") else 0) + (i // 5)
                self.add_item(btn)


class MenuLayoutV2(ui.LayoutView):
    """Card Container V2 tối giản."""
    def __init__(self, name: str, menu: Optional[dict] = None, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=None)
        menu = menu or {}
        show_div = menu.get("show_dividers", True)
        use_accent = bool(menu.get("use_accent", False))
        accent_val = _color_int(menu) if use_accent else None

        children: List[ui.Item] = []
        title_raw = resolve_shortcodes(guild, menu.get("title", ""))
        desc_raw = resolve_shortcodes(guild, menu.get("description", ""))
        top_parts = []
        if title_raw:
            t_line = title_raw if title_raw.lstrip().startswith("#") else f"## {title_raw}"
            top_parts.append(t_line)
        if desc_raw:
            top_parts.append(desc_raw)
        top_text = "\n".join(top_parts).strip() or "\u200b"

        thumb_url = str(menu.get("thumbnail") or "").strip()
        if valid_url(thumb_url):
            children.append(ui.Section(ui.TextDisplay(top_text[:1800]), accessory=ui.Thumbnail(thumb_url)))
        else:
            children.append(ui.TextDisplay(top_text[:1800]))

        if show_div:
            children.append(ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))

        mid_raw = resolve_shortcodes(guild, menu.get("mid_content", ""))
        if mid_raw:
            children.append(ui.TextDisplay(mid_raw[:1500]))
        img_url = str(menu.get("image") or "").strip()
        if valid_url(img_url):
            children.append(ui.MediaGallery(discord.MediaGalleryItem(img_url)))

        footer_raw = resolve_shortcodes(guild, menu.get("footer", ""))
        if footer_raw:
            f_lines = [f"-# {ln}" if ln.strip() and not ln.lstrip().startswith("-#") else ln for ln in footer_raw.splitlines()]
            children.append(ui.TextDisplay("\n".join(f_lines)[:400]))

        has_controls = bool(menu.get("options") or menu.get("buttons"))
        if show_div and has_controls:
            children.append(ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))

        max_rows = 5
        used_rows = 0
        if menu.get("options"):
            children.append(ui.ActionRow(MenuSelect(name, menu, guild)))
            used_rows += 1

        btns = [b for b in (menu.get("buttons") or [])[:20] if isinstance(b, dict) and b.get("label")]
        if btns:
            avail_rows = max(1, max_rows - used_rows)
            try:
                bpr = max(1, min(5, int(menu.get("buttons_per_row") or 3)))
            except Exception:
                bpr = 3
            while bpr < 5 and ((len(btns) + bpr - 1) // bpr) > avail_rows:
                bpr += 1
            for start in range(0, min(len(btns), avail_rows * bpr), bpr):
                chunk = btns[start:start + bpr]
                row_btns = [MenuActionButton(name, start + j, b, guild) for j, b in enumerate(chunk)]
                children.append(ui.ActionRow(*row_btns))

        self.add_item(ui.Container(*children, accent_color=accent_val))


def build_runtime_menu_view(name: str, menu: dict, guild: Optional[discord.Guild] = None):
    if (menu or {}).get("layout_mode") == "container_v2":
        return MenuLayoutV2(name, menu, guild)
    return MenuView(name, menu, guild)


async def handle_menu_button_click(interaction: discord.Interaction, name: str, idx: int):
    menu = load_menus().get(name)
    if not menu:
        return await interaction.response.send_message("Menu không tồn tại.", ephemeral=True)
    buttons = menu.get("buttons", [])
    if idx >= len(buttons):
        return await interaction.response.send_message("Nút không tồn tại.", ephemeral=True)
    b = buttons[idx]
    action = b.get("action", "msg")

    if action == "ticket_buy":
        try:
            from bot import TicketCreateModal
            return await interaction.response.send_modal(TicketCreateModal())
        except Exception:
            return await interaction.response.send_message("Dùng `.ticket`.", ephemeral=True)
    elif action == "ticket_ask":
        try:
            from bot import AskTicketModal
            return await interaction.response.send_modal(AskTicketModal())
        except Exception:
            return await interaction.response.send_message("Dùng `.ticket`.", ephemeral=True)
    elif action == "vietqr":
        try:
            from bot import get_guild_settings, fetch_qr_image_bytes, build_quick_qr_embed
            import io
            settings = get_guild_settings(interaction.guild_id)
            note = f"MUA {interaction.user.name}"
            img_data, fallback_url = await fetch_qr_image_bytes(
                settings["bank_code"], settings["account_no"], settings["account_name"], 0, note
            )
            embed = build_quick_qr_embed(
                guild=interaction.guild,
                settings=settings,
                note=note,
                channel=interaction.channel,
            )
            if img_data:
                qr_file = discord.File(io.BytesIO(img_data), filename="vietqr.png")
                embed.set_image(url="attachment://vietqr.png")
                return await interaction.response.send_message(embed=embed, file=qr_file, ephemeral=True)
            embed.set_image(url=fallback_url)
            return await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception as e:
            return await interaction.response.send_message(f"Lỗi QR: {e}", ephemeral=True)
    else:
        content = resolve_shortcodes(interaction.guild, b.get("content") or b.get("label", ""))
        embed = discord.Embed(description=content[:4096], color=_color_int(menu))
        img = str(b.get("image") or "").strip()
        if valid_url(img):
            embed.set_image(url=img)
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def handle_menu_select(interaction: discord.Interaction, name: str, value: str):
    menu = load_menus().get(name)
    if not menu:
        return await interaction.response.send_message("Menu không tồn tại.", ephemeral=True)
    try:
        opt = menu["options"][int(value)]
    except (ValueError, IndexError):
        return await interaction.response.send_message("Mục không tồn tại.", ephemeral=True)
    content = resolve_shortcodes(interaction.guild, opt.get("content") or opt["label"])
    embed = discord.Embed(description=content[:4096], color=_color_int(menu))
    img = opt.get("image") or ""
    if not valid_url(img):
        m = re.search(r"(https?://\S+\.(?:png|jpg|jpeg|gif|gifv|webp))", content, re.I)
        img = m.group(1) if m else ""
    if valid_url(img):
        embed.set_image(url=img)
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def resolve_channel(guild: discord.Guild, channel_id: int):
    ch = guild.get_channel(channel_id) or guild.get_thread(channel_id)
    if ch is None:
        try:
            ch = await guild.fetch_channel(channel_id)
        except Exception:
            ch = None
    return ch if isinstance(ch, (discord.TextChannel, discord.Thread)) else None


async def send_menu(bot: commands.Bot, name: str, guild_id: int, channel_id: int, mode: str = "new") -> discord.Message:
    menus = load_menus()
    menu = menus.get(name)
    if not menu:
        raise ValueError("Menu không tồn tại")
    if not menu.get("options") and not menu.get("buttons"):
        raise ValueError("Cần ít nhất 1 mục hoặc 1 nút")
    guild = bot.get_guild(guild_id)
    if not guild:
        raise ValueError("Bot không ở server này")
    channel = await resolve_channel(guild, channel_id)
    if not channel:
        raise ValueError("Không tìm thấy kênh")

    if not getattr(bot, "_app_emojis_cache", None):
        ref_fn = _helpers(bot).get("refresh_app_emojis_cache")
        if ref_fn:
            try:
                await ref_fn(bot)
            except Exception:
                pass

    is_v2 = menu.get("layout_mode") == "container_v2"
    view = build_runtime_menu_view(name, menu, guild)
    embed = None if is_v2 else build_menu_embed(menu, guild)

    message: Optional[discord.Message] = None
    if mode == "update" and str(menu.get("last_channel_id")) == str(channel.id) and menu.get("last_message_id", "0") != "0":
        try:
            message = await channel.fetch_message(int(menu["last_message_id"]))
            if is_v2:
                await message.edit(view=view)
            else:
                await message.edit(embed=embed, view=view)
        except (discord.NotFound, discord.HTTPException):
            message = None
    if message is None:
        if is_v2:
            message = await channel.send(view=view)
        else:
            message = await channel.send(embed=embed, view=view)

    bot.add_view(build_runtime_menu_view(name, menu, guild))
    menu["last_guild_id"] = str(guild.id)
    menu["last_channel_id"] = str(channel.id)
    menu["last_message_id"] = str(message.id)
    menus[name] = menu
    save_menus(menus)
    return message


# =============================================================================
# IV. XÁC THỰC DASHBOARD & TRANG PHỤ LOWKEY
# =============================================================================
def rotate_secret() -> str:
    s = secrets.token_urlsafe(32)
    _write_json(STATE_FILE, {"secret": s, "rotated_at": int(time.time())})
    return s


def get_secret() -> str:
    env_key = (os.getenv("DASHBOARD_SECRET") or "").strip()
    if env_key:
        return env_key
    s = _read_json(STATE_FILE, {}).get("secret")
    return s if s else rotate_secret()


def session_token() -> str:
    return hashlib.sha256(("mkdash|" + get_secret()).encode()).hexdigest()


_FAILS: Dict[str, List[float]] = {}


def _client_ip(request: web.Request) -> str:
    fwd = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return fwd or (request.remote or "?")


def _rate_limited(ip: str) -> bool:
    now = time.time()
    arr = [t for t in _FAILS.get(ip, []) if now - t < 600]
    _FAILS[ip] = arr
    return len(arr) >= 8


def _is_authed(request: web.Request) -> bool:
    cookie = request.cookies.get("mkdash", "")
    if cookie and hmac.compare_digest(cookie, session_token()):
        return True
    key = request.query.get("key", "")
    if key and hmac.compare_digest(key, get_secret()):
        return True
    auth = request.headers.get("X-Dash-Key", "") or request.headers.get("Authorization", "")
    if auth:
        token = auth.replace("Bearer ", "").strip()
        if token and (hmac.compare_digest(token, get_secret()) or hmac.compare_digest(token, session_token())):
            return True
    return False


UNAUTH_HTML = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Console · Login</title>
<style>
body{background:#09090b;color:#fafafa;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;padding:20px;box-sizing:border-box}
.box{background:#111114;border:1px solid #27272a;padding:28px;border-radius:12px;max-width:380px;width:100%}
h2{margin:0 0 6px;font-size:16px;font-weight:600;letter-spacing:-.01em}
p{color:#71717a;margin:0 0 18px;font-size:13px}
input{width:100%;background:#09090b;border:1px solid #27272a;color:#fafafa;border-radius:8px;padding:10px 12px;font:13px ui-monospace,monospace;margin-bottom:12px;box-sizing:border-box}
input:focus{outline:none;border-color:#71717a}
button{width:100%;background:#fafafa;color:#09090b;border:0;border-radius:8px;padding:10px;font:600 13px system-ui,sans-serif;cursor:pointer}
button:hover{opacity:.9}
.hint{color:#71717a;font-size:12px;margin-top:14px}
code{background:#18181b;border:1px solid #27272a;padding:1px 5px;border-radius:4px;color:#d4d4d8}
</style>
</head>
<body>
<div class="box">
  <h2>Console</h2>
  <p>Nhập Secret Key hoặc link từ <code>.dashboard</code>.</p>
  <form onsubmit="event.preventDefault();doLogin();">
    <input id="keyIn" type="password" placeholder="Secret key..." required autofocus>
    <button type="submit">Đăng nhập</button>
  </form>
  <div class="hint">Discord: <code>.dashboard</code></div>
</div>
<script>
function doLogin(){
  let v = document.getElementById('keyIn').value.trim();
  if (!v) return;
  try {
    if (v.includes('key=')) {
      const u = new URL(v, window.location.href);
      v = u.searchParams.get('key') || v;
    }
  } catch(e) {}
  try { localStorage.setItem('mkdash_key', v); } catch(e){}
  window.location.href = '/dash/login?key=' + encodeURIComponent(v);
}
</script>
</body>
</html>"""


VERIFY_SUCCESS_HTML = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Verified</title>
<style>
body{background:#09090b;color:#fafafa;font-family:system-ui,-apple-system,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;padding:20px}
.box{background:#111114;border:1px solid #27272a;padding:28px;border-radius:12px;max-width:380px;width:100%;text-align:center}
h2{margin:0 0 8px;font-size:16px;color:#22c55e}
p{color:#71717a;font-size:13px;margin:0 0 16px}
.badge{background:#09090b;border:1px solid #27272a;padding:8px;border-radius:8px;font:12px ui-monospace,monospace;margin-bottom:16px;color:#d4d4d8}
a{display:inline-block;background:#fafafa;color:#09090b;text-decoration:none;padding:9px 18px;border-radius:8px;font-size:13px;font-weight:600}
</style>
</head>
<body>
<div class="box">
  <h2>Đã xác minh</h2>
  <p>Có thể đóng trang này và quay lại Discord.</p>
  <div class="badge">IP: {ip}</div>
  <a href="https://discord.com/app" onclick="window.close();">Discord</a>
</div>
</body>
</html>"""


VERIFY_ALT_HTML = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Flagged</title>
<style>
body{background:#09090b;color:#fafafa;font-family:system-ui,-apple-system,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;padding:20px}
.box{background:#111114;border:1px solid #7f1d1d;padding:28px;border-radius:12px;max-width:380px;width:100%;text-align:center}
h2{margin:0 0 8px;font-size:16px;color:#ef4444}
p{color:#71717a;font-size:13px;margin:0 0 16px}
.badge{background:#09090b;border:1px solid #27272a;padding:8px;border-radius:8px;font:12px ui-monospace,monospace;margin-bottom:16px;color:#fbbf24}
a{display:inline-block;background:#27272a;color:#fafafa;text-decoration:none;padding:9px 18px;border-radius:8px;font-size:13px;font-weight:600}
</style>
</head>
<body>
<div class="box">
  <h2>Trùng IP</h2>
  <p>Đã ghi nhận và gửi quản trị viên kiểm tra.</p>
  <div class="badge">IP: {ip}</div>
  <a href="https://discord.com/app" onclick="window.close();">Discord</a>
</div>
</body>
</html>"""


@web.middleware
async def dash_middleware(request: web.Request, handler):
    try:
        is_authed = _is_authed(request)
        if request.path.rstrip("/") != "/dash/login" and not is_authed:
            if request.path.startswith("/dash/api/"):
                return web.json_response({"ok": False, "error": "Chưa đăng nhập"}, status=401)
            return web.Response(text=UNAUTH_HTML, content_type="text/html", status=401)

        if (
            request.path.startswith("/dash/api/")
            and request.method not in ("GET", "HEAD")
            and request.headers.get("X-Dash") != "1"
        ):
            return web.json_response({"ok": False, "error": "Yêu cầu không hợp lệ"}, status=403)

        resp = await handler(request)
    except web.HTTPException as e:
        resp = e

    key = request.query.get("key", "")
    if key and hmac.compare_digest(key, get_secret()):
        is_sec = request.url.scheme == "https" or request.headers.get("X-Forwarded-Proto", "").lower() == "https"
        resp.set_cookie("mkdash", session_token(), max_age=7 * 86400, path="/", httponly=True, samesite="Lax", secure=is_sec)

    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


# =============================================================================
# V. HANDLER WEB API
# =============================================================================
def _err(msg: str, status: int = 400) -> web.Response:
    return web.json_response({"ok": False, "error": msg}, status=status)


def _bot(request: web.Request) -> commands.Bot:
    return request.app["bot"]


def _helpers(bot: commands.Bot) -> dict:
    return getattr(bot, "mk_helpers", {}) or {}


def _extras():
    from cogs import mk_extras
    return mk_extras


def _db_path(bot: commands.Bot) -> str:
    return _helpers(bot).get("DB_PATH") or os.getenv("DB_PATH") or "bot_data.db"


def _guild(request: web.Request) -> discord.Guild:
    try:
        g = _bot(request).get_guild(int(request.match_info["gid"]))
    except ValueError:
        g = None
    if not g:
        raise web.HTTPNotFound(text=json.dumps({"ok": False, "error": "Không tìm thấy server"}), content_type="application/json")
    return g


async def h_login(request: web.Request):
    ip = _client_ip(request)
    if _rate_limited(ip):
        return web.Response(text="Quá nhiều lần thử sai, đợi 10 phút.", status=429)
    key = request.query.get("key", "")
    if key and hmac.compare_digest(key, get_secret()):
        resp = web.HTTPFound("/dash/")
        is_sec = request.url.scheme == "https" or request.headers.get("X-Forwarded-Proto", "").lower() == "https"
        resp.set_cookie("mkdash", session_token(), max_age=7 * 86400, path="/", httponly=True, samesite="Lax", secure=is_sec)
        return resp
    _FAILS.setdefault(ip, []).append(time.time())
    return web.Response(text=UNAUTH_HTML, content_type="text/html", status=401)


async def h_page(request: web.Request):
    if os.path.isfile(DASH_HTML_FILE):
        with open(DASH_HTML_FILE, "r", encoding="utf-8") as f:
            return web.Response(text=f.read(), content_type="text/html")
    return web.Response(text="Missing web/dashboard.html", status=500)


async def h_me(request: web.Request):
    bot = _bot(request)
    h = _helpers(bot)
    lat = 0
    try:
        if bot.latency is not None and not math.isinf(bot.latency) and not math.isnan(bot.latency):
            lat = max(0, round(bot.latency * 1000))
    except Exception:
        lat = 0

    av = ""
    try:
        av = bot.user.display_avatar.url if bot.user else ""
    except Exception:
        av = ""

    guild_list = []
    try:
        for g in bot.guilds:
            guild_list.append({
                "id": str(g.id),
                "name": g.name,
                "icon": g.icon.url if g.icon else "",
                "members": getattr(g, "member_count", 0) or 0,
            })
    except Exception:
        pass

    words_count = 0
    try:
        words_count = len(_extras().get_words())
    except Exception:
        pass

    sepay_sum = {"total_count": 0, "total_amount": 0, "today_count": 0, "today_amount": 0, "pending_count": 0}
    try:
        with h["get_db"]() as conn:
            sepay_sum = get_sepay_summary(conn)
    except Exception:
        pass

    storage = get_host_storage_info(_db_path(bot))
    sec, _ = get_sepay_webhook_secret()
    scfg = load_sepay_config()

    return web.json_response({
        "ok": True,
        "bot": {
            "name": str(bot.user or "Bot"),
            "id": str(getattr(bot.user, "id", 0) or 0),
            "avatar": av,
            "latency": lat,
            "uptime": int(time.time() - STARTED_AT),
        },
        "menus": len(load_menus()),
        "words": words_count,
        "sepay": {
            **sepay_sum,
            "enabled": bool(scfg.get("enabled", True)),
            "auth_ready": bool(sec),
        },
        "storage": storage,
        "guilds": guild_list,
    })


def _read_channel_settings(bot: commands.Bot, guild: discord.Guild) -> Dict[str, str]:
    h = _helpers(bot)
    out = {"legit_channel_id": "0", "ticket_log_channel_id": "0", "order_channel_id": "0"}
    try:
        settings = h["get_guild_settings"](guild.id)
        for k in out:
            out[k] = str(settings.get(k) or 0)
    except Exception:
        pass
    try:
        from cogs.security_ticket_secret import get_ticket_log_channel_id
        tl = get_ticket_log_channel_id(guild.id)
        if tl:
            out["ticket_log_channel_id"] = str(tl)
    except Exception:
        pass
    return out


_EMOJI_CACHE: Dict[int, tuple[float, List[dict], List[dict]]] = {}


def _serialize_emoji(e, guild_label: str = "") -> dict:
    anim = bool(getattr(e, "animated", False))
    eid = str(getattr(e, "id", ""))
    name = str(getattr(e, "name", "") or "emoji")
    code = f"<{'a' if anim else ''}:{name}:{eid}>"
    # Dùng URL sạch .gif/.png (tránh lỗi discord.py 2.7 trả .webp?animated=true rồi frontend nối ?size=48 làm đứng hình!)
    ext = "gif" if anim else "png"
    url = f"https://cdn.discordapp.com/emojis/{eid}.{ext}"
    webp_url = f"https://cdn.discordapp.com/emojis/{eid}.webp?animated=true" if anim else url
    return {
        "id": eid,
        "name": name,
        "animated": anim,
        "code": code,
        "url": url,
        "webp_url": webp_url,
        "guild": guild_label,
    }


async def _collect_full_emojis(bot: commands.Bot, g: discord.Guild, force_refresh: bool = False) -> tuple[List[dict], List[dict]]:
    """Lấy FULL 100% Emoji của server (fetch trực tiếp từ Discord API, không cắt 120/150) + App Emojis + Server khác."""
    now = time.time()
    cached = _EMOJI_CACHE.get(g.id)
    if not force_refresh and cached and (now - cached[0]) < 120:
        return cached[1], cached[2]

    guild_emojis_raw = list(getattr(g, "emojis", []) or [])
    if hasattr(g, "fetch_emojis"):
        try:
            fetched = await g.fetch_emojis()
            if fetched is not None:
                guild_emojis_raw = list(fetched)
        except Exception:
            pass

    guild_emojis: List[dict] = []
    seen_ids = set()
    for e in guild_emojis_raw:
        if getattr(e, "available", True) is False:
            continue
        eid = str(getattr(e, "id", ""))
        if not eid or eid in seen_ids:
            continue
        seen_ids.add(eid)
        guild_emojis.append(_serialize_emoji(e, g.name))
    guild_emojis.sort(key=lambda x: x["name"].lower())

    extra_emojis: List[dict] = []
    # 1. Application Emojis của Bot (Discord cho phép tới 2.000 emoji riêng của App Bot)
    if bot and hasattr(bot, "fetch_application_emojis"):
        try:
            app_emjs = await bot.fetch_application_emojis()
            if app_emjs is not None:
                try:
                    setattr(bot, "_app_emojis_cache", list(app_emjs))
                except Exception:
                    pass
            for e in (app_emjs or []):
                eid = str(getattr(e, "id", ""))
                if not eid or eid in seen_ids:
                    continue
                seen_ids.add(eid)
                extra_emojis.append(_serialize_emoji(e, "Bot App"))
        except Exception:
            pass

    # 2. Toàn bộ Emoji từ các server khác mà Bot đang ở trong (KHÔNG cắt [:150])
    if bot and getattr(bot, "guilds", None):
        for og in bot.guilds:
            if og.id == g.id:
                continue
            og_raw = list(getattr(og, "emojis", []) or [])
            if force_refresh and hasattr(og, "fetch_emojis"):
                try:
                    fetched_og = await og.fetch_emojis()
                    if fetched_og is not None:
                        og_raw = list(fetched_og)
                except Exception:
                    pass
            for e in og_raw:
                if getattr(e, "available", True) is False:
                    continue
                eid = str(getattr(e, "id", ""))
                if not eid or eid in seen_ids:
                    continue
                seen_ids.add(eid)
                extra_emojis.append(_serialize_emoji(e, og.name))
    elif bot and getattr(bot, "emojis", None):
        for e in bot.emojis:
            if getattr(e, "available", True) is False:
                continue
            eid = str(getattr(e, "id", ""))
            if not eid or eid in seen_ids:
                continue
            seen_ids.add(eid)
            extra_emojis.append(_serialize_emoji(e, e.guild.name if getattr(e, "guild", None) else ""))

    extra_emojis.sort(key=lambda x: (x["guild"].lower(), x["name"].lower()))
    _EMOJI_CACHE[g.id] = (now, guild_emojis, extra_emojis)
    return guild_emojis, extra_emojis


async def h_guild(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    chans = sorted(
        g.text_channels,
        key=lambda c: ((c.category.position if c.category else -1), c.position),
    )
    force_refresh = request.query.get("refresh") in ("1", "true", "yes")
    guild_emojis, extra_emojis = await _collect_full_emojis(bot, g, force_refresh=force_refresh)
    return web.json_response({
        "ok": True,
        "channels": [{"id": str(c.id), "name": c.name, "category": c.category.name if c.category else ""} for c in chans],
        "emojis": guild_emojis,
        "extra_emojis": extra_emojis,
        "emoji_counts": {"guild": len(guild_emojis), "extra": len(extra_emojis)},
        "roles": [{"id": str(r.id), "name": r.name, "color": str(r.color)} for r in sorted(g.roles, key=lambda x: x.position, reverse=True) if not r.is_default()],
        "settings": _read_channel_settings(bot, g),
        "welcome": _extras().get_welcome(g.id),
    })


async def h_guild_emojis(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    force_refresh = request.query.get("refresh") in ("1", "true", "yes")
    guild_emojis, extra_emojis = await _collect_full_emojis(bot, g, force_refresh=force_refresh)
    return web.json_response({
        "ok": True,
        "emojis": guild_emojis,
        "extra_emojis": extra_emojis,
        "emoji_counts": {"guild": len(guild_emojis), "extra": len(extra_emojis)},
    })


# ---------- GLOBAL UI ICON PACK API (26 SYSTEM ICONS PER GUILD) ----------
async def h_ui_icons_get(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    from core.ui_theme import get_effective_icons_catalog
    db_path = h.get("DB_PATH") or "bot_data.db"
    items = get_effective_icons_catalog(bot, g, db_path)
    return web.json_response({"ok": True, "guild_id": str(g.id), "icons": items})


async def h_ui_icons_put(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    try:
        body = await request.json()
    except Exception:
        return _err("JSON không hợp lệ")
    raw_icons = body.get("icons") if isinstance(body, dict) and isinstance(body.get("icons"), dict) else body
    if not isinstance(raw_icons, dict):
        return _err("Dữ liệu icons không hợp lệ")
    merge = bool(body.get("merge", False)) if isinstance(body, dict) else False
    from core.ui_theme import save_custom_icons, get_effective_icons_catalog
    db_path = h.get("DB_PATH") or "bot_data.db"
    save_custom_icons(db_path, g.id, raw_icons, merge=merge)
    items = get_effective_icons_catalog(bot, g, db_path)
    return web.json_response({"ok": True, "guild_id": str(g.id), "icons": items})


async def h_ui_icons_reset(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    from core.ui_theme import save_custom_icons, get_effective_icons_catalog
    db_path = h.get("DB_PATH") or "bot_data.db"
    save_custom_icons(db_path, g.id, {}, merge=False)
    items = get_effective_icons_catalog(bot, g, db_path)
    return web.json_response({"ok": True, "guild_id": str(g.id), "icons": items})


# ---------- TICKET ACCESS CONTROL API (WHO CAN VIEW TICKETS) ----------
async def h_ticket_access_get(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    load_ta = h.get("load_ticket_access_config")
    cfg = load_ta(g.id) if load_ta else {}
    return web.json_response({
        "ok": True,
        "guild_id": str(g.id),
        "config": {
            **cfg,
            "allowed_role_ids": [str(x) for x in (cfg.get("allowed_role_ids") or [])],
            "allowed_user_ids": [str(x) for x in (cfg.get("allowed_user_ids") or [])],
            "ping_role_ids": [str(x) for x in (cfg.get("ping_role_ids") or [])],
        },
    })


async def h_ticket_access_put(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    save_ta = h.get("save_ticket_access_config")
    if not save_ta:
        return _err("Chức năng phân quyền Ticket chưa sẵn sàng")
    try:
        body = await request.json()
    except Exception:
        return _err("JSON không hợp lệ")
    if not isinstance(body, dict):
        return _err("Dữ liệu không hợp lệ")
    saved = save_ta(g.id, body)
    return web.json_response({
        "ok": True,
        "guild_id": str(g.id),
        "config": {
            **saved,
            "allowed_role_ids": [str(x) for x in (saved.get("allowed_role_ids") or [])],
            "allowed_user_ids": [str(x) for x in (saved.get("allowed_user_ids") or [])],
            "ping_role_ids": [str(x) for x in (saved.get("ping_role_ids") or [])],
        },
    })


async def h_ticket_access_sync(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    sync_fn = h.get("sync_ticket_categories_permissions")
    if not sync_fn:
        return _err("Chức năng đồng bộ danh mục Ticket chưa sẵn sàng")
    res = await sync_fn(g)
    return web.json_response({"ok": True, **res})


# ---------- SEPAY & BANK API ----------
async def h_sepay_get(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    settings = h["get_guild_settings"](g.id)
    scfg = load_sepay_config()
    sec, sec_src = get_sepay_webhook_secret()
    base = await get_base_url(bot)
    g_ch = (scfg.get("guild_channels") or {}).get(str(g.id)) or {}

    txs: List[dict] = []
    pending: List[dict] = []
    summary = {"total_count": 0, "total_amount": 0, "today_count": 0, "today_amount": 0, "pending_count": 0}
    try:
        with h["get_db"]() as conn:
            txs = get_recent_bank_txs(conn, 40)
            summary = get_sepay_summary(conn)
            rows = conn.execute(
                "SELECT * FROM pending_payments WHERE guild_id = ? ORDER BY id DESC LIMIT 25",
                (g.id,),
            ).fetchall()
            pending = [dict(r) for r in rows]
    except Exception as e:
        print(f"⚠️ [Dashboard SePay] Lỗi đọc DB: {e}")

    return web.json_response({
        "ok": True,
        "webhook_url": f"{base}/webhook/sepay",
        "alt_webhook_urls": [f"{base}/webhook/bank", f"{base}/webhook"],
        "bank": {
            "bank_code": settings.get("bank_code", "MB"),
            "account_no": settings.get("account_no", ""),
            "account_name": settings.get("account_name", ""),
        },
        "config": {
            "enabled": bool(scfg.get("enabled", True)),
            "only_transfer_in": bool(scfg.get("only_transfer_in", True)),
            "check_exact_amount": bool(scfg.get("check_exact_amount", True)),
            "auto_vip_credit": bool(scfg.get("auto_vip_credit", True)),
            "fallback_channel_id": str(g_ch.get("fallback_channel_id") or "0"),
            "all_log_channel_id": str(g_ch.get("all_log_channel_id") or "0"),
        },
        "secret": {
            "configured": bool(sec),
            "masked": (mask_secret(sec) or "****") if sec else "",
            "source": sec_src,
            "header_example": f"Apikey {mask_secret(sec) or '****'}" if sec else "",
        },
        "summary": summary,
        "transactions": txs,
        "pending": pending,
    })


async def h_sepay_save(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    bank = body.get("bank") or {}
    if isinstance(bank, dict) and any(k in bank for k in ("bank_code", "account_no", "account_name")):
        b_code = str(bank.get("bank_code") or "MB").strip().upper()[:20]
        a_no = re.sub(r"\s+", "", str(bank.get("account_no") or "").strip())[:40]
        a_name = str(bank.get("account_name") or "").strip().upper()[:80]
        h["get_guild_settings"](g.id)
        with h["get_db"]() as conn:
            conn.execute(
                "UPDATE store_settings SET bank_code = ?, account_no = ?, account_name = ? WHERE guild_id = ?",
                (b_code, a_no, a_name, g.id),
            )
            conn.commit()

    cfg_in = body.get("config") or {}
    if isinstance(cfg_in, dict):
        cur = load_sepay_config()
        gmap = cur.get("guild_channels") or {}
        fb = str(cfg_in.get("fallback_channel_id") or "0")
        al = str(cfg_in.get("all_log_channel_id") or "0")
        gmap[str(g.id)] = {
            "fallback_channel_id": fb if fb.isdigit() else "0",
            "all_log_channel_id": al if al.isdigit() else "0",
        }
        save_sepay_config({
            "enabled": cfg_in.get("enabled", cur.get("enabled", True)),
            "only_transfer_in": cfg_in.get("only_transfer_in", cur.get("only_transfer_in", True)),
            "check_exact_amount": cfg_in.get("check_exact_amount", cur.get("check_exact_amount", True)),
            "auto_vip_credit": cfg_in.get("auto_vip_credit", cur.get("auto_vip_credit", True)),
            "guild_channels": gmap,
        })

    return web.json_response({"ok": True})


async def h_sepay_secret(request: web.Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    cur_sec, _ = get_sepay_webhook_secret()
    rotated = False
    if body.get("rotate"):
        sec = rotate_sepay_webhook_secret()
        rotated = True
    elif body.get("clear"):
        sec = set_sepay_webhook_secret("")
    else:
        raw_in = str(body.get("secret") or "").strip()
        cur_masked = (mask_secret(cur_sec) or "****") if cur_sec else ""
        # Ignore masked placeholders (e.g. **** or existing masked value) so we never clobber the live secret
        if not raw_in or raw_in == cur_masked or set(raw_in) == {"*"} or "****" in raw_in:
            sec = cur_sec
        else:
            sec = set_sepay_webhook_secret(raw_in)
    masked = (mask_secret(sec) or "****") if sec else ""
    payload: Dict[str, Any] = {
        "ok": True,
        "configured": bool(sec),
        "masked": masked,
        "header_example": f"Apikey {masked}" if sec else "",
    }
    if rotated:
        payload["new_secret"] = sec
    return web.json_response(payload)


async def h_sepay_test(request: web.Request):
    bot = _bot(request)
    h = _helpers(bot)
    fn = h.get("process_sepay_webhook_data")
    if not fn:
        return _err("SePay processor chưa sẵn sàng")
    try:
        body = await request.json()
        amt = int(body.get("amount") or 50000)
        content = str(body.get("content") or "TICKET1234 TEST").strip()
    except Exception:
        return _err("Dữ liệu test không hợp lệ")
    if amt <= 0:
        return _err("Số tiền phải > 0")
    payload = {
        "gateway": str(body.get("gateway") or "MBBank"),
        "transferType": "in",
        "transferAmount": amt,
        "content": content,
        "description": content,
        "referenceCode": f"TEST{int(time.time())}",
        "_test": True,
    }
    res = await fn(payload)
    return web.json_response({"ok": True, "result": res})


async def h_pending_status(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    pid = request.match_info["pid"]
    if not pid.isdigit():
        return _err("ID không hợp lệ")
    try:
        body = await request.json()
        st = str(body.get("status") or "").strip().lower()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if st not in ("paid", "cancelled", "expired", "pending"):
        return _err("Trạng thái không hợp lệ")
    with h["get_db"]() as conn:
        conn.execute(
            "UPDATE pending_payments SET status = ? WHERE id = ? AND guild_id = ?",
            (st, int(pid), g.id),
        )
        conn.commit()
    return web.json_response({"ok": True})


# ---------- DONATE ACCUMULATION API ----------
def _donate_mod():
    from cogs import server_fund
    return server_fund


async def h_donate_get(request: web.Request):
    g = _guild(request)
    sf = _donate_mod()
    settings = sf.get_fund_settings(g.id)
    ui_cfg = sf.load_donate_ui_config()
    stats = sf.get_fund_stats(g.id, top_limit=25, recent_limit=30)

    # Chuyển toàn bộ Snowflake ID sang string để tránh mất chính xác trong JS
    safe_settings = dict(settings)
    for k in ("guild_id", "channel_id", "board_channel_id", "board_message_id", "donate_role_id"):
        safe_settings[k] = str(safe_settings.get(k) or 0)

    top_donors = []
    for d in stats.get("top_donors", []):
        item = dict(d)
        item["user_id"] = str(item.get("user_id") or 0)
        top_donors.append(item)
    recent_donations = []
    for r in stats.get("recent_donations", []):
        item = dict(r)
        item["user_id"] = str(item.get("user_id") or 0)
        recent_donations.append(item)
    stats["top_donors"] = top_donors
    stats["recent_donations"] = recent_donations

    role_tiers = []
    for t in sf.get_donate_role_tiers(g.id):
        it = dict(t)
        it["guild_id"] = str(it.get("guild_id") or 0)
        it["role_id"] = str(it.get("role_id") or 0)
        role_tiers.append(it)

    active_roles = []
    for ar in sf.get_active_donate_roles(g.id):
        it = dict(ar)
        uid_int = int(it.get("user_id") or 0)
        rid_int = int(it.get("role_id") or 0)
        mem = g.get_member(uid_int) if uid_int else None
        rol = g.get_role(rid_int) if rid_int else None
        it["guild_id"] = str(it.get("guild_id") or 0)
        it["user_id"] = str(uid_int)
        it["role_id"] = str(rid_int)
        it["user_name"] = mem.display_name if mem else f"ID {uid_int}"
        it["role_name"] = rol.name if rol else f"Role {rid_int}"
        active_roles.append(it)

    return web.json_response({
        "ok": True,
        "settings": safe_settings,
        "ui": ui_cfg,
        "stats": stats,
        "role_tiers": role_tiers,
        "active_roles": active_roles,
    })


async def h_donate_save(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    sf = _donate_mod()
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    st_in = body.get("settings") or {}
    if isinstance(st_in, dict) and st_in:
        upd: Dict[str, Any] = {}
        for id_key in ("channel_id", "board_channel_id", "donate_role_id"):
            if id_key in st_in:
                raw_id = str(st_in.get(id_key) or "0").strip()
                upd[id_key] = int(raw_id) if raw_id.isdigit() else 0
        for num_key in ("goal_amount", "min_role_amount"):
            if num_key in st_in:
                try:
                    upd[num_key] = max(0, int(st_in.get(num_key) or 0))
                except Exception:
                    upd[num_key] = 0
        if "role_duration_days" in st_in:
            try:
                upd["role_duration_days"] = max(0, min(3650, int(st_in.get("role_duration_days") if st_in.get("role_duration_days") is not None else 30)))
            except Exception:
                upd["role_duration_days"] = 30
        if "role_stack_mode" in st_in:
            sm = str(st_in.get("role_stack_mode") or "extend").strip().lower()
            upd["role_stack_mode"] = sm if sm in ("extend", "reset") else "extend"
        if "qr_minutes" in st_in:
            try:
                upd["qr_minutes"] = max(1, min(60, int(st_in.get("qr_minutes") or 10)))
            except Exception:
                upd["qr_minutes"] = 10
        if "memo_prefix" in st_in:
            pref = re.sub(r"[^A-Z0-9]", "", str(st_in.get("memo_prefix") or "DONATE").upper())[:10] or "DONATE"
            upd["memo_prefix"] = pref
        if "fund_name" in st_in:
            upd["fund_name"] = _clip(st_in.get("fund_name"), 60) or "Donate"
        if "bank_code" in st_in and str(st_in.get("bank_code") or "").strip():
            upd["bank_code"] = str(st_in.get("bank_code")).strip().upper()[:20]
        if "account_no" in st_in and str(st_in.get("account_no") or "").strip():
            upd["account_no"] = re.sub(r"\s+", "", str(st_in.get("account_no")).strip())[:40]
        if "account_name" in st_in and str(st_in.get("account_name") or "").strip():
            upd["account_name"] = str(st_in.get("account_name")).strip().upper()[:80]
        if upd:
            sf.update_fund_settings(g.id, **upd)

    if isinstance(body.get("role_tiers"), list):
        sf.save_donate_role_tiers(g.id, body["role_tiers"])

    ui_in = body.get("ui") or {}
    if isinstance(ui_in, dict) and ui_in:
        ui_clean = dict(ui_in)
        for ek in ("title_emoji", "btn_emoji", "menu_top_emoji", "menu_history_emoji", "menu_me_emoji", "log_emoji"):
            if ek in ui_clean and ui_clean[ek]:
                ui_clean[ek] = _normalize_emoji_str(ui_clean[ek], g)
        sf.save_donate_ui_config(ui_clean)

    board_updated = False
    fund_cog = bot.get_cog("ServerFund")
    if fund_cog:
        try:
            board_updated = await fund_cog.update_live_board(g.id)
        except Exception:
            board_updated = False

    return web.json_response({"ok": True, "board_updated": board_updated})


async def h_donate_role_grant(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    fund_cog = bot.get_cog("ServerFund")
    if not fund_cog:
        return _err("Module Donate (ServerFund) chưa bật")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    uid_raw = re.sub(r"\D+", "", str(body.get("user_id") or ""))
    rid_raw = re.sub(r"\D+", "", str(body.get("role_id") or ""))
    if not uid_raw or not rid_raw:
        return _err("Thiếu User ID hoặc Role")
    try:
        dur = max(0, min(3650, int(body.get("duration_days") if body.get("duration_days") is not None else 30)))
    except Exception:
        dur = 30
    sm = str(body.get("stack_mode") or "extend").strip().lower()
    if sm not in ("extend", "reset"):
        sm = "extend"
    mem = g.get_member(int(uid_raw))
    if not mem:
        try:
            mem = await g.fetch_member(int(uid_raw))
        except Exception:
            return _err("Không tìm thấy thành viên trong server")
    res = await fund_cog.grant_timed_donate_role(
        g, mem, int(rid_raw), duration_days=dur, stack_mode=sm, source_note="Cấp/gia hạn từ Web Dashboard"
    )
    if not res:
        return _err("Không thể cấp Role này (kiểm tra thứ bậc Role Bot)")
    return web.json_response({"ok": True, "expires_at": res.get("expires_at", 0), "duration_days": dur})


async def h_donate_role_revoke(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    fund_cog = bot.get_cog("ServerFund")
    if not fund_cog:
        return _err("Module Donate (ServerFund) chưa bật")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    uid_raw = re.sub(r"\D+", "", str(body.get("user_id") or ""))
    rid_raw = re.sub(r"\D+", "", str(body.get("role_id") or ""))
    if not uid_raw or not rid_raw:
        return _err("Thiếu User ID hoặc Role")
    await fund_cog.revoke_timed_donate_role(g, int(uid_raw), int(rid_raw), reason="Thu hồi thủ công trên Web Dashboard")
    return web.json_response({"ok": True})


async def h_donate_send_panel(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    sf = _donate_mod()
    fund_cog = bot.get_cog("ServerFund")
    if not fund_cog:
        return _err("Module Donate (ServerFund) chưa bật")
    try:
        body = await request.json()
    except Exception:
        body = {}

    ch_raw = str(body.get("channel_id") or "").strip()
    if not ch_raw.isdigit() or int(ch_raw) == 0:
        st = sf.get_fund_settings(g.id)
        ch_id = int(st.get("board_channel_id") or 0)
    else:
        ch_id = int(ch_raw)
    if not ch_id:
        return _err("Hãy chọn kênh đặt Panel Donate trước")

    ch = g.get_channel(ch_id)
    if not ch:
        return _err("Không tìm thấy kênh đã chọn")

    try:
        msg = await fund_cog.send_or_update_panel(g, ch, force_new=bool(body.get("force_new", True)))
    except Exception as e:
        return _err(f"Không gửi được Panel: {e}")
    return web.json_response({"ok": True, "url": msg.jump_url, "message_id": str(msg.id)})


async def h_donate_manual(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    sf = _donate_mod()
    fund_cog = bot.get_cog("ServerFund")
    if not fund_cog:
        return _err("Module Donate (ServerFund) chưa bật")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    raw_amt = body.get("amount")
    try:
        amt = sf.parse_smart_amount(str(raw_amt)) if isinstance(raw_amt, str) else int(raw_amt or 0)
    except Exception:
        return _err("Số tiền không hợp lệ")
    if amt <= 0:
        return _err("Số tiền phải > 0")

    uid_raw = re.sub(r"\D+", "", str(body.get("user_id") or ""))
    uid = int(uid_raw) if uid_raw else 0
    donor_name = _clip(body.get("donor_name"), 60) or "Ẩn danh"
    note = _clip(body.get("note"), 140)

    res = await fund_cog.record_donation_and_notify(
        guild=g,
        user_id=uid,
        donor_name=donor_name,
        amount=amt,
        content=note or "Web Manual Donate",
        tx_code=f"WEB_{int(time.time())}",
        user_note=note,
    )
    return web.json_response({"ok": True, **res})


async def h_donate_delete(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    sf = _donate_mod()
    did = request.match_info.get("did", "")
    if not did.isdigit():
        return _err("ID giao dịch không hợp lệ")
    deleted = sf.delete_donation_record(g.id, int(did))
    fund_cog = bot.get_cog("ServerFund")
    if fund_cog:
        try:
            await fund_cog.update_live_board(g.id)
        except Exception:
            pass
    return web.json_response({"ok": True, "deleted": deleted})


# ---------- TOP SPENDING / VIP LEADERBOARD API ----------
def _parse_bulk_spending_lines(raw_text: str) -> List[dict]:
    entries: List[dict] = []
    for line in (raw_text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        # Dạng pipe: @name | 689000 | 23
        if "|" in s:
            parts = [p.strip() for p in s.split("|")]
            if len(parts) >= 2:
                name = parts[0]
                amt_digits = re.sub(r"[^\d]", "", parts[1])
                ord_digits = re.sub(r"[^\d]", "", parts[2]) if len(parts) >= 3 else "1"
                if amt_digits:
                    entries.append({"name": name, "amount": int(amt_digits), "orders": max(1, int(ord_digits or 1))})
                continue
        # Dạng copy từ Discord: #04 @qle • 💎 175.000 VNĐ (4 đơn)
        m = re.search(r"(.+?)[•·\-]\s*.*?(\d[\d.,]+)\s*(?:vnđ|vnd|đ)?(?:\s*\((\d+)\s*đơn\))?", s, re.IGNORECASE)
        if m:
            raw_name = re.sub(r"^(?:#\d+|🥇|🥈|🥉)\s*", "", m.group(1)).strip()
            amt = int(re.sub(r"[^\d]", "", m.group(2)) or 0)
            orders = int(m.group(3) or 1)
            if raw_name and amt > 0:
                entries.append({"name": raw_name, "amount": amt, "orders": max(1, orders)})
    return entries


async def h_spending_get(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    fn = h.get("get_guild_spending_leaderboard")
    lb = fn(g) if fn else []
    members = []
    for m in sorted((x for x in getattr(g, "members", []) if not getattr(x, "bot", False)), key=lambda x: x.display_name.lower())[:400]:
        members.append({"id": str(m.id), "display_name": m.display_name, "username": m.name})
    total_spent = sum(int(x.get("total_spent") or 0) for x in lb)
    total_orders = sum(int(x.get("orders") or 0) for x in lb)
    return web.json_response({
        "ok": True,
        "leaderboard": lb,
        "members": members,
        "summary": {"total_members": len(lb), "total_spent": total_spent, "total_orders": total_orders},
    })


async def h_spending_set(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    fn = h.get("set_user_spending_exact")
    if not fn:
        return _err("Chức năng Top Chi Tiêu chưa sẵn sàng")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    uid_raw = re.sub(r"\D+", "", str(body.get("user_id") or ""))
    if not uid_raw:
        return _err("Thiếu User ID thành viên")
    uid = int(uid_raw)
    try:
        amt = max(0, int(re.sub(r"[^\d]", "", str(body.get("amount") or "0")) or 0))
        orders = max(1, int(body.get("orders") or 1)) if amt > 0 else 0
    except Exception:
        return _err("Số tiền / số đơn không hợp lệ")
    final_amt, final_orders = fn(g.id, uid, amt, orders, staff_id=OWNER_ID)
    if body.get("upgrade_vip") and amt > 0:
        mem = g.get_member(uid)
        if mem:
            try:
                from bot import check_and_upgrade_vip_role
                await check_and_upgrade_vip_role(g, mem, notify_channel=None)
            except Exception:
                pass
    return web.json_response({"ok": True, "user_id": str(uid), "total_spent": final_amt, "orders": final_orders})


async def h_spending_bulk(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    fn = h.get("bulk_restore_spending")
    if not fn:
        return _err("Chức năng khôi phục hàng loạt chưa sẵn sàng")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    entries = body.get("entries")
    if not isinstance(entries, list):
        entries = _parse_bulk_spending_lines(str(body.get("raw_text") or ""))
    if not entries:
        return _err("Không có dòng dữ liệu hợp lệ (VD: @ten | 175000 | 4)")
    report = await fn(g, entries, staff_id=OWNER_ID, upgrade_vip=bool(body.get("upgrade_vip", False)))
    return web.json_response({"ok": True, **report})


async def h_spending_delete(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    fn = h.get("set_user_spending_exact")
    uid_raw = request.match_info.get("uid", "")
    if not uid_raw.isdigit() or not fn:
        return _err("User ID không hợp lệ")
    fn(g.id, int(uid_raw), 0, 0, staff_id=OWNER_ID)
    return web.json_response({"ok": True})


# ---------- PRODUCTS CRUD API (SQLITE UNLIMITED + JSON BACKUP MIRROR) ----------
_DASH_MIGRATED_DBS: set[str] = set()


def _ensure_migrations(db_path: str) -> None:
    if db_path in _DASH_MIGRATED_DBS:
        return
    try:
        run_migrations(db_path, BASE_DIR)
        _DASH_MIGRATED_DBS.add(db_path)
    except Exception as e:
        print(f"⚠️ [Dashboard] Lỗi chạy migration DB: {e}")


def _connect_db(db_path: str) -> sqlite3.Connection:
    _ensure_migrations(db_path)
    conn = sqlite3.connect(db_path, timeout=20.0)
    conn.row_factory = sqlite3.Row
    return conn


def _resolve_catalog_scope(db_path: str, gid_raw: Any) -> str:
    s = str(gid_raw or "").strip()
    if s.isdigit() and int(s) > 0:
        return resolve_scope_key(db_path, int(s), "catalog")
    return "global"


def _serialize_dash_product(row: Dict[str, Any]) -> Dict[str, Any]:
    price = max(0, int(row.get("price") or 0))
    price_display = str(row.get("price_display") or "").strip() or (fmt_vnd(price) if price > 0 else "Liên hệ")
    stock_status = str(row.get("stock_status") or "Còn hàng").strip() or "Còn hàng"
    warranty_display = str(row.get("warranty_display") or "").strip()
    warranty_days = max(0, int(row.get("warranty_days") or 0))
    renewal_cycle_days = max(0, int(row.get("renewal_cycle_days") or 0))
    slug = str(row.get("slug") or "").strip()
    return {
        "db_id": int(row.get("id") or 0),
        "id": slug,
        "slug": slug,
        "name": str(row.get("name") or "").strip(),
        "category": str(row.get("category") or "Khác").strip() or "Khác",
        "price": price,
        "price_display": price_display,
        "stock": stock_status,
        "stock_status": stock_status,
        "badge": str(row.get("badge") or "").strip(),
        "description": str(row.get("description") or "").strip(),
        "warranty": warranty_display,
        "warranty_display": warranty_display,
        "warranty_days": warranty_days,
        "renewal_cycle_days": renewal_cycle_days,
        "image_url": str(row.get("image_url") or "").strip(),
        "sort_order": int(row.get("sort_order") or 0),
    }


async def h_products_get(request: web.Request):
    bot = _bot(request)
    db_path = _db_path(bot)
    _ensure_migrations(db_path)
    gid_raw = request.query.get("gid", "")
    scope_key = _resolve_catalog_scope(db_path, gid_raw)
    rows = get_products_for_scope(db_path, scope_key, active_only=True)
    products = [_serialize_dash_product(r) for r in rows]
    return web.json_response({"ok": True, "scope_key": scope_key, "count": len(products), "products": products})


async def h_products_put(request: web.Request):
    bot = _bot(request)
    db_path = _db_path(bot)
    _ensure_migrations(db_path)
    try:
        body = await request.json()
        items = body.get("products")
        if not isinstance(items, list):
            return _err("Danh sách sản phẩm không hợp lệ")
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    gid_raw = request.query.get("gid", "") or body.get("guild_id") or body.get("gid") or ""
    scope_key = _resolve_catalog_scope(db_path, gid_raw)

    clean: List[dict] = []
    seen_slugs: set[str] = set()
    now = int(time.time())

    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        name = _clip(it.get("name"), 120)
        if not name:
            continue
        raw_slug = str(it.get("slug") or it.get("id") or f"sp_{idx + 1}").strip().lower()
        slug = re.sub(r"[^a-z0-9_-]", "", raw_slug)[:48] or f"sp_{idx + 1}"
        if slug in seen_slugs:
            slug = f"{slug}_{idx + 1}"
        seen_slugs.add(slug)
        try:
            price = max(0, int(it.get("price") or 0))
        except Exception:
            price = 0
        try:
            warranty_days = max(0, min(3650, int(it.get("warranty_days") or 0)))
        except Exception:
            warranty_days = 0
        try:
            renewal_cycle_days = max(0, min(3650, int(it.get("renewal_cycle_days") or 0)))
        except Exception:
            renewal_cycle_days = 0
        stock_status = _clip(it.get("stock_status") or it.get("stock") or "Còn hàng", 60) or "Còn hàng"
        warranty_display = _clip(it.get("warranty_display") or it.get("warranty") or "", 120)
        if not warranty_display and warranty_days > 0:
            warranty_display = f"1-1 · {warranty_days} ngày"
        price_display = _clip(it.get("price_display") or (fmt_vnd(price) if price > 0 else "Liên hệ"), 60)
        img_raw = _clip(it.get("image_url") or "", 500)
        if img_raw and not img_raw.startswith(("http://", "https://")):
            img_raw = ""

        clean.append({
            "slug": slug,
            "name": name,
            "category": _clip(it.get("category") or "Khác", 60) or "Khác",
            "price": price,
            "price_display": price_display,
            "stock_status": stock_status,
            "badge": _clip(it.get("badge") or "", 40),
            "description": str(it.get("description") or "").strip()[:1000],
            "warranty_days": warranty_days,
            "warranty_display": warranty_display,
            "renewal_cycle_days": renewal_cycle_days,
            "image_url": img_raw,
            "sort_order": idx,
        })

    try:
        with _connect_db(db_path) as conn:
            conn.execute("DELETE FROM products WHERE scope_key = ?", (scope_key,))
            for p in clean:
                conn.execute(
                    """
                    INSERT INTO products (
                        scope_key, slug, name, category, price, price_display,
                        stock_status, badge, description, warranty_days, warranty_display,
                        renewal_cycle_days, image_url, sort_order, is_active, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        scope_key,
                        p["slug"],
                        p["name"],
                        p["category"],
                        p["price"],
                        p["price_display"],
                        p["stock_status"],
                        p["badge"],
                        p["description"],
                        p["warranty_days"],
                        p["warranty_display"],
                        p["renewal_cycle_days"],
                        p["image_url"],
                        p["sort_order"],
                        now,
                    ),
                )
            conn.commit()
        sync_products_to_json_backup(db_path, scope_key, BASE_DIR)
    except Exception as e:
        return _err(f"Lỗi lưu danh mục sản phẩm: {e}", 500)

    saved_rows = get_products_for_scope(db_path, scope_key, active_only=True)
    out_products = [_serialize_dash_product(r) for r in saved_rows]
    return web.json_response({"ok": True, "scope_key": scope_key, "count": len(out_products), "products": out_products})


# ---------- WARRANTIES, RENEWALS & MULTI-BRANCH ADMIN REST APIs ----------
def _gen_code(prefix: str, conn: sqlite3.Connection, table: str, col: str) -> str:
    date_part = datetime.now(VN_TZ).strftime("%Y%m%d")
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(30):
        suffix = "".join(secrets.choice(alphabet) for _ in range(4))
        code = f"{prefix}-{date_part}-{suffix}"
        hit = conn.execute(f"SELECT 1 FROM {table} WHERE {col} = ?", (code,)).fetchone()
        if not hit:
            return code
    return f"{prefix}-{date_part}-{secrets.token_hex(3).upper()}"


def _fmt_ts_vi(ts: int) -> str:
    if not ts:
        return "-"
    try:
        return datetime.fromtimestamp(int(ts), VN_TZ).strftime("%d/%m/%Y %H:%M")
    except Exception:
        return "-"


def _member_label(g: discord.Guild, uid: int) -> str:
    if not uid:
        return "-"
    mem = g.get_member(int(uid))
    if mem:
        return f"{mem.display_name} (@{mem.name})"
    return f"ID {uid}"


def _parse_remind_csv(raw: Any) -> str:
    s = str(raw or "3,1,0").strip()
    nums: List[int] = []
    for part in s.split(","):
        p = part.strip()
        if not p:
            continue
        if not p.isdigit():
            raise ValueError("Mốc nhắc phải là danh sách số ngày cách nhau bằng dấu phẩy (VD: 3,1,0)")
        val = int(p)
        if 0 <= val <= 365 and val not in nums:
            nums.append(val)
    if not nums:
        nums = [3, 1, 0]
    nums.sort(reverse=True)
    return ",".join(str(x) for x in nums)


async def h_warranties_get(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "warranties")
    status_filter = str(request.query.get("status") or "all").strip().lower()
    q_filter = str(request.query.get("q") or "").strip().lower()
    now = int(time.time())

    with _connect_db(db_path) as conn:
        conn.execute(
            "UPDATE warranties SET status = 'expired', updated_at = ? WHERE scope_key = ? AND status = 'active' AND expires_at < ?",
            (now, scope_key, now),
        )
        conn.commit()

        rows = conn.execute(
            "SELECT * FROM warranties WHERE scope_key = ? ORDER BY updated_at DESC LIMIT 300",
            (scope_key,),
        ).fetchall()
        claim_rows = conn.execute(
            """
            SELECT wc.* FROM warranty_claims wc
            INNER JOIN warranties w ON w.warranty_code = wc.warranty_code
            WHERE w.scope_key = ?
            ORDER BY wc.created_at DESC
            """,
            (scope_key,),
        ).fetchall()

    claims_by_code: Dict[str, List[dict]] = {}
    for cr in claim_rows:
        cd = dict(cr)
        cd["guild_id"] = str(cd.get("guild_id") or 0)
        cd["user_id"] = str(cd.get("user_id") or 0)
        cd["staff_id"] = str(cd.get("staff_id") or 0)
        cd["ticket_channel_id"] = str(cd.get("ticket_channel_id") or 0)
        cd["created_str"] = _fmt_ts_vi(int(cd.get("created_at") or 0))
        cd["resolved_str"] = _fmt_ts_vi(int(cd.get("resolved_at") or 0)) if cd.get("resolved_at") else ""
        claims_by_code.setdefault(str(cd["warranty_code"]), []).append(cd)

    summary = {"total": 0, "active": 0, "processing": 0, "completed": 0, "expired": 0, "void": 0}
    items: List[dict] = []
    for r in rows:
        st = str(r["status"] or "active")
        summary["total"] += 1
        if st in summary:
            summary[st] += 1

        if status_filter not in ("", "all") and st != status_filter:
            continue
        uid = int(r["user_id"] or 0)
        uname = _member_label(g, uid)
        code = str(r["warranty_code"])
        prod = str(r["product_name"] or "")
        order_code = str(r["order_code"] or "")
        note = str(r["terms_note"] or "")
        if q_filter:
            hay = f"{code} {uid} {uname} {prod} {order_code} {note}".lower()
            if q_filter not in hay:
                continue
        exp = int(r["expires_at"] or 0)
        days_left = max(0, (exp - now + 86399) // 86400) if exp > now else 0
        c_list = claims_by_code.get(code, [])
        items.append({
            "warranty_code": code,
            "guild_id": str(r["guild_id"]),
            "scope_key": str(r["scope_key"]),
            "user_id": str(uid),
            "user_name": uname,
            "order_code": order_code,
            "product_name": prod,
            "purchased_at": int(r["purchased_at"] or 0),
            "purchased_str": _fmt_ts_vi(int(r["purchased_at"] or 0)),
            "duration_days": int(r["duration_days"] or 0),
            "expires_at": exp,
            "expires_str": _fmt_ts_vi(exp),
            "days_left": days_left,
            "terms_note": note,
            "status": st,
            "created_by": str(r["created_by"] or 0),
            "updated_at": int(r["updated_at"] or 0),
            "claims_count": len(c_list),
            "claims": c_list[:10],
        })

    return web.json_response({"ok": True, "scope_key": scope_key, "summary": summary, "warranties": items})


async def h_warranties_post(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "warranties")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    uid_raw = re.sub(r"\D+", "", str(body.get("user_id") or ""))
    if not uid_raw:
        return _err("Thiếu User ID khách hàng")
    uid = int(uid_raw)
    product_name = _clip(body.get("product_name"), 140)
    if not product_name:
        return _err("Thiếu tên sản phẩm")

    dur_sec = 0
    if body.get("duration") and str(body.get("duration")).strip():
        try:
            dur_sec, _ = parse_duration_extended(str(body["duration"]).strip(), prefer_months=True)
        except ValueError as ve:
            return _err(str(ve))
    else:
        try:
            d_days = max(1, min(3650, int(body.get("duration_days") or 30)))
        except Exception:
            return _err("Số ngày bảo hành không hợp lệ")
        dur_sec = d_days * 86400

    duration_days = max(1, (dur_sec + 86399) // 86400)
    now = int(time.time())
    expires_at = now + dur_sec
    order_code = _clip(body.get("order_code") or "", 64)
    terms_note = _clip(body.get("terms_note") or "", 400)

    with _connect_db(db_path) as conn:
        code = _gen_code("BH", conn, "warranties", "warranty_code")
        conn.execute(
            """
            INSERT INTO warranties (
                warranty_code, guild_id, scope_key, user_id, order_code, product_name,
                purchased_at, duration_days, expires_at, terms_note, status, created_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (code, g.id, scope_key, uid, order_code, product_name, now, duration_days, expires_at, terms_note, OWNER_ID, now),
        )
        conn.commit()

    return web.json_response({
        "ok": True,
        "warranty": {
            "warranty_code": code,
            "user_id": str(uid),
            "product_name": product_name,
            "duration_days": duration_days,
            "expires_at": expires_at,
            "expires_str": _fmt_ts_vi(expires_at),
            "status": "active",
        },
    })


async def h_warranties_put(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "warranties")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    code = str(request.match_info.get("code") or body.get("warranty_code") or "").strip().upper()
    if not code:
        return _err("Thiếu mã bảo hành")

    now = int(time.time())
    with _connect_db(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM warranties WHERE warranty_code = ? AND scope_key = ?",
            (code, scope_key),
        ).fetchone()
        if not row:
            return _err("Không tìm thấy phiếu bảo hành", 404)

        product_name = _clip(body.get("product_name"), 140) if "product_name" in body and str(body.get("product_name") or "").strip() else row["product_name"]
        order_code = _clip(body.get("order_code"), 64) if "order_code" in body else row["order_code"]
        terms_note = _clip(body.get("terms_note"), 400) if "terms_note" in body else row["terms_note"]
        status = str(body.get("status") or row["status"]).strip().lower()
        if status not in ("active", "processing", "completed", "expired", "void"):
            return _err("Trạng thái bảo hành không hợp lệ")

        duration_days = int(row["duration_days"] or 0)
        expires_at = int(row["expires_at"] or now)

        # Extend warranty duration if requested
        extend_sec = 0
        if body.get("extend_duration") and str(body.get("extend_duration")).strip():
            try:
                extend_sec, _ = parse_duration_extended(str(body["extend_duration"]).strip(), prefer_months=True)
            except ValueError as ve:
                return _err(str(ve))
        elif body.get("extend_days"):
            try:
                ed = int(body.get("extend_days") or 0)
                if ed > 0:
                    extend_sec = min(3650, ed) * 86400
            except Exception:
                return _err("Số ngày gia hạn không hợp lệ")

        if extend_sec > 0:
            base_ts = max(now, expires_at)
            expires_at = base_ts + extend_sec
            duration_days += max(1, (extend_sec + 86399) // 86400)
            if status == "expired":
                status = "active"

        # Resolve open claim if claim_action specified
        claim_action = str(body.get("claim_action") or "").strip().lower()
        if claim_action in ("complete", "reject"):
            res_text = _clip(body.get("staff_resolution") or ("Đã xử lý từ Dashboard" if claim_action == "complete" else "Từ chối từ Dashboard"), 300)
            c_status = "completed" if claim_action == "complete" else "rejected"
            conn.execute(
                """
                UPDATE warranty_claims
                SET status = ?, staff_id = ?, staff_resolution = ?, resolved_at = ?
                WHERE warranty_code = ? AND status = 'processing'
                """,
                (c_status, OWNER_ID, res_text, now, code),
            )
            status = "active" if expires_at > now else ("completed" if claim_action == "complete" else "expired")

        conn.execute(
            """
            UPDATE warranties
            SET product_name = ?, order_code = ?, terms_note = ?, status = ?,
                duration_days = ?, expires_at = ?, updated_at = ?
            WHERE warranty_code = ? AND scope_key = ?
            """,
            (product_name, order_code, terms_note, status, duration_days, expires_at, now, code, scope_key),
        )
        conn.commit()

    return web.json_response({
        "ok": True,
        "warranty_code": code,
        "status": status,
        "duration_days": duration_days,
        "expires_at": expires_at,
        "expires_str": _fmt_ts_vi(expires_at),
    })


async def h_warranties_delete(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "warranties")
    body: Dict[str, Any] = {}
    try:
        if request.can_read_body:
            body = await request.json()
    except Exception:
        body = {}

    code = str(request.match_info.get("code") or request.query.get("code") or body.get("warranty_code") or "").strip().upper()
    if not code:
        return _err("Thiếu mã bảo hành cần hủy")
    reason = _clip(body.get("reason") or request.query.get("reason") or "Đã hủy hiệu lực từ Dashboard", 200)
    now = int(time.time())

    with _connect_db(db_path) as conn:
        row = conn.execute(
            "SELECT terms_note FROM warranties WHERE warranty_code = ? AND scope_key = ?",
            (code, scope_key),
        ).fetchone()
        if not row:
            return _err("Không tìm thấy phiếu bảo hành", 404)
        old_note = str(row["terms_note"] or "").strip()
        new_note = f"{old_note} | Hủy: {reason}".strip(" |")[:400]
        conn.execute(
            "UPDATE warranties SET status = 'void', terms_note = ?, updated_at = ? WHERE warranty_code = ? AND scope_key = ?",
            (new_note, now, code, scope_key),
        )
        conn.execute(
            "UPDATE warranty_claims SET status = 'rejected', staff_resolution = ?, resolved_at = ? WHERE warranty_code = ? AND status = 'processing'",
            (f"Phiếu BH đã hủy: {reason}", now, code),
        )
        conn.commit()
    return web.json_response({"ok": True, "warranty_code": code, "status": "void"})


async def h_renewals_get(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "renewals")
    flt = str(request.query.get("filter") or "all").strip().lower()
    q_filter = str(request.query.get("q") or "").strip().lower()
    now = int(time.time())

    with _connect_db(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM renewal_subscriptions WHERE scope_key = ? ORDER BY expires_at ASC LIMIT 300",
            (scope_key,),
        ).fetchall()
        log_counts = {
            str(r["sub_code"]): int(r["cnt"] or 0)
            for r in conn.execute(
                """
                SELECT rl.sub_code, COUNT(*) AS cnt FROM renewal_logs rl
                INNER JOIN renewal_subscriptions rs ON rs.sub_code = rl.sub_code
                WHERE rs.scope_key = ?
                GROUP BY rl.sub_code
                """,
                (scope_key,),
            ).fetchall()
        }

    summary = {"total": 0, "active": 0, "expiring_3d": 0, "expiring_7d": 0, "expired": 0, "cancelled": 0}
    items: List[dict] = []

    for r in rows:
        st = str(r["status"] or "active")
        exp = int(r["expires_at"] or 0)
        rem = exp - now
        is_exp = st == "expired" or (st == "active" and rem < 0)
        is_3d = st == "active" and rem <= 3 * 86400 and rem >= -86400
        is_7d = st == "active" and rem <= 7 * 86400 and rem >= -86400

        summary["total"] += 1
        if st == "active":
            summary["active"] += 1
        if st == "cancelled":
            summary["cancelled"] += 1
        if is_exp:
            summary["expired"] += 1
        if is_3d:
            summary["expiring_3d"] += 1
        if is_7d:
            summary["expiring_7d"] += 1

        if flt == "3d" and not is_3d:
            continue
        if flt == "7d" and not is_7d:
            continue
        if flt == "expired" and not is_exp:
            continue

        uid = int(r["user_id"] or 0)
        uname = _member_label(g, uid)
        code = str(r["sub_code"])
        pkg = str(r["package_name"] or "")
        note = str(r["note"] or "")
        if q_filter:
            hay = f"{code} {uid} {uname} {pkg} {note}".lower()
            if q_filter not in hay:
                continue

        try:
            sent_ms = json.loads(r["sent_milestones_json"] or "[]")
            if not isinstance(sent_ms, list):
                sent_ms = []
        except Exception:
            sent_ms = []

        days_left = (rem + 86399) // 86400 if rem >= 0 else -((-rem) // 86400)
        items.append({
            "sub_code": code,
            "guild_id": str(r["guild_id"]),
            "scope_key": str(r["scope_key"]),
            "user_id": str(uid),
            "user_name": uname,
            "package_name": pkg,
            "price": int(r["price"] or 0),
            "cycle_days": int(r["cycle_days"] or 30),
            "start_at": int(r["start_at"] or 0),
            "start_str": _fmt_ts_vi(int(r["start_at"] or 0)),
            "expires_at": exp,
            "expires_str": _fmt_ts_vi(exp),
            "days_left": days_left,
            "remind_days_csv": str(r["remind_days_csv"] or "3,1,0"),
            "sent_milestones": sent_ms,
            "status": st,
            "is_overdue": is_exp,
            "fallback_channel_id": str(r["fallback_channel_id"] or 0),
            "note": note,
            "logs_count": log_counts.get(code, 0),
        })

    return web.json_response({"ok": True, "scope_key": scope_key, "summary": summary, "renewals": items})


async def h_renewals_post(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "renewals")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    uid_raw = re.sub(r"\D+", "", str(body.get("user_id") or ""))
    if not uid_raw:
        return _err("Thiếu User ID khách hàng")
    uid = int(uid_raw)
    package_name = _clip(body.get("package_name"), 140)
    if not package_name:
        return _err("Thiếu tên gói dịch vụ")

    try:
        price = max(0, int(re.sub(r"[^\d]", "", str(body.get("price") or "0")) or 0))
    except Exception:
        price = 0

    dur_sec = 0
    if body.get("duration") and str(body.get("duration")).strip():
        try:
            dur_sec, _ = parse_duration_extended(str(body["duration"]).strip(), prefer_months=True)
        except ValueError as ve:
            return _err(str(ve))
        cycle_days = max(1, (dur_sec + 86399) // 86400)
    else:
        try:
            cycle_days = max(1, min(3650, int(body.get("cycle_days") or 30)))
        except Exception:
            return _err("Chu kỳ gia hạn không hợp lệ")
        dur_sec = cycle_days * 86400

    try:
        remind_csv = _parse_remind_csv(body.get("remind_days_csv"))
    except ValueError as ve:
        return _err(str(ve))

    fb_raw = str(body.get("fallback_channel_id") or "0").strip()
    fb_ch_id = int(fb_raw) if fb_raw.isdigit() else 0
    note = _clip(body.get("note") or "", 400)
    now = int(time.time())
    expires_at = now + dur_sec

    with _connect_db(db_path) as conn:
        code = _gen_code("GH", conn, "renewal_subscriptions", "sub_code")
        conn.execute(
            """
            INSERT INTO renewal_subscriptions (
                sub_code, guild_id, scope_key, user_id, package_name, price, cycle_days,
                start_at, expires_at, remind_days_csv, sent_milestones_json, status,
                fallback_channel_id, note, created_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'active', ?, ?, ?, ?)
            """,
            (code, g.id, scope_key, uid, package_name, price, cycle_days, now, expires_at, remind_csv, fb_ch_id, note, OWNER_ID, now),
        )
        conn.commit()

    return web.json_response({
        "ok": True,
        "renewal": {
            "sub_code": code,
            "user_id": str(uid),
            "package_name": package_name,
            "price": price,
            "cycle_days": cycle_days,
            "expires_at": expires_at,
            "expires_str": _fmt_ts_vi(expires_at),
            "remind_days_csv": remind_csv,
            "status": "active",
        },
    })


async def h_renewals_put(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "renewals")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    code = str(request.match_info.get("code") or body.get("sub_code") or "").strip().upper()
    if not code:
        return _err("Thiếu mã gói gia hạn")

    now = int(time.time())
    with _connect_db(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM renewal_subscriptions WHERE sub_code = ? AND scope_key = ?",
            (code, scope_key),
        ).fetchone()
        if not row:
            return _err("Không tìm thấy gói đăng ký", 404)

        package_name = _clip(body.get("package_name"), 140) if ("package_name" in body and str(body.get("package_name") or "").strip()) else row["package_name"]
        price = max(0, int(body.get("price"))) if ("price" in body and str(body.get("price")).strip() != "") else int(row["price"] or 0)
        cycle_days = max(1, min(3650, int(body.get("cycle_days")))) if ("cycle_days" in body and str(body.get("cycle_days")).strip() != "") else int(row["cycle_days"] or 30)
        remind_csv = row["remind_days_csv"]
        if "remind_days_csv" in body:
            try:
                remind_csv = _parse_remind_csv(body.get("remind_days_csv"))
            except ValueError as ve:
                return _err(str(ve))
        fb_ch_id = int(row["fallback_channel_id"] or 0)
        if "fallback_channel_id" in body:
            fb_raw = str(body.get("fallback_channel_id") or "0").strip()
            fb_ch_id = int(fb_raw) if fb_raw.isdigit() else 0
        note = _clip(body.get("note"), 400) if "note" in body else row["note"]
        status = str(body.get("status") or row["status"]).strip().lower()
        if status not in ("active", "expired", "cancelled"):
            return _err("Trạng thái không hợp lệ")

        expires_at = int(row["expires_at"] or now)
        sent_json = str(row["sent_milestones_json"] or "[]")

        # Quick-renew: extend expiry and RESET sent_milestones_json = '[]'
        action = str(body.get("action") or "").strip().lower()
        if action == "renew" or body.get("renew_days") or body.get("renew_duration"):
            add_sec = 0
            if body.get("renew_duration") and str(body.get("renew_duration")).strip():
                try:
                    add_sec, _ = parse_duration_extended(str(body["renew_duration"]).strip(), prefer_months=True)
                except ValueError as ve:
                    return _err(str(ve))
            else:
                r_days = int(body.get("renew_days") or cycle_days)
                add_sec = max(1, min(3650, r_days)) * 86400
            expires_at = max(now, expires_at) + add_sec
            status = "active"
            sent_json = "[]"

        conn.execute(
            """
            UPDATE renewal_subscriptions
            SET package_name = ?, price = ?, cycle_days = ?, expires_at = ?,
                remind_days_csv = ?, sent_milestones_json = ?, status = ?,
                fallback_channel_id = ?, note = ?, updated_at = ?
            WHERE sub_code = ? AND scope_key = ?
            """,
            (package_name, price, cycle_days, expires_at, remind_csv, sent_json, status, fb_ch_id, note, now, code, scope_key),
        )
        conn.commit()

    return web.json_response({
        "ok": True,
        "sub_code": code,
        "status": status,
        "expires_at": expires_at,
        "expires_str": _fmt_ts_vi(expires_at),
        "sent_milestones": json.loads(sent_json),
    })


async def h_renewals_delete(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    scope_key = resolve_scope_key(db_path, g.id, "renewals")
    body: Dict[str, Any] = {}
    try:
        if request.can_read_body:
            body = await request.json()
    except Exception:
        body = {}

    code = str(request.match_info.get("code") or request.query.get("code") or body.get("sub_code") or "").strip().upper()
    if not code:
        return _err("Thiếu mã gói gia hạn cần hủy")
    now = int(time.time())

    with _connect_db(db_path) as conn:
        cur = conn.execute(
            "UPDATE renewal_subscriptions SET status = 'cancelled', updated_at = ? WHERE sub_code = ? AND scope_key = ?",
            (now, code, scope_key),
        )
        if cur.rowcount == 0:
            return _err("Không tìm thấy gói đăng ký", 404)
        conn.commit()
    return web.json_response({"ok": True, "sub_code": code, "status": "cancelled"})


async def h_branch_get(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    _ensure_migrations(db_path)

    info = get_branch_info(db_path, g.id)
    safe_branch = dict(info)
    for k in ("guild_id", "support_channel_id", "warranty_log_channel_id", "renewal_channel_id"):
        safe_branch[k] = str(safe_branch.get(k) or 0)

    groups: List[dict] = []
    linked_guilds: List[dict] = []
    with _connect_db(db_path) as conn:
        for gr in conn.execute("SELECT * FROM branch_groups ORDER BY created_at DESC").fetchall():
            groups.append(dict(gr))
        if info.get("group_id"):
            for lr in conn.execute(
                "SELECT guild_id, branch_slug, branch_name, discord_invite_url, order_channel_url FROM branch_links WHERE group_id = ?",
                (info["group_id"],),
            ).fetchall():
                lg_id = int(lr["guild_id"])
                lg_obj = bot.get_guild(lg_id)
                linked_guilds.append({
                    "guild_id": str(lg_id),
                    "guild_name": lg_obj.name if lg_obj else f"Server {lg_id}",
                    "branch_slug": str(lr["branch_slug"] or ""),
                    "branch_name": str(lr["branch_name"] or ""),
                    "discord_invite_url": str(lr["discord_invite_url"] or ""),
                    "order_channel_url": str(lr["order_channel_url"] or ""),
                })

    base = await get_base_url(bot)
    slug = str(info.get("branch_slug") or f"server-{g.id}")
    web_menu_url = f"{base}/menu/{slug}" if slug and not slug.startswith("server-") else f"{base}/"

    return web.json_response({
        "ok": True,
        "branch": safe_branch,
        "groups": groups,
        "linked_guilds": linked_guilds,
        "public_branches": list_public_branches(db_path, bot),
        "web_menu_url": web_menu_url,
        "web_menu_root": f"{base}/",
    })


async def h_branch_put(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    db_path = _db_path(bot)
    _ensure_migrations(db_path)
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")

    if str(body.get("action") or "").strip().lower() == "unlink":
        unlink_guild(db_path, g.id)
        return await h_branch_get(request)

    invite_url = _clip(body.get("discord_invite_url") or "", 300)
    order_url = _clip(body.get("order_channel_url") or "", 300)
    if invite_url and not invite_url.startswith(("http://", "https://")):
        return _err("Discord Invite URL phải bắt đầu bằng https:// hoặc http://")
    if order_url and not order_url.startswith(("http://", "https://")):
        return _err("Order Channel URL phải bắt đầu bằng https:// hoặc http://")

    raw_slug = str(body.get("branch_slug") or f"server-{g.id}").strip().lower()
    branch_slug = re.sub(r"[^a-z0-9_-]+", "-", raw_slug).strip("-")[:48] or f"server-{g.id}"
    branch_name = _clip(body.get("branch_name") or g.name, 100) or g.name
    group_id = re.sub(r"[^a-z0-9_-]+", "-", str(body.get("group_id") or "").strip().lower()).strip("-")[:48]
    group_name = _clip(body.get("group_name") or group_id.upper(), 100)

    try:
        if group_id:
            sync_flags = {
                "sync_catalog": bool(body.get("sync_catalog", True)),
                "sync_vip_spending": bool(body.get("sync_vip_spending", True)),
                "sync_warranties": bool(body.get("sync_warranties", True)),
                "sync_renewals": bool(body.get("sync_renewals", True)),
                "sync_vouchers": bool(body.get("sync_vouchers", True)),
                "sync_legit_counter": bool(body.get("sync_legit_counter", False)),
            }
            upsert_branch_group(db_path, group_id, group_name or group_id, sync_flags)
            link_guild_to_branch(
                db_path,
                g.id,
                group_id,
                branch_slug,
                branch_name,
                discord_invite_url=invite_url,
                order_channel_url=order_url,
            )
        else:
            unlink_guild(db_path, g.id)

        ch_updates: Dict[str, Any] = {
            "branch_slug": branch_slug,
            "branch_name": branch_name,
            "discord_invite_url": invite_url,
            "order_channel_url": order_url,
        }
        for ch_key in ("support_channel_id", "warranty_log_channel_id", "renewal_channel_id"):
            if ch_key in body:
                v_str = str(body.get(ch_key) or "0").strip()
                ch_updates[ch_key] = int(v_str) if v_str.isdigit() else 0
        update_branch_settings(db_path, g.id, **ch_updates)
    except sqlite3.IntegrityError:
        return _err(f"Slug '{branch_slug}' đã được sử dụng bởi cơ sở khác, hãy chọn slug khác!")
    except Exception as e:
        return _err(f"Lỗi lưu cấu hình cơ sở: {e}", 500)

    return await h_branch_get(request)


async def h_dm_link_now(request: web.Request):
    bot = _bot(request)
    ok, msg = await announce_dashboard_link(bot, force_dm=True)
    if not ok:
        return _err(msg)
    return web.json_response({"ok": True, "message": msg})


# ---------- LOWKEY PRESET API ----------
async def h_lowkey_apply(request: web.Request):
    updated = apply_lowkey_preset()
    return web.json_response({"ok": True, "updated": updated})


# ---------- HOST & BACKUP API ----------
async def h_backup_status(request: web.Request):
    bot = _bot(request)
    return web.json_response({
        "ok": True,
        "storage": get_host_storage_info(_db_path(bot)),
        "config": load_backup_config(),
    })


async def h_backup_config_put(request: web.Request):
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    saved = save_backup_config(body)
    return web.json_response({"ok": True, "config": saved})


async def h_backup_discord_now(request: web.Request):
    bot = _bot(request)
    h = _helpers(bot)
    fn = h.get("run_discord_backup")
    if not fn:
        return _err("Module backup chưa sẵn sàng")
    ok, info = await fn(target_channel=None, reason="dashboard")
    if not ok:
        return _err(info)
    return web.json_response({"ok": True, "message": info})


async def h_backup_export(request: web.Request):
    bot = _bot(request)
    zip_bytes, filename, _ = build_backup_zip_bytes(_db_path(bot))
    return web.Response(
        body=zip_bytes,
        content_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def h_backup_restore(request: web.Request):
    bot = _bot(request)
    h = _helpers(bot)
    reader = await request.multipart()
    field = await reader.next()
    if field is None:
        return _err("Chưa chọn file backup (.zip hoặc .db)")
    fname = field.filename or "backup.zip"
    raw = await field.read(decode=False)
    if len(raw) > 25 * 1024 * 1024:
        return _err("File quá lớn (tối đa 25MB)")
    ok, msg, restored = restore_backup_bytes(fname, raw, _db_path(bot))
    if not ok:
        return _err(msg)
    init_fn = h.get("init_db")
    if init_fn:
        init_fn()
    return web.json_response({"ok": True, "message": msg, "restored": restored})


# ---------- EXISTING HANDLERS (100% COMPATIBLE) ----------
async def h_guild_alts(request: web.Request):
    g = _guild(request)
    try:
        from cogs.anti_alt import get_duplicate_ips_summary, get_alt_settings
        summary = get_duplicate_ips_summary(g.id)
        settings = get_alt_settings(g.id)
        total_alts = sum(s["count"] for s in summary)
    except Exception:
        summary, settings, total_alts = [], {}, 0
    return web.json_response({"ok": True, "duplicate_ips": summary, "settings": settings, "total_alts": total_alts})


async def h_guild_alt_settings(request: web.Request):
    g = _guild(request)
    try:
        body = await request.json()
        from cogs.anti_alt import save_alt_settings
        saved = save_alt_settings(g.id, body)
    except Exception as e:
        return _err(f"Lỗi: {e}")
    return web.json_response({"ok": True, "settings": saved})


async def h_verify_gate(request: web.Request):
    bot = request.app.get("bot")
    if not bot:
        return web.Response(text="Bot chưa sẵn sàng.", status=503)
    uid_str = request.query.get("uid", "")
    gid_str = request.query.get("gid", "")
    token = request.query.get("token", "")
    if not (uid_str.isdigit() and gid_str.isdigit() and token):
        return web.Response(text="Yêu cầu không hợp lệ.", status=400)
    try:
        from cogs.anti_alt import verify_token_valid, record_user_verification
        if not verify_token_valid(int(gid_str), int(uid_str), token):
            return web.Response(text="Token hết hạn.", status=403)
        client_ip = _client_ip(request)
        ua = request.headers.get("User-Agent", "")
        is_alt, _, _ = await record_user_verification(bot, int(gid_str), int(uid_str), client_ip, ua)
        html_out = (VERIFY_ALT_HTML if is_alt else VERIFY_SUCCESS_HTML).format(ip=client_ip)
        return web.Response(text=html_out, content_type="text/html")
    except Exception:
        return web.Response(text="Lỗi hệ thống.", status=500)


def _ensure_column(conn, table: str, column: str, ddl: str):
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


async def h_set_settings(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    allowed = ("legit_channel_id", "ticket_log_channel_id", "order_channel_id")
    updates: Dict[str, int] = {}
    for key in allowed:
        if key not in body:
            continue
        val = str(body.get(key) or "0")
        if not val.isdigit():
            return _err(f"ID không hợp lệ: {key}")
        if val != "0" and g.get_channel(int(val)) is None:
            return _err("Kênh không thuộc server này")
        updates[key] = int(val)
    try:
        h["get_guild_settings"](g.id)
        with h["get_db"]() as conn:
            for key, val in updates.items():
                _ensure_column(conn, "store_settings", key, "INTEGER DEFAULT 0")
                conn.execute(f"UPDATE store_settings SET {key} = ? WHERE guild_id = ?", (val, g.id))
            conn.commit()
        if "ticket_log_channel_id" in updates:
            from cogs.security_ticket_secret import load_system_config, save_system_config, sync_ticket_log_to_sqlite
            cfg = load_system_config()
            if updates["ticket_log_channel_id"]:
                cfg["tickets"]["log_channels"][str(g.id)] = updates["ticket_log_channel_id"]
            else:
                cfg["tickets"]["log_channels"].pop(str(g.id), None)
            save_system_config(cfg)
            sync_ticket_log_to_sqlite(g.id, updates["ticket_log_channel_id"])
    except Exception as e:
        return _err(f"Lỗi lưu: {e}", 500)
    return web.json_response({"ok": True, "settings": _read_channel_settings(bot, g)})


async def h_test_channel(request: web.Request):
    g = _guild(request)
    try:
        body = await request.json()
        cid = int(body.get("channel_id"))
    except Exception:
        return _err("Chưa chọn kênh")
    label = str(body.get("label") or "Kênh")[:60]
    ch = await resolve_channel(g, cid)
    if not ch:
        return _err("Không tìm thấy kênh")
    try:
        await ch.send(embed=discord.Embed(description=f"Test OK · `{label}`", color=0x23A559))
    except discord.Forbidden:
        return _err("Bot thiếu quyền gửi tin trong kênh này")
    except Exception as e:
        return _err(f"Lỗi: {e}")
    return web.json_response({"ok": True})


async def h_menus(request: web.Request):
    return web.json_response({"ok": True, "menus": load_menus()})


async def h_menu_put(request: web.Request):
    name = request.match_info["name"].lower()
    if not NAME_RE.match(name):
        return _err("Tên menu chỉ gồm a-z, 0-9, '-', '_' (tối đa 32 ký tự)")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    menus = load_menus()
    menus[name] = sanitize_menu(name, body, menus.get(name))
    save_menus(menus)
    _bot(request).add_view(build_runtime_menu_view(name, menus[name], None))
    return web.json_response({"ok": True, "menu": menus[name]})


async def h_menu_delete(request: web.Request):
    name = request.match_info["name"].lower()
    menus = load_menus()
    if name not in menus:
        return _err("Menu không tồn tại", 404)
    del menus[name]
    save_menus(menus)
    return web.json_response({"ok": True})


async def h_menu_send(request: web.Request):
    name = request.match_info["name"].lower()
    try:
        body = await request.json()
        gid, cid = int(body["guild_id"]), int(body["channel_id"])
    except Exception:
        return _err("Chọn server và kênh")
    mode = "update" if body.get("mode") == "update" else "new"
    try:
        msg = await send_menu(_bot(request), name, gid, cid, mode)
    except ValueError as e:
        return _err(str(e))
    except discord.Forbidden:
        return _err("Bot thiếu quyền gửi tin trong kênh này")
    except Exception as e:
        return _err(f"Lỗi: {e}", 500)
    return web.json_response({"ok": True, "url": msg.jump_url, "menu": load_menus().get(name)})


async def h_words_get(request: web.Request):
    bot = _bot(request)
    entries = _extras().get_word_entries()
    members = []
    gid_raw = request.query.get("gid", "").strip()
    if gid_raw.isdigit():
        g = bot.get_guild(int(gid_raw))
        if g:
            members = [
                {"id": str(m.id), "display_name": m.display_name, "username": m.name}
                for m in sorted((x for x in getattr(g, "members", []) if not getattr(x, "bot", False)), key=lambda x: x.display_name.lower())[:400]
            ]
    return web.json_response({"ok": True, "words": entries, "members": members})


async def h_words_put(request: web.Request):
    try:
        body = await request.json()
        items = body.get("words") or []
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    saved = _extras().set_word_entries(items)
    return web.json_response({"ok": True, "count": len(saved), "words": saved})


async def h_welcome_put(request: web.Request):
    g = _guild(request)
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    cid = str(body.get("channel_id") or "0")
    if cid != "0" and (not cid.isdigit() or g.get_channel(int(cid)) is None):
        return _err("Kênh không hợp lệ")
    cfg = _extras().set_welcome(g.id, body)
    return web.json_response({"ok": True, "welcome": cfg})


async def h_welcome_test(request: web.Request):
    g = _guild(request)
    cfg = _extras().get_welcome(g.id)
    if cfg["channel_id"] in ("", "0"):
        return _err("Chưa chọn kênh")
    ch = await resolve_channel(g, int(cfg["channel_id"]))
    if not ch:
        return _err("Không tìm thấy kênh")
    owner = g.get_member(OWNER_ID) or g.me
    try:
        await ch.send(embed=_extras().build_welcome_embed(owner, cfg))
    except discord.Forbidden:
        return _err("Bot thiếu quyền gửi tin")
    except Exception as e:
        return _err(f"Lỗi: {e}")
    return web.json_response({"ok": True})


async def h_config_get(request: web.Request):
    bot = _bot(request)
    cfg = _read_json(CONFIG_FILE, {})
    return web.json_response({
        "ok": True,
        "public_url": cfg.get("public_url", ""),
        "current_base_url": await get_base_url(bot),
    })


async def h_config_post(request: web.Request):
    bot = _bot(request)
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    raw_url = str(body.get("public_url") or "").strip().rstrip("/")
    if raw_url and not raw_url.startswith(("http://", "https://")):
        raw_url = "https://" + raw_url
    cfg = _read_json(CONFIG_FILE, {})
    if raw_url:
        cfg["public_url"] = raw_url
    else:
        cfg.pop("public_url", None)
    _write_json(CONFIG_FILE, cfg)
    return web.json_response({
        "ok": True,
        "public_url": cfg.get("public_url", ""),
        "current_base_url": await get_base_url(bot),
    })


async def h_ticket_panel_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_ticket_panel_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else {}})


async def h_ticket_panel_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if isinstance(body, dict) and isinstance(body.get("buttons"), dict):
        for bk, bv in body["buttons"].items():
            if isinstance(bv, dict) and bv.get("emoji"):
                bv["emoji"] = _normalize_emoji_str(bv["emoji"])
    if h.get("save_ticket_panel_config"):
        h["save_ticket_panel_config"](body)
    cfg = h["load_ticket_panel_config"]() if h.get("load_ticket_panel_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_ticket_panel_send(request: web.Request):
    bot = _bot(request)
    h = _helpers(bot)
    try:
        body = await request.json()
        gid, cid = int(body["guild_id"]), int(body["channel_id"])
    except Exception:
        return _err("Chọn server và kênh")
    guild = bot.get_guild(gid)
    if not guild:
        return _err("Bot không ở server này")
    channel = await resolve_channel(guild, cid)
    if not channel:
        return _err("Không tìm thấy kênh")
    try:
        msg = await channel.send(embed=h["build_ticket_panel_embed"](guild), view=h["StorePriceListView"](guild))
        return web.json_response({"ok": True, "url": msg.jump_url})
    except Exception as e:
        return _err(f"Lỗi: {e}")


async def h_legit_config_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_legit_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else _read_json(LEGIT_CONFIG_FILE, {})})


async def h_legit_config_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if h.get("save_legit_config"):
        h["save_legit_config"](body)
    else:
        _write_json(LEGIT_CONFIG_FILE, body)
    cfg = h["load_legit_config"]() if h.get("load_legit_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_legit_test_send(request: web.Request):
    bot = _bot(request)
    h = _helpers(bot)
    try:
        body = await request.json()
        gid, cid = int(body["guild_id"]), int(body["channel_id"])
    except Exception:
        return _err("Chọn server và kênh")
    guild = bot.get_guild(gid)
    if not guild:
        return _err("Bot không ở server này")
    channel = await resolve_channel(guild, cid)
    if not channel:
        return _err("Không tìm thấy kênh")
    kind = str(body.get("kind") or "request").strip().lower()
    uid = bot.user.id if bot.user else 0
    try:
        if kind == "review" and h.get("build_customer_review_embed"):
            cur_no = h["get_total_legit_count"](guild.id) if h.get("get_total_legit_count") else 1
            embed = h["build_customer_review_embed"](
                guild=guild,
                customer_id=uid,
                staff_id_or_text=uid,
                item_name=str(body.get("item_name") or "Nitro / Orb"),
                stars=5,
                comment_text=str(body.get("comment") or "Nhanh gọn, uy tín."),
                legit_no=cur_no,
                bill_no=99,
            )
            msg = await channel.send(embed=embed)
        else:
            embed = h["build_lg_request_embed"](
                guild=guild, order_id=9999, bill_no=9999,
                customer_id=uid,
                staff_id=uid,
                item_name=str(body.get("item_name") or "Nitro / Orb"), selected_stars=5,
            )
            msg = await channel.send(embed=embed, view=h["OrderLegitRequestView"](guild=guild))
        return web.json_response({"ok": True, "url": msg.jump_url})
    except Exception as e:
        return _err(f"Lỗi: {e}")


async def h_legit_status(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    settings = h["get_guild_settings"](g.id)
    total = h["get_total_legit_count"](g.id) if h.get("get_total_legit_count") else 0
    legit_ch_id = int(settings.get("legit_channel_id") or 0)
    ch = g.get_channel(legit_ch_id) if legit_ch_id else None
    ch_num = None
    if ch and h.get("parse_trailing_legit_number"):
        ch_num = h["parse_trailing_legit_number"](ch.name)
    return web.json_response({
        "ok": True,
        "total_legits": total,
        "legit_channel_id": str(legit_ch_id),
        "channel_name": ch.name if ch else "",
        "channel_number": ch_num,
    })


async def h_legit_sync(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    h = _helpers(bot)
    try:
        body = await request.json()
    except Exception:
        body = {}
    mode = str(body.get("mode") or "sync").strip().lower()
    rename = body.get("rename_channel", True) is not False

    if mode == "set":
        try:
            target = max(0, int(body.get("total")))
        except Exception:
            return _err("Số Legit không hợp lệ")
        if not h.get("set_total_legit_count"):
            return _err("Chưa hỗ trợ đặt số Legit")
        total = h["set_total_legit_count"](g.id, target)
        renamed = None
        if rename and h.get("update_legit_channel_counter"):
            renamed = await h["update_legit_channel_counter"](g, None, force=True)
        return web.json_response({"ok": True, "total_legits": total, "renamed": renamed})

    # mode == "sync": đọc số mới nhất từ tên kênh + 30 tin nhắn gần nhất (cả Hwight-ORB lẫn bot này)
    if not h.get("sync_observed_legit_count"):
        return _err("Chưa hỗ trợ đồng bộ kênh Legit")
    total, observed_name, observed_msgs = await h["sync_observed_legit_count"](g, None)
    renamed = None
    if rename and h.get("update_legit_channel_counter"):
        renamed = await h["update_legit_channel_counter"](g, None, force=False)
    return web.json_response({
        "ok": True,
        "total_legits": total,
        "observed_channel": observed_name,
        "observed_messages": observed_msgs,
        "renamed": renamed,
    })


async def h_bill_config_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_bill_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else _read_json(BILL_CONFIG_FILE, {})})


async def h_bill_config_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if h.get("save_bill_config"):
        h["save_bill_config"](body)
    else:
        _write_json(BILL_CONFIG_FILE, body)
    cfg = h["load_bill_config"]() if h.get("load_bill_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_guild_bills_recent(request: web.Request):
    g = _guild(request)
    fn = _helpers(_bot(request)).get("get_recent_bills_for_guild")
    return web.json_response({"ok": True, "bills": fn(g, 20) if fn else []})


async def h_guild_bill_update(request: web.Request):
    g = _guild(request)
    fn = _helpers(_bot(request)).get("update_bill_emoji_or_item")
    if not fn:
        return _err("Chưa sẵn sàng")
    try:
        body = await request.json()
        bill_no = int(body.get("bill_no") or 0)
        new_val = str(body.get("value") or "").strip()
        emoji_only = bool(body.get("emoji_only", False))
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    ok, res_msg, edited = await fn(g, bill_no, new_val, emoji_only)
    if not ok:
        return _err(res_msg)
    return web.json_response({"ok": True, "preview": res_msg, "discord_edited": edited})


async def h_guild_bills_refresh(request: web.Request):
    g = _guild(request)
    fn = _helpers(_bot(request)).get("refresh_recent_bills")
    if not fn:
        return _err("Chưa sẵn sàng")
    try:
        body = await request.json()
        limit = int(body.get("limit") or 20)
    except Exception:
        limit = 20
    updated, total = await fn(g, limit)
    return web.json_response({"ok": True, "updated": updated, "total": total})


async def h_qr_config_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_qr_ui_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else _read_json(QR_UI_CONFIG_FILE, {})})


async def h_qr_config_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if h.get("save_qr_ui_config"):
        h["save_qr_ui_config"](body)
    else:
        _write_json(QR_UI_CONFIG_FILE, body)
    cfg = h["load_qr_ui_config"]() if h.get("load_qr_ui_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_menus_ui_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_menus_ui_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else _read_json(MENUS_UI_CONFIG_FILE, {})})


async def h_menus_ui_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if h.get("save_menus_ui_config"):
        h["save_menus_ui_config"](body)
    else:
        _write_json(MENUS_UI_CONFIG_FILE, body)
    cfg = h["load_menus_ui_config"]() if h.get("load_menus_ui_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_banggia_config_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_banggia_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else _read_json(BANGGIA_CONFIG_FILE, {})})


async def h_banggia_config_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if h.get("save_banggia_config"):
        h["save_banggia_config"](body)
    else:
        _write_json(BANGGIA_CONFIG_FILE, body)
    cfg = h["load_banggia_config"]() if h.get("load_banggia_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_banggia_send(request: web.Request):
    bot = _bot(request)
    try:
        body = await request.json()
        gid, cid = int(body["guild_id"]), int(body["channel_id"])
    except Exception:
        return _err("Chọn server và kênh")
    guild = bot.get_guild(gid)
    if not guild:
        return _err("Bot không ở server này")
    channel = await resolve_channel(guild, cid)
    if not channel:
        return _err("Không tìm thấy kênh")
    try:
        from bot import build_banggia_embed, StorePriceListView
        msg = await channel.send(embed=build_banggia_embed(guild), view=StorePriceListView(guild=guild))
        return web.json_response({"ok": True, "url": msg.jump_url})
    except Exception as e:
        return _err(f"Lỗi: {e}")


async def h_panel_config_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_panel_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else _read_json(PANEL_CONFIG_FILE, {})})


async def h_panel_config_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if h.get("save_panel_config"):
        h["save_panel_config"](body)
    else:
        _write_json(PANEL_CONFIG_FILE, body)
    cfg = h["load_panel_config"]() if h.get("load_panel_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_panel_send(request: web.Request):
    bot = _bot(request)
    try:
        body = await request.json()
        gid, cid = int(body["guild_id"]), int(body["channel_id"])
    except Exception:
        return _err("Chọn server và kênh")
    guild = bot.get_guild(gid)
    if not guild:
        return _err("Bot không ở server này")
    channel = await resolve_channel(guild, cid)
    if not channel:
        return _err("Không tìm thấy kênh")
    try:
        from cogs.product_panel import build_store_panel_embed, ProductPanelMainView
        msg = await channel.send(embed=build_store_panel_embed(guild), view=ProductPanelMainView(guild=guild))
        return web.json_response({"ok": True, "url": msg.jump_url})
    except Exception as e:
        return _err(f"Lỗi: {e}")


async def h_word_guard_get(request: web.Request):
    g = _guild(request)
    from cogs.word_guard import get_word_guard_config
    return web.json_response({"ok": True, "config": get_word_guard_config(g.id)})


async def h_word_guard_put(request: web.Request):
    g = _guild(request)
    try:
        body = await request.json()
        from cogs.word_guard import save_word_guard_config, sync_guild_automod
        saved = save_word_guard_config(g.id, body)
        am_ok, am_msg = await sync_guild_automod(g, saved)
    except Exception as e:
        return _err(f"Lỗi: {e}")
    return web.json_response({"ok": True, "config": saved, "automod_status": {"ok": am_ok, "message": am_msg}})


# ---------- ANTI-RAID / MRBEAST SCAM / HONEYPOT API ----------
async def h_antiraid_get(request: web.Request):
    g = _guild(request)
    from cogs.anti_raid_scam import get_antiraid_config
    return web.json_response({"ok": True, "config": get_antiraid_config(g.id)})


async def h_antiraid_put(request: web.Request):
    g = _guild(request)
    try:
        body = await request.json()
        from cogs.anti_raid_scam import save_antiraid_config
        saved = save_antiraid_config(g.id, body)
    except Exception as e:
        return _err(f"Lỗi lưu Anti-Raid: {e}")
    return web.json_response({"ok": True, "config": saved})


async def h_antiraid_create_channels(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    cog = bot.get_cog("AntiRaidScam")
    if not cog:
        return _err("Module AntiRaidScam chưa nạp")
    try:
        body = await request.json()
    except Exception:
        body = {}
    action = str(body.get("action") or "ban").strip().lower()
    trap_cid = str(body.get("trap_channel_id") or "0").strip()
    log_cid = str(body.get("log_channel_id") or "0").strip()
    trap_ch = g.get_channel(int(trap_cid)) if trap_cid.isdigit() and int(trap_cid) else None
    log_ch = g.get_channel(int(log_cid)) if log_cid.isdigit() and int(log_cid) else None
    try:
        t_ch, l_ch, saved = await cog.setup_trap_and_log_channels(
            guild=g,
            trap_channel=trap_ch if isinstance(trap_ch, discord.TextChannel) else None,
            log_channel=log_ch if isinstance(log_ch, discord.TextChannel) else None,
            action=action,
            create_log_if_missing=True,
        )
    except Exception as e:
        return _err(f"Không thể tạo kênh: {e}")
    return web.json_response({
        "ok": True,
        "trap_channel": {"id": str(t_ch.id), "name": t_ch.name},
        "log_channel": {"id": str(l_ch.id), "name": l_ch.name} if l_ch else None,
        "config": saved,
    })


async def h_antiraid_raidmode(request: web.Request):
    g = _guild(request)
    bot = _bot(request)
    cog = bot.get_cog("AntiRaidScam")
    try:
        body = await request.json()
    except Exception:
        body = {}
    enable = bool(body.get("enabled", False))
    if not enable and cog:
        restored = await cog.disable_raid_mode(g)
        return web.json_response({"ok": True, "raid_mode_active": False, "restored_channels": restored})
    from cogs.anti_raid_scam import save_antiraid_config
    saved = save_antiraid_config(g.id, {"raid_mode_active": enable})
    return web.json_response({"ok": True, "raid_mode_active": bool(saved.get("raid_mode_active")), "restored_channels": 0})


# ---------- HOST RENEWAL (4 NGÀY) & REMOTE MCP DEPLOY API ----------
_SAFE_CODE_ROOT_FILES = {
    "bot.py",
    "core_services.py",
    "main.py",
    "app.py",
    "requirements.txt",
    "DEPLOY_GUIDE.md",
}


_SAFE_CONFIG_DEPLOY_FILES = {
    "giveaway_config.json",
    "ticket_panel_config.json",
    "menus_ui_config.json",
    "host_renewal.json",
}


def _is_safe_deploy_path(norm_path: str) -> bool:
    """Chỉ cho phép cập nhật mã nguồn/HTML/CSS/JS/template hợp lệ; tuyệt đối không động vào .env, DB hay secret."""
    if not norm_path or ".." in norm_path.split("/") or norm_path.startswith("/") or norm_path.endswith("/"):
        return False
    low = norm_path.lower()
    if low.endswith((".db", ".sqlite", ".sqlite3", ".env")) or "/.env" in low or low.startswith(".env"):
        return False
    if norm_path in _SAFE_CODE_ROOT_FILES:
        return True
    if norm_path.startswith("core/") and norm_path.count("/") == 1 and norm_path.endswith(".py"):
        name = norm_path[5:-3]
        return bool(re.match(r"^[a-zA-Z0-9_]+$", name))
    if norm_path.startswith("cogs/") and norm_path.count("/") == 1 and norm_path.endswith(".py"):
        name = norm_path[5:-3]
        return bool(re.match(r"^[a-zA-Z0-9_]+$", name))
    if norm_path.startswith("web/") and norm_path.count("/") == 1 and norm_path.endswith(".html"):
        name = norm_path[4:-5]
        return bool(re.match(r"^[a-zA-Z0-9_-]+$", name))
    if norm_path.startswith("web/assets/") and norm_path.count("/") == 2:
        fname = norm_path[11:]
        if fname.endswith(".css") or fname.endswith(".js"):
            stem = fname.rsplit(".", 1)[0]
            return bool(re.match(r"^[a-zA-Z0-9_.-]+$", stem))
        return False
    if norm_path.startswith("config/") and norm_path.count("/") == 1:
        fname = norm_path[7:]
        return fname.endswith(".example.json") or fname in _SAFE_CONFIG_DEPLOY_FILES
    return False


async def _apply_code_zip_bytes(
    bot: commands.Bot,
    raw_bytes: bytes,
    auto_reload: bool = True,
    auto_restart: bool = False,
) -> Dict[str, Any]:
    """Kiểm tra cú pháp Python trước khi giải nén nguyên tử các file mã nguồn hợp lệ."""
    if not raw_bytes or len(raw_bytes) < 22:
        raise ValueError("File ZIP rỗng hoặc không hợp lệ")
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise ValueError("File ZIP quá lớn (tối đa 25MB)")

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes), "r")
    except Exception as e:
        raise ValueError(f"File ZIP hỏng: {e}")

    staged: List[Tuple[str, bytes]] = []
    skipped: List[str] = []
    with zf:
        for member in zf.namelist():
            norm = member.replace("\\", "/").lstrip("/")
            if not norm or norm.endswith("/"):
                continue
            if not _is_safe_deploy_path(norm):
                skipped.append(norm)
                continue
            data = zf.read(member)
            # Kiểm tra cú pháp Python TRƯỚC khi ghi bất kỳ file nào xuống đĩa
            if norm.endswith(".py"):
                try:
                    compile(data.decode("utf-8"), norm, "exec")
                except Exception as syn_err:
                    raise ValueError(f"Lỗi cú pháp Python tại {norm}: {syn_err}")
            staged.append((norm, data))

    if not staged:
        raise ValueError("Không có tệp mã nguồn hợp lệ nào trong file ZIP")

    updated_files: List[str] = []
    for norm, data in staged:
        dest = os.path.join(BASE_DIR, *norm.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        tmp = dest + ".deploy.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, dest)
        updated_files.append(norm)

    reloaded_cogs: List[str] = []
    reload_errors: List[str] = []
    needs_restart = any(
        f in ("bot.py", "core_services.py", "main.py", "app.py") or f.startswith("core/")
        for f in updated_files
    )

    if auto_reload and not auto_restart:
        for norm in updated_files:
            if norm.startswith("cogs/") and norm.endswith(".py"):
                ext_name = f"cogs.{norm[5:-3]}"
                if ext_name == "cogs.web_dashboard":
                    continue
                try:
                    if ext_name in bot.extensions:
                        await bot.reload_extension(ext_name)
                    else:
                        await bot.load_extension(ext_name)
                    reloaded_cogs.append(ext_name)
                except Exception as e:
                    reload_errors.append(f"{ext_name}: {e}")

    if auto_restart:
        async def _delayed_restart():
            await asyncio.sleep(1.5)
            try:
                await bot.close()
            except Exception:
                pass
            os._exit(0)
        asyncio.create_task(_delayed_restart())

    return {
        "updated_files": updated_files,
        "skipped_files": skipped[:20],
        "reloaded_cogs": reloaded_cogs,
        "reload_errors": reload_errors,
        "needs_restart": needs_restart,
        "restarting": bool(auto_restart),
    }


async def _collect_host_status(bot: commands.Bot) -> Dict[str, Any]:
    from cogs.host_renewal import get_renewal_status

    lat_ms = 0
    try:
        if bot.latency is not None and not math.isinf(bot.latency) and not math.isnan(bot.latency):
            lat_ms = max(0, round(bot.latency * 1000))
    except Exception:
        lat_ms = 0

    return {
        "bot_version": "v1.7.0",
        "bot_name": str(bot.user or "Bot"),
        "bot_id": str(getattr(bot.user, "id", 0) or 0),
        "guilds": len(bot.guilds),
        "latency_ms": lat_ms,
        "uptime_sec": int(time.time() - STARTED_AT),
        "python": sys.version.split()[0],
        "extensions": sorted(list(bot.extensions.keys())),
        "storage": get_host_storage_info(_db_path(bot)),
        "renewal": get_renewal_status(),
    }


async def h_host_status(request: web.Request):
    bot = _bot(request)
    base = await get_base_url(bot)
    status = await _collect_host_status(bot)
    return web.json_response({"ok": True, "mcp_url": f"{base}/mcp", **status})


async def h_host_renewal_get(request: web.Request):
    from cogs.host_renewal import get_renewal_status
    return web.json_response({"ok": True, "renewal": get_renewal_status()})


async def h_host_renewal_put(request: web.Request):
    from cogs.host_renewal import save_renewal_config, get_renewal_status
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    save_renewal_config(body)
    return web.json_response({"ok": True, "renewal": get_renewal_status()})


async def h_host_renewal_mark_done(request: web.Request):
    from cogs.host_renewal import mark_host_renewed
    try:
        body = await request.json()
    except Exception:
        body = {}
    days = body.get("cycle_days")
    due = str(body.get("due_date") or "").strip()
    st = mark_host_renewed(cycle_days=int(days) if days else None, explicit_due_date=due)
    return web.json_response({"ok": True, "renewal": st})


async def h_host_renewal_test(request: web.Request):
    bot = _bot(request)
    cog = bot.get_cog("HostRenewal")
    if not cog:
        return _err("Module HostRenewal chưa nạp")
    ok, info = await cog.send_renewal_reminder("🔔 TEST LỜI NHẮC GIA HẠN HOST (TỪ WEB DASHBOARD)", force=True)
    if not ok:
        return _err(info)
    return web.json_response({"ok": True, "message": info})


async def h_host_upload_code(request: web.Request):
    bot = _bot(request)
    ctype = (request.headers.get("Content-Type") or "").lower()
    raw_bytes = b""
    auto_reload = True
    auto_restart = False

    if "multipart/form-data" in ctype:
        reader = await request.multipart()
        while True:
            field = await reader.next()
            if field is None:
                break
            if field.name == "file":
                raw_bytes = await field.read(decode=False)
            elif field.name == "auto_restart":
                auto_restart = (await field.text()).strip().lower() in ("1", "true", "yes")
            elif field.name == "auto_reload":
                auto_reload = (await field.text()).strip().lower() not in ("0", "false", "no")
    else:
        try:
            body = await request.json()
        except Exception:
            return _err("Dữ liệu không hợp lệ")
        b64 = str(body.get("zip_base64") or "").strip()
        if not b64:
            return _err("Thiếu zip_base64")
        try:
            raw_bytes = base64.b64decode(b64)
        except Exception:
            return _err("zip_base64 không hợp lệ")
        auto_reload = bool(body.get("auto_reload", True))
        auto_restart = bool(body.get("auto_restart", False))

    try:
        res = await _apply_code_zip_bytes(bot, raw_bytes, auto_reload=auto_reload, auto_restart=auto_restart)
    except ValueError as ve:
        return _err(str(ve))
    except Exception as e:
        return _err(f"Lỗi cập nhật code: {e}", 500)
    return web.json_response({"ok": True, **res})


async def h_host_reload_cog(request: web.Request):
    bot = _bot(request)
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    cog_name = str(body.get("cog") or "").strip()
    if not cog_name.startswith("cogs."):
        cog_name = f"cogs.{cog_name}"
    if not re.match(r"^cogs\.[a-zA-Z0-9_]+$", cog_name):
        return _err("Tên Cog không hợp lệ")
    try:
        if cog_name in bot.extensions:
            await bot.reload_extension(cog_name)
        else:
            await bot.load_extension(cog_name)
    except Exception as e:
        return _err(f"Không thể nạp lại {cog_name}: {e}", 500)
    return web.json_response({"ok": True, "reloaded": cog_name})


async def h_host_restart(request: web.Request):
    bot = _bot(request)
    async def _do_restart():
        await asyncio.sleep(1.2)
        try:
            await bot.close()
        except Exception:
            pass
        os._exit(0)
    asyncio.create_task(_do_restart())
    return web.json_response({"ok": True, "message": "Bot đang khởi động lại (main.py / KataBump sẽ tự hồi sinh sau ~5 giây)..."})


# ---------- DIRECT REMOTE MCP JSON-RPC 2.0 ENDPOINT (/mcp) ----------
_MCP_TOOLS_SPEC = [
    {
        "name": "host_status",
        "description": "Xem trạng thái bot đang chạy trên Host (phiên bản, cogs, dung lượng DB, hạn gia hạn 4 ngày).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "host_reload_cog",
        "description": "Hot-reload 1 Cog cụ thể trên host mà không cần khởi động lại bot.",
        "inputSchema": {
            "type": "object",
            "properties": {"cog": {"type": "string", "description": "VD: cogs.word_guard, cogs.anti_raid_scam, cogs.mk_extras, cogs.server_fund"}},
            "required": ["cog"],
        },
    },
    {
        "name": "host_deploy_zip",
        "description": "Cập nhật mã nguồn lên host từ zip_base64 (tự kiểm tra cú pháp Python trước khi ghi).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "zip_base64": {"type": "string"},
                "auto_reload": {"type": "boolean", "default": True},
                "auto_restart": {"type": "boolean", "default": False},
            },
            "required": ["zip_base64"],
        },
    },
    {
        "name": "host_restart",
        "description": "Khởi động lại tiến trình bot trên host (KataBump/main.py tự bật lại sau 5s).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "host_renewal_status",
        "description": "Kiểm tra đếm ngược hạn gia hạn Host 4 ngày (KataBump).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "host_mark_renewed",
        "description": "Đánh dấu đã gia hạn Host KataBump (+4 ngày từ hiện tại).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cycle_days": {"type": "integer", "default": 4},
                "due_date": {"type": "string", "description": "Tùy chọn YYYY-MM-DD"},
            },
        },
    },
]


async def h_mcp_rpc(request: web.Request):
    """Streamable HTTP MCP JSON-RPC 2.0 endpoint (xác thực qua Bearer DASHBOARD_SECRET / X-Dash-Key)."""
    if not _is_authed(request):
        return web.json_response({"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "Unauthorized"}}, status=401)
    bot = request.app["bot"]
    try:
        rpc = await request.json()
    except Exception:
        return web.json_response({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, status=400)

    req_id = rpc.get("id")
    method = str(rpc.get("method") or "")
    params = rpc.get("params") or {}

    if method == "initialize":
        return web.json_response({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "hwight-bot-host-mcp", "version": "1.4.0"},
            },
        })
    if method == "notifications/initialized":
        return web.Response(status=204)
    if method == "tools/list":
        return web.json_response({"jsonrpc": "2.0", "id": req_id, "result": {"tools": _MCP_TOOLS_SPEC}})
    if method == "tools/call":
        tname = str(params.get("name") or "")
        targs = params.get("arguments") or {}
        try:
            if tname == "host_status":
                out = await _collect_host_status(bot)
            elif tname == "host_reload_cog":
                cn = str(targs.get("cog") or "").strip()
                if not cn.startswith("cogs."):
                    cn = f"cogs.{cn}"
                if not re.match(r"^cogs\.[a-zA-Z0-9_]+$", cn):
                    raise ValueError("Tên cog không hợp lệ")
                if cn in bot.extensions:
                    await bot.reload_extension(cn)
                else:
                    await bot.load_extension(cn)
                out = {"ok": True, "reloaded": cn}
            elif tname == "host_deploy_zip":
                raw = base64.b64decode(str(targs.get("zip_base64") or ""))
                out = await _apply_code_zip_bytes(
                    bot,
                    raw,
                    auto_reload=bool(targs.get("auto_reload", True)),
                    auto_restart=bool(targs.get("auto_restart", False)),
                )
            elif tname == "host_restart":
                async def _mcp_restart():
                    await asyncio.sleep(1.2)
                    try:
                        await bot.close()
                    except Exception:
                        pass
                    os._exit(0)
                asyncio.create_task(_mcp_restart())
                out = {"ok": True, "restarting": True}
            elif tname == "host_renewal_status":
                from cogs.host_renewal import get_renewal_status
                out = get_renewal_status()
            elif tname == "host_mark_renewed":
                from cogs.host_renewal import mark_host_renewed
                out = mark_host_renewed(
                    cycle_days=int(targs.get("cycle_days") or 4),
                    explicit_due_date=str(targs.get("due_date") or "").strip(),
                )
            else:
                return web.json_response({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tname}"},
                })
            return web.json_response({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}]},
            })
        except Exception as e:
            return web.json_response({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": True, "content": [{"type": "text", "text": f"Error: {e}"}]},
            })

    return web.json_response({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})


async def h_giveaway_config_get(request: web.Request):
    load_fn = _helpers(_bot(request)).get("load_giveaway_config")
    return web.json_response({"ok": True, "config": load_fn() if load_fn else {}})


async def h_giveaway_config_put(request: web.Request):
    h = _helpers(_bot(request))
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if h.get("save_giveaway_config"):
        h["save_giveaway_config"](body)
    cfg = h["load_giveaway_config"]() if h.get("load_giveaway_config") else body
    return web.json_response({"ok": True, "config": cfg})


async def h_giveaway_odds_get(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    load_odds = h.get("load_giveaway_odds")
    odds = load_odds(g.id) if load_odds else {"enabled": True, "stack_mode": "sum", "rules": []}

    members = [
        {"id": str(m.id), "display_name": m.display_name, "username": m.name}
        for m in sorted((x for x in getattr(g, "members", []) if not getattr(x, "bot", False)), key=lambda x: x.display_name.lower())[:400]
    ]
    active_gws = []
    try:
        with h["get_db"]() as conn:
            rows = conn.execute(
                """
                SELECT g.message_id, g.channel_id, g.prize, g.winners_count, g.end_time, g.is_ended,
                       (SELECT COUNT(DISTINCT user_id) FROM giveaway_entries e WHERE e.message_id = g.message_id) AS entries
                FROM giveaways g
                WHERE g.guild_id = ?
                ORDER BY g.is_ended ASC, g.end_time DESC
                LIMIT 15
                """,
                (g.id,),
            ).fetchall()
            for r in rows:
                active_gws.append({
                    "message_id": str(r["message_id"]),
                    "channel_id": str(r["channel_id"]),
                    "prize": str(r["prize"] or ""),
                    "winners_count": int(r["winners_count"] or 1),
                    "end_time": int(r["end_time"] or 0),
                    "is_ended": bool(r["is_ended"]),
                    "entries": int(r["entries"] or 0),
                })
    except Exception as e:
        print(f"⚠️ [Dashboard GiveawayOdds] Lỗi đọc giveaways: {e}")

    return web.json_response({"ok": True, "odds": odds, "members": members, "giveaways": active_gws})


async def h_giveaway_odds_put(request: web.Request):
    g = _guild(request)
    h = _helpers(_bot(request))
    save_odds = h.get("save_giveaway_odds")
    if not save_odds:
        return _err("Chức năng cơ cấu tỉ lệ Giveaway chưa sẵn sàng")
    try:
        body = await request.json()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    saved = save_odds(g.id, body)
    return web.json_response({"ok": True, "odds": saved})


async def h_giveaway_end_now(request: web.Request):
    _guild(request)
    h = _helpers(_bot(request))
    fn = h.get("finish_giveaway")
    if not fn:
        return _err("Chưa sẵn sàng")
    try:
        body = await request.json()
        mid = int(str(body.get("message_id") or "0"))
    except Exception:
        return _err("Message ID không hợp lệ")
    if not mid:
        return _err("Thiếu Message ID Giveaway")
    await fn(mid)
    return web.json_response({"ok": True})


async def h_giveaway_start(request: web.Request):
    bot = _bot(request)
    h = _helpers(bot)
    try:
        body = await request.json()
        gid, cid = int(body["guild_id"]), int(body["channel_id"])
        prize = str(body["prize"]).strip()
        winners_count = max(1, min(50, int(body.get("winners_count") or 1)))
        count = max(1, min(10, int(body.get("count") or 1)))
        dur_str = str(body.get("duration") or "10m").strip()
    except Exception:
        return _err("Dữ liệu không hợp lệ")
    if not prize:
        return _err("Nhập phần thưởng")
    guild = bot.get_guild(gid)
    if not guild:
        return _err("Bot không ở server này")
    channel = await resolve_channel(guild, cid)
    if not channel:
        return _err("Không tìm thấy kênh")
    try:
        dur_sec = h["parse_time_duration"](dur_str)
        if dur_sec <= 0:
            raise ValueError("duration <= 0")
    except Exception:
        return _err("Thời gian không hợp lệ (30s, 10m, 1h, 1d)")
    launch_fn = h.get("launch_giveaway_message")
    host_obj = guild.owner or bot.user
    msgs = []
    try:
        if launch_fn:
            for _ in range(count):
                msg = await launch_fn(guild, channel, host_obj, prize, winners_count, dur_sec)
                msgs.append(msg)
        else:
            end_ts = int(time.time()) + dur_sec
            owner_id = host_obj.id if host_obj else bot.user.id
            embed = h["build_giveaway_embed"](guild, prize, winners_count, owner_id, end_ts, 0, False)
            msg = await channel.send(embed=embed, view=h["GiveawayView"](guild))
            with h["get_db"]() as conn:
                conn.execute(
                    """
                    INSERT INTO giveaways (message_id, guild_id, channel_id, prize, winners_count, end_time, is_ended, host_id, winner_ids)
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?, '')
                    """,
                    (msg.id, guild.id, channel.id, prize, winners_count, end_ts, owner_id),
                )
                conn.commit()
            msgs.append(msg)
    except Exception as e:
        return _err(f"Lỗi: {e}")
    return web.json_response({"ok": True, "url": msgs[0].jump_url if msgs else "", "count": len(msgs)})


def register_dashboard(app: web.Application, bot: commands.Bot) -> None:
    """Gắn Dashboard quản trị & Remote MCP endpoint vào web server chung cổng với SePay Webhook."""
    app["bot"] = bot
    sub = web.Application(middlewares=[dash_middleware], client_max_size=30 * 1024 * 1024)
    sub["bot"] = bot
    r = sub.router
    r.add_get("", h_page)
    r.add_get("/", h_page)
    r.add_get("/login", h_login)
    r.add_get("/api/me", h_me)
    r.add_get("/api/config", h_config_get)
    r.add_post("/api/config", h_config_post)
    r.add_post("/api/lowkey/apply", h_lowkey_apply)

    # SePay & Bank
    r.add_get("/api/guild/{gid}/sepay", h_sepay_get)
    r.add_post("/api/guild/{gid}/sepay", h_sepay_save)
    r.add_post("/api/sepay/secret", h_sepay_secret)
    r.add_post("/api/sepay/test", h_sepay_test)
    r.add_post("/api/guild/{gid}/pending/{pid}/status", h_pending_status)

    # Donate Accumulation (10m QR + Panel + Menu + Timed Roles)
    r.add_get("/api/guild/{gid}/donate", h_donate_get)
    r.add_post("/api/guild/{gid}/donate", h_donate_save)
    r.add_post("/api/guild/{gid}/donate/send-panel", h_donate_send_panel)
    r.add_post("/api/guild/{gid}/donate/manual", h_donate_manual)
    r.add_post("/api/guild/{gid}/donate/role-grant", h_donate_role_grant)
    r.add_post("/api/guild/{gid}/donate/role-revoke", h_donate_role_revoke)
    r.add_delete("/api/guild/{gid}/donate/{did}", h_donate_delete)

    # Top Spending / VIP Leaderboard Restore & Management
    r.add_get("/api/guild/{gid}/spending", h_spending_get)
    r.add_post("/api/guild/{gid}/spending/set", h_spending_set)
    r.add_post("/api/guild/{gid}/spending/bulk-import", h_spending_bulk)
    r.add_delete("/api/guild/{gid}/spending/{uid}", h_spending_delete)

    # Products CRUD & DM Link
    r.add_get("/api/products", h_products_get)
    r.add_put("/api/products", h_products_put)
    r.add_post("/api/dm-link", h_dm_link_now)

    # Warranties, Renewals & Multi-Branch / Web Menu
    r.add_get("/api/guild/{gid}/warranties", h_warranties_get)
    r.add_post("/api/guild/{gid}/warranties", h_warranties_post)
    r.add_put("/api/guild/{gid}/warranties", h_warranties_put)
    r.add_put("/api/guild/{gid}/warranties/{code}", h_warranties_put)
    r.add_delete("/api/guild/{gid}/warranties", h_warranties_delete)
    r.add_delete("/api/guild/{gid}/warranties/{code}", h_warranties_delete)
    r.add_get("/api/guild/{gid}/renewals", h_renewals_get)
    r.add_post("/api/guild/{gid}/renewals", h_renewals_post)
    r.add_put("/api/guild/{gid}/renewals", h_renewals_put)
    r.add_put("/api/guild/{gid}/renewals/{code}", h_renewals_put)
    r.add_delete("/api/guild/{gid}/renewals", h_renewals_delete)
    r.add_delete("/api/guild/{gid}/renewals/{code}", h_renewals_delete)
    r.add_get("/api/guild/{gid}/branch", h_branch_get)
    r.add_put("/api/guild/{gid}/branch", h_branch_put)

    # Host & Backup + Renewal (4 ngày) + Remote MCP Deploy
    r.add_get("/api/backup/status", h_backup_status)
    r.add_put("/api/backup/config", h_backup_config_put)
    r.add_post("/api/backup/discord", h_backup_discord_now)
    r.add_get("/api/backup/export", h_backup_export)
    r.add_post("/api/backup/restore", h_backup_restore)
    r.add_get("/api/host/status", h_host_status)
    r.add_get("/api/host/renewal", h_host_renewal_get)
    r.add_put("/api/host/renewal", h_host_renewal_put)
    r.add_post("/api/host/renewal/mark-done", h_host_renewal_mark_done)
    r.add_post("/api/host/renewal/test", h_host_renewal_test)
    r.add_post("/api/host/upload-code", h_host_upload_code)
    r.add_post("/api/host/reload-cog", h_host_reload_cog)
    r.add_post("/api/host/restart", h_host_restart)

    # Anti-Raid / MrBeast Scam / Honeypot Trap
    r.add_get("/api/guild/{gid}/antiraid", h_antiraid_get)
    r.add_put("/api/guild/{gid}/antiraid", h_antiraid_put)
    r.add_post("/api/guild/{gid}/antiraid/create-channels", h_antiraid_create_channels)
    r.add_post("/api/guild/{gid}/antiraid/raidmode", h_antiraid_raidmode)

    # Guild, Channels, Menus, Panels, Bills, Legit, Security
    r.add_get("/api/guild/{gid}", h_guild)
    r.add_get("/api/guild/{gid}/emojis", h_guild_emojis)
    r.add_get("/api/guild/{gid}/ui-icons", h_ui_icons_get)
    r.add_put("/api/guild/{gid}/ui-icons", h_ui_icons_put)
    r.add_post("/api/guild/{gid}/ui-icons/reset", h_ui_icons_reset)
    r.add_get("/api/guild/{gid}/ticket-access", h_ticket_access_get)
    r.add_put("/api/guild/{gid}/ticket-access", h_ticket_access_put)
    r.add_post("/api/guild/{gid}/ticket-access/sync-categories", h_ticket_access_sync)
    r.add_get("/api/guild/{gid}/legit-status", h_legit_status)
    r.add_post("/api/guild/{gid}/legit-sync", h_legit_sync)
    r.add_post("/api/guild/{gid}/settings", h_set_settings)
    r.add_post("/api/guild/{gid}/test-channel", h_test_channel)
    r.add_put("/api/guild/{gid}/welcome", h_welcome_put)
    r.add_post("/api/guild/{gid}/welcome/test", h_welcome_test)
    r.add_get("/api/guild/{gid}/alts", h_guild_alts)
    r.add_post("/api/guild/{gid}/alt-settings", h_guild_alt_settings)
    r.add_get("/api/menus", h_menus)
    r.add_put("/api/menus/{name}", h_menu_put)
    r.add_delete("/api/menus/{name}", h_menu_delete)
    r.add_post("/api/menus/{name}/send", h_menu_send)
    r.add_get("/api/ticket-panel", h_ticket_panel_get)
    r.add_put("/api/ticket-panel", h_ticket_panel_put)
    r.add_post("/api/ticket-panel/send", h_ticket_panel_send)
    r.add_get("/api/legit-config", h_legit_config_get)
    r.add_put("/api/legit-config", h_legit_config_put)
    r.add_post("/api/legit/send-test", h_legit_test_send)
    r.add_get("/api/bill-config", h_bill_config_get)
    r.add_put("/api/bill-config", h_bill_config_put)
    r.add_get("/api/guild/{gid}/bills", h_guild_bills_recent)
    r.add_post("/api/guild/{gid}/bills/update", h_guild_bill_update)
    r.add_post("/api/guild/{gid}/bills/refresh", h_guild_bills_refresh)
    r.add_get("/api/qr-config", h_qr_config_get)
    r.add_put("/api/qr-config", h_qr_config_put)
    r.add_get("/api/menus-ui-config", h_menus_ui_get)
    r.add_put("/api/menus-ui-config", h_menus_ui_put)
    r.add_get("/api/banggia-config", h_banggia_config_get)
    r.add_put("/api/banggia-config", h_banggia_config_put)
    r.add_post("/api/banggia/send", h_banggia_send)
    r.add_get("/api/panel-config", h_panel_config_get)
    r.add_put("/api/panel-config", h_panel_config_put)
    r.add_post("/api/panel/send", h_panel_send)
    r.add_get("/api/guild/{gid}/word-guard", h_word_guard_get)
    r.add_put("/api/guild/{gid}/word-guard", h_word_guard_put)
    r.add_get("/api/giveaway-config", h_giveaway_config_get)
    r.add_put("/api/giveaway-config", h_giveaway_config_put)
    r.add_post("/api/giveaway/start", h_giveaway_start)
    r.add_get("/api/guild/{gid}/giveaway-odds", h_giveaway_odds_get)
    r.add_put("/api/guild/{gid}/giveaway-odds", h_giveaway_odds_put)
    r.add_post("/api/guild/{gid}/giveaway-end", h_giveaway_end_now)
    r.add_get("/api/words", h_words_get)
    r.add_put("/api/words", h_words_put)

    app.add_subapp("/dash", sub)

    async def _redirect(request: web.Request):
        key = request.query.get("key", "")
        return web.HTTPFound(f"/dash/?key={key}" if key else "/dash/")
    app.router.add_get("/dash", _redirect)
    app.router.add_get("/verify", h_verify_gate)
    app.router.add_post("/mcp", h_mcp_rpc)


# =============================================================================
# VI. GỬI LINK DASHBOARD CHO OWNER (LOWKEY)
# =============================================================================
def is_hosted() -> bool:
    return bool(
        os.getenv("DASHBOARD_URL")
        or os.getenv("DASHBOARD_FORCE")
        or os.getenv("P_SERVER_UUID")
        or os.getenv("RAILWAY_ENVIRONMENT")
        or os.getenv("RENDER")
        or os.getenv("SERVER_PORT")
        or os.path.exists("/home/container")
    )


async def get_base_url(bot: commands.Bot) -> str:
    cfg = _read_json(CONFIG_FILE, {})
    url = (os.getenv("DASHBOARD_URL") or cfg.get("public_url") or "").strip().rstrip("/")
    if url:
        return url if url.startswith("http") else "https://" + url
    for env_domain in ("RAILWAY_PUBLIC_DOMAIN", "RENDER_EXTERNAL_HOSTNAME", "FLY_APP_NAME"):
        val = (os.getenv(env_domain) or "").strip()
        if val:
            if env_domain == "FLY_APP_NAME" and "." not in val:
                return f"https://{val}.fly.dev"
            return val if val.startswith("http") else "https://" + val
    port = _helpers(bot).get("PORT", 8080)
    ip = (os.getenv("SERVER_IP") or "").strip()
    if ip in ("", "0.0.0.0", "127.0.0.1", "localhost"):
        ip = ""
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get("https://api.ipify.org", timeout=aiohttp.ClientTimeout(total=6)) as resp:
                    ip = (await resp.text()).strip()
        except Exception:
            ip = ""
    return f"http://{ip or 'localhost'}:{port}"


async def build_login_link(bot: commands.Bot) -> str:
    return f"{await get_base_url(bot)}/dash/?key={get_secret()}"


def _link_embed(link: str, base: str) -> discord.Embed:
    return discord.Embed(
        title="Bảng Điều Khiển Bot",
        description=(
            f"Bấm nút bên dưới để mở **Dashboard**.\n"
            f"SePay: `{base}/webhook/sepay`\n"
            f"Giữ kín link · `.dashboard new` để đổi key."
        ),
        color=0x1E1F22,
    )


async def announce_dashboard_link(bot: commands.Bot, force_dm: bool = False) -> tuple[bool, str]:
    """Đợi bot sẵn sàng rồi tự động DM link Dashboard kèm nút Mở Dashboard cho Owner."""
    try:
        import asyncio as _asyncio
        await bot.wait_until_ready()
        if not force_dm:
            await _asyncio.sleep(1.5)
        base = await get_base_url(bot)
        link = f"{base}/dash/?key={get_secret()}"
        print(f"🛠️ [DASHBOARD] {base}/dash/")
        if not force_dm and not is_hosted():
            return False, "Đang chạy local"
        try:
            user = bot.get_user(OWNER_ID) or await bot.fetch_user(OWNER_ID)
            if not user:
                return False, f"Không tìm thấy Owner {OWNER_ID}"
            view = ui.View()
            view.add_item(ui.Button(style=discord.ButtonStyle.link, label="Mở Dashboard", url=link))
            await user.send(embed=_link_embed(link, base), view=view)
            print(f"✅ [DASHBOARD] Đã DM link Dashboard cho Owner {OWNER_ID}")
            return True, f"Đã gửi DM cho Owner {OWNER_ID}"
        except Exception as e_user:
            print(f"⚠️ [DASHBOARD] Không DM được Owner {OWNER_ID}: {e_user}")
            return False, f"Không DM được Owner: {e_user}"
    except Exception as e:
        print(f"⚠️ [DASHBOARD] Lỗi: {e}")
        return False, str(e)


# =============================================================================
# VII. COG: .dashboard / .menus / .sendmenu
# =============================================================================
class DashboardCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        for name, menu in load_menus().items():
            try:
                gid_raw = str(menu.get("last_guild_id") or "0")
                guild_obj = self.bot.get_guild(int(gid_raw)) if gid_raw.isdigit() and int(gid_raw) > 0 else None
                self.bot.add_view(build_runtime_menu_view(name, menu, guild_obj))
            except Exception as e:
                print(f"⚠️ [Dashboard] Lỗi nạp menu '{name}': {e}")

    @commands.command(name="dashboard", aliases=["web", "dash"])
    async def cmd_dashboard(self, ctx: commands.Context, action: str = "", *, extra: str = ""):
        """.dashboard | .dashboard new | .dashboard url <link>"""
        if ctx.author.id not in owner_ids(self.bot):
            return await ctx.reply("Chỉ Owner mới dùng được.", delete_after=6)

        sub = action.lower()
        if sub in ("url", "seturl", "link", "setlink"):
            new_url = extra.strip().rstrip("/")
            if not new_url:
                cfg = _read_json(CONFIG_FILE, {})
                cur = cfg.get("public_url") or await get_base_url(self.bot)
                return await ctx.reply(f"URL: `{cur}` · Đổi: `.dashboard url <link>`")
            if not new_url.startswith(("http://", "https://")):
                new_url = "https://" + new_url
            cfg = _read_json(CONFIG_FILE, {})
            cfg["public_url"] = new_url
            _write_json(CONFIG_FILE, cfg)
            base = await get_base_url(self.bot)
            link = await build_login_link(self.bot)
            view = ui.View()
            view.add_item(ui.Button(style=discord.ButtonStyle.link, label="Dashboard", url=link))
            try:
                await ctx.author.send(embed=_link_embed(link, base), view=view)
            except Exception:
                pass
            return await ctx.reply(f"Đã lưu URL: `{new_url}` (đã gửi DM).")

        if sub in ("reseturl", "delurl", "xoalink"):
            cfg = _read_json(CONFIG_FILE, {})
            cfg.pop("public_url", None)
            _write_json(CONFIG_FILE, cfg)
            return await ctx.reply(f"Đã reset URL: `{await get_base_url(self.bot)}`")

        if sub in ("new", "reset", "rotate", "doi"):
            rotate_secret()

        base = await get_base_url(self.bot)
        link = await build_login_link(self.bot)
        view = ui.View()
        view.add_item(ui.Button(style=discord.ButtonStyle.link, label="Dashboard", url=link))
        try:
            await ctx.author.send(embed=_link_embed(link, base), view=view)
        except discord.Forbidden:
            return await ctx.reply("Không DM được. Bật nhận tin nhắn riêng rồi thử lại.")
        try:
            await ctx.message.delete()
        except Exception:
            pass
        await ctx.send(f"Đã gửi link vào DM của {ctx.author.mention}.", delete_after=10)

    @commands.command(name="menus", aliases=["menulist"])
    async def cmd_menus(self, ctx: commands.Context):
        menus = load_menus()
        if not menus:
            return await ctx.reply("Chưa có menu. Tạo tại `.dashboard`.")
        lines = [f"· `{n}` ({len(m.get('options', []))} mục · {len(m.get('buttons', []))} nút)" for n, m in menus.items()]
        await ctx.reply(embed=discord.Embed(title="Menus", description="\n".join(lines), color=0x1E1F22))

    @commands.command(name="sendmenu", aliases=["guimenu"])
    async def cmd_sendmenu(self, ctx: commands.Context, name: str = "", channel: Optional[discord.TextChannel] = None):
        if ctx.author.id not in owner_ids(self.bot) and not ctx.author.guild_permissions.administrator:
            return await ctx.reply("Chỉ Admin / Owner.", delete_after=6)
        if not name:
            return await ctx.reply("`.sendmenu <tên> [#kênh]`")
        target = channel or ctx.channel
        try:
            msg = await send_menu(self.bot, name.lower(), ctx.guild.id, target.id, "new")
        except Exception as e:
            return await ctx.reply(f"Lỗi: `{e}`")
        await ctx.reply(f"Đã gửi `{name}` → {target.mention} ({msg.jump_url})")


async def setup(bot: commands.Bot):
    await bot.add_cog(DashboardCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.web_dashboard (Lowkey Console + SePay + Backup)")
