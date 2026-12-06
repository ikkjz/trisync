"""UDP 广播节点发现：周期性宣告本机信息，缓存对端节点与最后在线时间。"""
from __future__ import annotations

import json
import platform
import socket
import threading
import time

from . import protocol

ANNOUNCE_INTERVAL = 3.0
PEER_TTL = 10.0


class Discovery:
    def __init__(self, cfg: dict, on_change=None):
        self.cfg = cfg
        self.on_change = on_change
        self.peer_id = cfg["peer_id"]
        self.psk = cfg["psk"]
        self.port = int(cfg["listen_port_udp"])
        self.peers: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sock: socket.socket | None = None

    def start(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self._sock.bind(("", self.port))
        threading.Thread(target=self._recv_loop, daemon=True).start()
        threading.Thread(target=self._announce_loop, daemon=True).start()

    def _announce(self) -> None:
        payload = {
            "peer_id": self.peer_id,
            "device_name": self.cfg["device_name"],
            "os": platform.system(),
            "tcp_port": int(self.cfg["listen_port_tcp"]),
            "udp_port": self.port,
            "capabilities": self.cfg["capabilities"],
            "psk_hash": protocol.psk_hash(self.psk),
            "app_version": "1.0.0",
        }
        msg = protocol.make_message("hello", payload, self.psk)
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        for addr in ("255.255.255.255", "127.0.0.1"):
            try:
                self._sock.sendto(data, (addr, self.port))
            except OSError:
                pass

    def _announce_loop(self) -> None:
        while not self._stop.wait(ANNOUNCE_INTERVAL):
            self._announce()
        self._announce()

    def _recv_loop(self) -> None:
        assert self._sock is not None
        self._sock.settimeout(1.0)
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = json.loads(data.decode("utf-8").strip())
                if not protocol.verify(msg, self.psk):
                    continue
                payload = msg.get("payload", {})
                if payload.get("peer_id") == self.peer_id:
                    continue
                info = dict(payload)
                info["ip"] = addr[0]
                info["last_seen"] = time.time()
                with self._lock:
                    self.peers[info["peer_id"]] = info
                if self.on_change:
                    self.on_change()
            except (json.JSONDecodeError, KeyError, TypeError):
                continue

    def snapshot(self) -> list[dict]:
        now = time.time()
        out: list[dict] = []
        with self._lock:
            for peer in self.peers.values():
                if now - peer["last_seen"] <= PEER_TTL:
                    out.append(dict(peer))
        out.sort(key=lambda item: item.get("device_name", ""))
        return out

    def stop(self) -> None:
        self._stop.set()
        if self._sock:
            self._sock.close()
