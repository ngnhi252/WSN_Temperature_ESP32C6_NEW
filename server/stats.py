"""Realtime node state tracking and PDR statistics engine (compatible with wsn_node.py)."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from .topology import (
    NAME_TO_ID,
    PDR_TARGET_BY_HOP,
    RTT_TARGET_BY_HOP,
    SENSOR_ERROR_NAMES,
    SENSOR_NODES,
    TOPOLOGY_BY_ID,
    decode_flags,
    get_path_to_gw,
)


class NodeStats:
    """Tracks sequence numbers, duplicates, resets, gaps, and offline intervals for a single node."""

    def __init__(self, node_id: int, hop: Optional[int]) -> None:
        self.node_id = node_id
        self.hop = hop
        self.segments: List[dict] = []
        self.dup = 0
        self.offline_count = 0
        self.offline_since: Optional[float] = None
        self.offline_total = 0.0
        self.detect_latencies: List[float] = []
        self.rtt: List[int] = []  # chi RTT hop le
        self.ack_lost = 0  # so mau RTT_CSV = -1
        self.rtt_last: Optional[int] = None  # mau moi nhat, ke ca -1

    def add_rtt(self, rtt_ms: int) -> None:
        self.rtt_last = rtt_ms
        if rtt_ms < 0:
            self.ack_lost += 1
        else:
            self.rtt.append(rtt_ms)

    def add_seq(self, seq: int, ts: Optional[int]) -> Tuple[bool, bool]:
        """Register packet sequence.

        Returns (is_new, reset_detected).
        Mirrors NodeStats.add() in wsn_node.py.
        """
        if not self.segments:
            self.segments.append({"raw": seq, "u": seq, "seen": {seq: ts}})
            return True, False

        seg = self.segments[-1]
        diff = ((seq - seg["raw"] + 32768) % 65536) - 32768
        u = seg["u"] + diff

        if u in seg["seen"] and seg["seen"][u] == ts:
            self.dup += 1
            return False, False

        if u in seg["seen"] or diff < -10:
            self.segments.append({"raw": seq, "u": seq, "seen": {seq: ts}})
            return True, True

        seg["seen"][u] = ts
        if diff > 0:
            seg["raw"] = seq
            seg["u"] = u
        return True, False

    def mark_status(self, status: str, reason: Optional[str], age_ms: Optional[float], now: float) -> None:
        if status == "offline" and self.offline_since is None:
            self.offline_count += 1
            self.offline_since = now
            if age_ms is not None and reason != "startup_no_data":
                self.detect_latencies.append(float(age_ms) / 1000.0)
        elif status == "online" and self.offline_since is not None:
            self.offline_total += max(0.0, now - self.offline_since)
            self.offline_since = None

    def packet_counts(self) -> Tuple[int, int, int]:
        """(so goi phat, so goi nhan, mat lien tiep lon nhat), giong NodeStats.result() cua wsn_node.py."""
        tx = rx = gap_max = 0
        for seg in self.segments:
            got = sorted(seg["seen"])
            tx += got[-1] - got[0] + 1
            rx += len(got)
            gap_max = max([gap_max] + [b - a - 1 for a, b in zip(got, got[1:])])
        return tx, rx, gap_max

    @property
    def resets(self) -> int:
        return max(0, len(self.segments) - 1)

    def rtt_summary(self) -> dict:
        samples = len(self.rtt) + self.ack_lost
        return {
            "rtt_last": self.rtt_last,
            "rtt_avg_ms": mean(self.rtt),
            "rtt_max_ms": max(self.rtt) if self.rtt else None,
            "rtt_target": RTT_TARGET_BY_HOP.get(self.hop),
            "ack_lost": self.ack_lost,
            "ack_lost_pct": round(100.0 * self.ack_lost / samples, 2) if samples else None,
        }

    def offline_seconds(self, now: float) -> float:
        return self.offline_total + (now - self.offline_since if self.offline_since else 0.0)

    def compute(self, now: float, test: str = "") -> dict:
        node = TOPOLOGY_BY_ID.get(self.node_id)
        pdr_target = PDR_TARGET_BY_HOP.get(self.hop)
        tx, rx, gap_max = self.packet_counts()
        pdr = round(100.0 * rx / tx, 2) if tx else None
        rtt = self.rtt_summary()

        notes: List[str] = []
        if not tx:
            notes.append("chua nhan goi nao")
        if self.resets:
            notes.append(f"node reset {self.resets} lan")
        if 0 < tx < 100:
            notes.append("mau < 100 goi")
        if not self.rtt:
            notes.append("mat het ACK" if self.ack_lost else "chua do RTT")

        return {
            "node_id": self.node_id,
            "name": node.name if node else f"id{self.node_id}",
            "hop": self.hop,
            "tx": tx,
            "rx": rx,
            "lost": tx - rx,
            "dup": self.dup,
            "max_consecutive_loss": gap_max,
            "pdr_pct": pdr,
            "pdr_target": pdr_target,
            **rtt,
            "resets": self.resets,
            "offline_count": self.offline_count,
            "avg_detect_s": mean(self.detect_latencies, 2),
            "offline_total_s": round(self.offline_seconds(now), 1) if self.offline_count else 0.0,
            "verdict": verdict(test, pdr, pdr_target, rtt["rtt_avg_ms"], rtt["rtt_target"], self.ack_lost),
            "note": "; ".join(notes),
        }


def mean(values: List[float], digits: int = 1) -> Optional[float]:
    return round(sum(values) / len(values), digits) if values else None


def verdict(
    test: str,
    pdr: Optional[float],
    pdr_goal: Optional[float],
    rtt_avg: Optional[float],
    rtt_goal: Optional[float],
    ack_lost: int,
) -> str:
    """Ket luan nhu wsn_node.py; rieng T2, T3, T4 bat buoc phai co RTT moi duoc "DAT"."""
    if pdr is None:
        return "KHONG CO DU LIEU"
    if test == "T6":
        return "XEM THOI GIAN PHAT HIEN"
    if pdr_goal is None:
        return "THIEU SO HOP"
    if pdr < pdr_goal:
        return "KHONG DAT"
    if rtt_avg is not None:
        return "DAT" if rtt_avg <= rtt_goal else "KHONG DAT"
    if test in ("T2", "T3", "T4"):
        # Co doc cong node ma mat het ACK / khong co mau RTT nao
        return "KHONG DAT" if ack_lost else "DAT PDR, CHUA DO RTT"
    return "DAT"


class NetworkState:
    """Thread-safe container for live telemetry states, PDR counters, and recent alerts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.session_id = ""
        self.session_start = 0.0
        self.nodes: Dict[int, dict] = {}
        self.stats: Dict[int, NodeStats] = {}
        self.events: List[dict] = []
        self.test = ""  # ma bai do dang chay ("" = ngoai luc do)
        self.selected: List[int] = []  # node can thong ke; rong = moi node co du lieu
        self.reset_session()

    def _init_node_state(self, node_id: int) -> dict:
        nd = TOPOLOGY_BY_ID.get(node_id)
        return {
            "node_id": node_id,
            "name": nd.name if nd else f"id{node_id}",
            "parent_id": nd.parent_id if nd else None,
            "role": nd.role if nd else "unknown",
            "level": nd.level if nd else 1,
            "hop": nd.hop if nd else None,
            "temp_low_c": nd.temp_low_c if nd else None,
            "temp_high_c": nd.temp_high_c if nd else None,
            "color": nd.color if nd else "#94a3b8",
            "status": "unknown",  # unknown | online | offline
            "status_reason": None,
            "temp": None,
            "sensor_ok": None,
            "sensor_error_code": 0,
            "sensor_error": None,
            "vbat": None,
            "flags": 0,
            "alarm": False,
            "low_bat": False,
            "seq": None,
            "ts": None,
            "src_addr": None,
            "relay_cnt": 0,
            "rssi": None,  # chang cuoi N -> GW
            "lqi": None,
            "last_seen_epoch": None,
            "last_seen_time": None,
            "last_seen_age_ms": None,
        }

    def reset_session(self) -> dict:
        with self._lock:
            self.nodes = {n.id: self._init_node_state(n.id) for n in SENSOR_NODES}
        return self.begin_session(None, time.time())

    def begin_session(
        self, session_id: Optional[str], now: float, test: str = "", node_ids: Optional[List[int]] = None
    ) -> dict:
        """Dem lai tu dau. Giu trang thai node: gateway chi bao online/offline khi co thay doi."""
        with self._lock:
            self.session_start = now
            self.session_id = session_id or datetime.fromtimestamp(now).strftime("%Y%m%d_%H%M%S")
            self.test = test
            self.selected = list(node_ids or [])
            self.stats = {n.id: NodeStats(n.id, n.hop) for n in SENSOR_NODES}
            self.events = []
            return {"session_id": self.session_id, "session_start": self.session_start}

    def mark_link_lost(self) -> None:
        """Mat cong gateway (hoac tat gia lap): trang thai node khong con dang tin.

        Khi cong noi lai, node chi ONLINE sau khi co goi moi hoac gateway bao node_status.
        """
        with self._lock:
            for node in self.nodes.values():
                node["status"] = "unknown"
                node["status_reason"] = "gateway_lost"

    def _push_event(self, level: str, kind: str, node_id: int, name: str, message: str, pc_time: str, now: float) -> dict:
        evt = {
            "pc_time": pc_time,
            "pc_epoch": round(now, 3),
            "level": level,  # info | warn | error
            "kind": kind,  # status | alarm | sensor_error | reset
            "node_id": node_id,
            "name": name,
            "message": message,
        }
        self.events.insert(0, evt)
        if len(self.events) > 200:
            self.events = self.events[:200]
        return evt

    def apply_telemetry(self, msg: dict, now: float) -> Tuple[dict, List[dict]]:
        """Process a Gateway telemetry JSON message. Returns (normalized_row, generated_events)."""
        node_id = int(msg["node_id"])
        pc_time = datetime.fromtimestamp(now).isoformat(timespec="milliseconds")
        nd = TOPOLOGY_BY_ID.get(node_id)
        name = msg.get("name") or (nd.name if nd else f"id{node_id}")

        flags = int(msg.get("flags", 0) or 0)
        decoded = decode_flags(flags)
        sensor_ok = bool(msg.get("sensor_ok")) if "sensor_ok" in msg else (not decoded["sensor_err"])
        err_code = int(msg.get("sensor_error_code", decoded["sensor_err_code"]) or 0)
        err_name = msg.get("sensor_error")
        if not sensor_ok and not err_name:
            err_name = SENSOR_ERROR_NAMES.get(err_code, "UNKNOWN")
        if sensor_ok:
            err_code = 0
            err_name = None

        temp_val = msg.get("temp")
        temp = float(temp_val) if (sensor_ok and temp_val is not None) else None
        relay_cnt = int(msg.get("relay_cnt", decoded["relay_cnt"]) or 0)
        hop = msg.get("hop")
        if hop is None:
            hop = relay_cnt + 1 if "relay_cnt" in msg else (nd.hop if nd else 1)
        hop = int(hop)

        seq = msg.get("seq")
        seq_int = int(seq) if seq is not None else None
        ts = msg.get("ts")
        ts_int = int(ts) if ts is not None else None
        vbat = int(msg["vbat"]) if msg.get("vbat") is not None else None
        src_addr = msg.get("src_addr")
        dup = int(msg.get("dup", 0) or 0)
        # RSSI/LQI do GW do o chang cuoi N -> GW, khong phai link cua chinh node nguon
        rssi = int(msg["rssi"]) if msg.get("rssi") is not None else None
        lqi = int(msg["lqi"]) if msg.get("lqi") is not None else None

        generated_events: List[dict] = []

        with self._lock:
            if node_id not in self.nodes:
                self.nodes[node_id] = self._init_node_state(node_id)
            if node_id not in self.stats:
                self.stats[node_id] = NodeStats(node_id, hop)

            state = self.nodes[node_id]
            st = self.stats[node_id]
            prev_alarm = bool(state["alarm"])
            prev_sensor_ok = state["sensor_ok"]
            prev_status = state["status"]

            st.hop = hop
            reset_detected = False
            if seq_int is not None:
                is_new, reset_detected = st.add_seq(seq_int, ts_int)
                if not is_new:
                    dup = 1
            if prev_status != "online":
                st.mark_status("online", "packet_received", 0, now)

            # Chi dung bit ALARM cua firmware (da co xac nhan 2 lan vuot lien tiep va hysteresis 1 C)
            alarm = decoded["alarm"]

            state.update(
                {
                    "name": name,
                    "status": "online",
                    "status_reason": "packet_received",
                    "temp": temp,
                    "sensor_ok": sensor_ok,
                    "sensor_error_code": err_code,
                    "sensor_error": err_name,
                    "vbat": vbat,
                    "flags": flags,
                    "alarm": alarm,
                    "low_bat": decoded["low_bat"],
                    "seq": seq_int,
                    "ts": ts_int,
                    "src_addr": src_addr,
                    "relay_cnt": relay_cnt,
                    "hop": hop,
                    "rssi": rssi,
                    "lqi": lqi,
                    "last_seen_epoch": round(now, 3),
                    "last_seen_time": pc_time,
                    "last_seen_age_ms": 0,
                }
            )

            if reset_detected:
                generated_events.append(
                    self._push_event(
                        "warn",
                        "reset",
                        node_id,
                        name,
                        f"{name} reset bo dem SEQ (seq={seq_int})",
                        pc_time,
                        now,
                    )
                )

            if alarm and not prev_alarm:
                t_str = f"{temp:.1f}°C" if temp is not None else "N/A"
                generated_events.append(
                    self._push_event(
                        "error",
                        "alarm",
                        node_id,
                        name,
                        f"Canh bao nhiet do {name}: {t_str} ngoai nguong [{state['temp_low_c']}..{state['temp_high_c']}°C]",
                        pc_time,
                        now,
                    )
                )
            elif not alarm and prev_alarm:
                t_str = f"{temp:.1f}°C" if temp is not None else "N/A"
                generated_events.append(
                    self._push_event(
                        "info",
                        "alarm",
                        node_id,
                        name,
                        f"{name} da tro lai nguong an toan ({t_str})",
                        pc_time,
                        now,
                    )
                )

            if not sensor_ok and prev_sensor_ok is not False:
                generated_events.append(
                    self._push_event(
                        "error",
                        "sensor_error",
                        node_id,
                        name,
                        f"Loi cam bien DHT11 tren {name}: {err_name} (code={err_code})",
                        pc_time,
                        now,
                    )
                )
            elif sensor_ok and prev_sensor_ok is False:
                generated_events.append(
                    self._push_event(
                        "info",
                        "sensor_error",
                        node_id,
                        name,
                        f"Cam bien DHT11 tren {name} da hoat dong lai",
                        pc_time,
                        now,
                    )
                )

            row = {
                "session_id": self.session_id,
                "pc_time": pc_time,
                "pc_epoch": round(now, 3),
                "node_id": node_id,
                "name": name,
                "seq": seq_int,
                "ts": ts_int,
                "temp": temp,
                "sensor_ok": 1 if sensor_ok else 0,
                "sensor_error_code": err_code,
                "sensor_error": err_name,
                "vbat": vbat,
                "flags": flags,
                "alarm": 1 if alarm else 0,
                "low_bat": 1 if decoded["low_bat"] else 0,
                "src_addr": src_addr,
                "relay_cnt": relay_cnt,
                "hop": hop,
                "rssi": rssi,
                "lqi": lqi,
                "dup": dup,
                "path": get_path_to_gw(node_id),
            }
            return row, generated_events

    def apply_rtt(self, name: str, seq: int, rtt_ms: int, now: float) -> dict:
        """Mot mau RTT_CSV tu cong node. Tra ve dong cho bang rtt / rtt.csv."""
        node_id = NAME_TO_ID.get(name)
        with self._lock:
            if node_id in self.stats:
                self.stats[node_id].add_rtt(rtt_ms)
            return {
                "session_id": self.session_id,
                "pc_time": datetime.fromtimestamp(now).isoformat(timespec="milliseconds"),
                "pc_epoch": round(now, 3),
                "node_id": node_id,
                "node": TOPOLOGY_BY_ID[node_id].name if node_id is not None else name,
                "seq": seq,
                "rtt_ms": rtt_ms,
                "ack_lost": 1 if rtt_ms < 0 else 0,
            }

    def apply_node_status(self, msg: dict, now: float) -> Tuple[dict, dict]:
        """Process a Gateway node_status JSON message. Returns (status_row, event)."""
        node_id = int(msg["node_id"])
        pc_time = datetime.fromtimestamp(now).isoformat(timespec="milliseconds")
        nd = TOPOLOGY_BY_ID.get(node_id)
        name = msg.get("name") or (nd.name if nd else f"id{node_id}")
        status = str(msg.get("status", "unknown")).lower()
        reason = msg.get("reason")
        age_ms = msg.get("last_seen_age_ms")
        parent_id = msg.get("parent_id", nd.parent_id if nd else None)

        with self._lock:
            if node_id not in self.nodes:
                self.nodes[node_id] = self._init_node_state(node_id)
            if node_id not in self.stats:
                self.stats[node_id] = NodeStats(node_id, nd.hop if nd else None)

            state = self.nodes[node_id]
            state["name"] = name
            state["status"] = status
            state["status_reason"] = reason
            state["last_seen_age_ms"] = age_ms
            self.stats[node_id].mark_status(status, reason, age_ms, now)

            level = "info" if status == "online" else "error"
            msg_text = (
                f"{name} da ONLINE ({reason})"
                if status == "online"
                else f"{name} mat ket noi OFFLINE ({reason}"
                + (f", {round(age_ms / 1000.0, 1)}s)" if age_ms is not None else ")")
            )
            evt = self._push_event(level, "status", node_id, name, msg_text, pc_time, now)

            row = {
                "session_id": self.session_id,
                "pc_time": pc_time,
                "pc_epoch": round(now, 3),
                "node_id": node_id,
                "name": name,
                "parent_id": parent_id,
                "status": status,
                "reason": reason,
                "last_seen_age_ms": age_ms,
            }
            return row, evt

    def get_pdr_summary(self) -> List[dict]:
        with self._lock:
            now = time.time()
            # Order by topology order (N, N1, N2, N1.1, N2.1), then any extra unknown IDs
            known_order = [n.id for n in SENSOR_NODES]
            ids = [i for i in known_order if i in self.stats] + sorted(
                i for i in self.stats if i not in known_order
            )
            return [self.stats[i].compute(now, self.test) for i in ids]

    def get_snapshot(self) -> dict:
        with self._lock:
            now = time.time()
            known_order = [n.id for n in SENSOR_NODES]
            ids = [i for i in known_order if i in self.nodes] + sorted(
                i for i in self.nodes if i not in known_order
            )
            nodes_list = [dict(self.nodes[i]) for i in ids]
            pdr_list = [self.stats[i].compute(now, self.test) for i in ids if i in self.stats]
            return {
                "session_id": self.session_id,
                "session_start": self.session_start,
                "server_epoch": round(now, 3),
                "nodes": nodes_list,
                "pdr": pdr_list,
                "events": list(self.events[:80]),
            }
