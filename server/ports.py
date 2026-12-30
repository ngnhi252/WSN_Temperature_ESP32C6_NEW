"""Quan ly cong COM: mot cong gateway + moi node mot cong (tuy chon), nho lua chon cho lan sau."""

from __future__ import annotations

import json
import os
import threading
from typing import Dict, Optional

from .ingest import LineCallback, SerialPortReader, StatusCallback
from .topology import SENSOR_NODES

GATEWAY = "GW"
NODE_NAMES = [n.name for n in SENSOR_NODES]


class PortError(ValueError):
    """Lua chon cong khong hop le."""


def parse_node_ports(text: Optional[str]) -> Dict[str, str]:
    """'N=COM7,N1=COM10' -> {'N': 'COM7', 'N1': 'COM10'} (cu phap --node-ports cua wsn_node.py)."""
    out: Dict[str, str] = {}
    for item in (text or "").split(","):
        if not item.strip():
            continue
        name, sep, port = item.partition("=")
        if not sep or not name.strip() or not port.strip():
            raise PortError(f"'{item.strip()}' phai co dang TEN=COMx")
        out[name.strip().replace("_", ".")] = port.strip()
    return out


class PortManager:
    def __init__(self, config_path: str, on_line: LineCallback, on_status: StatusCallback) -> None:
        self._config_path = config_path
        self._apply_lock = threading.Lock()
        self.readers: Dict[str, SerialPortReader] = {
            name: SerialPortReader(name, on_line, on_status) for name in [GATEWAY] + NODE_NAMES
        }
        self.saved = self._load()

    @property
    def gateway(self) -> SerialPortReader:
        return self.readers[GATEWAY]

    # ---- nho lua chon ----
    def _load(self) -> Dict[str, str]:
        try:
            with open(self._config_path, encoding="utf-8") as f:
                data = json.load(f)
            return {k: str(v) for k, v in data.items() if k in self.readers and v}
        except (OSError, ValueError, AttributeError):
            return {}

    def _save(self, ports: Dict[str, str]) -> None:
        self.saved = dict(ports)
        tmp = self._config_path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self._config_path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(ports, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._config_path)
        except OSError:
            pass  # khong nho duoc lua chon thi van doc cong binh thuong

    # ---- noi / ngat ----
    def apply(self, ports: Dict[str, Optional[str]], baud: int = 115200,
              keep_saved: bool = False) -> dict:
        """Noi dung theo lua chon. Cong nao khong doi thi giu nguyen, khong ngat.

        keep_saved: cong truyen qua dong lenh, khong xoa lua chon da nho cua node khac.
        """
        want: Dict[str, str] = {}
        used: Dict[str, str] = {}
        for name, port in ports.items():
            port = (port or "").strip()
            if not port:
                continue
            if name not in self.readers:
                raise PortError(f"Không có node tên {name}")
            if port.upper() in used:
                raise PortError(f"Cổng {port} đang chọn cho cả {used[port.upper()]} và {name}")
            used[port.upper()] = name
            want[name] = port
        with self._apply_lock:
            self._save({**self.saved, **want} if keep_saved else want)
            # Ngat truoc roi moi noi, de doi cheo cong giua hai node khong bi "dang ban"
            for name, reader in self.readers.items():
                st = reader.status()
                if st["state"] != "disconnected" and st["port"] != want.get(name):
                    reader.disconnect()
            for name, port in want.items():
                self.readers[name].connect(port, baud)
        return self.status()

    def disconnect_all(self) -> dict:
        with self._apply_lock:
            for reader in self.readers.values():
                reader.disconnect()
        return self.status()

    def status(self) -> dict:
        return {
            "readers": {name: r.status() for name, r in self.readers.items()},
            "saved": dict(self.saved),
        }
