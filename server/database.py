"""SQLite persistence and CSV export helpers for the WSN dashboard."""

from __future__ import annotations

import csv
import io
import os
import sqlite3
import threading
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

TELEMETRY_CSV_FIELDS = [
    "session_id",
    "pc_time",
    "pc_epoch",
    "node_id",
    "name",
    "seq",
    "ts",
    "temp",
    "sensor_ok",
    "sensor_error_code",
    "sensor_error",
    "vbat",
    "flags",
    "alarm",
    "low_bat",
    "src_addr",
    "relay_cnt",
    "hop",
    "rssi",
    "lqi",
    "dup",
]

# File telemetry.csv cua mot phien do va nut tai Telemetry CSV: them thong tin phien va RTT
SESSION_TELEMETRY_FIELDS = TELEMETRY_CSV_FIELDS + [
    "test",
    "scenario",
    "distance_m",
    "rtt_ms",
    "ack_lost",
]

RTT_FIELDS = [
    "session_id",
    "pc_time",
    "pc_epoch",
    "test",
    "scenario",
    "distance_m",
    "node_id",
    "node",
    "seq",
    "rtt_ms",
    "ack_lost",
]

NODE_STATUS_FIELDS = [
    "session_id",
    "pc_time",
    "pc_epoch",
    "node_id",
    "name",
    "parent_id",
    "status",
    "reason",
    "last_seen_age_ms",
]

# RSSI/LQI do gateway do o chang cuoi N -> GW (moi goi deu vao GW qua N)
EXTRA_TELEMETRY_COLUMNS = {"rssi": "INTEGER", "lqi": "INTEGER"}

SUMMARY_CSV_FIELDS = [
    "session_id",
    "node_id",
    "name",
    "hop",
    "tx",
    "rx",
    "lost",
    "dup",
    "max_consecutive_loss",
    "pdr_pct",
    "pdr_target",
    "rtt_avg_ms",
    "rtt_max_ms",
    "rtt_count",
    "rtt_target",
    "ack_lost",
    "ack_lost_pct",
    "resets",
    "offline_count",
    "avg_detect_s",
    "offline_total_s",
    "verdict",
    "note",
]


class WsnDatabase:
    """Thread-safe SQLite storage in WAL mode."""

    def __init__(self, db_path: str) -> None:
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, timeout=10, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    pc_time TEXT NOT NULL,
                    pc_epoch REAL NOT NULL,
                    node_id INTEGER NOT NULL,
                    name TEXT,
                    seq INTEGER,
                    ts INTEGER,
                    temp REAL,
                    sensor_ok INTEGER,
                    sensor_error_code INTEGER,
                    sensor_error TEXT,
                    vbat INTEGER,
                    flags INTEGER,
                    alarm INTEGER,
                    low_bat INTEGER,
                    src_addr TEXT,
                    relay_cnt INTEGER,
                    hop INTEGER,
                    dup INTEGER,
                    rssi INTEGER,
                    lqi INTEGER
                )
                """
            )
            # DB cu chua co cot rssi/lqi: them cot, giu nguyen du lieu
            have = {r[1] for r in cur.execute("PRAGMA table_info(telemetry)").fetchall()}
            for col, typ in EXTRA_TELEMETRY_COLUMNS.items():
                if col not in have:
                    cur.execute(f"ALTER TABLE telemetry ADD COLUMN {col} {typ}")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS node_status (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    pc_time TEXT NOT NULL,
                    pc_epoch REAL NOT NULL,
                    node_id INTEGER NOT NULL,
                    name TEXT,
                    parent_id INTEGER,
                    status TEXT,
                    reason TEXT,
                    last_seen_age_ms INTEGER
                )
                """
            )
            # RTT do node nguon in ra (RTT_CSV); -1 = mat ACK. Bang rieng, khong dung toi telemetry
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS rtt (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    pc_time TEXT NOT NULL,
                    pc_epoch REAL NOT NULL,
                    node_id INTEGER,
                    node TEXT,
                    seq INTEGER,
                    rtt_ms INTEGER
                )
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_rtt_session ON rtt(session_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_rtt_epoch ON rtt(pc_epoch)")
            # Moi phien do (nut "Bat dau do") mot dong; du lieu ngoai luc do khong co dong nao
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    test TEXT,
                    scenario TEXT,
                    distance_m TEXT,
                    start_epoch REAL,
                    end_epoch REAL
                )
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tel_epoch ON telemetry(pc_epoch)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tel_node_epoch ON telemetry(node_id, pc_epoch)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tel_session ON telemetry(session_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_status_epoch ON node_status(pc_epoch)")
            self._conn.commit()

    def insert_telemetry(self, row: dict) -> None:
        with self._lock:
            self._conn.execute(
                f"INSERT INTO telemetry ({', '.join(TELEMETRY_CSV_FIELDS)}) "
                f"VALUES ({', '.join('?' * len(TELEMETRY_CSV_FIELDS))})",
                [row.get(k) for k in TELEMETRY_CSV_FIELDS],
            )
            self._conn.commit()

    def insert_node_status(self, row: dict) -> None:
        cols = NODE_STATUS_FIELDS
        with self._lock:
            self._conn.execute(
                f"INSERT INTO node_status ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [row.get(k) for k in cols],
            )
            self._conn.commit()

    def insert_rtt(self, row: dict) -> None:
        cols = ["session_id", "pc_time", "pc_epoch", "node_id", "node", "seq", "rtt_ms"]
        with self._lock:
            self._conn.execute(
                f"INSERT INTO rtt ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [row.get(k) for k in cols],
            )
            self._conn.commit()

    def query_rtt_rows(
        self, since_epoch: Optional[float] = None, session_id: Optional[str] = None
    ) -> List[dict]:
        """RTT kem thong tin phien (test, scenario, distance_m)."""
        clauses, params = ["1=1"], []
        if since_epoch is not None:
            clauses.append("r.pc_epoch >= ?")
            params.append(since_epoch)
        if session_id:
            clauses.append("r.session_id = ?")
            params.append(session_id)
        with self._lock:
            rows = self._conn.execute(
                "SELECT r.*, s.test, s.scenario, s.distance_m FROM rtt r "
                f"LEFT JOIN sessions s ON s.session_id = r.session_id WHERE {' AND '.join(clauses)} ORDER BY r.id",
                params,
            ).fetchall()
        return [{**dict(r), "ack_lost": 1 if r["rtt_ms"] < 0 else 0} for r in rows]

    def query_status_rows(self, session_id: str) -> List[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM node_status WHERE session_id = ? ORDER BY id", (session_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def query_sessions(self) -> Dict[str, dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM sessions").fetchall()
        return {r["session_id"]: dict(r) for r in rows}

    def save_session(self, meta: dict) -> None:
        cols = ["session_id", "test", "scenario", "distance_m", "start_epoch", "end_epoch"]
        with self._lock:
            self._conn.execute(
                f"INSERT OR REPLACE INTO sessions ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [meta.get(k) for k in cols],
            )
            self._conn.commit()

    def query_history(
        self,
        node_id: Optional[int] = None,
        since_epoch: Optional[float] = None,
        session_id: Optional[str] = None,
        limit: int = 2000,
    ) -> List[dict]:
        clauses = ["sensor_ok = 1", "temp IS NOT NULL"]
        params: list = []
        if node_id is not None:
            clauses.append("node_id = ?")
            params.append(node_id)
        if since_epoch is not None:
            clauses.append("pc_epoch >= ?")
            params.append(since_epoch)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)

        where = " AND ".join(clauses)
        sql = (
            "SELECT pc_time, pc_epoch, node_id, name, seq, temp, alarm, hop, relay_cnt "
            f"FROM telemetry WHERE {where} ORDER BY pc_epoch DESC LIMIT ?"
        )
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        # Reverse to ascending chronological order for chart rendering
        return [dict(r) for r in reversed(rows)]

    def query_telemetry_rows(
        self,
        node_id: Optional[int] = None,
        since_epoch: Optional[float] = None,
        session_id: Optional[str] = None,
    ) -> List[dict]:
        clauses = ["1=1"]
        params: list = []
        if node_id is not None:
            clauses.append("node_id = ?")
            params.append(node_id)
        if since_epoch is not None:
            clauses.append("pc_epoch >= ?")
            params.append(since_epoch)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)

        sql = (
            f"SELECT {', '.join(TELEMETRY_CSV_FIELDS)} FROM telemetry "
            f"WHERE {' AND '.join(clauses)} ORDER BY id ASC"
        )
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


RTT_MATCH_WINDOW_S = 10.0


def merge_rtt(telemetry: List[dict], rtt: List[dict]) -> int:
    """Dien rtt_ms, ack_lost vao cac dong telemetry. Tra ve so mau RTT da ghep.

    Ghep theo (phien, node, seq) va gan nhau nhat trong 10 s: seq ve 0 khi node reset nen mot seq co
    the gap nhieu lan. RTT den truoc hay sau telemetry deu duoc. Moi mau RTT chi ghep mot dong; mau
    khong co telemetry (goi mat tren duong len) van nam trong rtt.csv / bang rtt.
    """
    by_key: Dict[Tuple, List[dict]] = defaultdict(list)
    for t in telemetry:
        t["rtt_ms"] = t["ack_lost"] = ""
        if str(t["dup"]) != "1" and t["seq"] not in (None, ""):
            by_key[(t["session_id"], int(t["node_id"]), int(t["seq"]))].append(t)

    pairs = []
    for i, r in enumerate(rtt):
        if r["node_id"] in (None, ""):
            continue
        for t in by_key.get((r["session_id"], int(r["node_id"]), int(r["seq"])), ()):
            gap = abs(float(t["pc_epoch"]) - float(r["pc_epoch"]))
            if gap <= RTT_MATCH_WINDOW_S:
                pairs.append((gap, i, t))
    pairs.sort(key=lambda p: (p[0], p[1]))
    used = set()
    for _, i, t in pairs:
        if i in used or t["rtt_ms"] != "":
            continue
        used.add(i)
        t["rtt_ms"] = int(rtt[i]["rtt_ms"])
        t["ack_lost"] = 1 if t["rtt_ms"] < 0 else 0
    return len(used)


def rows_to_csv_bytes(rows: Iterable[dict], fieldnames: List[str]) -> bytes:
    """Serialize rows into Excel-friendly UTF-8-SIG CSV bytes."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue().encode("utf-8-sig")
