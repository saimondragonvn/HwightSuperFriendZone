# -*- coding: utf-8 -*-
"""
=============================================================================
STREAMFARMING CENTRAL HOST BRIDGE FOR KATABUMP / PTERODACTYL CO-HOSTING
- Chạy song song StreamFarming Control Plane (Node.js) chung 1 container với
  HwightSuperFriendZone (Python) để gia hạn duy nhất 1 Host KataBump.
- Tự động tải Node.js v22 LTS portable (Linux x64/arm64) vào .node_runtime/
  nếu container chỉ có Python, và dùng node:sqlite built-in (không cần gcc).
- Gộp chung 1 cổng công khai (SERVER_PORT) qua Reverse Proxy HTTP + WebSocket:
  + /sf/           -> StreamFarming Web Admin Dark Lowkey
  + /api/auth|vps|incidents|panel|discord -> StreamFarming REST API
  + /socket.io/    -> Socket.IO Hub (/agents & /admin) cả WS lẫn Polling
  + /install/*, /i/* -> 1-Click & Short VNC VPS Installer
=============================================================================
"""
import asyncio
import atexit
import os
import platform
import shutil
import ssl
import subprocess
import tarfile
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

import aiohttp
from aiohttp import web

BASE_DIR = Path(__file__).resolve().parent
SF_ROOT = BASE_DIR / "streamfarm"
SF_HOST_DIR = SF_ROOT / "central-host"
NODE_RUNTIME_DIR = BASE_DIR / ".node_runtime"
PORTABLE_NODE_VERSION = "v22.14.0"
INTERNAL_PORT = int(os.getenv("STREAMFARM_INTERNAL_PORT", "3080") or "3080")
UPSTREAM_HTTP = f"http://127.0.0.1:{INTERNAL_PORT}"
UPSTREAM_WS = f"ws://127.0.0.1:{INTERNAL_PORT}"

_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}

_active_proc: Optional[subprocess.Popen] = None
_stop_requested = False


def _parse_node_version(raw: str) -> Tuple[int, int]:
    s = (raw or "").strip().lstrip("v")
    parts = s.split(".")
    try:
        return int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
    except Exception:
        return 0, 0


def _probe_node_binary(node_path: str) -> Tuple[int, int]:
    try:
        out = subprocess.check_output(
            [node_path, "-v"], stderr=subprocess.STDOUT, timeout=8, text=True
        )
        return _parse_node_version(out)
    except Exception:
        return 0, 0


def _resolve_npm_for_node(node_path: str) -> str:
    node_dir = Path(node_path).resolve().parent
    if os.name == "nt":
        for name in ("npm.cmd", "npm.exe", "npm"):
            cand = node_dir / name
            if cand.exists():
                return str(cand)
        return shutil.which("npm.cmd") or shutil.which("npm") or "npm"
    cand = node_dir / "npm"
    if cand.exists():
        return str(cand)
    return shutil.which("npm") or "npm"


def ensure_node_runtime() -> Tuple[str, str]:
    """Đảm bảo có Node.js >= 22.5 (hỗ trợ sẵn node:sqlite không cần biên dịch C++)."""
    # 1. Kiểm tra node hệ thống
    sys_node = shutil.which("node")
    if sys_node:
        maj, minor = _probe_node_binary(sys_node)
        if maj > 22 or (maj == 22 and minor >= 5):
            return sys_node, _resolve_npm_for_node(sys_node)

    # 2. Kiểm tra bản portable đã cache trong .node_runtime/
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        arch = "x64"
    elif machine in ("aarch64", "arm64"):
        arch = "arm64"
    else:
        arch = "x64"

    folder_name = f"node-{PORTABLE_NODE_VERSION}-linux-{arch}"
    cached_node = NODE_RUNTIME_DIR / folder_name / "bin" / "node"
    if cached_node.is_file():
        return str(cached_node), str(cached_node.parent / "npm")

    if os.name == "nt":
        if sys_node:
            return sys_node, _resolve_npm_for_node(sys_node)
        raise RuntimeError("Không tìm thấy Node.js trên Windows.")

    # 3. Tự động tải Node.js v22 LTS Linux binary portable (chỉ tải 1 lần duy nhất)
    NODE_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    tar_url = f"https://nodejs.org/dist/{PORTABLE_NODE_VERSION}/{folder_name}.tar.gz"
    tar_path = NODE_RUNTIME_DIR / f"{folder_name}.tar.gz"
    print(f"⬇️ [StreamFarm] Container chưa có Node 22 -> Đang tải Node {PORTABLE_NODE_VERSION} ({arch})...")

    req = urllib.request.Request(tar_url, headers={"User-Agent": "StreamFarmBridge/1.0"})
    with urllib.request.urlopen(req, timeout=90) as resp, open(tar_path, "wb") as f:
        shutil.copyfileobj(resp, f)

    print("📦 [StreamFarm] Đang giải nén Node.js 22 portable...")
    with tarfile.open(tar_path, "r:gz") as tf:
        tf.extractall(path=NODE_RUNTIME_DIR)
    try:
        tar_path.unlink()
    except Exception:
        pass

    if not cached_node.is_file():
        raise RuntimeError(f"Giải nén Node.js xong nhưng không thấy binary tại {cached_node}")

    os.chmod(cached_node, 0o755)
    npm_bin = cached_node.parent / "npm"
    if npm_bin.exists():
        os.chmod(npm_bin, 0o755)
    print(f"✅ [StreamFarm] Đã sẵn sàng Node.js portable: {cached_node}")
    return str(cached_node), str(npm_bin)


def ensure_node_dependencies(node_bin: str, npm_bin: str) -> None:
    """Cài gói Pure-JS cho central-host (--omit=optional bỏ qua better-sqlite3, dùng node:sqlite)."""
    marker = SF_HOST_DIR / "node_modules" / "discord.js" / "package.json"
    ssh_marker = SF_HOST_DIR / "node_modules" / "ssh2" / "package.json"
    if marker.is_file() and ssh_marker.is_file():
        return

    print("📦 [StreamFarm] Đang cài đặt dependencies cho Central Host (Pure-JS, không cần C++)...")
    env = os.environ.copy()
    node_dir = str(Path(node_bin).resolve().parent)
    env["PATH"] = f"{node_dir}{os.pathsep}{env.get('PATH', '')}"
    env["NODE_OPTIONS"] = "--max-old-space-size=384"

    cmd = [
        npm_bin,
        "install",
        "--omit=dev",
        "--omit=optional",
        "--no-audit",
        "--no-fund",
    ]
    res = subprocess.run(cmd, cwd=str(SF_HOST_DIR), env=env, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"npm install thất bại với exit code {res.returncode}")
    print("✅ [StreamFarm] Đã cài xong dependencies cho Central Host!")


def _terminate_child() -> None:
    global _active_proc, _stop_requested
    _stop_requested = True
    proc = _active_proc
    if proc is not None:
        is_running = (
            (proc.returncode is None)
            if hasattr(proc, "returncode")
            else (proc.poll() is None if hasattr(proc, "poll") else False)
        )
        if is_running:
            try:
                proc.terminate()
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
    _active_proc = None


atexit.register(_terminate_child)


async def _resolve_katabump_public_url(bot) -> str:
    explicit = (os.getenv("STREAMFARM_PUBLIC_URL") or "").strip().rstrip("/")
    if explicit:
        return explicit
    try:
        from cogs.web_dashboard import get_base_url

        base = await get_base_url(bot)
        if base:
            return base.rstrip("/")
    except Exception:
        pass
    port = os.getenv("SERVER_PORT") or os.getenv("PORT") or "8080"
    return f"http://127.0.0.1:{port}"


async def _stream_pipe(stream, prefix: str) -> None:
    while True:
        line = await stream.readline()
        if not line:
            break
        text = line.decode("utf-8", errors="replace").rstrip()
        if text:
            print(f"{prefix} {text}", flush=True)


def _prepare_combined_ca_bundle() -> Optional[str]:
    """Gộp Mozilla CA bundle từ certifi + system CA (giống Python discord.py) cho Node.js portable."""
    candidates = []
    try:
        import certifi  # type: ignore

        c_path = certifi.where()
        if c_path and os.path.isfile(c_path):
            candidates.append(c_path)
    except Exception:
        pass

    try:
        vp = ssl.get_default_verify_paths()
        for p in (vp.cafile, vp.openssl_cafile):
            if p and os.path.isfile(p) and p not in candidates:
                candidates.append(p)
    except Exception:
        pass

    for sys_ca in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
        if os.path.isfile(sys_ca) and sys_ca not in candidates:
            candidates.append(sys_ca)

    if not candidates:
        return None

    NODE_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    out_pem = NODE_RUNTIME_DIR / "combined_ca.pem"
    chunks = []
    for p in candidates:
        try:
            chunks.append(Path(p).read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            pass
    if not chunks:
        return None
    out_pem.write_text("\n".join(chunks) + "\n", encoding="utf-8")
    return str(out_pem)


async def _supervise_central_host(bot) -> None:
    global _active_proc
    if not (SF_HOST_DIR / "src" / "index.js").is_file():
        print(f"⚠️ [StreamFarm] Chưa thấy source tại {SF_HOST_DIR / 'src' / 'index.js'}")
        return

    try:
        node_bin, npm_bin = await asyncio.to_thread(ensure_node_runtime)
        await asyncio.to_thread(ensure_node_dependencies, node_bin, npm_bin)
        ca_pem = await asyncio.to_thread(_prepare_combined_ca_bundle)
    except Exception as e:
        print(f"❌ [StreamFarm] Không thể chuẩn bị môi trường Node.js: {e}")
        return

    while not _stop_requested:
        public_url = await _resolve_katabump_public_url(bot)
        env = os.environ.copy()
        node_dir = str(Path(node_bin).resolve().parent)
        env["PATH"] = f"{node_dir}{os.pathsep}{env.get('PATH', '')}"
        env.pop("SSL_CERT_FILE", None)
        env.pop("SSL_CERT_DIR", None)
        if ca_pem:
            env["NODE_EXTRA_CA_CERTS"] = ca_pem
        env["HOST"] = "127.0.0.1"
        env["PORT"] = str(INTERNAL_PORT)
        env["PUBLIC_HUB_URL"] = public_url
        env["DASHBOARD_PATH"] = "/sf/"

        # Cho phép cấu hình Token từ biến môi trường gốc của KataBump hoặc file streamfarm/central-host/.env
        if os.getenv("STREAMFARM_BOT_TOKEN"):
            env["DISCORD_BOT_TOKEN"] = os.getenv("STREAMFARM_BOT_TOKEN", "").strip()
        if os.getenv("STREAMFARM_ADMIN_KEY"):
            env["ADMIN_KEY"] = os.getenv("STREAMFARM_ADMIN_KEY", "").strip()
        if os.getenv("STREAMFARM_GUILD_ID"):
            env["DISCORD_GUILD_ID"] = os.getenv("STREAMFARM_GUILD_ID", "").strip()
        if os.getenv("STREAMFARM_OWNER_ID"):
            env["OWNER_DISCORD_ID"] = os.getenv("STREAMFARM_OWNER_ID", "").strip()

        print(f"🚀 [StreamFarm] Khởi chạy Central Host nội bộ tại 127.0.0.1:{INTERNAL_PORT} (Public: {public_url}/sf/)")
        try:
            proc = await asyncio.create_subprocess_exec(
                node_bin,
                "--max-old-space-size=96",
                "--use-bundled-ca",
                "--no-warnings=ExperimentalWarning",
                "src/index.js",
                cwd=str(SF_HOST_DIR),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _active_proc = proc  # type: ignore[assignment]
            t_out = asyncio.create_task(_stream_pipe(proc.stdout, "[StreamFarm]"))
            t_err = asyncio.create_task(_stream_pipe(proc.stderr, "[StreamFarm ERR]"))
            rc = await proc.wait()
            await asyncio.gather(t_out, t_err, return_exceptions=True)
            _active_proc = None
            if _stop_requested:
                break
            print(f"⚠️ [StreamFarm] Central Host dừng (exit={rc}). Tự hồi sinh sau 6 giây...")
        except asyncio.CancelledError:
            _terminate_child()
            break
        except Exception as e:
            print(f"❌ [StreamFarm] Lỗi chạy Central Host: {e}. Thử lại sau 8 giây...")
        await asyncio.sleep(6)


def _filter_headers(headers) -> dict:
    out = {}
    for k, v in headers.items():
        if k.lower() in _HOP_BY_HOP_HEADERS:
            continue
        out[k] = v
    return out


async def _proxy_websocket(request: web.Request, target_path: str) -> web.StreamResponse:
    qs = f"?{request.query_string}" if request.query_string else ""
    target_url = f"{UPSTREAM_WS}{target_path}{qs}"

    ws_server = web.WebSocketResponse(autoping=True, max_msg_size=10 * 1024 * 1024)
    await ws_server.prepare(request)

    fwd_headers = {}
    if "Cookie" in request.headers:
        fwd_headers["Cookie"] = request.headers["Cookie"]
    if "Authorization" in request.headers:
        fwd_headers["Authorization"] = request.headers["Authorization"]
    if "User-Agent" in request.headers:
        fwd_headers["User-Agent"] = request.headers["User-Agent"]

    client_session: aiohttp.ClientSession = request.app["sf_proxy_session"]
    try:
        async with client_session.ws_connect(
            target_url, headers=fwd_headers, autoping=True, max_msg_size=10 * 1024 * 1024
        ) as ws_client:
            async def client_to_upstream():
                async for msg in ws_server:
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        await ws_client.send_str(msg.data)
                    elif msg.type == aiohttp.WSMsgType.BINARY:
                        await ws_client.send_bytes(msg.data)
                    elif msg.type == aiohttp.WSMsgType.ERROR:
                        break

            async def upstream_to_client():
                async for msg in ws_client:
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        await ws_server.send_str(msg.data)
                    elif msg.type == aiohttp.WSMsgType.BINARY:
                        await ws_server.send_bytes(msg.data)
                    elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break

            t1 = asyncio.create_task(client_to_upstream())
            t2 = asyncio.create_task(upstream_to_client())
            done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
    except Exception:
        pass
    finally:
        if not ws_server.closed:
            await ws_server.close()

    return ws_server


async def _proxy_http(request: web.Request, target_path: str) -> web.StreamResponse:
    upgrade_hdr = request.headers.get("Upgrade", "").lower()
    if upgrade_hdr == "websocket":
        return await _proxy_websocket(request, target_path)

    qs = f"?{request.query_string}" if request.query_string else ""
    target_url = f"{UPSTREAM_HTTP}{target_path}{qs}"
    headers = _filter_headers(request.headers)
    headers["X-Forwarded-For"] = request.remote or "127.0.0.1"
    headers["X-Forwarded-Host"] = request.host

    body = await request.read()
    client_session: aiohttp.ClientSession = request.app["sf_proxy_session"]

    proxy_timeout = 560 if target_path.endswith("/ssh-provision") else 195
    try:
        async with client_session.request(
            request.method,
            target_url,
            headers=headers,
            data=body if body else None,
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=proxy_timeout),
        ) as upstream_resp:
            raw = await upstream_resp.read()
            resp = web.Response(status=upstream_resp.status, body=raw)
            for k, v in upstream_resp.headers.items():
                if k.lower() in _HOP_BY_HOP_HEADERS or k.lower() == "set-cookie":
                    continue
                resp.headers[k] = v
            for cookie_val in upstream_resp.headers.getall("Set-Cookie", []):
                resp.headers.add("Set-Cookie", cookie_val)
            return resp
    except asyncio.TimeoutError:
        return web.json_response(
            {
                "ok": False,
                "timeout": True,
                "error": (
                    f"Cổng proxy tạm quá thời gian chờ ({proxy_timeout}s), nhưng tiến trình cài đặt ngầm "
                    "vẫn có thể đang chạy tiếp trên VPS — hãy tiếp tục theo dõi log live bên dưới."
                ),
            },
            status=504,
        )
    except aiohttp.ClientError:
        return web.json_response(
            {
                "ok": False,
                "error": "StreamFarming Central Host đang khởi động (vui lòng đợi 5–10 giây rồi tải lại).",
            },
            status=503,
        )


def register_streamfarm_bridge(app: web.Application, bot) -> None:
    """Đăng ký Reverse Proxy HTTP+WS vào aiohttp App của HwightSuperFriendZone & bật supervisor Node."""
    async def on_startup(the_app: web.Application):
        the_app["sf_proxy_session"] = aiohttp.ClientSession(auto_decompress=False)
        the_app["sf_supervisor_task"] = asyncio.create_task(_supervise_central_host(bot))

    async def on_cleanup(the_app: web.Application):
        _terminate_child()
        task = the_app.get("sf_supervisor_task")
        if task:
            task.cancel()
            try:
                await task
            except Exception:
                pass
        sess = the_app.get("sf_proxy_session")
        if sess and not sess.closed:
            await sess.close()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    # 1. Trang Web Admin StreamFarming tại /sf/
    async def h_sf_redirect(_request: web.Request):
        raise web.HTTPFound("/sf/")

    async def h_sf_static(request: web.Request):
        tail = request.match_info.get("tail", "")
        return await _proxy_http(request, f"/{tail}")

    app.router.add_get("/sf", h_sf_redirect)
    app.router.add_route("*", "/sf/{tail:.*}", h_sf_static)

    # 2. Pass-through toàn bộ API / Socket.IO / 1-Click Installer (không đụng /dash/ hay /webhook/sepay)
    async def h_passthrough(request: web.Request):
        return await _proxy_http(request, request.path)

    for pattern in (
        "/socket.io/",
        "/socket.io/{tail:.*}",
        "/install/{tail:.*}",
        "/i/{code}",
        "/portal",
        "/portal.js",
        "/styles.css",
        "/api/portal/{tail:.*}",
        "/api/auth/{tail:.*}",
        "/api/vps",
        "/api/vps/{tail:.*}",
        "/api/incidents",
        "/api/panel",
        "/api/panel/{tail:.*}",
        "/api/discord/{tail:.*}",
    ):
        app.router.add_route("*", pattern, h_passthrough)
