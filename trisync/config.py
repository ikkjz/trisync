"""本地配置读写：JSON 持久化，默认端口与文档规划一致。"""
from __future__ import annotations

import json
import os
import platform
import secrets
import sys
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# PyInstaller 冻结（onefile）后 BASE_DIR 指向临时解压目录，退出即清空；
# 因此打包运行时把数据落到稳定的用户目录，配置/证书/日志/接收文件才不会丢失。
# 仍可通过环境变量 TRISYNC_DATA_DIR 覆盖（开发/双节点自测用）。
if getattr(sys, "frozen", False) and not os.environ.get("TRISYNC_DATA_DIR"):
    DATA_DIR = Path.home() / ".trisync"
else:
    DATA_DIR = Path(os.environ.get("TRISYNC_DATA_DIR", str(BASE_DIR / "data")))
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULTS = {
    "device_name": platform.node() or "trisync-peer",
    "peer_id": "",
    "psk": "",
    "listen_port_tcp": 52200,
    "listen_port_udp": 52201,
    "control_http_port": 52210,
    "auto_reconnect": True,
    "stream_quality": "high",
    "edge_wander": True,
    "auto_display_switch": False,
    "allow_shell": False,
    "allow_file": True,
    "allow_screen": True,
    "allow_clipboard": True,
    "allow_input": False,
    "allow_power": False,
    "allow_display": False,
    "frame_interval_ms": 1000,
    "heartbeat_interval_s": 5,
    "heartbeat_timeout_s": 15,
    "command_timeout_s": 15,
    "capabilities": ["status", "shell", "file", "screen", "input", "clipboard", "display"],
}


def load_config() -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        cfg.update(saved)
    if not cfg.get("peer_id"):
        cfg["peer_id"] = str(uuid.uuid4())
    if not cfg.get("psk"):
        cfg["psk"] = secrets.token_hex(16)

    env_map = {
        "TRISYNC_TCP_PORT": "listen_port_tcp",
        "TRISYNC_UDP_PORT": "listen_port_udp",
        "TRISYNC_HTTP_PORT": "control_http_port",
    }
    for env_key, cfg_key in env_map.items():
        if os.environ.get(env_key):
            cfg[cfg_key] = int(os.environ[env_key])
    if os.environ.get("TRISYNC_HEARTBEAT_INTERVAL"):
        cfg["heartbeat_interval_s"] = int(os.environ["TRISYNC_HEARTBEAT_INTERVAL"])
    if os.environ.get("TRISYNC_HEARTBEAT_TIMEOUT"):
        cfg["heartbeat_timeout_s"] = int(os.environ["TRISYNC_HEARTBEAT_TIMEOUT"])
    if os.environ.get("TRISYNC_PSK"):
        cfg["psk"] = os.environ["TRISYNC_PSK"]

    save_config(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    CONFIG_PATH.chmod(0o600)
