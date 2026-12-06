"""Peer Node：TLS 会话监听、PSK 握手校验、指令分发与本机状态采集。"""
from __future__ import annotations

import base64
import json
import logging
import os
import platform
import re
import select
import socket
import ssl
import subprocess
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config, logger, platform as backend, protocol, transfer

COMMAND_GATE = {
    "file.push": "allow_file",
    "file.pull": "allow_file",
    "file.list": "allow_file",
    "file.stat": "allow_file",
    "file.chunk": "allow_file",
    "file.pull_chunk": "allow_file",
    "screen.capture": "allow_screen",
    "screen.start": "allow_screen",
    "screen.stop": "allow_screen",
    "clipboard.sync": "allow_clipboard",
    "clipboard.get": "allow_clipboard",
    "input.mouse": "allow_input",
    "input.keyboard": "allow_input",
    "display.list": "allow_display",
    "display.switch": "allow_display",
    "system.power": "allow_power",
}


class PeerNode:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.psk = cfg["psk"]
        self.tcp_port = int(cfg["listen_port_tcp"])
        self.sessions: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._server: socket.socket | None = None
        self._ctx: ssl.SSLContext | None = None
        self.log: logging.Logger = logger.setup_logging()
        self._executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="trisync-dispatch")
        transfer.ensure_dirs()

    # ---- 生命周期 ----

    def start(self) -> None:
        cert, key = self._ensure_cert()
        self._ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("", self.tcp_port))
        self._server.listen(16)
        threading.Thread(target=self._accept_loop, daemon=True).start()
        threading.Thread(target=self._maintenance_loop, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            for session in self.sessions.values():
                try:
                    session["socket"].close()
                except OSError:
                    pass
            self.sessions.clear()
        if self._server:
            self._server.close()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _ensure_cert(self) -> tuple[Path, Path]:
        cert = config.DATA_DIR / "cert.pem"
        key = config.DATA_DIR / "key.pem"
        if not (cert.exists() and key.exists()):
            subprocess.run(
                [
                    "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "3650",
                    "-subj", "/CN=trisync-peer",
                ],
                check=True, capture_output=True,
            )
        return cert, key

    # ---- 会话注册 / 关闭 / 加锁发送 ----

    def _register_session(
        self, session_id: str, sock: socket.socket, addr: str, info: dict, role: str,
        read_buf: bytearray,
    ) -> None:
        with self._lock:
            self.sessions[session_id] = {
                "socket": sock, "read_buf": read_buf, "addr": addr, "info": info, "role": role,
                "connected_at": time.time(), "last_seen": time.time(), "last_hb_sent": time.time(),
                "streaming": False, "responses": {}, "events": {},
                "send_lock": threading.Lock(), "dispatch_lock": threading.Lock(),
            }

    @staticmethod
    def _send_locked(session: dict, msg: dict) -> None:
        with session["send_lock"]:
            PeerNode._send(session["socket"], msg)

    def _close_session(self, session_id: str) -> None:
        with self._lock:
            session = self.sessions.pop(session_id, None)
        if session:
            try:
                session["socket"].close()
            except OSError:
                pass
            self.log.info("session closed %s", session_id)

    # ---- 入站会话 ----

    def _accept_loop(self) -> None:
        assert self._server is not None
        self._server.settimeout(1.0)
        while not self._stop.is_set():
            try:
                raw, addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(raw, addr), daemon=True).start()

    def _handle(self, raw: socket.socket, addr: tuple[str, int]) -> None:
        assert self._ctx is not None
        sock = self._ctx.wrap_socket(raw, server_side=True)
        sock.settimeout(None)  # 阻塞模式，超时统一由 select 控制
        session_id = str(uuid.uuid4())
        read_buf: bytearray = bytearray()
        try:
            hello, timed_out = self._read_line(sock, read_buf, timeout=10.0)
            if timed_out or not hello or not protocol.verify(hello, self.psk) or hello.get("type") != "hello":
                sock.close()
                return
            info = hello["payload"]
            self._register_session(session_id, sock, f"{addr[0]}:{addr[1]}", info, "inbound", read_buf)
            self.log.info("session open %s %s", session_id, f"{addr[0]}:{addr[1]}")
            ack = protocol.make_message(
                "hello-ack",
                {
                    "peer_id": self.cfg["peer_id"],
                    "device_name": self.cfg["device_name"],
                    "os": platform.system(),
                    "capabilities": self.cfg["capabilities"],
                    "status": self.system_status(),
                },
                self.psk,
            )
            self._send(sock, ack)
            threading.Thread(target=self._reader_loop, args=(session_id,), daemon=True).start()
        except Exception:
            traceback.print_exc()
            try:
                sock.close()
            except OSError:
                pass
            with self._lock:
                self.sessions.pop(session_id, None)

    def _reader_loop(self, session_id: str) -> None:
        """每个会话唯一的读线程：拥有套接字读取权，分发消息并维护 last_seen。"""
        with self._lock:
            session = self.sessions.get(session_id)
        if not session:
            return
        sock = session["socket"]
        buf = session["read_buf"]
        while not self._stop.is_set():
            msg, timed_out = self._read_line(sock, buf)
            if timed_out:
                continue
            if msg is None:
                self.log.info("reader break EOF/error %s", session_id)
                break
            if not protocol.verify(msg, self.psk):
                self.log.warning("bad signature, closing session %s", session_id)
                break
            with self._lock:
                current = self.sessions.get(session_id)
                if current:
                    current["last_seen"] = time.time()
            if not current:
                break
            mtype = msg.get("type")
            if mtype == "command":
                # 分发移出 reader 线程：慢命令不阻塞心跳处理；同一会话内串行保序。
                try:
                    self._executor.submit(self._dispatch_and_reply, session_id, msg)
                except RuntimeError:
                    break  # 执行器已关闭
            elif mtype == "command-result":
                payload = msg.get("payload", {})
                rid = payload.get("request_id")
                with self._lock:
                    current = self.sessions.get(session_id)
                    if current and rid is not None:
                        current["responses"][rid] = payload.get("result")
                        event = current["events"].get(rid)
                        if event:
                            event.set()
            elif mtype == "heartbeat":
                try:
                    self._send_locked(current, protocol.make_message("heartbeat-ack", {}, self.psk))
                except OSError:
                    break
            # heartbeat-ack / frame：last_seen 已更新，预留扩展无需额外处理
        self._close_session(session_id)

    def _dispatch_and_reply(self, session_id: str, msg: dict) -> None:
        with self._lock:
            session = self.sessions.get(session_id)
        if not session:
            return
        with session["dispatch_lock"]:
            try:
                result = self.dispatch(msg["payload"], session_id)
            except Exception as exc:  # noqa: BLE001 - 命令异常不中断会话
                self.log.exception("command failed")
                result = protocol.error_result(protocol.ErrorCode.INTERNAL, str(exc))
            reply = protocol.make_message(
                "command-result", {"request_id": msg["id"], "result": result}, self.psk,
            )
            try:
                self._send_locked(session, reply)
            except OSError:
                self._close_session(session_id)

    def _maintenance_loop(self) -> None:
        """后台维护：周期性发送心跳，并在超时后关闭失联会话。"""
        interval = max(1.0, float(self.cfg.get("heartbeat_interval_s", 5)))
        timeout = max(interval + 5.0, float(self.cfg.get("heartbeat_timeout_s", 15)))
        while not self._stop.is_set():
            time.sleep(1)
            now = time.time()
            with self._lock:
                items = list(self.sessions.items())
            for sid, session in items:
                if session.get("events"):
                    continue  # 有在途命令，本轮暂不清理，避免慢命令误杀会话
                if now - session["last_seen"] > timeout:
                    self.log.info("heartbeat timeout, closing session %s", sid)
                    self._close_session(sid)
                    continue
                if now - session["last_hb_sent"] >= interval:
                    try:
                        self._send_locked(session, protocol.make_message("heartbeat", {}, self.psk))
                        with self._lock:
                            current = self.sessions.get(sid)
                            if current:
                                current["last_hb_sent"] = now
                    except OSError:
                        self._close_session(sid)

    # ---- 出站会话 ----

    def connect(self, host: str, port: int) -> str:
        raw = socket.create_connection((host, int(port)), timeout=5)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        sock = ctx.wrap_socket(raw, server_side=False)
        sock.settimeout(None)  # 阻塞模式，超时统一由 select 控制
        session_id = str(uuid.uuid4())
        read_buf: bytearray = bytearray()
        info = {
            "peer_id": self.cfg["peer_id"],
            "device_name": self.cfg["device_name"],
            "os": platform.system(),
            "tcp_port": self.tcp_port,
            "capabilities": self.cfg["capabilities"],
        }
        self._send(sock, protocol.make_message("hello", info, self.psk))
        ack, timed_out = self._read_line(sock, read_buf, timeout=10.0)
        if timed_out or not ack or ack.get("type") != "hello-ack":
            sock.close()
            raise RuntimeError("握手失败：未收到合法 hello-ack")
        self._register_session(session_id, sock, f"{host}:{port}", ack["payload"], "outbound", read_buf)
        self.log.info("session open %s %s", session_id, f"{host}:{port}")
        threading.Thread(target=self._reader_loop, args=(session_id,), daemon=True).start()
        return session_id

    def send_command(self, session_id: str, command: str, args: dict | None = None) -> dict:
        with self._lock:
            session = self.sessions.get(session_id)
        if not session:
            raise RuntimeError("会话不存在或已断开")
        msg = protocol.make_message("command", {"command": command, "args": args or {}}, self.psk)
        request_id = msg["id"]
        event = threading.Event()
        with self._lock:
            current = self.sessions.get(session_id)
            if not current:
                raise RuntimeError("会话已断开")
            current["events"][request_id] = event
        try:
            self._send_locked(current, msg)
        except OSError:
            with self._lock:
                s = self.sessions.get(session_id)
                if s:
                    s["events"].pop(request_id, None)
            self._close_session(session_id)
            raise RuntimeError("发送失败：会话已断开")
        command_timeout = float(self.cfg.get("command_timeout_s", 15))
        if not event.wait(timeout=command_timeout):
            with self._lock:
                s = self.sessions.get(session_id)
                if s:
                    s["events"].pop(request_id, None)
                    s["responses"].pop(request_id, None)
            return protocol.error_result(protocol.ErrorCode.TIMEOUT, "命令响应超时")
        with self._lock:
            s = self.sessions.get(session_id)
            result = s["responses"].pop(request_id, None) if s else None
            if s:
                s["events"].pop(request_id, None)
        if result is None:
            return protocol.error_result(protocol.ErrorCode.INTERNAL, "未收到命令响应")
        return result

    def list_sessions(self) -> list[dict]:
        now = time.time()
        timeout = max(1.0, float(self.cfg.get("heartbeat_timeout_s", 15)))
        with self._lock:
            return [
                {
                    "session_id": key, "addr": value["addr"], "info": value["info"],
                    "role": value.get("role", "inbound"),
                    "connected_at": value["connected_at"], "last_seen": value["last_seen"],
                    "streaming": value.get("streaming", False),
                    "alive": now - value["last_seen"] <= timeout and value["socket"].fileno() != -1,
                }
                for key, value in self.sessions.items()
            ]

    # ---- 指令分发 ----

    def dispatch(self, payload: dict, session_id: str | None = None) -> dict:
        command = payload.get("command")
        args = payload.get("args", {})
        gate = COMMAND_GATE.get(command)
        if gate and not self.cfg.get(gate):
            return protocol.error_result(protocol.ErrorCode.GATE_CLOSED, f"指令 {command} 已在本机配置中关闭")

        if command == "status":
            return self.system_status()
        if command == "capabilities":
            return backend.capabilities()
        if command == "shell.exec":
            return self._shell(args)
        if command == "file.list":
            return {"files": transfer.list_files()}
        if command == "file.stat":
            return self._file_stat(args)
        if command == "file.push":
            return self._file_push(args)
        if command == "file.chunk":
            return self._file_chunk(args)
        if command == "file.pull":
            return self._file_pull(args)
        if command == "file.pull_chunk":
            return self._file_pull_chunk(args)
        if command == "system.power":
            return backend.power(args.get("action", ""))
        if command == "screen.capture":
            return backend.capture_screen()
        if command in ("screen.start", "screen.stop"):
            return self._stream_state(session_id, command == "screen.start")
        if command == "clipboard.sync":
            return backend.clipboard_set(args.get("text", ""))
        if command == "clipboard.get":
            return {"text": backend.clipboard_get()}
        if command == "input.mouse":
            return backend.input_event("mouse", args)
        if command == "input.keyboard":
            return backend.input_event("keyboard", args)
        if command == "display.list":
            return backend.display_list()
        if command == "display.switch":
            return backend.display_switch(args.get("source", ""))
        return protocol.error_result(protocol.ErrorCode.UNKNOWN_COMMAND, f"未知指令：{command}")

    def _file_stat(self, args: dict) -> dict:
        try:
            name = args["name"]
        except KeyError:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "缺少文件名")
        try:
            path = transfer.safe_path(transfer.FILE_DIR, name)
        except ValueError:
            return protocol.error_result(protocol.ErrorCode.ILLEGAL_PATH, "路径越出允许目录")
        if not path.exists():
            return {"name": path.name, "exists": False, "size": 0}
        return {
            "name": path.name, "exists": True,
            "size": transfer.file_size(path), "sha256": transfer.sha256_file(path),
        }

    def _file_push(self, args: dict) -> dict:
        try:
            name = args["name"]
            content = args["content"]
        except KeyError:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "缺少字段 name/content")
        try:
            data = base64.b64decode(content)
        except Exception:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "base64 解码失败")
        expected = args.get("sha256")
        if expected and transfer.sha256_bytes(data) != expected:
            return protocol.error_result(protocol.ErrorCode.CHECKSUM_MISMATCH, "校验和不一致，文件已拒绝")
        try:
            path = transfer.safe_path(transfer.FILE_DIR, name)
        except ValueError:
            return protocol.error_result(protocol.ErrorCode.ILLEGAL_PATH, "路径越出允许目录")
        path.write_bytes(data)
        self.log.info("file received %s (%d bytes)", path.name, len(data))
        return {"ok": True, "name": path.name, "size": len(data)}

    def _file_pull(self, args: dict) -> dict:
        try:
            name = args["name"]
        except KeyError:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "缺少文件名")
        try:
            path = transfer.safe_path(transfer.FILE_DIR, name)
        except ValueError:
            return protocol.error_result(protocol.ErrorCode.ILLEGAL_PATH, "路径越出允许目录")
        if not path.exists():
            return protocol.error_result(protocol.ErrorCode.NOT_FOUND, "文件不存在")
        data = path.read_bytes()
        return {
            "name": path.name, "size": len(data),
            "sha256": transfer.sha256_bytes(data),
            "content": base64.b64encode(data).decode("ascii"),
        }

    def _file_chunk(self, args: dict) -> dict:
        try:
            name = args["name"]
            total_size = int(args["total_size"])
            offset = int(args["offset"])
            content = args["content"]
        except (KeyError, TypeError, ValueError):
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "file.chunk 载荷缺字段或类型非法")
        if offset < 0 or total_size < 0:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "offset/total_size 不能为负")
        try:
            data = base64.b64decode(content)
        except Exception:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "base64 解码失败")
        try:
            path = transfer.safe_path(transfer.FILE_DIR, name)
        except ValueError:
            return protocol.error_result(protocol.ErrorCode.ILLEGAL_PATH, "路径越出允许目录")
        current = transfer.file_size(path) if path.exists() else 0
        if offset > current:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, f"偏移 {offset} 超过当前大小 {current}，存在空洞")
        try:
            transfer.write_chunk(path, offset, data)
        except OSError as exc:
            return protocol.error_result(protocol.ErrorCode.INTERNAL, f"写入失败: {exc}")
        new_size = transfer.file_size(path)
        if offset + len(data) >= total_size:
            if new_size != total_size:
                return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, f"大小不符: 期望 {total_size} 实际 {new_size}")
            expected_sha = args.get("total_sha256")
            if expected_sha and transfer.sha256_file(path) != expected_sha:
                return protocol.error_result(protocol.ErrorCode.CHECKSUM_MISMATCH, "文件整体校验和不一致")
            self.log.info("file received (chunked) %s (%d bytes)", path.name, new_size)
            return {"ok": True, "name": path.name, "size": new_size, "completed": True}
        return {"ok": True, "name": path.name, "offset": offset, "size": len(data), "completed": False}

    def _file_pull_chunk(self, args: dict) -> dict:
        try:
            name = args["name"]
            offset = int(args.get("offset", 0))
            limit = int(args.get("limit", 1 << 20))
        except (KeyError, TypeError, ValueError):
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "file.pull_chunk 载荷字段非法")
        limit = max(1, min(limit, 8 << 20))
        if offset < 0:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "offset 不能为负")
        try:
            path = transfer.safe_path(transfer.FILE_DIR, name)
        except ValueError:
            return protocol.error_result(protocol.ErrorCode.ILLEGAL_PATH, "路径越出允许目录")
        if not path.exists():
            return protocol.error_result(protocol.ErrorCode.NOT_FOUND, "文件不存在")
        total = transfer.file_size(path)
        if offset > total:
            return protocol.error_result(protocol.ErrorCode.BAD_REQUEST, "偏移超过文件大小")
        data = transfer.read_chunk(path, offset, limit)
        return {
            "name": path.name, "offset": offset, "size": len(data),
            "total_size": total, "total_sha256": transfer.sha256_file(path),
            "content": base64.b64encode(data).decode("ascii"),
        }

    def _stream_state(self, session_id: str | None, enabled: bool) -> dict:
        with self._lock:
            session = self.sessions.get(session_id) if session_id else None
            if session:
                session["streaming"] = enabled
        return {"streaming": enabled}

    def _shell(self, args: dict) -> dict:
        if not self.cfg.get("allow_shell"):
            return protocol.error_result(protocol.ErrorCode.GATE_CLOSED, "远程终端已在本机配置中关闭")
        try:
            proc = subprocess.run(
                args.get("command", ""), shell=True, capture_output=True, text=True, timeout=10,
            )
            return {"stdout": proc.stdout, "stderr": proc.stderr, "exit_code": proc.returncode}
        except subprocess.TimeoutExpired:
            return protocol.error_result(protocol.ErrorCode.TIMEOUT, "命令执行超时")

    def system_status(self) -> dict:
        system = platform.system()
        memory = self._linux_memory() if system == "Linux" else (
            self._macos_memory() if system == "Darwin" else {}
        )
        if system == "Linux":
            uptime = self._linux_uptime()
        elif system == "Darwin":
            uptime = self._macos_uptime()
        else:
            uptime = 0.0
        try:
            loadavg = list(os.getloadavg())
        except OSError:
            loadavg = []
        return {
            "hostname": platform.node(),
            "os": system,
            "release": platform.release(),
            "python": platform.python_version(),
            "loadavg": loadavg,
            "memory": memory,
            "uptime_s": round(uptime, 1),
        }

    @staticmethod
    def _linux_memory() -> dict:
        try:
            raw: dict[str, int] = {}
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                key, value = line.split(":", 1)
                raw[key] = int(value.strip().split()[0])
            return {"total_kb": raw.get("MemTotal", 0), "available_kb": raw.get("MemAvailable", 0)}
        except OSError:
            return {}

    @staticmethod
    def _linux_uptime() -> float:
        try:
            return float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
        except OSError:
            return 0.0

    @staticmethod
    def _macos_memory() -> dict:
        total_kb = 0
        try:
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout
            total_kb = int(out.strip()) // 1024
        except (OSError, ValueError):
            pass
        available_kb = 0
        try:
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            pages: dict[str, int] = {}
            for line in out.splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    pages[key.strip()] = int(value.strip().rstrip("."))
            page_size = pages.get("page size of 4096 bytes", 4096)
            available_kb = (pages.get("Pages free", 0) + pages.get("Pages inactive", 0)) * page_size // 1024
        except (OSError, ValueError):
            pass
        return {"total_kb": total_kb, "available_kb": available_kb}

    @staticmethod
    def _macos_uptime() -> float:
        try:
            out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
            match = re.search(r"sec\s*=\s*(\d+)", out)
            if match:
                return max(0.0, time.time() - int(match.group(1)))
        except (OSError, ValueError):
            pass
        return 0.0

    # ---- 底层收发 ----

    @staticmethod
    def _send(sock: socket.socket, msg: dict) -> None:
        sock.sendall((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))

    @staticmethod
    def _read_line(sock: socket.socket, buf: bytearray, timeout: float = 1.0):
        """按行读取一条 JSON 消息，用 select 实现超时。

        刻意不使用 makefile + settimeout：该组合在某次读超时后，下一次读会抛
        OSError("cannot read from timed out object")，导致慢命令期间会话被误断。

        返回 (msg, timed_out)：
          - msg 为 dict：成功解析一条消息；
          - msg 为 None 且 timed_out=False：对端关闭或协议错误，应结束会话；
          - timed_out=True：本轮超时无数据，应继续循环。
        """
        while b"\n" not in buf:
            try:
                ready, _, _ = select.select([sock], [], [], timeout)
            except (OSError, ValueError):
                return None, False
            if not ready:
                return None, True
            try:
                chunk = sock.recv(65536)
            except (socket.timeout, BlockingIOError):
                continue
            except OSError:
                return None, False
            if not chunk:
                return None, False
            buf.extend(chunk)
        line, _, rest = buf.partition(b"\n")
        buf[:] = rest
        try:
            return json.loads(line.decode("utf-8")), False
        except ValueError:
            return None, False
