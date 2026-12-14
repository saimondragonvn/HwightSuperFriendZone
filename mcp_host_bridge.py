# -*- coding: utf-8 -*-
"""
=============================================================================
HWIGHT HOST MCP BRIDGE (STDIO JSON-RPC 2.0 MCP SERVER)
- Kết nối trực tiếp IDE / Antigravity tới Host chạy Bot Discord (KataBump /
  Pterodactyl / Railway / Render / VPS) để:
  1. Kiểm tra trạng thái sống, phiên bản AI Engine, Cogs, hạn gia hạn 4 ngày.
  2. Tự động kiểm tra cú pháp Python, nén deploy_code_only.zip và đẩy thẳng
     lên host qua Bot Host API (/dash/api/host/upload-code) hoặc Pterodactyl
     Client API (upload + decompress + restart).
  3. Hot-reload 1 Cog cụ thể hoặc Restart bot từ xa.
  4. Kiểm tra / đánh dấu đã gia hạn Host 4 ngày (KataBump).
  5. Test trực tiếp AI Agent (Gemini + Fallback) ngay trên host.
- Zero-Leak: Đọc toàn bộ thông tin kết nối từ file `.env` cục bộ, không
  hardcode bất kỳ secret hay API key nào trong mã nguồn.
=============================================================================
"""

import os
import io
import sys
import json
import time
import base64
import zipfile
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
RENEWAL_FILE = BASE_DIR / "config" / "host_renewal.json"

CODE_DEPLOY_FILES = [
    "bot.py",
    "core_services.py",
    "main.py",
    "app.py",
    "requirements.txt",
    "cloudflare_gemini_proxy.js",
    "DEPLOY_GUIDE.md",
    "web/dashboard.html",
    "cogs/ai_chatbot.py",
    "cogs/anti_alt.py",
    "cogs/anti_raid_scam.py",
    "cogs/autoboost.py",
    "cogs/custom_rpc.py",
    "cogs/host_renewal.py",
    "cogs/mk_extras.py",
    "cogs/product_panel.py",
    "cogs/security_ticket_secret.py",
    "cogs/server_fund.py",
    "cogs/web_dashboard.py",
    "cogs/word_guard.py",
]


def _load_dotenv_file() -> Dict[str, str]:
    env_map: Dict[str, str] = {}
    env_path = BASE_DIR / ".env"
    if env_path.is_file():
        for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                env_map[k] = v
    return env_map


def _get_env(name: str, default: str = "") -> str:
    val = os.getenv(name, "").strip()
    if val:
        return val
    return _load_dotenv_file().get(name, default).strip()


def _host_dash_creds() -> Tuple[str, str]:
    url = (_get_env("HOST_DASHBOARD_URL") or _get_env("DASHBOARD_URL")).rstrip("/")
    key = _get_env("HOST_DASHBOARD_KEY") or _get_env("DASHBOARD_SECRET")
    if url and "key=" in url:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        if not key and qs.get("key"):
            key = qs["key"][0]
        url = f"{parsed.scheme}://{parsed.netloc}"
    if url.endswith("/dash"):
        url = url[:-5]
    return url, key


def _ptero_creds() -> Tuple[str, str, str]:
    panel = _get_env("PTERO_PANEL_URL").rstrip("/")
    api_key = _get_env("PTERO_API_KEY")
    server_id = _get_env("PTERO_SERVER_ID")
    return panel, api_key, server_id


def _http_json(
    method: str,
    url: str,
    headers: Optional[Dict[str, str]] = None,
    payload: Optional[Dict[str, Any]] = None,
    timeout: int = 30,
) -> Tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = {"Accept": "application/json", "User-Agent": "HwightHostMCP/1.4"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, {"raw": raw[:500]}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"error": raw[:400]}
    except Exception as e:
        return 0, {"error": str(e)}


def _dash_api(method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 35) -> Dict[str, Any]:
    base, key = _host_dash_creds()
    if not base or not key:
        return {
            "ok": False,
            "error": (
                "Chưa cấu hình HOST_DASHBOARD_URL và HOST_DASHBOARD_KEY trong file .env. "
                "Hãy gõ `.dashboard` trên Discord để lấy link, rồi điền 2 biến đó vào .env cục bộ."
            ),
        }
    headers = {"X-Dash": "1", "X-Dash-Key": key, "Authorization": f"Bearer {key}"}
    code, body = _http_json(method, f"{base}/dash/api{path}", headers=headers, payload=payload, timeout=timeout)
    if code == 0:
        return {"ok": False, "error": f"Không kết nối được host {base}: {body.get('error', body)}"}
    if isinstance(body, dict):
        body.setdefault("http_status", code)
        body.setdefault("ok", 200 <= code < 300)
        return body
    return {"ok": 200 <= code < 300, "http_status": code, "data": body}


def _build_code_zip_bytes(extra_files: Optional[List[str]] = None) -> Tuple[bytes, List[str]]:
    targets = list(CODE_DEPLOY_FILES)
    if extra_files:
        for f in extra_files:
            if f not in targets:
                targets.append(f)
    included: List[str] = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in targets:
            full = BASE_DIR / rel
            if not full.is_file():
                continue
            raw = full.read_bytes()
            if rel.endswith(".py"):
                compile(raw.decode("utf-8"), rel, "exec")
            zf.writestr(rel, raw)
            included.append(rel)
    return buf.getvalue(), included


def _ptero_api(method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 30) -> Dict[str, Any]:
    panel, api_key, server_id = _ptero_creds()
    if not panel or not api_key or not server_id:
        return {
            "ok": False,
            "error": "Chưa cấu hình PTERO_PANEL_URL, PTERO_API_KEY, PTERO_SERVER_ID trong .env.",
        }
    headers = {"Authorization": f"Bearer {api_key}"}
    url = f"{panel}/api/client/servers/{server_id}{path}"
    code, body = _http_json(method, url, headers=headers, payload=payload, timeout=timeout)
    if code == 0:
        return {"ok": False, "error": f"Lỗi kết nối Pterodactyl {panel}: {body.get('error', body)}"}
    return {"ok": 200 <= code < 300, "http_status": code, "data": body}


def _ptero_upload_multipart(upload_url: str, filename: str, file_bytes: bytes) -> Tuple[int, str]:
    boundary = f"----HwightMCP{int(time.time() * 1000)}"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
        f"Content-Type: application/zip\r\n\r\n"
    ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        upload_url,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
            "User-Agent": "HwightHostMCP/1.4",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")[:300]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300]
    except Exception as e:
        return 0, str(e)


def _local_renewal_status() -> Dict[str, Any]:
    sys.path.insert(0, str(BASE_DIR))
    from cogs.host_renewal import get_renewal_status
    return get_renewal_status()


def _local_mark_renewed(cycle_days: int = 4, due_date: str = "") -> Dict[str, Any]:
    sys.path.insert(0, str(BASE_DIR))
    from cogs.host_renewal import mark_host_renewed
    return mark_host_renewed(cycle_days=cycle_days, explicit_due_date=due_date)


TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": "host_status",
        "description": "Kiểm tra trạng thái bot đang chạy trên Host (phiên bản AI Engine, cogs đang nạp, DB, trạng thái Gemini/Fallback, hạn gia hạn 4 ngày).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "host_deploy_code",
        "description": "Tự động kiểm tra cú pháp toàn bộ code Python cục bộ, đóng gói ZIP sạch và đẩy trực tiếp lên Host qua Bot Host API (/dash/api/host/upload-code), tùy chọn hot-reload cogs hoặc restart bot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "auto_reload": {"type": "boolean", "default": True, "description": "Tự hot-reload các cog thay đổi"},
                "auto_restart": {"type": "boolean", "default": True, "description": "Khởi động lại bot sau khi giải nén để nạp bot.py/core_services.py mới"},
            },
        },
    },
    {
        "name": "host_reload_cog",
        "description": "Hot-reload 1 cog trên host (VD: cogs.ai_chatbot, cogs.word_guard, cogs.anti_raid_scam, cogs.mk_extras, cogs.host_renewal) không cần restart.",
        "inputSchema": {
            "type": "object",
            "properties": {"cog": {"type": "string"}},
            "required": ["cog"],
        },
    },
    {
        "name": "host_restart",
        "description": "Khởi động lại tiến trình bot trên host (main.py / KataBump tự bật lại sau ~5 giây).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "host_test_ai",
        "description": "Chạy lệnh test AI trực tiếp trên Host để xác nhận Google Gemini / Fallback hoạt động (không còn HTTP 403).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "host_renewal_status",
        "description": "Xem hạn gia hạn 4 ngày của Host KataBump (ưu tiên đọc từ Host trực tiếp, fallback file config/host_renewal.json cục bộ).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "host_mark_renewed",
        "description": "Đánh dấu vừa gia hạn Host xong (+4 ngày từ hiện tại) cả cục bộ lẫn trên Host.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cycle_days": {"type": "integer", "default": 4},
                "due_date": {"type": "string", "description": "Tùy chọn YYYY-MM-DD"},
            },
        },
    },
    {
        "name": "ptero_server_status",
        "description": "Xem trạng thái container Pterodactyl / KataBump (running/offline, CPU, RAM, Disk) qua PTERO_API_KEY.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "ptero_power_action",
        "description": "Điều khiển nguồn container trên Pterodactyl / KataBump (start | restart | stop | kill).",
        "inputSchema": {
            "type": "object",
            "properties": {"signal": {"type": "string", "enum": ["start", "restart", "stop", "kill"]}},
            "required": ["signal"],
        },
    },
    {
        "name": "ptero_deploy_zip",
        "description": "Đóng gói deploy_code_only.zip, upload lên KataBump/Pterodactyl qua Client API, giải nén và restart container (hoạt động cả khi bot đang offline).",
        "inputSchema": {
            "type": "object",
            "properties": {"restart": {"type": "boolean", "default": True}},
        },
    },
]


def execute_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if name == "host_status":
        return _dash_api("GET", "/host/status")

    if name == "host_deploy_code":
        try:
            zbytes, included = _build_code_zip_bytes()
        except Exception as e:
            return {"ok": False, "error": f"Lỗi kiểm tra cú pháp / đóng gói: {e}"}
        payload = {
            "zip_base64": base64.b64encode(zbytes).decode("ascii"),
            "auto_reload": bool(args.get("auto_reload", True)),
            "auto_restart": bool(args.get("auto_restart", True)),
        }
        res = _dash_api("POST", "/host/upload-code", payload=payload, timeout=60)
        res["packaged_count"] = len(included)
        return res

    if name == "host_reload_cog":
        return _dash_api("POST", "/host/reload-cog", payload={"cog": str(args.get("cog") or "")})

    if name == "host_restart":
        return _dash_api("POST", "/host/restart", payload={})

    if name == "host_test_ai":
        return _dash_api("POST", "/ai/test", payload={}, timeout=40)

    if name == "host_renewal_status":
        remote = _dash_api("GET", "/host/renewal")
        if remote.get("ok"):
            return remote
        return {"ok": True, "source": "local", "renewal": _local_renewal_status()}

    if name == "host_mark_renewed":
        days = int(args.get("cycle_days") or 4)
        due = str(args.get("due_date") or "").strip()
        local_st = _local_mark_renewed(cycle_days=days, due_date=due)
        remote = _dash_api("POST", "/host/renewal/mark-done", payload={"cycle_days": days, "due_date": due})
        return {"ok": True, "local": local_st, "remote": remote}

    if name == "ptero_server_status":
        return _ptero_api("GET", "/resources")

    if name == "ptero_power_action":
        sig = str(args.get("signal") or "restart").lower()
        if sig not in ("start", "restart", "stop", "kill"):
            return {"ok": False, "error": "signal phải là start/restart/stop/kill"}
        return _ptero_api("POST", "/power", payload={"signal": sig})

    if name == "ptero_deploy_zip":
        try:
            zbytes, included = _build_code_zip_bytes()
        except Exception as e:
            return {"ok": False, "error": f"Lỗi cú pháp/nén file: {e}"}
        up_info = _ptero_api("GET", "/files/upload")
        if not up_info.get("ok"):
            return up_info
        signed_url = ((up_info.get("data") or {}).get("attributes") or {}).get("url")
        if not signed_url:
            return {"ok": False, "error": "Không lấy được signed upload URL từ Pterodactyl"}
        sep = "&" if "?" in signed_url else "?"
        code, up_txt = _ptero_upload_multipart(f"{signed_url}{sep}directory=%2F", "deploy_code_only.zip", zbytes)
        if not (200 <= code < 300):
            return {"ok": False, "error": f"Upload thất bại (HTTP {code}): {up_txt}"}
        dec = _ptero_api("POST", "/files/decompress", payload={"root": "/", "file": "deploy_code_only.zip"}, timeout=60)
        if not dec.get("ok"):
            return {"ok": False, "step": "decompress", "detail": dec}
        restarted = False
        if bool(args.get("restart", True)):
            pw = _ptero_api("POST", "/power", payload={"signal": "restart"})
            restarted = bool(pw.get("ok"))
        return {"ok": True, "uploaded_files": included, "decompressed": True, "restarted": restarted}

    return {"ok": False, "error": f"Tool không tồn tại: {name}"}


def _read_rpc_message() -> Optional[Tuple[Dict[str, Any], bool]]:
    """Đọc 1 message JSON-RPC (hỗ trợ cả framing Content-Length lẫn JSON từng dòng)."""
    stdin = sys.stdin.buffer
    while True:
        first = stdin.readline()
        if not first:
            return None
        stripped = first.strip()
        if not stripped:
            continue
        if stripped.startswith(b"{"):
            return json.loads(stripped.decode("utf-8")), False
        # Header-framed (Content-Length: N)
        headers: Dict[str, str] = {}
        line = first.decode("ascii", "replace").strip()
        while line:
            if ":" in line:
                hk, hv = line.split(":", 1)
                headers[hk.strip().lower()] = hv.strip()
            nxt = stdin.readline()
            if not nxt:
                return None
            line = nxt.decode("ascii", "replace").strip()
        clen = int(headers.get("content-length") or 0)
        if clen <= 0:
            continue
        body = stdin.read(clen)
        return json.loads(body.decode("utf-8")), True


def _write_rpc_message(obj: Dict[str, Any], framed: bool) -> None:
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    out = sys.stdout.buffer
    if framed:
        out.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
    else:
        out.write(raw + b"\n")
    out.flush()


def main() -> None:
    while True:
        item = _read_rpc_message()
        if item is None:
            break
        req, framed = item
        req_id = req.get("id")
        method = str(req.get("method") or "")
        params = req.get("params") or {}

        if method == "initialize":
            _write_rpc_message({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "hwight-host-mcp", "version": "1.4.0"},
                },
            }, framed)
        elif method in ("notifications/initialized", "notifications/cancelled"):
            continue
        elif method == "ping":
            _write_rpc_message({"jsonrpc": "2.0", "id": req_id, "result": {}}, framed)
        elif method == "tools/list":
            _write_rpc_message({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SCHEMA}}, framed)
        elif method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            try:
                res = execute_tool(tname, targs)
                _write_rpc_message({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "isError": not bool(res.get("ok", True)),
                        "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                    },
                }, framed)
            except Exception as e:
                _write_rpc_message({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "isError": True,
                        "content": [{"type": "text", "text": f"Exception: {e}"}],
                    },
                }, framed)
        elif req_id is not None:
            _write_rpc_message({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }, framed)


if __name__ == "__main__":
    main()
