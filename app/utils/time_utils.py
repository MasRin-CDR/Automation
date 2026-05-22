from __future__ import annotations

from datetime import datetime


def local_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def filename_timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")
