"""文件、截图与日志目录管理，路径安全校验和校验和工具。"""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import config

FILE_DIR = config.DATA_DIR / "files"
CAPTURE_DIR = config.DATA_DIR / "captures"
LOG_DIR = config.DATA_DIR / "logs"


def ensure_dirs() -> None:
    for directory in (FILE_DIR, CAPTURE_DIR, LOG_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def safe_path(base: Path, name: str) -> Path:
    name = Path(name).name
    base_resolved = base.resolve()
    path = (base / name).resolve()
    if not str(path).startswith(str(base_resolved)):
        raise ValueError("非法路径：越出允许目录")
    return path


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    """流式计算文件 SHA-256，避免大文件一次性读入内存。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def read_chunk(path: Path, offset: int, limit: int) -> bytes:
    """从 offset 起读取最多 limit 字节。"""
    with path.open("rb") as handle:
        handle.seek(offset)
        return handle.read(limit)


def write_chunk(path: Path, offset: int, data: bytes) -> int:
    """在 offset 处写入 data；offset 为 0 时新建/截断文件，其余偏移要求文件已存在。

    返回写入字节数。调用方需保证 offset 不超过当前文件大小（禁止留空洞）。
    """
    if offset == 0:
        handle = path.open("w+b")
    else:
        handle = path.open("r+b")
    try:
        handle.seek(offset)
        handle.write(data)
        handle.flush()
    finally:
        handle.close()
    return len(data)


def file_size(path: Path) -> int:
    return path.stat().st_size


def list_files() -> list[dict]:
    ensure_dirs()
    files: list[dict] = []
    for path in FILE_DIR.iterdir():
        if path.is_file():
            stat = path.stat()
            files.append({"name": path.name, "size": stat.st_size, "mtime": stat.st_mtime})
    files.sort(key=lambda item: item["name"])
    return files
