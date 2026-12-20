# -*- coding: utf-8 -*-
"""
Public Web Menu Backend (Read-Only Storefront & Catalog API)
- Zero authentication required, strictly read-only, never leaks secrets/tokens/internal DB rows.
- Serves the Discord-native dark storefront synced with mkbot 08.11.26 visual identity.
- Exposes register_web_menu(app, bot) for bot.py webserver and WebMenuCog for Discord link helper.
"""

from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from aiohttp import web
import discord
from discord import ui
from discord.ext import commands

from core.branch_service import (
    get_branch_info,
    get_products_for_scope,
    list_public_branches,
)
from core.db_migrations import run_migrations
from core.ui_theme import (
    COLOR_DARK,
    build_mk_embed,
    fmt_callout,
    fmt_kv,
    fmt_vnd,
    ornamental_title,
    resolve_ui_emoji,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(BASE_DIR, "web")
ASSETS_DIR = os.path.join(WEB_DIR, "assets")
MENU_HTML_FILE = os.path.join(WEB_DIR, "menu.html")

# Strict basename whitelist for static storefront assets (prevents path traversal)
ALLOWED_ASSET_MIME: Dict[str, str] = {
    "menu.css": "text/css; charset=utf-8",
    "menu.js": "application/javascript; charset=utf-8",
    "favicon.svg": "image/svg+xml",
    "logo.png": "image/png",
    "logo.webp": "image/webp",
}

_OUT_OF_STOCK_HINTS = (
    "hết",
    "het",
    "out of stock",
    "out_of_stock",
    "sold out",
    "tạm hết",
    "tam het",
    "tạm ngưng",
    "tam ngung",
    "ngưng",
    "unavailable",
)

_MIGRATED_DBS: set[str] = set()


def _db_path(bot: Optional[commands.Bot]) -> str:
    helpers = getattr(bot, "mk_helpers", None) or {}
    return str(helpers.get("DB_PATH") or os.getenv("DB_PATH") or "bot_data.db")


def _ensure_ready_db(db_path: str) -> None:
    if db_path in _MIGRATED_DBS:
        return
    try:
        run_migrations(db_path, BASE_DIR)
        _MIGRATED_DBS.add(db_path)
    except Exception as e:
        print(f"⚠️ [WebMenu] Không thể chạy migration cho {db_path}: {e}")


def _strip_accents(text: str) -> str:
    s = unicodedata.normalize("NFD", str(text or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").lower().strip()


def _safe_http_url(url: Any) -> str:
    raw = str(url or "").strip()
    if raw.startswith(("http://", "https://")) and len(raw) <= 2000:
        return raw
    return ""


def _compute_in_stock(stock_status: str) -> bool:
    raw = str(stock_status or "").strip()
    if not raw:
        return True
    low = raw.lower()
    if low == "0":
        return False
    if "còn" in low or "con hang" in low or "in stock" in low or "available" in low:
        return True
    for hint in _OUT_OF_STOCK_HINTS:
        if hint in low:
            return False
    return True


def _read_public_store_meta(db_path: str, guild_id: int) -> Tuple[str, int]:
    """Read ONLY safe public storefront metadata (store_name, order_channel_id) from store_settings."""
    if not guild_id:
        return "", 0
    try:
        conn = sqlite3.connect(db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT store_name, order_channel_id FROM store_settings WHERE guild_id = ?",
                (int(guild_id),),
            ).fetchone()
            if not row:
                return "", 0
            store_name = str(row["store_name"] or "").strip()
            order_ch_id = int(row["order_channel_id"] or 0)
            return store_name, order_ch_id
        finally:
            conn.close()
    except Exception:
        return "", 0


def _sanitize_product(row: Dict[str, Any]) -> Dict[str, Any]:
    price = max(0, int(row.get("price") or 0))
    price_display = str(row.get("price_display") or "").strip()
    if not price_display:
        price_display = fmt_vnd(price) if price > 0 else "Liên hệ"
    stock_status = str(row.get("stock_status") or "Còn hàng").strip() or "Còn hàng"
    in_stock = _compute_in_stock(stock_status)
    warranty_days = max(0, int(row.get("warranty_days") or 0))
    warranty_display = str(row.get("warranty_display") or "").strip()
    if not warranty_display and warranty_days > 0:
        warranty_display = f"1-1 · {warranty_days} ngày"
    renewal_cycle_days = max(0, int(row.get("renewal_cycle_days") or 0))
    return {
        "id": int(row.get("id") or 0),
        "slug": str(row.get("slug") or "").strip(),
        "name": str(row.get("name") or "").strip(),
        "category": str(row.get("category") or "Khác").strip() or "Khác",
        "price": price,
        "price_display": price_display,
        "stock_status": stock_status,
        "in_stock": in_stock,
        "badge": str(row.get("badge") or "").strip(),
        "description": str(row.get("description") or "").strip(),
        "warranty_days": warranty_days,
        "warranty_display": warranty_display,
        "renewal_cycle_days": renewal_cycle_days,
        "image_url": _safe_http_url(row.get("image_url")),
    }


def _sanitize_public_branch(branch: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "slug": str(branch.get("slug") or "default").strip(),
        "name": str(branch.get("name") or "MK Shop").strip(),
        "discord_invite_url": _safe_http_url(branch.get("discord_invite_url")),
        "order_channel_url": _safe_http_url(branch.get("order_channel_url")),
    }


def _security_headers(resp: web.StreamResponse, cache_control: str) -> web.StreamResponse:
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Cache-Control"] = cache_control
    return resp


async def h_menu_page(request: web.Request) -> web.StreamResponse:
    """Serve public Web Menu HTML page for /, /menu, and /menu/{branch_slug}."""
    if not os.path.isfile(MENU_HTML_FILE):
        return _security_headers(
            web.Response(text="Web Menu chưa sẵn sàng (thiếu web/menu.html).", status=503),
            "no-store",
        )
    with open(MENU_HTML_FILE, "r", encoding="utf-8") as f:
        html_body = f.read()
    resp = web.Response(text=html_body, content_type="text/html", charset="utf-8")
    return _security_headers(resp, "no-cache, must-revalidate")


async def h_menu_asset(request: web.Request) -> web.StreamResponse:
    """Serve whitelisted static assets from web/assets/ with path-traversal protection."""
    filename = str(request.match_info.get("filename") or "").strip()
    if (
        not filename
        or filename not in ALLOWED_ASSET_MIME
        or os.path.basename(filename) != filename
        or "/" in filename
        or "\\" in filename
        or ".." in filename
    ):
        return _security_headers(web.Response(text="Not Found", status=404), "no-store")

    assets_root = os.path.realpath(ASSETS_DIR)
    target_path = os.path.realpath(os.path.join(assets_root, filename))
    if not target_path.startswith(assets_root + os.sep) or not os.path.isfile(target_path):
        return _security_headers(web.Response(text="Not Found", status=404), "no-store")

    with open(target_path, "rb") as f:
        data = f.read()
    content_type = ALLOWED_ASSET_MIME[filename]
    mime, _, charset_part = content_type.partition(";")
    resp = web.Response(body=data, content_type=mime.strip())
    if "charset=" in charset_part:
        resp.charset = charset_part.split("charset=", 1)[1].strip()
    return _security_headers(resp, "public, max-age=3600")


async def h_public_menu_api(request: web.Request) -> web.StreamResponse:
    """Public read-only catalog API: GET /api/public/menu."""
    bot: Optional[commands.Bot] = request.app.get("bot")
    db_path = _db_path(bot)
    _ensure_ready_db(db_path)

    branch_param = str(request.query.get("branch") or "").strip().lower()
    cat_param = str(request.query.get("category") or "").strip()
    q_param = str(request.query.get("q") or "").strip()
    stock_param = str(request.query.get("stock") or "all").strip().lower()

    raw_branches = list_public_branches(db_path, bot)
    selected_raw: Optional[Dict[str, Any]] = None

    if branch_param:
        for br in raw_branches:
            slug_l = str(br.get("slug") or "").strip().lower()
            gid_s = str(br.get("guild_id") or "").strip().lower()
            if branch_param == slug_l or branch_param == gid_s:
                selected_raw = br
                break

    if selected_raw is None and raw_branches:
        selected_raw = raw_branches[0]

    scope_key = str(selected_raw.get("scope_key") or "global") if selected_raw else "global"
    active_gid = int(selected_raw["guild_id"]) if (selected_raw and str(selected_raw.get("guild_id", "")).isdigit()) else 0

    raw_products = get_products_for_scope(db_path, scope_key, active_only=True)
    all_products = [_sanitize_product(p) for p in raw_products if str(p.get("name") or "").strip()]

    # Build category list & counts before applying query filters so filter pills remain complete
    categories: List[str] = []
    category_counts: Dict[str, int] = {}
    for p in all_products:
        cat = p["category"]
        if cat not in category_counts:
            categories.append(cat)
            category_counts[cat] = 0
        category_counts[cat] += 1

    total_count = len(all_products)
    in_stock_count = sum(1 for p in all_products if p["in_stock"])

    # Apply safe filters
    filtered = all_products
    if cat_param and cat_param.lower() not in ("all", "tất cả", "tat ca"):
        cat_norm = _strip_accents(cat_param)
        filtered = [p for p in filtered if _strip_accents(p["category"]) == cat_norm]

    if stock_param == "in_stock":
        filtered = [p for p in filtered if p["in_stock"]]

    if q_param:
        q_norm = _strip_accents(q_param)
        tokens = [t for t in q_norm.split() if t]
        if tokens:
            def _matches(prod: Dict[str, Any]) -> bool:
                hay = _strip_accents(
                    f"{prod['name']} {prod['category']} {prod['description']} "
                    f"{prod['badge']} {prod['warranty_display']} {prod['slug']} {prod['price_display']}"
                )
                return all(tok in hay for tok in tokens)
            filtered = [p for p in filtered if _matches(p)]

    # Build safe brand metadata
    store_name_db, order_ch_id = _read_public_store_meta(db_path, active_gid)
    env_invite = _safe_http_url(os.getenv("DISCORD_INVITE_URL", ""))
    env_order = _safe_http_url(os.getenv("DISCORD_ORDER_URL", ""))

    active_branch_pub = (
        _sanitize_public_branch(selected_raw)
        if selected_raw
        else {
            "slug": "default",
            "name": store_name_db or "MK Shop",
            "discord_invite_url": env_invite,
            "order_channel_url": env_order,
        }
    )

    discord_invite_url = active_branch_pub["discord_invite_url"] or env_invite
    order_channel_url = active_branch_pub["order_channel_url"] or env_order
    if not order_channel_url and active_gid and order_ch_id:
        order_channel_url = f"https://discord.com/channels/{active_gid}/{order_ch_id}"
    if not order_channel_url:
        order_channel_url = discord_invite_url

    brand_name = (
        active_branch_pub["name"]
        if (selected_raw and selected_raw.get("name") and not str(selected_raw.get("name")).startswith("Cơ sở "))
        else (store_name_db or active_branch_pub["name"] or "MK Shop")
    )

    payload = {
        "ok": True,
        "brand": {
            "name": brand_name,
            "tagline": "Uy Tín Tạo Nên Thương Hiệu",
            "discord_invite_url": discord_invite_url,
            "order_channel_url": order_channel_url,
            "ticket_hint": "Mở Ticket trong Discord để đặt hàng nhanh · Thanh toán VietQR & Bảo hành 1-1",
        },
        "branches": [_sanitize_public_branch(b) for b in raw_branches],
        "active_branch": active_branch_pub,
        "categories": categories,
        "category_counts": category_counts,
        "stats": {
            "total": total_count,
            "in_stock": in_stock_count,
            "filtered": len(filtered),
        },
        "products": filtered,
    }
    resp = web.json_response(payload, status=200)
    return _security_headers(resp, "public, max-age=15")


def register_web_menu(app: web.Application, bot: commands.Bot) -> None:
    """Attach public Web Menu storefront routes & API to the shared aiohttp app."""
    if app.get("_web_menu_registered"):
        return
    app["bot"] = bot
    _ensure_ready_db(_db_path(bot))

    # Avoid colliding if an earlier route already claimed GET /
    has_root_get = False
    for resource in app.router.resources():
        info = resource.get_info()
        if info.get("path") == "/":
            for route in resource:
                if route.method == "GET":
                    has_root_get = True
                    break
    if not has_root_get:
        app.router.add_get("/", h_menu_page)

    app.router.add_get("/menu", h_menu_page)
    app.router.add_get("/menu/", h_menu_page)
    app.router.add_get("/menu/{branch_slug}", h_menu_page)
    app.router.add_get("/assets/{filename}", h_menu_asset)
    app.router.add_get("/api/public/menu", h_public_menu_api)
    app["_web_menu_registered"] = True


class WebMenuCog(commands.Cog):
    """Discord helper commands linking customers straight to the live Public Web Menu."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _resolve_menu_url(self, guild: Optional[discord.Guild]) -> str:
        base = ""
        try:
            from cogs.web_dashboard import get_base_url
            base = (await get_base_url(self.bot)).rstrip("/")
        except Exception:
            base = (os.getenv("PUBLIC_WEB_URL") or os.getenv("DASHBOARD_URL") or "").strip().rstrip("/")
        if not base:
            port = int(os.getenv("SERVER_PORT") or os.getenv("PORT") or 8080)
            base = f"http://localhost:{port}"
        if guild is not None:
            info = get_branch_info(_db_path(self.bot), guild.id)
            slug = str(info.get("branch_slug") or "").strip()
            if slug and not slug.startswith("server-"):
                return f"{base}/menu/{slug}"
        return f"{base}/"

    @commands.command(name="webmenu", aliases=["menuweb", "catalog", "webshop"])
    async def cmd_webmenu(self, ctx: commands.Context):
        """Gửi link Web Menu công khai của cửa hàng với giao diện chuẩn mkbot."""
        url = await self._resolve_menu_url(ctx.guild)
        db_path = _db_path(self.bot)
        _ensure_ready_db(db_path)
        scope = "global"
        if ctx.guild:
            info = get_branch_info(db_path, ctx.guild.id)
            if info.get("group_id") and int(info.get("sync_catalog") or 0) == 1:
                scope = f"group:{info['group_id']}"
            else:
                scope = f"guild:{ctx.guild.id}"
        prods = get_products_for_scope(db_path, scope, active_only=True)
        in_stock = sum(1 for p in prods if _compute_in_stock(str(p.get("stock_status") or "")))

        em_web = resolve_ui_emoji(self.bot, ctx.guild, "web")
        em_ship = resolve_ui_emoji(self.bot, ctx.guild, "ship")
        em_shield = resolve_ui_emoji(self.bot, ctx.guild, "shield")
        em_ticket = resolve_ui_emoji(self.bot, ctx.guild, "ticket")

        desc = "\n".join([
            fmt_callout("Web Menu Dịch Vụ Trực Tuyến", "Xem đầy đủ danh mục, giá niêm yết & chính sách bảo hành mới nhất"),
            "",
            fmt_kv(em_ship, "Tổng sản phẩm", f"{len(prods)} mục ({in_stock} đang còn hàng)"),
            fmt_kv(em_shield, "Bảo hành", "1-1 rõ ràng · Tra cứu bằng /baohanh"),
            fmt_kv(em_ticket, "Đặt hàng", "Chọn món trên Web Menu → Mở Ticket ngay trong Discord"),
        ])
        embed = build_mk_embed(
            self.bot,
            ctx.guild,
            title=ornamental_title("WEB MENU CỬA HÀNG"),
            description=desc,
            color=COLOR_DARK,
        )
        view = ui.View()
        if _safe_http_url(url):
            view.add_item(ui.Button(style=discord.ButtonStyle.link, label="Mở Web Menu", emoji="🌐", url=url))
        await ctx.reply(embed=embed, view=view if view.children else None)


async def setup(bot: commands.Bot):
    await bot.add_cog(WebMenuCog(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.web_menu (Public Web Menu Storefront)")
