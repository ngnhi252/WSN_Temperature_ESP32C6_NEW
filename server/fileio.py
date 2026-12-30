"""Ghi file an toan."""

from __future__ import annotations

import os
from typing import Callable


def write_atomic(path: str, writer: Callable) -> None:
    """Ghi ra file tam roi thay the, de file cu khong bao gio bi hong giua chung."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", newline="", encoding="utf-8-sig" if path.endswith(".csv") else "utf-8") as f:
            writer(f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
