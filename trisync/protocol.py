"""JSON-RPC 消息封装、HMAC-SHA256 签名与校验。"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid


class ErrorCode:
    """统一错误码：协议层与指令层共用，便于对端与面板做稳定判断。"""

    UNKNOWN_COMMAND = "UNKNOWN_COMMAND"
    GATE_CLOSED = "GATE_CLOSED"          # 指令在本机配置中关闭
    UNAUTHORIZED = "UNAUTHORIZED"        # HMAC/PSK 校验失败
    BAD_REQUEST = "BAD_REQUEST"          # 载荷缺字段或格式非法
    NOT_FOUND = "NOT_FOUND"              # 文件/资源不存在
    ILLEGAL_PATH = "ILLEGAL_PATH"        # 路径越出允许目录
    CHECKSUM_MISMATCH = "CHECKSUM_MISMATCH"
    UNSUPPORTED = "UNSUPPORTED"          # 当前平台无原生后端
    TIMEOUT = "TIMEOUT"
    INTERNAL = "INTERNAL"


def error_result(code: str, message: str, **extra) -> dict:
    """构造统一的指令错误结果，附带稳定错误码。"""
    payload = {"error": message, "code": code}
    payload.update(extra)
    return payload


def _canon(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _sign(msg: dict, psk: str) -> str:
    base = _canon({k: msg[k] for k in ("id", "type", "payload", "timestamp")})
    return hmac.new(psk.encode("utf-8"), base.encode("utf-8"), hashlib.sha256).hexdigest()


def make_message(message_type: str, payload: dict, psk: str) -> dict:
    msg = {
        "id": str(uuid.uuid4()),
        "type": message_type,
        "payload": payload,
        "timestamp": int(time.time() * 1000),
    }
    msg["signature"] = _sign(msg, psk)
    return msg


def verify(msg: dict, psk: str) -> bool:
    try:
        expected = _sign(msg, psk)
        return hmac.compare_digest(expected, msg.get("signature", ""))
    except (KeyError, TypeError, ValueError):
        return False


def psk_hash(psk: str, salt: str = "trisync-psk-v1") -> str:
    """不暴露 PSK 的情况下，供节点列表判断密钥是否一致。"""
    return hmac.new(psk.encode("utf-8"), salt.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
