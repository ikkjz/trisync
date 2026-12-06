"""分级滚动日志：本机写入，不上传远端。"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from . import transfer


def setup_logging() -> logging.Logger:
    transfer.ensure_dirs()
    logger = logging.getLogger("trisync")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)

    file_handler = RotatingFileHandler(
        transfer.LOG_DIR / "trisync.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8",
    )
    stream_handler = logging.StreamHandler()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler.setFormatter(formatter)
    stream_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger
