# -*- coding: utf-8 -*-
"""
=============================================================================
COG: AUTOBOOST & OAUTH2 GUILD JOIN BOOSTING SYSTEM (VOLTRIX ENGINE)
Dành cho HwightSuperFriendZone Bot.
Cung cấp toàn diện tính năng:
  • Thêm & nạp kho token Nitro 1 tháng / 3 tháng (>addtokens)
  • Kiểm tra số lượng tồn kho theo thời gian thực (>bstock / >checkstock)
  • Lấy link mời Bot Trợ Thủ OAuth2 vào Server cần boost (>binvite)
  • Auto Boost Server qua OAuth2 Guilds.Join hoàn toàn không dính Captcha (>aboost)
  • Lọc sạch token trùng lặp, token die, token đã dùng (>cleandup, >checktokens, >cleanused)
  • Xuất token từ kho cho admin / khách (>give)
=============================================================================
"""

import os
import sys
import glob
import site
import re
import json
import time
import uuid
import random
import asyncio
import threading
import base64
import urllib.request
import urllib.error

for _local_sp in glob.glob(os.path.join(os.getcwd(), ".local", "lib", "python*", "site-packages")) + glob.glob(
    os.path.expanduser("~/.local/lib/python*/site-packages")
):
    if os.path.isdir(_local_sp) and _local_sp not in sys.path:
        sys.path.insert(0, _local_sp)

try:
    import requests
except ImportError:
    class _FallbackResponse:
        def __init__(self, status_code: int, text: str):
            self.status_code = status_code
            self.text = text

        def json(self):
            return json.loads(self.text) if self.text else {}

    class _FallbackRequests:
        @staticmethod
        def _req(method: str, url: str, headers=None, json_data=None, data=None, timeout=15, **kwargs):
            hdrs = dict(headers or {})
            body = None
            if json_data is not None:
                body = json.dumps(json_data).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/json")
            elif isinstance(data, str):
                body = data.encode("utf-8")
            elif isinstance(data, bytes):
                body = data
            req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return _FallbackResponse(resp.getcode(), resp.read().decode("utf-8", errors="replace"))
            except urllib.error.HTTPError as e:
                return _FallbackResponse(e.code, e.read().decode("utf-8", errors="replace"))

        @classmethod
        def get(cls, url, **kwargs):
            return cls._req("GET", url, **kwargs)

        @classmethod
        def post(cls, url, **kwargs):
            return cls._req("POST", url, json_data=kwargs.pop("json", None), **kwargs)

        @classmethod
        def put(cls, url, **kwargs):
            return cls._req("PUT", url, json_data=kwargs.pop("json", None), **kwargs)

    requests = _FallbackRequests()

# Fallback an toàn cho aiofiles nếu môi trường host chưa cài đặt
class AsyncFileWrapper:
    """Wrapper tương thích 100% với aiofiles.open() sử dụng I/O chuẩn của Python."""
    def __init__(self, filepath, mode="r", encoding="utf-8"):
        self.filepath = filepath
        self.mode = mode
        self.encoding = encoding
        self._f = None

    async def __aenter__(self):
        self._f = open(self.filepath, self.mode, encoding=self.encoding, errors="ignore")
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._f:
            self._f.close()

    async def readlines(self):
        return self._f.readlines()

    async def read(self):
        return self._f.read()

    async def write(self, data):
        return self._f.write(data)

class _AiofilesFallback:
    @staticmethod
    def open(filepath, mode="r", encoding="utf-8"):
        return AsyncFileWrapper(filepath, mode=mode, encoding=encoding)

try:
    import aiofiles
except ImportError:
    aiofiles = _AiofilesFallback()


if sys.platform.startswith("win"):
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
from urllib.parse import quote, urlparse, parse_qs
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple

import discord
from discord.ext import commands
from discord import ui

# Thử import tls_client, fallback nếu có bất kỳ vấn đề gì
try:
    import tls_client
    HAS_TLS_CLIENT = True
except ImportError:
    tls_client = None
    HAS_TLS_CLIENT = False

# Múi giờ Việt Nam
VN_TZ = timezone(timedelta(hours=7))

# Bảng màu chuẩn Store
COLOR_STORE = 0x2B2D31
COLOR_CYAN = 0x00FFFF
COLOR_GOLD = 0xF1C40F
COLOR_SUCCESS = 0x2ECC71
COLOR_DANGER = 0xE74C3C
COLOR_PRIMARY = 0x5865F2
COLOR_NITRO = 0xF47FFF   # Màu hồng tím đặc trưng Nitro Discord

# Cấu hình đường dẫn thư mục
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "boost_tokens_data")
CONFIG_PATH = os.path.join(BASE_DIR, "config", "bot_config.json")
PROXIES_PATH = os.path.join(BASE_DIR, "proxies.txt")
USED_TOKENS_PATH = os.path.join(BASE_DIR, "used_boost_tokens.txt")

# Discord Web Client Fingerprint
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
BUILD_NUMBER = 300000
CHROME_VERSION = "124.0.0.0"

SUPER_PROPERTIES = base64.b64encode(json.dumps({
    "os": "Windows",
    "browser": "Chrome",
    "device": "",
    "system_locale": "en-US",
    "browser_user_agent": USER_AGENT,
    "browser_version": CHROME_VERSION,
    "os_version": "10",
    "referrer": "https://discord.com",
    "referring_domain": "discord.com",
    "referrer_current": "https://discord.com",
    "referring_domain_current": "discord.com",
    "release_channel": "stable",
    "client_build_number": BUILD_NUMBER,
    "client_event_source": None
}, separators=(',', ':')).encode()).decode()

API_ENDPOINT = "https://discord.com/api/v9"
executor = ThreadPoolExecutor(max_workers=10)


def ensure_data_dirs():
    """Tự động đảm bảo các thư mục và file dữ liệu cần thiết tồn tại."""
    if not os.path.exists(DATA_DIR):
        os.makedirs(DATA_DIR, exist_ok=True)
    for fname in ["1m_tokens.txt", "3m_tokens.txt", "1m_used.txt", "3m_used.txt", "invalid_tokens.txt", "failed_tokens.txt"]:
        fpath = os.path.join(DATA_DIR, fname)
        if not os.path.exists(fpath):
            with open(fpath, "w", encoding="utf-8") as f:
                pass


def load_boost_config() -> Dict[str, Any]:
    """Tải cấu hình Bot Trợ Thủ OAuth2."""
    default_config = {
        "BOT_TOKEN": "",
        "CLIENT_ID": "",
        "CLIENT_SECRET": "",
        "REDIRECT_URI": "http://localhost:8080",
        "BOT_NAME": "TCL-boosting",
        "BOT_AVATAR": "",
        "DEFAULT_NICKNAME": "BoostByTCLStore"
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                default_config.update(cfg)
        except Exception as e:
            print(f"⚠️ [AUTOBOOST] Lỗi đọc {CONFIG_PATH}: {e}")

    # Fallback đọc từ .env nếu chưa có trong json
    if not default_config.get("BOT_TOKEN"):
        default_config["BOT_TOKEN"] = os.getenv("BOOST_BOT_TOKEN", "")
    if not default_config.get("CLIENT_ID"):
        default_config["CLIENT_ID"] = os.getenv("BOOST_CLIENT_ID", "")
    if not default_config.get("CLIENT_SECRET"):
        default_config["CLIENT_SECRET"] = os.getenv("BOOST_CLIENT_SECRET", "")
    if not default_config.get("REDIRECT_URI"):
        default_config["REDIRECT_URI"] = os.getenv("BOOST_REDIRECT_URI", "http://localhost:8080")

    return default_config


def save_boost_config(cfg: Dict[str, Any]):
    """Lưu cấu hình Bot Trợ Thủ OAuth2 vào file json."""
    cfg_dir = os.path.dirname(CONFIG_PATH)
    if not os.path.exists(cfg_dir):
        os.makedirs(cfg_dir, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=4, ensure_ascii=False)


class HelperInviteView(ui.View):
    """View cung cấp nút bấm trực quan để mời Bot Trợ Thủ vào server cần boost."""
    def __init__(self, invite_url: str):
        super().__init__(timeout=None)
        self.add_item(
            ui.Button(
                label="Mời Bot Trợ Thủ Vào Server",
                url=invite_url,
                style=discord.ButtonStyle.link,
                emoji="🤖"
            )
        )


class AddTokensModal(ui.Modal):
    """Form Modal nhập danh sách Token bảo mật cao, không gửi ra chat tránh Discord quét."""
    tokens_input = ui.TextInput(
        label="Danh sách Token Nitro (Mỗi token 1 dòng)",
        style=discord.TextStyle.paragraph,
        placeholder="Dán token tại đây (mỗi dòng 1 token)...\n🔒 Hoàn toàn bảo mật qua Form riêng tư, Discord không quét được!",
        required=True,
        max_length=4000
    )

    def __init__(self, cog: "AutoboostCog", token_type: int):
        super().__init__(title=f"📥 Nạp Token Nitro {token_type} Tháng")
        self.cog = cog
        self.token_type = token_type

    async def on_submit(self, interaction: discord.Interaction):
        raw_text = self.tokens_input.value.strip()
        lines = []
        for line in raw_text.splitlines():
            for piece in line.split():
                if piece.strip():
                    lines.append(piece.strip())

        if not lines:
            return await interaction.response.send_message("❌ Chưa nhập token nào!", ephemeral=True)

        ok, msg, info = await self.cog.process_added_tokens(lines, self.token_type)
        if not ok:
            return await interaction.response.send_message(msg, ephemeral=True)

        embed = discord.Embed(
            title=f"✅ ĐÃ NẠP TOKEN {self.token_type} THÁNG VÀO KHO AN TOÀN!",
            description=(
                f"• **Loại Token:** `{self.token_type} Tháng`\n"
                f"• **Số token đã thêm:** `+{info['added']}` token\n"
                f"• **Trùng lặp đã bỏ qua:** `{info['duplicates']}` token\n"
                f"• **Định dạng lỗi:** `{info['invalids']}` token\n"
                f"• **Tổng tồn kho hiện tại:** `{info['total']}` token (`{info['total'] * 2}` boosts)\n"
                f"• **File lưu trữ:** `boost_tokens_data/{self.token_type}m_tokens.txt`\n\n"
                "🔒 **BẢO MẬT TUYỆT ĐỐI:** Nạp qua Form Modal tương tác riêng tư, Discord **hoàn toàn KHÔNG THỂ quét** hay vô hiệu hóa token của bạn!"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text="HwightSuperFriendZone • AutoBoost Anti-Scan Engine")
        await interaction.response.send_message(embed=embed, ephemeral=True)


class AddTokensHubView(ui.View):
    """View cung cấp nút bấm mở Form Biểu Mẫu Modal nạp token bảo mật."""
    def __init__(self, cog: "AutoboostCog"):
        super().__init__(timeout=None)
        self.cog = cog

    @ui.button(label="📥 Nạp Token 1 Tháng (Form Modal)", style=discord.ButtonStyle.primary, emoji="⚡", custom_id="btn_add_1m_tokens")
    async def btn_add_1m(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(AddTokensModal(self.cog, 1))

    @ui.button(label="📥 Nạp Token 3 Tháng (Form Modal)", style=discord.ButtonStyle.success, emoji="💎", custom_id="btn_add_3m_tokens")
    async def btn_add_3m(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(AddTokensModal(self.cog, 3))

    @ui.button(label="📊 Xem Tồn Kho", style=discord.ButtonStyle.secondary, emoji="📦", custom_id="btn_view_stock_boost")
    async def btn_stock(self, interaction: discord.Interaction, button: ui.Button):
        stk_1 = self.cog.count_tokens(1)
        stk_3 = self.cog.count_tokens(3)
        await interaction.response.send_message(
            f"📦 **Tồn kho token hiện tại:**\n• **1 Tháng:** `{stk_1}` token (`{stk_1 * 2}` boosts)\n• **3 Tháng:** `{stk_3}` token (`{stk_3 * 2}` boosts)",
            ephemeral=True
        )


class SingleAddTokenView(ui.View):
    """View cung cấp 1 nút bấm trực tiếp mở Form Modal cho loại token cụ thể."""
    def __init__(self, cog: "AutoboostCog", token_type: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.token_type = token_type
        label = f"⚡ Bấm Để Mở Form Nạp {token_type} Tháng" if token_type == 1 else f"💎 Bấm Để Mở Form Nạp {token_type} Tháng"
        emoji = "⚡" if token_type == 1 else "💎"
        style = discord.ButtonStyle.primary if token_type == 1 else discord.ButtonStyle.success
        btn = ui.Button(label=label, emoji=emoji, style=style, custom_id=f"btn_single_add_{token_type}m")
        btn.callback = self.on_click
        self.add_item(btn)

    async def on_click(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AddTokensModal(self.cog, self.token_type))


class AutoboostCog(commands.Cog, name="AutoBoost"):
    """Cog quản lý kho token Nitro & Tự động Boost Server thông qua OAuth2."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        ensure_data_dirs()
        self.config = load_boost_config()

    def is_admin_or_owner(self, member: discord.Member) -> bool:
        """Kiểm tra quyền: Owner server, quyền Administrator, Manage Server, hoặc các role Admin/Staff."""
        if not isinstance(member, discord.Member):
            return True
        if member.guild and member.id == member.guild.owner_id:
            return True
        if member.guild_permissions.administrator or member.guild_permissions.manage_guild:
            return True
        if hasattr(member, "roles") and any(k in r.name.lower() for r in member.roles for k in ["admin", "quản lý", "qtv", "owner", "staff"]):
            return True
        return False

    async def cog_check(self, ctx: commands.Context) -> bool:
        """Kiểm tra quyền truy cập cho các lệnh trong Cog."""
        # Các lệnh công khai ai cũng gõ được
        if ctx.command and ctx.command.name in ["boostinvite", "binvite", "booststock", "bstock", "boosthelp"]:
            return True
        # Lệnh nạp token và boost yêu cầu Quản trị viên
        if not self.is_admin_or_owner(ctx.author):
            await ctx.reply("⛔ **Bạn không có quyền dùng lệnh này!** (Yêu cầu quyền Admin, Quản lý Server hoặc Owner).")
            return False
        return True

    def get_bot_token(self) -> str:
        return self.config.get("BOT_TOKEN", "").strip()

    def get_client_id(self) -> str:
        return self.config.get("CLIENT_ID", "").strip()

    def get_client_secret(self) -> str:
        return self.config.get("CLIENT_SECRET", "").strip()

    def get_redirect_uri(self) -> str:
        return self.config.get("REDIRECT_URI", "http://localhost:8080").strip()

    def get_auth_url(self) -> str:
        cid = self.get_client_id()
        redirect = quote(self.get_redirect_uri())
        return f"https://discord.com/api/oauth2/authorize?client_id={cid}&redirect_uri={redirect}&response_type=code&scope=identify%20guilds.join"

    def get_invite_url(self) -> str:
        cid = self.get_client_id()
        # permissions=67108865 (Create Instant Invite, Manage Server, Change Nickname) hoặc permissions=8 (Admin)
        return f"https://discord.com/oauth2/authorize?client_id={cid}&permissions=67108865&integration_type=0&scope=bot"

    # =========================================================================
    # HÀM XỬ LÝ TOKEN & PROXY
    # =========================================================================
    def extract_token(self, line: str) -> str:
        """Trích xuất token Discord sạch từ mọi định dạng (email:pass:token, mfa token, v.v.)."""
        if not line:
            return ""
        line = line.strip()
        # Regex tìm token dạng mfa hoặc token tiêu chuẩn
        match = re.search(r'(mfa\.[A-Za-z0-9_-]{50,100}|[A-Za-z0-9_-]{24,32}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{25,45})', line)
        if match:
            return match.group(1)

        delimiter = '|' if '|' in line else (':' if ':' in line else None)
        if delimiter:
            parts = [p.strip() for p in line.split(delimiter) if p.strip()]
            for p in parts:
                if len(p) >= 50 and '.' in p:
                    return p
            if len(parts) >= 3:
                return parts[2]
            elif len(parts) == 1:
                return parts[0]
        return line

    def censor_token(self, token: str) -> str:
        """Làm mờ token khi hiển thị trên Discord để bảo mật."""
        clean = self.extract_token(token)
        if len(clean) > 15:
            return clean[:8] + "..." + clean[-4:]
        elif len(clean) > 6:
            return clean[:4] + "..."
        return "***"

    def get_proxies_list(self) -> List[str]:
        """Đọc danh sách proxy từ file proxies.txt."""
        try:
            if os.path.exists(PROXIES_PATH):
                with open(PROXIES_PATH, "r", encoding="utf-8") as f:
                    return [l.strip() for l in f if l.strip() and not l.startswith("#")]
        except Exception:
            pass
        return []

    def format_proxy(self, proxy_str: str) -> Optional[str]:
        """Chuẩn hóa chuỗi proxy sang định dạng http://..."""
        if not proxy_str:
            return None
        proxy_str = proxy_str.strip()
        if proxy_str.startswith("http://") or proxy_str.startswith("https://") or proxy_str.startswith("socks5://"):
            return proxy_str
        parts = proxy_str.split(":")
        if len(parts) == 4:
            ip, port, user, pwd = parts
            return f"http://{user}:{pwd}@{ip}:{port}"
        elif len(parts) == 2:
            return f"http://{parts[0]}:{parts[1]}"
        return f"http://{proxy_str}"

    def create_tls_session(self, proxy: Optional[str] = None):
        """Khởi tạo TLS session giả lập Chrome để bypass Cloudflare / JA3 TLS Fingerprinting."""
        if HAS_TLS_CLIENT:
            try:
                session = tls_client.Session(client_identifier="chrome_124", random_tls_extension_order=True)
            except Exception:
                try:
                    session = tls_client.Session(client_identifier="chrome_120", random_tls_extension_order=True)
                except Exception:
                    session = requests.Session()
        else:
            session = requests.Session()

        if proxy:
            session.proxies = {"http": proxy, "https": proxy}
        return session

    def get_user_headers(self, token: str) -> Dict[str, str]:
        """Tạo headers tiêu chuẩn của trình duyệt Discord khi gửi request từ user token."""
        clean_token = self.extract_token(token)
        return {
            "Authorization": clean_token,
            "Origin": "https://discord.com",
            "Accept": "*/*",
            "X-Discord-Locale": "vi-VN",
            "X-Super-Properties": SUPER_PROPERTIES,
            "User-Agent": USER_AGENT,
            "Referer": "https://discord.com/channels/@me",
            "X-Debug-Options": "bugReporterEnabled",
            "Content-Type": "application/json"
        }

    # =========================================================================
    # CORE OAUTH2 BOOSTING LOGIC
    # =========================================================================
    def check_helper_bot_in_guild(self, guild_id: int) -> Tuple[bool, Optional[str], Optional[int]]:
        """
        Kiểm tra xem Bot Trợ Thủ (OAuth Joiner) đã có mặt trong Server cần boost hay chưa.
        Trả về: (đã_có_trong_server, tên_server, số_thành_viên).
        """
        bot_token = self.get_bot_token()
        if not bot_token:
            return False, None, None
        try:
            r = requests.get(
                f"{API_ENDPOINT}/guilds/{guild_id}",
                headers={"Authorization": f"Bot {bot_token}"},
                timeout=10
            )
            if r.status_code == 200:
                data = r.json()
                return True, data.get("name"), data.get("approximate_member_count")
            return False, None, None
        except Exception as e:
            print(f"⚠️ [check_helper_bot_in_guild] Lỗi: {e}")
            return False, None, None

    def exchange_code(self, code: str, proxy: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Đổi OAuth2 code lấy access_token từ Discord."""
        try:
            data = {
                "client_id": self.get_client_id(),
                "client_secret": self.get_client_secret(),
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.get_redirect_uri()
            }
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            session = self.create_tls_session(proxy)
            r = session.post(f"{API_ENDPOINT}/oauth2/token", data=data, headers=headers)
            if r.status_code == 200:
                return r.json()
            else:
                print(f"⚠️ [exchange_code] HTTP {r.status_code}: {r.text}")
                return None
        except Exception as e:
            print(f"⚠️ [exchange_code] Lỗi: {e}")
            return None

    def get_oauth_user_id(self, access_token: str, proxy: Optional[str] = None) -> Optional[str]:
        """Lấy Discord User ID của token thông qua OAuth2 access_token."""
        try:
            session = self.create_tls_session(proxy)
            r = session.get(
                f"{API_ENDPOINT}/users/@me",
                headers={"Authorization": f"Bearer {access_token}"}
            )
            if r.status_code == 200:
                data = r.json()
                return data.get("id")
        except Exception as e:
            print(f"⚠️ [get_oauth_user_id] Lỗi: {e}")
        return None

    def add_to_guild(self, access_token: str, user_id: str, guild_id: int) -> Tuple[bool, str]:
        """
        Dùng Bot Trợ Thủ để add user token vào Guild thông qua OAuth2 Guilds.Join.
        Bypass 100% Captcha và các yêu cầu invite link!
        """
        bot_token = self.get_bot_token()
        try:
            url = f"{API_ENDPOINT}/guilds/{guild_id}/members/{user_id}"
            headers = {
                "Authorization": f"Bot {bot_token}",
                "Content-Type": "application/json"
            }
            r = requests.put(url=url, headers=headers, json={"access_token": access_token}, timeout=10)
            if r.status_code in (201, 204):
                return True, "Thành công (Đã vào server)"
            else:
                try:
                    err_json = r.json()
                    err_msg = err_json.get("message", r.text)
                    err_code = err_json.get("code", 0)
                    if err_code == 30001:
                        return False, "Tài khoản đã đầy 100 server (Max guilds)"
                    elif err_code == 40007:
                        return False, "Tài khoản bị cấm (banned) khỏi server"
                    elif err_code == 50001:
                        return False, "Bot trợ thủ thiếu quyền mời thành viên"
                    return False, f"Lỗi add guild: {err_msg} (Mã: {err_code})"
                except Exception:
                    return False, f"Lỗi HTTP {r.status_code}"
        except Exception as e:
            return False, f"Lỗi kết nối add guild: {e}"

    def format_token_nickname(self, pattern: str, index: int) -> str:
        """
        Định dạng tên hiển thị cho token (Display Name / Biệt danh trong Server).
        Hỗ trợ các placeholder:
          • {i} hoặc {index} -> Số thứ tự (1, 2, 3...)
          • {0i} hoặc {0index} -> Số thứ tự có số 0 ở đầu (01, 02, 03...)
        Nếu không có placeholder, trả về nguyên mẫu tên (VD: BoostByTCLStore).
        """
        if not pattern:
            return ""
        res = pattern
        if "{0i}" in res:
            res = res.replace("{0i}", f"{index:02d}")
        if "{0index}" in res:
            res = res.replace("{0index}", f"{index:02d}")
        if "{i}" in res:
            res = res.replace("{i}", str(index))
        if "{index}" in res:
            res = res.replace("{index}", str(index))
        return res[:32]  # Giới hạn tối đa 32 ký tự theo chuẩn Discord nickname

    def get_user_id_from_token(self, token: str, proxy: Optional[str] = None) -> Optional[str]:
        """Lấy User ID của tài khoản từ token."""
        try:
            headers = {"Authorization": self.extract_token(token), "Content-Type": "application/json"}
            session = self.create_tls_session(proxy)
            r = session.get(f"{API_ENDPOINT}/users/@me", headers=headers, timeout=8)
            if r.status_code == 200:
                return r.json().get("id")
        except Exception:
            pass
        return None

    def rename_in_guild(self, token: str, guild_id: int, nickname: str, user_id: Optional[str] = None, proxy: Optional[str] = None):
        """
        Đổi tên hiển thị (nickname bình thường) của token trong Server.
        Áp dụng cơ chế 2 lớp:
          1. Token tự đổi nickname qua /guilds/{guild_id}/members/@me
          2. Nếu token không có quyền, Bot Trợ Thủ (có Manage Nicknames/Admin) sẽ đổi hộ qua /guilds/{guild_id}/members/{user_id}
        """
        if not nickname:
            return
        success = False
        clean_token = self.extract_token(token)
        try:
            headers = self.get_user_headers(clean_token)
            session = self.create_tls_session(proxy)
            session.headers.update(headers)
            r = session.patch(
                f"{API_ENDPOINT}/guilds/{guild_id}/members/@me",
                json={"nick": nickname},
                timeout=8
            )
            if r.status_code in (200, 204):
                success = True
        except Exception:
            pass

        # Lớp 2: Dùng Bot Trợ Thủ đổi hộ nếu token tự đổi chưa thành công
        if not success:
            bot_token = self.get_bot_token()
            if bot_token:
                if not user_id:
                    user_id = self.get_user_id_from_token(clean_token, proxy)
                if user_id:
                    try:
                        r2 = requests.patch(
                            f"{API_ENDPOINT}/guilds/{guild_id}/members/{user_id}",
                            headers={
                                "Authorization": f"Bot {bot_token}",
                                "Content-Type": "application/json"
                            },
                            json={"nick": nickname},
                            timeout=8
                        )
                        if r2.status_code in (200, 204):
                            success = True
                    except Exception as e:
                        print(f"⚠️ [rename_in_guild] Bot helper đổi nick lỗi: {e}")

    def authorizer(self, token: str, guild_id: int, nickname: Optional[str] = None, proxy: Optional[str] = None) -> Tuple[bool, str]:
        """
        Thực hiện toàn bộ quy trình Authorize OAuth2 -> Nhận Code -> Thêm vào Guild.
        """
        clean_token = self.extract_token(token)
        headers = self.get_user_headers(clean_token)
        session = self.create_tls_session(proxy)

        auth_url = self.get_auth_url()
        try:
            r = session.post(auth_url, headers=headers, json={"authorize": "true"})
            if r.status_code not in (200, 201, 204):
                try:
                    err_data = r.json()
                    err_code = err_data.get("code")
                    if err_code == 40002:
                        return False, "Token bị cờ cần verify SĐT/Email (Code 40002)"
                    elif r.status_code == 401:
                        return False, "Token không hợp lệ hoặc đã bị vô hiệu hóa (401 Unauthorized)"
                    return False, f"Không thể Authorize (HTTP {r.status_code}: {err_data.get('message', '')})"
                except Exception:
                    return False, f"Không thể Authorize (HTTP {r.status_code})"

            location = ""
            try:
                res_data = r.json()
                location = res_data.get("location", "")
            except Exception:
                location = r.headers.get("Location", "")

            if not location:
                return False, "Discord không trả về OAuth redirect location"

            # Parse mã code an toàn từ location URL
            parsed = urlparse(location)
            query_params = parse_qs(parsed.query)
            code_list = query_params.get("code")
            if not code_list or not code_list[0]:
                return False, f"Không tìm thấy code trong redirect URL: {location}"

            code = code_list[0]
            exchange = self.exchange_code(code, proxy)
            if not exchange:
                return False, "Không thể đổi mã OAuth code lấy access_token"

            access_token = exchange.get("access_token")
            user_id = self.get_oauth_user_id(access_token, proxy)
            if not user_id:
                return False, "Không thể lấy thông tin User ID từ access_token"

            # Thêm user vào Guild qua bot helper
            join_ok, join_msg = self.add_to_guild(access_token, user_id, guild_id)
            if not join_ok:
                return False, join_msg

            if nickname:
                threading.Thread(
                    target=self.rename_in_guild,
                    args=(clean_token, guild_id, nickname, user_id, proxy),
                    daemon=True
                ).start()

            return True, "Join thành công"
        except Exception as e:
            return False, f"Lỗi ngoại lệ khi authorize: {e}"

    def put_boosts(self, token: str, guild_id: int, nickname: Optional[str] = None, proxy: Optional[str] = None) -> Tuple[int, str]:
        """
        Tìm các slot boost trống của token và áp dụng vào Guild ID.
        Mỗi tài khoản Nitro thường có tối đa 2 lượt boost.
        """
        clean_token = self.extract_token(token)
        headers = self.get_user_headers(clean_token)
        session = self.create_tls_session(proxy)
        session.headers.update(headers)

        try:
            r = session.get(f"{API_ENDPOINT}/users/@me/guilds/premium/subscription-slots")
            if r.status_code != 200:
                try:
                    err_json = r.json()
                    if err_json.get("code") == 40002:
                        return 0, "Tài khoản cần verify SĐT để boost (Code 40002)"
                except Exception:
                    pass
                return 0, f"Không thể lấy danh sách slot boost (HTTP {r.status_code})"

            slots_data = r.json()
            if not isinstance(slots_data, list) or not slots_data:
                return 0, "Tài khoản không còn slot boost nào khả dụng"

            applied_boosts = 0
            for item in slots_data:
                if applied_boosts >= 2:
                    break
                slot_id = item.get("id")
                if not slot_id:
                    continue

                # Bỏ qua nếu slot đang được dùng cho server khác chưa gỡ
                if item.get("premium_guild_subscription"):
                    continue

                payload = {"user_premium_guild_subscription_slot_ids": [slot_id]}
                boost_r = session.put(
                    f"{API_ENDPOINT}/guilds/{guild_id}/premium/subscriptions",
                    json=payload
                )

                if boost_r.status_code in (200, 201, 204):
                    applied_boosts += 1
                    if nickname:
                        self.rename_in_guild(clean_token, guild_id, nickname, proxy=proxy)
                else:
                    print(f"⚠️ [put_boosts] Thất bại slot {slot_id}: HTTP {boost_r.status_code} - {boost_r.text}")

            if applied_boosts > 0:
                return applied_boosts, f"Đã áp dụng thành công {applied_boosts} lượt boost"
            else:
                return 0, "Không có slot boost nào áp dụng thành công (Có thể slot đang cooldown)"
        except Exception as e:
            return 0, f"Lỗi ngoại lệ khi boost: {e}"

    def process_single_token(self, token: str, guild_id: int, nickname: Optional[str] = None, proxy: Optional[str] = None) -> Tuple[bool, int, str]:
        """Quy trình tổng thể cho 1 token: Join Guild qua OAuth2 -> Boost -> Đổi Nickname -> Trả về kết quả."""
        join_ok, join_msg = self.authorizer(token, guild_id, nickname, proxy)
        if not join_ok:
            return False, 0, join_msg

        # Nghỉ ngắn 1.5s trước khi put boost để Discord cập nhật trạng thái thành viên
        time.sleep(1.5)

        boost_count, boost_msg = self.put_boosts(token, guild_id, nickname, proxy)
        if boost_count > 0:
            if nickname:
                self.rename_in_guild(token, guild_id, nickname, proxy=proxy)
            return True, boost_count, f"Thành công: Đã boost {boost_count} lần"
        else:
            return False, 0, f"Đã vào server nhưng không boost được: {boost_msg}"

    # =========================================================================
    # CÁC LỆNH DISCORD CHO NGƯỜI DÙNG & QUẢN TRỊ VIÊN
    # =========================================================================

    @commands.command(name="boostinvite", aliases=["binvite", "helperinvite", "botinvite"])
    async def cmd_boost_invite(self, ctx: commands.Context):
        """
        Hiển thị link mời Bot Trợ Thủ (OAuth Joiner) vào Server.
        Bắt buộc người dùng / khách hàng phải mời bot này vào server trước khi chạy lệnh boost.
        """
        invite_url = self.get_invite_url()
        client_id = self.get_client_id()
        bot_name = self.config.get("BOT_NAME", "Bot Trợ Thủ")

        embed = discord.Embed(
            title="🤖 LIÊN KẾT MỜI BOT TRỢ THỦ (OAUTH JOINER)",
            description=(
                f"Để tính năng **Tự Động Boost Server (`>aboost`)** có thể hoạt động mà **không bao giờ bị dính Captcha**,\n"
                f"bạn hoặc khách hàng **bắt buộc phải mời Bot Trợ Thủ vào Server cần boost trước!**\n\n"
                f"**Thông tin Bot Trợ Thủ:**\n"
                f"• **Tên Bot:** `{bot_name}`\n"
                f"• **Application ID:** `{client_id}`\n"
                f"• **Quyền yêu cầu:** `Manage Server` / `Create Instant Invite` / `Administrator`\n\n"
                f"👉 **Bấm vào nút bên dưới để thêm bot vào Server của bạn:**"
            ),
            color=COLOR_NITRO,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text="HwightSuperFriendZone • AutoBoost Engine")
        await ctx.reply(embed=embed, view=HelperInviteView(invite_url))

    @commands.command(name="booststock", aliases=["bstock", "checkstock", "showstock", "stockboost"])
    async def cmd_boost_stock(self, ctx: commands.Context):
        """Hiển thị số lượng token Nitro 1 tháng & 3 tháng hiện có trong kho."""
        stock_data = {}
        for t_type in [1, 3]:
            file_path = os.path.join(DATA_DIR, f"{t_type}m_tokens.txt")
            used_file_path = os.path.join(DATA_DIR, f"{t_type}m_used.txt")

            try:
                async with aiofiles.open(file_path, mode="r", encoding="utf-8") as f:
                    lines = await f.readlines()
                stock_data[f"{t_type}m"] = len([l.strip() for l in lines if l.strip()])
            except FileNotFoundError:
                stock_data[f"{t_type}m"] = 0

            try:
                async with aiofiles.open(used_file_path, mode="r", encoding="utf-8") as f:
                    lines = await f.readlines()
                stock_data[f"{t_type}m_used"] = len(set([l.strip() for l in lines if l.strip()]))
            except FileNotFoundError:
                stock_data[f"{t_type}m_used"] = 0

        invalid_file_path = os.path.join(DATA_DIR, "invalid_tokens.txt")
        try:
            async with aiofiles.open(invalid_file_path, mode="r", encoding="utf-8") as f:
                lines = await f.readlines()
            stock_data["invalids"] = len([l.strip() for l in lines if l.strip()])
        except FileNotFoundError:
            stock_data["invalids"] = 0

        proxies = self.get_proxies_list()

        # Kiểm tra trạng thái Helper Bot
        bot_token = self.get_bot_token()
        client_id = self.get_client_id()
        bot_status_str = "🟢 Đang hoạt động" if (bot_token and client_id) else "🔴 Chưa cấu hình Token/Client ID"

        total_available = stock_data["1m"] + stock_data["3m"]
        total_boosts_possible = total_available * 2

        embed = discord.Embed(
            title="🚀 BẢNG THỐNG KÊ TỒN KHO TOKEN NITRO BOOST",
            description=(
                f"Tổng số token khả dụng: **`{total_available}` token** (Tương đương tối đa **`{total_boosts_possible}` Boost**)\n\n"
                f"**📦 KHO TOKEN SẴN SÀNG:**\n"
                f"• <:nitro:1479808795898020012> **Token Nitro 1 Tháng :** `{stock_data['1m']}` token (`{stock_data['1m'] * 2}` boosts)\n"
                f"• <:nitro:1479808795898020012> **Token Nitro 3 Tháng :** `{stock_data['3m']}` token (`{stock_data['3m'] * 2}` boosts)\n\n"
                f"**📜 LỊCH SỬ & DỌN DẸP:**\n"
                f"• 🔄 **Đã sử dụng (1 Tháng) :** `{stock_data['1m_used']}` token\n"
                f"• 🔄 **Đã sử dụng (3 Tháng) :** `{stock_data['3m_used']}` token\n"
                f"• ❌ **Token không hợp lệ    :** `{stock_data['invalids']}` token\n"
                f"• 🌐 **Proxy đang kết nối    :** `{len(proxies)}` proxy\n\n"
                f"**🤖 BOT TRỢ THỦ OAUTH2:**\n"
                f"• **Trạng thái :** {bot_status_str}\n"
                f"• **Tên Bot    :** `{self.config.get('BOT_NAME', 'TCL-boosting')}`\n"
                f"• **Client ID  :** `{client_id}`\n"
                f"• **Tên Token  :** `{self.config.get('DEFAULT_NICKNAME', 'BoostByTCLStore')}`"
            ),
            color=COLOR_NITRO,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text="Dùng lệnh >addtokens để nạp thêm | >aboost để boost server")
        await ctx.reply(embed=embed, view=HelperInviteView(self.get_invite_url()))

    def count_tokens(self, token_type: int) -> int:
        """Đếm nhanh số lượng token trong kho."""
        file_path = os.path.join(DATA_DIR, f"{token_type}m_tokens.txt")
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                    return len([l.strip() for l in f if l.strip()])
            except Exception:
                pass
        return 0

    async def process_added_tokens(self, raw_tokens_input: List[str], token_type: int) -> Tuple[bool, str, Dict[str, Any]]:
        """Hàm dùng chung xử lý làm sạch, lọc trùng lặp và ghi token vào kho."""
        file_path = os.path.join(DATA_DIR, f"{token_type}m_tokens.txt")
        existing_lines = []
        if os.path.exists(file_path):
            try:
                async with aiofiles.open(file_path, mode="r", encoding="utf-8") as f:
                    existing_lines = [l.strip() for l in await f.readlines() if l.strip()]
            except Exception:
                pass

        existing_keys = {self.extract_token(l) for l in existing_lines if self.extract_token(l)}

        new_tokens = []
        duplicates_count = 0
        invalid_format_count = 0

        for raw_line in raw_tokens_input:
            clean = self.extract_token(raw_line)
            if not clean:
                invalid_format_count += 1
                continue
            if clean in existing_keys:
                duplicates_count += 1
                continue
            existing_keys.add(clean)
            new_tokens.append(raw_line)

        if not new_tokens:
            return False, f"⚠️ **Không có token mới nào được thêm!**\n• Trùng lặp đã bỏ qua: `{duplicates_count}`\n• Định dạng lỗi: `{invalid_format_count}`", {}

        async with aiofiles.open(file_path, mode="a", encoding="utf-8") as f:
            await f.write("\n".join(new_tokens) + "\n")

        total_in_stock = len(existing_lines) + len(new_tokens)
        info = {
            "added": len(new_tokens),
            "duplicates": duplicates_count,
            "invalids": invalid_format_count,
            "total": total_in_stock,
            "file": file_path
        }
        return True, "Thành công", info

    @commands.command(name="addtokens", aliases=["addtoken", "baddtoken", "naptoken"])
    async def cmd_add_tokens(self, ctx: commands.Context, token_type: Optional[int] = None, *, tokens_text: Optional[str] = None):
        """
        Nạp token vào kho dữ liệu (Chống Discord quét).
        - Gõ `>addtokens`: Mở bảng Form Biểu Mẫu (Modal) riêng tư bảo mật 100%.
        - Gõ `>addtokens 1`: Mở ngay nút bấm Form Nạp Token 1 Tháng.
        - Gõ `>addtokens 3`: Mở ngay nút bấm Form Nạp Token 3 Tháng.
        - Gõ `>addtokens 1` kèm file đính kèm `.txt`.
        """
        # Nếu không có file đính kèm và không có text
        if not ctx.message.attachments and not tokens_text:
            if token_type == 1:
                embed = discord.Embed(
                    title="⚡ NẠP TOKEN NITRO 1 THÁNG (ANTI-SCAN)",
                    description=(
                        "👉 **Bấm nút bên dưới để mở Form Biểu Mẫu (Modal) dán token 1 Tháng:**\n\n"
                        "• Dán nhiều dòng token cùng lúc an toàn\n"
                        "• Hoàn toàn riêng tư qua Interaction Modal, **Discord không thể quét hay thu hồi token!**"
                    ),
                    color=COLOR_NITRO,
                    timestamp=datetime.now(VN_TZ)
                )
                embed.set_footer(text="HwightSuperFriendZone • Form Modal Anti-Scan")
                return await ctx.reply(embed=embed, view=SingleAddTokenView(self, 1))
            elif token_type == 3:
                embed = discord.Embed(
                    title="💎 NẠP TOKEN NITRO 3 THÁNG (ANTI-SCAN)",
                    description=(
                        "👉 **Bấm nút bên dưới để mở Form Biểu Mẫu (Modal) dán token 3 Tháng:**\n\n"
                        "• Dán nhiều dòng token cùng lúc an toàn\n"
                        "• Hoàn toàn riêng tư qua Interaction Modal, **Discord không thể quét hay thu hồi token!**"
                    ),
                    color=COLOR_NITRO,
                    timestamp=datetime.now(VN_TZ)
                )
                embed.set_footer(text="HwightSuperFriendZone • Form Modal Anti-Scan")
                return await ctx.reply(embed=embed, view=SingleAddTokenView(self, 3))
            else:
                embed = discord.Embed(
                    title="📦 TRUNG TÂM NẠP TOKEN VÀO KHO (ANTI-SCAN DISCORD)",
                    description=(
                        "⚠️ **CẢNH BÁO BẢO MẬT:**\n"
                        "Khi dán token trực tiếp vào tin nhắn chat, bot quét của Discord sẽ phát hiện và **reset/thu hồi token ngay lập tức!**\n\n"
                        "🔒 **HÃY DÙNG FORM BIỂU MẪU (MODAL) BẢO MẬT:**\n"
                        "• Bấm nút bên dưới để mở Form nhập token riêng tư (chỉ bạn thấy, không gửi ra chat).\n"
                        "• Hoặc gửi file `.txt` chứa danh sách token đính kèm lệnh `>addtokens 1`."
                    ),
                    color=COLOR_NITRO,
                    timestamp=datetime.now(VN_TZ)
                )
                embed.set_footer(text="HwightSuperFriendZone • Form Modal Anti-Scan")
                return await ctx.reply(embed=embed, view=AddTokensHubView(self))

        if token_type not in [1, 3]:
            return await ctx.reply("❌ **Loại token không hợp lệ!** Vui lòng chọn `1` (1 tháng) hoặc `3` (3 tháng). Hoặc gõ `>addtokens` để mở Form Biểu Mẫu.")

        # Nếu user dán token dạng văn bản chat: XÓA NGAY LẬP TỨC để tránh bot Discord quét
        if tokens_text:
            try:
                await ctx.message.delete()
            except Exception:
                pass

        raw_tokens_input = []

        # Nếu có file đính kèm dạng text
        if ctx.message.attachments:
            for att in ctx.message.attachments:
                if att.filename.endswith((".txt", ".log", ".csv")):
                    try:
                        content_bytes = await att.read()
                        text = content_bytes.decode("utf-8", errors="ignore")
                        for line in text.splitlines():
                            if line.strip():
                                raw_tokens_input.append(line.strip())
                    except Exception as e:
                        return await ctx.reply(f"❌ Lỗi khi đọc file đính kèm `{att.filename}`: {e}")

        # Nếu có text nhập trực tiếp
        if tokens_text:
            for line in tokens_text.splitlines():
                for piece in line.split():
                    if piece.strip():
                        raw_tokens_input.append(piece.strip())

        if not raw_tokens_input:
            return await ctx.reply("❌ Không tìm thấy token hợp lệ nào để thêm!")

        ok, msg, info = await self.process_added_tokens(raw_tokens_input, token_type)
        if not ok:
            return await ctx.reply(msg)

        embed = discord.Embed(
            title="✅ ĐÃ NẠP TOKEN VÀO KHO THÀNH CÔNG!",
            description=(
                f"• **Loại Token:** `{token_type} Tháng`\n"
                f"• **Số token đã thêm:** `+{info['added']}` token\n"
                f"• **Trùng lặp bỏ qua:** `{info['duplicates']}` token\n"
                f"• **Định dạng lỗi:** `{info['invalids']}` token\n"
                f"• **Tổng tồn kho hiện tại:** `{info['total']}` token (`{info['total'] * 2}` boosts)\n"
                f"• **File lưu trữ:** `boost_tokens_data/{token_type}m_tokens.txt`\n\n"
                "🔒 *Tin nhắn chứa token (nếu có) đã được tự động xóa để tránh bị Discord quét!*"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text="HwightSuperFriendZone • AutoBoost Engine")
        await ctx.reply(embed=embed)

    @commands.command(name="checktokens", aliases=["checktoken", "bchecktoken"])
    @commands.has_permissions(administrator=True)
    async def cmd_check_tokens(self, ctx: commands.Context, token_type: int):
        """Kiểm tra toàn bộ token trong kho xem còn sống (live) hay đã die/invalid."""
        if token_type not in [1, 3]:
            return await ctx.reply("❌ **Loại token không hợp lệ!** Dùng `1` (1 tháng) hoặc `3` (3 tháng).")

        file_path = os.path.join(DATA_DIR, f"{token_type}m_tokens.txt")
        if not os.path.exists(file_path):
            return await ctx.reply(f"❌ File `{file_path}` không tồn tại!")

        async with aiofiles.open(file_path, mode="r", encoding="utf-8") as f:
            raw_lines = [l.strip() for l in await f.readlines() if l.strip()]

        if not raw_lines:
            return await ctx.reply(f"⚠️ Kho token `{token_type} Tháng` hiện đang trống!")

        prog_msg = await ctx.reply(f"⏳ **Đang kiểm tra `{len(raw_lines)}` token trong kho `{token_type} Tháng`...**")

        proxies = self.get_proxies_list()
        valid_tokens = []
        invalid_tokens = []

        def check_token_live(tok_raw):
            clean = self.extract_token(tok_raw)
            prx = self.format_proxy(random.choice(proxies)) if proxies else None
            session = self.create_tls_session(prx)
            headers = {"Authorization": clean, "Content-Type": "application/json"}
            try:
                r = session.get(f"{API_ENDPOINT}/users/@me", headers=headers)
                return r.status_code == 200
            except Exception:
                return False

        loop = asyncio.get_event_loop()
        for idx, line in enumerate(raw_lines, 1):
            is_live = await loop.run_in_executor(executor, check_token_live, line)
            if is_live:
                valid_tokens.append(line)
            else:
                invalid_tokens.append(line)

            if idx % 10 == 0 or idx == len(raw_lines):
                try:
                    await prog_msg.edit(content=f"⏳ **Đang kiểm tra: `{idx}/{len(raw_lines)}` token... (Sống: {len(valid_tokens)} | Chết: {len(invalid_tokens)})**")
                except Exception:
                    pass
            await asyncio.sleep(0.3)

        # Cập nhật lại kho chỉ giữ token sống
        async with aiofiles.open(file_path, mode="w", encoding="utf-8") as f:
            await f.write("\n".join(valid_tokens) + ("\n" if valid_tokens else ""))

        # Ghi các token chết vào invalid_tokens.txt
        if invalid_tokens:
            invalid_file = os.path.join(DATA_DIR, "invalid_tokens.txt")
            async with aiofiles.open(invalid_file, mode="a", encoding="utf-8") as f:
                await f.write("\n".join(invalid_tokens) + "\n")

        embed = discord.Embed(
            title="🔍 KẾT QUẢ KIỂM TRA KHO TOKEN",
            description=(
                f"• **Loại Token:** `{token_type} Tháng`\n"
                f"• **Tổng số kiểm tra:** `{len(raw_lines)}` token\n"
                f"• ✅ **Hợp lệ (Sống):** `{len(valid_tokens)}` token (Đã lưu lại vào kho)\n"
                f"• ❌ **Không hợp lệ (Chết):** `{len(invalid_tokens)}` token (Đã chuyển sang `invalid_tokens.txt`)"
            ),
            color=COLOR_SUCCESS if valid_tokens else COLOR_DANGER,
            timestamp=datetime.now(VN_TZ)
        )
        await prog_msg.edit(content=None, embed=embed)

    @commands.command(name="cleandup", aliases=["cleanduptokens", "bcleandup"])
    @commands.has_permissions(administrator=True)
    async def cmd_clean_dup(self, ctx: commands.Context, token_type: int):
        """Lọc bỏ các token trùng lặp trong kho."""
        if token_type not in [1, 3]:
            return await ctx.reply("❌ **Loại token không hợp lệ!** Dùng `1` hoặc `3`.")

        file_path = os.path.join(DATA_DIR, f"{token_type}m_tokens.txt")
        if not os.path.exists(file_path):
            return await ctx.reply(f"❌ File `{file_path}` không tồn tại.")

        async with aiofiles.open(file_path, mode="r", encoding="utf-8") as f:
            tokens = [l.strip() for l in await f.readlines() if l.strip()]

        if not tokens:
            return await ctx.reply("⚠️ Không có token nào trong kho để lọc.")

        seen = set()
        unique = []
        for line in tokens:
            clean = self.extract_token(line)
            key = clean if clean else line
            if key not in seen:
                seen.add(key)
                unique.append(line)

        removed = len(tokens) - len(unique)
        async with aiofiles.open(file_path, mode="w", encoding="utf-8") as f:
            await f.write("\n".join(unique) + ("\n" if unique else ""))

        await ctx.reply(f"✅ **Đã lọc bỏ `{removed}` token trùng lặp!** Hiện còn `{len(unique)}` token duy nhất trong kho.")

    @commands.command(name="cleantokens", aliases=["bcleantokens", "clearstocktokens"])
    @commands.has_permissions(administrator=True)
    async def cmd_clean_tokens(self, ctx: commands.Context, token_type: int):
        """Xóa sạch toàn bộ token của loại 1 tháng hoặc 3 tháng trong kho."""
        if token_type not in [1, 3]:
            return await ctx.reply("❌ **Loại token không hợp lệ!** Dùng `1` hoặc `3`.")

        file_path = os.path.join(DATA_DIR, f"{token_type}m_tokens.txt")
        if os.path.exists(file_path):
            open(file_path, "w", encoding="utf-8").close()
            await ctx.reply(f"🗑️ **Đã xóa sạch toàn bộ token trong kho `{token_type} Tháng`!**")
        else:
            await ctx.reply(f"❌ File `{file_path}` không tồn tại.")

    @commands.command(name="cleanused", aliases=["bcleanused"])
    @commands.has_permissions(administrator=True)
    async def cmd_clean_used(self, ctx: commands.Context):
        """Dọn dẹp danh sách token đã dùng."""
        for t in [1, 3]:
            fpath = os.path.join(DATA_DIR, f"{t}m_used.txt")
            if os.path.exists(fpath):
                open(fpath, "w", encoding="utf-8").close()
        if os.path.exists(USED_TOKENS_PATH):
            open(USED_TOKENS_PATH, "w", encoding="utf-8").close()
        await ctx.reply("🗑️ **Đã xóa sạch toàn bộ danh sách token đã sử dụng!**")

    @commands.command(name="cleaninvalid", aliases=["bcleaninvalid"])
    @commands.has_permissions(administrator=True)
    async def cmd_clean_invalid(self, ctx: commands.Context):
        """Dọn dẹp danh sách token invalid."""
        fpath = os.path.join(DATA_DIR, "invalid_tokens.txt")
        if os.path.exists(fpath):
            open(fpath, "w", encoding="utf-8").close()
        await ctx.reply("🗑️ **Đã xóa sạch danh sách token invalid!**")

    @commands.command(name="give", aliases=["givetokens", "bgive"])
    @commands.has_permissions(administrator=True)
    async def cmd_give_tokens(self, ctx: commands.Context, token_type: int, count: int):
        """Rút token từ kho để gửi cho admin / khách hàng."""
        if token_type not in [1, 3]:
            return await ctx.reply("❌ **Loại token không hợp lệ!** Dùng `1` hoặc `3`.")
        if count <= 0:
            return await ctx.reply("❌ Số lượng token phải lớn hơn 0.")

        file_path = os.path.join(DATA_DIR, f"{token_type}m_tokens.txt")
        if not os.path.exists(file_path):
            return await ctx.reply("❌ Kho token này không tồn tại.")

        async with aiofiles.open(file_path, mode="r", encoding="utf-8") as f:
            tokens = [l.strip() for l in await f.readlines() if l.strip()]

        if len(tokens) < count:
            return await ctx.reply(f"❌ **Không đủ token trong kho!** Hiện chỉ còn `{len(tokens)}` token.")

        tokens_to_give = tokens[:count]
        remaining = tokens[count:]

        async with aiofiles.open(file_path, mode="w", encoding="utf-8") as f:
            await f.write("\n".join(remaining) + ("\n" if remaining else ""))

        text_content = "\n".join(tokens_to_give)

        # Gửi qua tin nhắn riêng (DM) hoặc file nếu dài
        try:
            if len(text_content) <= 1800:
                await ctx.author.send(f"📦 **Đây là `{count}` token Nitro `{token_type} Tháng` của bạn:**\n```{text_content}```")
            else:
                tmp_file = os.path.join(DATA_DIR, f"give_{ctx.author.id}_{int(time.time())}.txt")
                async with aiofiles.open(tmp_file, "w", encoding="utf-8") as f:
                    await f.write(text_content)
                await ctx.author.send(
                    content=f"📦 **Đây là file chứa `{count}` token Nitro `{token_type} Tháng`:**",
                    file=discord.File(tmp_file, filename=f"tokens_{token_type}m_{count}.txt")
                )
                try:
                    os.remove(tmp_file)
                except Exception:
                    pass
            await ctx.reply(f"✅ **Đã rút `{count}` token từ kho và gửi vào tin nhắn riêng (DM) của {ctx.author.mention}!**")
        except discord.Forbidden:
            # Nếu user khóa DM thì gửi trực tiếp tại kênh
            await ctx.reply("⚠️ Bạn đang khóa DM! Bot không thể gửi tin nhắn riêng cho bạn.")

    @commands.command(name="boostconfig", aliases=["setboostconfig", "bconfig"])
    @commands.has_permissions(administrator=True)
    async def cmd_boost_config(self, ctx: commands.Context, key: Optional[str] = None, *, value: Optional[str] = None):
        """
        Xem hoặc cấu hình Bot Trợ Thủ OAuth2.
        Cú pháp xem: >boostconfig
        Cú pháp cập nhật: >boostconfig BOT_TOKEN <token_mới>
        Các key hỗ trợ: BOT_TOKEN, CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, BOT_NAME, DEFAULT_NICKNAME
        """
        if not key:
            bot_token = self.get_bot_token()
            censored_token = (bot_token[:10] + "..." + bot_token[-5:]) if len(bot_token) > 15 else "Chưa cài đặt"
            default_nick = self.config.get("DEFAULT_NICKNAME", "BoostByTCLStore")
            embed = discord.Embed(
                title="⚙️ CẤU HÌNH BOT TRỢ THỦ OAUTH2",
                description=(
                    f"• **BOT_TOKEN         :** `{censored_token}`\n"
                    f"• **CLIENT_ID         :** `{self.get_client_id() or 'Chưa cài đặt'}`\n"
                    f"• **CLIENT_SECRET     :** `{'***' if self.get_client_secret() else 'Chưa cài đặt'}`\n"
                    f"• **REDIRECT_URI      :** `{self.get_redirect_uri()}`\n"
                    f"• **BOT_NAME          :** `{self.config.get('BOT_NAME', 'TCL-boosting')}`\n"
                    f"• **DEFAULT_NICKNAME  :** `{default_nick}` (Tên nhận diện token)\n\n"
                    f"👉 **Cú pháp thay đổi:** `>boostconfig <KEY> <GIÁ_TRỊ>`\n"
                    f"Ví dụ 1: `>boostconfig DEFAULT_NICKNAME BoostByTCLStore`\n"
                    f"Ví dụ 2: `>setboostnick BoostByTCLStore`"
                ),
                color=COLOR_PRIMARY,
                timestamp=datetime.now(VN_TZ)
            )
            return await ctx.reply(embed=embed)

        key_upper = key.strip().upper()
        allowed_keys = ["BOT_TOKEN", "CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI", "BOT_NAME", "DEFAULT_NICKNAME"]
        if key_upper not in allowed_keys:
            return await ctx.reply(f"❌ Key không hợp lệ! Chỉ hỗ trợ: `{', '.join(allowed_keys)}`")

        if not value:
            return await ctx.reply(f"❌ Vui lòng cung cấp giá trị mới cho `{key_upper}`!")

        self.config[key_upper] = value.strip()
        save_boost_config(self.config)
        await ctx.reply(f"✅ Đã cập nhật thành công `{key_upper}` vào cấu hình Bot Trợ Thủ!")

    @commands.command(name="setboostnick", aliases=["setupnick", "setnick", "boostnick"])
    @commands.has_permissions(administrator=True)
    async def cmd_set_boost_nick(self, ctx: commands.Context, *, nickname: Optional[str] = None):
        """
        Cài đặt tên nhận diện mặc định (Display Name / Biệt danh trong server) cho token khi boost.
        Cú pháp: >setboostnick <tên_nhận_diện>
        Ví dụ 1: >setboostnick BoostByTCLStore
        Ví dụ 2: >setboostnick BoostByTCLStore #{i}  (Tự động đổi thành #1, #2, #3...)
        Để xem tên hiện tại: >setboostnick
        """
        if not nickname:
            current_nick = self.config.get("DEFAULT_NICKNAME", "BoostByTCLStore")
            embed = discord.Embed(
                title="🏷️ CẤU HÌNH TÊN NHẬN DIỆN TOKEN",
                description=(
                    f"• **Tên nhận diện mặc định hiện tại:** `{current_nick}`\n\n"
                    f"👉 **Để thay đổi, hãy gõ:** `>setboostnick <tên_mới>`\n"
                    f"• *Ví dụ 1:* `>setboostnick BoostByTCLStore`\n"
                    f"• *Ví dụ 2 (Đánh số):* `>setboostnick BoostByTCLStore #{{i}}` -> `#1, #2...`\n"
                    f"• *Ví dụ 3:* `>setboostnick TCL Store | Booster`\n\n"
                    f"💡 *Khi chạy lệnh `>aboost`, nếu không nhập tên riêng, bot sẽ tự động áp dụng tên này cho tất cả token!*"
                ),
                color=COLOR_NITRO,
                timestamp=datetime.now(VN_TZ)
            )
            return await ctx.reply(embed=embed)

        clean_nick = nickname.strip()
        if len(clean_nick) > 32:
            return await ctx.reply("❌ **Tên quá dài!** Biệt danh Discord tối đa chỉ được 32 ký tự.")

        self.config["DEFAULT_NICKNAME"] = clean_nick
        save_boost_config(self.config)

        sample_preview = self.format_token_nickname(clean_nick, 1)
        sample_preview_2 = self.format_token_nickname(clean_nick, 2)

        embed = discord.Embed(
            title="✅ ĐÃ CẬP NHẬT TÊN NHẬN DIỆN TOKEN THÀNH CÔNG!",
            description=(
                f"• **Tên thiết lập:** `{clean_nick}`\n"
                f"• **Xem trước token 1:** `{sample_preview}`\n"
                f"• **Xem trước token 2:** `{sample_preview_2}`\n\n"
                f"🎉 Từ bây giờ, mỗi khi bạn chạy `>aboost`, tất cả các token Nitro đưa vào server sẽ tự động được đổi sang tên này để nhận diện thương hiệu Store của bạn!"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text="HwightSuperFriendZone • AutoBoost Engine")
        await ctx.reply(embed=embed)

    @commands.command(name="renameserver", aliases=["renametokens", "massnick", "nicktokens"])
    @commands.has_permissions(administrator=True)
    async def cmd_rename_server(self, ctx: commands.Context, guild_id: int, token_type: int, *, new_nickname: Optional[str] = None):
        """
        Đổi biệt danh nhận diện cho toàn bộ token trong một server đã boost.
        Cú pháp: >renameserver <guild_id> <1|3> [tên_mới]
        Ví dụ: >renameserver 1234567890 1 BoostByTCLStore
        (Nếu không nhập tên mới, sẽ lấy tên mặc định đã cài ở >setboostnick)
        """
        target_name = new_nickname.strip() if new_nickname else self.config.get("DEFAULT_NICKNAME", "BoostByTCLStore")

        tokens_to_check = []
        for fname in [f"{token_type}m_tokens.txt", f"{token_type}m_used.txt"]:
            fpath = os.path.join(DATA_DIR, fname)
            if os.path.exists(fpath):
                async with aiofiles.open(fpath, "r", encoding="utf-8") as f:
                    lines = await f.readlines()
                    for l in lines:
                        cl = self.extract_token(l)
                        if cl and cl not in tokens_to_check:
                            tokens_to_check.append(cl)

        if not tokens_to_check:
            return await ctx.reply(f"❌ Không tìm thấy token loại `{token_type} Tháng` nào trong dữ liệu.")

        prog_msg = await ctx.reply(f"⏳ **Đang đổi tên nhận diện sang `{target_name}` cho các token trong Server `{guild_id}`...**")

        proxies = self.get_proxies_list()
        success_count = 0
        loop = asyncio.get_event_loop()

        for idx, tok in enumerate(tokens_to_check, 1):
            prx = self.format_proxy(random.choice(proxies)) if proxies else None
            formatted_nick = self.format_token_nickname(target_name, idx)

            def do_rename(t, g, n, p):
                u_id = self.get_user_id_from_token(t, p)
                self.rename_in_guild(t, g, n, u_id, p)
                return True

            await loop.run_in_executor(executor, do_rename, tok, guild_id, formatted_nick, prx)
            success_count += 1
            if idx % 5 == 0 or idx == len(tokens_to_check):
                try:
                    await prog_msg.edit(content=f"⏳ **Đang tiến hành đổi tên: `{idx}/{len(tokens_to_check)}` token...**")
                except Exception:
                    pass
            await asyncio.sleep(0.5)

        embed = discord.Embed(
            title="✅ HOÀN TẤT ĐỔI TÊN TOKEN TRONG SERVER!",
            description=(
                f"• **Server ID:** `{guild_id}`\n"
                f"• **Tên nhận diện:** `{target_name}`\n"
                f"• **Đã áp dụng cho:** `{success_count}` token"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(VN_TZ)
        )
        await prog_msg.edit(content=None, embed=embed)

    # =========================================================================
    # LỆNH CHÍNH: >ABOOST (OAUTH2 GUILD JOIN BOOSTING)
    # =========================================================================
    @commands.command(name="aboost", aliases=["autoboost", "oauthboost"])
    @commands.has_permissions(administrator=True)
    async def cmd_aboost(self, ctx: commands.Context, guild_id: int, token_type: int, num_tokens: int, nickname: Optional[str] = None):
        """
        Tự động boost Server thông qua OAuth2 Guild Join (Voltrix Engine).
        Cú pháp: >aboost <guild_id> <token_type: 1|3> <số_lượng_token> [nickname]
        Ví dụ: >aboost 123456789012345678 1 7 "Hwight Booster"
        (7 token 1 tháng = 14 boost -> Server lên Level 3)
        """
        if not guild_id or num_tokens <= 0:
            return await ctx.reply("❌ **Tham số không hợp lệ!** Cú pháp: `>aboost <guild_id> <type: 1|3> <số_lượng_token> [nickname]`")

        if token_type not in [1, 3]:
            return await ctx.reply("❌ **Loại token không hợp lệ!** Chọn `1` (1 tháng) hoặc `3` (3 tháng).")

        bot_token = self.get_bot_token()
        client_id = self.get_client_id()
        if not bot_token or not client_id:
            return await ctx.reply("❌ **Hệ thống chưa được cấu hình Bot Trợ Thủ!** Vui lòng kiểm tra lại `config/bot_config.json` hoặc lệnh `>boostconfig`.")

        # =====================================================================
        # BƯỚC 1: KIỂM TRA BOT TRỢ THỦ ĐÃ CÓ TRONG SERVER HAY CHƯA
        # =====================================================================
        is_bot_in_guild, target_guild_name, member_count = await ctx.bot.loop.run_in_executor(
            executor, self.check_helper_bot_in_guild, guild_id
        )

        if not is_bot_in_guild:
            invite_url = self.get_invite_url()
            alert_embed = discord.Embed(
                title="⚠️ BOT TRỢ THỦ CHƯA ĐƯỢC MỜI VÀO SERVER!",
                description=(
                    f"Bot Trợ Thủ (OAuth Joiner) **chưa có mặt trong Server ID:** `{guild_id}`!\n\n"
                    f"**Cách xử lý:**\n"
                    f"1. Nhấp vào nút **'Mời Bot Trợ Thủ Vào Server'** bên dưới.\n"
                    f"2. Chọn Server cần boost (`{guild_id}`) và cấp quyền cho bot.\n"
                    f"3. Sau khi bot đã vào server, hãy chạy lại lệnh `>aboost` nhé!"
                ),
                color=COLOR_DANGER,
                timestamp=datetime.now(VN_TZ)
            )
            alert_embed.set_footer(text="Bắt buộc phải mời Bot Trợ Thủ để đưa tài khoản vào server")
            return await ctx.reply(embed=alert_embed, view=HelperInviteView(invite_url))

        # =====================================================================
        # BƯỚC 2: KIỂM TRA TỒN KHO TOKEN
        # =====================================================================
        file_name = os.path.join(DATA_DIR, f"{token_type}m_tokens.txt")
        if not os.path.exists(file_name):
            return await ctx.reply(f"❌ File dữ liệu `{file_name}` không tồn tại.")

        async with aiofiles.open(file_name, "r", encoding="utf-8") as f:
            lines = await f.readlines()

        raw_lines = [l.strip() for l in lines if l.strip()]
        if not raw_lines:
            return await ctx.reply(f"❌ **Kho token `{token_type} Tháng` hiện đang hết hàng!** Dùng `>addtokens` để nạp thêm.")

        token_entries = []
        for raw in raw_lines:
            clean = self.extract_token(raw)
            if clean:
                token_entries.append((raw, clean))

        if not token_entries:
            return await ctx.reply("❌ Không tìm thấy token hợp lệ nào trong kho.")

        if len(token_entries) < num_tokens:
            return await ctx.reply(
                f"⚠️ **Không đủ token trong kho!**\n"
                f"• Yêu cầu: `{num_tokens}` token\n"
                f"• Hiện có: `{len(token_entries)}` token khả dụng\n"
                f"👉 Hãy nạp thêm token bằng lệnh `>addtokens {token_type} <tokens>`."
            )

        # =====================================================================
        # BƯỚC 3: TIẾN TRÌNH BOOST VỚI GIAO DIỆN REAL-TIME
        # =====================================================================
        guild_display_name = target_guild_name if target_guild_name else f"Server ID {guild_id}"
        expected_boosts = num_tokens * 2

        # Tên nhận diện: Nếu không nhập ở lệnh, tự động lấy tên mặc định đã cấu hình (VD: BoostByTCLStore)
        chosen_nickname = nickname.strip() if nickname else self.config.get("DEFAULT_NICKNAME", "BoostByTCLStore")

        prog_embed = discord.Embed(
            title="🎁 ĐANG TIẾN HÀNH AUTO BOOST SERVER...",
            description=(
                f"• **Server mục tiêu :** `{guild_display_name}` (`{guild_id}`)\n"
                f"• **Loại Token      :** `{token_type} Tháng`\n"
                f"• **Số token sử dụng :** `{num_tokens}` token\n"
                f"• **Dự kiến boost    :** `{expected_boosts}` lượt boost\n"
                f"• **Tên nhận diện    :** `{chosen_nickname}`\n\n"
                f"⏳ **Tiến trình:** Đang khởi tạo các luồng kết nối an toàn..."
            ),
            color=COLOR_NITRO,
            timestamp=datetime.now(VN_TZ)
        )
        prog_msg = await ctx.reply(embed=prog_embed)

        proxies = self.get_proxies_list()
        selected_entries = token_entries[:num_tokens]

        successful_tokens = []
        failed_tokens = []
        total_boosts_applied = 0
        joined_count = 0

        start_time = time.time()

        for idx, (raw_line, clean_token) in enumerate(selected_entries, 1):
            assigned_proxy = self.format_proxy(random.choice(proxies)) if proxies else None

            # Tạo nickname nhận diện theo template (hỗ trợ {i}, {index})
            current_nick = self.format_token_nickname(chosen_nickname, idx)

            # Cập nhật tiến trình hiển thị
            percent = int((idx - 1) / num_tokens * 100)
            bar_len = 12
            filled = int(percent / 100 * bar_len)
            bar_str = "█" * filled + "░" * (bar_len - filled)

            prog_embed.description = (
                f"• **Server mục tiêu :** `{guild_display_name}` (`{guild_id}`)\n"
                f"• **Loại Token      :** `{token_type} Tháng`\n"
                f"• **Tên token gán   :** `{current_nick}`\n"
                f"• **Đang xử lý      :** Token `{idx}/{num_tokens}` ({self.censor_token(clean_token)})\n"
                f"• **Đã boost được   :** `{total_boosts_applied}` lượt boost\n"
                f"• **Thành công      :** `{len(successful_tokens)}` | **Lỗi:** `{len(failed_tokens)}`\n\n"
                f"`[{bar_str}] {percent}%`\n"
                f"⏳ Vui lòng chờ trong giây lát, các token đang join, đổi tên & boost ngầm..."
            )
            try:
                await prog_msg.edit(embed=prog_embed)
            except Exception:
                pass

            # Thực thi join & boost qua ThreadPoolExecutor
            success, boosts, status_msg = await ctx.bot.loop.run_in_executor(
                executor, self.process_single_token, clean_token, guild_id, current_nick, assigned_proxy
            )

            if success and boosts > 0:
                joined_count += 1
                total_boosts_applied += boosts
                successful_tokens.append((raw_line, clean_token, boosts))
            else:
                failed_tokens.append((raw_line, clean_token, status_msg))

            # Giãn cách ngẫu nhiên 5-9 giây giữa các token để tránh rate limit Discord
            if idx < num_tokens:
                await asyncio.sleep(random.uniform(5.0, 9.0))

        elapsed_time = round(time.time() - start_time, 1)

        # =====================================================================
        # BƯỚC 4: LƯU TRỮ VÀ DỌN DẸP DỮ LIỆU
        # =====================================================================
        used_raw_lines = [item[0] for item in successful_tokens]

        if used_raw_lines:
            # Xóa các token đã dùng khỏi kho tồn
            remaining_raws = [r for r in raw_lines if r not in used_raw_lines]
            async with aiofiles.open(file_name, "w", encoding="utf-8") as f:
                await f.write("\n".join(remaining_raws) + ("\n" if remaining_raws else ""))

            # Lưu vào used_boost_tokens.txt
            async with aiofiles.open(USED_TOKENS_PATH, "w", encoding="utf-8") as f:
                await f.write("\n".join(used_raw_lines) + "\n")

            # Lưu vào permanent 1m_used.txt / 3m_used.txt
            perm_used_file = os.path.join(DATA_DIR, f"{token_type}m_used.txt")
            try:
                async with aiofiles.open(perm_used_file, "a", encoding="utf-8") as f:
                    await f.write("\n".join(used_raw_lines) + "\n")
            except Exception:
                pass

        # Lưu lại các token lỗi vào failed_tokens.txt
        if failed_tokens:
            failed_file = os.path.join(DATA_DIR, "failed_tokens.txt")
            try:
                failed_lines = [f"{item[0]} | Lỗi: {item[2]}" for item in failed_tokens]
                async with aiofiles.open(failed_file, "a", encoding="utf-8") as f:
                    await f.write("\n".join(failed_lines) + "\n")
            except Exception:
                pass

        # =====================================================================
        # BƯỚC 5: GỬI BÁO CÁO KẾT THÚC
        # =====================================================================
        final_color = COLOR_SUCCESS if successful_tokens else COLOR_DANGER
        result_embed = discord.Embed(
            title="🎉 HOÀN TẤT TIẾN TRÌNH AUTO BOOST!",
            description=(
                f"**Thông tin kết quả:**\n"
                f"• **Server mục tiêu    :** `{guild_display_name}` (`{guild_id}`)\n"
                f"• **Loại Token         :** `{token_type} Tháng`\n"
                f"• **Tên nhận diện      :** `{chosen_nickname}`\n"
                f"• **Số token yêu cầu   :** `{num_tokens}` token\n"
                f"• **Token thành công   :** `{len(successful_tokens)}` token\n"
                f"• 🚀 **Tổng lượt Boost   :** **`{total_boosts_applied}` Boosts**\n"
                f"• ⚠️ **Token thất bại    :** `{len(failed_tokens)}` token\n"
                f"• ⏱️ **Thời gian thực thi :** `{elapsed_time}` giây\n"
            ),
            color=final_color,
            timestamp=datetime.now(VN_TZ)
        )

        if successful_tokens:
            result_embed.add_field(
                name="✅ Thành công",
                value=f"Đã boost thành công **`{total_boosts_applied}` lượt boost** cho Server!\nCác token đã sử dụng được lưu trữ an toàn trong kho.",
                inline=False
            )

        if failed_tokens:
            sample_errors = "\n".join([f"• `{self.censor_token(tok)}`: {err}" for _, tok, err in failed_tokens[:3]])
            if len(failed_tokens) > 3:
                sample_errors += f"\n*...và `{len(failed_tokens) - 3}` token lỗi khác (xem chi tiết trong `failed_tokens.txt`)*"
            result_embed.add_field(
                name="⚠️ Chi tiết lỗi",
                value=sample_errors,
                inline=False
            )

        result_embed.set_footer(text="HwightSuperFriendZone • AutoBoost Engine Powered by Voltrix")

        try:
            await prog_msg.edit(embed=result_embed)
        except Exception:
            await ctx.reply(embed=result_embed)

    @commands.command(name="boosthelp", aliases=["aboosthelp", "bhelp"])
    async def cmd_boost_help(self, ctx: commands.Context):
        """Hiển thị menu hướng dẫn toàn bộ lệnh AutoBoost."""
        default_nick = self.config.get("DEFAULT_NICKNAME", "BoostByTCLStore")
        embed = discord.Embed(
            title="📖 HƯỚNG DẪN TÍNH NĂNG AUTO BOOST SERVER (OAUTH2)",
            description=(
                "Hệ thống tích hợp công nghệ **OAuth2 Guilds.Join** giúp tự động đưa token Nitro vào Server\n"
                "và kích hoạt Boost server **100% không bị dính Captcha**!\n\n"
                "**1️⃣ BƯỚC CHUẨN BỊ BẮT BUỘC:**\n"
                "• Lấy link mời Bot Trợ Thủ: `>binvite`\n"
                "• Mời Bot Trợ Thủ vào server cần boost trước khi chạy lệnh boost.\n\n"
                "**2️⃣ THIẾT LẬP TÊN NHẬN DIỆN TOKEN (DISPLAY NAME / NICKNAME):**\n"
                f"• `>setboostnick <tên>` : Đặt tên nhận diện mặc định (Hiện tại: `{default_nick}`).\n"
                "  *Hỗ trợ đánh số:* `>setboostnick BoostByTCLStore #{i}` -> `#1, #2...`\n"
                "• `>renameserver <guild_id> <1|3> [tên_mới]` : Đổi biệt danh hàng loạt cho toàn bộ token trong server.\n\n"
                "**3️⃣ CÁC LỆNH QUẢN LÝ KHO TOKEN:**\n"
                "• `>bstock` : Xem số lượng token 1 tháng & 3 tháng hiện có.\n"
                "• `>addtokens <1|3> [tokens...]` : Nạp token vào kho (có thể đính kèm file .txt).\n"
                "• `>checktokens <1|3>` : Quét và lọc sạch các token chết khỏi kho.\n"
                "• `>cleandup <1|3>` : Lọc bỏ các token bị trùng lặp.\n"
                "• `>give <1|3> <số_lượng>` : Rút token từ kho gửi vào DM.\n"
                "• `>cleantokens <1|3>` : Xóa sạch toàn bộ token trong kho.\n"
                "• `>cleanused` : Xóa danh sách token đã sử dụng.\n\n"
                "**4️⃣ LỆNH AUTO BOOST CHÍNH:**\n"
                "• `>aboost <guild_id> <1|3> <số_lượng_token> [nickname]`\n"
                "  *Ví dụ:* `>aboost 123456789012345678 1 7`\n"
                f"  *(Tự động dùng tên nhận diện `{default_nick}` nếu không nhập tên riêng)*\n\n"
                "**5️⃣ CẤU HÌNH BOT TRỢ THỦ:**\n"
                "• `>boostconfig` : Xem & chỉnh sửa thông tin Bot Trợ Thủ."
            ),
            color=COLOR_NITRO,
            timestamp=datetime.now(VN_TZ)
        )
        embed.set_footer(text="HwightSuperFriendZone • AutoBoost Engine")
        await ctx.reply(embed=embed)


async def setup(bot: commands.Bot):
    """Đăng ký Cog AutoBoost vào bot."""
    cog = AutoboostCog(bot)
    await bot.add_cog(cog)
    try:
        print("📦 [EXTENSION] Đã tải thành công Module: cogs.autoboost (OAuth2 Boost + Quản lý Kho Token)")
    except Exception:
        print("[EXTENSION] Da tai thanh cong Module: cogs.autoboost")
