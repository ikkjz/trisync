"""本地控制面板：节点列表、会话管理、状态与命令调用的 HTTP API。"""
from __future__ import annotations

import json
import platform
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import config, platform as backend, protocol

WEB_DIR = config.BASE_DIR / "web"
STATIC_FILES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/css/app.css": "css/app.css",
    "/js/app.js": "js/app.js",
}
CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "js": "application/javascript; charset=utf-8",
}
EDITABLE_KEYS = {
    "device_name", "psk", "auto_reconnect", "stream_quality", "edge_wander",
    "auto_display_switch", "allow_shell", "allow_file", "allow_screen",
    "allow_clipboard", "allow_input", "allow_power", "allow_display",
    "frame_interval_ms", "heartbeat_interval_s", "heartbeat_timeout_s", "command_timeout_s",
    "listen_port_tcp", "listen_port_udp", "control_http_port",
}


class WebApp:
    def __init__(self, cfg: dict, discovery, node):
        self.cfg = cfg
        self.discovery = discovery
        self.node = node
        self.httpd = ThreadingHTTPServer(("127.0.0.1", int(cfg["control_http_port"])), self._make_handler())

    def start(self) -> None:
        import threading
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    # ---- 路由 ----

    def _make_handler(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                app.handle_get(self)

            def do_POST(self):
                app.handle_post(self)

        return Handler

    def handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        path = urlparse(handler.path).path
        if path in STATIC_FILES:
            self._send_file(handler, STATIC_FILES[path])
            return
        routes = {
            "/api/health": self._health,
            "/api/config": self._get_config,
            "/api/peers": self._get_peers,
            "/api/sessions": self._get_sessions,
            "/api/capabilities": self._capabilities,
        }
        if path in routes:
            self._send_json(handler, routes[path]())
        else:
            self._send_json(handler, {"error": "not found"}, status=404)

    def handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        path = urlparse(handler.path).path
        body = self._read_body(handler)
        routes = {
            "/api/config": self._post_config,
            "/api/connect": self._post_connect,
            "/api/command": self._post_command,
            "/api/disconnect": self._post_disconnect,
        }
        if path not in routes:
            self._send_json(handler, {"error": "not found"}, status=404)
            return
        try:
            self._send_json(handler, routes[path](body))
        except Exception as exc:  # noqa: BLE001 - 控制面板本地使用，错误回传前端
            self._send_json(handler, {"error": str(exc)}, status=500)

    # ---- API 实现 ----

    @staticmethod
    def _health() -> dict:
        return {"ok": True, "app": "TriSync", "version": "1.0.0"}

    def _local_info(self) -> dict:
        cfg = self.cfg
        return {
            "peer_id": cfg["peer_id"],
            "device_name": cfg["device_name"],
            "os": platform.system(),
            "tcp_port": int(cfg["listen_port_tcp"]),
            "udp_port": int(cfg["listen_port_udp"]),
            "http_port": int(cfg["control_http_port"]),
            "psk_hash": protocol.psk_hash(cfg["psk"]),
            "capabilities": cfg["capabilities"],
            "native": backend.capabilities(),
        }

    @staticmethod
    def _capabilities() -> dict:
        return backend.capabilities()

    def _get_config(self) -> dict:
        return {"config": self.cfg, "local": self._local_info()}

    def _post_config(self, body: dict) -> dict:
        for key, value in body.items():
            if key in EDITABLE_KEYS:
                self.cfg[key] = value
        config.save_config(self.cfg)
        return {"ok": True, "config": self.cfg, "local": self._local_info()}

    def _get_peers(self) -> dict:
        return {"local": self._local_info(), "peers": self.discovery.snapshot()}

    def _get_sessions(self) -> dict:
        return {"sessions": self.node.list_sessions()}

    def _post_connect(self, body: dict) -> dict:
        host = body["host"].strip()
        port = int(body.get("port") or self.cfg["listen_port_tcp"])
        session_id = self.node.connect(host, port)
        return {"ok": True, "session_id": session_id, "sessions": self.node.list_sessions()}

    def _post_command(self, body: dict) -> dict:
        result = self.node.send_command(
            body["session_id"], body["command"], body.get("args", {}),
        )
        return {"ok": True, "result": result}

    def _post_disconnect(self, body: dict) -> dict:
        session_id = body["session_id"]
        with self.node._lock:  # noqa: SLF001
            session = self.node.sessions.pop(session_id, None)
        if session:
            try:
                session["socket"].close()
            except OSError:
                pass
        return {"ok": True, "sessions": self.node.list_sessions()}

    # ---- HTTP 工具 ----

    @staticmethod
    def _read_body(handler: BaseHTTPRequestHandler) -> dict:
        length = int(handler.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        return json.loads(handler.rfile.read(length).decode("utf-8"))

    @staticmethod
    def _send_json(handler: BaseHTTPRequestHandler, payload: dict, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)

    def _send_file(self, handler: BaseHTTPRequestHandler, name: str) -> None:
        path = (WEB_DIR / name).resolve()
        if not str(path).startswith(str(WEB_DIR.resolve())) or not path.exists():
            self._send_json(handler, {"error": "file not found"}, status=404)
            return
        data = path.read_bytes()
        ext = path.suffix.lstrip(".")
        handler.send_response(200)
        handler.send_header("Content-Type", CONTENT_TYPES.get(ext, "application/octet-stream"))
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
