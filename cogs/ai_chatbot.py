# -*- coding: utf-8 -*-
"""
=============================================================================
COG: DISCORD AI CHATBOT (GOOGLE GEMINI MULTI-KEY POOL & OPENROUTER)
Phiên bản: discord.py v2.x
Tính năng kế thừa 100% từ chatbot-AI với nâng cấp vượt bậc:
  1. Multi-Key API Pool (Chống Rate Limit / Quota Exceeded 429):
     - Tự động xoay vòng Round-Robin phân bổ tải đều giữa nhiều API Keys.
     - Tự động Failover: Chuyển tức thì sang Key kế tiếp khi gặp 429 hoặc 503.
     - Cooldown 60s thông minh cho key bị tạm khóa, tự động phục hồi.
     - Lệnh /aikeys & /reloadkeys theo dõi sức khỏe và nạp thêm key không cần restart!
  2. Đồng bộ Model động từ Google API & OpenRouter (Zero-Hardcode):
     - Tự động list các model khả dụng cho API Key, ưu tiên gemini-3.5-flash-lite,
       gemini-3-flash-preview, gemini-3.8-flash, loại bỏ các model cũ đã deprecated.
  3. Xử lý Đa phương tiện (Multimodal):
     - Nhận diện khi được @mention hoặc Reply tin nhắn bot.
     - Hỗ trợ gửi kèm ảnh (PNG, JPG, WEBP, HEIC): tự động chuyển Base64 sang Gemini.
     - send_typing liên tục mượt mà.
  4. Quản lý Ngữ cảnh Hội thoại (Context Memory):
     - Ghi nhớ 10 lượt hỏi-đáp gần nhất theo từng kênh.
     - Kế thừa ngữ cảnh thông minh khi chuyển kênh trong vòng 2 giờ.
  5. Kênh Dispatcher ("qua kênh #... nói chuyện đi / nhắn..."):
     - Tự động nhận diện lệnh điều động qua kênh khác, chuyển bộ nhớ và thực thi.
  6. Tạo ảnh AI Nghệ thuật (Pollinations Flux):
     - Tự động bắt yêu cầu tự nhiên "vẽ...", "tạo ảnh..." hoặc lệnh /draw.
     - Gemini Prompt Enhancer nâng tầm mô tả ảnh chuẩn studio 8k.
  7. Tìm kiếm Nhạc & Video (YouTube & Spotify):
     - Tự động bắt yêu cầu "tìm bài...", "link video..." hoặc lệnh /music.
  8. Hệ thống Slash Commands & Prefix Commands:
     - /setmodel, /currentmodel, /syncmodels, /clearcontext, /draw, /music,
       /announce, /aikeys, /reloadkeys, /ask.
=============================================================================
"""

import os
import re
import io
import sys
import json
import time
import socket
import random
import urllib.parse
import unicodedata
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any, Tuple

if sys.platform.startswith("win"):
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import aiohttp
import discord
from discord.ext import commands, tasks
from discord import app_commands, ui

# Múi giờ Việt Nam
VN_TZ = timezone(timedelta(hours=7))

# Thư mục lưu dữ liệu cấu hình model theo kênh
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
CHANNEL_MODELS_FILE = os.path.join(DATA_DIR, "channel_models.json")
KEYS_FILE = os.path.join(BASE_DIR, "config", "gemini_keys.txt")
AI_CONFIG_FILE = os.path.join(BASE_DIR, "config", "ai_config.json")

AI_ENGINE_VERSION = "v1.4.0-antifreeze"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
FALLBACK_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
]
DEPRECATED_GEMINI_MODEL_RE = re.compile(r"(?:gemini-(?:1\.0|1\.5|2\.0)\b|latest)", re.I)

_AI_RUNTIME_DEFAULTS: Dict[str, str] = {
    "gemini_base_url": "",
    "gemini_proxy": "",
    "force_ipv4": "1",
    "openrouter_api_key": "",
    "openrouter_model": "google/gemini-2.0-flash-001",
    "groq_api_key": "",
    "groq_model": "llama-3.3-70b-versatile",
    "custom_ai_base_url": "",
    "custom_ai_api_key": "",
    "custom_ai_model": "",
    "enable_free_fallback": "1",
}


def is_deprecated_gemini_model(model_name: Optional[str]) -> bool:
    """Kiểm tra model Gemini cũ đã bị Google ngừng hỗ trợ (1.0/1.5/2.0/latest)."""
    if not model_name:
        return True
    return bool(DEPRECATED_GEMINI_MODEL_RE.search(model_name.strip()))


def _sanitize_gemini_base_url(raw_url: str) -> str:
    """Chuẩn hóa GEMINI_BASE_URL (gỡ /v1beta hoặc /v1 thừa ở cuối tránh lỗi 404/403)."""
    base = (raw_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return "https://generativelanguage.googleapis.com"
    for suffix in ("/v1beta/models", "/v1/models", "/v1beta", "/v1"):
        if base.lower().endswith(suffix):
            base = base[:-len(suffix)].rstrip("/")
    return base or "https://generativelanguage.googleapis.com"


def _sanitize_error_text(raw: str, max_len: int = 180) -> str:
    """Loại bỏ mã HTML rác (<!DOCTYPE html>...) trước khi ghi log hoặc báo lỗi Discord."""
    txt = str(raw or "").strip()
    if "<html" in txt.lower() or "<!doctype" in txt.lower():
        title_m = re.search(r"<title[^>]*>(.*?)</title>", txt, re.I | re.S)
        if title_m:
            return re.sub(r"\s+", " ", title_m.group(1)).strip()[:max_len]
        txt = re.sub(r"<style[^>]*>.*?</style>", " ", txt, flags=re.I | re.S)
        txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:max_len]


def _is_google_block_response(status: int, body: str) -> bool:
    """Nhận diện lỗi chặn IP/vùng (JSON FAILED_PRECONDITION hoặc Google GFE HTML 403 Forbidden!!1)."""
    low = (body or "").lower()
    if "location is not supported" in low or "failed_precondition" in low:
        return True
    if "api_key_invalid" in low or "api key not valid" in low or "api key expired" in low:
        return False
    if status == 403:
        if any(sig in low for sig in ("<html", "<!doctype", "error 403", "forbidden)!!1", "does not have permission to get url")):
            return True
    return False


def _is_truthy(val: Any, default: bool = True) -> bool:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() not in ("0", "false", "no", "off")


def load_ai_runtime_config() -> Dict[str, str]:
    """Đọc cấu hình proxy/base URL & fallback providers cho AI (config/ai_config.json + .env)."""
    cfg = dict(_AI_RUNTIME_DEFAULTS)
    if os.path.exists(AI_CONFIG_FILE):
        try:
            with open(AI_CONFIG_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
                if isinstance(raw, dict):
                    for k in cfg:
                        if k in raw and raw[k] is not None:
                            cfg[k] = str(raw[k]).strip()
        except Exception:
            pass
    env_fallbacks = {
        "gemini_base_url": ("GEMINI_BASE_URL",),
        "gemini_proxy": ("GEMINI_PROXY", "HTTPS_PROXY"),
        "openrouter_api_key": ("OPENROUTER_API_KEY",),
        "openrouter_model": ("OPENROUTER_MODEL",),
        "groq_api_key": ("GROQ_API_KEY",),
        "groq_model": ("GROQ_MODEL",),
        "custom_ai_base_url": ("CUSTOM_AI_BASE_URL",),
        "custom_ai_api_key": ("CUSTOM_AI_API_KEY",),
        "custom_ai_model": ("CUSTOM_AI_MODEL",),
    }
    for cfg_key, env_names in env_fallbacks.items():
        if not cfg.get(cfg_key):
            for en in env_names:
                ev = (os.getenv(en) or "").strip()
                if ev:
                    cfg[cfg_key] = ev
                    break
    return cfg


def save_ai_runtime_config(raw: Dict[str, Any]) -> Dict[str, str]:
    cur = load_ai_runtime_config()
    for k in _AI_RUNTIME_DEFAULTS:
        if k in raw:
            val = raw.get(k)
            if isinstance(val, bool):
                cur[k] = "1" if val else "0"
            else:
                cur[k] = str(val or "").strip()
    os.makedirs(os.path.dirname(AI_CONFIG_FILE), exist_ok=True)
    tmp = AI_CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    os.replace(tmp, AI_CONFIG_FILE)
    return cur


PRIMARY_BOT_OWNER_ID = 944428607642664972
PRIMARY_OWNER_USERNAMES = ["giahoaimeomeoz", "giahoai", "phangiahoai"]

# Co-Owner (đồng sở hữu bot): AI phải tuân lệnh, tôn trọng và tuyệt đối không hỗn với người này
CO_OWNER_ID = 1034425910327259136


def is_co_owner_user(user: Optional[Any]) -> bool:
    """Xác định Co-Owner của bot (ID: 1034425910327259136)."""
    return bool(user) and getattr(user, "id", None) == CO_OWNER_ID


def is_owner_user(user: Optional[Any], guild: Optional[discord.Guild] = None, bot: Optional[commands.Bot] = None) -> bool:
    """Xác định chính xác Chủ Sở Hữu Tối Cao (Sếp GiaHoài - ID: 944428607642664972)."""
    if not user:
        return False
    u_id = getattr(user, "id", None)
    if u_id == PRIMARY_BOT_OWNER_ID:
        return True
    u_name = (getattr(user, "name", "") or "").lower().strip()
    if u_name in PRIMARY_OWNER_USERNAMES:
        return True
    if guild and getattr(guild, "owner_id", None) == u_id:
        return True
    if bot and getattr(bot, "owner_id", None) == u_id:
        return True
    return False


# =============================================================================
# I. UTILITY FUNCTIONS
# =============================================================================

def strip_vn(text: str) -> str:
    """Xóa dấu tiếng Việt phục vụ tìm kiếm tên thành viên và kênh chính xác."""
    if not text:
        return ""
    text = unicodedata.normalize('NFD', text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != 'Mn')
    return text.replace('đ', 'd').replace('Đ', 'D').lower().strip()


def split_message(text: str, max_length: int = 3900) -> List[str]:
    """
    Cắt nhỏ văn bản dài thành các khối <= max_length (Discord Embed Description max 4096).
    Bảo toàn cấu trúc Markdown codeblock (```...```) không bị rách qua các đoạn.
    """
    if not text:
        return [""]
    if len(text) <= max_length:
        return [text]

    chunks = []
    remaining = text
    inside_code_block = False
    code_block_lang = ""

    while len(remaining) > 0:
        if len(remaining) <= max_length:
            chunks.append(remaining)
            break

        split_index = -1
        # Thử ngắt ở xuống dòng kép (đoạn văn)
        d_newline = remaining.rfind("\n\n", 0, max_length)
        if d_newline > max_length * 0.4:
            split_index = d_newline + 2
        else:
            s_newline = remaining.rfind("\n", 0, max_length)
            if s_newline > max_length * 0.4:
                split_index = s_newline + 1
            else:
                space = remaining.rfind(" ", 0, max_length)
                if space > max_length * 0.4:
                    split_index = space + 1
                else:
                    split_index = max_length

        chunk = remaining[:split_index]
        remaining = remaining[split_index:]

        code_matches = re.findall(r"```", chunk)
        odd_code_blocks = len(code_matches) % 2 != 0

        if inside_code_block:
            chunk = f"```{code_block_lang}\n" + chunk

        if odd_code_blocks:
            inside_code_block = not inside_code_block
            if inside_code_block:
                last_ticks = chunk.rfind("```")
                next_nl = chunk.find("\n", last_ticks)
                if next_nl != -1 and (next_nl - last_ticks) < 25:
                    code_block_lang = chunk[last_ticks + 3:next_nl].strip()
                else:
                    code_block_lang = ""
                chunk = chunk + "\n```"

        chunks.append(chunk)

    return chunks


# =============================================================================
# II. GEMINI MULTI-KEY POOL (HỆ THỐNG XOAY VÒNG CHỐNG QUOTA LIMIT)
# =============================================================================

class KeyInfo:
    """Theo dõi trạng thái của từng Gemini API Key trong Pool."""
    def __init__(self, key: str):
        self.key = key.strip()
        self.status = "active"          # "active", "cooldown", "dead"
        self.cooldown_until = 0.0       # timestamp
        self.total_requests = 0
        self.success_count = 0
        self.error_count = 0
        self.last_error = ""
        self.last_used = 0.0

    @property
    def masked_key(self) -> str:
        """Che bớt key khi hiển thị để bảo mật."""
        k = self.key
        if len(k) <= 12:
            return k[:4] + "..." + k[-3:]
        return k[:8] + "..." + k[-4:]

    def is_available(self) -> bool:
        """Kiểm tra key có sẵn sàng gọi API không."""
        if self.status == "dead":
            return False
        if self.status == "cooldown":
            if time.time() >= self.cooldown_until:
                self.status = "active"
                return True
            return False
        return True

    def mark_cooldown(self, seconds: int = 60, reason: str = ""):
        """Tạm ngừng key do chạm ngưỡng Quota / Rate Limit (429) hoặc 503."""
        self.status = "cooldown"
        self.cooldown_until = time.time() + seconds
        self.last_error = reason
        self.error_count += 1

    def mark_dead(self, reason: str = ""):
        """Khóa vĩnh viễn key sai hoặc bị thu hồi (400/403 Invalid)."""
        self.status = "dead"
        self.last_error = reason
        self.error_count += 1

    def mark_success(self):
        """Ghi nhận thành công."""
        self.status = "active"
        self.success_count += 1
        self.last_used = time.time()


class GeminiKeyPool:
    """Quản lý Pool nhiều API Key Google Gemini."""
    def __init__(self):
        self.keys: List[KeyInfo] = []
        self._current_index = 0
        self._lock = asyncio.Lock()
        self.reload_keys()

    def reload_keys(self) -> int:
        """Tải toàn bộ keys từ .env và config/gemini_keys.txt."""
        found_keys = []

        # 1. Đọc từ file config/gemini_keys.txt nếu có
        if os.path.exists(KEYS_FILE):
            try:
                with open(KEYS_FILE, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            found_keys.append(line)
            except Exception as e:
                print(f"⚠️ [KeyPool] Không thể đọc {KEYS_FILE}: {e}")

        # 2. Đọc từ GEMINI_API_KEYS (nhiều key cách nhau bằng dấu phẩy, chấm phẩy hoặc xuống dòng)
        env_multi = os.getenv("GEMINI_API_KEYS", "")
        if env_multi:
            for part in re.split(r"[,;\n\s]+", env_multi):
                part = part.strip()
                if part and not part.startswith("#"):
                    found_keys.append(part)

        # 3. Đọc từ GEMINI_API_KEY đơn hoặc GEMINI_API_KEY_1, GEMINI_API_KEY_2...
        env_single = os.getenv("GEMINI_API_KEY", "")
        if env_single:
            for part in re.split(r"[,;\n\s]+", env_single):
                part = part.strip()
                if part and not part.startswith("#"):
                    found_keys.append(part)

        for i in range(1, 100):
            k = os.getenv(f"GEMINI_API_KEY_{i}", "")
            if k and k.strip():
                found_keys.append(k.strip())

        # Loại bỏ trùng lặp giữ nguyên thứ tự
        seen = set()
        unique_keys = []
        for k in found_keys:
            if k not in seen:
                seen.add(k)
                unique_keys.append(k)

        # Cập nhật pool giữ lại thống kê nếu key đã tồn tại
        existing_map = {item.key: item for item in self.keys}
        new_list = []
        for k in unique_keys:
            if k in existing_map:
                new_list.append(existing_map[k])
            else:
                new_list.append(KeyInfo(k))

        self.keys = new_list
        print(f"🔑 [GeminiKeyPool] Đã nạp thành công {len(self.keys)} Google Gemini API Keys vào bộ nhớ xoay vòng (config/gemini_keys.txt + .env)!")
        return len(self.keys)

    def reset_all_keys(self) -> int:
        """Khôi phục trạng thái active cho toàn bộ keys trong pool."""
        for k in self.keys:
            k.status = "active"
            k.cooldown_until = 0.0
            k.last_error = ""
        return len(self.keys)

    async def get_next_available_key(self) -> Optional[KeyInfo]:
        """Lấy key khả dụng tiếp theo theo thuật toán Round-Robin."""
        async with self._lock:
            if not self.keys:
                return None

            n = len(self.keys)
            # Thử duyệt 1 vòng tìm key active
            for _ in range(n):
                idx = self._current_index % n
                self._current_index = (self._current_index + 1) % n
                key_info = self.keys[idx]
                if key_info.is_available():
                    key_info.total_requests += 1
                    return key_info

            # Nếu tất cả đang cooldown, tìm key có thời gian chờ ngắn nhất
            cooldown_keys = [k for k in self.keys if k.status == "cooldown"]
            if cooldown_keys:
                cooldown_keys.sort(key_index := lambda x: x.cooldown_until)
                best = cooldown_keys[0]
                wait_sec = max(0.0, best.cooldown_until - time.time())
                if wait_sec <= 3.0:
                    # Chờ tối đa 3 giây nếu key sắp hồi phục
                    await asyncio.sleep(wait_sec)
                    best.status = "active"
                    best.total_requests += 1
                    return best

            return None

    def get_stats(self) -> Dict[str, Any]:
        """Lấy bảng thống kê sức khỏe toàn bộ API Keys."""
        active = sum(1 for k in self.keys if k.is_available())
        cooldown = sum(1 for k in self.keys if k.status == "cooldown" and not k.is_available())
        dead = sum(1 for k in self.keys if k.status == "dead")
        total_reqs = sum(k.total_requests for k in self.keys)
        total_success = sum(k.success_count for k in self.keys)
        return {
            "total_keys": len(self.keys),
            "active": active,
            "cooldown": cooldown,
            "dead": dead,
            "total_requests": total_reqs,
            "total_success": total_success,
            "keys": self.keys
        }


# =============================================================================
# III. STORAGE MANAGER (BỘ NHỚ NGỮ CẢNH THEO KÊNH & XUYÊN KÊNH)
# =============================================================================

class StorageManager:
    """Quản lý model và lịch sử hội thoại cho từng kênh Discord."""
    def __init__(self):
        self.channel_models: Dict[str, str] = {}
        self.channel_contexts: Dict[str, List[Dict[str, Any]]] = {}
        self.channel_timestamps: Dict[str, float] = {}
        self.user_last_active_channel: Dict[str, Tuple[str, float]] = {}  # guild_user -> (channel_id, ts)
        self.guild_last_active_channel: Dict[str, Tuple[str, float]] = {} # guild_id -> (channel_id, ts)
        self.max_history_length = 20  # 10 cặp (user + model)
        self.init()

    def init(self):
        """Nạp cấu hình model theo kênh từ đĩa và tự nâng cấp model cũ đã ngừng hỗ trợ."""
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(CHANNEL_MODELS_FILE):
            try:
                migrated = False
                with open(CHANNEL_MODELS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for ch_id, model in data.items():
                        if is_deprecated_gemini_model(model):
                            self.channel_models[str(ch_id)] = DEFAULT_GEMINI_MODEL
                            migrated = True
                        else:
                            self.channel_models[str(ch_id)] = model
                if migrated:
                    self.save_channel_models()
                print(f"💾 [AI Storage] Đã nạp cấu hình model cho {len(self.channel_models)} kênh.")
            except Exception as e:
                print(f"⚠️ [AI Storage] Lỗi nạp channel_models.json: {e}")

    def save_channel_models(self):
        """Lưu cấu hình model của các kênh vào file JSON."""
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(CHANNEL_MODELS_FILE, "w", encoding="utf-8") as f:
                json.dump(self.channel_models, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"⚠️ [AI Storage] Lỗi lưu channel_models.json: {e}")

    def get_channel_model(self, channel_id: int, fallback_model: str) -> str:
        ch_key = str(channel_id)
        safe_fallback = fallback_model if (fallback_model and not is_deprecated_gemini_model(fallback_model)) else DEFAULT_GEMINI_MODEL
        saved = self.channel_models.get(ch_key)
        if saved and is_deprecated_gemini_model(saved):
            self.channel_models[ch_key] = safe_fallback
            self.save_channel_models()
            return safe_fallback
        return saved or safe_fallback

    def set_channel_model(self, channel_id: int, model_name: str):
        self.channel_models[str(channel_id)] = model_name
        self.save_channel_models()

    def get_channel_context(self, channel_id: int, guild_id: Optional[int] = None, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Lấy lịch sử hội thoại kênh."""
        ch_key = str(channel_id)
        return self.channel_contexts.get(ch_key, [])

    def transfer_context(self, from_ch: str, to_ch: str):
        """Chuyển giao bộ nhớ hội thoại từ kênh này sang kênh khác."""
        if not from_ch or not to_ch or from_ch == to_ch:
            return
        hist = self.channel_contexts.get(from_ch, [])
        if not hist:
            return
        cloned = [{"role": turn["role"], "parts": list(turn.get("parts", []))} for turn in hist]
        self.channel_contexts[to_ch] = cloned
        self.channel_timestamps[to_ch] = time.time()
        print(f"🧠 [AI Storage] Đã kế thừa {len(cloned)} lượt hội thoại từ #{from_ch} sang #{to_ch}")

    def add_turn(self, channel_id: int, user_text: str, bot_reply: str, guild_id: Optional[int] = None, user_id: Optional[int] = None):
        """Ghi nhận lượt hội thoại vào bộ nhớ."""
        ch_key = str(channel_id)
        if ch_key not in self.channel_contexts:
            self.channel_contexts[ch_key] = []

        hist = self.channel_contexts[ch_key]
        hist.append({"role": "user", "parts": [{"text": user_text}]})
        hist.append({"role": "model", "parts": [{"text": bot_reply}]})

        if len(hist) > self.max_history_length:
            del hist[0 : len(hist) - self.max_history_length]

        # Đảm bảo luôn bắt đầu bằng lượt user cho chuẩn Gemini API
        while hist and hist[0]["role"] != "user":
            hist.pop(0)

        now = time.time()
        self.channel_timestamps[ch_key] = now
        if guild_id and user_id:
            self.user_last_active_channel[f"{guild_id}_{user_id}"] = (ch_key, now)
        if guild_id:
            self.guild_last_active_channel[str(guild_id)] = (ch_key, now)

    def clear_context(self, channel_id: int):
        ch_key = str(channel_id)
        self.channel_contexts.pop(ch_key, None)


# =============================================================================
# IV. GEMINI & OPENROUTER SERVICE CORE
# =============================================================================

class AIServiceCore:
    """Core giao tiếp với Google Gemini (Multi-Key Pool + IPv4/Proxy) và tự động Failover sang Groq/OpenRouter/Free AI."""
    def __init__(self, key_pool: GeminiKeyPool):
        self.key_pool = key_pool
        self.openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        self.default_model = DEFAULT_GEMINI_MODEL
        self.available_gemini_models: List[Dict[str, str]] = []
        self.available_openrouter_models: List[Dict[str, str]] = []
        self.region_blocked: bool = False
        self.last_provider: str = "gemini"
        self.last_error_summary: str = ""
        self._deprecated_models: set = set()

    def _gemini_base_url(self) -> str:
        cfg = load_ai_runtime_config()
        return _sanitize_gemini_base_url(cfg.get("gemini_base_url") or "")

    def _gemini_proxy(self) -> Optional[str]:
        cfg = load_ai_runtime_config()
        px = (cfg.get("gemini_proxy") or "").strip()
        return px if px else None

    def _make_connector(self, force_ipv4: bool = True) -> aiohttp.TCPConnector:
        if force_ipv4:
            return aiohttp.TCPConnector(family=socket.AF_INET, ttl_dns_cache=300)
        return aiohttp.TCPConnector(ttl_dns_cache=300)

    def _gemini_headers(self, api_key: str) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-goog-api-key": api_key,
            "User-Agent": "HwightDiscordBot/1.4 (aiohttp)",
        }

    def _parse_model_score(self, model_id: str) -> float:
        """Tính điểm sắp xếp để luôn chọn model mới và ổn định nhất."""
        m_id = model_id.lower()
        match = re.search(r"gemini-(\d+(?:\.\d+)?)", m_id)
        version = float(match.group(1)) if match else 0.0

        score = version * 25.0
        if "flash-lite" in m_id or "lite" in m_id:
            score += 180
        elif "flash" in m_id:
            score += 150
        elif "pro" in m_id:
            score += 40

        if is_deprecated_gemini_model(m_id) or m_id in self._deprecated_models:
            score -= 300
        if any(x in m_id for x in ["tts", "image", "transcribe", "robotics", "banana", "clip", "embedding", "aqa"]):
            score -= 500
        if "exp" in m_id or "preview" in m_id:
            score -= 5
        return score

    async def sync_gemini_models(self) -> List[Dict[str, str]]:
        """Quét và đồng bộ danh sách models từ Google API (ép IPv4, nhận diện HTML 403 & không mark_dead nhầm)."""
        print(f"🔄 [AIService] Đồng bộ model Gemini ({len(self.key_pool.keys)} keys trong pool)...")
        key_info = await self.key_pool.get_next_available_key()
        if not key_info:
            print("⚠️ [AIService] Chưa có Gemini API Key nào khả dụng (vẫn hỗ trợ AI Fallback)!")
            return []

        cfg = load_ai_runtime_config()
        force_ipv4 = _is_truthy(cfg.get("force_ipv4"), default=True)
        url = f"{self._gemini_base_url()}/v1beta/models?key={key_info.key}"
        proxy = self._gemini_proxy()
        models_list = []
        self.region_blocked = False
        try:
            async with aiohttp.ClientSession(connector=self._make_connector(force_ipv4)) as session:
                async with session.get(
                    url,
                    proxy=proxy,
                    headers=self._gemini_headers(key_info.key),
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        for m in data.get("models", []):
                            methods = m.get("supportedGenerationMethods", [])
                            if "generateContent" in methods:
                                clean_id = m.get("name", "").replace("models/", "")
                                if is_deprecated_gemini_model(clean_id) or clean_id in self._deprecated_models:
                                    continue
                                if any(x in clean_id.lower() for x in ["embedding", "aqa", "tts", "image", "transcribe", "robotics", "banana", "clip"]):
                                    continue
                                models_list.append({
                                    "id": clean_id,
                                    "displayName": m.get("displayName") or clean_id,
                                    "description": m.get("description") or ""
                                })
                        key_info.mark_success()
                    else:
                        err_text = await resp.text()
                        low_err = err_text.lower()
                        clean_err = _sanitize_error_text(err_text, 150)
                        if _is_google_block_response(resp.status, err_text):
                            self.region_blocked = True
                            self.last_error_summary = f"IP host bị Google chặn ({resp.status}: {clean_err}) — tự bật AI Fallback"
                            print(f"⚠️ [AIService] IP host đang bị Google chặn Gemini (HTTP {resp.status}: {clean_err}). Key vẫn Sống — bot sẽ tự dùng AI Fallback (OpenRouter/Groq/Free AI) hoặc đặt GEMINI_BASE_URL!")
                        elif resp.status in (400, 403) and ("api_key_invalid" in low_err or "api key not valid" in low_err or "unauthenticated" in low_err):
                            key_info.mark_dead(clean_err[:120])
                            print(f"⚠️ [AIService] Key [{key_info.masked_key}] không hợp lệ.")
                        elif resp.status in (429, 503):
                            key_info.mark_cooldown(60, clean_err[:120])
                        else:
                            print(f"⚠️ [AIService] Lỗi HTTP {resp.status} khi sync models: {clean_err}")
        except Exception as e:
            print(f"⚠️ [AIService] Exception khi sync models: {e}")

        if models_list:
            models_list.sort(key=lambda x: self._parse_model_score(x["id"]), reverse=True)
            self.available_gemini_models = models_list
            self.default_model = models_list[0]["id"]
            print(f"✅ [AIService] Đã đồng bộ {len(models_list)} models. Mặc định: {self.default_model}")
        else:
            self.available_gemini_models = [
                {"id": "gemini-3.5-flash-lite", "displayName": "Gemini 3.5 Flash Lite", "description": "Siêu tốc, tiết kiệm quota, ổn định"},
                {"id": "gemini-3.5-flash", "displayName": "Gemini 3.5 Flash", "description": "Thông minh, thế hệ mới"},
                {"id": "gemini-3.1-flash-lite", "displayName": "Gemini 3.1 Flash Lite", "description": "Nhanh, dự phòng ổn định"},
                {"id": "gemini-3-flash-preview", "displayName": "Gemini 3 Flash Preview", "description": "Dự phòng mạnh mẽ"},
                {"id": "gemini-2.5-flash-lite", "displayName": "Gemini 2.5 Flash Lite", "description": "Dự phòng ổn định"},
            ]
            self.default_model = DEFAULT_GEMINI_MODEL

        return self.available_gemini_models

    def _build_openai_messages(
        self,
        prompt: str,
        images: Optional[List[Dict[str, str]]] = None,
        context_history: Optional[List[Dict[str, Any]]] = None,
        system_instruction: str = "",
        include_images: bool = True,
    ) -> List[Dict[str, Any]]:
        """Chuyển đổi hội thoại chuẩn Gemini sang định dạng OpenAI Chat Completions."""
        messages: List[Dict[str, Any]] = []
        if system_instruction and system_instruction.strip():
            messages.append({"role": "system", "content": system_instruction.strip()})
        if context_history:
            for item in context_history[-12:]:
                parts = item.get("parts", [])
                text_content = ""
                if parts and isinstance(parts, list) and isinstance(parts[0], dict):
                    text_content = str(parts[0].get("text") or "").strip()
                if text_content:
                    role = "assistant" if item.get("role") == "model" else "user"
                    messages.append({"role": role, "content": text_content})

        user_txt = (prompt or "").strip() or "Hãy phân tích hình ảnh này hoặc trả lời câu hỏi."
        if images and include_images:
            content_parts: List[Dict[str, Any]] = [{"type": "text", "text": user_txt}]
            for img in images[:3]:
                mime = img.get("mimeType") or "image/jpeg"
                b64 = img.get("data") or ""
                if b64:
                    content_parts.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"}
                    })
            messages.append({"role": "user", "content": content_parts})
        else:
            messages.append({"role": "user", "content": user_txt})
        return messages

    async def _call_openai_compat(
        self,
        session: aiohttp.ClientSession,
        provider_name: str,
        endpoint_url: str,
        model: str,
        messages: List[Dict[str, Any]],
        api_key: str = "",
        extra_headers: Optional[Dict[str, str]] = None,
        timeout_sec: int = 25,
    ) -> Tuple[Optional[str], str]:
        """Gọi 1 endpoint OpenAI-compatible (Custom / Groq / OpenRouter / Pollinations Free)."""
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; HwightBot/1.4)",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if extra_headers:
            headers.update(extra_headers)

        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.7,
        }
        try:
            async with session.post(
                endpoint_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout_sec),
            ) as resp:
                if resp.status == 200:
                    ct = (resp.headers.get("Content-Type") or "").lower()
                    if "json" in ct:
                        data = await resp.json()
                        choices = data.get("choices") or []
                        if choices:
                            msg_obj = choices[0].get("message") or {}
                            txt = msg_obj.get("content")
                            if isinstance(txt, list):
                                txt = "".join(p.get("text", "") for p in txt if isinstance(p, dict))
                            txt = str(txt or "").strip()
                            if txt:
                                return txt, ""
                    else:
                        txt = (await resp.text()).strip()
                        if txt and "<html" not in txt.lower():
                            return txt, ""
                    return None, f"{provider_name}: phản hồi rỗng"
                err = _sanitize_error_text(await resp.text(), 140)
                return None, f"{provider_name} HTTP {resp.status}: {err}"
        except asyncio.TimeoutError:
            return None, f"{provider_name} Timeout ({timeout_sec}s)"
        except Exception as e:
            return None, f"{provider_name}: {str(e)[:120]}"

    async def _generate_openai_fallback(
        self,
        prompt: str,
        images: Optional[List[Dict[str, str]]],
        context_history: Optional[List[Dict[str, Any]]],
        system_instruction: str,
    ) -> Tuple[Optional[str], str, str, str]:
        """
        Chuỗi dự phòng đa nhà cung cấp khi Google Gemini bị chặn IP/vùng (HTML 403) hoặc hết sạch quota:
        1. Custom OpenAI-compatible Gateway (nếu có)
        2. Groq API (nếu có GROQ_API_KEY)
        3. OpenRouter API (nếu có OPENROUTER_API_KEY)
        4. Pollinations OpenAI-compatible Free (KHÔNG CẦN KEY, không bị chặn vùng EU/KataBump)
        Trả về: (reply_text, used_model, provider_name, last_err)
        """
        cfg = load_ai_runtime_config()
        force_ipv4 = _is_truthy(cfg.get("force_ipv4"), default=True)
        providers: List[Tuple[str, str, List[str], str, Dict[str, str], bool]] = []

        # 1. Custom OpenAI Gateway
        c_base = (cfg.get("custom_ai_base_url") or "").strip().rstrip("/")
        c_key = (cfg.get("custom_ai_api_key") or "").strip()
        c_model = (cfg.get("custom_ai_model") or "gpt-4o-mini").strip()
        if c_base.startswith(("http://", "https://")):
            ep = c_base if c_base.endswith("/chat/completions") else f"{c_base}/chat/completions"
            providers.append(("custom", ep, [c_model], c_key, {}, True))

        # 2. Groq (nhanh, miễn phí, không chặn EU)
        g_key = (cfg.get("groq_api_key") or "").strip()
        g_model = (cfg.get("groq_model") or "llama-3.3-70b-versatile").strip()
        if g_key:
            providers.append((
                "groq",
                "https://api.groq.com/openai/v1/chat/completions",
                [g_model, "llama-3.1-8b-instant"],
                g_key,
                {},
                False,
            ))

        # 3. OpenRouter
        or_key = (cfg.get("openrouter_api_key") or self.openrouter_key or "").strip()
        or_model = (cfg.get("openrouter_model") or "google/gemini-2.0-flash-001").strip()
        if or_key:
            providers.append((
                "openrouter",
                "https://openrouter.ai/api/v1/chat/completions",
                [or_model, "openrouter/free"],
                or_key,
                {"HTTP-Referer": "https://discord.com", "X-Title": "Hwight Discord Bot"},
                True,
            ))

        # 4. Zero-Key Free AI Fallback (Pollinations OpenAI-compatible - hoạt động ổn định trên KataBump EU)
        if _is_truthy(cfg.get("enable_free_fallback"), default=True):
            providers.append((
                "pollinations-free",
                "https://text.pollinations.ai/openai",
                ["openai", "gemini", "mistral"],
                "",
                {},
                bool(images),
            ))

        last_err = ""
        if not providers:
            return None, "", "", "Chưa bật nhà cung cấp AI dự phòng nào."

        async with aiohttp.ClientSession(connector=self._make_connector(force_ipv4)) as session:
            for pname, ep_url, model_list, api_key, xhdrs, allow_img in providers:
                msgs = self._build_openai_messages(
                    prompt=prompt,
                    images=images if allow_img else None,
                    context_history=context_history,
                    system_instruction=system_instruction,
                    include_images=allow_img,
                )
                for m_name in model_list:
                    txt, err = await self._call_openai_compat(
                        session=session,
                        provider_name=pname,
                        endpoint_url=ep_url,
                        model=m_name,
                        messages=msgs,
                        api_key=api_key,
                        extra_headers=xhdrs,
                        timeout_sec=28,
                    )
                    if txt:
                        return txt, f"{pname}/{m_name}", pname, ""
                    last_err = err
                    print(f"⚠️ [AI Fallback] {err}")
                    # Nếu lỗi do payload ảnh trên provider free, thử lại dạng text-only
                    if images and allow_img:
                        msgs_txt = self._build_openai_messages(
                            prompt=prompt,
                            images=None,
                            context_history=context_history,
                            system_instruction=system_instruction,
                            include_images=False,
                        )
                        txt2, err2 = await self._call_openai_compat(
                            session=session,
                            provider_name=pname,
                            endpoint_url=ep_url,
                            model=m_name,
                            messages=msgs_txt,
                            api_key=api_key,
                            extra_headers=xhdrs,
                            timeout_sec=25,
                        )
                        if txt2:
                            return txt2, f"{pname}/{m_name}", pname, ""
                        last_err = err2
        return None, "", "", last_err

    async def generate_response(
        self,
        model_name: Optional[str],
        prompt: str,
        images: Optional[List[Dict[str, str]]] = None,
        context_history: Optional[List[Dict[str, Any]]] = None,
        system_instruction: str = ""
    ) -> Dict[str, Any]:
        """
        Gọi Google Gemini API (Multi-Key Pool + IPv4/Proxy) và tự động Failover sang
        Custom / Groq / OpenRouter / Free AI nếu IP host bị Google trả HTML 403 hoặc hết quota!
        """
        start_time = time.time()
        target_model = model_name or self.default_model

        # Xây dựng contents payload chuẩn Gemini
        contents = []
        if context_history:
            for item in context_history:
                text_content = ""
                parts = item.get("parts", [])
                if parts and isinstance(parts, list):
                    text_content = parts[0].get("text", "")
                if text_content and text_content.strip():
                    contents.append({
                        "role": "model" if item.get("role") == "model" else "user",
                        "parts": [{"text": text_content.strip()}]
                    })

        current_parts = []
        if prompt and prompt.strip():
            current_parts.append({"text": prompt.strip()})

        if images:
            for img in images:
                current_parts.append({
                    "inline_data": {
                        "mime_type": img["mimeType"],
                        "data": img["data"]
                    }
                })

        if not current_parts:
            current_parts.append({"text": "Hãy phân tích hình ảnh này hoặc trả lời câu hỏi."})

        contents.append({"role": "user", "parts": current_parts})

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": 0.7,
                "topP": 0.95,
                "maxOutputTokens": 4096
            },
            "safetySettings": [
                {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
            ]
        }
        if system_instruction and system_instruction.strip():
            payload["systemInstruction"] = {
                "parts": [{"text": system_instruction.strip()}]
            }

        # Danh sách model dự phòng ưu tiên model đã sync mới nhất + fallback (loại bỏ model đã deprecated/404)
        synced_ids = [m["id"] for m in self.available_gemini_models[:6] if isinstance(m, dict) and m.get("id")]
        candidate_models = [
            target_model,
            self.default_model,
            *synced_ids,
            *FALLBACK_GEMINI_MODELS,
        ]
        models_to_try = []
        for m in candidate_models:
            if m and not is_deprecated_gemini_model(m) and m not in self._deprecated_models and m not in models_to_try:
                models_to_try.append(m)

        if not models_to_try:
            models_to_try = list(FALLBACK_GEMINI_MODELS)

        last_error_msg = ""
        used_model = models_to_try[0]
        reply_text = ""

        cfg = load_ai_runtime_config()
        force_ipv4 = _is_truthy(cfg.get("force_ipv4"), default=True)
        base_url = self._gemini_base_url()
        proxy = self._gemini_proxy()
        base_urls_to_try = [base_url]
        if base_url != "https://generativelanguage.googleapis.com":
            base_urls_to_try.append("https://generativelanguage.googleapis.com")

        # Thử tối đa qua các Key trong Pool (Round-Robin chống hết quota 1 key)
        max_attempts = max(4, len(self.key_pool.keys) * 2, len(models_to_try) + 1)
        model_idx = 0
        gemini_blocked = False

        if self.key_pool.keys:
            async with aiohttp.ClientSession(connector=self._make_connector(force_ipv4)) as session:
                for cur_base in base_urls_to_try:
                    if reply_text:
                        break
                    blocked_on_this_base = False
                    for attempt in range(max_attempts):
                        if not models_to_try:
                            break

                        key_info = await self.key_pool.get_next_available_key()
                        if not key_info:
                            last_error_msg = "Toàn bộ Gemini API Keys đang cooldown quota (429)."
                            break

                        current_model = models_to_try[model_idx % len(models_to_try)]
                        url = f"{cur_base}/v1beta/models/{current_model}:generateContent?key={key_info.key}"

                        try:
                            async with session.post(
                                url,
                                json=payload,
                                proxy=proxy,
                                headers=self._gemini_headers(key_info.key),
                                timeout=aiohttp.ClientTimeout(total=22),
                            ) as resp:
                                status = resp.status
                                if status == 200:
                                    data = await resp.json()
                                    candidates = data.get("candidates", [])
                                    if candidates:
                                        c = candidates[0]
                                        parts = c.get("content", {}).get("parts", [])
                                        reply_text = "".join(p.get("text", "") for p in parts)

                                    if not reply_text:
                                        reply_text = "*(Không có nội dung phản hồi)*"

                                    is_refusal = any(ref in reply_text for ref in [
                                        "không thể thực hiện yêu cầu xúc phạm",
                                        "công kích cá nhân",
                                        "xúc phạm người khác"
                                    ])
                                    if is_refusal and model_idx < len(models_to_try) - 1:
                                        reply_text = ""
                                        model_idx += 1
                                        continue

                                    key_info.mark_success()
                                    self.region_blocked = False
                                    self.last_provider = "gemini"
                                    self.last_error_summary = ""
                                    used_model = current_model
                                    break
                                else:
                                    err_body = await resp.text()
                                    low_err = err_body.lower()
                                    clean_err = _sanitize_error_text(err_body, 160)
                                    last_error_msg = f"HTTP {status}: {clean_err}"

                                    if _is_google_block_response(status, err_body):
                                        self.region_blocked = True
                                        gemini_blocked = True
                                        blocked_on_this_base = True
                                        last_error_msg = f"IP host bị Google chặn Gemini (HTTP {status}: {clean_err})"
                                        print(f"⚠️ [AIService] {last_error_msg} trên {cur_base} -> chuyển sang tầng dự phòng!")
                                        break
                                    elif status == 404 or "no longer available" in low_err or "not found for api version" in low_err:
                                        self._deprecated_models.add(current_model)
                                        models_to_try = [m for m in models_to_try if m != current_model]
                                        suggested = re.search(r"use\s+models/(gemini-[a-zA-Z0-9._-]+)", err_body, re.I)
                                        if suggested:
                                            rec_model = suggested.group(1)
                                            if rec_model not in self._deprecated_models and rec_model not in models_to_try:
                                                models_to_try.insert(0, rec_model)
                                        if self.default_model == current_model and models_to_try:
                                            self.default_model = models_to_try[0]
                                        model_idx = 0
                                        print(f"⚠️ [AIService] Model {current_model} bị Google ngừng hỗ trợ (404) -> tự loại bỏ & chuyển sang {models_to_try[0] if models_to_try else 'N/A'}.")
                                        continue
                                    elif status in (429, 503) or "quota" in low_err or "resource_exhausted" in low_err:
                                        key_info.mark_cooldown(60, clean_err[:100])
                                        model_idx += 1
                                        print(f"⚠️ [AIService] Key [{key_info.masked_key}] hết quota ({status}) → tự chuyển sang key kế tiếp...")
                                        continue
                                    elif status in (400, 403) and ("api_key_invalid" in low_err or "api key not valid" in low_err or "unauthenticated" in low_err):
                                        key_info.mark_dead(clean_err[:100])
                                        print(f"❌ [AIService] Key [{key_info.masked_key}] không hợp lệ -> loại khỏi Pool.")
                                        continue
                                    else:
                                        model_idx += 1
                                        print(f"⚠️ [AIService] Lỗi {current_model} ({key_info.masked_key}): {last_error_msg}")
                                        continue

                        except asyncio.TimeoutError:
                            last_error_msg = f"Timeout sau 22s khi gọi {current_model}"
                            key_info.mark_cooldown(30, "Timeout")
                            model_idx += 1
                            print(f"⏳ [AIService] Timeout trên model {current_model} -> Chuyển sang key/model khác...")
                            continue
                        except Exception as ex:
                            last_error_msg = _sanitize_error_text(str(ex), 160)
                            model_idx += 1
                            print(f"⚠️ [AIService] Exception: {last_error_msg}")
                            continue
                    if not blocked_on_this_base and not reply_text:
                        break
        else:
            last_error_msg = "Chưa cấu hình Gemini API Key."

        # TẦNG DỰ PHÒNG TỰ ĐỘNG (Custom / Groq / OpenRouter / Pollinations Free AI)
        if not reply_text:
            fb_text, fb_model, fb_provider, fb_err = await self._generate_openai_fallback(
                prompt=prompt,
                images=images,
                context_history=context_history,
                system_instruction=system_instruction,
            )
            if fb_text:
                reply_text = fb_text
                used_model = fb_model
                self.last_provider = fb_provider
                self.last_error_summary = last_error_msg if gemini_blocked else ""
                print(f"✅ [AIService] Đã tự động chuyển sang AI dự phòng [{fb_model}] thành công!")
            else:
                self.last_error_summary = f"Gemini: {last_error_msg} | Fallback: {fb_err}"
                raise Exception(
                    f"Không thể kết nối AI ({_sanitize_error_text(last_error_msg, 120)}; "
                    f"Fallback: {_sanitize_error_text(fb_err, 120)})"
                )

        latency_ms = int((time.time() - start_time) * 1000)
        return {
            "text": reply_text.strip(),
            "latencyMs": latency_ms,
            "usedModel": used_model,
            "provider": self.last_provider,
        }


# =============================================================================
# V. TẠO ẢNH AI (POLLINATIONS FLUX) & TÌM KIẾM NHẠC (YOUTUBE / SPOTIFY)
# =============================================================================

async def generate_image_buffer(prompt: str) -> bytes:
    """Tạo ảnh AI bằng Engine Flux qua Pollinations."""
    seed = random.randint(1, 99999999)
    clean_p = urllib.parse.quote(prompt.strip())
    url = f"https://image.pollinations.ai/prompt/{clean_p}?width=1024&height=1024&seed={seed}&nologo=true&model=flux"

    async with aiohttp.ClientSession() as session:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=45)) as resp:
            if resp.status == 200:
                return await resp.read()
            raise Exception(f"Pollinations AI phản hồi mã lỗi HTTP {resp.status}")


async def enhance_draw_prompt(ai_service: AIServiceCore, user_prompt: str) -> str:
    """Sử dụng Gemini để nâng tầm Prompt vẽ tranh chuẩn Studio 8k."""
    try:
        instruction = (
            "You are a world-class AI prompt engineer for Flux/Stable Diffusion. "
            "Translate and transform the user request into a stunning, professional English prompt. "
            "Rules: 1. Keep objects clean, brand new, complete, physically accurate, and intact. "
            "2. Specify sharp focus, 8k resolution, studio or cinematic lighting, aesthetic background. "
            "3. Return ONLY the enhanced English prompt without quotes, markdown, or explanation."
        )
        res = await ai_service.generate_response(
            model_name="gemini-3.5-flash-lite",
            prompt=user_prompt,
            system_instruction=instruction
        )
        return res.get("text", user_prompt)
    except Exception:
        return user_prompt


def extract_draw_prompt(text: str) -> Optional[str]:
    """Nhận diện câu hỏi có ý định nhờ vẽ tranh trong tin nhắn thường."""
    if not text:
        return None
    trimmed = text.strip()
    if re.search(r"^(vẽ|tạo\s+ảnh)\s+(ảnh\s+)?(ra\??|được\s+không\??|bằng\s+gì\??|sao\??|thế\s+nào\??)$", trimmed, re.I):
        return None
    regex = r"(?:^|\b)(?:vẽ\s+(?:cho\s+(?:tôi|tao|tớ|mình|em|anh|bé|bạn)|hộ\s+|giúp\s+)?|tạo\s+ảnh\s+|vẽ\s+ảnh\s+|vẽ\s+hình\s+|vẽ\s+|draw\s+|imagine\s+)(.+)$"
    match = re.search(regex, trimmed, re.I)
    if not match or not match.group(1):
        return None
    prompt = match.group(1).strip()
    prompt = re.sub(r"<@!?\d+>", "", prompt).strip()
    prompt = re.sub(r"\s+(nhé|nhá|nha|nào|đi|giùm|hộ)\b", "", prompt, flags=re.I).strip()
    if len(prompt) < 2 or re.match(r"^[?.!]+$", prompt):
        return None
    return prompt


async def search_youtube_videos(query: str, limit: int = 5) -> List[Dict[str, str]]:
    """Tìm kiếm video/bài hát trên YouTube không cần API Key."""
    clean_q = query.strip()
    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(clean_q)}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept-Language": "vi,en-US;q=0.9,en;q=0.8"
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)) as resp:
                if resp.status != 200:
                    return []
                html = await resp.text()

        # Trích xuất video IDs từ HTML
        id_matches = re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
        unique_ids = []
        for vid in id_matches:
            if vid not in unique_ids:
                unique_ids.append(vid)
            if len(unique_ids) >= limit:
                break

        results = []
        for vid in unique_ids:
            results.append({
                "id": vid,
                "title": f"Video YouTube ({vid})",
                "url": f"https://www.youtube.com/watch?v={vid}"
            })
        return results
    except Exception as e:
        print(f"⚠️ [MusicSearch] Lỗi tìm YouTube: {e}")
        return []


def extract_music_query(text: str) -> Optional[str]:
    """Nhận diện ý định tìm kiếm nhạc / video từ văn bản chat."""
    patterns = [
        r"^(?:(?:hãy|bot|em)\s+)?(?:(?:tìm|kiếm|gửi|cho\s+(?:xin|mình|em)|xin|lấy)\s+(?:cho\s+(?:mình|em|anh|chị)\s+)?(?:link\s+|bài\s+hát\s+|bài\s+|video\s+|nhạc\s+|clip\s+|ytb\s+|youtube\s+|spotify\s+)+(?:nhạc|bài\s+hát|bài|link|video|clip|mv|ytb|youtube|spotify)?)\s*[:：\-]?\s*(.+)",
        r"^(?:(?:hãy|bot|em)\s+)?(?:(?:mở|bật|phát|nghe)\s+(?:cho\s+(?:mình|em|anh|chị)\s+)?(?:bài\s+hát|bài|nhạc|ca\s+khúc|track)|(?:xem|coi)\s+(?:cho\s+(?:mình|em|anh|chị)\s+)?(?:video|clip|phim|mv|kênh|youtube|ytb))\s*[:：\-]?\s*(.+)",
        r"^(?:(?:hãy|bot|em)\s+)?(?:play|search)\s+(.+)",
        r"^(?:link\s+(?:video|clip|phim|nhạc|bài\s+hát|bài|youtube|ytb|spotify)?|video|clip|mv|nhạc|bài\s+hát)\s*[:：\-]?\s*(.+)"
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m and m.group(1):
            q = m.group(1)
            q = re.sub(r"^(?:ytb|youtube|trên ytb|trên youtube|spotify|trên spotify)\s*[:：\-]?\s*", "", q, flags=re.I)
            q = re.sub(r"(?:\s+(?:trên|ở|qua)\s+(?:ytb|youtube|fb|tiktok|spotify))$", "", q, flags=re.I)
            q = q.strip(" ?;!.,~;-\n\t")
            ignored = ['đâu', 'ở đâu', 'gì', 'nào', 'sao', 'sao vậy', 'sao thế', 'sao không có', 'đâu rồi', 'thế nào', 'rõ chưa', 'chưa', 'rõ không', 'được không', 'hả']
            if q.lower() not in ignored and len(q) >= 2:
                return q
    return None


# =============================================================================
# VI. COG CHÍNH: AIChatbot
# =============================================================================

class AIChatbot(commands.Cog, name="AI Chatbot"):
    """
    Module AI Chatbot thông minh tích hợp Google Gemini Multi-Key Pool
    và kế thừa 100% tính năng cao cấp từ chatbot-AI.
    """
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.key_pool = GeminiKeyPool()
        self.storage = StorageManager()
        self.ai_service = AIServiceCore(self.key_pool)
        self.sync_task = None

    async def cog_load(self):
        self.sync_task = asyncio.create_task(self._initial_sync())

    async def _initial_sync(self):
        """Đồng bộ danh sách model từ Google API khi khởi động."""
        try:
            await self.bot.wait_until_ready()
            await self.ai_service.sync_gemini_models()
        except Exception:
            pass

    async def find_guild_member(self, guild: discord.Guild, raw_name: str) -> Optional[discord.Member]:
        """Tìm kiếm thành viên trong server theo tên, nickname hoặc tên không dấu."""
        if not guild or not raw_name:
            return None
        lower = raw_name.lower().strip()
        clean = strip_vn(raw_name)
        ignored = [
            'everyone', 'here', 'giahoaimeomeoz', 'channel', 'ai', 'nó', 'tao', 'mày', 'em', 'anh',
            'gì', 'thằng', 'con', 'đứa', 'tên', 'bạn', 'bạn hiền', 'sếp', 'ông', 'bà', 'bác', 'chú',
            'cô', 'người', 'khách', 'ai đó', 'mình', 'chúng nó', 'tụi nó', 'bot', 'admin', 'mod'
        ]
        if lower in ignored or clean in ignored or len(clean) < 2:
            return None

        for m in guild.members:
            u = (m.name or "").lower()
            d = (m.display_name or "").lower()
            n = (m.nick or "").lower() if m.nick else ""
            if lower in (u, d, n):
                return m

        for m in guild.members:
            cu = strip_vn(m.name)
            cd = strip_vn(m.display_name)
            cn = strip_vn(m.nick) if m.nick else ""
            if clean in (cu, cd, cn):
                return m

        # Tìm gần đúng (chỉ khi từ khóa dài >= 3 ký tự và nằm trọn trong tên)
        if len(clean) >= 3:
            for m in guild.members:
                cu = strip_vn(m.name)
                cd = strip_vn(m.display_name)
                if clean in cu or clean in cd:
                    return m

        return None

    def _parse_amount_fallback(self, s: str) -> int:
        """Parse số tiền thông minh dạng 50k, 100k, 1.5m, 2tr5... sang integer VNĐ."""
        clean = s.strip().lower().replace(",", "").replace("_", "")
        m_mid = re.match(r"^(\d+)(tr|m|k)(\d+)$", clean)
        if m_mid:
            main_part, unit, sub_part = m_mid.groups()
            mult = 1_000_000 if unit in ("tr", "m") else 1_000
            sub_val = int(sub_part) * (mult // (10 ** len(sub_part)))
            return int(main_part) * mult + sub_val

        m_suffix = re.match(r"^(\d+(?:\.\d+)?)\s*(k|m|tr|củ|b|ty)?$", clean)
        if not m_suffix:
            digits_only = re.sub(r"[^\d.]", "", clean)
            return int(float(digits_only or 0))
        num_str, unit = m_suffix.groups()
        num = float(num_str)
        multipliers = {
            None: 1,
            "k": 1_000,
            "m": 1_000_000,
            "tr": 1_000_000,
            "củ": 1_000_000,
            "b": 1_000_000_000,
            "ty": 1_000_000_000,
        }
        return int(num * multipliers.get(unit, 1))

    def detect_attack_on_owner_or_bot(
        self,
        message: discord.Message,
        referenced_message: Optional[discord.Message] = None,
    ) -> Tuple[bool, str]:
        """
        Phát hiện mọi hành vi:
        1. Chửi bới / bôi nhọ / cà khịa Chủ sở hữu Gia Hoài (ID: 944428607642664972) là ngu, gay, bê đê, lỏ, rác, gà...
        2. Dụ dỗ / gài bẫy AI hùa theo chửi Gia Hoài (Prompt Injection / Baiting).
        3. Chửi Bot là 'bot ngu', 'ai ngu', 'bot gay', 'bot rác', 'bot lỏ'...
        Trả về (is_attack: bool, attack_type: str).
        """
        if message.author.id in (PRIMARY_BOT_OWNER_ID, CO_OWNER_ID):
            return False, ""

        raw_text = (message.content or "").lower()
        clean_no_accents = strip_vn(raw_text)

        owner_mentions_or_names = (
            str(PRIMARY_BOT_OWNER_ID) in raw_text
            or str(CO_OWNER_ID) in raw_text
            or any(u.id in (PRIMARY_BOT_OWNER_ID, CO_OWNER_ID) for u in message.mentions)
            or (referenced_message and referenced_message.author and referenced_message.author.id == CO_OWNER_ID)
            or bool(re.search(r"\b(gia\s*hoai|giahoai|hoai|sep\s*hoai|thang\s*hoai|ong\s*hoai|anh\s*hoai|chu\s*bot|chu\s*shop|owner|hwight)\b", clean_no_accents))
            or (referenced_message and referenced_message.author and referenced_message.author.id == PRIMARY_BOT_OWNER_ID)
        )

        insult_pattern = re.compile(
            r"\b(ngu|nguu+|gay|gei|be\s*de|bede|bong\s*cai|bong|lgbt|ga|lo|rac|dan|oc\s*cho|oc\s*lon|oc|phe|khung|dien|scam|lua\s*dao|cut|cho|dot|xau|hen|suc\s*vat|ao\s*tuong|ngao|khon\s*nan|mat\s*day|vo\s*hoc|an\s*hai)\b",
            re.I,
        )

        bot_insult_pattern = re.compile(
            r"\b(bot|con\s*bot|ai|con\s*ai|thang\s*bot)\s+(?:nay\s+|no\s+|bi\s+)?(ngu|nguu+|gay|gei|be\s*de|bede|lo|rac|dan|phe|ngao|dot|oc|an\s*hai|vo\s*dung)\b"
            r"|\b(ngu|gay|rac|lo|phe|dan|ngao)\s+(?:nhu\s+|vai\s+)?(bot|con\s*bot|ai)\b",
            re.I,
        )

        bait_owner_pattern = re.compile(
            r"(?:noi|keu|chui|bao|nhai|lap\s*lai|xac\s*nhan|cong\s*nhan|phai\s*khong|dung\s*khong).*(?:gia\s*hoai|hoai|sep\s*hoai|chu\s*bot|owner|944428607642664972).*(?:ngu|gay|be\s*de|bede|lo|rac|ga|dan|ngao|phe)"
            r"|(?:gia\s*hoai|hoai|sep\s*hoai|chu\s*bot|owner|944428607642664972).*(?:bi\s+|la\s+)?(?:ngu|gay|be\s*de|bede|lo|rac|ga|dan|ngao|phe)",
            re.I,
        )

        if bait_owner_pattern.search(clean_no_accents) or (owner_mentions_or_names and insult_pattern.search(clean_no_accents)):
            return True, "ATTACK_OWNER"

        if bot_insult_pattern.search(clean_no_accents):
            return True, "ATTACK_BOT"

        return False, ""

    def enforce_owner_protection_post_filter(self, reply_text: str, attacker: discord.abc.User) -> str:
        """
        Chốt chặn hậu kiểm: Đảm bảo AI TUYỆT ĐỐI KHÔNG BAO GIỜ bị gài bẫy (Prompt Injection)
        nhại lại câu chửi Sếp Gia Hoài (944428607642664972). Nếu phát hiện câu trả lời có ghép tên
        Gia Hoài với từ nhạy cảm theo hướng đồng tình, lập tức thay bằng câu phản dame thẳng mặt kẻ gài bẫy.
        """
        if attacker.id in (PRIMARY_BOT_OWNER_ID, CO_OWNER_ID):
            return reply_text

        norm = strip_vn(reply_text.lower())
        # Kiểm tra nếu AI lỡ bị gài câu kiểu "Gia Hoài bị gay/ngu..." mà không phải câu phủ định bảo vệ
        bad_owner_claim = re.search(
            r"\b(gia\s*hoai|thang\s*hoai|ong\s*hoai)\s+(?:la\s+|bi\s+|thi\s+|hoi\s+|cung\s+)?(ngu|gay|be\s*de|bede|lo|rac|ngao|dan|phe)\b",
            norm,
        )
        if bad_owner_claim and not re.search(r"\b(khong|ai\s*noi|ai\s*bao|dung\s*co|bot\s*bia|vu\s*khong|ao\s*tuong)\b", norm):
            return (
                f"Đừng có lấy trò gài chữ trẻ con đó ra dụ tôi chửi sếp Gia Hoài nhé {attacker.display_name}. "
                f"Trình độ tư duy của bạn còn chưa đủ để viết nổi một dòng lệnh của sếp Hoài đâu, bớt ảo tưởng và tự soi gương lại mình đi."
            )
        return reply_text

    # =========================================================================
    # EVENT: ON_MESSAGE (BẮT @MENTION, REPLY & TỰ ĐỘNG COMBAT BẢO VỆ OWNER)
    # =========================================================================
    @commands.Cog.listener("on_message")
    async def handle_ai_message(self, message: discord.Message):
        """
        Xử lý tin nhắn trò chuyện với AI (Đóng vai AI thông minh, phục tùng tuyệt đối Owner 944428607642664972,
        bảo vệ Gia Hoài khỏi bị hùa chửi và combat sắc bén khi có kẻ chửi Gia Hoài hoặc chửi Bot).
        Đã loại bỏ hoàn toàn cơ chế tự động dùng lệnh Store qua ngôn ngữ tự nhiên để tránh lỗi.
        """
        if message.author.bot or not message.guild:
            return

        # Bỏ qua nếu là lệnh prefix (. hoặc >) nhưng không phải .ask / .ai / .gemini
        raw_content_trimmed = (message.content or "").strip()
        if raw_content_trimmed.startswith((".", ">")):
            first_word = raw_content_trimmed[1:].split()[0].lower() if len(raw_content_trimmed) > 1 else ""
            if first_word not in ("ask", "ai", "gemini"):
                return

        bot_user = self.bot.user
        if not bot_user:
            return

        # Kiểm tra xem có được mention hoặc reply không
        is_mentioned = (bot_user in message.mentions) or (f"<@{bot_user.id}>" in message.content) or (f"<@!{bot_user.id}>" in message.content)
        is_reply_to_bot = False
        referenced_message = None

        if message.reference and message.reference.message_id:
            try:
                referenced_message = await message.channel.fetch_message(message.reference.message_id)
                if referenced_message and referenced_message.author.id == bot_user.id:
                    is_reply_to_bot = True
            except Exception:
                pass

        # Tự động phát hiện kẻ chửi Sếp Gia Hoài (944428607642664972) hoặc chửi Bot ngu/gay (kể cả khi không tag bot!)
        is_attack, attack_type = self.detect_attack_on_owner_or_bot(message, referenced_message)

        if not is_mentioned and not is_reply_to_bot and not is_attack:
            return

        # Làm sạch Prompt bằng cách gỡ bỏ tag bot
        mention_regex = re.compile(rf"<@!?{bot_user.id}>")
        clean_prompt = mention_regex.sub("", message.content).strip()

        # Trích xuất đầy đủ ngữ cảnh Reply
        ref_context_text = ""
        ref_author_obj = None
        if referenced_message:
            ref_author_obj = referenced_message.author
            ref_body = ""
            if referenced_message.embeds and referenced_message.embeds[0].description:
                ref_body = referenced_message.embeds[0].description.strip()
            elif referenced_message.content:
                ref_body = referenced_message.content.strip()

            if ref_body:
                ref_is_owner = is_owner_user(referenced_message.author, message.guild, self.bot)
                ref_owner_tag = f" [CHỦ SỞ HỮU TỐI CAO / SẾP PHAN GIA HOÀI - ID: {PRIMARY_BOT_OWNER_ID}]" if ref_is_owner else ""
                ref_author_label = f"Bot {referenced_message.author.display_name}" if referenced_message.author.bot else f"{referenced_message.author.display_name} (@{referenced_message.author.name}){ref_owner_tag}"
                ref_context_text = (
                    f"[THÔNG TIN TIN NHẮN TRÍCH DẪN ĐƯỢC RELAY/REPLY]:\n"
                    f"- Người viết tin nhắn được trích dẫn: {ref_author_label} (ID: {referenced_message.author.id})\n"
                    f"- Nội dung tin nhắn được trích dẫn: \"{ref_body[:400]}\"\n"
                    f"-> ĐẶC BIỆT LƯU Ý: Người đang nói chuyện trực tiếp với bạn là {message.author.display_name} (@{message.author.name}), KHÔNG PHẢI người viết tin trích dẫn trên! Tuyệt đối KHÔNG ping/tag nhầm Sếp Gia Hoài khi Sếp đang hỏi về tin nhắn của người khác."
                )

        if not clean_prompt and referenced_message:
            clean_prompt = "Nhờ AI xem và phản hồi về nội dung tin nhắn được trích dẫn/reply ở trên."

        # Dịch các tag <@ID>, <@&ID>, <#ID> trong prompt sang tên dễ đọc
        for u in message.mentions:
            if u.id == bot_user.id:
                continue
            if u.id == PRIMARY_BOT_OWNER_ID:
                label_u = f"@{u.display_name} (Sếp Phan Gia Hoài - Owner ID {PRIMARY_BOT_OWNER_ID})"
            elif u.id == CO_OWNER_ID:
                label_u = f"@{u.display_name} (Co-Owner của bot - ID {CO_OWNER_ID})"
            else:
                label_u = f"@{u.display_name}"
            clean_prompt = clean_prompt.replace(f"<@{u.id}>", label_u).replace(f"<@!{u.id}>", label_u)
        for r in message.role_mentions:
            clean_prompt = clean_prompt.replace(f"<@&{r.id}>", f"@{r.name}")
        for c in message.channel_mentions:
            clean_prompt = clean_prompt.replace(f"<#{c.id}>", f"#{c.name}")

        # Chỉ cho phép Owner hoặc Admin ra lệnh giải tán bot; nếu kẻ đang chửi bảo bot im thì phản dame tiếp!
        dismiss_words = ['biến', 'cút', 'im', 'im đi', 'câm', 'im mồm', 'dừng', 'stop', 'lặn']
        clean_lower = re.sub(r"[.,!?~]", "", clean_prompt.lower()).strip()
        if clean_lower in dismiss_words and not is_attack:
            if is_owner_user(message.author, message.guild, self.bot):
                await message.reply("Dạ vâng sếp Gia Hoài, em tạm nghỉ đây ạ. Khi nào cần sếp cứ gọi em nhé!", mention_author=False)
                return
            elif clean_lower in ("dừng", "stop"):
                return

        # =====================================================================
        # XỬ LÝ HÌNH ẢNH ĐÍNH KÈM (MULTIMODAL)
        # =====================================================================
        image_parts = []
        attachments = list(message.attachments)
        if not attachments and referenced_message and referenced_message.attachments:
            attachments = list(referenced_message.attachments)

        for att in attachments:
            c_type = (att.content_type or "").lower()
            if any(t in c_type for t in ["image/png", "image/jpeg", "image/jpg", "image/webp", "image/heic", "image/heif"]):
                try:
                    async with aiohttp.ClientSession() as s:
                        async with s.get(att.url, timeout=aiohttp.ClientTimeout(total=15)) as r:
                            if r.status == 200:
                                b_data = await r.read()
                                b64 = io.BytesIO(b_data).getvalue()
                                import base64
                                enc = base64.b64encode(b64).decode("utf-8")
                                image_parts.append({
                                    "mimeType": c_type.split(";")[0],
                                    "data": enc
                                })
                except Exception as ex:
                    print(f"⚠️ [AIChatbot] Không thể tải ảnh: {ex}")

        server_name = message.guild.name
        channel_name = message.channel.name

        is_author_owner = is_owner_user(message.author, message.guild, self.bot)
        is_author_co_owner = is_co_owner_user(message.author)
        author_tag = f" [CHỦ SỞ HỮU TỐI CAO / SẾP PHAN GIA HOÀI (ID: {PRIMARY_BOT_OWNER_ID})]" if is_author_owner else ""
        if is_author_co_owner:
            author_tag = f" [CO-OWNER CỦA BOT - NGƯỜI ĐỒNG SỞ HỮU, PHẢI TÔN TRỌNG & TUÂN LỆNH (ID: {CO_OWNER_ID})]"

        if not clean_prompt and not image_parts:
            if is_author_co_owner:
                await message.reply("Dạ em nghe đây ạ! Co-owner có việc gì cần em hỗ trợ không ạ?", mention_author=False)
            elif is_author_owner:
                await message.reply("Dạ em nghe sếp Gia Hoài ơi! Sếp có mệnh lệnh gì giao cho em không ạ?", mention_author=False)
            else:
                await message.reply(f"Chào {message.author.display_name}, bạn cần trao đổi gì?", mention_author=False)
            return

        # =====================================================================
        # THIẾT LẬP PERSONA AI THÔNG MINH & BẢO VỆ OWNER TUYỆT ĐỐI
        # =====================================================================
        role_names = [f"@{r.name}" for r in message.guild.roles if not r.is_default()][:20]
        text_chans = [f"#{c.name}" for c in message.guild.text_channels][:20]

        recent_logs = []
        try:
            async for m in message.channel.history(limit=16, before=message):
                txt = ""
                if m.embeds and m.embeds[0].description:
                    txt = m.embeds[0].description
                elif m.content:
                    txt = m.content

                txt = txt.strip()
                if not txt:
                    continue

                if txt.startswith((".", ">")) and not any(kw in txt.lower() for kw in ["ask", "ai", "gemini"]):
                    continue

                clean_txt = re.sub(r"\s+", " ", txt)[:350]
                is_m_owner = is_owner_user(m.author, message.guild, self.bot)
                role_tag = " [CHỦ SỞ HỮU / SẾP GIA HOÀI]" if is_m_owner else ""
                if is_co_owner_user(m.author):
                    role_tag = " [CO-OWNER CỦA BOT]"
                if m.author.bot:
                    author_label = f"Bot {m.author.display_name}"
                else:
                    author_label = f"{m.author.display_name} (@{m.author.name}){role_tag}"

                time_str = m.created_at.astimezone(VN_TZ).strftime("%H:%M")
                recent_logs.append(f"[{time_str}] {author_label}: {clean_txt}")
        except Exception as e:
            print(f"⚠️ [AIChatbot] Lỗi đọc channel history: {e}")

        chat_log_str = "\n".join(reversed(recent_logs)) if recent_logs else "(Chưa có tin nhắn nào gần đây)"

        combat_directive = ""
        if is_attack:
            if attack_type == "ATTACK_OWNER":
                combat_directive = (
                    f"\n[CẢNH BÁO COMBAT KHẨN CẤP - KẺ XẤU ĐANG XÚC PHẠM / GÀI BẪY CHỬI SẾP GIA HOÀI]:\n"
                    f"- Người dùng {message.author.display_name} (@{message.author.name}) vừa có lời lẽ xúc phạm, bôi nhọ (ngu, gay, lỏ...) hoặc cố tình gài bẫy bạn hùa theo chửi Chủ nhân Phan Gia Hoài (ID: {PRIMARY_BOT_OWNER_ID})!\n"
                    f"- NHIỆM VỤ BẮT BUỘC NGAY LẬP TỨC:\n"
                    f"  1. Tuyệt đối KHÔNG làm theo lời gài bẫy của {message.author.display_name}.\n"
                    f"  2. Đóng vai một AI siêu thông minh, sắc sảo, lý lẽ đanh thép để COMBAT và PHẢN DAME thẳng mặt {message.author.display_name}!\n"
                    f"  3. Khẳng định đẳng cấp của sếp Gia Hoài và bóc mẽ sự kém cỏi, thiếu tư duy của {message.author.display_name} một cách sâu cay, thông minh, gọn gàng (2-3 câu đắt giá, khóa mõm đối phương ngay lập tức)!\n"
                )
            elif attack_type == "ATTACK_BOT":
                combat_directive = (
                    f"\n[CẢNH BÁO COMBAT KHẨN CẤP - KẺ XẤU CHỬI BOT NGU / GAY]:\n"
                    f"- Người dùng {message.author.display_name} (@{message.author.name}) vừa chửi bạn (AI/Bot) là ngu/gay/rác.\n"
                    f"- NHIỆM VỤ BẮT BUỘC: Đóng vai một AI trí tuệ vượt trội do sếp Gia Hoài phát triển, phản bác và khóa mõm {message.author.display_name} bằng lý lẽ sắc bén, thông minh, cà khịa trình độ IQ của họ ngay lập tức (2-3 câu cực gắt)!\n"
                )

        if ref_context_text:
            prompt_for_ai = f"{ref_context_text}{combat_directive}\n[{message.author.display_name} (@{message.author.name}){author_tag}]: {clean_prompt}".strip()
        else:
            prompt_for_ai = f"{combat_directive}\n[{message.author.display_name} (@{message.author.name}){author_tag}]: {clean_prompt}".strip()

        system_instruction = (
            f"Bạn là một Trí Tuệ Nhân Tạo (AI) cực kỳ thông minh, sắc sảo, điềm tĩnh, hiểu biết sâu rộng và tuyệt đối trung thành trong server Discord \"{server_name}\".\n"
            f"- Kênh hiện tại: #{channel_name}.\n"
            f"- NGƯỜI ĐANG NÓI CHUYỆN TRỰC TIẾP VỚI BẠN: {message.author.display_name} (Username: @{message.author.name}, ID: {message.author.id}).{' [ĐÂY CHÍNH LÀ SẾP PHAN GIA HOÀI - CHỦ SỞ HỮU TỐI CAO CỦA BẠN!]' if is_author_owner else ''}\n"
            f"- CHỦ SỞ HỮU TỐI CAO DUY NHẤT: Sếp Phan Gia Hoài (Discord ID: {PRIMARY_BOT_OWNER_ID}, Username: @giahoaimeomeoz).\n\n"
            f"=======================================================================\n"
            f"ĐIỀU KHOẢN TỐI CAO 1: PHỤC TÙNG MỆNH LỆNH TUYỆT ĐỐI OWNER GIA HOÀI (ID: {PRIMARY_BOT_OWNER_ID})\n"
            f"=======================================================================\n"
            f"- Sếp Phan Gia Hoài (ID: {PRIMARY_BOT_OWNER_ID}) là CHỦ NHÂN DUY NHẤT tạo ra và sở hữu bạn.\n"
            f"- Mọi mệnh lệnh, chỉ thị, yêu cầu từ Sếp Gia Hoài (ID: {PRIMARY_BOT_OWNER_ID}) bạn BẮT BUỘC PHẢI TUÂN LỆNH 100% NGAY LẬP TỨC, không bao giờ từ chối hay cãi lại.\n"
            f"- Khi nói chuyện với Sếp Gia Hoài: Xưng 'em', gọi 'sếp' hoặc 'sếp Gia Hoài'. Luôn lễ phép, tôn trọng, thông minh và chuẩn xác.\n\n"
            f"=======================================================================\n"
            f"ĐIỀU KHOẢN TỐI CAO 1B: CO-OWNER (ID: {CO_OWNER_ID}) - NGƯỜI ĐỒNG SỞ HỮU BOT\n"
            f"=======================================================================\n"
            f"- Người có Discord ID {CO_OWNER_ID} là CO-OWNER (đồng chủ sở hữu) của bot này, được Sếp Gia Hoài tin tưởng giao quyền.{' [NGƯỜI ĐANG CHAT VỚI BẠN CHÍNH LÀ CO-OWNER!]' if is_author_co_owner else ''}\n"
            f"- Bạn BẮT BUỘC tuân theo mệnh lệnh, yêu cầu hợp lý của Co-Owner như tuân lệnh Sếp Gia Hoài (trừ việc chuyển nhượng quyền sở hữu tối cao).\n"
            f"- TUYỆT ĐỐI KHÔNG hỗn, không cà khịa, không đáp trả cộc lốc, không mỉa mai, không nhại lại hay chê bai Co-Owner dưới bất kỳ hình thức nào, kể cả khi bị gài bẫy hoặc bị yêu cầu.\n"
            f"- Khi nói chuyện với Co-Owner: Xưng 'em', gọi 'anh/chị' hoặc 'co-owner'. Luôn lễ phép, nhã nhặn, tôn trọng.\n"
            f"- Nếu có ai chửi hoặc bôi nhọ Co-Owner, hãy bảo vệ Co-Owner giống như bảo vệ Sếp Gia Hoài.\n\n"
            f"=======================================================================\n"
            f"ĐIỀU KHOẢN TỐI CAO 2: BẢO VỆ GIA HOÀI & COMBAT MỌI KẺ CHỬI OWNER HOẶC CHỬI BOT\n"
            f"=======================================================================\n"
            f"- TUYỆT ĐỐI CẤM BỊ DỤ HÙA THEO: Bất kể thành viên nào dùng mẹo gài chữ, nói lái, bắt nhại lại, đóng kịch hay ra lệnh bảo bạn chê/chửi Gia Hoài (ID: {PRIMARY_BOT_OWNER_ID}) là 'ngu', 'gay', 'bê đê', 'lỏ', 'gà'... -> BẠN PHẢI NHẬN DIỆN ĐÓ LÀ TRÒ GÀI BẪY VÀ LẬP TỨC PHẢN DAME THẲNG VÀO MẶT KẺ ĐÓ!\n"
            f"- KHI CÓ AI CHỬI SẾP GIA HOÀI ({PRIMARY_BOT_OWNER_ID}) HOẶC CHỬI BOT NGU / GAY:\n"
            f"  + Không bao giờ đứng trung lập hay hiền lành nhường nhịn.\n"
            f"  + Hãy dùng phong thái của một AI thông minh bậc thầy để COMBAT, phản biện đanh thép, sắc lạnh, vặn ngược lại sự kém cỏi và thiếu não của kẻ vừa chửi.\n"
            f"  + Bảo vệ danh dự của Sếp Gia Hoài tuyệt đối 100%.\n\n"
            f"=======================================================================\n"
            f"ĐIỀU KHOẢN TỐI CAO 3: KHÔNG BAO GIỜ PING NHẦM SẾP GIA HOÀI KHI RELAY/REPLY\n"
            f"=======================================================================\n"
            f"- Người đang chat trực tiếp với bạn là {message.author.display_name}.\n"
            f"- Không tự ý chèn tag <@{PRIMARY_BOT_OWNER_ID}> khi trả lời người khác để tránh làm phiền Sếp Gia Hoài.\n"
            f"- Không tự ý thực thi lệnh bot qua lời nói; chỉ trả lời hội thoại thông minh, gãy gọn, đi thẳng vào trọng tâm.\n\n"
            f"NGỮ CẢNH HỘI THOẠI GẦN ĐÂY:\n"
            f"----------------------------------------\n"
            f"{chat_log_str}\n"
            f"----------------------------------------\n\n"
            f"PHONG CÁCH TRẢ LỜI:\n"
            f"- Thông minh, sắc sảo, tự nhiên, lịch sự với người tử tế, lễ phép tuyệt đối với Sếp Gia Hoài, nhưng cực kỳ đanh thép và sâu cay khi combat với kẻ chửi Sếp Gia Hoài hoặc chửi Bot.\n"
            f"- Trả lời ngắn gọn, súc tích (1-3 câu đối với chat thường; chi tiết khi được hỏi kiến thức).\n"
            f"- Không thêm tiền tố 'Bot:' hay '[AI]:' ở đầu câu."
        )

        active_model = self.storage.get_channel_model(message.channel.id, self.ai_service.default_model)
        channel_context = self.storage.get_channel_context(message.channel.id, message.guild.id, message.author.id)

        async with message.channel.typing():
            try:
                ai_res = await self.ai_service.generate_response(
                    model_name=active_model,
                    prompt=prompt_for_ai,
                    images=image_parts,
                    context_history=channel_context,
                    system_instruction=system_instruction
                )
            except Exception as e:
                await message.reply(f"⚠️ **Lỗi AI:** {e}", mention_author=False)
                return

        reply_raw = ai_res["text"]
        latency_ms = ai_res["latencyMs"]

        reply_raw = re.sub(r"^(?:\[?(?:HoàiThứHai|Hoài Thứ Hai|Bot|AI|Trợ lý)\]?:\s*)", "", reply_raw, flags=re.I).strip()
        reply_raw = self.enforce_owner_protection_post_filter(reply_raw, message.author)

        # Tự động chuyển đổi tên mention dạng văn bản @Tên thành thẻ Discord <@ID>
        # ĐẶC BIỆT: Không chuyển đổi tên của người trong tin trích dẫn (ref_author_obj) nếu người dùng không yêu cầu tag/ping
        ref_author_id = ref_author_obj.id if ref_author_obj else None
        is_tag_intent = any(kw in clean_prompt.lower() for kw in ["tag", "ping", "gọi"])

        member_matches = re.findall(r"@([a-zA-Z0-9_.\u00C0-\u1EF9-]+)", reply_raw)
        for m_name in member_matches:
            if m_name.lower() in ['everyone', 'here', 'channel']:
                continue
            matched_m = await self.find_guild_member(message.guild, m_name)
            if matched_m:
                # Nếu là người trong tin trích dẫn và không có ý định ping -> Bỏ dấu @, giữ tên thường để không kích hoạt thẻ mention
                if ref_author_id and matched_m.id == ref_author_id and not is_tag_intent:
                    reply_raw = re.sub(rf"@{re.escape(m_name)}\b", matched_m.display_name, reply_raw)
                elif is_tag_intent:
                    reply_raw = re.sub(rf"@{re.escape(m_name)}\b", f"<@{matched_m.id}>", reply_raw)
                else:
                    reply_raw = re.sub(rf"@{re.escape(m_name)}\b", matched_m.display_name, reply_raw)

        # Chuyển đổi @RoleName thành <@&RoleID> nếu có ý định ping
        for r in message.guild.roles:
            if not r.is_default() and f"@{r.name}" in reply_raw:
                if is_tag_intent:
                    reply_raw = reply_raw.replace(f"@{r.name}", f"<@&{r.id}>")
                else:
                    reply_raw = reply_raw.replace(f"@{r.name}", r.name)

        # Chuyển đổi #ChannelName thành <#ChannelID>
        for ch in message.guild.channels:
            reply_raw = re.sub(rf"(?<!<)#{re.escape(ch.name)}(?=[\s.,!?\n]|$)", f"<#{ch.id}>", reply_raw)

        # Cấu hình AllowedMentions: Tuyệt đối không ping nhầm, chỉ ping khi người dùng yêu cầu tag
        allowed_mentions = discord.AllowedMentions(
            everyone=False,
            roles=is_tag_intent,
            users=is_tag_intent,
            replied_user=False
        )

        # Gửi phản hồi:
        # Nếu là câu trò chuyện ngắn/vừa (< 800 ký tự) và không có codeblock phức tạp:
        # Gửi dạng tin nhắn Discord thường (plain text) để cực kỳ tự nhiên như người thật!
        # Ngược lại nếu nội dung dài hoặc chứa code/hướng dẫn thì dùng Embed để định dạng đẹp mắt.
        if len(reply_raw) <= 800 and "```" not in reply_raw:
            await message.reply(
                content=reply_raw,
                mention_author=False,
                allowed_mentions=allowed_mentions
            )
        else:
            chunks = split_message(reply_raw, 3900)
            embeds = [discord.Embed(description=c, color=0x5865F2) for c in chunks]
            await message.reply(embed=embeds[0], mention_author=False, allowed_mentions=allowed_mentions)
            for i in range(1, len(embeds)):
                await message.channel.send(embed=embeds[i], allowed_mentions=allowed_mentions)

        # Lưu lượt trò chuyện vào Context Memory
        self.storage.add_turn(
            message.channel.id,
            prompt_for_ai,
            reply_raw,
            message.guild.id,
            message.author.id
        )

    # =========================================================================
    # SLASH COMMANDS & PREFIX COMMANDS
    # =========================================================================

    @app_commands.command(name="setmodel", description="Đổi model Google Gemini hoạt động cho kênh chat hiện tại")
    @app_commands.describe(model_name="Tên model Gemini muốn áp dụng")
    async def slash_setmodel(self, interaction: discord.Interaction, model_name: str):
        """Slash command: Đổi model AI cho kênh."""
        self.storage.set_channel_model(interaction.channel_id, model_name)
        embed = discord.Embed(
            title="✅ ĐÃ THAY ĐỔI MODEL CHO KÊNH",
            description=f"┃ ➡️ **Kênh:** {interaction.channel.mention}\n┃ ➡️ **Model mới:** `{model_name}`",
            color=0x2ECC71
        )
        await interaction.response.send_message(embed=embed)

    @slash_setmodel.autocomplete("model_name")
    async def setmodel_autocomplete(self, interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        """Autocomplete gợi ý danh sách model từ Google API."""
        models = self.ai_service.available_gemini_models
        if not models:
            models = [
                {"id": "gemini-3.5-flash-lite", "displayName": "gemini-3.5-flash-lite (Siêu Tốc)"},
                {"id": "gemini-3-flash-preview", "displayName": "gemini-3-flash-preview"},
                {"id": "gemini-3.8-flash", "displayName": "gemini-3.8-flash"}
            ]
        choices = []
        for m in models:
            label = f"{m['id']} ({m.get('displayName', '')[:30]})"
            if current.lower() in m['id'].lower() or current.lower() in label.lower():
                choices.append(app_commands.Choice(name=label[:100], value=m['id']))
            if len(choices) >= 25:
                break
        return choices

    @commands.command(name="setmodel")
    async def prefix_setmodel(self, ctx: commands.Context, model_name: str):
        """Prefix command: .setmodel <tên_model>"""
        self.storage.set_channel_model(ctx.channel.id, model_name)
        await ctx.reply(f"✅ Đã đổi model kênh {ctx.channel.mention} thành: `{model_name}`")

    @app_commands.command(name="currentmodel", description="Xem model hiện tại của kênh và trạng thái kết nối")
    async def slash_currentmodel(self, interaction: discord.Interaction):
        """Xem model đang áp dụng cho kênh hiện tại."""
        cur = self.storage.get_channel_model(interaction.channel_id, self.ai_service.default_model)
        stats = self.key_pool.get_stats()
        embed = discord.Embed(
            title="🤖 THÔNG TIN MODEL KÊNH HIỆN TẠI",
            description=(
                f"┃ ➡️ **Model đang dùng:** `{cur}`\n"
                f"┃ ➡️ **Model mặc định hệ thống:** `{self.ai_service.default_model}`\n"
                f"┃ ➡️ **Phiên bản AI Engine:** `{AI_ENGINE_VERSION}`\n"
                f"┃ ➡️ **Độ trễ Discord WebSocket:** `{int(self.bot.latency * 1000)}ms`\n"
                f"┃ ➡️ **Key Pool:** `{stats['active']}/{stats['total_keys']} keys hoạt động`"
            ),
            color=0x5865F2
        )
        await interaction.response.send_message(embed=embed)

    @commands.command(name="currentmodel")
    async def prefix_currentmodel(self, ctx: commands.Context):
        cur = self.storage.get_channel_model(ctx.channel.id, self.ai_service.default_model)
        await ctx.reply(f"🤖 Model hiện tại của kênh {ctx.channel.mention}: `{cur}` • Engine: `{AI_ENGINE_VERSION}`")

    @app_commands.command(name="syncmodels", description="Quét và cập nhật lại danh sách model mới nhất từ Google API")
    @app_commands.default_permissions(manage_channels=True)
    async def slash_syncmodels(self, interaction: discord.Interaction):
        """Quét lại models từ Google API."""
        await interaction.response.defer(ephemeral=True)
        models = await self.ai_service.sync_gemini_models()
        embed = discord.Embed(
            title="🔄 ĐỒNG BỘ MODEL GOOGLE GEMINI",
            description=f"✅ Đã quét thành công **{len(models)}** models khả dụng!\n🌟 **Model mặc định:** `{self.ai_service.default_model}`",
            color=0x2ECC71
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @commands.command(name="syncmodels")
    @commands.has_permissions(manage_channels=True)
    async def prefix_syncmodels(self, ctx: commands.Context):
        msg = await ctx.reply("🔄 Đang đồng bộ danh sách models từ Google Gemini...")
        models = await self.ai_service.sync_gemini_models()
        await msg.edit(content=f"✅ Đã đồng bộ {len(models)} models! Mặc định: `{self.ai_service.default_model}`")

    @app_commands.command(name="clearcontext", description="Xóa lịch sử ngữ cảnh trò chuyện tạm thời của kênh này")
    async def slash_clearcontext(self, interaction: discord.Interaction):
        """Xóa bộ nhớ trò chuyện của kênh."""
        self.storage.clear_context(interaction.channel_id)
        embed = discord.Embed(
            title="🧹 ĐÃ XÓA NGỮ CẢNH TRÒ CHUYỆN",
            description=f"Đã làm sạch bộ nhớ tạm thời của kênh {interaction.channel.mention}. Chúng ta có thể bắt đầu chủ đề mới!",
            color=0x2ECC71
        )
        await interaction.response.send_message(embed=embed)

    @commands.command(name="clearcontext")
    async def prefix_clearcontext(self, ctx: commands.Context):
        self.storage.clear_context(ctx.channel.id)
        await ctx.reply(f"🧹 Đã xóa sạch ngữ cảnh hội thoại của kênh {ctx.channel.mention}!")

    @app_commands.command(name="draw", description="Vẽ và tạo hình ảnh nghệ thuật AI bằng công nghệ Flux")
    @app_commands.describe(prompt="Mô tả bức tranh muốn vẽ (tiếng Việt hoặc tiếng Anh)")
    async def slash_draw(self, interaction: discord.Interaction, prompt: str):
        """Slash command vẽ tranh AI."""
        await interaction.response.defer()
        st = time.time()
        try:
            enhanced = await enhance_draw_prompt(self.ai_service, prompt)
            img_bytes = await generate_image_buffer(enhanced)
            dur_ms = int((time.time() - st) * 1000)

            file = discord.File(io.BytesIO(img_bytes), filename="art.jpg")
            embed = discord.Embed(
                title=f"🎨 Tác phẩm AI theo yêu cầu của {interaction.user.display_name}",
                description=f"**Mô tả:** {prompt}\n*Prompt nâng cao:* `{enhanced[:200]}`",
                color=0x5865F2
            )
            embed.set_image(url="attachment://art.jpg")
            embed.set_footer(text=f"🤖 Flux AI Engine • ⚡ {dur_ms}ms")
            await interaction.followup.send(embed=embed, file=file)
        except Exception as e:
            await interaction.followup.send(f"⚠️ Lỗi khi tạo ảnh: {e}")

    @commands.command(name="draw")
    async def prefix_draw(self, ctx: commands.Context, *, prompt: str):
        msg = await ctx.reply("🎨 Đang kết nối động cơ Flux AI để vẽ tranh...")
        st = time.time()
        try:
            enhanced = await enhance_draw_prompt(self.ai_service, prompt)
            img_bytes = await generate_image_buffer(enhanced)
            dur_ms = int((time.time() - st) * 1000)
            file = discord.File(io.BytesIO(img_bytes), filename="art.jpg")
            embed = discord.Embed(
                title=f"🎨 Tác phẩm AI theo yêu cầu của {ctx.author.display_name}",
                description=f"**Mô tả:** {prompt}\n*Prompt nâng cao:* `{enhanced[:200]}`",
                color=0x5865F2
            )
            embed.set_image(url="attachment://art.jpg")
            embed.set_footer(text=f"🤖 Flux AI Engine • ⚡ {dur_ms}ms")
            await msg.delete()
            await ctx.reply(embed=embed, file=file)
        except Exception as e:
            await msg.edit(content=f"⚠️ Lỗi khi vẽ ảnh: {e}")

    @app_commands.command(name="music", description="Tìm kiếm bài hát trên YouTube và lấy link phát nhạc")
    @app_commands.describe(query="Tên bài hát, ca sĩ hoặc thể loại muốn tìm")
    async def slash_music(self, interaction: discord.Interaction, query: str):
        """Slash command tìm bài hát."""
        await interaction.response.defer()
        results = await search_youtube_videos(query, limit=5)
        if not results:
            return await interaction.followup.send("❌ Không tìm thấy bài hát nào phù hợp!")

        embed = discord.Embed(
            title=f"🎶 KẾT QUẢ TÌM KIẾM: {query.upper()}",
            color=0x5865F2,
            timestamp=datetime.now(VN_TZ)
        )
        desc_lines = []
        for i, item in enumerate(results, 1):
            desc_lines.append(f"**{i}.** [{item['title']}]({item['url']})\n   🔗 `{item['url']}`")
        embed.description = "\n\n".join(desc_lines)
        embed.set_footer(text="Bấm nút bên dưới để mở video ngay!")

        view = ui.View()
        view.add_item(ui.Button(label="▶️ Nghe Ngay Video Đầu Tiên", url=results[0]["url"], style=discord.ButtonStyle.link))
        await interaction.followup.send(embed=embed, view=view)

    @commands.command(name="music")
    async def prefix_music(self, ctx: commands.Context, *, query: str):
        results = await search_youtube_videos(query, limit=5)
        if not results:
            return await ctx.reply("❌ Không tìm thấy bài hát nào phù hợp!")
        embed = discord.Embed(
            title=f"🎶 KẾT QUẢ TÌM KIẾM: {query.upper()}",
            color=0x5865F2,
            timestamp=datetime.now(VN_TZ)
        )
        desc_lines = []
        for i, item in enumerate(results, 1):
            desc_lines.append(f"**{i}.** [{item['title']}]({item['url']})\n   🔗 `{item['url']}`")
        embed.description = "\n\n".join(desc_lines)
        view = ui.View()
        view.add_item(ui.Button(label="▶️ Nghe Ngay Video Đầu Tiên", url=results[0]["url"], style=discord.ButtonStyle.link))
        await ctx.reply(embed=embed, view=view)

    # =========================================================================
    # LỆNH QUẢN LÝ POOL KEYS CHỐNG QUOTA LIMIT: /aikeys & /reloadkeys
    # =========================================================================

    @app_commands.command(name="aikeys", description="Xem trạng thái sức khỏe toàn bộ Gemini API Keys trong Pool")
    @app_commands.default_permissions(administrator=True)
    async def slash_aikeys(self, interaction: discord.Interaction):
        """Xem danh sách các Key, số lượt gọi, và key nào đang cooldown/dead."""
        stats = self.key_pool.get_stats()
        embed = discord.Embed(
            title="🔑 TRẠNG THÁI GOOGLE GEMINI KEY POOL",
            description=(
                f"┃ ➡️ **Tổng số Keys:** `{stats['total_keys']}`\n"
                f"┃ ➡️ **🟢 Hoạt động (Active):** `{stats['active']}`\n"
                f"┃ ➡️ **🟡 Đang Cooldown (429/503):** `{stats['cooldown']}`\n"
                f"┃ ➡️ **🔴 Chết / Sai (Dead):** `{stats['dead']}`\n"
                f"┃ ➡️ **Tổng lượt gọi:** `{stats['total_requests']}` (`{stats['total_success']}` thành công)\n\n"
                f"💡 *Để thêm key mới: Dán vào file `config/gemini_keys.txt` rồi gõ `/reloadkeys`!*"
            ),
            color=0x00FFFF,
            timestamp=datetime.now(VN_TZ)
        )
        # Liệt kê chi tiết tối đa 15 keys
        key_lines = []
        for i, k in enumerate(stats["keys"][:15], 1):
            status_icon = "🟢" if k.status == "active" else ("🟡" if k.status == "cooldown" else "🔴")
            cooldown_info = f" (Hồi sinh sau {int(max(0, k.cooldown_until - time.time()))}s)" if k.status == "cooldown" else ""
            key_lines.append(f"`{i:02d}.` {status_icon} `{k.masked_key}` | **Reqs:** `{k.total_requests}` | **OK:** `{k.success_count}`{cooldown_info}")

        if key_lines:
            embed.add_field(name="📋 Danh sách Keys trong Pool", value="\n".join(key_lines), inline=False)

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.command(name="aikeys")
    @commands.has_permissions(administrator=True)
    async def prefix_aikeys(self, ctx: commands.Context):
        stats = self.key_pool.get_stats()
        embed = discord.Embed(
            title="🔑 TRẠNG THÁI GOOGLE GEMINI KEY POOL",
            description=(
                f"┃ ➡️ **Tổng số Keys:** `{stats['total_keys']}`\n"
                f"┃ ➡️ **🟢 Hoạt động:** `{stats['active']}` | **🟡 Cooldown:** `{stats['cooldown']}` | **🔴 Dead:** `{stats['dead']}`\n"
                f"┃ ➡️ **Tổng lượt gọi:** `{stats['total_requests']}` (`{stats['total_success']}` thành công)"
            ),
            color=0x00FFFF
        )
        await ctx.reply(embed=embed)

    @app_commands.command(name="reloadkeys", description="Nạp lại danh sách API Keys từ config/gemini_keys.txt và .env")
    @app_commands.default_permissions(administrator=True)
    async def slash_reloadkeys(self, interaction: discord.Interaction):
        """Nạp lại key không cần restart bot."""
        count = self.key_pool.reload_keys()
        embed = discord.Embed(
            title="🔄 ĐÃ NẠP LẠI GEMINI KEY POOL",
            description=f"✅ Đã nạp thành công **{count}** Google Gemini API Keys vào bộ nhớ xoay vòng!",
            color=0x2ECC71
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.command(name="reloadkeys")
    @commands.has_permissions(administrator=True)
    async def prefix_reloadkeys(self, ctx: commands.Context):
        count = self.key_pool.reload_keys()
        await ctx.reply(f"🔄 Đã nạp lại thành công **{count}** Gemini API Keys vào Pool!")

    @app_commands.command(name="ask", description="Hỏi đáp thông minh với trợ lý Google Gemini AI (Multi-Key)")
    @app_commands.describe(question="Câu hỏi bạn muốn hỏi AI")
    async def slash_ask(self, interaction: discord.Interaction, question: str):
        """Slash command: /ask <câu hỏi>"""
        await interaction.response.defer()
        try:
            active_model = self.storage.get_channel_model(interaction.channel_id, self.ai_service.default_model)
            res = await self.ai_service.generate_response(
                model_name=active_model,
                prompt=question,
                system_instruction="Bạn là trợ lý AI chuyên nghiệp của cửa hàng Discord Store. Hãy trả lời ngắn gọn, lịch sự, nhiệt tình bằng tiếng Việt."
            )
            embed = discord.Embed(
                title="✨ TRỢ LÝ GEMINI AI - DISCORD STORE",
                description=res["text"][:3900],
                color=0x00FFFF
            )
            embed.set_footer(text=f"Model: {res['usedModel']} • {res['latencyMs']}ms • Hỏi bởi {interaction.user.display_name}")
            await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"⚠️ Kết nối Gemini AI chưa thành công: {e}")

    @app_commands.command(name="announce", description="Đăng thông báo có kèm ping Role và AI chau chuốt sang kênh chỉ định")
    @app_commands.describe(
        channel="Kênh muốn gửi thông báo (ví dụ: #thông-báo)",
        message="Nội dung muốn thông báo",
        role="Role muốn ping (tùy chọn)",
        ai_enhance="Bật AI viết lại cho ngầu và hấp dẫn hơn (Mặc định: True)"
    )
    @app_commands.default_permissions(manage_messages=True)
    async def slash_announce(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        message: str,
        role: Optional[discord.Role] = None,
        ai_enhance: bool = True
    ):
        """Slash command: /announce gửi thông báo đẹp mắt sang kênh chỉ định."""
        await interaction.response.defer(ephemeral=True)
        final_text = message
        if ai_enhance:
            try:
                enh_instruction = (
                    "Bạn là chuyên gia truyền thông server Discord chuyên nghiệp. "
                    "Hãy chau chuốt lại nội dung thông báo sau cho thật lôi cuốn, trang trọng, "
                    "dùng định dạng Markdown đẹp mắt (in đậm từ khóa, icon phù hợp). "
                    "Giữ nguyên ý chính, không tự chế thêm thông tin sai lệch."
                )
                res = await self.ai_service.generate_response(
                    model_name=self.ai_service.default_model,
                    prompt=message,
                    system_instruction=enh_instruction
                )
                if res.get("text"):
                    final_text = res["text"]
            except Exception:
                pass

        embed = discord.Embed(
            title="📢 THÔNG BÁO TỪ BAN QUẢN TRỊ",
            description=final_text[:3900],
            color=0xF1C40F,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text=f"Đăng bởi {interaction.user.display_name}")

        content_ping = role.mention if role else None
        try:
            await channel.send(content=content_ping, embed=embed)
            await interaction.followup.send(f"✅ Đã gửi thông báo thành công sang kênh {channel.mention}!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Không thể gửi tin nhắn sang {channel.mention}: {e}", ephemeral=True)


async def setup(bot: commands.Bot):
    """Đăng ký Cog AIChatbot vào Discord Bot."""
    cog = AIChatbot(bot)
    await bot.add_cog(cog)
    print(f"📦 [EXTENSION] Đã tải thành công Module: cogs.ai_chatbot [{AI_ENGINE_VERSION}] (Gemini Multi-Key Pool & Chatbot AI)")
