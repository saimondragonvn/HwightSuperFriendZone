# -*- coding: utf-8 -*-
"""
Multi-server & 2-branch controlled sync resolver.
Allows 1 shared bot instance to serve independent servers OR link 2+ branches
with fine-grained sync flags (catalog, VIP spending, warranties, renewals, vouchers, legit).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional

VALID_SYNC_DOMAINS = {
    "catalog": "sync_catalog",
    "vip_spending": "sync_vip_spending",
    "warranties": "sync_warranties",
    "renewals": "sync_renewals",
    "vouchers": "sync_vouchers",
    "legit_counter": "sync_legit_counter",
}


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=20.0)
    conn.row_factory = sqlite3.Row
    return conn


def get_branch_info(db_path: str, guild_id: int) -> Dict[str, Any]:
    """Return branch link + group sync settings for a guild."""
    default = {
        "guild_id": int(guild_id),
        "group_id": "",
        "group_name": "",
        "branch_slug": f"server-{guild_id}",
        "branch_name": "",
        "discord_invite_url": "",
        "order_channel_url": "",
        "support_channel_id": 0,
        "warranty_log_channel_id": 0,
        "renewal_channel_id": 0,
        "sync_catalog": 1,
        "sync_vip_spending": 1,
        "sync_warranties": 1,
        "sync_renewals": 1,
        "sync_vouchers": 1,
        "sync_legit_counter": 0,
    }
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                """
                SELECT bl.*, bg.name AS group_name,
                       bg.sync_catalog, bg.sync_vip_spending, bg.sync_warranties,
                       bg.sync_renewals, bg.sync_vouchers, bg.sync_legit_counter
                FROM branch_links bl
                LEFT JOIN branch_groups bg ON bl.group_id = bg.group_id
                WHERE bl.guild_id = ?
                """,
                (int(guild_id),),
            ).fetchone()
            if not row:
                return default
            out = dict(default)
            for k in out:
                if k in row.keys() and row[k] is not None:
                    out[k] = row[k]
            return out
    except Exception:
        return default


def resolve_scope_key(db_path: str, guild_id: int, domain: str) -> str:
    """
    Resolve storage scope key for a guild and domain:
    - Linked group with domain sync enabled -> 'group:<group_id>'
    - Independent guild or domain sync disabled -> 'guild:<guild_id>'
    """
    info = get_branch_info(db_path, guild_id)
    gid_group = str(info.get("group_id") or "").strip()
    sync_col = VALID_SYNC_DOMAINS.get(domain)
    if gid_group and sync_col and int(info.get(sync_col) or 0) == 1:
        return f"group:{gid_group}"
    return f"guild:{int(guild_id)}"


def get_linked_guild_ids(db_path: str, guild_id: int, domain: str) -> List[int]:
    """Return all guild IDs sharing data for `domain`, or just [guild_id]."""
    info = get_branch_info(db_path, guild_id)
    gid_group = str(info.get("group_id") or "").strip()
    sync_col = VALID_SYNC_DOMAINS.get(domain)
    if not (gid_group and sync_col and int(info.get(sync_col) or 0) == 1):
        return [int(guild_id)]
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                "SELECT guild_id FROM branch_links WHERE group_id = ?",
                (gid_group,),
            ).fetchall()
            ids = [int(r["guild_id"]) for r in rows]
            return ids if int(guild_id) in ids else ids + [int(guild_id)]
    except Exception:
        return [int(guild_id)]


def upsert_branch_group(
    db_path: str,
    group_id: str,
    name: str,
    sync_flags: Optional[Dict[str, bool]] = None,
) -> Dict[str, Any]:
    gid_clean = re.sub(r"[^a-z0-9_-]+", "-", str(group_id or "").strip().lower()).strip("-")
    if not gid_clean:
        raise ValueError("group_id không hợp lệ.")
    flags = {
        "sync_catalog": 1,
        "sync_vip_spending": 1,
        "sync_warranties": 1,
        "sync_renewals": 1,
        "sync_vouchers": 1,
        "sync_legit_counter": 0,
    }
    if isinstance(sync_flags, dict):
        for k in list(flags.keys()):
            if k in sync_flags:
                flags[k] = 1 if sync_flags[k] else 0
            short_k = k.replace("sync_", "")
            if short_k in sync_flags:
                flags[k] = 1 if sync_flags[short_k] else 0

    now = int(time.time())
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO branch_groups (
                group_id, name, sync_catalog, sync_vip_spending, sync_warranties,
                sync_renewals, sync_vouchers, sync_legit_counter, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_id) DO UPDATE SET
                name = excluded.name,
                sync_catalog = excluded.sync_catalog,
                sync_vip_spending = excluded.sync_vip_spending,
                sync_warranties = excluded.sync_warranties,
                sync_renewals = excluded.sync_renewals,
                sync_vouchers = excluded.sync_vouchers,
                sync_legit_counter = excluded.sync_legit_counter
            """,
            (
                gid_clean,
                str(name or gid_clean).strip()[:100],
                flags["sync_catalog"],
                flags["sync_vip_spending"],
                flags["sync_warranties"],
                flags["sync_renewals"],
                flags["sync_vouchers"],
                flags["sync_legit_counter"],
                now,
            ),
        )
        conn.commit()
    return {"group_id": gid_clean, "name": str(name or gid_clean).strip()[:100], **flags}


def link_guild_to_branch(
    db_path: str,
    guild_id: int,
    group_id: str,
    branch_slug: str,
    branch_name: str,
    discord_invite_url: str = "",
    order_channel_url: str = "",
) -> Dict[str, Any]:
    slug_clean = re.sub(r"[^a-z0-9_-]+", "-", str(branch_slug or "").strip().lower()).strip("-")
    if not slug_clean:
        slug_clean = f"cs-{guild_id}"
    gid_group = re.sub(r"[^a-z0-9_-]+", "-", str(group_id or "").strip().lower()).strip("-")
    now = int(time.time())
    with _connect(db_path) as conn:
        if gid_group:
            exists = conn.execute("SELECT 1 FROM branch_groups WHERE group_id = ?", (gid_group,)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO branch_groups (group_id, name, created_at) VALUES (?, ?, ?)",
                    (gid_group, gid_group.upper(), now),
                )
        conn.execute(
            """
            INSERT INTO branch_links (
                guild_id, group_id, branch_slug, branch_name,
                discord_invite_url, order_channel_url, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                group_id = excluded.group_id,
                branch_slug = excluded.branch_slug,
                branch_name = excluded.branch_name,
                discord_invite_url = CASE WHEN excluded.discord_invite_url != '' THEN excluded.discord_invite_url ELSE branch_links.discord_invite_url END,
                order_channel_url = CASE WHEN excluded.order_channel_url != '' THEN excluded.order_channel_url ELSE branch_links.order_channel_url END,
                updated_at = excluded.updated_at
            """,
            (
                int(guild_id),
                gid_group,
                slug_clean,
                str(branch_name or slug_clean).strip()[:100],
                str(discord_invite_url or "").strip()[:300],
                str(order_channel_url or "").strip()[:300],
                now,
            ),
        )
        conn.commit()
    return get_branch_info(db_path, guild_id)


def unlink_guild(db_path: str, guild_id: int) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE branch_links SET group_id = '', updated_at = ? WHERE guild_id = ?",
            (int(time.time()), int(guild_id)),
        )
        conn.commit()


def update_branch_settings(db_path: str, guild_id: int, **kwargs: Any) -> Dict[str, Any]:
    """Update per-guild branch URLs or log/fallback channels safely."""
    allowed = {
        "branch_slug",
        "branch_name",
        "discord_invite_url",
        "order_channel_url",
        "support_channel_id",
        "warranty_log_channel_id",
        "renewal_channel_id",
    }
    updates = {k: v for k, v in kwargs.items() if k in allowed and v is not None}
    now = int(time.time())
    with _connect(db_path) as conn:
        exists = conn.execute("SELECT 1 FROM branch_links WHERE guild_id = ?", (int(guild_id),)).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO branch_links (guild_id, group_id, branch_slug, branch_name, updated_at) VALUES (?, '', ?, ?, ?)",
                (int(guild_id), f"server-{guild_id}", f"Server {guild_id}", now),
            )
        if updates:
            set_sql = ", ".join(f"{k} = ?" for k in updates.keys()) + ", updated_at = ?"
            conn.execute(
                f"UPDATE branch_links SET {set_sql} WHERE guild_id = ?",
                (*updates.values(), now, int(guild_id)),
            )
        conn.commit()
    return get_branch_info(db_path, guild_id)


def list_public_branches(db_path: str, bot: Any = None) -> List[Dict[str, Any]]:
    """List public-safe branch profiles for the Web Menu switcher."""
    branches: List[Dict[str, Any]] = []
    seen_gids: set[int] = set()
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                """
                SELECT bl.guild_id, bl.group_id, bl.branch_slug, bl.branch_name,
                       bl.discord_invite_url, bl.order_channel_url,
                       bg.sync_catalog
                FROM branch_links bl
                LEFT JOIN branch_groups bg ON bl.group_id = bg.group_id
                ORDER BY bl.updated_at DESC
                """
            ).fetchall()
            for r in rows:
                gid = int(r["guild_id"])
                seen_gids.add(gid)
                scope = f"group:{r['group_id']}" if (r["group_id"] and int(r["sync_catalog"] or 0) == 1) else f"guild:{gid}"
                branches.append({
                    "guild_id": str(gid),
                    "slug": r["branch_slug"] or f"server-{gid}",
                    "name": r["branch_name"] or f"Cơ sở {gid}",
                    "group_id": r["group_id"] or "",
                    "scope_key": scope,
                    "discord_invite_url": r["discord_invite_url"] or "",
                    "order_channel_url": r["order_channel_url"] or "",
                })
    except Exception:
        pass

    # Include live bot guilds that aren't explicitly registered in branch_links yet
    if bot is not None:
        for g in getattr(bot, "guilds", []) or []:
            if int(g.id) in seen_gids:
                continue
            branches.append({
                "guild_id": str(g.id),
                "slug": f"server-{g.id}",
                "name": g.name,
                "group_id": "",
                "scope_key": f"guild:{g.id}",
                "discord_invite_url": "",
                "order_channel_url": "",
            })
    return branches


def get_products_for_scope(db_path: str, scope_key: str, active_only: bool = True) -> List[Dict[str, Any]]:
    """
    Fetch products for a given scope_key; gracefully falls back to 'global' catalog
    when a newly joined guild/group hasn't customized its own catalog yet.
    """
    where_active = "AND is_active = 1" if active_only else ""
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM products WHERE scope_key = ? {where_active} ORDER BY sort_order ASC, id ASC",
            (scope_key,),
        ).fetchall()
        if not rows and scope_key != "global":
            rows = conn.execute(
                f"SELECT * FROM products WHERE scope_key = 'global' {where_active} ORDER BY sort_order ASC, id ASC"
            ).fetchall()
        return [dict(r) for r in rows]


def sync_products_to_json_backup(db_path: str, scope_key: str, base_dir: str) -> None:
    """Keep legacy data/store_products.json synced for backward compatibility."""
    items = get_products_for_scope(db_path, scope_key, active_only=True)
    legacy = [
        {
            "id": p["slug"],
            "name": p["name"],
            "category": p["category"],
            "price": int(p["price"] or 0),
            "price_display": p["price_display"] or "",
            "stock": p["stock_status"] or "Còn hàng",
            "badge": p["badge"] or "",
            "description": p["description"] or "",
            "warranty": p["warranty_display"] or "",
            "warranty_days": int(p["warranty_days"] or 0),
            "renewal_cycle_days": int(p["renewal_cycle_days"] or 0),
            "image_url": p["image_url"] or "",
        }
        for p in items
    ]
    out_path = os.path.join(base_dir, "data", "store_products.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(legacy, f, ensure_ascii=False, indent=2)
    os.replace(tmp, out_path)
