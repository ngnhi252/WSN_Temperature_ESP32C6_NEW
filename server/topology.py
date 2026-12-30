"""Topology & protocol definitions synchronized with firmware components/wsn_topology and wsn_protocol."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from tieu_chi import PDR_TARGET


# Protocol flags (byte 11 in wsn_pkt_t, see components/wsn_protocol/include/wsn_protocol.h)
FLAG_SENSOR_ERR = 1 << 0
FLAG_LOW_BAT = 1 << 1
FLAG_ALARM = 1 << 2
SENSOR_ERR_SHIFT = 3
SENSOR_ERR_MASK = 0x07 << SENSOR_ERR_SHIFT
RELAY_CNT_SHIFT = 6
RELAY_CNT_MASK = 0x03 << RELAY_CNT_SHIFT

SENSOR_ERROR_NAMES: Dict[int, str] = {
    0: "NONE",
    1: "NO_RESPONSE",
    2: "BUS_LOW",
    3: "TIMING",
    4: "CHECKSUM",
}


@dataclass(frozen=True)
class NodeDef:
    id: int
    name: str
    parent_id: Optional[int]
    level: int
    hop: int
    role: str  # "coordinator" | "router" | "end_device"
    temp_low_c: Optional[float]
    temp_high_c: Optional[float]
    color: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "parent_id": self.parent_id,
            "level": self.level,
            "hop": self.hop,
            "role": self.role,
            "temp_low_c": self.temp_low_c,
            "temp_high_c": self.temp_high_c,
            "pdr_target": PDR_TARGET.get(self.hop),
            "color": self.color,
        }


def range_text(low: Optional[float], high: Optional[float]) -> str:
    """N2, N2.1 trong bao cao chi co nguong tren (nguong duoi 0 chi de firmware co so so sanh)."""
    if low is None or high is None:
        return "khong dat nguong"
    return f"{low:g}-{high:g}°C" if low > 0 else f"≤ {high:g}°C"


# Mirrors components/wsn_topology/wsn_topology.c
TOPOLOGY_LIST: List[NodeDef] = [
    NodeDef(0, "GW", None, 0, 0, "coordinator", None, None, "#38bdf8"),
    NodeDef(3, "N", 0, 1, 1, "router", 18.0, 40.0, "#60a5fa"),
    NodeDef(1, "N1", 3, 2, 2, "router", 18.0, 30.0, "#34d399"),
    NodeDef(2, "N2", 3, 2, 2, "router", 0.0, 35.0, "#fbbf24"),
    NodeDef(5, "N1.1", 1, 3, 3, "end_device", 18.0, 26.0, "#a78bfa"),
    NodeDef(6, "N2.1", 2, 3, 3, "end_device", 0.0, 45.0, "#fb7185"),
]

TOPOLOGY_BY_ID: Dict[int, NodeDef] = {n.id: n for n in TOPOLOGY_LIST}
# Ten trong dong RTT_CSV -> ID; nhan ca ten cu N1_1, N2_1
NAME_TO_ID: Dict[str, int] = {n.name: n.id for n in TOPOLOGY_LIST}
NAME_TO_ID.update({n.name.replace(".", "_"): n.id for n in TOPOLOGY_LIST})
SENSOR_NODES: List[NodeDef] = [n for n in TOPOLOGY_LIST if n.role != "coordinator"]


def decode_flags(flags: Optional[int]) -> dict:
    """Decode wsn_pkt_t flags byte into structured booleans and counters."""
    if flags is None:
        return {
            "sensor_err": False,
            "low_bat": False,
            "alarm": False,
            "sensor_err_code": 0,
            "relay_cnt": 0,
        }
    f = int(flags)
    sensor_err = bool(f & FLAG_SENSOR_ERR)
    err_code = ((f & SENSOR_ERR_MASK) >> SENSOR_ERR_SHIFT) if sensor_err else 0
    return {
        "sensor_err": sensor_err,
        "low_bat": bool(f & FLAG_LOW_BAT),
        "alarm": bool(f & FLAG_ALARM),
        "sensor_err_code": err_code,
        "relay_cnt": (f & RELAY_CNT_MASK) >> RELAY_CNT_SHIFT,
    }


def get_path_to_gw(node_id: int) -> List[int]:
    """Return node IDs from source node up to GW (inclusive) for visual path animation."""
    path: List[int] = []
    cur: Optional[int] = node_id
    guard = 0
    while cur is not None and cur in TOPOLOGY_BY_ID and guard < 10:
        path.append(cur)
        cur = TOPOLOGY_BY_ID[cur].parent_id
        guard += 1
    return path
