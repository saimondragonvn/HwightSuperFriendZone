# -*- coding: utf-8 -*-
"""
=============================================================================
HỆ THỐNG LỌC TỪ CẤM & GỢI Ý TỪ THAY THẾ (ANTI-SCAN WORD GUARD)
- Tự động phát hiện và XÓA các tin nhắn chứa từ khóa nhạy cảm dễ bị Discord quét.
- Thông báo rõ cho người gửi rằng từ đó không được phép nhắn và gợi ý các từ thay thế an toàn.
- Quét cả tin nhắn gửi mới (on_message) lẫn tin nhắn chỉnh sửa (on_message_edit).
- Hỗ trợ tùy chỉnh Emoji, nội dung thông báo, thêm/sửa/xóa từ cấm trên Web Dashboard & lệnh Discord.
=============================================================================
"""

import os
import re
import json
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

import discord
from discord.ext import commands

VN_TZ = timezone(timedelta(hours=7))
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
WORD_GUARD_FILE = os.path.join(DATA_DIR, "banned_words.json")

PRIMARY_BOT_OWNER_ID = int(os.getenv("BOT_OWNER_ID", "944428607642664972") or "944428607642664972")
ENV_OWNER_ID = int(os.getenv("OWNER_ID", "0") or "0") if str(os.getenv("OWNER_ID", "")).strip().isdigit() else 0
CO_OWNER_ID = int(os.getenv("CO_OWNER_ID", "1034425910327259136") or "1034425910327259136")


def is_word_guard_owner(
    user: Optional[Any],
    guild: Optional[discord.Guild] = None,
    bot: Optional[commands.Bot] = None,
) -> bool:
    """Kiểm tra Owner (Chủ Bot 944428607642664972, OWNER_ID env, Co-Owner, Chủ Server) để miễn trừ hoàn toàn."""
    if not user:
        return False
    uid = getattr(user, "id", None)
    owner_set = {PRIMARY_BOT_OWNER_ID, CO_OWNER_ID}
    if ENV_OWNER_ID:
        owner_set.add(ENV_OWNER_ID)
    if uid in owner_set:
        return True
    if guild and getattr(guild, "owner_id", None) == uid:
        return True
    if bot and getattr(bot, "owner_id", None) == uid:
        return True
    return False


def mask_banned_word(word: str) -> str:
    """Che ký tự giữa của từ cấm khi hiển thị công khai (tránh lặp lại nguyên văn từ nhạy cảm)."""
    parts = []
    for tok in re.split(r"(\s+)", str(word or "")):
        if not tok or tok.isspace():
            parts.append(tok)
            continue
        if len(tok) <= 2:
            parts.append(tok[0] + "*")
        elif len(tok) <= 4:
            parts.append(tok[0] + "*" * (len(tok) - 2) + tok[-1])
        else:
            parts.append(tok[0] + "*" * (len(tok) - 2) + tok[-1])
    return "".join(parts) or "***"


DEFAULT_RULES = [
    {"word": "nitro", "suggest": "nước ép / nt / gói N", "match_mode": "word"},
    {"word": "boost", "suggest": "đẩy / tăng cấp / buff", "match_mode": "word"},
    {"word": "acc, account", "suggest": "nick / đồ / vé", "match_mode": "word"},
    {"word": "bán, sell", "suggest": "chia sẻ / pass lại / gửi đồ", "match_mode": "word"},
    {"word": "tài khoản", "suggest": "nick / hồ sơ / đồ", "match_mode": "word"},
]

VALID_NOTIFY_MODES = ("channel_public", "ephemeral_btn", "automod", "dm_or_ephemeral", "dm_only")

DEFAULT_GUILD_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "delete_message": True,
    "notify_mode": "channel_public",
    "notify_in_channel": True,
    "notify_dm": False,
    "auto_delete_notice_sec": 0,
    "mask_word_in_public": True,
    "exempt_owner": True,
    "exempt_admins": False,
    "exempt_channel_ids": [],
    "notice_emoji": "🛡️",
    "notice_title": "🚫 TỪ KHÓA KHÔNG ĐƯỢC PHÉP NHẮN!",
    "notice_template": (
        "{emoji} {user} ơi! Từ **`{masked_word}`** bạn vừa nhắn hiện **không được phép nhắn trong server** (tin nhắn đã bị xóa).\n"
        "👉 Vui lòng thay thế bằng từ khác an toàn hơn như: **{suggest}**"
    ),
    "notice_color": "#ED4245",
    "rules": DEFAULT_RULES,
}

_MANAGE_CMD_PREFIXES = (
    ".addtucam", ".themtucam", ".banword", ".addbanword", ".camtu",
    ".deltucam", ".xoatucam", ".delbanword", ".unbanword", ".botucam",
    ".tucam", ".listtucam", ".banwords", ".listbanwords", ".dstucam", ".tucamtoggle",
    ">addtucam", ">deltucam", ">tucam", ">banword", ">delbanword",
)


def _load_all() -> Dict[str, Any]:
    try:
        with open(WORD_GUARD_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"⚠️ [WordGuard] Lỗi đọc banned_words.json: {e}")
        return {}


def _save_all(data: Dict[str, Any]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = WORD_GUARD_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, WORD_GUARD_FILE)


def _sync_notify_flags(cfg: Dict[str, Any], mode: str, explicit_notify_dm: Optional[bool] = None) -> None:
    """Đồng bộ `notify_mode` với 2 cờ legacy `notify_in_channel` / `notify_dm`."""
    if mode not in VALID_NOTIFY_MODES:
        mode = "channel_public"
    cfg["notify_mode"] = mode
    if mode == "channel_public":
        cfg["notify_in_channel"] = True
        cfg["notify_dm"] = bool(cfg.get("notify_dm", False) if explicit_notify_dm is None else explicit_notify_dm)
    elif mode in ("dm_or_ephemeral", "dm_only"):
        cfg["notify_in_channel"] = False
        cfg["notify_dm"] = True
    else:  # ephemeral_btn, automod
        cfg["notify_in_channel"] = False
        cfg["notify_dm"] = False


def get_word_guard_config(guild_id: int) -> Dict[str, Any]:
    """Đọc cấu hình Từ Cấm của một Server (mặc định xóa tin nhắn + trả lời công khai, bỏ qua Owner)."""
    all_cfg = _load_all()
    raw = all_cfg.get(str(guild_id))
    cfg = json.loads(json.dumps(DEFAULT_GUILD_CONFIG))
    if isinstance(raw, dict):
        cfg.update(raw)
        mode = str(raw.get("notify_mode") or "").strip().lower()
        if mode not in VALID_NOTIFY_MODES:
            mode = "channel_public"
        _sync_notify_flags(cfg, mode)
    cfg["exempt_owner"] = bool(cfg.get("exempt_owner", True))
    if not isinstance(cfg.get("rules"), list):
        cfg["rules"] = []
    if not isinstance(cfg.get("exempt_channel_ids"), list):
        cfg["exempt_channel_ids"] = []
    return cfg


def save_word_guard_config(guild_id: int, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Chuẩn hóa và lưu cấu hình Từ Cấm của Server vào data/banned_words.json."""
    clean = json.loads(json.dumps(DEFAULT_GUILD_CONFIG))
    clean["enabled"] = bool(raw.get("enabled", True))
    clean["delete_message"] = bool(raw.get("delete_message", True))
    mode = str(raw.get("notify_mode") or "").strip().lower()
    if mode not in VALID_NOTIFY_MODES:
        mode = "channel_public"
    _sync_notify_flags(clean, mode, explicit_notify_dm=bool(raw.get("notify_dm", False)))
    try:
        clean["auto_delete_notice_sec"] = max(0, min(120, int(raw.get("auto_delete_notice_sec", 0) or 0)))
    except Exception:
        clean["auto_delete_notice_sec"] = 0
    clean["mask_word_in_public"] = bool(raw.get("mask_word_in_public", True))
    clean["exempt_owner"] = bool(raw.get("exempt_owner", True))
    clean["exempt_admins"] = bool(raw.get("exempt_admins", False))
    clean["exempt_channel_ids"] = [str(c).strip() for c in (raw.get("exempt_channel_ids") or []) if str(c).strip().isdigit()]
    clean["notice_emoji"] = str(raw.get("notice_emoji") or "🛡️").strip()[:100]
    clean["notice_title"] = str(raw.get("notice_title") or "🚫 TỪ KHÓA KHÔNG ĐƯỢC PHÉP NHẮN!").strip()[:200]
    clean["notice_template"] = str(raw.get("notice_template") or DEFAULT_GUILD_CONFIG["notice_template"]).strip()[:1800]
    color = str(raw.get("notice_color") or "#ED4245").strip()
    clean["notice_color"] = color if re.match(r"^#[0-9a-fA-F]{6}$", color) else "#ED4245"

    clean_rules: List[Dict[str, str]] = []
    for r in (raw.get("rules") or []):
        if not isinstance(r, dict):
            continue
        w = str(r.get("word") or "").strip()[:200]
        s = str(r.get("suggest") or "").strip()[:300]
        m = str(r.get("match_mode") or "word").strip().lower()
        if m not in ("word", "contains"):
            m = "word"
        if w:
            clean_rules.append({
                "word": w,
                "suggest": s or "từ viết tắt / ký hiệu khác",
                "match_mode": m,
            })
    clean["rules"] = clean_rules

    all_cfg = _load_all()
    all_cfg[str(guild_id)] = clean
    _save_all(all_cfg)
    return clean


AUTOMOD_RULE_NAME = "[WordGuard] Anti-Scan Từ Cấm"
_CUSTOM_EMOJI_TAG_RE = re.compile(r"<a?:[A-Za-z0-9_~]+:\d+>")


def _resolve_emojis(guild: Optional[discord.Guild], text: str) -> str:
    try:
        from bot import resolve_guild_emojis_in_text
        return resolve_guild_emojis_in_text(guild, text)
    except Exception:
        return text or ""


def _automod_safe_emoji(cfg: Dict[str, Any]) -> str:
    """Discord AutoMod block_message chỉ nhận Unicode emoji chuẩn, custom <:id> dễ làm rớt custom_message."""
    raw = str(cfg.get("notice_emoji") or "").strip()
    cleaned = _CUSTOM_EMOJI_TAG_RE.sub("", raw)
    cleaned = re.sub(r":[A-Za-z0-9_~]{2,32}:", "", cleaned).strip()
    return (cleaned[:4] or "🛡️")


def _rule_keywords(rule: Dict[str, str]) -> List[str]:
    """Tách keyword_filter chuẩn Discord AutoMod cho một rule (<= 60 ký tự)."""
    out: List[str] = []
    seen = set()
    raw_words = str(rule.get("word") or "")
    mode = str(rule.get("match_mode") or "word").strip().lower()
    for tok in re.split(r"[,;|]+", raw_words):
        kw = tok.strip()
        if not kw or len(kw) > 60:
            continue
        pat = f"*{kw}*" if (mode == "contains" and "*" not in kw and len(kw) <= 58) else kw
        low = pat.lower()
        if low not in seen:
            seen.add(low)
            out.append(pat)
    return out


def _extract_automod_keywords(rules: List[Dict[str, str]]) -> List[str]:
    """Chuyển danh sách rules sang keyword_filter chuẩn Discord AutoMod (tối đa 1000 từ)."""
    keywords: List[str] = []
    seen = set()
    for r in (rules or []):
        for pat in _rule_keywords(r):
            low = pat.lower()
            if low not in seen:
                seen.add(low)
                keywords.append(pat)
            if len(keywords) >= 1000:
                return keywords
    return keywords


def _sanitize_automod_text(text: str, all_keywords: List[str]) -> str:
    """Đảm bảo custom_message không dính tag <:emoji:id> và không tự chứa từ cấm."""
    clean = _CUSTOM_EMOJI_TAG_RE.sub("", text or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    for kw in all_keywords:
        bare = kw.strip("*")
        if not bare:
            continue
        clean = re.sub(rf"(?<!\w){re.escape(bare)}(?!\w)", "***", clean, flags=re.IGNORECASE)
    return clean


def _build_automod_custom_message(
    guild: Optional[discord.Guild],
    cfg: Dict[str, Any],
    subset_rules: Optional[List[Dict[str, str]]] = None,
) -> str:
    """Tạo thông báo <= 150 ký tự thuần Unicode cho Discord AutoMod block_message."""
    emoji_str = _automod_safe_emoji(cfg)
    target_rules = subset_rules if subset_rules is not None else (cfg.get("rules") or [])
    all_kws = _extract_automod_keywords(cfg.get("rules") or [])

    if len(target_rules) == 1:
        full_sug = _sanitize_automod_text(str(target_rules[0].get("suggest") or ""), all_kws) or "từ viết tắt an toàn"
        candidates = [
            f"{emoji_str} Từ này không được phép nhắn (tránh quét)! Thay bằng: {full_sug}",
            f"{emoji_str} Không được nhắn từ này! Thay bằng: {full_sug}",
            f"{emoji_str} Hãy thay bằng: {full_sug}",
        ]
    else:
        suggests: List[str] = []
        for r in target_rules:
            s = _sanitize_automod_text(str(r.get("suggest") or ""), all_kws)
            if s:
                first_opt = s.split("/")[0].strip()
                if first_opt and first_opt not in suggests:
                    suggests.append(first_opt)
        sug_part = ", ".join(suggests[:5]) if suggests else "từ viết tắt an toàn"
        candidates = [
            f"{emoji_str} Từ này không được phép nhắn (tránh quét)! Thay bằng: {sug_part}",
            f"{emoji_str} Từ bị hạn chế! Thay bằng: {sug_part}",
            f"{emoji_str} Hãy thay bằng: {sug_part}",
        ]

    candidates.append(f"{emoji_str} Từ này không được phép nhắn để tránh Discord quét!")
    for msg in candidates:
        if len(msg) <= 150:
            return msg
    return candidates[-1][:147].rstrip() + "..."


def _pack_automod_groups(
    guild: Optional[discord.Guild],
    cfg: Dict[str, Any],
    max_groups: int,
) -> List[Tuple[str, List[str], str]]:
    """Chia danh sách từ cấm thành tối đa `max_groups` AutoMod rule để mỗi nhóm hiện đúng gợi ý riêng."""
    valid_rules = [r for r in (cfg.get("rules") or []) if _rule_keywords(r)]
    if not valid_rules:
        return []
    cap = max(1, max_groups)
    groups: List[List[Dict[str, str]]] = (
        [[r] for r in valid_rules]
        if len(valid_rules) <= cap
        else [[r] for r in valid_rules[:cap - 1]] + [valid_rules[cap - 1:]]
    )
    packed: List[Tuple[str, List[str], str]] = []
    for idx, sub in enumerate(groups, 1):
        kws = _extract_automod_keywords(sub)
        if not kws:
            continue
        name = AUTOMOD_RULE_NAME if len(groups) == 1 else f"{AUTOMOD_RULE_NAME} #{idx}"
        cmsg = _build_automod_custom_message(guild, cfg, subset_rules=sub)
        packed.append((name, kws, cmsg))
    return packed


async def sync_guild_automod(guild: Optional[discord.Guild], cfg: Dict[str, Any]) -> Tuple[bool, str]:
    """Đồng bộ hoặc gỡ bỏ rule AutoMod Discord cho WordGuard. Trả về (ok, message)."""
    if not guild:
        return False, "Không tìm thấy server"
    me = getattr(guild, "me", None)
    want_automod = bool(cfg.get("enabled", True)) and (cfg.get("notify_mode") == "automod")
    if me and not me.guild_permissions.manage_guild:
        if want_automod:
            return False, "Bot thiếu quyền Manage Server (Quản lý Máy chủ) để bật AutoMod"
        return True, ""

    try:
        existing_rules = await guild.fetch_automod_rules()
    except discord.Forbidden:
        return False, "Bot không có quyền truy cập AutoMod trên server này"
    except Exception as e:
        return False, f"Lỗi đọc AutoMod: {e}"

    owned = [r for r in existing_rules if str(getattr(r, "name", "")).startswith("[WordGuard]")]
    other_kw = [
        r for r in existing_rules
        if r not in owned and getattr(getattr(r, "trigger", None), "type", None) == discord.AutoModRuleTriggerType.keyword
    ]

    if not want_automod:
        for r in owned:
            try:
                await r.delete(reason="WordGuard chuyển khỏi chế độ AutoMod hoặc đã tắt")
            except Exception:
                pass
        return True, ""

    all_kws = _extract_automod_keywords(cfg.get("rules") or [])
    if not all_kws:
        for r in owned:
            try:
                await r.delete(reason="Danh sách từ cấm trống")
            except Exception:
                pass
        return True, "Danh sách từ cấm đang trống nên chưa tạo rule AutoMod"

    exempt_chs = []
    for cid in (cfg.get("exempt_channel_ids") or [])[:50]:
        if str(cid).isdigit():
            ch = guild.get_channel(int(cid))
            if ch is not None:
                exempt_chs.append(ch)

    # Thử chia theo nhóm để mỗi từ hiện đúng gợi ý riêng; nếu vượt trần rule AutoMod server thì gom về 1 rule
    free_slots = max(1, 6 - len(other_kw))
    plan = _pack_automod_groups(guild, cfg, free_slots)

    async def _apply_plan(items: List[Tuple[str, List[str], str]]) -> None:
        kept_ids = set()
        for idx, (r_name, kws, cmsg) in enumerate(items):
            trigger = discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.keyword, keyword_filter=kws)
            actions = [discord.AutoModRuleAction(type=discord.AutoModRuleActionType.block_message, custom_message=cmsg)]
            if idx < len(owned):
                rule_obj = await owned[idx].edit(
                    name=r_name,
                    event_type=discord.AutoModRuleEventType.message_send,
                    trigger=trigger,
                    actions=actions,
                    enabled=True,
                    exempt_channels=exempt_chs,
                    reason="Cập nhật danh sách từ cấm & gợi ý WordGuard",
                )
                kept_ids.add(getattr(rule_obj, "id", getattr(owned[idx], "id", None)))
            else:
                rule_obj = await guild.create_automod_rule(
                    name=r_name,
                    event_type=discord.AutoModRuleEventType.message_send,
                    trigger=trigger,
                    actions=actions,
                    enabled=True,
                    exempt_channels=exempt_chs,
                    reason="Bật WordGuard AutoMod chặn trước khi gửi (chỉ người nhắn thấy)",
                )
                kept_ids.add(getattr(rule_obj, "id", None))
        for old_r in owned:
            if getattr(old_r, "id", None) not in kept_ids:
                try:
                    await old_r.delete(reason="Dọn rule AutoMod WordGuard thừa")
                except Exception:
                    pass

    try:
        try:
            await _apply_plan(plan)
        except discord.HTTPException:
            if len(plan) > 1:
                plan = _pack_automod_groups(guild, cfg, 1)
                await _apply_plan(plan)
            else:
                raise
    except discord.Forbidden:
        return False, "Bot thiếu quyền Manage Server để đồng bộ AutoMod"
    except discord.HTTPException as e:
        return False, f"Discord từ chối AutoMod ({getattr(e, 'text', '') or e.status}) — Bot tự lùi về nút Ephemeral"

    # Cảnh báo nếu trên server có sẵn rule AutoMod thủ công không phải [WordGuard] cũng chặn cùng từ khóa
    kw_set = {k.strip("*").lower() for k in all_kws}
    conflicts = []
    for r in other_kw:
        if not getattr(r, "enabled", True):
            continue
        r_kws = {str(x).strip("*").lower() for x in (getattr(getattr(r, "trigger", None), "keyword_filter", None) or [])}
        if kw_set & r_kws:
            conflicts.append(str(getattr(r, "name", "Rule AutoMod cũ")))

    msg = f"Đã đồng bộ {len(all_kws)} từ cấm ({len(plan)} rule AutoMod)!"
    if conflicts:
        msg += f" ⚠️ Lưu ý: server đang có rule thủ công ({', '.join(conflicts)}) cũng chặn từ này nên có thể hiện thông báo mặc định thay cho gợi ý — hãy tắt/xóa rule đó trong Cài đặt Máy chủ > AutoMod!"
    return True, msg


def find_banned_matches(text: str, rules: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """
    Quét nội dung tin nhắn tìm các từ cấm khớp quy tắc.
    Trả về danh sách [{'matched': từ_vi_phạm_thực_tế, 'suggest': gợi_ý_thay_thế}].
    """
    if not text or not rules:
        return []
    matches: List[Dict[str, str]] = []
    seen_words = set()

    for rule in rules:
        raw_words = str(rule.get("word") or "")
        suggest = str(rule.get("suggest") or "từ thay thế an toàn hơn").strip()
        mode = str(rule.get("match_mode") or "word").lower()

        tokens = sorted(
            [t.strip() for t in re.split(r"[,;|]+", raw_words) if t.strip()],
            key=len,
            reverse=True,
        )
        for kw in tokens:
            kw_low = kw.lower()
            if kw_low in seen_words:
                continue
            esc = re.escape(kw)
            if mode == "contains":
                pat = re.compile(esc, re.IGNORECASE)
            else:
                pat = re.compile(rf"(?<!\w){esc}(?!\w)", re.IGNORECASE)
            m = pat.search(text)
            if m:
                seen_words.add(kw_low)
                matches.append({"matched": m.group(0), "suggest": suggest})
                break
    return matches


class WordGuardEphemeralView(discord.ui.View):
    """Nút xem gợi ý từ thay thế dạng Ephemeral (chỉ đúng người gửi mới mở được)."""

    def __init__(self, author_id: int, embed: discord.Embed, timeout: float = 60.0):
        super().__init__(timeout=timeout)
        self.author_id = author_id
        self.embed = embed

    @discord.ui.button(
        label="Xem lý do & từ thay thế (Chỉ bạn thấy)",
        style=discord.ButtonStyle.secondary,
        emoji="🔒",
    )
    async def view_reason_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message(
                "⛔ Thông báo này là riêng tư, chỉ người vừa gửi tin nhắn mới xem được!",
                ephemeral=True,
            )
        await interaction.response.send_message(embed=self.embed, ephemeral=True)
        try:
            if interaction.message:
                await interaction.message.delete()
        except Exception:
            pass
        self.stop()


class WordGuardCog(commands.Cog, name="WordGuard"):
    """Hệ thống tự động xóa từ cấm tránh Discord quét & thông báo riêng tư cho người gửi."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._automod_synced = False

    def _build_notice_embed(
        self,
        message: discord.Message,
        cfg: Dict[str, Any],
        hits: List[Dict[str, str]],
    ) -> discord.Embed:
        is_public = cfg.get("notify_mode") == "channel_public"
        mask_pub = bool(cfg.get("mask_word_in_public", True)) and is_public
        words_raw = ", ".join(h["matched"] for h in hits)
        words_masked = ", ".join(mask_banned_word(h["matched"]) for h in hits)
        words_display = words_masked if mask_pub else words_raw
        suggest_parts = [
            h["suggest"] if len(hits) == 1 else f"`{mask_banned_word(h['matched']) if mask_pub else h['matched']}` → {h['suggest']}"
            for h in hits
        ]
        suggest_txt = " | ".join(suggest_parts)

        emoji_str = _resolve_emojis(message.guild, cfg.get("notice_emoji") or "🛡️")
        title_str = _resolve_emojis(message.guild, cfg.get("notice_title") or "🚫 TỪ KHÓA KHÔNG ĐƯỢC PHÉP NHẮN!")
        tpl = cfg.get("notice_template") or DEFAULT_GUILD_CONFIG["notice_template"]
        desc_raw = (
            tpl.replace("{emoji}", emoji_str)
            .replace("{user}", message.author.mention)
            .replace("{channel}", message.channel.mention)
            .replace("{masked_word}", words_masked)
            .replace("{word}", words_display)
            .replace("{suggest}", suggest_txt)
        )
        desc_str = _resolve_emojis(message.guild, desc_raw)

        color_hex = str(cfg.get("notice_color") or "#ED4245").lstrip("#")
        try:
            color_val = int(color_hex, 16)
        except ValueError:
            color_val = 0xED4245

        embed = discord.Embed(
            title=title_str[:256] if title_str else None,
            description=desc_str[:4000],
            color=color_val,
            timestamp=datetime.now(VN_TZ),
        )
        ch_name = getattr(message.channel, "name", "kênh")
        is_public = cfg.get("notify_mode") == "channel_public"
        footer_suffix = "Bảo vệ từ khóa an toàn" if is_public else f"#{ch_name} • Chỉ mình bạn thấy"
        embed.set_footer(text=f"{message.guild.name} • {footer_suffix}")
        return embed

    async def _dispatch_notice(
        self,
        message: discord.Message,
        cfg: Dict[str, Any],
        embed: discord.Embed,
        delete_err: str = "",
    ) -> None:
        mode = str(cfg.get("notify_mode") or "ephemeral_btn").lower()
        del_sec = int(cfg.get("auto_delete_notice_sec") or 0)

        # 1. Nhánh DM (chỉ chạy nếu người dùng CHỦ ĐỘNG chọn dm_or_ephemeral / dm_only / channel+dm)
        dm_sent = False
        if mode in ("dm_or_ephemeral", "dm_only") or (mode == "channel_public" and cfg.get("notify_dm", False)):
            try:
                await message.author.send(embed=embed)
                dm_sent = True
            except discord.Forbidden:
                dm_sent = False
            except Exception as e:
                print(f"⚠️ [WordGuard] Lỗi gửi DM cảnh báo cho {message.author}: {e}")
                dm_sent = False

        if mode == "dm_only":
            return

        # 2. Nhánh Ephemeral tại kênh (mặc định, fallback của automod cho Admin/rule ngoại lệ, hoặc khi DM bị khóa)
        if mode in ("ephemeral_btn", "automod") or (mode == "dm_or_ephemeral" and not dm_sent):
            if delete_err:
                prompt = f"⚠️ {message.author.mention} {delete_err}"
            elif cfg.get("delete_message", True):
                prompt = f"🔒 {message.author.mention} Tin nhắn đã bị xóa vì chứa từ khóa hạn chế."
            else:
                prompt = f"🔒 {message.author.mention} Tin nhắn có chứa từ khóa hạn chế *(đang tắt tự xóa)*."
            if mode == "dm_or_ephemeral":
                prompt += " *(Do bạn đang khóa DM, bấm nút dưới để xem riêng từ thay thế)*"
            view_timeout = max(15.0, float(del_sec or 60))
            kwargs: Dict[str, Any] = {
                "content": prompt,
                "view": WordGuardEphemeralView(message.author.id, embed, timeout=view_timeout),
                "allowed_mentions": discord.AllowedMentions(users=True),
            }
            if del_sec > 0:
                kwargs["delete_after"] = del_sec
            try:
                await message.channel.send(**kwargs)
            except Exception as e:
                print(f"⚠️ [WordGuard] Lỗi gửi nút Ephemeral tại kênh: {e}")
            return

        # 3. Nhánh công khai tại kênh (mặc định: xóa tin vi phạm xong gửi cảnh báo công khai tag trực tiếp người gửi)
        if mode == "channel_public":
            public_content = f"🚫 {message.author.mention} Từ/cụm từ bạn vừa gửi **không được phép nhắn trong server**!"
            if delete_err:
                public_content += f"\n⚠️ {delete_err}"
            kwargs = {
                "content": public_content,
                "embed": embed,
                "allowed_mentions": discord.AllowedMentions(users=True, roles=False, everyone=False),
            }
            if del_sec > 0:
                kwargs["delete_after"] = del_sec
            try:
                await message.channel.send(**kwargs)
            except Exception as e:
                print(f"⚠️ [WordGuard] Lỗi gửi cảnh báo công khai tại kênh: {e}")

    async def _check_and_handle_message(self, message: discord.Message) -> bool:
        if not message or not message.guild or message.author.bot:
            return False
        content = (message.content or "").strip()
        if not content:
            return False

        # Cho phép Admin/Staff chạy các lệnh quản trị danh sách từ cấm mà không bị tự xóa
        low = content.lower()
        if any(low.startswith(p) for p in _MANAGE_CMD_PREFIXES):
            perms = getattr(message.author, "guild_permissions", None)
            if perms and (perms.manage_messages or perms.administrator):
                return False

        cfg = get_word_guard_config(message.guild.id)
        if not cfg.get("enabled", True):
            return False

        # 1. Miễn trừ Owner cố định (944428607642664972 / OWNER_ID / Co-Owner / guild.owner_id)
        if cfg.get("exempt_owner", True) and is_word_guard_owner(message.author, message.guild, self.bot):
            return False

        # Bỏ qua nếu kênh nằm trong danh sách miễn trừ
        exempt_chs = set(str(c) for c in (cfg.get("exempt_channel_ids") or []))
        if str(message.channel.id) in exempt_chs:
            return False

        # Bỏ qua Admin nếu bật tùy chọn exempt_admins
        if cfg.get("exempt_admins", False):
            perms = getattr(message.author, "guild_permissions", None)
            if perms and (perms.administrator or perms.manage_guild):
                return False

        hits = find_banned_matches(content, cfg.get("rules") or [])
        if not hits:
            return False

        # 2. Xóa ngay tin nhắn vi phạm (bắt lỗi an toàn nếu tin đã bị xóa trước hoặc thiếu quyền)
        delete_err = ""
        if cfg.get("delete_message", True):
            try:
                await message.delete()
            except discord.Forbidden:
                delete_err = "Bot **thiếu quyền Quản lý tin nhắn (Manage Messages)** ở kênh này nên không xóa được tin!"
                print(f"⚠️ [WordGuard] Thiếu quyền xóa tin nhắn trong #{getattr(message.channel, 'name', '?')}")
            except discord.NotFound:
                pass
            except Exception as e:
                delete_err = f"Không xóa được tin nhắn ({e})"
                print(f"⚠️ [WordGuard] Không thể xóa tin nhắn trong #{getattr(message.channel, 'name', '?')}: {e}")

        # 3. Gửi thông báo công khai tại kênh (hoặc chế độ đã chọn) — không lặp nguyên văn từ nhạy cảm
        embed = self._build_notice_embed(message, cfg, hits)
        await self._dispatch_notice(message, cfg, embed, delete_err=delete_err)
        return True

    @commands.Cog.listener()
    async def on_ready(self):
        if self._automod_synced:
            return
        self._automod_synced = True
        for guild in list(self.bot.guilds):
            cfg = get_word_guard_config(guild.id)
            if cfg.get("notify_mode") == "automod":
                ok, msg = await sync_guild_automod(guild, cfg)
                if msg:
                    print(f"{'✅' if ok else '⚠️'} [WordGuard] AutoMod ({guild.name}): {msg}")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        await self._check_and_handle_message(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before and after and before.content != after.content:
            await self._check_and_handle_message(after)

    @commands.command(name="tucam", aliases=["listtucam", "banwords", "listbanwords", "dstucam"])
    @commands.has_permissions(manage_messages=True)
    async def cmd_list_banned_words(self, ctx: commands.Context):
        """Xem danh sách từ cấm tránh Discord quét & các từ gợi ý thay thế."""
        cfg = get_word_guard_config(ctx.guild.id)
        rules = cfg.get("rules") or []
        status = "🟢 Đang BẬT" if cfg.get("enabled", True) else "🔴 Đang TẮT"
        if not rules:
            desc = "Hiện chưa có từ cấm nào trong danh sách. Dùng `.addtucam <từ_cấm> | <từ_thay_thế>` hoặc Web Dashboard để thêm."
        else:
            lines = []
            for idx, r in enumerate(rules, 1):
                mode_tag = "chứa chuỗi" if r.get("match_mode") == "contains" else "nguyên từ"
                lines.append(f"`{idx}.` 🚫 **`{r['word']}`** *(kiểu: {mode_tag})* → 💡 Thay bằng: **{r['suggest']}**")
            desc = "\n".join(lines[:30])
            if len(lines) > 30:
                desc += f"\n\n*...và {len(lines) - 30} từ khác (Xem đầy đủ trên Web Dashboard)*"

        embed = discord.Embed(
            title=f"🛡️ DANH SÁCH TỪ CẤM CHỐNG DISCORD QUÉT ({status})",
            description=desc,
            color=0xED4245 if cfg.get("enabled", True) else 0x95A5A6,
            timestamp=datetime.now(VN_TZ),
        )
        embed.set_footer(text="Thêm: .addtucam <từ> | <từ thay thế> • Xóa: .deltucam <từ>")
        await ctx.reply(embed=embed)

    @commands.command(name="addtucam", aliases=["themtucam", "banword", "addbanword", "camtu"])
    @commands.has_permissions(manage_messages=True)
    async def cmd_add_banned_word(self, ctx: commands.Context, *, raw: str = ""):
        """
        Thêm từ cấm + từ thay thế gợi ý:
          .addtucam nitro | nước ép / nt
          .addtucam sell | chia sẻ | contains
        """
        parts = [p.strip() for p in (raw or "").split("|") if p.strip()]
        if not parts:
            return await ctx.reply(
                "📌 **Cú pháp thêm từ cấm:**\n"
                "• `.addtucam <từ_cấm> | <từ_thay_thế>` *(VD: `.addtucam nitro | nước ép / nt`)*\n"
                "• `.addtucam <từ_cấm> | <từ_thay_thế> | contains` *(Nếu muốn chặn cả khi từ nằm dính trong chữ khác)*"
            )
        word = parts[0]
        suggest = parts[1] if len(parts) >= 2 else "từ viết tắt / ký hiệu an toàn hơn"
        mode = "contains" if (len(parts) >= 3 and parts[2].lower() in ("contains", "chuoi", "sub")) else "word"

        cfg = get_word_guard_config(ctx.guild.id)
        rules = cfg.get("rules") or []
        updated = False
        for r in rules:
            if str(r.get("word", "")).strip().lower() == word.lower():
                r["suggest"] = suggest
                r["match_mode"] = mode
                updated = True
                break
        if not updated:
            rules.append({"word": word, "suggest": suggest, "match_mode": mode})
        cfg["rules"] = rules
        saved = save_word_guard_config(ctx.guild.id, cfg)
        if saved.get("notify_mode") == "automod":
            await sync_guild_automod(ctx.guild, saved)

        try:
            await ctx.message.delete()
        except Exception:
            pass
        await ctx.send(
            f"✅ Đã {'cập nhật' if updated else 'thêm'} từ cấm **`{word}`** *(kiểu: `{mode}`)* → Gợi ý thay bằng: **{suggest}**",
            delete_after=12,
        )

    @commands.command(name="deltucam", aliases=["xoatucam", "delbanword", "unbanword", "botucam"])
    @commands.has_permissions(manage_messages=True)
    async def cmd_del_banned_word(self, ctx: commands.Context, *, word: str = ""):
        """Xóa một từ khỏi danh sách từ cấm: .deltucam nitro"""
        target = (word or "").strip().lower()
        if not target:
            return await ctx.reply("❌ Vui lòng nhập từ cần xóa khỏi danh sách cấm. VD: `.deltucam nitro`")

        cfg = get_word_guard_config(ctx.guild.id)
        old_rules = cfg.get("rules") or []
        new_rules = [r for r in old_rules if target not in [x.strip().lower() for x in r.get("word", "").split(",")]]
        if len(new_rules) == len(old_rules):
            return await ctx.reply(f"⚠️ Không tìm thấy `{word}` trong danh sách từ cấm.")
        cfg["rules"] = new_rules
        saved = save_word_guard_config(ctx.guild.id, cfg)
        if saved.get("notify_mode") == "automod":
            await sync_guild_automod(ctx.guild, saved)
        await ctx.reply(f"🗑️ Đã gỡ **`{word}`** khỏi danh sách từ cấm!")

    @commands.command(name="tucamtoggle", aliases=["battucam", "tattucam"])
    @commands.has_permissions(manage_messages=True)
    async def cmd_toggle_word_guard(self, ctx: commands.Context, state: str = ""):
        """Bật/tắt hệ thống lọc từ cấm: .tucamtoggle [on|off]"""
        cfg = get_word_guard_config(ctx.guild.id)
        s = (state or "").strip().lower()
        if s in ("on", "bat", "1", "true"):
            cfg["enabled"] = True
        elif s in ("off", "tat", "0", "false"):
            cfg["enabled"] = False
        else:
            cfg["enabled"] = not bool(cfg.get("enabled", True))
        saved = save_word_guard_config(ctx.guild.id, cfg)
        await sync_guild_automod(ctx.guild, saved)
        await ctx.reply(f"🛡️ Hệ thống Lọc Từ Cấm đã chuyển sang: **{'🟢 BẬT' if saved['enabled'] else '🔴 TẮT'}**")


async def setup(bot: commands.Bot):
    await bot.add_cog(WordGuardCog(bot))
