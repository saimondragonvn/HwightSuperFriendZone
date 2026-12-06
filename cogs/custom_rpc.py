# -*- coding: utf-8 -*-
"""
=============================================================================
COG: CUSTOM DISCORD RICH PRESENCE 24/7 (FILE CONFIG ENGINE - AN TOÀN 100%)
Dành riêng cho Chủ Bot / Tài khoản cá nhân của bạn (Host chạy 24/7).
Cấu hình trực tiếp qua file: config/rpc_config.json
  • Tuyệt đối an toàn: Không gửi token qua chat hay bot để chống Discord tự động quét/revoke token.
  • Chỉnh sửa file trực tiếp trên PC rồi up lên host (hoặc sửa trên file manager của host).
  • Multi-RPC: Hiển thị đồng thời nhiều hoạt động cùng lúc (PS5 + Meta Quest + Lunar Client).
  • Nền tảng linh hoạt: PlayStation 5 (ps5), Meta Quest (oculus), Lunar Client, Samsung Galaxy, Xbox.
  • Nút bấm tương tác: Tối đa 2 nút bấm với nhãn (Label) và đường link (URL) tùy chỉnh.
  • Bộ đếm thời gian: Live elapsed time (🎮 0:xx) tự động tính toán.
  • Tự động duy trì kết nối 24/7 trên Host (Railway, Katabump, Pterodactyl, VPS).
  • Hỗ trợ lệnh >rpc reload để nạp lại file ngay lập tức mà không cần khởi động lại bot.
=============================================================================
"""

import os
import sys
import re
import json
import time
import random
import base64
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple

# UTF-8 cho Windows Console
if sys.platform.startswith("win"):
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import aiohttp
import discord
from discord.ext import commands
from discord import ui, app_commands

# Múi giờ Việt Nam
VN_TZ = timezone(timedelta(hours=7))

# Bảng màu chuẩn Store / Discord
COLOR_DARK = 0x2B2D31
COLOR_ONLINE = 0x2ECC71
COLOR_OFFLINE = 0xE74C3C
COLOR_GOLD = 0xF1C40F
COLOR_BLURPLE = 0x5865F2

GATEWAY_WSS = "wss://gateway.discord.gg/?v=10&encoding=json"
ME_URL = "https://discord.com/api/v10/users/@me"

# Đường dẫn file cấu hình an toàn
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "rpc_config.json")
STREAM_CONFIG_PATH = os.path.join(BASE_DIR, "config", "stream_config.json")

# Client Properties giả lập Discord Desktop Client Windows
SUPER_PROPS = {
    "os": "Windows",
    "browser": "Discord Client",
    "release_channel": "stable",
    "client_version": "1.0.9175",
    "os_version": "10.0.22631",
    "os_arch": "x64",
    "system_locale": "vi-VN",
    "client_build_number": 344815,
    "native_build_number": 56214,
}
SUPER_PROPS_B64 = base64.b64encode(json.dumps(SUPER_PROPS, separators=(",", ":")).encode("utf-8")).decode("utf-8")
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) discord/1.0.9175 Chrome/128.0.6613.186 Electron/32.2.2 Safari/537.36"

# App ID chuẩn của Lunar Client (Icon trăng khuyết)
LUNAR_CLIENT_APP_ID = "443472046031110144"


# =============================================================================
# XỬ LÝ ĐỌC / GHI FILE CONFIG (config/rpc_config.json)
# =============================================================================
def clean_discord_token(raw: str) -> str:
    """Lọc sạch token nếu dán thừa nháy kép hoặc khoảng trắng."""
    s = raw.strip().strip('"').strip("'").strip()
    prefixes = ["token của bạn:", "token:", "bearer ", "bot "]
    for p in prefixes:
        idx = s.lower().find(p)
        if idx != -1:
            s = s[idx + len(p):].strip().strip('"').strip("'").strip()

    m = re.search(r"[a-zA-Z0-9_.-]{50,110}", s)
    if m:
        return m.group(0).strip('"').strip("'")
    return s


async def refresh_discord_attachment_urls(urls: List[str], token: str) -> Dict[str, str]:
    """
    Tự động gọi Discord API /attachments/refresh-urls để gia hạn chữ ký HMAC
    cho các link ảnh Discord Attachment khi sắp hết hạn hoặc đã hết hạn.
    """
    if not urls or not token:
        return {}

    raw_urls = []
    for u in urls:
        if not u:
            continue
        clean_u = str(u).strip().strip('"\'')
        if clean_u.startswith("mp:attachments/"):
            clean_u = "https://cdn.discordapp.com/" + clean_u[3:]
        elif clean_u.startswith("attachments/"):
            clean_u = "https://cdn.discordapp.com/" + clean_u
        if "discordapp.com/attachments/" in clean_u or "discordapp.net/attachments/" in clean_u:
            raw_urls.append(clean_u)

    if not raw_urls:
        return {}

    endpoint = "https://discord.com/api/v10/attachments/refresh-urls"
    auth_header = token if not token.startswith("Bot ") and not token.startswith("Bearer ") else token
    headers = {
        "Authorization": auth_header,
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }

    mapping = {}
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for chunk_start in range(0, len(raw_urls), 50):
                batch = raw_urls[chunk_start:chunk_start + 50]
                async with session.post(endpoint, json={"attachment_urls": batch}, headers=headers) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        for item in data.get("refreshed_urls", []):
                            orig = item.get("original")
                            refreshed = item.get("refreshed")
                            if orig and refreshed:
                                mapping[orig] = refreshed
    except Exception as e:
        pass

    return mapping


IMAGE_CACHE_PATH = os.path.join(BASE_DIR, "config", "image_cache.json")
_image_cache: Dict[str, str] = {}


def load_image_cache():
    global _image_cache
    if os.path.exists(IMAGE_CACHE_PATH):
        try:
            with open(IMAGE_CACHE_PATH, "r", encoding="utf-8") as f:
                _image_cache = json.load(f)
        except Exception:
            _image_cache = {}


def save_image_cache():
    try:
        os.makedirs(os.path.dirname(IMAGE_CACHE_PATH), exist_ok=True)
        with open(IMAGE_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(_image_cache, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


load_image_cache()


async def auto_convert_direct_link_to_discord(url: str, bot: Optional[commands.Bot] = None) -> str:
    """
    Tự động chuyển đổi Direct Link ảnh bên ngoài (postimg, imgur, ezgif...)
    thành URL Discord Attachment có chữ ký HMAC hợp lệ.
    Nếu đã có trong cache thì trả về ngay lập tức.
    """
    if not url or not str(url).startswith(("http://", "https://")):
        return url

    # Nếu đã là link Discord attachment thì không cần convert
    if "cdn.discordapp.com/attachments/" in url or "media.discordapp.net/attachments/" in url:
        return url

    load_image_cache()
    cached = _image_cache.get(url)
    if cached and ("cdn.discordapp.com/attachments/" in cached or "media.discordapp.net/attachments/" in cached):
        return cached

    try:
        import ssl
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        timeout = aiohttp.ClientTimeout(total=15)

        # 1. Tải ảnh từ direct link
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ssl_ctx), timeout=timeout) as s:
            async with s.get(url, headers=headers) as r:
                if r.status != 200:
                    return url
                img_bytes = await r.read()
                content_type = r.headers.get("Content-Type", "image/png").split(";")[0].strip()

        # 2. Lấy Bot Token
        token = ""
        if bot and hasattr(bot, "http") and hasattr(bot.http, "token"):
            token = bot.http.token
        if not token:
            token = os.getenv("DISCORD_TOKEN", "")

        if not token:
            return url

        bot_headers = {"Authorization": f"Bot {token}", "User-Agent": "DiscordBot"}
        target_channel_id = None

        # 3. Tìm kênh text để upload
        if bot and hasattr(bot, "guilds"):
            for g in bot.guilds:
                for ch in getattr(g, "text_channels", []):
                    perms = ch.permissions_for(g.me) if hasattr(ch, "permissions_for") and g.me else None
                    if perms and perms.send_messages and perms.attach_files:
                        target_channel_id = str(ch.id)
                        break
                if target_channel_id:
                    break

        if not target_channel_id:
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get("https://discord.com/api/v10/users/@me/guilds", headers=bot_headers) as gr:
                    if gr.status == 200:
                        guilds = await gr.json()
                        if guilds:
                            g_id = guilds[0]["id"]
                            async with s.get(f"https://discord.com/api/v10/guilds/{g_id}/channels", headers=bot_headers) as cr:
                                if cr.status == 200:
                                    chs = await cr.json()
                                    text_chs = [c for c in chs if c.get("type") == 0]
                                    if text_chs:
                                        target_channel_id = str(text_chs[0]["id"])

        if not target_channel_id:
            return url

        # 4. Upload ảnh lên kênh Discord
        ext = "gif" if "gif" in content_type.lower() or ".gif" in url.lower() else "png"
        form = aiohttp.FormData()
        form.add_field("files[0]", img_bytes, filename=f"rpc_asset.{ext}", content_type=content_type)
        form.add_field("payload_json", json.dumps({"content": "🖼️ [RPC Auto-Asset Upload Cache]"}))

        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.post(f"https://discord.com/api/v10/channels/{target_channel_id}/messages", headers=bot_headers, data=form) as post_r:
                if post_r.status in [200, 201]:
                    res = await post_r.json()
                    atts = res.get("attachments", [])
                    if atts:
                        cdn_url = atts[0]["url"]
                        _image_cache[url] = cdn_url
                        save_image_cache()
                        print(f"✨ [RPC ASSET CONVERTER] Đã tự động chuyển đổi direct link '{url}' ➔ '{cdn_url}'!")
                        return cdn_url
    except Exception as e:
        print(f"⚠️ [RPC ASSET CONVERTER] Không thể chuyển đổi link '{url}': {e}")

    return url


def resolve_image_asset(img_url: str) -> str:
    """
    Chuyển đổi link ảnh thành định dạng asset hợp lệ cho Discord Presence Gateway:
    - Link Discord Attachment: cdn.discordapp.com/attachments/... hoặc media.discordapp.net/attachments/...
      -> Bắt buộc chuyển thành: mp:attachments/... (giữ nguyên chữ ký HMAC ?ex=...&is=...&hm=...)
    - Đã có tiền tố mp: -> Giữ nguyên.
    - Nếu link đã có trong cache Discord CDN: dùng link cache và chuyển thành mp:attachments/...
    - Chuỗi asset key Developer Portal hoặc chuỗi khác -> Giữ nguyên.
    """
    if not img_url:
        return ""

    s = str(img_url).strip().strip('"').strip("'").strip()
    if not s:
        return ""

    if s.startswith("mp:"):
        return s

    # Kiểm tra trong cache xem link này đã được upload lên Discord CDN chưa
    cached = _image_cache.get(s)
    if cached:
        s = cached

    # Regex bắt tất cả các dạng link Discord attachment:
    m = re.search(r"(?:https?://)?(?:cdn\.discordapp\.com|media\.discordapp\.net)/attachments/(.+)", s, flags=re.I)
    if m:
        path = m.group(1).lstrip("/").rstrip("&")
        return f"mp:attachments/{path}"

    if s.lower().startswith("attachments/"):
        return f"mp:{s.rstrip('&')}"

    return s


def to_rotatable_list(val: Any) -> List[Any]:
    """Tự động phân tách nếu là list, tuple hoặc chuỗi phân tách bằng ký tự | hoặc xuống dòng."""
    if isinstance(val, (list, tuple)):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        if "|" in val:
            parts = [p.strip() for p in val.split("|") if p.strip()]
            if len(parts) > 1:
                return parts
        if "\n" in val:
            parts = [p.strip() for p in val.split("\n") if p.strip()]
            if len(parts) > 1:
                return parts
    return [str(val).strip()] if val is not None and str(val).strip() else []


def get_default_photo_activities() -> List[Dict[str, Any]]:
    """Trả về 3 hoạt động mặc định giống hệt ảnh đính kèm của người dùng."""
    return [
        {
            "name": "PlayStation 5",
            "platform": "ps5",
            "type": 0,
            "details": "",
            "state": "",
            "enable_timer": True,
            "large_image": "",
            "large_text": "",
            "small_image": "",
            "small_text": "",
            "buttons": [
                {"label": "Xem", "url": "https://discord.gg"},
                {"label": "Xem", "url": "https://discord.gg"}
            ]
        },
        {
            "name": "Meta Quest VR",
            "platform": "oculus",
            "type": 0,
            "details": "",
            "state": "",
            "enable_timer": True,
            "large_image": "",
            "large_text": "",
            "small_image": "",
            "small_text": "",
            "buttons": [
                {"label": "Xem", "url": "https://discord.gg"},
                {"label": "Xem", "url": "https://discord.gg"}
            ]
        },
        {
            "name": "Lunar Client",
            "platform": "desktop",
            "application_id": LUNAR_CLIENT_APP_ID,
            "type": 0,
            "details": "",
            "state": "",
            "enable_timer": True,
            "large_image": "",
            "large_text": "",
            "small_image": "",
            "small_text": "",
            "buttons": [
                {"label": "Xem", "url": "https://discord.gg"},
                {"label": "Xem", "url": "https://discord.gg"}
            ]
        }
    ]


def ensure_config_file_exists():
    """Tạo sẵn file config/rpc_config.json nếu chưa có."""
    config_dir = os.path.dirname(CONFIG_PATH)
    if not os.path.exists(config_dir):
        os.makedirs(config_dir, exist_ok=True)

    if not os.path.exists(CONFIG_PATH):
        sample_data = [
            {
                "_huong_dan": "Tài khoản 1: Điền user_token của bạn, chỉnh sửa thông tin tùy ý. Hỗ trợ online_forever: true.",
                "enabled": True,
                "online_forever": True,
                "user_token": "THAY_USER_TOKEN_CỦA_BẠN_VÀO_ĐÂY",
                "status": "online",
                "activities": get_default_photo_activities()
            }
        ]
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(sample_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"⚠️ [RPC CONFIG] Không thể tạo file mẫu: {e}")


def parse_multi_json(raw_text: str) -> List[Dict[str, Any]]:
    """
    Phân tích cấu hình cực kỳ linh hoạt & thông minh:
    - Định dạng mảng chuẩn: [ { "user_token": ... }, { ... } ]
    - Định dạng bọc accounts: { "accounts": [ { ... }, { ... } ] }
    - Định dạng 1 tài khoản đơn lẻ: { "user_token": ... }
    - Đặc biệt: Tự động tách khi người dùng dán 2 khối JSON { ... } { ... } nối tiếp nhau
      mà không bị lỗi cú pháp JSONDecodeError: Extra data!
    """
    trimmed = (raw_text or "").strip()
    if not trimmed:
        return []

    decoder = json.JSONDecoder()
    idx = 0
    raw_results: List[Any] = []

    while idx < len(trimmed):
        while idx < len(trimmed) and trimmed[idx].isspace():
            idx += 1
        if idx >= len(trimmed):
            break
        try:
            obj, end = decoder.raw_decode(trimmed, idx)
            if isinstance(obj, list):
                raw_results.extend(obj)
            elif isinstance(obj, dict):
                if "accounts" in obj and isinstance(obj["accounts"], list):
                    raw_results.extend(obj["accounts"])
                else:
                    raw_results.append(obj)
            idx = end
        except Exception as e:
            print(f"⚠️ [RPC CONFIG] Cảnh báo cú pháp JSON tại ký tự {idx}: {e}")
            break

    cleaned_accounts: List[Dict[str, Any]] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue

        raw_tok = str(item.get("user_token") or item.get("token") or item.get("DISCORD_TOKEN") or "")
        token = clean_discord_token(raw_tok)
        status = str(item.get("status", "online")).lower().strip() or "online"
        enabled = bool(item.get("enabled", True))
        online_forever = bool(item.get("online_forever", item.get("onlineForever", True)))
        device_type = str(item.get("deviceType") or item.get("device_type") or "desktop").lower().strip()
        acts = item.get("activities", [])
        if not isinstance(acts, list):
            acts = []

        # Tương thích ngược & tự động nạp cấu hình chuẩn từ Kyrus Controller V2 (dynamicRPC)
        if "dynamicRPC" in item and isinstance(item["dynamicRPC"], dict) and not acts:
            drpc = item["dynamicRPC"]
            drpc_interval = max(5, int(item.get("dynamicRPCIntervalSeconds") or item.get("rotate_interval") or 15))
            acts.append({
                "name": drpc.get("activityNames") or drpc.get("name") or "Custom Activity",
                "type": drpc.get("type", 0),
                "details": drpc.get("details", []),
                "state": drpc.get("states") or drpc.get("state", []),
                "large_image": drpc.get("largeImages") or drpc.get("largeImage", ""),
                "large_text": drpc.get("largeTexts") or drpc.get("largeText", ""),
                "small_image": drpc.get("smallImages") or drpc.get("smallImage", ""),
                "small_text": drpc.get("smallTexts") or drpc.get("smallText", ""),
                "enable_timer": bool(drpc.get("timerEnabled", True)),
                "start_timestamp": drpc.get("startTimestamp"),
                "end_timestamp": drpc.get("endTimestamp"),
                "button1Label": drpc.get("button1Label"),
                "button1URL": drpc.get("button1URL"),
                "button2Label": drpc.get("button2Label"),
                "button2URL": drpc.get("button2URL"),
                "rotate_interval": drpc_interval
            })
        elif not acts and (item.get("name") or item.get("details") or item.get("largeImage") or item.get("large_image")):
            acts.append({
                "name": item.get("name", "Custom Activity"),
                "type": item.get("type", 0),
                "details": item.get("details", ""),
                "state": item.get("state", ""),
                "large_image": item.get("largeImage") or item.get("large_image", ""),
                "large_text": item.get("largeText") or item.get("large_text", ""),
                "small_image": item.get("smallImage") or item.get("small_image", ""),
                "small_text": item.get("smallText") or item.get("small_text", ""),
                "enable_timer": bool(item.get("timerEnabled", True)),
                "start_timestamp": item.get("startTimestamp"),
                "end_timestamp": item.get("endTimestamp"),
                "button1Label": item.get("button1Label"),
                "button1URL": item.get("button1URL"),
                "button2Label": item.get("button2Label"),
                "button2URL": item.get("button2URL")
            })

        cleaned_accounts.append({
            "enabled": enabled,
            "online_forever": online_forever,
            "device_type": device_type,
            "user_token": token,
            "status": status,
            "custom_status": item.get("custom_status"),
            "custom_status_emoji": item.get("custom_status_emoji"),
            "activities": acts,
            "rotate_activities": bool(item.get("rotate_activities", False)),
            "rotate_interval": max(5, int(item.get("dynamicRPCIntervalSeconds") or item.get("rotate_interval") or 15)),
            "_huong_dan": item.get("_huong_dan", "")
        })

    return cleaned_accounts


def load_rpc_config() -> List[Dict[str, Any]]:
    """Tải danh sách cấu hình của tất cả tài khoản từ file config/rpc_config.json."""
    ensure_config_file_exists()
    accounts: List[Dict[str, Any]] = []

    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                content = f.read()
            accounts = parse_multi_json(content)
        except Exception as e:
            print(f"⚠️ [RPC CONFIG] Lỗi đọc file {CONFIG_PATH}: {e}")

    # Fallback nếu không có tài khoản nào từ file
    if not accounts:
        env_token = os.getenv("RPC_USER_TOKEN", "").strip()
        default_acc = {
            "enabled": True,
            "online_forever": True,
            "user_token": clean_discord_token(env_token) if env_token else "",
            "status": "online",
            "activities": get_default_photo_activities(),
            "_huong_dan": "Tài khoản mặc định."
        }
        accounts.append(default_acc)

    return accounts


def save_rpc_config(enabled: Optional[bool] = None, status: Optional[str] = None, online_forever: Optional[bool] = None):
    """Lưu thay đổi trạng thái enabled, status hoặc online_forever cho toàn bộ tài khoản trong file."""
    ensure_config_file_exists()
    try:
        accounts = load_rpc_config()
        for acc in accounts:
            if enabled is not None:
                acc["enabled"] = enabled
            if status is not None:
                acc["status"] = status
            if online_forever is not None:
                acc["online_forever"] = online_forever

        to_save = accounts if len(accounts) > 1 else accounts[0]
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(to_save, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ [RPC CONFIG] Lỗi ghi file {CONFIG_PATH}: {e}")


def update_account_activities(account_index: int, activities: List[Dict[str, Any]], token: str = ""):
    """Cập nhật activities (chữ ký ảnh CDN mới) cho một tài khoản cụ thể trong file config."""
    ensure_config_file_exists()
    try:
        raw_text = ""
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                raw_text = f.read()
        accounts = parse_multi_json(raw_text)
        if not accounts:
            return

        target_idx = None
        if token:
            clean_tok = clean_discord_token(token)
            for i, acc in enumerate(accounts):
                if clean_discord_token(acc.get("user_token", "")) == clean_tok:
                    target_idx = i
                    break

        if target_idx is None and 1 <= account_index <= len(accounts):
            target_idx = account_index - 1

        if target_idx is not None and target_idx < len(accounts):
            accounts[target_idx]["activities"] = activities
            to_save = accounts if len(accounts) > 1 else accounts[0]
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(to_save, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ [RPC CONFIG] Lỗi cập nhật activities cho tài khoản #{account_index}: {e}")


def load_stream_config() -> Dict[str, Any]:
    """Tải cấu hình tính năng cày Badge Live Stream từ config/stream_config.json."""
    if os.path.exists(STREAM_CONFIG_PATH):
        try:
            with open(STREAM_CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "enabled": False,
        "voice_channel_id": "",
        "guild_id": "",
        "streamer_account_index": 1,
        "viewer_account_index": 2
    }


def save_stream_config(enabled: Optional[bool] = None, voice_channel_id: Optional[str] = None, guild_id: Optional[str] = None):
    """Lưu cấu hình cày Badge Live Stream vào config/stream_config.json."""
    cfg = load_stream_config()
    if enabled is not None:
        cfg["enabled"] = enabled
    if voice_channel_id is not None:
        cfg["voice_channel_id"] = str(voice_channel_id).strip()
    if guild_id is not None:
        cfg["guild_id"] = str(guild_id).strip()
    try:
        os.makedirs(os.path.dirname(STREAM_CONFIG_PATH), exist_ok=True)
        with open(STREAM_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ [STREAM CONFIG] Lỗi lưu file {STREAM_CONFIG_PATH}: {e}")


async def fetch_guild_id_from_channel(channel_id: str, bot: Optional[commands.Bot], token: str = "") -> Optional[str]:
    """Tìm guild_id của một channel_id thông qua bot cache hoặc Discord API."""
    if not channel_id or not str(channel_id).isdigit():
        return None

    c_id = int(channel_id)
    # 1. Thử lấy từ bot cache nếu bot có tham gia server
    if bot:
        ch = bot.get_channel(c_id)
        if ch and hasattr(ch, "guild") and ch.guild:
            return str(ch.guild.id)

    # 2. Gọi Discord REST API /channels/{channel_id}
    headers = {"User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = token
    elif bot and hasattr(bot, "http") and hasattr(bot.http, "token"):
        headers["Authorization"] = f"Bot {bot.http.token}"

    try:
        timeout = aiohttp.ClientTimeout(total=8)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"https://discord.com/api/v10/channels/{channel_id}", headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    g_id = data.get("guild_id")
                    if g_id:
                        return str(g_id)
    except Exception as e:
        print(f"⚠️ [STREAM GRINDER] Không thể lấy thông tin phòng voice {channel_id}: {e}")

    return None


# =============================================================================
# DỊCH VỤ KẾT NỐI WEBSOCKET GATEWAY DISCORD CHO USER ACCOUNT (24/7 HOST ENGINE)
# =============================================================================
class CustomRPCService:
    """Quản lý luồng WebSocket kết nối trực tiếp Discord Gateway chạy ngầm 24/7 cho 1 User Account."""
    def __init__(self, bot: Optional[commands.Bot], account_index: int = 1):
        self.bot = bot
        self.account_index = account_index
        self.session: Optional[aiohttp.ClientSession] = None
        self.ws: Optional[aiohttp.ClientWebSocketResponse] = None

        self.token: str = ""
        self.status: str = "online"
        self.activities: List[Dict[str, Any]] = []
        self.online_forever: bool = True
        self.keepalive_interval: int = 35
        self.last_presence_send: float = 0.0
        self.consecutive_missed_acks: int = 0

        self.is_running: bool = False
        self.is_connected: bool = False
        self.user_data: Optional[Dict[str, Any]] = None
        self.connected_at: Optional[float] = None
        self.last_error: str = ""

        # Trạng thái Voice Channel & Live Streaming (Cày Badge Stream)
        self.active_voice_guild_id: Optional[str] = None
        self.active_voice_channel_id: Optional[str] = None
        self.is_streaming: bool = False
        self.is_watching_stream: bool = False
        self.active_stream_key: Optional[str] = None
        self.target_stream_key: Optional[str] = None

        self.sequence: Optional[int] = None
        self.session_id: Optional[str] = None
        self.resume_gateway_url: Optional[str] = None
        self.last_heartbeat_ack: bool = True

        self.main_task: Optional[asyncio.Task] = None
        self.heartbeat_task: Optional[asyncio.Task] = None
        self.refresh_task: Optional[asyncio.Task] = None
        self.online_forever_task: Optional[asyncio.Task] = None
        self.rotator_task: Optional[asyncio.Task] = None
        self.rotator_step: int = 0
        self.device_type: str = "desktop"
        self.account_raw_config: Dict[str, Any] = {}
        self._send_lock = asyncio.Lock()

    def get_user_id(self) -> str:
        """Lấy Discord User ID từ user_data hoặc giải mã từ User Token (Base64)."""
        if self.user_data and self.user_data.get("id"):
            return str(self.user_data["id"])
        if self.token:
            parts = self.token.split(".")
            if parts and parts[0]:
                try:
                    p = parts[0]
                    padding = 4 - (len(p) % 4)
                    padded = p + ("=" * (padding % 4))
                    decoded = base64.b64decode(padded).decode("utf-8")
                    if decoded.isdigit():
                        return decoded
                except Exception:
                    pass
        return ""

    def set_config(self, token: str, status: str, activities: List[Dict[str, Any]], online_forever: bool = True, raw_account: Optional[Dict[str, Any]] = None):
        self.token = token
        self.status = status
        self.activities = activities
        self.online_forever = online_forever
        self.account_raw_config = raw_account or {}
        self.device_type = str(self.account_raw_config.get("device_type") or self.account_raw_config.get("deviceType") or "desktop").lower().strip()

    def get_rotation_info(self) -> Tuple[bool, int]:
        """Kiểm tra xem tài khoản có bật tính năng xoay vòng text/hoạt động hay không và lấy chu kỳ xoay (giây)."""
        acc_cfg = getattr(self, "account_raw_config", {})
        rotate_interval = 15
        has_rot = False

        # Nếu có từ 2 hoạt động trở lên trong activities -> tự động bật xoay vòng
        if len(self.activities) > 1:
            has_rot = True

        if acc_cfg.get("rotate_activities"):
            has_rot = True
            try:
                rotate_interval = max(5, int(acc_cfg.get("dynamicRPCIntervalSeconds") or acc_cfg.get("rotate_interval", 15)))
            except Exception:
                pass

        # Kiểm tra custom_status ở cấp tài khoản
        cs_val = acc_cfg.get("custom_status")
        if len(to_rotatable_list(cs_val)) > 1:
            has_rot = True

        acc_interval = acc_cfg.get("dynamicRPCIntervalSeconds") or acc_cfg.get("rotate_interval")
        if acc_interval:
            try:
                rotate_interval = max(5, int(acc_interval))
            except Exception:
                pass

        for act in self.activities:
            if not isinstance(act, dict):
                continue
            if act.get("enable_rotate"):
                has_rot = True
            act_interval = act.get("dynamicRPCIntervalSeconds") or act.get("rotate_interval")
            if act_interval:
                try:
                    rotate_interval = max(5, int(act_interval))
                except Exception:
                    pass
            for key in [
                "name", "details", "state", "custom_status",
                "large_text", "small_text", "large_image", "small_image",
                "activityNames", "activity_names", "states", "largeImages", "largeTexts", "smallImages", "smallTexts"
            ]:
                val = act.get(key)
                if len(to_rotatable_list(val)) > 1:
                    has_rot = True

        return has_rot, rotate_interval

    def get_gateway_url(self) -> str:
        """Đảm bảo Gateway URL có đầy đủ query string ?v=10&encoding=json kể cả khi resume."""
        url = self.resume_gateway_url or GATEWAY_WSS
        if "?" not in url:
            url = url.rstrip("/") + "/?v=10&encoding=json"
        return url

    async def join_voice_channel(self, guild_id: str, channel_id: str, mute: bool = False, deaf: bool = False) -> bool:
        """Tham gia vào một kênh Voice Channel qua Discord Gateway Opcode 4."""
        if not self.ws or self.ws.closed:
            return False
        payload = {
            "op": 4,
            "d": {
                "guild_id": str(guild_id),
                "channel_id": str(channel_id),
                "self_mute": mute,
                "self_deaf": deaf,
                "self_video": False,
            }
        }
        async with self._send_lock:
            await self.ws.send_json(payload)
        self.active_voice_guild_id = str(guild_id)
        self.active_voice_channel_id = str(channel_id)
        print(f"🎙️ [CUSTOM RPC - ACC #{self.account_index}] Đã vào phòng Voice (Guild: {guild_id}, Kênh: {channel_id})")
        return True

    async def leave_voice_channel(self):
        """Rời khỏi phòng Voice hiện tại qua Gateway Opcode 4."""
        if self.active_voice_guild_id and self.ws and not self.ws.closed:
            payload = {
                "op": 4,
                "d": {
                    "guild_id": str(self.active_voice_guild_id),
                    "channel_id": None,
                    "self_mute": False,
                    "self_deaf": False,
                    "self_video": False,
                }
            }
            try:
                async with self._send_lock:
                    await self.ws.send_json(payload)
            except Exception:
                pass
            print(f"🚪 [CUSTOM RPC - ACC #{self.account_index}] Đã rời khỏi phòng Voice.")
        self.active_voice_guild_id = None
        self.active_voice_channel_id = None

    async def start_stream(self, guild_id: str, channel_id: str) -> Optional[str]:
        """Bắt đầu phát sóng Go Live stream trong phòng Voice qua Opcode 18 + Opcode 22."""
        # 1. Tham gia phòng voice trước
        await self.join_voice_channel(guild_id, channel_id, mute=False, deaf=False)
        await asyncio.sleep(1.5)

        # 2. Gửi Opcode 18 (STREAM_CREATE)
        payload_create = {
            "op": 18,
            "d": {
                "type": "guild",
                "guild_id": str(guild_id),
                "channel_id": str(channel_id),
                "preferred_region": None,
            }
        }
        async with self._send_lock:
            if self.ws and not self.ws.closed:
                await self.ws.send_json(payload_create)

        await asyncio.sleep(1.0)
        u_id = self.user_data.get("id", "") if self.user_data else ""
        stream_key = f"guild:{guild_id}:{channel_id}:{u_id}"
        self.active_stream_key = stream_key
        self.is_streaming = True

        # 3. Gửi Opcode 22 (STREAM_SET_PAUSED: false) để bắt đầu truyền tín hiệu Live
        payload_unpause = {
            "op": 22,
            "d": {
                "stream_key": stream_key,
                "paused": False,
            }
        }
        async with self._send_lock:
            if self.ws and not self.ws.closed:
                await self.ws.send_json(payload_unpause)

        print(f"🔴 [CUSTOM RPC - ACC #{self.account_index}] ĐÃ BẮT ĐẦU GO LIVE STREAM TRONG PHÒNG {channel_id} (StreamKey: {stream_key})!")
        return stream_key

    async def watch_stream(self, guild_id: str, channel_id: str, stream_key: str) -> bool:
        """Tham gia phòng voice và xem Live Stream của tài khoản khác qua Opcode 20."""
        # 1. Tham gia phòng voice với chế độ mute mic
        await self.join_voice_channel(guild_id, channel_id, mute=True, deaf=False)
        await asyncio.sleep(1.5)

        # 2. Gửi Opcode 20 (STREAM_WATCH)
        payload = {
            "op": 20,
            "d": {
                "stream_key": stream_key,
            }
        }
        async with self._send_lock:
            if self.ws and not self.ws.closed:
                await self.ws.send_json(payload)

        self.target_stream_key = stream_key
        self.is_watching_stream = True
        print(f"👁️ [CUSTOM RPC - ACC #{self.account_index}] ĐÃ VÀO XEM LIVE STREAM TRONG PHÒNG {channel_id} (StreamKey: {stream_key})!")
        return True

    async def stop_stream(self):
        """Dừng phát sóng hoặc dừng xem live stream và rời phòng voice."""
        if self.is_streaming and self.active_stream_key and self.ws and not self.ws.closed:
            # Opcode 19 (STREAM_DELETE)
            payload = {
                "op": 19,
                "d": {
                    "stream_key": self.active_stream_key,
                }
            }
            try:
                async with self._send_lock:
                    await self.ws.send_json(payload)
            except Exception:
                pass
            print(f"⏹️ [CUSTOM RPC - ACC #{self.account_index}] Đã xóa phiên Live Stream.")

        self.is_streaming = False
        self.active_stream_key = None
        self.is_watching_stream = False
        self.target_stream_key = None
        await self.leave_voice_channel()

    async def send_stream_ping(self):
        """Gửi gói tin Opcode 21 (STREAM_PING) để duy trì luồng phát sóng / xem trực tiếp."""
        key = self.active_stream_key or self.target_stream_key
        if key and self.ws and not self.ws.closed:
            try:
                async with self._send_lock:
                    await self.ws.send_json({"op": 21, "d": {"stream_key": key}})
            except Exception:
                pass

    async def _reconnect_stream(self):
        """Khôi phục lại luồng Go Live sau khi Gateway reconnect."""
        await asyncio.sleep(2.0)
        if self.is_connected and self.active_voice_guild_id and self.active_voice_channel_id:
            try:
                print(f"🔄 [CUSTOM RPC - ACC #{self.account_index}] Đang tự động khôi phục Go Live Stream...")
                await self.start_stream(self.active_voice_guild_id, self.active_voice_channel_id)
            except Exception as e:
                print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] Lỗi khôi phục Go Live: {e}")

    async def _reconnect_watch(self):
        """Khôi phục lại luồng xem stream sau khi Gateway reconnect."""
        await asyncio.sleep(3.0)
        if self.is_connected and self.active_voice_guild_id and self.active_voice_channel_id and self.target_stream_key:
            try:
                print(f"🔄 [CUSTOM RPC - ACC #{self.account_index}] Đang tự động khôi phục Xem Stream...")
                await self.watch_stream(self.active_voice_guild_id, self.active_voice_channel_id, self.target_stream_key)
            except Exception as e:
                print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] Lỗi khôi phục Xem Stream: {e}")

    def format_gateway_activities(self) -> List[Dict[str, Any]]:
        """Chuyển đổi danh sách config hoạt động thành đúng cấu trúc Gateway Opcode 3 (Hỗ trợ Text Rotator)."""
        now_ms = int(time.time() * 1000)
        formatted = []

        step = getattr(self, "rotator_step", 0)
        acc_cfg = getattr(self, "account_raw_config", {})

        def resolve_rotated(val: Any) -> Any:
            """Nếu giá trị là danh sách hoặc chuỗi phân tách bằng |, lấy phần tử theo chu kỳ rotator_step."""
            lst = to_rotatable_list(val)
            if not lst:
                return ""
            return lst[step % len(lst)]

        # 1. Hỗ trợ Custom Status (Dòng chữ trạng thái cá nhân dưới avatar/username) ở cấp tài khoản
        # Cho phép cấu hình danh sách: "custom_status": ["Anh Yeu Em", "Đang Code", "Gia Hoài Pro"]
        cs_val = acc_cfg.get("custom_status")
        if cs_val:
            cs_text = resolve_rotated(cs_val)
            if cs_text:
                cs_item: Dict[str, Any] = {
                    "name": "Custom Status",
                    "type": 4,
                    "state": str(cs_text).strip(),
                    "id": "custom",
                }
                cs_emoji = resolve_rotated(acc_cfg.get("custom_status_emoji"))
                if cs_emoji:
                    if isinstance(cs_emoji, str) and cs_emoji.strip():
                        cs_item["emoji"] = {"name": cs_emoji.strip()}
                    elif isinstance(cs_emoji, dict):
                        cs_item["emoji"] = cs_emoji
                formatted.append(cs_item)

        # 2. Xử lý các hoạt động Rich Presence (Type 0: Playing, Type 2: Listening, Type 3: Watching...)
        # Nếu bật xoay vòng giữa các hoạt động (rotate_activities: true)
        acts_to_process = self.activities
        if acc_cfg.get("rotate_activities") and len(self.activities) > 1:
            acts_to_process = [self.activities[step % len(self.activities)]]

        for idx, raw_act in enumerate(acts_to_process):
            if not isinstance(raw_act, dict):
                continue
            act = {}
            for k, v in raw_act.items():
                if k == "buttons":
                    if isinstance(v, list) and v and isinstance(v[0], list):
                        act[k] = v[step % len(v)]
                    else:
                        act[k] = v
                else:
                    act[k] = resolve_rotated(v)

            # Chuẩn hóa tên và loại hoạt động (Hỗ trợ cả Kyrus Controller V2)
            name = act.get("name") or act.get("activityNames") or act.get("activity_names") or f"Activity {idx + 1}"
            raw_type = act.get("type", 0)
            if isinstance(raw_type, str):
                type_map = {
                    "playing": 0, "stream": 1, "streaming": 1,
                    "listening": 2, "watching": 3, "custom": 4, "competing": 5
                }
                act_type = type_map.get(raw_type.lower().strip(), 0)
            else:
                try:
                    act_type = int(raw_type)
                    if act_type not in [0, 1, 2, 3, 4, 5]:
                        act_type = 0
                except Exception:
                    act_type = 0

            # 4: Custom Status (Text hiển thị trên Header Profile ngay dưới Avatar/Username)
            if act_type == 4:
                if any(x.get("type") == 4 for x in formatted):
                    continue  # Discord chỉ cho phép tối đa 1 Custom Status
                custom_text = str(act.get("state") or act.get("details") or act.get("name") or act.get("custom_status") or "").strip()
                item: Dict[str, Any] = {
                    "name": "Custom Status",
                    "type": 4,
                    "state": custom_text,
                    "id": "custom",
                }
                emoji_val = act.get("emoji")
                if emoji_val:
                    if isinstance(emoji_val, str) and emoji_val.strip():
                        item["emoji"] = {"name": emoji_val.strip()}
                    elif isinstance(emoji_val, dict):
                        item["emoji"] = emoji_val
                formatted.append(item)
                continue

            item: Dict[str, Any] = {
                "name": str(name),
                "type": act_type,
                "flags": 0,
                "created_at": now_ms,
            }

            platform = str(act.get("platform", "")).lower().strip()
            if platform in ["ps5", "ps4", "oculus", "samsung", "xbox", "desktop", "embedded"]:
                item["platform"] = platform

            # Gán Application ID: Ưu tiên app_id cấu hình riêng (như Lunar Client),
            # nếu không có thì gán User ID của tài khoản hiện tại giống chuẩn Kyrus Controller & discord.js-selfbot
            app_id = act.get("application_id")
            if not app_id:
                app_id = self.get_user_id()
            if app_id:
                item["application_id"] = str(app_id)

            details = act.get("details", "")
            if details:
                item["details"] = str(details)

            state = act.get("state") or act.get("states") or ""
            if state:
                item["state"] = str(state)

            if act.get("enable_timer", True):
                ts = {}
                # 1. Hỗ trợ đếm ngược (Countdown) nếu có countdown_minutes hoặc end_timestamp
                end_ts = act.get("end_timestamp") or act.get("endTimestamp")
                countdown_mins = act.get("countdown_minutes")
                if countdown_mins and isinstance(countdown_mins, (int, float)):
                    end_ts = now_ms + int(countdown_mins * 60 * 1000)
                elif isinstance(end_ts, (int, float)) and end_ts < 10000000000:
                    end_ts = int(end_ts * 1000)

                if end_ts:
                    ts["end"] = int(end_ts)

                # 2. Hỗ trợ đếm xuôi (Elapsed): tự động tính lùi nếu có elapsed_hours hoặc elapsed_minutes
                start_ts = act.get("start_timestamp") or act.get("startTimestamp")
                elapsed_hours = act.get("elapsed_hours")
                elapsed_mins = act.get("elapsed_minutes")

                if elapsed_hours and isinstance(elapsed_hours, (int, float)):
                    start_ts = now_ms - int(elapsed_hours * 3600 * 1000)
                elif elapsed_mins and isinstance(elapsed_mins, (int, float)):
                    start_ts = now_ms - int(elapsed_mins * 60 * 1000)
                elif isinstance(start_ts, (int, float)):
                    if start_ts < 10000000000:
                        start_ts = int(start_ts * 1000)
                else:
                    if not hasattr(self, "_default_start_ts") or not self._default_start_ts:
                        self._default_start_ts = now_ms
                    start_ts = self._default_start_ts
                    act["start_timestamp"] = start_ts

                if not ts.get("end") or start_ts:
                    ts["start"] = int(start_ts)

                if ts:
                    item["timestamps"] = ts

            # Hỗ trợ Party (Ví dụ: [1, 2] -> hiển thị (1 of 2))
            party = act.get("party")
            if party and isinstance(party, (list, tuple)) and len(party) == 2:
                try:
                    item["party"] = {
                        "id": str(act.get("party_id") or f"hwight_party_{self.account_index}_{idx}"),
                        "size": [int(party[0]), int(party[1])]
                    }
                except Exception:
                    pass
            elif act.get("party_current") is not None and act.get("party_max") is not None:
                try:
                    item["party"] = {
                        "id": str(act.get("party_id") or f"hwight_party_{self.account_index}_{idx}"),
                        "size": [int(act["party_current"]), int(act["party_max"])]
                    }
                except Exception:
                    pass

            # Hỗ trợ cả 2 chuẩn nút bấm: danh sách buttons [...] và Kyrus Controller (button1Label/button1URL)
            valid_btns = []
            buttons = act.get("buttons", [])
            if isinstance(buttons, list):
                for b in buttons:
                    if isinstance(b, dict):
                        lbl = str(b.get("label", "")).strip()
                        u = str(b.get("url", "")).strip()
                        if lbl and u.startswith(("http://", "https://")):
                            valid_btns.append({"label": lbl, "url": u})

            b1_lbl = act.get("button1Label") or act.get("button1_label")
            b1_url = act.get("button1URL") or act.get("button1_url")
            b2_lbl = act.get("button2Label") or act.get("button2_label")
            b2_url = act.get("button2URL") or act.get("button2_url")
            if b1_lbl and b1_url and not any(x["label"] == b1_lbl for x in valid_btns):
                valid_btns.append({"label": str(b1_lbl).strip(), "url": str(b1_url).strip()})
            if b2_lbl and b2_url and len(valid_btns) < 2 and not any(x["label"] == b2_lbl for x in valid_btns):
                valid_btns.append({"label": str(b2_lbl).strip(), "url": str(b2_url).strip()})

            valid_btns = valid_btns[:2]
            if valid_btns:
                item["buttons"] = [b["label"] for b in valid_btns]
                item["metadata"] = {"button_urls": [b["url"] for b in valid_btns]}

            # Hỗ trợ cả large_image / small_image và Kyrus: largeImages / smallImages / largeImage / smallImage
            large_img = act.get("large_image") or act.get("largeImages") or act.get("largeImage")
            large_txt = act.get("large_text") or act.get("largeTexts") or act.get("largeText")
            small_img = act.get("small_image") or act.get("smallImages") or act.get("smallImage")
            small_txt = act.get("small_text") or act.get("smallTexts") or act.get("smallText")

            assets = {}
            if large_img:
                assets["large_image"] = resolve_image_asset(str(large_img))
            if large_txt:
                assets["large_text"] = str(large_txt)
            if small_img:
                assets["small_image"] = resolve_image_asset(str(small_img))
            if small_txt:
                assets["small_text"] = str(small_txt)
            if assets:
                item["assets"] = assets

            formatted.append(item)

        return formatted

    async def _rotator_worker(self):
        """
        Luồng tự động xoay vòng text / hoạt động liên tục (Dynamic Text Rotator):
        - Tự động thay đổi text theo chu kỳ an toàn (mặc định 15s, tối thiểu 5s).
        - Gửi gói tin cập nhật Opcode 3 lên Discord Gateway.
        """
        has_rot, interval = self.get_rotation_info()
        print(f"🔄 [ROTATOR - ACC #{self.account_index}] Khởi động luồng Rotator Worker (has_rot={has_rot}, interval={interval}s, activities_count={len(self.activities)})")
        while self.is_running:
            try:
                has_rot, interval = self.get_rotation_info()
                if not has_rot:
                    await asyncio.sleep(8)
                    continue

                await asyncio.sleep(interval)
                if not self.is_running:
                    break

                if not self.is_connected or not self.ws or self.ws.closed:
                    print(f"⏳ [ROTATOR - ACC #{self.account_index}] Đang chờ kết nối Discord Gateway để gửi lượt đổi chữ...")
                    continue

                self.rotator_step += 1
                acts = self.format_gateway_activities()
                async with self._send_lock:
                    since_val = int(time.time() * 1000) if self.status == "idle" else 0
                    payload = {
                        "op": 3,
                        "d": {
                            "since": since_val,
                            "activities": acts,
                            "status": self.status or "online",
                            "afk": False,
                        }
                    }
                    if self.ws and not self.ws.closed:
                        await self.ws.send_json(payload)
                        self.last_presence_send = time.time()
                        await self.ws.send_json(payload)
                        self.last_presence_send = time.time()

                # Log chi tiết các dòng text đã đổi để dễ theo dõi
                parts = []
                for a in acts:
                    if a.get("type") == 4:
                        parts.append(f"CustomStatus: '{a.get('state', '')}'")
                    else:
                        d_str = a.get("details", "")
                        s_str = a.get("state", "")
                        n_str = a.get("name", "")
                        parts.append(f"Act: '{n_str}' (Details: '{d_str}' | State: '{s_str}')")
                info_str = " + ".join(parts) if parts else "Không có hoạt động"
                print(f"🔄 [ROTATOR - ACC #{self.account_index}] Bước #{self.rotator_step}: {info_str}")
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"⚠️ [ROTATOR - ACC #{self.account_index}] Lỗi rotator: {e}")
                await asyncio.sleep(5)

    async def refresh_assets(self):
        """Tự động gia hạn chữ ký HMAC cho ảnh Discord attachment và tự động convert direct link ảnh ngoài sang Discord CDN."""
        changed_any = False

        # 1. Tự động chuyển đổi các direct link ngoài (postimg.cc, imgur, ezgif...) sang Discord CDN
        for act in self.activities:
            for key in ["large_image", "small_image"]:
                val = act.get(key)
                if not val:
                    continue
                if isinstance(val, (list, tuple)):
                    new_val_list = []
                    for item in val:
                        item_str = str(item).strip()
                        if item_str.startswith(("http://", "https://")) and "discordapp." not in item_str:
                            new_cdn = await auto_convert_direct_link_to_discord(item_str, self.bot)
                            if new_cdn != item_str:
                                item_str = new_cdn
                                changed_any = True
                        new_val_list.append(item_str)
                    act[key] = new_val_list
                else:
                    val_str = str(val).strip()
                    if val_str.startswith(("http://", "https://")) and "discordapp." not in val_str:
                        new_cdn = await auto_convert_direct_link_to_discord(val_str, self.bot)
                        if new_cdn != val_str:
                            act[key] = new_cdn
                            changed_any = True

        if changed_any:
            update_account_activities(self.account_index, self.activities, self.token)

        # 2. Gia hạn chữ ký HMAC cho các link Discord attachment
        urls_to_refresh = []
        for act in self.activities:
            for key in ["large_image", "small_image"]:
                val = act.get(key)
                if not val:
                    continue
                vals = val if isinstance(val, (list, tuple)) else [val]
                for item in vals:
                    val_str = str(item).strip()
                    if "attachments/" in val_str:
                        if val_str.startswith("mp:attachments/"):
                            u = "https://cdn.discordapp.com/" + val_str[3:]
                        elif val_str.startswith("attachments/"):
                            u = "https://cdn.discordapp.com/" + val_str
                        else:
                            m = re.search(r"(?:https?://)?(?:cdn\.discordapp\.com|media\.discordapp\.net)/attachments/(.+)", val_str, flags=re.I)
                            if m:
                                u = f"https://cdn.discordapp.com/attachments/{m.group(1)}"
                            else:
                                u = val_str
                        urls_to_refresh.append(u)

        if not urls_to_refresh:
            return

        token_to_use = self.token
        if not token_to_use and self.bot and hasattr(self.bot, "http") and hasattr(self.bot.http, "token"):
            token_to_use = f"Bot {self.bot.http.token}"

        refreshed_map = await refresh_discord_attachment_urls(urls_to_refresh, token_to_use)
        if refreshed_map:
            changed = False
            for act in self.activities:
                for key in ["large_image", "small_image"]:
                    val = act.get(key)
                    if isinstance(val, list):
                        new_list = []
                        for item in val:
                            item_str = str(item).strip()
                            for orig, new_url in refreshed_map.items():
                                orig_path = orig.split("attachments/")[-1].split("?")[0]
                                if orig_path in item_str:
                                    item_str = new_url
                                    changed = True
                            new_list.append(item_str)
                        act[key] = new_list
                    elif val:
                        val_str = str(val).strip()
                        for orig, new_url in refreshed_map.items():
                            orig_path = orig.split("attachments/")[-1].split("?")[0]
                            if orig_path in val_str:
                                act[key] = new_url
                                changed = True
            if changed:
                update_account_activities(self.account_index, self.activities, self.token)
                print(f"✨ [CUSTOM RPC - ACC #{self.account_index}] Đã tự động cập nhật chữ ký CDN mới cho ảnh hoạt động!")

    async def _periodic_asset_refresher(self):
        """Định kỳ 6 tiếng tự động kiểm tra và gia hạn chữ ký ảnh CDN Discord."""
        while self.is_running:
            try:
                await asyncio.sleep(6 * 3600)
                await self.refresh_assets()
                if self.is_connected:
                    await self.update_presence(silent=True)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] Lỗi periodic refresh assets: {e}")

    async def _online_forever_worker(self):
        """
        Luồng 'Online Forever' (Treo Online 24/7 Bất Tử):
        - Định kỳ mỗi ~35 giây tự động gửi Opcode 3 (Status Update: afk=False, status=online).
        - Ngăn chặn triệt để việc Discord Gateway tự chuyển sang Idle hoặc Offline khi tắt app điện thoại / máy tính.
        - Watchdog bảo vệ: Tự động phát hiện nếu WebSocket bị ngắt hoặc luồng _gateway_loop bị crash
          để hồi sinh kết nối ngay lập tức mà không cần người dùng thao tác lại!
        """
        while self.is_running:
            try:
                await asyncio.sleep(self.keepalive_interval)
                if not self.is_running:
                    break

                if not self.online_forever:
                    continue

                # 1. Khẳng định trạng thái Online vĩnh viễn với Discord Gateway
                if self.is_connected and self.ws and not self.ws.closed:
                    await self.update_presence(silent=True)

                # 2. Watchdog: Nếu luồng chính bị kết thúc hoặc gián đoạn, tự động hồi sinh
                if self.is_running and (not self.main_task or self.main_task.done()):
                    print(f"🛡️ [ONLINE FOREVER - ACC #{self.account_index}] Watchdog phát hiện luồng chính đã dừng! Đang tự động hồi sinh luồng Gateway...")
                    self.main_task = asyncio.create_task(self._gateway_loop())
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"⚠️ [ONLINE FOREVER - ACC #{self.account_index}] Lỗi keepalive worker: {e}")

    async def start(self):
        """Khởi động tiến trình chạy ngầm RPC kèm chế độ Online Forever 24/7."""
        if self.is_running:
            return
        if not self.token or "THAY_USER_TOKEN" in self.token:
            self.last_error = "Chưa cung cấp User Token trong config/rpc_config.json!"
            print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] {self.last_error}")
            return

        self.is_running = True
        self.last_error = ""

        try:
            await self.refresh_assets()
        except Exception:
            pass

        self.rotator_step = 0
        self.main_task = asyncio.create_task(self._gateway_loop())
        self.refresh_task = asyncio.create_task(self._periodic_asset_refresher())
        self.online_forever_task = asyncio.create_task(self._online_forever_worker())
        self.rotator_task = asyncio.create_task(self._rotator_worker())
        mode_str = "🟢 BẬT (24/7 Bất Tử)" if self.online_forever else "⚪ TẮT"
        has_rot, rot_int = self.get_rotation_info()
        rot_str = f" | 🔄 Text Rotator: {rot_int}s/lần" if has_rot else ""
        print(f"🚀 [CUSTOM RPC - ACC #{self.account_index}] Khởi chạy luồng WebSocket Discord Gateway ngầm (Online Forever: {mode_str}{rot_str})...")

    async def stop(self):
        """Dừng hoàn toàn tiến trình RPC."""
        self.is_running = False
        self.is_connected = False
        self.connected_at = None

        if self.rotator_task and not self.rotator_task.done():
            self.rotator_task.cancel()
        if self.online_forever_task and not self.online_forever_task.done():
            self.online_forever_task.cancel()
        if self.refresh_task and not self.refresh_task.done():
            self.refresh_task.cancel()
        if self.heartbeat_task and not self.heartbeat_task.done():
            self.heartbeat_task.cancel()
        if self.ws and not self.ws.closed:
            try:
                await self.ws.close(code=1000)
            except Exception:
                pass
        if self.session and not self.session.closed:
            try:
                await self.session.close()
            except Exception:
                pass
        if self.main_task and not self.main_task.done():
            self.main_task.cancel()

        print(f"🛑 [CUSTOM RPC - ACC #{self.account_index}] Đã tắt dịch vụ Custom Rich Presence.")

    async def update_presence(self, new_activities: Optional[List[Dict[str, Any]]] = None, new_status: Optional[str] = None, silent: bool = False):
        """Gửi gói tin cập nhật trạng thái Opcode 3 tức thời."""
        if new_activities is not None:
            self.activities = new_activities
        if new_status is not None:
            self.status = new_status

        if self.ws and not self.ws.closed and self.is_connected:
            async with self._send_lock:
                since_val = int(time.time() * 1000) if self.status == "idle" else 0
                payload = {
                    "op": 3,
                    "d": {
                        "since": since_val,
                        "activities": self.format_gateway_activities(),
                        "status": self.status or "online",
                        "afk": False,
                    }
                }
                try:
                    await self.ws.send_json(payload)
                    self.last_presence_send = time.time()
                    if not silent:
                        print(f"🔄 [CUSTOM RPC - ACC #{self.account_index}] Đã gửi gói tin cập nhật Presence tức thời thành công!")
                except Exception as e:
                    if not silent:
                        print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] Lỗi gửi cập nhật Presence: {e}")

    async def reload_from_file(self):
        """Nạp lại cấu hình riêng cho tài khoản này từ file config/rpc_config.json."""
        accounts = load_rpc_config()
        target_acc = None
        if self.token:
            for acc in accounts:
                if clean_discord_token(acc.get("user_token", "")) == self.token:
                    target_acc = acc
                    break
        if not target_acc and 1 <= self.account_index <= len(accounts):
            target_acc = accounts[self.account_index - 1]

        if not target_acc:
            await self.stop()
            return

        new_token = target_acc.get("user_token", "")
        new_status = target_acc.get("status", "online")
        new_acts = target_acc.get("activities", [])
        is_enabled = target_acc.get("enabled", True)
        new_online_forever = target_acc.get("online_forever", True)

        token_changed = (new_token != self.token)
        self.set_config(token=new_token, status=new_status, activities=new_acts, online_forever=new_online_forever, raw_account=target_acc)

        if not is_enabled:
            await self.stop()
            return

        if token_changed or not self.is_running:
            await self.stop()
            await self.start()
        else:
            try:
                await self.refresh_assets()
            except Exception:
                pass
            await self.update_presence(new_activities=new_acts, new_status=new_status)

    async def _gateway_loop(self):
        backoff = 3
        while self.is_running:
            fast_reconnect = False
            try:
                if not self.session or self.session.closed:
                    self.session = aiohttp.ClientSession()

                target_url = self.get_gateway_url()
                # WebSocket timeout: Dùng timeout=25.0 cho handshake kết nối ban đầu
                # Tuyệt đối không dùng ClientTimeout(total=25) vì sẽ tự ngắt WebSocket sau 25s!
                async with self.session.ws_connect(
                    target_url,
                    timeout=25.0,
                    headers={"User-Agent": USER_AGENT},
                    autoping=True
                ) as ws:
                    self.ws = ws
                    self.consecutive_missed_acks = 0

                    msg = await ws.receive()
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        continue

                    hello = msg.json()
                    if hello.get("op") != 10:
                        continue

                    heartbeat_interval = hello["d"]["heartbeat_interval"]
                    self.last_heartbeat_ack = True

                    if self.heartbeat_task and not self.heartbeat_task.done():
                        self.heartbeat_task.cancel()
                    self.heartbeat_task = asyncio.create_task(self._heartbeat_worker(heartbeat_interval))

                    if self.session_id and self.sequence is not None:
                        await self._send_resume()
                    else:
                        await self._send_identify()

                    async for incoming in ws:
                        if incoming.type == aiohttp.WSMsgType.TEXT:
                            data = incoming.json()
                            op = data.get("op")
                            d = data.get("d")
                            s = data.get("s")
                            t = data.get("t")

                            if s is not None:
                                self.sequence = s

                            if op == 11:
                                self.last_heartbeat_ack = True
                                self.consecutive_missed_acks = 0
                            elif op == 1:
                                await self._send_heartbeat()
                            elif op == 7:
                                print(f"🔄 [CUSTOM RPC - ACC #{self.account_index}] Gateway yêu cầu Reconnect (Opcode 7)...")
                                fast_reconnect = True
                                break
                            elif op == 9:
                                can_resume = d is True
                                if not can_resume:
                                    self.session_id = None
                                    self.resume_gateway_url = None
                                    self.sequence = None
                                print(f"🔄 [CUSTOM RPC - ACC #{self.account_index}] Invalid Session (Opcode 9 - can_resume={can_resume}). Đang kết nối lại...")
                                fast_reconnect = True
                                await asyncio.sleep(1)
                                break
                            elif op == 0:
                                if t == "READY":
                                    self.is_connected = True
                                    self.connected_at = time.time()
                                    backoff = 3
                                    self.session_id = d.get("session_id")
                                    self.resume_gateway_url = d.get("resume_gateway_url")
                                    self.user_data = d.get("user", {})
                                    username = self.user_data.get("username", "Unknown")
                                    discrim = self.user_data.get("discriminator", "0")
                                    tag = f"{username}#{discrim}" if discrim != "0" else f"@{username}"
                                    mode_str = "🟢 Online Forever" if self.online_forever else "Chế độ thường"
                                    print(f"✅ [CUSTOM RPC - ACC #{self.account_index}] Đã kết nối thành công: {tag} (ID: {self.user_data.get('id')}) | {mode_str}")
                                    if self.is_streaming:
                                        asyncio.create_task(self._reconnect_stream())
                                    elif self.is_watching_stream:
                                        asyncio.create_task(self._reconnect_watch())
                                elif t == "RESUMED":
                                    self.is_connected = True
                                    backoff = 3
                                    print(f"⚡ [CUSTOM RPC - ACC #{self.account_index}] Phiên kết nối RPC đã được khôi phục (RESUMED)!")
                                    if self.is_streaming:
                                        asyncio.create_task(self._reconnect_stream())
                                    elif self.is_watching_stream:
                                        asyncio.create_task(self._reconnect_watch())
                                elif t == "STREAM_CREATE":
                                    sk = d.get("stream_key")
                                    if sk:
                                        self.active_stream_key = sk
                                elif t == "STREAM_DELETE":
                                    sk = d.get("stream_key")
                                    if sk and sk == self.active_stream_key:
                                        self.active_stream_key = None

                        elif incoming.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            close_code = ws.close_code
                            print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] WebSocket ngắt kết nối (Mã đóng: {close_code})")
                            if close_code == 4004:
                                print(f"❌ [CUSTOM RPC - ACC #{self.account_index}] Mã lỗi 4004: User Token không đúng hoặc đã bị đổi!")
                                self.last_error = "User Token không hợp lệ (Code 4004)"
                                self.is_running = False
                                return
                            elif close_code in [4007, 4009]:
                                self.session_id = None
                                self.sequence = None
                                self.resume_gateway_url = None
                                fast_reconnect = True
                            elif close_code in [4000, 4001, 4002, 4005, 4008]:
                                fast_reconnect = True
                            break

            except asyncio.CancelledError:
                break
            except Exception as e:
                self.last_error = f"{e}"
                print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] Lỗi kết nối Gateway: {e}")

            self.is_connected = False
            if self.heartbeat_task and not self.heartbeat_task.done():
                self.heartbeat_task.cancel()

            if self.is_running:
                delay = 1 if fast_reconnect else backoff
                print(f"⏳ [CUSTOM RPC - ACC #{self.account_index}] Tự động kết nối lại sau {delay}s...")
                await asyncio.sleep(delay)
                if not fast_reconnect:
                    backoff = min(backoff * 2, 60)
                else:
                    backoff = 3

    async def _send_identify(self):
        client_props = {
            "os": "Windows",
            "browser": "Discord Client",
            "device": "Discord Client",
            "os_version": "10.0.22631",
            "client_version": "1.0.9175",
            "release_channel": "stable",
            "client_build_number": 344815,
        }
        if self.device_type == "mobile":
            client_props = {
                "os": "Android",
                "browser": "Discord Android",
                "device": "Samsung Galaxy S24",
                "os_version": "14",
                "client_version": "220.18",
                "release_channel": "googleRelease",
                "client_build_number": 220018,
            }
        elif self.device_type == "web":
            client_props = {
                "os": "Windows",
                "browser": "Chrome",
                "device": "",
                "os_version": "10.0.0",
                "client_version": "128.0.0.0",
                "release_channel": "stable",
                "client_build_number": 344815,
            }

        payload = {
            "op": 2,
            "d": {
                "token": self.token,
                "properties": client_props,
                "presence": {
                    "status": self.status or "online",
                    "since": int(time.time() * 1000) if self.status == "idle" else 0,
                    "activities": self.format_gateway_activities(),
                    "afk": False,
                },
            }
        }
        async with self._send_lock:
            if self.ws and not self.ws.closed:
                await self.ws.send_json(payload)

    async def _send_resume(self):
        payload = {
            "op": 6,
            "d": {
                "token": self.token,
                "session_id": self.session_id,
                "seq": self.sequence,
            }
        }
        async with self._send_lock:
            if self.ws and not self.ws.closed:
                await self.ws.send_json(payload)

    async def _send_heartbeat(self):
        async with self._send_lock:
            if self.ws and not self.ws.closed:
                await self.ws.send_json({"op": 1, "d": self.sequence})

    async def _heartbeat_worker(self, interval_ms: int):
        interval = interval_ms / 1000.0
        await asyncio.sleep(interval * random.uniform(0.1, 0.4))
        while self.is_running:
            if not self.last_heartbeat_ack:
                self.consecutive_missed_acks += 1
                print(f"⚠️ [CUSTOM RPC - ACC #{self.account_index}] Missed Heartbeat ACK ({self.consecutive_missed_acks}/2)...")
                if self.consecutive_missed_acks >= 2:
                    print(f"❌ [CUSTOM RPC - ACC #{self.account_index}] Missed 2 Heartbeat ACKs! Buộc ngắt kết nối để Reconnect...")
                    if self.ws and not self.ws.closed:
                        await self.ws.close(code=4000)
                    break
            else:
                self.consecutive_missed_acks = 0

            self.last_heartbeat_ack = False
            await self._send_heartbeat()
            await asyncio.sleep(interval)


# =============================================================================
# KIỂM TRA QUYỀN HẠN
# =============================================================================
async def is_rpc_owner(interaction_or_ctx, bot: commands.Bot) -> bool:
    """
    Kiểm tra quyền hạn sử dụng Custom RPC & Cày Badge Stream:
      • Chủ Bot (BOT_OWNER_ID, RPC_OWNER_ID, bot.is_owner, whitelist username).
      • Chủ Server (Server Owner).
      • Thành viên có quyền Quản trị viên (Administrator) hoặc Quản lý máy chủ (Manage Server / manage_guild).
      • Thành viên có quyền Quản lý kênh, tin nhắn hoặc vai trò Quản lý / Admin / Mod / Staff.
    """
    user = getattr(interaction_or_ctx, "author", None) or getattr(interaction_or_ctx, "user", None)
    if not user:
        return False
    user_id = user.id
    user_name = getattr(user, "name", "").lower()

    # 1. Biến môi trường
    for env_k in ["RPC_OWNER_ID", "BOT_OWNER_ID", "OWNER_ID"]:
        val = os.getenv(env_k, "").strip()
        if val and val.isdigit() and int(val) == user_id:
            return True

    # 2. bot.is_owner
    try:
        if await bot.is_owner(user):
            return True
    except Exception:
        pass

    # 3. Whitelist người dùng quen thuộc
    if user_name in ["giahoaimeomeoz", "ngocngann"]:
        return True

    # 4. Kiểm tra quyền hạn trong Server (Guild)
    guild = getattr(interaction_or_ctx, "guild", None)
    if guild:
        # Chủ Server
        if getattr(guild, "owner_id", None) == user_id:
            return True

        # Kiểm tra permissions trực tiếp trên interaction nếu có
        int_perms = getattr(interaction_or_ctx, "permissions", None)
        if int_perms:
            if (
                getattr(int_perms, "administrator", False)
                or getattr(int_perms, "manage_guild", False)
                or getattr(int_perms, "manage_channels", False)
            ):
                return True

        # Kiểm tra trực tiếp trên user nếu user đã là Member (ctx.author là discord.Member khi trong guild)
        if hasattr(user, "guild_permissions"):
            p = user.guild_permissions
            if (
                p.administrator
                or p.manage_guild
                or p.manage_channels
                or p.manage_roles
                or p.manage_messages
            ):
                return True

        # Lấy đối tượng Member đầy đủ (nếu cache chưa có thì fetch qua API)
        member = user if (isinstance(user, discord.Member) or hasattr(user, "guild_permissions")) else guild.get_member(user_id)
        if not member:
            try:
                member = await guild.fetch_member(user_id)
            except Exception:
                member = None

        if member:
            if hasattr(member, "guild_permissions"):
                p = member.guild_permissions
                if (
                    p.administrator
                    or p.manage_guild
                    or p.manage_channels
                    or p.manage_roles
                    or p.manage_messages
                    or p.kick_members
                    or p.ban_members
                ):
                    return True

            # Kiểm tra tên Role (Admin, Mod, Quản lý, QTV, Staff...)
            if hasattr(member, "roles"):
                role_keywords = ["admin", "qtv", "quản lý", "quan ly", "quản trị", "mod", "staff", "manager", "chủ", "owner", "leader", "điều hành"]
                for r in member.roles:
                    r_name = r.name.lower()
                    if any(kw in r_name for kw in role_keywords):
                        return True

            # Kiểm tra cấp bậc perm_level của bot
            try:
                from bot import get_user_perm_level
                if get_user_perm_level(member) >= 2:
                    return True
            except Exception:
                pass

    return False



# =============================================================================
# MODAL NHẬP ID KÊNH VOICE ĐỂ CÀY BADGE LIVESTREAM
# =============================================================================
class StreamChannelModal(ui.Modal, title="Cày Badge Livestream Discord"):
    channel_id_input = ui.TextInput(
        label="ID Kênh Thoại (Voice Channel ID)",
        placeholder="Dán ID kênh voice tại đây (vd: 123456789012345678)...",
        min_length=15,
        max_length=25,
        required=True
    )

    def __init__(self, cog: "CustomRPC", parent_view: "CustomRPCControlView"):
        super().__init__()
        self.cog = cog
        self.parent_view = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        raw_id = self.channel_id_input.value.strip()
        success, msg = await self.cog.start_stream_grind(raw_id)
        self.parent_view.update_buttons()
        embed = self.cog.build_dashboard_embed()
        try:
            if interaction.message:
                await interaction.message.edit(embed=embed, view=self.parent_view)
        except Exception:
            pass
        await interaction.followup.send(msg, ephemeral=True)


# =============================================================================
# GIAO DIỆN BẢNG ĐIỀU KHIỂN DISCORD (MULTI-ACCOUNT)
# =============================================================================
class CustomRPCControlView(ui.View):
    """Bảng điều khiển trạng thái & reload config từ file cho tất cả tài khoản."""
    def __init__(self, cog: "CustomRPC"):
        super().__init__(timeout=None)
        self.cog = cog
        self.update_buttons()

    def update_buttons(self):
        accounts = load_rpc_config()
        all_forever = all(acc.get("online_forever", True) for acc in accounts) if accounts else True
        if hasattr(self, "btn_toggle_forever"):
            if all_forever:
                self.btn_toggle_forever.label = "Online Forever: BẬT"
                self.btn_toggle_forever.style = discord.ButtonStyle.success
                self.btn_toggle_forever.emoji = "⚡"
            else:
                self.btn_toggle_forever.label = "Online Forever: TẮT"
                self.btn_toggle_forever.style = discord.ButtonStyle.secondary
                self.btn_toggle_forever.emoji = "💤"

        if hasattr(self, "btn_start_stream"):
            if self.cog.is_stream_grinding:
                self.btn_start_stream.label = "Đổi Phòng Stream"
                self.btn_start_stream.style = discord.ButtonStyle.secondary
                self.btn_start_stream.emoji = "🔄"
            else:
                self.btn_start_stream.label = "Cày Badge Stream"
                self.btn_start_stream.style = discord.ButtonStyle.primary
                self.btn_start_stream.emoji = "📺"

        if hasattr(self, "btn_stop_stream"):
            self.btn_stop_stream.disabled = not self.cog.is_stream_grinding

    @ui.button(label="Bật Tất Cả RPC (24/7)", style=discord.ButtonStyle.success, emoji="▶️", row=1)
    async def btn_start(self, interaction: discord.Interaction, button: ui.Button):
        if not await is_rpc_owner(interaction, self.cog.bot):
            return await interaction.response.send_message("❌ Bạn không có quyền điều khiển tính năng này!", ephemeral=True)

        save_rpc_config(enabled=True)
        await self.cog.start_all()
        await asyncio.sleep(1.5)
        self.update_buttons()
        embed = self.cog.build_dashboard_embed()
        await interaction.response.edit_message(content="🟢 **Đã bật tất cả tài khoản Custom Rich Presence chạy 24/7 trên host!**", embed=embed, view=self)

    @ui.button(label="Tắt Tất Cả RPC", style=discord.ButtonStyle.danger, emoji="⏹️", row=1)
    async def btn_stop(self, interaction: discord.Interaction, button: ui.Button):
        if not await is_rpc_owner(interaction, self.cog.bot):
            return await interaction.response.send_message("❌ Bạn không có quyền điều khiển tính năng này!", ephemeral=True)

        save_rpc_config(enabled=False)
        await self.cog.stop_all()
        self.update_buttons()
        embed = self.cog.build_dashboard_embed()
        await interaction.response.edit_message(content="🔴 **Đã dừng phát sóng tất cả tài khoản Custom Rich Presence!**", embed=embed, view=self)

    @ui.button(label="Nạp Lại File Config & Code", style=discord.ButtonStyle.primary, emoji="🔄", row=1)
    async def btn_reload_file(self, interaction: discord.Interaction, button: ui.Button):
        if not await is_rpc_owner(interaction, self.cog.bot):
            return await interaction.response.send_message("❌ Bạn không có quyền điều khiển tính năng này!", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        try:
            if self.cog.bot:
                await self.cog.bot.reload_extension("cogs.custom_rpc")
                msg = "🔄 **Đã nạp lại toàn bộ code và cấu hình thành công! Tính năng đổi chữ liên tục đang chạy!**"
            else:
                await self.cog.reload_all()
                msg = "🔄 **Đã nạp lại toàn bộ tài khoản từ file `config/rpc_config.json` và cập nhật tức thì!**"
        except Exception as e:
            await self.cog.reload_all()
            msg = f"🔄 **Đã nạp lại file `config/rpc_config.json`!** *(Lưu ý: {e})*"

        await interaction.followup.send(msg, ephemeral=True)

    @ui.button(label="Đổi Chữ Ngay", style=discord.ButtonStyle.secondary, emoji="⚡", row=1)
    async def btn_next_text(self, interaction: discord.Interaction, button: ui.Button):
        if not await is_rpc_owner(interaction, self.cog.bot):
            return await interaction.response.send_message("❌ Bạn không có quyền điều khiển tính năng này!", ephemeral=True)

        msgs = []
        for svc in self.cog.services:
            if svc.is_connected and svc.ws and not svc.ws.closed:
                svc.rotator_step += 1
                acts = svc.format_gateway_activities()
                async with svc._send_lock:
                    payload = {
                        "op": 3,
                        "d": {
                            "since": int(time.time() * 1000),
                            "activities": acts,
                            "status": svc.status or "online",
                            "afk": False,
                        }
                    }
                    await svc.ws.send_json(payload)
                    svc.last_presence_send = time.time()
                desc_parts = []
                for a in acts:
                    if a.get("type") == 4:
                        desc_parts.append(f"💬 `{a.get('state', '')}`")
                    else:
                        d_str = a.get("details", "")
                        s_str = a.get("state", "")
                        desc_parts.append(f"🎮 `{a.get('name', '')}` (`{d_str}` | `{s_str}`)")
                desc_line = " + ".join(desc_parts) if desc_parts else "None"
                msgs.append(f"• Acc #{svc.account_index}: {desc_line}")

        self.update_buttons()
        embed = self.cog.build_dashboard_embed()
        res_text = f"⚡ **ĐÃ CƯỠNG CHẾ ĐỔI CHỮ BƯỚC TIẾP THEO:**\n" + "\n".join(msgs) if msgs else "⚠️ Chưa có tài khoản nào kết nối tới Gateway!"
        await interaction.response.edit_message(content=res_text, embed=embed, view=self)

    @ui.button(label="Online Forever: BẬT", style=discord.ButtonStyle.success, emoji="⚡", row=2)
    async def btn_toggle_forever(self, interaction: discord.Interaction, button: ui.Button):
        if not await is_rpc_owner(interaction, self.cog.bot):
            return await interaction.response.send_message("❌ Bạn không có quyền điều khiển tính năng này!", ephemeral=True)

        accounts = load_rpc_config()
        current_state = all(acc.get("online_forever", True) for acc in accounts) if accounts else True
        new_state = not current_state

        save_rpc_config(online_forever=new_state)
        # Cập nhật ngay lập tức cho các service đang chạy
        for svc in self.cog.services:
            svc.online_forever = new_state
            if new_state and svc.is_connected:
                asyncio.create_task(svc.update_presence(silent=True))

        self.update_buttons()
        embed = self.cog.build_dashboard_embed()
        msg_state = (
            "⚡ **ĐÃ BẬT TÍNH NĂNG ONLINE FOREVER (24/7 BẤT TỬ)!**\n"
            "*(Hệ thống sẽ liên tục gửi xung keep-alive mỗi 35s để giữ trạng thái Online vĩnh viễn, "
            "không bao giờ bị Off ngay cả khi bạn tắt app điện thoại hoặc máy tính)*"
            if new_state else
            "💤 **ĐÃ TẮT TÍNH NĂNG ONLINE FOREVER.**\n*(Trạng thái sẽ tuân theo kết nối thông thường)*"
        )
        await interaction.response.edit_message(content=msg_state, embed=embed, view=self)


# =============================================================================
# COG CHÍNH DISCORD BOT (MULTI-ACCOUNT ENGINE)
# =============================================================================
class CustomRPC(commands.Cog):
    """Cog quản lý tính năng Custom Rich Presence 24/7 đa tài khoản từ file cấu hình."""
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.services: List[CustomRPCService] = []
        self.is_stream_grinding: bool = False
        self.stream_channel_id: Optional[str] = None
        self.stream_guild_id: Optional[str] = None
        self.stream_started_at: Optional[float] = None
        self.stream_task: Optional[asyncio.Task] = None

    async def cog_load(self):
        """Khi Cog được bot nạp, tự động đọc config/rpc_config.json để chạy trên host."""
        await self.reload_all()

    async def cog_unload(self):
        """Dừng tất cả các luồng chạy ngầm khi dỡ Cog."""
        await self.stop_all()

    async def _auto_resume_stream_grind(self):
        """Tự động khôi phục cày badge livestream sau khi khởi động."""
        await asyncio.sleep(8)
        s_cfg = load_stream_config()
        if s_cfg.get("enabled"):
            ch_id = s_cfg.get("voice_channel_id")
            if ch_id:
                print(f"📺 [CUSTOM RPC] Tự động khôi phục cày badge livestream tại phòng: {ch_id}...")
                await self.start_stream_grind(str(ch_id), auto_resume=True)

    async def start_stream_grind(self, voice_channel_id: str, auto_resume: bool = False) -> Tuple[bool, str]:
        voice_channel_id = str(voice_channel_id).strip()
        if not voice_channel_id.isdigit():
            return False, "❌ ID kênh voice không hợp lệ! Vui lòng nhập dãy số ID kênh thoại Discord."

        if len(self.services) < 2:
            return False, (
                "❌ Cần tối thiểu 2 tài khoản Discord trong file `config/rpc_config.json` để chạy tính năng này "
                "(Tài khoản 1 phát Live, Tài khoản 2 vào xem để tính badge/quest)!"
            )

        streamer = self.services[0]
        viewer = self.services[1]

        # Đợi các service kết nối Gateway nếu đang trong quá trình kết nối
        for _ in range(6):
            if streamer.is_connected and viewer.is_connected:
                break
            await asyncio.sleep(1)

        if not streamer.is_connected:
            return False, "❌ Tài khoản 1 (Streamer) chưa kết nối tới Discord Gateway. Vui lòng kiểm tra lại token hoặc chạy `>rpc reload`!"
        if not viewer.is_connected:
            return False, "❌ Tài khoản 2 (Viewer) chưa kết nối tới Discord Gateway. Vui lòng kiểm tra lại token hoặc chạy `>rpc reload`!"

        # Xác định guild_id từ voice_channel_id
        guild_id = None
        if self.bot:
            try:
                ch = self.bot.get_channel(int(voice_channel_id))
                if ch and hasattr(ch, "guild"):
                    guild_id = str(ch.guild.id)
                else:
                    ch = await self.bot.fetch_channel(int(voice_channel_id))
                    if ch and hasattr(ch, "guild"):
                        guild_id = str(ch.guild.id)
            except Exception:
                pass

        if not guild_id:
            guild_id = await fetch_guild_id_from_channel(voice_channel_id, self.bot, streamer.token)

        if not guild_id:
            s_cfg = load_stream_config()
            if s_cfg.get("guild_id") and s_cfg.get("voice_channel_id") == voice_channel_id:
                guild_id = s_cfg.get("guild_id")

        if not guild_id:
            return False, (
                f"❌ Không thể tìm thấy Máy Chủ (Server Guild) chứa Kênh Voice `{voice_channel_id}`!\n"
                "💡 **Lưu ý:** Đảm bảo Bot hoặc ít nhất Tài Khoản 1 đã tham gia máy chủ chứa kênh voice đó."
            )

        # Phát sóng stream: Acc 1
        print(f"📺 [STREAM GRIND] Khởi động phát live trên Acc 1 tại Kênh {voice_channel_id} (Guild {guild_id})...")
        await streamer.start_stream(guild_id, voice_channel_id)
        await asyncio.sleep(2.0)

        # Acc 2 vào xem stream
        streamer_id = streamer.user_data.get("id") if streamer.user_data else ""
        stream_key = streamer.active_stream_key or f"guild:{guild_id}:{voice_channel_id}:{streamer_id}"
        print(f"📺 [STREAM GRIND] Acc 2 bắt đầu xem live: {stream_key}...")
        await viewer.watch_stream(guild_id, voice_channel_id, stream_key)

        self.is_stream_grinding = True
        self.stream_channel_id = voice_channel_id
        self.stream_guild_id = guild_id
        self.stream_started_at = time.time()

        # Lưu config
        save_stream_config(enabled=True, voice_channel_id=voice_channel_id, guild_id=guild_id)

        # Chạy worker giữ luồng
        if self.stream_task and not self.stream_task.done():
            self.stream_task.cancel()
        self.stream_task = asyncio.create_task(self._stream_grinder_worker())

        s_name = streamer.user_data.get("username", "Acc 1") if streamer.user_data else "Acc 1"
        v_name = viewer.user_data.get("username", "Acc 2") if viewer.user_data else "Acc 2"

        return True, (
            f"✅ **ĐÃ BẬT CÀY BADGE LIVESTREAM THÀNH CÔNG!**\n"
            f"• 🎙️ **Phòng Voice:** <#{voice_channel_id}> (`{voice_channel_id}`)\n"
            f"• 🔴 **Streamer (Acc 1):** `{s_name}` đang phát sóng Go Live\n"
            f"• 👁️ **Viewer (Acc 2):** `{v_name}` đang vào xem trực tiếp\n"
            f"• ⚡ **Chế độ:** Giữ xung STREAM_PING mỗi 20s & Tự kết nối lại nếu rớt mạng!"
        )

    async def stop_stream_grind(self) -> Tuple[bool, str]:
        if self.stream_task and not self.stream_task.done():
            self.stream_task.cancel()
            self.stream_task = None

        for svc in self.services:
            try:
                if svc.is_streaming or svc.is_watching_stream:
                    await svc.stop_stream()
            except Exception:
                pass

        self.is_stream_grinding = False
        self.stream_channel_id = None
        self.stream_guild_id = None
        self.stream_started_at = None

        save_stream_config(enabled=False)
        print("🛑 [STREAM GRIND] Đã dừng cày badge livestream cho tất cả tài khoản.")
        return True, "🛑 **Đã dừng livestream và ngừng xem stream cho tất cả tài khoản!**"

    async def _stream_grinder_worker(self):
        """Worker chạy ngầm định kỳ gửi STREAM_PING mỗi 20s và giám sát tự phục hồi nếu bị văng voice."""
        try:
            while self.is_stream_grinding:
                await asyncio.sleep(20)
                if not self.is_stream_grinding:
                    break

                if len(self.services) >= 2:
                    streamer = self.services[0]
                    viewer = self.services[1]

                    # Gửi Ping giữ luồng live
                    if streamer.is_streaming:
                        await streamer.send_stream_ping()

                    # Tự phục hồi: nếu streamer hoặc viewer bị ngắt kết nối voice
                    if streamer.is_connected and not streamer.is_streaming and self.stream_channel_id and self.stream_guild_id:
                        print("🔄 [STREAM GRIND] Streamer bị mất trạng thái live, đang tái kích hoạt...")
                        await streamer.start_stream(self.stream_guild_id, self.stream_channel_id)
                        await asyncio.sleep(2.0)

                    if viewer.is_connected and not viewer.is_watching_stream and self.stream_channel_id and self.stream_guild_id:
                        streamer_id = streamer.user_data.get("id") if streamer.user_data else ""
                        stream_key = streamer.active_stream_key or f"guild:{self.stream_guild_id}:{self.stream_channel_id}:{streamer_id}"
                        print("🔄 [STREAM GRIND] Viewer bị mất trạng thái xem, đang tái kết nối xem stream...")
                        await viewer.watch_stream(self.stream_guild_id, self.stream_channel_id, stream_key)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"⚠️ [STREAM GRIND] Lỗi worker cày stream: {e}")

    async def start_all(self):
        """Khởi động tất cả các tài khoản hợp lệ từ file config."""
        # Dừng các dịch vụ cũ trước
        for svc in self.services:
            try:
                await svc.stop()
            except Exception:
                pass
        self.services.clear()

        accounts = load_rpc_config()
        started_count = 0
        for idx, acc in enumerate(accounts):
            tok = acc.get("user_token", "")
            is_enabled = acc.get("enabled", True)
            if not is_enabled or not tok or "THAY_USER_TOKEN" in tok:
                continue

            svc = CustomRPCService(self.bot, account_index=idx + 1)
            svc.set_config(
                token=tok,
                status=acc.get("status", "online"),
                activities=acc.get("activities", []),
                online_forever=acc.get("online_forever", True),
                raw_account=acc
            )
            self.services.append(svc)
            asyncio.create_task(svc.start())
            started_count += 1

        print(f"🚀 [CUSTOM RPC] Đã kích hoạt {started_count} tài khoản chạy song song 24/7 từ config/rpc_config.json!")

    async def stop_all(self):
        """Dừng tất cả các luồng phát sóng RPC."""
        for svc in self.services:
            try:
                await svc.stop()
            except Exception:
                pass
        self.services.clear()
        print("🛑 [CUSTOM RPC] Đã dừng tất cả các dịch vụ Custom Rich Presence.")

    async def reload_all(self):
        """Nạp lại cấu hình từ file và khởi động lại toàn bộ các tài khoản."""
        await self.start_all()

    def build_dashboard_embed(self) -> discord.Embed:
        accounts = load_rpc_config()
        num_accounts = len(accounts)
        connected_count = sum(1 for s in self.services if s.is_connected)
        online_forever_active = all(acc.get("online_forever", True) for acc in accounts) if accounts else True

        if connected_count > 0:
            status_header = f"🟢 **ĐANG PHÁT SÓNG 24/7 ({connected_count}/{len(self.services)} ACC ONLINE)**"
            color = COLOR_ONLINE
        elif any(acc.get("enabled", True) and acc.get("user_token") and "THAY_USER_TOKEN" not in acc.get("user_token") for acc in accounts):
            status_header = "🟡 **ĐANG KẾT NỐI ĐẾN DISCORD GATEWAY...**"
            color = COLOR_GOLD
        else:
            status_header = "🔴 **ĐANG TẮT (OFFLINE)**"
            color = COLOR_OFFLINE

        forever_badge = "🟢 **BẬT (24/7 Bất Tử Không Bao Giờ Off)**" if online_forever_active else "🔴 **TẮT**"

        embed = discord.Embed(
            title="🎮 BẢNG ĐIỀU KHIỂN CUSTOM RICH PRESENCE 24/7 (MULTI-ACC)",
            description=(
                f"Trạng thái tổng: {status_header}\n"
                f"⚡ **Online Forever:** {forever_badge}\n"
                f"👥 Tổng tài khoản trong cấu hình: **{num_accounts} tài khoản**\n"
                f"📁 File cấu hình: `config/rpc_config.json`\n"
                "──────────────────────────────────────────"
            ),
            color=color,
            timestamp=datetime.now(VN_TZ)
        )

        # Avatar thumbnail: lấy avatar của tài khoản đầu tiên kết nối thành công
        first_avatar = None
        for svc in self.services:
            if svc.is_connected and svc.user_data:
                u_id = svc.user_data.get("id", "0")
                avatar_hash = svc.user_data.get("avatar")
                if avatar_hash:
                    first_avatar = f"https://cdn.discordapp.com/avatars/{u_id}/{avatar_hash}.png"
                    break
        if first_avatar:
            embed.set_thumbnail(url=first_avatar)

        # Thông tin cày badge livestream
        if self.is_stream_grinding and self.stream_channel_id:
            elapsed = int(time.time() - (self.stream_started_at or time.time()))
            h = elapsed // 3600
            m = (elapsed % 3600) // 60
            s = elapsed % 60
            uptime_stream = f"{h:02d}h {m:02d}m {s:02d}s"

            s_name = self.services[0].user_data.get("username", "Acc 1") if len(self.services) > 0 and self.services[0].user_data else "Acc 1"
            v_name = self.services[1].user_data.get("username", "Acc 2") if len(self.services) > 1 and self.services[1].user_data else "Acc 2"

            stream_val = (
                f"• **Trạng thái:** 🔴 **ĐANG LIVE & ĐANG XEM (CÀY BADGE ACTIVE)**\n"
                f"• 🎙️ **Phòng Voice:** <#{self.stream_channel_id}> (`{self.stream_channel_id}`)\n"
                f"• 🔴 **Streamer (Phát live):** `{s_name}`\n"
                f"• 👁️ **Viewer (Khán giả xem):** `{v_name}`\n"
                f"• ⏱️ **Thời gian Live liên tục:** `{uptime_stream}` (Ping: 20s/lần)\n"
                f"*(Dùng nút `Dừng Stream` bên dưới hoặc gõ `>rpc stopstream` để tắt)*"
            )
            embed.add_field(
                name="📺 CHẾ ĐỘ CÀY BADGE LIVESTREAM / QUEST",
                value=stream_val,
                inline=False
            )
        else:
            embed.add_field(
                name="📺 CHẾ ĐỘ CÀY BADGE LIVESTREAM / QUEST",
                value="• **Trạng thái:** ⚪ **Đang tắt**\n*(Nhấn nút `📺 Cày Badge Stream` bên dưới hoặc gõ `>rpc stream <id_phòng>` để bắt đầu)*",
                inline=False
            )

        # Hiển thị từng tài khoản
        for idx, acc in enumerate(accounts):
            acc_num = idx + 1
            tok = acc.get("user_token", "")
            is_enabled = acc.get("enabled", True)
            acts = acc.get("activities", [])
            status_mode = str(acc.get("status", "online")).upper()
            is_forever = acc.get("online_forever", True)
            forever_str = "⚡ *Forever: ON*" if is_forever else "💤 *Forever: OFF*"

            matching_svc = next((s for s in self.services if s.account_index == acc_num), None)

            if matching_svc and matching_svc.is_connected and matching_svc.user_data:
                u = matching_svc.user_data
                u_name = u.get("username", "Unknown")
                u_id = u.get("id", "0")
                uptime_str = "00:00:00"
                if matching_svc.connected_at:
                    elapsed = int(time.time() - matching_svc.connected_at)
                    h = elapsed // 3600
                    m = (elapsed % 3600) // 60
                    s = elapsed % 60
                    uptime_str = f"{h:02d}h {m:02d}m {s:02d}s"
                acc_title = f"👤 Tài Khoản #{acc_num}: {u_name} (`{u_id}`) — 🟢 ONLINE"
                has_rot, rot_interval = matching_svc.get_rotation_info() if matching_svc else (False, 15)
                rot_badge = f" | 🔄 *Đổi text: {rot_interval}s/lần*" if has_rot else ""
                acc_info = f"• **Trạng thái:** 🟢 Online | **Mode:** `{status_mode}` | **Uptime:** `{uptime_str}` | {forever_str}{rot_badge}\n"
            elif is_enabled and tok and "THAY_USER_TOKEN" not in tok:
                err = matching_svc.last_error if matching_svc and matching_svc.last_error else "Đang xác thực Gateway..."
                acc_title = f"👤 Tài Khoản #{acc_num}: (Token: `{tok[:10]}...`) — 🟡 KẾT NỐI"
                acc_info = f"• **Trạng thái:** 🟡 {err} | **Mode:** `{status_mode}` | {forever_str}\n"
            else:
                acc_title = f"👤 Tài Khoản #{acc_num}: (Chưa bật hoặc thiếu token) — 🔴 TẮT"
                acc_info = f"• **Trạng thái:** 🔴 Offline | {forever_str}\n"

            act_lines = []
            acc_cs = acc.get("custom_status")
            if acc_cs:
                cs_emoji = acc.get("custom_status_emoji")
                cs_emoji_str = f"{cs_emoji} " if cs_emoji and isinstance(cs_emoji, str) else ""
                if isinstance(acc_cs, (list, tuple)):
                    cs_str = f"[{len(acc_cs)} text xoay: '{acc_cs[0]}' ...]"
                else:
                    cs_str = str(acc_cs)
                act_lines.append(f"  ▸ 💬 **[Custom Status (Dưới Tên)]**: {cs_emoji_str}`{cs_str}`")

            for a_idx, act in enumerate(acts):
                a_type = act.get("type", 0)
                if a_type == 4:
                    emoji = act.get("emoji", "")
                    emoji_str = f"{emoji} " if emoji else ""
                    c_text = act.get("state") or act.get("name") or act.get("details") or ""
                    act_lines.append(f"  ▸ 💬 **[Custom Status (Header)]**: {emoji_str}`{c_text}`")
                    continue

                plat = act.get("platform", "desktop").lower()
                if a_type == 2:
                    plat_icon = "🎵 [Listening / Nghe nhạc]"
                else:
                    plat_icon = {
                        "ps5": "🎮 [PlayStation 5]",
                        "ps4": "🎮 [PlayStation 4]",
                        "oculus": "♾️ [Meta Quest VR]",
                        "desktop": "🌙 [Lunar Client]" if act.get("application_id") == LUNAR_CLIENT_APP_ID else "💻 [Desktop]",
                        "samsung": "📱 [Samsung Galaxy]",
                        "xbox": "🟢 [Xbox Gaming]"
                    }.get(plat, f"🕹️ [{plat.upper()}]")

                act_name = act.get("name", "Unknown")
                btns = act.get("buttons", [])
                btn_labels = [f"[{b.get('label')}]" for b in btns if isinstance(b, dict) and b.get("label")]
                btn_str = f" • Nút: {' '.join(btn_labels)}" if btn_labels else ""
                timer_str = " • ⏱️ Timer: Bật" if act.get("enable_timer", True) else ""

                d_val = act.get('details')
                d_str = f"[{len(d_val)} text xoay]" if isinstance(d_val, (list, tuple)) else (str(d_val) if d_val else 'None')
                s_val = act.get('state')
                s_str = f"[{len(s_val)} text xoay]" if isinstance(s_val, (list, tuple)) else (str(s_val) if s_val else 'None')
                l_val = act.get('large_text')
                l_str = f"[{len(l_val)} text xoay]" if isinstance(l_val, (list, tuple)) else (str(l_val) if l_val else '')
                album_str = f" | Album (Text 4): `{l_str}`" if l_str else ""
                act_lines.append(
                    f"  ▸ {plat_icon} **{act_name}**{timer_str}{btn_str}\n"
                    f"    *(Details: `{d_str}` | State: `{s_str}`{album_str})*"
                )

            if not act_lines:
                act_lines.append("  *(Chưa có hoạt động nào)*")

            embed.add_field(
                name=acc_title,
                value=acc_info + "\n".join(act_lines),
                inline=False
            )

        embed.set_footer(text="HwightSuperFriendZone • Multi-Account Rich Presence 24/7 Engine")
        return embed

    @app_commands.command(name="rpc", description="Mở Bảng Điều Khiển Custom Rich Presence (Chủ Bot / Quản Lý Server).")
    async def slash_rpc(self, interaction: discord.Interaction):
        if not await is_rpc_owner(interaction, self.bot):
            return await interaction.response.send_message("❌ Lệnh này chỉ dành cho Chủ Bot hoặc Quản Lý Server (Manage Server / Admin)!", ephemeral=True)

        embed = self.build_dashboard_embed()
        view = CustomRPCControlView(self)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @commands.command(name="rpc", aliases=["customrpc", "myrpc"])
    async def prefix_rpc(self, ctx: commands.Context, subaction: Optional[str] = None, *, extra_arg: Optional[str] = None):
        """Lệnh prefix: >rpc, >rpc reload, >rpc on, >rpc off, >rpc forever, >rpc stream [channel_id], >rpc stopstream"""
        if not await is_rpc_owner(ctx, self.bot):
            return await ctx.reply("❌ Lệnh này chỉ dành cho Chủ Bot hoặc Quản Lý Server (Manage Server / Admin)!", delete_after=5)

        sub = (subaction or "").lower().strip()
        if sub in ["reload", "load", "nap"]:
            msg_reply = await ctx.reply("⏳ **Đang nạp lại toàn bộ code & cấu hình...**")
            try:
                if self.bot:
                    await self.bot.reload_extension("cogs.custom_rpc")
                    return await msg_reply.edit(content="🔄 **Đã nạp lại toàn bộ code và cấu hình `config/rpc_config.json`! Tính năng đổi chữ liên tục đã kích hoạt thành công!**")
                else:
                    await self.reload_all()
                    return await msg_reply.edit(content="🔄 **Đã nạp lại file `config/rpc_config.json` và cập nhật Rich Presence tất cả tài khoản tức thì!**")
            except Exception as e:
                await self.reload_all()
                return await msg_reply.edit(content=f"🔄 **Đã nạp lại file cấu hình!** *(Lưu ý: {e})*")
        elif sub in ["next", "rotate", "doichu", "test", "step"]:
            if not self.services:
                return await ctx.reply("❌ Chưa có tài khoản RPC nào đang hoạt động!")
            results = []
            for svc in self.services:
                if not svc.is_connected or not svc.ws or svc.ws.closed:
                    results.append(f"• **Acc #{svc.account_index}:** 🟡 Chưa kết nối tới Discord Gateway.")
                    continue
                svc.rotator_step += 1
                acts = svc.format_gateway_activities()
                async with svc._send_lock:
                    payload = {
                        "op": 3,
                        "d": {
                            "since": int(time.time() * 1000),
                            "activities": acts,
                            "status": svc.status or "online",
                            "afk": False,
                        }
                    }
                    if svc.ws and not svc.ws.closed:
                        await svc.ws.send_json(payload)
                        svc.last_presence_send = time.time()
                item_lines = []
                for a in acts:
                    if a.get("type") == 4:
                        item_lines.append(f"  ▸ 💬 Custom Status: `{a.get('state', '')}`")
                    else:
                        d_str = a.get("details", "")
                        s_str = a.get("state", "")
                        n_str = a.get("name", "")
                        item_lines.append(f"  ▸ 🎮 Activity: `{n_str}` (Details: `{d_str}` | State: `{s_str}`)")
                results.append(
                    f"• **Acc #{svc.account_index}** ➔ Đã đổi sang Bước #{svc.rotator_step}:\n"
                    + "\n".join(item_lines)
                )
            return await ctx.reply(
                "⚡ **ĐÃ CƯỠNG CHẾ ĐỔI TEXT TỨC THÌ:**\n"
                + "\n".join(results)
                + "\n\n*(💡 Lưu ý: Trên Discord của bạn, hãy đóng trang cá nhân rồi mở lại hoặc xem từ tài khoản khác để Discord vẽ lại giao diện)*"
            )
        elif sub in ["on", "start", "bat"]:
            save_rpc_config(enabled=True)
            await self.start_all()
            return await ctx.reply("🟢 **Đã bật tất cả tài khoản Custom Rich Presence 24/7!**")
        elif sub in ["off", "stop", "tat"]:
            save_rpc_config(enabled=False)
            await self.stop_all()
            return await ctx.reply("🔴 **Đã tắt tất cả tài khoản Custom Rich Presence!**")
        elif sub in ["forever", "onlineforever", "keepalive", "battu"]:
            accounts = load_rpc_config()
            curr = all(acc.get("online_forever", True) for acc in accounts) if accounts else True
            new_s = not curr
            save_rpc_config(online_forever=new_s)
            for svc in self.services:
                svc.online_forever = new_s
                if new_s and svc.is_connected:
                    asyncio.create_task(svc.update_presence(silent=True))
            status_text = "🟢 **BẬT (Treo Online vĩnh viễn 24/7 không bao giờ Off)**" if new_s else "🔴 **TẮT**"
            return await ctx.reply(f"⚡ **Chế độ Online Forever:** {status_text}")

        embed = self.build_dashboard_embed()
        view = CustomRPCControlView(self)
        await ctx.send(embed=embed, view=view)


# =============================================================================
# SETUP EXTENSION
# =============================================================================
async def setup(bot: commands.Bot):
    cog = CustomRPC(bot)
    await bot.add_cog(cog)
    print("📦 [EXTENSION] Đã tải Module: cogs.custom_rpc (Multi-Account File Config Engine)")


# =============================================================================
# CHẠY ĐỘC LẬP (MULTI-ACCOUNT STANDALONE)
# =============================================================================
if __name__ == "__main__":
    print("=" * 65)
    print("🚀 KHỞI CHẠY STANDALONE MULTI-ACCOUNT DISCORD RICH PRESENCE")
    print("=" * 65)
    accounts = load_rpc_config()
    valid_accounts = [
        acc for acc in accounts
        if acc.get("enabled", True) and acc.get("user_token") and "THAY_USER_TOKEN" not in acc.get("user_token")
    ]

    if not valid_accounts:
        print("❌ Không tìm thấy tài khoản hợp lệ có token trong config/rpc_config.json!")
        sys.exit(1)

    print(f"👥 Tìm thấy {len(valid_accounts)} tài khoản sẵn sàng chạy 24/7...")

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    services = []
    try:
        for idx, acc in enumerate(valid_accounts):
            svc = CustomRPCService(None, account_index=idx + 1)
            svc.set_config(
                token=acc["user_token"],
                status=acc.get("status", "online"),
                activities=acc.get("activities", []),
                online_forever=acc.get("online_forever", True),
                raw_account=acc
            )
            services.append(svc)
            loop.run_until_complete(svc.start())

        print("⚡ Đang phát sóng tất cả tài khoản... Nhấn Ctrl+C để dừng.")
        loop.run_forever()
    except KeyboardInterrupt:
        print("\n🛑 Đang dừng tất cả tài khoản...")
        for svc in services:
            loop.run_until_complete(svc.stop())

