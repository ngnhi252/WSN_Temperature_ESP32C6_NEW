"""Phien do T1-T8: moi lan do mot thu muc wsn_logs/<test>/<test>_<kich ban>_<d>m_<ngay gio>/.

Trong luc do, moi dong duoc ghi va flush ngay, fsync moi giay, nen mat dien hay tat server
giua chung van con du lieu. session.json trong thu muc cho biet phien da ket thuc chua.
"""

from __future__ import annotations

import csv
import glob
import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple

from . import results, t6
from .database import NODE_STATUS_FIELDS, RTT_FIELDS, SESSION_TELEMETRY_FIELDS, WsnDatabase
from .fileio import write_atomic
from .topology import TOPOLOGY_BY_ID

log = logging.getLogger("wsn")

META_FILE = "session.json"
LIVE_CSV = {
    "telemetry.csv": SESSION_TELEMETRY_FIELDS,
    "rtt.csv": RTT_FIELDS,
    "node_status.csv": NODE_STATUS_FIELDS,
}


class MeasureError(RuntimeError):
    """Khong lam duoc yeu cau (thong bao hien thang len web)."""


def fmt_time(now: float) -> str:
    return datetime.fromtimestamp(now).isoformat(timespec="milliseconds")


def safe_name(text: str) -> str:
    """Bo ky tu khong dung duoc trong ten thu muc; giu chu co dau va dau cham (2.5m)."""
    return re.sub(r"[^\w\-.]+", "_", str(text)).strip("_. ")[:60]


def log_file_name(name: str) -> str:
    """N1.1 -> log_N1_1.txt (giong wsn_node.py)."""
    return f"log_{re.sub(r'[^\w\-]+', '_', name)}.txt"


def save_meta(folder: str, meta: dict) -> None:
    write_atomic(
        os.path.join(folder, META_FILE),
        lambda f: json.dump(meta, f, ensure_ascii=False, indent=2),
    )


class Recorder:
    """Cac file dang mo cua phien dang do."""

    def __init__(self, folder: str, meta: dict) -> None:
        self.folder = folder
        self.meta = meta
        self.error: Optional[str] = None
        self._lock = threading.Lock()
        self._files: Dict[str, object] = {}
        self._writers: Dict[str, csv.DictWriter] = {}
        self._dirty: set = set()
        # session.json truoc tien: co no thi lan mo server sau moi biet phien nay do dang
        save_meta(folder, meta)
        for name, fields in LIVE_CSV.items():
            f = open(os.path.join(folder, name), "x", newline="", encoding="utf-8-sig")
            self._files[name] = f
            self._writers[name] = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            self._writers[name].writeheader()
            f.flush()
            self._dirty.add(name)
        self.t6: Optional[t6.T6Tracker] = None
        if meta["test"] == "T6":
            self.t6 = t6.T6Tracker()
            meta["t6_moc"] = []

    def mark_t6(self, kind: str, relay_id: int, now: float) -> None:
        """Luu gio bam nut vao t6_moc.csv va session.json (de du phong khi file kia dang bi khoa)."""
        self.t6.on_mark(kind, relay_id, now)
        row = {
            "session_id": self.meta["session_id"], "lan": len(self.t6.cycles), "moc": kind,
            "relay_id": relay_id, "relay": TOPOLOGY_BY_ID[relay_id].name,
            "pc_time": fmt_time(now), "pc_epoch": now,
        }
        self.meta["t6_moc"].append(row)
        errors = []
        for name, write in (
            (META_FILE, lambda: save_meta(self.folder, self.meta)),
            (t6.MARK_FILE, lambda: results.write_csv(
                os.path.join(self.folder, t6.MARK_FILE), self.meta["t6_moc"], t6.MARK_FIELDS)),
        ):
            try:
                write()
            except OSError as exc:
                errors.append(f"Không ghi được {name}: {exc}")
                log.error("%s", errors[-1])
        if errors:
            self.error = "; ".join(errors) + ". Mốc T6 sẽ được ghi lại khi kết thúc đo."

    def _guard(self, name: str, write: Callable) -> None:
        with self._lock:
            try:
                write()
                self._files[name].flush()
                self._dirty.add(name)
            except (OSError, ValueError) as exc:
                self.error = f"Không ghi được {name}: {exc}. Dữ liệu vẫn được lưu trong SQLite."
                log.error("%s", self.error)

    def write_row(self, name: str, row: dict) -> None:
        full = {**row, **{k: self.meta[k] for k in ("test", "scenario", "distance_m")}}
        self._guard(name, lambda: self._writers[name].writerow(full))

    def log_raw(self, port_name: str, text: str, now: float) -> None:
        name = log_file_name(port_name)

        def write() -> None:
            if name not in self._files:
                self._files[name] = open(os.path.join(self.folder, name), "a", encoding="utf-8")
            self._files[name].write(f"{fmt_time(now)} {text}\n")

        self._guard(name, write)

    def sync(self) -> None:
        """Day du lieu xuong dia that (chong mat dien). Goi moi giay tu luong rieng."""
        with self._lock:
            files = [self._files[n] for n in self._dirty if n in self._files]
            self._dirty.clear()
        for f in files:
            try:
                os.fsync(f.fileno())
            except (OSError, ValueError):
                pass  # file vua dong

    def close(self) -> None:
        self.sync()
        with self._lock:
            for f in self._files.values():
                try:
                    f.close()
                except OSError as exc:
                    self.error = str(exc)
            self._files.clear()


class MeasureManager:
    """Bat dau / ket thuc phien do. ingest_lock giu cho moi dong du lieu thuoc dung mot phien."""

    def __init__(self, logs_dir: str, db: WsnDatabase, state, ingest_lock) -> None:
        self.logs_dir = os.path.abspath(logs_dir)
        self.db = db
        self.state = state
        self.ingest_lock = ingest_lock
        self.current: Optional[Recorder] = None
        self.last: Optional[dict] = None  # ket qua phien vua ket thuc, hien tren web
        self._stop_sync = threading.Event()
        self._sync_thread: Optional[threading.Thread] = None
        self._finalize_lock = threading.Lock()
        self._lock_file = None
        self.blocked: Optional[str] = None

    # ---- vong doi server ----
    def startup(self) -> None:
        if self._acquire_lock():
            self._recover()
        else:
            self.blocked = f"Đã có một dashboard khác đang dùng {self.logs_dir}. Hãy tắt bớt một cái rồi mới đo."
            log.error("%s", self.blocked)
        self._stop_sync.clear()
        self._sync_thread = threading.Thread(target=self._sync_loop, name="wsn-fsync", daemon=True)
        self._sync_thread.start()

    def shutdown(self) -> None:
        """Tat server khi dang do: tu ket thuc phien."""
        if self.current is not None:
            self.stop()
        self._stop_sync.set()
        if self._lock_file is not None:
            self._lock_file.close()  # dong file thi he dieu hanh tu nha khoa
            self._lock_file = None

    def _acquire_lock(self) -> bool:
        """Mot thu muc ket qua chi mot server dung, de server thu hai khong 'cuu' phien dang do."""
        os.makedirs(self.logs_dir, exist_ok=True)
        f = open(os.path.join(self.logs_dir, ".dashboard.lock"), "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._lock_file = f
        return True

    def _recover(self) -> None:
        """Lan truoc server tat dot ngot, hoac con file chua ghi duoc: lam not."""
        for folder, meta in self._scan():
            if meta["state"] == "done":
                continue
            if meta["state"] == "measuring":
                meta["interrupted"] = True
            try:
                self._finish(folder, meta)
                self.db.save_session(meta)
                log.warning("Phien %s: da hoan tat file con thieu (%s)", meta["session_id"], meta["state"])
            except Exception:  # mot thu muc hong khong duoc lam server khong mo len duoc
                log.exception("Khong hoan tat duoc phien %s", folder)

    def _sync_loop(self) -> None:
        while not self._stop_sync.wait(1.0):
            rec = self.current
            if rec is not None:
                rec.sync()

    # ---- bat dau / ket thuc ----
    def start(
        self,
        test: str,
        scenario: str,
        distance_m: Optional[float],
        node_ids: List[int],
        ports: Dict[str, str],
        simulated: bool,
        run_config: Optional[dict] = None,
    ) -> dict:
        scenario = " ".join(scenario.split())
        distance = "" if distance_m is None else f"{distance_m:g}"
        with self.ingest_lock:
            if self.blocked:
                raise MeasureError(self.blocked)
            if self.current is not None:
                raise MeasureError("Đang có một phiên đo chạy. Hãy kết thúc phiên đó trước.")
            try:
                folder, sid, now = self._make_folder(test, scenario, distance)
                meta = {
                    "app": "wsn-dashboard",
                    "session_id": sid,
                    "test": test,
                    "scenario": scenario,
                    "distance_m": distance,
                    "node_ids": sorted(node_ids),
                    "ports": ports,
                    "simulated": simulated,
                    "period_s": (run_config or {}).get("period_s"),  # None = gateway khong bao
                    "sleep": (run_config or {}).get("sleep"),
                    "start_epoch": round(now, 3),
                    "end_epoch": None,
                    "state": "measuring",  # measuring | pending (chua ghi xong) | done
                    "interrupted": False,
                    "done_steps": [],
                    "errors": [],
                }
                rec = Recorder(folder, meta)
            except OSError as exc:
                raise MeasureError(f"Không tạo được thư mục đo trong {self.logs_dir}: {exc}")
            self.db.save_session(meta)
            self.state.begin_session(sid, now, test=test, node_ids=node_ids)
            self.current = rec
            self.last = None
            for name, port in ports.items():
                rec.log_raw(name, f"### bat dau do {sid} ({port})", now)
        return self.status()

    def _make_folder(self, test: str, scenario: str, distance: str) -> Tuple[str, str, float]:
        for _ in range(5):
            now = time.time()
            stamp = datetime.fromtimestamp(now).strftime("%Y%m%d_%H%M%S")
            parts = [test, safe_name(scenario), f"{distance}m" if distance else "", stamp]
            sid = "_".join(p for p in parts if p)
            folder = os.path.join(self.logs_dir, test, sid)
            os.makedirs(os.path.dirname(folder), exist_ok=True)
            try:
                os.mkdir(folder)  # khong exist_ok: khong bao gio ghi de lan do cu
                return folder, sid, now
            except FileExistsError:
                time.sleep(1.0)  # hai lan do trong cung mot giay
        raise OSError("thư mục đã tồn tại")

    def stop(self) -> dict:
        with self.ingest_lock:
            rec = self.current
            if rec is None:
                raise MeasureError("Không có phiên đo nào đang chạy.")
            now = time.time()
            for name in rec.meta["ports"]:
                rec.log_raw(name, "### ket thuc do", now)
            self.current = None
            rec.close()
            # Du lieu sau luc nay thuoc phien nen (chi vao SQLite), khong lan vao phien do
            self.state.begin_session(None, now)
        meta = rec.meta
        meta["end_epoch"] = round(now, 3)
        meta["state"] = "pending"
        self.db.save_session(meta)
        summary = self._finish(rec.folder, meta)
        self.last = {**meta, "dir": rec.folder, "summary": summary}
        return self.status()

    def mark_t6(self, kind: str, relay_id: int) -> dict:
        """Nut "Vua rut nguon" / "Vua cam lai". Lan cam lai luon la cua relay vua rut."""
        with self.ingest_lock:
            rec = self.current
            if rec is None or rec.t6 is None:
                raise MeasureError("Chỉ dùng được khi đang đo bài T6.")
            if kind == t6.PLUG:
                if rec.t6.open_cycle is None:
                    raise MeasureError("Chưa bấm “Vừa rút nguồn”.")
                relay_id = rec.t6.open_cycle["relay_id"]
            rec.mark_t6(kind, relay_id, round(time.time(), 3))
        return self.status()

    def _finish(self, folder: str, meta: dict) -> List[dict]:
        """Ghep RTT, tao summary.csv, noi tong_hop.csv. Buoc nao loi thi phien o trang thai pending."""
        with self._finalize_lock:
            summary = results.finalize(folder, self.logs_dir, meta, self.db)
            try:
                save_meta(folder, meta)
            except OSError as exc:
                meta["errors"].append(f"Không ghi được {META_FILE}: {exc}")
            return summary

    def retry(self, sid: str) -> dict:
        """Nut "Ghi lai": lam lai cac buoc chua ghi duoc (vi du file dang mo trong Excel)."""
        if self.blocked:
            raise MeasureError(self.blocked)
        folder, meta = self.find(sid)
        if self.current is not None and self.current.meta["session_id"] == sid:
            raise MeasureError("Phiên này đang đo.")
        if meta["state"] != "done":
            summary = self._finish(folder, meta)
            if self.last and self.last["session_id"] == sid:
                self.last = {**meta, "dir": folder, "summary": summary}
        return self.status()

    # ---- cac phien da do (doc tu dia, nen khoi dong lai server van con) ----
    def _scan(self) -> List[Tuple[str, dict]]:
        found = []
        for path in glob.glob(os.path.join(glob.escape(self.logs_dir), "*", "*", META_FILE)):
            folder = os.path.dirname(path)
            try:
                with open(path, encoding="utf-8") as f:
                    meta = json.load(f)
                meta["session_id"] = os.path.basename(folder)
                float(meta["start_epoch"])
                if {"state", "test", "scenario", "distance_m", "node_ids", "done_steps"} <= set(meta):
                    found.append((folder, meta))
            except (OSError, ValueError, KeyError, TypeError):
                log.warning("Bo qua %s: khong doc duoc", path)
        return sorted(found, key=lambda x: x[1]["start_epoch"], reverse=True)

    def find(self, sid: str) -> Tuple[str, dict]:
        """Chi tra ve thu muc phien do that su nam trong wsn_logs."""
        root = os.path.realpath(self.logs_dir)
        for folder, meta in self._scan():
            if meta["session_id"] == sid and os.path.realpath(folder).startswith(root + os.sep):
                return folder, meta
        raise KeyError(sid)

    def files(self, folder: str) -> List[str]:
        """Cac file ket qua duoc phep tai ve."""
        fixed = ["summary.csv", t6.RESULT_FILE, t6.MARK_FILE, *LIVE_CSV]
        names = os.listdir(folder)
        return [n for n in fixed if n in names] + sorted(n for n in names if re.fullmatch(r"log_[\w\-]+\.txt", n))

    def sessions(self) -> List[dict]:
        keys = ("session_id", "test", "scenario", "distance_m", "start_epoch", "end_epoch",
                "state", "interrupted", "simulated", "errors")
        return [{**{k: m.get(k) for k in keys}, "dir": d, "files": self.files(d)} for d, m in self._scan()]

    # ---- du lieu vao ----
    def on_raw(self, name: str, text: str, now: float) -> None:
        if self.current is not None:
            self.current.log_raw(name, text, now)

    def on_row(self, file_name: str, row: dict) -> None:
        if self.current is not None:
            self.current.write_row(file_name, row)
            tracker = self.current.t6
            if tracker is not None and file_name == "telemetry.csv":
                tracker.on_packet(row["node_id"], row["pc_epoch"])
            elif tracker is not None and file_name == "node_status.csv":
                tracker.on_status(row["node_id"], row["status"], row["reason"], row["pc_epoch"])

    def status(self) -> dict:
        rec = self.current
        active = {**rec.meta, "dir": rec.folder, "write_error": rec.error} if rec else None
        if rec and rec.t6:
            cycle = rec.t6.open_cycle
            active["t6_ket_qua"] = rec.t6.rows(rec.meta)
            active["t6_dang_ngat"] = cycle["relay_id"] if cycle else None
        return {
            "active": active,
            "last": self.last,
            "logs_dir": self.logs_dir,
            "blocked": self.blocked,
        }
