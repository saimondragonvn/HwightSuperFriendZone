# -*- coding: utf-8 -*-
"""
=============================================================================
CORE SERVICES: SEPAY BANK WEBHOOK ENGINE, LOWKEY UI PRESETS & PORTABLE BACKUP
=============================================================================
"""
import os
import io
import re
import json
import hmac
import time
import shutil
import hashlib
import secrets
import sqlite3
import zipfile
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

VN_TZ = timezone(timedelta(hours=7))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
DATA_DIR = os.path.join(BASE_DIR, "data")

SEPAY_CONFIG_FILE = os.path.join(CONFIG_DIR, "sepay_config.json")
SEPAY_SECRET_FILE = os.path.join(DATA_DIR, "sepay_secret.json")
BACKUP_CONFIG_FILE = os.path.join(CONFIG_DIR, "backup_config.json")

DEFAULT_SEPAY_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "only_transfer_in": True,
    "check_exact_amount": True,
    "auto_vip_credit": True,
    "guild_channels": {},  # {guild_id_str: {"fallback_channel_id": "0", "all_log_channel_id": "0"}}
}

DEFAULT_BACKUP_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "interval_hours": 24,
    "channel_id": "0",
    "dm_owner": True,
    "last_backup_at": "",
}

SAFE_BACKUP_CONFIGS = {
    "config.json",
    "ticket_panel_config.json",
    "menus_ui_config.json",
    "qr_ui_config.json",
    "banggia_config.json",
    "panel_config.json",
    "legit_config.json",
    "bill_config.json",
    "giveaway_config.json",
    "donate_ui_config.json",
    "sepay_config.json",
    "backup_config.json",
    "host_renewal.json",
}

SAFE_BACKUP_DATA = {
    "store_products.json",
    "menus.json",
    "banned_words.json",
    "anti_raid_config.json",
    "giveaway_odds.json",
    "mk_extras.json",
    "channel_models.json",
    "auto_words.json",
    "welcome_config.json",
}


def _read_json(path: str, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return json.loads(json.dumps(default))


def _write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# =============================================================================
# I. SEPAY WEBHOOK ENGINE (AUTH, PARSING, DEDUPLICATION, STATS)
# =============================================================================
def load_sepay_config() -> Dict[str, Any]:
    cfg = _read_json(SEPAY_CONFIG_FILE, DEFAULT_SEPAY_CONFIG)
    merged = json.loads(json.dumps(DEFAULT_SEPAY_CONFIG))
    if isinstance(cfg, dict):
        merged.update(cfg)
    if not isinstance(merged.get("guild_channels"), dict):
        merged["guild_channels"] = {}
    return merged


def save_sepay_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    cur = load_sepay_config()
    cur["enabled"] = bool(raw.get("enabled", cur.get("enabled", True)))
    cur["only_transfer_in"] = bool(raw.get("only_transfer_in", cur.get("only_transfer_in", True)))
    cur["check_exact_amount"] = bool(raw.get("check_exact_amount", cur.get("check_exact_amount", True)))
    cur["auto_vip_credit"] = bool(raw.get("auto_vip_credit", cur.get("auto_vip_credit", True)))
    if isinstance(raw.get("guild_channels"), dict):
        cur["guild_channels"] = raw["guild_channels"]
    _write_json(SEPAY_CONFIG_FILE, cur)
    return cur


def get_sepay_webhook_secret() -> Tuple[str, str]:
    """
    Trả về (secret, source) với thứ tự ưu tiên:
    1. Biến môi trường SEPAY_API_KEY
    2. Biến môi trường WEBHOOK_SECRET
    3. File cục bộ gitignored data/sepay_secret.json
    """
    env_sepay = (os.getenv("SEPAY_API_KEY") or "").strip()
    if env_sepay and env_sepay != "your_sepay_api_key_here":
        return env_sepay, "env:SEPAY_API_KEY"
    env_wh = (os.getenv("WEBHOOK_SECRET") or "").strip()
    if env_wh and env_wh != "your_webhook_secret_here":
        return env_wh, "env:WEBHOOK_SECRET"
    data = _read_json(SEPAY_SECRET_FILE, {})
    sec = str(data.get("secret") or "").strip() if isinstance(data, dict) else ""
    if sec:
        return sec, "file"
    return "", "none"


def set_sepay_webhook_secret(new_secret: str) -> str:
    clean = str(new_secret or "").strip()
    _write_json(SEPAY_SECRET_FILE, {"secret": clean, "updated_at": int(time.time())})
    return clean


def rotate_sepay_webhook_secret() -> str:
    sec = "sp_" + secrets.token_urlsafe(24)
    return set_sepay_webhook_secret(sec)


def mask_secret(sec: str) -> str:
    if not sec:
        return ""
    if len(sec) <= 8:
        return "*" * len(sec)
    return f"{sec[:4]}••••{sec[-4:]}"


def verify_sepay_auth(headers: Dict[str, str], query_secret: str = "") -> Tuple[bool, str]:
    """
    Xác thực Webhook SePay chuẩn:
    - Header: Authorization: Apikey <KEY>  (chuẩn chính thức SePay)
    - Header: Authorization: Bearer <KEY>  (chuẩn mở rộng)
    - Header: X-Api-Key / X-Webhook-Secret
    - Query:  ?secret=<KEY> hoặc ?apikey=<KEY>
    """
    expected, src = get_sepay_webhook_secret()
    if not expected:
        return True, "no_secret_configured"

    candidates: List[str] = []
    auth_raw = (headers.get("Authorization") or headers.get("authorization") or "").strip()
    if auth_raw:
        candidates.append(auth_raw)
        parts = auth_raw.split(None, 1)
        if len(parts) == 2 and parts[0].lower() in ("apikey", "bearer", "token", "basic"):
            candidates.append(parts[1].strip())
    for hk in ("X-Api-Key", "x-api-key", "X-Webhook-Secret", "x-webhook-secret", "secure-token"):
        val = (headers.get(hk) or "").strip()
        if val:
            candidates.append(val)
    if query_secret:
        candidates.append(query_secret.strip())

    for cand in candidates:
        if cand and hmac.compare_digest(cand, expected):
            return True, f"verified:{src}"
    return False, "invalid_secret"


def parse_sepay_payload(data: Any) -> List[Dict[str, Any]]:
    """
    Chuẩn hóa payload JSON từ SePay, Casso hoặc custom webhook về danh sách giao dịch thống nhất.
    Hỗ trợ đầy đủ trường SePay:
    id, gateway, transactionDate, accountNumber, code, content, transferType,
    transferAmount, accumulated, subAccount, referenceCode, description
    """
    raw_items: List[dict] = []
    if isinstance(data, dict):
        if "transferAmount" in data or "amount" in data:
            raw_items.append(data)
        elif isinstance(data.get("data"), list):
            raw_items.extend([x for x in data["data"] if isinstance(x, dict)])
        elif isinstance(data.get("data"), dict):
            raw_items.append(data["data"])
    elif isinstance(data, list):
        raw_items.extend([x for x in data if isinstance(x, dict)])

    normalized: List[Dict[str, Any]] = []
    for item in raw_items:
        raw_amt = item.get("transferAmount") if "transferAmount" in item else item.get("amount")
        try:
            amt = int(round(float(raw_amt or 0)))
        except Exception:
            amt = 0

        transfer_type = str(item.get("transferType") or "in").strip().lower()
        if amt < 0:
            transfer_type = "out"
            amt = abs(amt)

        content_part = str(item.get("content") or "").strip()
        desc_part = str(item.get("description") or "").strip()
        code_part = str(item.get("code") or "").strip()

        # Tránh lặp nội dung nếu content đã nằm trong description
        combined_parts = []
        for p in (code_part, content_part, desc_part):
            if p and p not in " ".join(combined_parts):
                combined_parts.append(p)
        full_content = " ".join(combined_parts).strip()

        sepay_id = str(item.get("id") or "").strip()
        ref_code = str(item.get("referenceCode") or item.get("tid") or "").strip()
        gateway = str(item.get("gateway") or item.get("bankName") or "").strip()
        acc_num = str(item.get("accountNumber") or item.get("subAccount") or "").strip()
        tx_date = str(item.get("transactionDate") or item.get("when") or "").strip()

        if sepay_id:
            dedupe_key = f"sepay:{sepay_id}"
        elif ref_code:
            dedupe_key = f"ref:{ref_code}:{amt}"
        else:
            raw_sig = f"{tx_date}|{acc_num}|{amt}|{transfer_type}|{full_content}"
            dedupe_key = "hash:" + hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()[:24]

        normalized.append({
            "sepay_id": sepay_id,
            "gateway": gateway,
            "account_number": acc_num,
            "transfer_type": transfer_type,
            "amount": amt,
            "content": full_content,
            "raw_content": content_part or desc_part,
            "reference_code": ref_code,
            "transaction_date": tx_date or datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "dedupe_key": dedupe_key,
            "is_test": bool(item.get("_test", False)),
        })
    return normalized


def ensure_bank_tx_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS bank_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dedupe_key TEXT UNIQUE,
            sepay_id TEXT DEFAULT '',
            gateway TEXT DEFAULT '',
            account_number TEXT DEFAULT '',
            transfer_type TEXT DEFAULT 'in',
            amount INTEGER DEFAULT 0,
            content TEXT DEFAULT '',
            reference_code TEXT DEFAULT '',
            transaction_date TEXT DEFAULT '',
            matched_code TEXT DEFAULT '',
            guild_id INTEGER DEFAULT 0,
            channel_id INTEGER DEFAULT 0,
            user_id INTEGER DEFAULT 0,
            status TEXT DEFAULT 'received',
            created_at TEXT DEFAULT ''
        )
    """)


def insert_or_check_bank_tx(conn: sqlite3.Connection, tx: Dict[str, Any]) -> Tuple[bool, int]:
    """
    Chèn giao dịch vào bank_transactions.
    Trả về (is_duplicate, row_id).
    Nếu giao dịch là bản test (_test=True), tạo dedupe_key ngẫu nhiên để không bị chặn.
    """
    ensure_bank_tx_table(conn)
    dkey = tx["dedupe_key"]
    if tx.get("is_test"):
        dkey = f"test:{int(time.time() * 1000)}:{secrets.token_hex(3)}"

    existing = conn.execute(
        "SELECT id FROM bank_transactions WHERE dedupe_key = ?", (dkey,)
    ).fetchone()
    if existing:
        return True, int(existing["id"])

    now_str = datetime.now(VN_TZ).strftime("%H:%M:%S %d/%m/%Y")
    cur = conn.execute(
        """
        INSERT INTO bank_transactions (
            dedupe_key, sepay_id, gateway, account_number, transfer_type,
            amount, content, reference_code, transaction_date, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'received', ?)
        """,
        (
            dkey,
            tx.get("sepay_id", ""),
            tx.get("gateway", ""),
            tx.get("account_number", ""),
            tx.get("transfer_type", "in"),
            int(tx.get("amount", 0)),
            tx.get("content", "")[:500],
            tx.get("reference_code", ""),
            tx.get("transaction_date", ""),
            now_str,
        ),
    )
    conn.commit()
    return False, int(cur.lastrowid)


def update_bank_tx_result(
    conn: sqlite3.Connection,
    row_id: int,
    status: str,
    matched_code: str = "",
    guild_id: int = 0,
    channel_id: int = 0,
    user_id: int = 0,
) -> None:
    if not row_id:
        return
    ensure_bank_tx_table(conn)
    conn.execute(
        """
        UPDATE bank_transactions
        SET status = ?, matched_code = ?, guild_id = ?, channel_id = ?, user_id = ?
        WHERE id = ?
        """,
        (status, matched_code or "", int(guild_id or 0), int(channel_id or 0), int(user_id or 0), int(row_id)),
    )
    conn.commit()


def get_recent_bank_txs(conn: sqlite3.Connection, limit: int = 40) -> List[Dict[str, Any]]:
    ensure_bank_tx_table(conn)
    rows = conn.execute(
        "SELECT * FROM bank_transactions ORDER BY id DESC LIMIT ?", (max(1, min(200, int(limit))),)
    ).fetchall()
    return [dict(r) for r in rows]


def get_sepay_summary(conn: sqlite3.Connection) -> Dict[str, Any]:
    ensure_bank_tx_table(conn)
    today_prefix = datetime.now(VN_TZ).strftime("%d/%m/%Y")
    total_row = conn.execute(
        "SELECT COUNT(*) as cnt, COALESCE(SUM(amount), 0) as total FROM bank_transactions WHERE transfer_type = 'in' AND status NOT IN ('ignored_out', 'test')"
    ).fetchone()
    today_row = conn.execute(
        "SELECT COUNT(*) as cnt, COALESCE(SUM(amount), 0) as total FROM bank_transactions WHERE transfer_type = 'in' AND created_at LIKE ?",
        (f"%{today_prefix}",),
    ).fetchone()
    pending_cnt = 0
    try:
        pending_cnt = conn.execute(
            "SELECT COUNT(*) FROM pending_payments WHERE status = 'pending'"
        ).fetchone()[0]
    except Exception:
        pass
    return {
        "total_count": int(total_row["cnt"] or 0) if total_row else 0,
        "total_amount": int(total_row["total"] or 0) if total_row else 0,
        "today_count": int(today_row["cnt"] or 0) if today_row else 0,
        "today_amount": int(today_row["total"] or 0) if today_row else 0,
        "pending_count": int(pending_cnt or 0),
    }


# =============================================================================
# II. LOWKEY MINIMAL UI PRESET (HẠN CHẾ TEXT HẾT CỠ)
# =============================================================================
LOWKEY_PRESETS: Dict[str, Dict[str, Any]] = {
    "ticket_panel_config.json": {
        "title": "Support",
        "description": "Chọn mục bên dưới.",
        "color": "#1E1F22",
        "banner_url": "",
        "footer": "",
        "buttons": {
            "buy": {"label": "Mua", "emoji": "", "style": "secondary"},
            "ask": {"label": "Hỏi / BH", "emoji": "", "style": "secondary"},
            "qr": {"label": "QR", "emoji": "", "style": "secondary"},
        },
        "extra_buttons": [],
    },
    "menus_ui_config.json": {
        "ticket_inside": {
            "welcome_ping": "{user}",
            "status_waiting_emoji": "",
            "status_waiting_text": "Chờ nhận",
            "status_claimed_emoji": "",
            "status_claimed_text": "{staff}",
            "claim_reply": "{staff} đã nhận.",
            "welcome_hint": "",
            "footer": "",
            "color": "#1E1F22",
            "buttons": {
                "claim": {"emoji": "", "label": "Nhận"},
                "create_bill": {"emoji": "", "label": "Bill"},
                "done": {"emoji": "", "label": "Done"},
                "rename": {"emoji": "", "label": "Đổi tên"},
                "qr": {"emoji": "", "label": "QR"},
                "send_acc": {"emoji": "", "label": "Gửi Acc"},
                "security": {"emoji": "", "label": "Bảo mật"},
                "close_req": {"emoji": "", "label": "YC Đóng"},
                "close": {"emoji": "", "label": "Đóng"},
            },
        },
        "warranty": {
            "emoji": "",
            "title": "Bảo hành",
            "color": "#1E1F22",
            "description": "• Không đổi pass/mail acc dùng chung\n• Không share cookie/token\n• Lỗi nhắn ticket đổi 1-1",
        },
        "store_panel_buttons": {
            "select_placeholder": "Chọn sản phẩm...",
            "buy_ticket": {"emoji": "", "label": "Mua"},
            "ask_ticket": {"emoji": "", "label": "Hỏi / BH"},
            "qr": {"emoji": "", "label": "QR"},
            "warranty": {"emoji": "", "label": "Bảo hành"},
            "refresh": {"emoji": "", "label": "Làm mới"},
            "buy_now": {"emoji": "", "label": "Mua ngay"},
            "qr_now": {"emoji": "", "label": "VietQR"},
        },
    },
    "qr_ui_config.json": {
        "qr_minutes": 10,
        "qr_title_emoji": "",
        "qr_title": "VietQR · {minutes}p",
        "qr_color": "#1E1F22",
        "qr_bullet": "·",
        "qr_bank_label": "Bank",
        "qr_acc_label": "STK",
        "qr_owner_label": "Chủ TK",
        "qr_amount_label": "Tiền",
        "qr_amount_emoji": "",
        "qr_channel_label": "Kênh",
        "qr_note_emoji": "",
        "qr_note_title": "Nội dung",
        "qr_expire_emoji": "",
        "qr_expire_text": "",
        "qr_footer_emoji": "",
        "qr_footer_hint": "",
        "qr_bottom_footer": "{code} · {minutes}p",
        "quick_title_emoji": "",
        "quick_title": "VietQR",
        "quick_intro": "",
        "quick_footer_emoji": "",
        "quick_footer_hint": "",
        "quick_color": "#1E1F22",
        "expired_emoji": "",
        "expired_title": "Hết hạn · {code}",
        "expired_note": "Tạo lại bằng `.qr`.",
        "expired_notice_emoji": "",
        "expired_notice_text": "QR `{code}` hết hạn.",
        "paid_emoji": "",
        "paid_title": "Đã nhận · {amount}",
        "paid_intro": "",
        "paid_note": "",
        "paid_color": "#23A559",
    },
    "banggia_config.json": {
        "title": "Bảng giá",
        "description": "",
        "body": "",
        "bullet_emoji": "",
        "banner_url": "server",
        "footer": "",
    },
    "panel_config.json": {
        "title": "Store",
        "description": "Chọn mục bên dưới.",
        "banner_url": "",
        "footer": "",
    },
    "legit_config.json": {
        "button_label": "Gửi Legit",
        "button_emoji": "",
        "button_style": "secondary",
        "embed_title_emoji": "",
        "embed_title": "Legit",
        "embed_color": "#1E1F22",
        "request_template": "{customer} → {staff} · {product} · {stars}",
        "request_footer": "#{bill_no} · [OID:{order_id}]",
        "star_emoji": "★",
        "modal_title": "Đánh giá (Legit)",
        "star_default": "5",
        "placeholder_note": "Nhận xét ngắn...",
        "review_title_emoji": "",
        "review_title": "",
        "review_template": "{customer} · {product}\n{stars} ({star_count}/5)\n> {comment}",
        "review_footer": "Legit #{legit_no}",
        "review_color": "#1E1F22",
        "review_banner_url": "",
        "sync_footer_tag": True,
    },
    "bill_config.json": {
        "prefix": "·",
        "bill_label": "#",
        "of_label": "·",
        "product_label": "",
        "qty_label": "×",
        "pending_emoji": "○",
        "pending_text": "Đang làm",
        "done_emoji": "●",
        "done_text": "Done",
        "line_template": "{prefix} Bill `{bill_no}` · {customer} · {product} ×`{qty}` · {status}",
        "product_wrap": "code",
        "emoji_position": "before",
        "default_product_emoji": "",
        "product_emojis": [],
    },
    "giveaway_config.json": {
        "style_mode": "mkbot",
        "entry_mode": "reaction",
        "font_style": "normal",
        "color": "#2B2D31",
        "ended_color": "#2B2D31",
        "button_style": "secondary",
        "emojis": {
            "header": "",
            "bullet": "·",
            "prize": "",
            "gift": "<a:gift:1514162401442791427>",
            "join": "<:User_ID:1538452605309689976>",
            "clock": "<a:clock:1525734822180552785>",
            "host": "<a:aDecorate_Star:1526884229688983592>",
            "winners": "<:user:1535343261454041098>",
            "announce": "<a:ga:1532424897710522368>",
            "error": "<:icon_no:1543662184335147038>",
            "time": "<a:clock:1525734822180552785>",
            "entries": "",
            "button": "",
        },
        "texts": {
            "content_header": "# ⊹ ⋆˚࿔ G I V E A W A Y 𝜗𝜚˚⋆ ⊹",
            "title": "**{prize}**",
            "ended_title": "**{prize}**",
            "reroll_title": "Giveaway · Reroll",
            "button_label": "Tham gia",
            "body_template": "{join_emoji} Nhấn vào {gift_emoji} để tham gia\n{clock_emoji} Đếm ngược: {end_time}\n{host_emoji} Tổ chức bởi: {host}",
            "ended_template": "{join_emoji} **Giveaway đã kết thúc!**\n{clock_emoji} Trạng thái: **Đã kết thúc**\n{host_emoji} Tổ chức bởi: {host}\n\n{winner_emoji} **Người chiến thắng:** {winner_mentions}",
            "reroll_embed_template": "{join_emoji} **Giveaway đã kết thúc!**\n{clock_emoji} Trạng thái: **Đã kết thúc**\n{host_emoji} Tổ chức bởi: {host}\n\n{winner_emoji} **Người chiến thắng (Reroll):** {winner_mentions}",
            "footer": "Giveaway với {winners} giải • Kết thúc lúc {end_vn_time}",
            "claim_note": "",
            "banner_url": "",
        },
    },
}


def apply_lowkey_preset() -> List[str]:
    """Áp dụng toàn bộ cấu hình giao diện Lowkey tối giản (ít text nhất) cho bot."""
    updated = []
    os.makedirs(CONFIG_DIR, exist_ok=True)
    for fname, payload in LOWKEY_PRESETS.items():
        path = os.path.join(CONFIG_DIR, fname)
        # Giữ lại banner_url hiện có nếu người dùng đã đặt URL riêng
        if fname in ("ticket_panel_config.json", "panel_config.json", "banggia_config.json") and os.path.exists(path):
            old = _read_json(path, {})
            new_cfg = json.loads(json.dumps(payload))
            if isinstance(old, dict) and str(old.get("banner_url") or "").startswith("http"):
                new_cfg["banner_url"] = old["banner_url"]
        else:
            new_cfg = json.loads(json.dumps(payload))
        _write_json(path, new_cfg)
        updated.append(fname)
    return updated


# =============================================================================
# III. PORTABLE BACKUP & RESTORE (CHỐNG MẤT DATA KHI ĐỔI / HẾT HẠN HOST)
# =============================================================================
def load_backup_config() -> Dict[str, Any]:
    cfg = _read_json(BACKUP_CONFIG_FILE, DEFAULT_BACKUP_CONFIG)
    merged = json.loads(json.dumps(DEFAULT_BACKUP_CONFIG))
    if isinstance(cfg, dict):
        merged.update(cfg)
    env_ch = (os.getenv("AUTO_BACKUP_CHANNEL_ID") or "").strip()
    if env_ch.isdigit() and str(merged.get("channel_id") or "0") in ("", "0"):
        merged["channel_id"] = env_ch
    return merged


def save_backup_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    cur = load_backup_config()
    cur["enabled"] = bool(raw.get("enabled", cur.get("enabled", True)))
    try:
        cur["interval_hours"] = max(1, min(168, int(raw.get("interval_hours") or cur.get("interval_hours", 24))))
    except Exception:
        cur["interval_hours"] = 24
    ch_val = str(raw.get("channel_id") if "channel_id" in raw else cur.get("channel_id", "0")).strip()
    cur["channel_id"] = ch_val if ch_val.isdigit() else "0"
    cur["dm_owner"] = bool(raw.get("dm_owner", cur.get("dm_owner", True)))
    if "last_backup_at" in raw:
        cur["last_backup_at"] = str(raw["last_backup_at"])
    _write_json(BACKUP_CONFIG_FILE, cur)
    return cur


def _sqlite_safe_dump_bytes(db_path: str) -> Optional[bytes]:
    """Sao chép an toàn SQLite bằng API online backup để không bao giờ lỗi file đang ghi."""
    if not os.path.exists(db_path):
        return None
    tmp_path = db_path + ".snap.tmp"
    try:
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(tmp_path)
        with dst:
            src.backup(dst)
        dst.close()
        src.close()
        with open(tmp_path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def build_backup_zip_bytes(db_path: str) -> Tuple[bytes, str, List[str]]:
    """Tạo file .zip backup hoàn chỉnh (SQLite DB + config JSON + data JSON, KHÔNG chứa secret)."""
    buf = io.BytesIO()
    included: List[str] = []
    ts_name = datetime.now(VN_TZ).strftime("%Y%m%d_%H%M%S")
    filename = f"bot_backup_{ts_name}.zip"

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        db_bytes = _sqlite_safe_dump_bytes(db_path)
        if db_bytes:
            zf.writestr("bot_data.db", db_bytes)
            included.append("bot_data.db")

        for fname in sorted(SAFE_BACKUP_CONFIGS):
            fpath = os.path.join(CONFIG_DIR, fname)
            if os.path.isfile(fpath):
                zf.write(fpath, f"config/{fname}")
                included.append(f"config/{fname}")

        for fname in sorted(SAFE_BACKUP_DATA):
            fpath = os.path.join(DATA_DIR, fname)
            if os.path.isfile(fpath):
                zf.write(fpath, f"data/{fname}")
                included.append(f"data/{fname}")

        manifest = {
            "created_at": datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S +07:00"),
            "files": included,
            "version": 2,
        }
        zf.writestr("backup_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    return buf.getvalue(), filename, included


def restore_backup_bytes(filename: str, raw_bytes: bytes, db_path: str) -> Tuple[bool, str, List[str]]:
    """
    Khôi phục dữ liệu từ file `.db` hoặc `.zip` (có kiểm tra định dạng & chống Zip Slip).
    Tự động lưu bản dự phòng `.pre_restore.bak` trước khi ghi đè.
    """
    if not raw_bytes or len(raw_bytes) < 16:
        return False, "File rỗng hoặc không hợp lệ.", []

    low = (filename or "").lower()
    restored: List[str] = []

    if low.endswith(".db"):
        if not raw_bytes.startswith(b"SQLite format 3\x00"):
            return False, "File .db không đúng định dạng SQLite3.", []
        db_dir = os.path.dirname(os.path.abspath(db_path))
        os.makedirs(db_dir, exist_ok=True)
        if os.path.exists(db_path):
            try:
                shutil.copy2(db_path, db_path + ".pre_restore.bak")
            except Exception:
                pass
        with open(db_path, "wb") as f:
            f.write(raw_bytes)
        restored.append("bot_data.db")
        return True, "Đã khôi phục bot_data.db.", restored

    if low.endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes), "r")
        except Exception as e:
            return False, f"File ZIP hỏng: {e}", []

        with zf:
            for member in zf.namelist():
                norm = member.replace("\\", "/").lstrip("/")
                if ".." in norm.split("/") or norm.endswith("/"):
                    continue
                if norm == "bot_data.db":
                    db_raw = zf.read(member)
                    if not db_raw.startswith(b"SQLite format 3\x00"):
                        continue
                    db_dir = os.path.dirname(os.path.abspath(db_path))
                    os.makedirs(db_dir, exist_ok=True)
                    if os.path.exists(db_path):
                        try:
                            shutil.copy2(db_path, db_path + ".pre_restore.bak")
                        except Exception:
                            pass
                    with open(db_path, "wb") as f:
                        f.write(db_raw)
                    restored.append("bot_data.db")
                elif norm.startswith("config/"):
                    fname = norm.split("/", 1)[1]
                    if "/" not in fname and fname in SAFE_BACKUP_CONFIGS:
                        content = zf.read(member)
                        json.loads(content.decode("utf-8"))  # validate JSON
                        os.makedirs(CONFIG_DIR, exist_ok=True)
                        with open(os.path.join(CONFIG_DIR, fname), "wb") as f:
                            f.write(content)
                        restored.append(norm)
                elif norm.startswith("data/"):
                    fname = norm.split("/", 1)[1]
                    if "/" not in fname and fname in SAFE_BACKUP_DATA:
                        content = zf.read(member)
                        json.loads(content.decode("utf-8"))  # validate JSON
                        os.makedirs(DATA_DIR, exist_ok=True)
                        with open(os.path.join(DATA_DIR, fname), "wb") as f:
                            f.write(content)
                        restored.append(norm)

        if not restored:
            return False, "Không tìm thấy file hợp lệ trong bản sao lưu ZIP.", []
        return True, f"Đã khôi phục {len(restored)} tệp.", restored

    return False, "Chỉ hỗ trợ khôi phục file .zip hoặc .db.", []


def get_host_storage_info(db_path: str) -> Dict[str, Any]:
    abs_db = os.path.abspath(db_path)
    exists = os.path.exists(abs_db)
    size_bytes = os.path.getsize(abs_db) if exists else 0
    is_persistent = bool(
        os.getenv("DB_PATH")
        or os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
        or os.getenv("P_SERVER_UUID")
        or os.path.exists("/home/container")
        or os.path.isdir("/data")
    )
    platform = (
        "Railway" if os.getenv("RAILWAY_ENVIRONMENT")
        else "Render" if os.getenv("RENDER")
        else "Pterodactyl / KataBump" if (os.getenv("P_SERVER_UUID") or os.path.exists("/home/container"))
        else "Docker / VPS" if os.path.exists("/.dockerenv")
        else "Local / Custom Host"
    )
    return {
        "platform": platform,
        "db_path": abs_db,
        "db_exists": exists,
        "db_size_kb": round(size_bytes / 1024, 2),
        "is_persistent": is_persistent,
    }
