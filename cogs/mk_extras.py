# -*- coding: utf-8 -*-
"""
=============================================================================
MK EXTRAS - CÁC TÍNH NĂNG HAY PORT TỪ BOT MKBOT (NODE.JS) SANG PYTHON
- Phản hồi tự động theo từ khóa  : .setword / .xword / .words
- Ghi chú (note) có ảnh          : .setnote / .note / .notes / .xnote
- Tiện ích                       : .avt / .info
- Ticket                         : .addtic @user
- Giao hàng qua DM               : .dl @user <sản phẩm> | <nội dung>
- Chào mừng thành viên mới       : .setwlc / .testwlc (hoặc chỉnh trong Dashboard)
Tất cả dữ liệu lưu ở data/mk_extras.json (không bị ghi đè khi deploy).
=============================================================================
"""
import os
import re
import json
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

import discord
from discord.ext import commands

VN_TZ = timezone(timedelta(hours=7))
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
STORE_FILE = os.path.join(DATA_DIR, "mk_extras.json")

OWNER_ID = 944428607642664972
CO_OWNER_ID = 1034425910327259136
OWNER_IDS = {OWNER_ID, CO_OWNER_ID}

COLOR_MAIN = 0x2B2D31
COLOR_OK = 0x2ECC71
COLOR_ERR = 0xE74C3C

DEFAULT_WELCOME = {
    "enabled": False,
    "channel_id": "0",
    "title": "Chào mừng thành viên mới!",
    "message": "Chào mừng {user} đã đến với **{server}**! Bạn là thành viên thứ **{count}** 🎉",
    "image": "",
}


# =============================================================================
# I. LƯU TRỮ JSON
# =============================================================================
def load_store() -> Dict[str, Any]:
    data: Dict[str, Any] = {}
    try:
        with open(STORE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    except Exception as e:
        print(f"⚠️ [MKExtras] Lỗi đọc mk_extras.json: {e}")
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("words", {})
    data.setdefault("word_rules", {})
    data.setdefault("notes", {})
    data.setdefault("welcome", {})
    return data


def save_store(data: Dict[str, Any]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STORE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STORE_FILE)


def get_welcome(guild_id: int) -> Dict[str, Any]:
    cfg = dict(DEFAULT_WELCOME)
    cfg.update(load_store()["welcome"].get(str(guild_id), {}))
    cfg["channel_id"] = str(cfg.get("channel_id") or "0")
    return cfg


def set_welcome(guild_id: int, cfg: Dict[str, Any]) -> Dict[str, Any]:
    store = load_store()
    clean = dict(DEFAULT_WELCOME)
    clean["enabled"] = bool(cfg.get("enabled"))
    clean["channel_id"] = str(cfg.get("channel_id") or "0")
    clean["title"] = str(cfg.get("title") or "")[:200]
    clean["message"] = str(cfg.get("message") or "")[:2000]
    clean["image"] = str(cfg.get("image") or "")[:500]
    store["welcome"][str(guild_id)] = clean
    save_store(store)
    return clean


VALID_WORD_MODES = ("all", "exclude", "only")


def _clean_id_list(raw: Any, limit: int = 50) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[\s,;]+", raw)
    elif isinstance(raw, (list, tuple, set)):
        parts = list(raw)
    else:
        return []
    out: List[str] = []
    seen: Set[str] = set()
    for p in parts:
        digits = re.sub(r"\D+", "", str(p or ""))
        if digits and digits not in seen:
            seen.add(digits)
            out.append(digits)
        if len(out) >= limit:
            break
    return out


def normalize_word_rule(raw: Any) -> Dict[str, Any]:
    """Chuẩn hóa luật lọc Role/User cho 1 từ khóa phản hồi tự động."""
    if not isinstance(raw, dict):
        return {"mode": "all", "role_ids": [], "user_ids": [], "except_user_ids": []}
    mode = str(raw.get("mode") or "all").strip().lower()
    if mode not in VALID_WORD_MODES:
        mode = "all"
    role_ids = _clean_id_list(raw.get("role_ids"))
    user_ids = _clean_id_list(raw.get("user_ids"))
    except_user_ids = _clean_id_list(raw.get("except_user_ids"))
    if mode != "all" and not role_ids and not user_ids:
        mode = "all"
    return {
        "mode": mode,
        "role_ids": role_ids,
        "user_ids": user_ids,
        "except_user_ids": except_user_ids,
    }


def is_word_rule_applicable(
    member: Any,
    rule: Optional[Dict[str, Any]],
    member_role_ids: Optional[Set[str]] = None,
) -> bool:
    """
    Kiểm tra 1 từ khóa phản hồi tự động có áp dụng cho người gửi này không:
    - mode == 'all'     : áp dụng cho mọi người.
    - mode == 'exclude' : KHÔNG áp dụng cho các Role / Người chơi trong role_ids, user_ids.
    - mode == 'only'    : CHỈ áp dụng cho các Role / Người chơi trong role_ids, user_ids
                          (vẫn bỏ qua nếu người chơi nằm trong except_user_ids).
    """
    norm = normalize_word_rule(rule)
    mode = norm["mode"]
    if mode == "all":
        return True

    uid_str = str(getattr(member, "id", "") or "")
    if member_role_ids is not None:
        rset = {str(x) for x in member_role_ids}
    else:
        rset = {str(r.id) for r in getattr(member, "roles", [])}

    rule_roles = set(norm["role_ids"])
    rule_users = set(norm["user_ids"])
    except_users = set(norm["except_user_ids"])

    if mode == "exclude":
        if uid_str and uid_str in rule_users:
            return False
        if rule_roles and (rset & rule_roles):
            return False
        return True

    # mode == "only"
    if uid_str and uid_str in except_users:
        return False
    if uid_str and uid_str in rule_users:
        return True
    if rule_roles and (rset & rule_roles):
        return True
    return False


def get_words() -> Dict[str, str]:
    return dict(load_store()["words"])


def get_word_entries() -> List[Dict[str, Any]]:
    """Trả về danh sách đầy đủ từ khóa + phản hồi + luật lọc Role/User cho Dashboard."""
    store = load_store()
    words = store.get("words") or {}
    rules = store.get("word_rules") or {}
    out: List[Dict[str, Any]] = []
    for trig, resp in words.items():
        r = normalize_word_rule(rules.get(trig))
        out.append({
            "trigger": trig,
            "response": resp,
            "mode": r["mode"],
            "role_ids": r["role_ids"],
            "user_ids": r["user_ids"],
            "except_user_ids": r["except_user_ids"],
        })
    return out


def set_words(words: Dict[str, str]) -> Dict[str, str]:
    store = load_store()
    old_rules = store.get("word_rules") or {}
    clean: Dict[str, str] = {}
    new_rules: Dict[str, Any] = {}
    for trig, resp in words.items():
        t = str(trig or "").strip().lower()[:100]
        r = str(resp or "").strip()[:1900]
        if t and r:
            clean[t] = r
            if t in old_rules:
                nr = normalize_word_rule(old_rules[t])
                if nr["mode"] != "all":
                    new_rules[t] = nr
    store["words"] = clean
    store["word_rules"] = new_rules
    save_store(store)
    return clean


def set_word_entries(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Lưu đồng bộ danh sách từ khóa + luật lọc Role/User từ Web Dashboard."""
    store = load_store()
    clean_words: Dict[str, str] = {}
    clean_rules: Dict[str, Any] = {}
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        t = str(it.get("trigger") or "").strip().lower()[:100]
        r = str(it.get("response") or "").strip()[:1900]
        if not t or not r:
            continue
        clean_words[t] = r
        rule = normalize_word_rule({
            "mode": it.get("mode", "all"),
            "role_ids": it.get("role_ids") or [],
            "user_ids": it.get("user_ids") or [],
            "except_user_ids": it.get("except_user_ids") or [],
        })
        if rule["mode"] != "all":
            clean_rules[t] = rule
    store["words"] = clean_words
    store["word_rules"] = clean_rules
    save_store(store)
    return get_word_entries()


# =============================================================================
# II. HÀM TIỆN ÍCH
# =============================================================================
def resolve_shortcodes(guild: Optional[discord.Guild], text: str) -> str:
    """Chuyển :ten_emoji: thành emoji custom của server."""
    if not guild or not text or not guild.emojis:
        return text or ""
    emoji_map = {e.name.lower(): str(e) for e in guild.emojis}
    return re.sub(
        r"(?<!<a)(?<!<):([A-Za-z0-9_]{2,32}):(?!\d+>)",
        lambda m: emoji_map.get(m.group(1).lower(), m.group(0)),
        text,
    )


def is_staff(member: Any) -> bool:
    if not member:
        return False
    if getattr(member, "id", None) in OWNER_IDS:
        return True
    perms = getattr(member, "guild_permissions", None)
    return bool(perms and (perms.administrator or perms.manage_messages or perms.manage_guild))


def valid_url(url: str) -> bool:
    return bool(url) and url.startswith(("http://", "https://")) and len(url) < 2000


def fmt_ts(dt: Optional[datetime]) -> str:
    if not dt:
        return "Không rõ"
    return f"<t:{int(dt.timestamp())}:F> (<t:{int(dt.timestamp())}:R>)"


def build_welcome_embed(member: discord.Member, cfg: Dict[str, Any]) -> discord.Embed:
    guild = member.guild
    count = guild.member_count or len(guild.members)

    def fill(s: str) -> str:
        return (
            resolve_shortcodes(guild, s)
            .replace("{user}", member.mention)
            .replace("{name}", member.display_name)
            .replace("{server}", guild.name)
            .replace("{count}", str(count))
        )

    embed = discord.Embed(
        title=fill(cfg.get("title") or "") or None,
        description=fill(cfg.get("message") or "") or "Chào mừng bạn!",
        color=COLOR_MAIN,
        timestamp=datetime.now(VN_TZ),
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    if valid_url(cfg.get("image") or ""):
        embed.set_image(url=cfg["image"])
    return embed


def match_auto_reply(content: str, words: Dict[str, str]) -> Optional[Tuple[str, str]]:
    """
    Khớp từ hoặc cụm từ nằm TRONG tin nhắn (không còn bắt buộc nhắn riêng lẻ 1 từ).
    - Ưu tiên cụm từ dài hơn khớp trước (VD: 'mua nitro' ưu tiên hơn 'nitro').
    - Tự động dùng ranh giới từ Unicode (?<!\\w)...(?!\\w) để 'hi'/'ok'/'giá' khớp trong câu
      ('shop ơi giá sao ạ?') mà không nhận nhầm trong chữ khác ('nhiều', 'giáo viên').
    - Hỗ trợ cú pháp *từ* nếu muốn khớp cả khi dính liền trong chữ khác (raw substring).
    """
    if not content or not words:
        return None
    # Chuẩn hóa mention dạng <@!ID> -> <@ID> để khớp chuẩn trigger tag người dùng
    text_norm = re.sub(r"<@!(\d+)>", r"<@\1>", content.strip().lower())
    text_norm = re.sub(r"\s+", " ", text_norm)
    if not text_norm:
        return None

    # Ưu tiên cụm từ dài nhất trước
    sorted_items = sorted(
        ((str(k).strip().lower(), str(v)) for k, v in words.items() if str(k).strip() and str(v).strip()),
        key=lambda kv: len(kv[0]),
        reverse=True,
    )

    # 1. Khớp chính xác toàn tin nhắn (kể cả khi bỏ dấu câu cuối)
    stripped_whole = text_norm.strip(" !?.,~")
    for trig, resp in sorted_items:
        raw_t = trig.strip("*")
        if not raw_t:
            continue
        if text_norm == raw_t or stripped_whole == raw_t:
            return trig, resp

    # 2. Khớp từ / cụm từ nằm bất kỳ đâu trong tin nhắn
    for trig, resp in sorted_items:
        # Cho phép gộp nhiều biến thể bằng dấu phẩy hoặc dấu chấm phẩy nếu có (chỉ khi không có dấu * raw)
        is_wildcard = trig.startswith("*") or trig.endswith("*")
        raw_t = trig.strip("*").strip()
        if not raw_t:
            continue
        norm_t = re.sub(r"\s+", " ", raw_t)

        if is_wildcard:
            if norm_t in text_norm:
                return trig, resp
            continue

        parts = norm_t.split(" ")
        body_pat = r"\s+".join(re.escape(p) for p in parts if p)
        if not body_pat:
            continue
        start_bound = r"(?<!\w)" if re.match(r"^\w", norm_t) else ""
        end_bound = r"(?!\w)" if re.search(r"\w$", norm_t) else ""
        if re.search(f"{start_bound}{body_pat}{end_bound}", text_norm, flags=re.IGNORECASE):
            return trig, resp

    return None


# =============================================================================
# III. COG
# =============================================================================
class MKExtras(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._word_cooldown: Dict[Tuple[int, str], float] = {}

    # ---------------- Phản hồi tự động theo từ khóa / cụm từ ----------------
    @commands.Cog.listener("on_message")
    async def auto_word_reply(self, message: discord.Message):
        if message.author.bot or not message.guild or not message.content:
            return
        content = message.content.strip()
        if not content or content.startswith((".", ">")) or len(content) > 1500:
            return
        store = load_store()
        words = store.get("words") or {}
        if not words:
            return
        word_rules = store.get("word_rules") or {}
        # Lọc các từ khóa hợp lệ theo Role / User của người gửi trước khi khớp câu
        applicable_words = {
            trig: resp
            for trig, resp in words.items()
            if is_word_rule_applicable(message.author, word_rules.get(trig))
        }
        if not applicable_words:
            return
        # Không tự rep nếu tin nhắn đó sắp bị WordGuard xóa (với người không phải Owner)
        try:
            from cogs.word_guard import get_word_guard_config, find_banned_matches, is_word_guard_owner
            wg_cfg = get_word_guard_config(message.guild.id)
            if wg_cfg.get("enabled", True) and wg_cfg.get("delete_message", True):
                if not (wg_cfg.get("exempt_owner", True) and is_word_guard_owner(message.author, message.guild, self.bot)):
                    if str(message.channel.id) not in set(str(c) for c in (wg_cfg.get("exempt_channel_ids") or [])):
                        if find_banned_matches(content, wg_cfg.get("rules") or []):
                            return
        except Exception:
            pass
        matched = match_auto_reply(content, applicable_words)
        if not matched:
            return
        matched_trig, resp = matched
        now = time.time()
        cd_key = (message.channel.id, matched_trig)
        if now - self._word_cooldown.get(cd_key, 0) < 3:
            return
        self._word_cooldown[cd_key] = now
        text = resolve_shortcodes(message.guild, resp).replace("{user}", message.author.mention)
        try:
            await message.channel.send(
                text[:2000],
                reference=message,
                mention_author=False,
                allowed_mentions=discord.AllowedMentions(users=[message.author], roles=False, everyone=False),
            )
        except Exception as e:
            print(f"⚠️ [MKExtras] Không gửi được phản hồi từ khóa: {e}")

    @commands.command(name="setword", aliases=["addword"])
    async def cmd_setword(self, ctx: commands.Context, *, content: str = ""):
        """.setword <từ khóa / cụm từ> | <nội dung phản hồi>"""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        if "|" not in content:
            return await ctx.reply(
                "❌ Cú pháp: `.setword <từ khóa hoặc cụm từ> | <nội dung phản hồi>`\n"
                "Ví dụ: `.setword bảng giá | :heart: Xem bảng giá tại #bảng-giá nhé {user}!`\n"
                "💡 Bot tự trả lời khi tin nhắn **có chứa** từ/cụm từ đó (thêm `*từ*` nếu muốn khớp cả khi dính liền trong chữ khác)."
            )
        trig, resp = content.split("|", 1)
        trig, resp = trig.strip().lower(), resp.strip()
        if not trig or not resp:
            return await ctx.reply("❌ Từ khóa và nội dung phản hồi không được để trống.")
        store = load_store()
        store["words"][trig[:100]] = resp[:1900]
        save_store(store)
        await ctx.reply(f"✅ Đã lưu phản hồi tự động: khi tin nhắn có chứa **`{trig}`** bot sẽ tự động trả lời.")

    @commands.command(name="xword", aliases=["delword"])
    async def cmd_xword(self, ctx: commands.Context, *, trigger: str = ""):
        """.xword <từ khóa>"""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        trig = trigger.strip().lower()
        if not trig:
            return await ctx.reply("❌ Cú pháp: `.xword <từ khóa>`")
        store = load_store()
        if trig in store["words"]:
            del store["words"][trig]
            store.get("word_rules", {}).pop(trig, None)
            save_store(store)
            return await ctx.reply(f"✅ Đã xóa từ khóa `{trig}`.")
        await ctx.reply(f"❌ Không thấy từ khóa `{trig}`.")

    @commands.command(name="wordfilter", aliases=["wordrule", "loctu"])
    async def cmd_wordfilter(self, ctx: commands.Context, *, raw: str = ""):
        """
        Cài phạm vi Role/Người chơi cho 1 từ khóa phản hồi tự động:
          .wordfilter <từ_khóa> | exclude | @Role @User
          .wordfilter <từ_khóa> | only | @Role @User
          .wordfilter <từ_khóa> | all
        """
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        parts = [p.strip() for p in (raw or "").split("|")]
        if len(parts) < 2 or not parts[0]:
            return await ctx.reply(
                "📌 **Cú pháp lọc Role/User cho từ khóa Auto-Reply:**\n"
                "• `.wordfilter gay | exclude | @Admin @User` *(KHÔNG áp dụng cho Role/Người này)*\n"
                "• `.wordfilter vip | only | @VIP @User` *(CHỈ áp dụng cho Role/Người này)*\n"
                "• `.wordfilter gay | all` *(Mở lại cho mọi người)*"
            )
        trig = parts[0].lower()
        mode = parts[1].lower()
        if mode in ("boqua", "bo", "skip", "tru"):
            mode = "exclude"
        elif mode in ("chi", "onlyrole", "chirole"):
            mode = "only"
        elif mode in ("tatca", "moinguoi", "reset", "clear"):
            mode = "all"
        if mode not in VALID_WORD_MODES:
            return await ctx.reply("❌ Chế độ hợp lệ: `all`, `exclude` (không áp dụng), `only` (chỉ áp dụng).")

        store = load_store()
        if trig not in store["words"]:
            return await ctx.reply(f"❌ Không tìm thấy từ khóa `{trig}` trong danh sách Auto-Reply.")

        target_str = parts[2] if len(parts) >= 3 else ""
        role_ids = [str(r.id) for r in ctx.message.role_mentions]
        user_ids = [str(u.id) for u in ctx.message.mentions]
        # Cho phép gõ trực tiếp ID thuần nếu không tag
        for tok in re.split(r"[\s,;]+", target_str):
            if tok.isdigit() and len(tok) >= 15:
                if ctx.guild.get_role(int(tok)) and tok not in role_ids:
                    role_ids.append(tok)
                elif tok not in user_ids:
                    user_ids.append(tok)

        rule = normalize_word_rule({"mode": mode, "role_ids": role_ids, "user_ids": user_ids})
        if rule["mode"] == "all":
            store.get("word_rules", {}).pop(trig, None)
            save_store(store)
            return await ctx.reply(f"✅ Từ khóa **`{trig}`** đã mở áp dụng cho **mọi người**.")
        store.setdefault("word_rules", {})[trig] = rule
        save_store(store)
        mode_lbl = "KHÔNG áp dụng cho" if rule["mode"] == "exclude" else "CHỈ áp dụng cho"
        tags = [f"<@&{rid}>" for rid in rule["role_ids"]] + [f"<@{uid}>" for uid in rule["user_ids"]]
        await ctx.reply(f"✅ Đã lưu luật cho **`{trig}`**: {mode_lbl} {', '.join(tags)}.")

    @commands.command(name="words")
    async def cmd_words(self, ctx: commands.Context):
        """Xem danh sách từ khóa phản hồi tự động."""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        words = load_store()["words"]
        if not words:
            return await ctx.reply("📭 Chưa có từ khóa nào. Dùng `.setword <từ khóa> | <phản hồi>` hoặc Dashboard.")
        lines = [f"• `{k}` → {v[:60]}{'…' if len(v) > 60 else ''}" for k, v in list(words.items())[:40]]
        embed = discord.Embed(title="💬 Từ khóa phản hồi tự động", description="\n".join(lines), color=COLOR_MAIN)
        embed.set_footer(text=f"Tổng {len(words)} từ khóa")
        await ctx.reply(embed=embed)

    # ---------------- Ghi chú (Note) ----------------
    @commands.command(name="setnote")
    async def cmd_setnote(self, ctx: commands.Context, *, content: str = ""):
        """.setnote <tên> | <nội dung>  (đính kèm ảnh/GIF nếu muốn)"""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        if "|" not in content:
            return await ctx.reply("❌ Cú pháp: `.setnote <tên> | <nội dung>` (có thể đính kèm 1 ảnh/GIF)")
        name, text = content.split("|", 1)
        name, text = name.strip().lower()[:50], text.strip()
        if not name or not text:
            return await ctx.reply("❌ Tên và nội dung ghi chú không được để trống.")
        image = ctx.message.attachments[0].url if ctx.message.attachments else ""
        store = load_store()
        store["notes"][name] = {"text": text[:4000], "image": image}
        save_store(store)
        await ctx.reply(f"✅ Đã lưu ghi chú `{name}`. Xem bằng `.note {name}`.")

    @commands.command(name="note")
    async def cmd_note(self, ctx: commands.Context, *, name: str = ""):
        """.note <tên>"""
        name = name.strip().lower()
        notes = load_store()["notes"]
        if not name:
            return await ctx.reply("❌ Cú pháp: `.note <tên>` — xem danh sách bằng `.notes`")
        note = notes.get(name)
        if not note:
            return await ctx.reply(f"❌ Không có ghi chú `{name}`. Xem danh sách bằng `.notes`.")
        embed = discord.Embed(description=resolve_shortcodes(ctx.guild, note["text"]), color=COLOR_MAIN)
        if valid_url(note.get("image", "")):
            embed.set_image(url=note["image"])
        await ctx.send(embed=embed)

    @commands.command(name="notes")
    async def cmd_notes(self, ctx: commands.Context):
        notes = load_store()["notes"]
        if not notes:
            return await ctx.reply("📭 Chưa có ghi chú nào.")
        await ctx.reply(embed=discord.Embed(
            title="📝 Danh sách ghi chú",
            description="\n".join(f"• `{n}`" for n in list(notes)[:50]),
            color=COLOR_MAIN,
        ))

    @commands.command(name="xnote", aliases=["delnote"])
    async def cmd_xnote(self, ctx: commands.Context, *, name: str = ""):
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        name = name.strip().lower()
        store = load_store()
        if name in store["notes"]:
            del store["notes"][name]
            save_store(store)
            return await ctx.reply(f"✅ Đã xóa ghi chú `{name}`.")
        await ctx.reply(f"❌ Không có ghi chú `{name}`.")

    # ---------------- Avatar (Info chuyển sang cogs/info_lookup.py) ----------------
    @commands.command(name="avt", aliases=["avatar"])
    async def cmd_avt(self, ctx: commands.Context, member: Optional[discord.Member] = None):
        """.avt [@user]"""
        target = member or ctx.author
        fmt = "gif" if target.display_avatar.is_animated() else "png"
        embed = discord.Embed(title=f"🖼️ Avatar của {target.display_name}", color=COLOR_MAIN)
        embed.set_image(url=target.display_avatar.replace(format=fmt, size=1024).url)
        embed.description = f"[Tải ảnh gốc ({fmt.upper()} 4096px)]({target.display_avatar.replace(format=fmt, size=4096).url})"
        await ctx.reply(embed=embed, mention_author=False)

    # ---------------- Ticket: thêm/xóa người & role, cài phân quyền xem Ticket ----------------
    @commands.command(name="addtic", aliases=["addticket"])
    async def cmd_addtic(self, ctx: commands.Context, target: Optional[discord.Member | discord.Role] = None):
        """.addtic <@user | @role> — thêm người hoặc Role vào xem & chat trong kênh ticket hiện tại."""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        if not target:
            return await ctx.reply("❌ Cú pháp: `.addtic @user` hoặc `.addtic @role`")
        if not isinstance(ctx.channel, discord.TextChannel):
            return
        try:
            await ctx.channel.set_permissions(
                target,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                reason=f"{ctx.author} thêm vào ticket",
            )
        except discord.Forbidden:
            return await ctx.reply("❌ Bot thiếu quyền `Quản lý kênh` để thêm vào kênh này.")
        await ctx.send(f"✅ Đã thêm {target.mention} vào xem & chat trong kênh Ticket này.")

    @commands.command(name="removetic", aliases=["removeticket", "deltic", "xoatic"])
    async def cmd_removetic(self, ctx: commands.Context, target: Optional[discord.Member | discord.Role] = None):
        """.removetic <@user | @role> — gỡ quyền xem kênh ticket hiện tại khỏi 1 người hoặc Role."""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        if not target:
            return await ctx.reply("❌ Cú pháp: `.removetic @user` hoặc `.removetic @role`")
        if not isinstance(ctx.channel, discord.TextChannel):
            return
        try:
            await ctx.channel.set_permissions(
                target,
                view_channel=False,
                send_messages=False,
                reason=f"{ctx.author} gỡ khỏi ticket",
            )
        except discord.Forbidden:
            return await ctx.reply("❌ Bot thiếu quyền `Quản lý kênh` để gỡ quyền khỏi kênh này.")
        await ctx.send(f"🔒 Đã gỡ quyền xem kênh Ticket này của {target.mention}.")

    @commands.command(name="ticketperm", aliases=["ticketaccess", "quyenticket", "xemticket"])
    async def cmd_ticketperm(self, ctx: commands.Context, action: str = "", target: Optional[discord.Role | discord.Member] = None):
        """
        Cài đặt chính xác AI được xem Ticket của Server (hoặc chỉnh trực quan trên Web /dash -> Trong Ticket):
          .ticketperm                     -> Xem cấu hình hiện tại
          .ticketperm add @Role / @User   -> Thêm Role hoặc User được xem mọi Ticket
          .ticketperm remove @Role/@User  -> Gỡ Role hoặc User khỏi danh sách xem Ticket
          .ticketperm ping @Role          -> Bật/tắt ping Role khi có Ticket mới
          .ticketperm sync                -> Đồng bộ quyền lên 6 danh mục Ticket ngay
        """
        if not ctx.guild or not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        helpers = getattr(self.bot, "mk_helpers", {}) or {}
        load_ta = helpers.get("load_ticket_access_config")
        save_ta = helpers.get("save_ticket_access_config")
        sync_cats = helpers.get("sync_ticket_categories_permissions")
        if not load_ta or not save_ta:
            return await ctx.reply("❌ Tính năng phân quyền Ticket chưa sẵn sàng.")

        cfg = load_ta(ctx.guild.id)
        act = (action or "").strip().lower()

        if act == "sync":
            if not (ctx.author.guild_permissions.administrator or ctx.author.id in OWNER_IDS):
                return await ctx.reply("⛔ Chỉ Admin mới được đồng bộ quyền Danh mục Ticket.")
            res = await sync_cats(ctx.guild) if sync_cats else {"updated": [], "failed": []}
            return await ctx.reply(
                f"✅ Đã đồng bộ quyền xem Ticket lên **{len(res.get('updated', []))}** danh mục"
                + (f" ({', '.join(res['updated'])})" if res.get("updated") else "")
                + (f"\n⚠️ Lỗi: {'; '.join(res['failed'])}" if res.get("failed") else "")
            )

        if act in ("add", "them", "remove", "xoa", "del", "ping"):
            if not (ctx.author.guild_permissions.administrator or ctx.author.id in OWNER_IDS):
                return await ctx.reply("⛔ Chỉ Admin mới có quyền thay đổi phân quyền xem Ticket!")
            if target is None:
                return await ctx.reply(f"❌ Vui lòng tag `@Role` hoặc `@User`! Ví dụ: `.ticketperm {act} @Staff`")
            if act == "ping":
                if not isinstance(target, discord.Role):
                    return await ctx.reply("❌ Lệnh `ping` chỉ áp dụng cho `@Role`!")
                p_ids = list(cfg.get("ping_role_ids") or [])
                if target.id in p_ids:
                    p_ids.remove(target.id)
                    save_ta(ctx.guild.id, {"ping_role_ids": p_ids})
                    return await ctx.reply(f"🔕 Đã tắt tự động ping {target.mention} khi có Ticket mới.")
                p_ids.append(target.id)
                save_ta(ctx.guild.id, {"ping_role_ids": p_ids})
                return await ctx.reply(f"🔔 Đã bật tự động ping {target.mention} khi có Ticket mới!")

            if isinstance(target, discord.Role):
                r_ids = list(cfg.get("allowed_role_ids") or [])
                if act in ("add", "them"):
                    if target.id not in r_ids:
                        r_ids.append(target.id)
                    save_ta(ctx.guild.id, {"allowed_role_ids": r_ids})
                    return await ctx.reply(f"✅ Đã thêm Role {target.mention} vào danh sách **được xem & hỗ trợ Ticket**! Gõ `.ticketperm sync` để áp dụng lên cả 6 danh mục cũ.")
                else:
                    r_ids = [x for x in r_ids if x != target.id]
                    save_ta(ctx.guild.id, {"allowed_role_ids": r_ids})
                    return await ctx.reply(f"🔒 Đã gỡ Role {target.mention} khỏi danh sách xem Ticket.")
            else:
                u_ids = list(cfg.get("allowed_user_ids") or [])
                if act in ("add", "them"):
                    if target.id not in u_ids:
                        u_ids.append(target.id)
                    save_ta(ctx.guild.id, {"allowed_user_ids": u_ids})
                    return await ctx.reply(f"✅ Đã thêm {target.mention} vào danh sách **được xem mọi Ticket**!")
                else:
                    u_ids = [x for x in u_ids if x != target.id]
                    save_ta(ctx.guild.id, {"allowed_user_ids": u_ids})
                    return await ctx.reply(f"🔒 Đã gỡ {target.mention} khỏi danh sách xem Ticket.")

        roles_txt = ", ".join(f"<@&{r}>" for r in (cfg.get("allowed_role_ids") or [])) or "`Chưa chọn riêng`"
        users_txt = ", ".join(f"<@{u}>" for u in (cfg.get("allowed_user_ids") or [])) or "`Không có`"
        pings_txt = ", ".join(f"<@&{r}>" for r in (cfg.get("ping_role_ids") or [])) or "`Không ping role`"
        embed = discord.Embed(
            title="🔒 PHÂN QUYỀN XEM & TRUY CẬP TICKET",
            description=(
                f"• **Role được xem Ticket:** {roles_txt}\n"
                f"• **User đặc biệt được xem mọi Ticket:** {users_txt}\n"
                f"• **Ping Role khi mở Ticket:** {pings_txt}\n"
                f"• **Tự gồm Staff/Admin Role (Server Settings):** `{'Bật' if cfg.get('include_staff_admin_roles') else 'Tắt'}`\n"
                f"• **Tự gồm Role có quyền Administrator:** `{'Bật' if cfg.get('include_admin_perm') else 'Tắt'}`\n"
                f"• **Tự gồm Role có quyền Manage Messages:** `{'Bật' if cfg.get('include_manage_messages') else 'Tắt'}`\n"
                f"• **Khách gửi ảnh/file:** `{'Bật' if cfg.get('customer_can_attach') else 'Tắt'}` · **Khách đổi tên:** `{'Bật' if cfg.get('customer_can_rename') else 'Tắt'}`\n"
                f"• **Giới hạn Ticket mở / 1 khách:** `{cfg.get('max_open_per_user') or 'Không giới hạn'}`\n\n"
                f"💡 *Lệnh nhanh:* `.ticketperm add @Role` · `.ticketperm remove @Role` · `.ticketperm ping @Role` · `.ticketperm sync`\n"
                f"🌐 *Hoặc chỉnh trực quan bằng checkbox trên Web `/dash` → Menu & Bảng → Trong Ticket!*"
            ),
            color=0x2B2D31,
        )
        await ctx.send(embed=embed)

    # ---------------- Giao hàng qua DM ----------------
    @commands.command(name="dl", aliases=["giaohang"])
    async def cmd_dl(self, ctx: commands.Context, member: Optional[discord.Member] = None, *, content: str = ""):
        """.dl @user <sản phẩm> | <nội dung giao hàng>"""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        if not member or "|" not in content:
            return await ctx.reply("❌ Cú pháp: `.dl @user <sản phẩm> | <nội dung (tài khoản/key/link)>`")
        product, body = content.split("|", 1)
        product, body = product.strip(), body.strip()
        if not product or not body:
            return await ctx.reply("❌ Sản phẩm và nội dung không được để trống.")
        embed = discord.Embed(
            title="📦 Giao hàng thành công",
            description=f"**Sản phẩm:** {product}\n\n{body[:3500]}",
            color=COLOR_OK,
            timestamp=datetime.now(VN_TZ),
        )
        embed.set_footer(text=f"{ctx.guild.name} • Giao bởi {ctx.author.display_name}")
        try:
            await member.send(embed=embed)
        except discord.Forbidden:
            return await ctx.reply(f"⚠️ {member.mention} đang khóa tin nhắn riêng nên không gửi DM được.")
        try:
            await ctx.message.delete()
        except Exception:
            pass
        await ctx.send(f"✅ Đã giao **{product}** qua DM cho {member.mention}.", delete_after=15)

    # ---------------- Chào mừng thành viên mới ----------------
    @commands.Cog.listener("on_member_join")
    async def welcome_new_member(self, member: discord.Member):
        if member.bot:
            return
        cfg = get_welcome(member.guild.id)
        if not cfg["enabled"] or cfg["channel_id"] in ("", "0"):
            return
        channel = member.guild.get_channel(int(cfg["channel_id"]))
        if channel is None:
            try:
                channel = await member.guild.fetch_channel(int(cfg["channel_id"]))
            except Exception:
                return
        try:
            await channel.send(content=member.mention, embed=build_welcome_embed(member, cfg))
        except Exception as e:
            print(f"⚠️ [Welcome] Không gửi được tin chào mừng vào #{getattr(channel, 'name', '?')}: {e}")

    @commands.command(name="setwlc")
    async def cmd_setwlc(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None, *, message: str = ""):
        """.setwlc [#kênh] [nội dung]  |  .setwlc off"""
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        cfg = get_welcome(ctx.guild.id)
        if channel is None and message.strip().lower() == "off":
            cfg["enabled"] = False
            set_welcome(ctx.guild.id, cfg)
            return await ctx.reply("✅ Đã tắt tin nhắn chào mừng.")
        target = channel or ctx.channel
        cfg["enabled"] = True
        cfg["channel_id"] = str(target.id)
        if message.strip():
            cfg["message"] = message.strip()
        set_welcome(ctx.guild.id, cfg)
        await ctx.reply(
            f"✅ Đã bật chào mừng tại {target.mention}.\n"
            f"Biến dùng được: `{{user}}` `{{name}}` `{{server}}` `{{count}}` và `:emoji_server:`.\n"
            f"Thử bằng `.testwlc` hoặc chỉnh đẹp hơn trong Dashboard."
        )

    @commands.command(name="testwlc")
    async def cmd_testwlc(self, ctx: commands.Context):
        if not is_staff(ctx.author):
            return await ctx.reply("⛔ Chỉ Admin/Staff mới dùng được lệnh này.")
        cfg = get_welcome(ctx.guild.id)
        await ctx.send(content=ctx.author.mention, embed=build_welcome_embed(ctx.author, cfg))


async def setup(bot: commands.Bot):
    await bot.add_cog(MKExtras(bot))
    print("📦 [EXTENSION] Đã tải Module: cogs.mk_extras (Word / Note / Welcome / Avt / Info / DL)")

