"""三端系统适配后端：能力探测、截图、剪贴板、电源、显示器与输入的原型实现。

无法在受限容器运行的原生能力（uinput 注入、DDC/CI、macOS 辅助功能、Windows UAC）
在此返回能力标记与原因，协议层保持一致；目标桌面编译 Tauri 版本时替换为原生 API。
"""
from __future__ import annotations

import base64
import json
import platform as pf
import shutil
import subprocess
import time

from . import transfer


def capabilities() -> dict:
    system = pf.system()
    return {
        "os": system,
        "screen": bool(shutil.which("import") or shutil.which("ffmpeg") or shutil.which("screencapture")),
        "clipboard": bool(
            shutil.which("xclip") or shutil.which("pbpaste") or shutil.which("wl-copy"),
        ),
        "input": bool(shutil.which("xdotool") or system in {"Darwin", "Windows"}),
        "display": bool(shutil.which("ddcutil") or (system == "Darwin" and shutil.which("system_profiler"))),
    }


def _run(cmd: list[str], timeout: int = 10, input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, input=input_text,
    )


def capture_screen() -> dict:
    transfer.ensure_dirs()
    name = f"frame-{int(time.time() * 1000)}.png"
    out_path = transfer.CAPTURE_DIR / name

    if pf.system() == "Darwin" and shutil.which("screencapture"):
        # -x 关闭快门声；-t png 指定格式；默认捕获主显示器。
        _run(["screencapture", "-x", "-t", "png", str(out_path)], timeout=15)
    elif shutil.which("import"):
        _run(["import", "-window", "root", str(out_path)], timeout=15)
    elif shutil.which("ffmpeg"):
        display = __import__("os").environ.get("DISPLAY", ":99.0")
        _run(
            ["ffmpeg", "-y", "-f", "x11grab", "-video_size", "1920x1080", "-i", display,
             "-frames:v", "1", str(out_path)],
            timeout=15,
        )
    else:
        raise RuntimeError("当前环境没有可用截图工具")

    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError("截图生成失败")
    data = out_path.read_bytes()
    return {
        "name": name,
        "size": len(data),
        "sha256": transfer.sha256_bytes(data),
        "content": base64.b64encode(data).decode("ascii"),
    }


def clipboard_get() -> str:
    system = pf.system()
    if system == "Darwin":
        return _run(["pbpaste"]).stdout
    if system == "Windows":
        return _run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"]).stdout
    if shutil.which("xclip"):
        return _run(["xclip", "-selection", "clipboard", "-o"]).stdout
    raise RuntimeError("当前环境剪贴板不可用")


def clipboard_set(text: str) -> dict:
    system = pf.system()
    if system == "Darwin":
        _run(["pbcopy"], input_text=text)
    elif system == "Windows":
        _run(["powershell", "-NoProfile", "-Command", "Set-Clipboard"], input_text=text)
    elif shutil.which("xclip"):
        proc = subprocess.Popen(
            ["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
        )
        proc.stdin.write(text)
        proc.stdin.flush()
        proc.stdin.close()
    else:
        raise RuntimeError("当前环境剪贴板不可用")
    return {"ok": True, "length": len(text)}


def power(action: str) -> dict:
    system = pf.system()
    plans: dict[str, dict[str, list[str]]] = {
        "Linux": {
            "lock": ["loginctl", "lock-session"],
            "suspend": ["systemctl", "suspend"],
            "restart": ["systemctl", "reboot"],
            "shutdown": ["systemctl", "poweroff"],
        },
        "Darwin": {
            "lock": ["osascript", "-e", 'tell application "System Events" to keystroke "q" using {command down, control down}'],
            "restart": ["osascript", "-e", "tell application \"System Events\" to restart"],
            "shutdown": ["osascript", "-e", "tell application \"System Events\" to shut down"],
        },
        "Windows": {
            "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
            "restart": ["shutdown", "/r", "/t", "0"],
            "shutdown": ["shutdown", "/s", "/t", "0"],
        },
    }
    command = plans.get(system, {}).get(action)
    if not command:
        return {"supported": False, "error": f"{system} 暂不支持电源动作 {action}"}
    return {
        "supported": True,
        "executed": False,
        "action": action,
        "command": command,
        "note": "原型不直接执行电源动作；目标桌面在用户授权后执行计划命令",
    }


_DISPLAY_CACHE: dict = {"time": 0.0, "data": None}
_DISPLAY_TTL = 60.0


def _macos_displays() -> list[dict]:
    """通过 system_profiler 读取 macOS 显示器信息（只读，不切换信号源）；结果缓存 60s。"""
    now = time.time()
    if _DISPLAY_CACHE["data"] is not None and now - _DISPLAY_CACHE["time"] < _DISPLAY_TTL:
        return _DISPLAY_CACHE["data"]
    displays: list[dict] = []
    try:
        result = _run(["system_profiler", "-json", "SPDisplaysDataType"], timeout=20)
        data = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return displays
    for entry in data.get("SPDisplaysDataType", []):
        gpu = entry.get("_name")
        for sub in entry.get("spdisplays_ndrvs", []) or []:
            resolution = (
                sub.get("spdisplays_resolution")
                or sub.get("_spdisplays_resolution")
                or sub.get("spdisplays_pixelresolution")
            )
            displays.append({"name": sub.get("_name", "Display"), "resolution": resolution, "gpu": gpu})
    _DISPLAY_CACHE["time"] = now
    _DISPLAY_CACHE["data"] = displays
    return displays


def display_list() -> dict:
    if shutil.which("ddcutil"):
        result = _run(["ddcutil", "detect"], timeout=10)
        return {"supported": True, "switchable": True, "raw": result.stdout}
    if pf.system() == "Darwin" and shutil.which("system_profiler"):
        displays = _macos_displays()
        if displays:
            return {"supported": True, "switchable": False, "displays": displays}
        return {"supported": False, "switchable": False,
                "error": "system_profiler 未返回显示器信息"}
    return {"supported": False, "switchable": False,
            "error": "未安装 ddcutil；DDC/CI 在目标桌面启用"}


def display_switch(source: str) -> dict:
    if shutil.which("ddcutil"):
        return {"supported": True, "source": source, "executed": False}
    return {"supported": False, "source": source,
            "error": "当前平台无信号源切换后端（需 ddcutil / 第三方工具）"}


def input_event(kind: str, args: dict) -> dict:
    return {
        "supported": False,
        "error": "输入注入需目标平台原生后端：Linux uinput、macOS 辅助功能 API、Windows SendInput；原型仅保留协议",
        "kind": kind,
        "args": args,
    }
