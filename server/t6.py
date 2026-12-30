"""T6: thoi gian phat hien va phuc hoi khi ngat nguon mot relay.

Cung mot bo tinh cho luc dang do (web) va luc ket thuc (t6_ket_qua.csv): file ket qua duoc tinh lai
tu t6_moc.csv + node_status.csv + telemetry.csv, nen server tat dot ngot van khong mat.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from .topology import SENSOR_NODES, TOPOLOGY_BY_ID, get_path_to_gw

DETECT_TARGET_S = 15
CUT, PLUG = "rut_nguon", "cam_lai"
MARK_FILE, RESULT_FILE = "t6_moc.csv", "t6_ket_qua.csv"
MARK_FIELDS = ["session_id", "lan", "moc", "relay_id", "relay", "pc_time", "pc_epoch"]
RESULT_FIELDS = [
    "session_id", "scenario", "lan", "relay", "node_id", "node", "rut_luc", "offline_luc", "phat_hien_s",
    "phat_hien_muc_tieu_s", "cam_lai_luc", "goi_dau_luc", "phuc_hoi_s", "ghi_chu",
]
RELAY_IDS = [n.id for n in SENSOR_NODES if n.role == "router"]


def affected(relay_id: int) -> List[int]:
    """Relay va moi node gui qua no."""
    return [n.id for n in SENSOR_NODES if relay_id in get_path_to_gw(n.id)]


def _time(epoch: Optional[float]) -> Optional[str]:
    return None if epoch is None else datetime.fromtimestamp(epoch).isoformat(timespec="milliseconds")


class T6Tracker:
    """Nhan moc bam nut, node_status va telemetry theo thu tu thoi gian."""

    def __init__(self) -> None:
        self.cycles: List[dict] = []
        self._offline: Dict[int, bool] = {}

    @property
    def open_cycle(self) -> Optional[dict]:
        """Lan ngat da rut nguon ma chua bam "Vua cam lai"."""
        return self.cycles[-1] if self.cycles and self.cycles[-1]["plug"] is None else None

    def on_mark(self, kind: str, relay_id: int, epoch: float) -> None:
        if kind == CUT:
            self.cycles.append({
                "relay_id": relay_id, "cut": epoch, "plug": None,
                "nodes": {i: {"offline": None, "first": None, "was_offline": self._offline.get(i, False)}
                          for i in affected(relay_id)},
            })
        elif self.open_cycle:
            self.open_cycle["plug"] = epoch

    def on_status(self, node_id: int, status: str, reason: Optional[str], epoch: float) -> None:
        self._offline[node_id] = status == "offline"
        node = self._node(node_id)
        # startup_no_data: gateway vua khoi dong lai, khong phai phat hien mat node
        if (node and status == "offline" and reason != "startup_no_data" and epoch >= self.cycles[-1]["cut"]
                and node["offline"] is None and node["first"] is None):
            node["offline"] = epoch

    def on_packet(self, node_id: int, epoch: float) -> None:
        self._offline[node_id] = False
        node = self._node(node_id)
        plug = self.cycles[-1]["plug"] if self.cycles else None
        if node and plug is not None and epoch >= plug and node["first"] is None:
            node["first"] = epoch

    def _node(self, node_id: int) -> Optional[dict]:
        return self.cycles[-1]["nodes"].get(node_id) if self.cycles else None

    def rows(self, meta: dict) -> List[dict]:
        """Moi node moi lan ngat mot dong."""
        out = []
        for lan, c in enumerate(self.cycles, 1):
            for node_id, n in c["nodes"].items():
                notes = []
                if n["offline"] is None:
                    notes.append("da OFFLINE tu truoc khi rut nguon" if n["was_offline"] else "gateway chua bao OFFLINE")
                if c["plug"] is None:
                    notes.append("chua bam Vua cam lai")
                elif n["first"] is None:
                    notes.append("chua nhan goi nao sau khi cam lai")
                out.append({
                    "session_id": meta["session_id"], "scenario": meta["scenario"], "lan": lan,
                    "relay": TOPOLOGY_BY_ID[c["relay_id"]].name,
                    "node_id": node_id, "node": TOPOLOGY_BY_ID[node_id].name,
                    "rut_luc": _time(c["cut"]), "offline_luc": _time(n["offline"]),
                    "phat_hien_s": None if n["offline"] is None else round(n["offline"] - c["cut"], 2),
                    "phat_hien_muc_tieu_s": f"< {DETECT_TARGET_S}",
                    "cam_lai_luc": _time(c["plug"]), "goi_dau_luc": _time(n["first"]),
                    "phuc_hoi_s": None if n["first"] is None else round(n["first"] - c["plug"], 2),
                    "ghi_chu": "; ".join(notes),
                })
        return out


def replay(marks: List[dict], telemetry: List[dict], status: List[dict]) -> T6Tracker:
    """Tinh lai tu cac dong da luu. Cung thoi diem: moc truoc, roi trang thai, roi goi tin."""
    t = T6Tracker()
    events = [(float(r["pc_epoch"]), 0, r) for r in marks]
    events += [(float(r["pc_epoch"]), 1, r) for r in status]
    events += [(float(r["pc_epoch"]), 2, r) for r in telemetry]
    for epoch, kind, r in sorted(events, key=lambda e: e[:2]):
        if kind == 0:
            t.on_mark(r["moc"], int(r["relay_id"]), epoch)
        elif kind == 1:
            t.on_status(int(r["node_id"]), r["status"], r["reason"], epoch)
        else:
            t.on_packet(int(r["node_id"]), epoch)
    return t
