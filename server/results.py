"""Ket thuc phien do: ghep RTT vao telemetry.csv, tao summary.csv, noi vao wsn_logs/tong_hop.csv.

Moi viec tinh lai tu file cua phien (hoac SQLite neu file thieu dong), nen chay lai bao nhieu lan
cung duoc: khi file dang mo trong Excel, hoac khi server bi tat dot ngot giua luc do.
"""

from __future__ import annotations

import csv
import io
import os
from datetime import datetime
from typing import Dict, List, Tuple

from tieu_chi import PDR_TARGET, ket_luan

from . import t6
from .database import NODE_STATUS_FIELDS, RTT_FIELDS, SESSION_TELEMETRY_FIELDS, WsnDatabase, merge_rtt
from .fileio import write_atomic
from .stats import NodeStats, mean, rtt_goal
from .topology import TOPOLOGY_BY_ID

TONG_HOP = "tong_hop.csv"

# Cac cot nhu summary.csv cua wsn_node.py, them ti_le_ack_mat_pct
SUMMARY_FIELDS = [
    "test", "scenario", "bat_dau", "thoi_gian_s", "node_id", "name", "hop",
    "khoang_cach_m", "so_goi_phat", "so_goi_nhan", "so_goi_mat", "so_goi_trung",
    "mat_lien_tiep_max", "pdr_pct", "pdr_muc_tieu", "rtt_tb_ms", "rtt_max_ms",
    "so_mau_rtt", "so_ack_mat", "rtt_muc_tieu_ms", "rssi_tb_dbm", "lqi_tb", "so_lan_offline",
    "phat_hien_mat_s", "thoi_gian_offline_s", "ket_qua", "ghi_chu", "ti_le_ack_mat_pct",
]


def _int(value):
    return None if value in (None, "") else int(value)


# ---------------- doc lai du lieu cua phien ----------------
def _valid(row: dict) -> bool:
    """Bo dong cuoi bi cat giua chung khi mat dien."""
    if None in row or any(v is None for v in row.values()):
        return False
    try:
        float(row["pc_epoch"])
        _int(row["node_id"]), _int(row["seq"] if "seq" in row else ""), _int(row.get("rtt_ms", ""))
        return True
    except ValueError:
        return False


def _read_csv(path: str, fields: List[str]) -> List[dict]:
    try:
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(line.replace("\0", "") for line in f)
            if not set(fields) <= set(reader.fieldnames or []):
                return []
            return [r for r in reader if _valid(r)]
    except FileNotFoundError:
        return []


def load_session(folder: str, meta: dict, db: WsnDatabase) -> Dict[str, Tuple[List[dict], bool]]:
    """{ten file: (cac dong, lay tu SQLite?)}. Ben nao du dong hon thi dung ben do."""
    sid = meta["session_id"]
    info = {k: meta[k] for k in ("test", "scenario", "distance_m")}
    out = {}
    for name, fields, from_db in (
        ("telemetry.csv", SESSION_TELEMETRY_FIELDS, lambda: db.query_telemetry_rows(session_id=sid)),
        ("rtt.csv", RTT_FIELDS, lambda: db.query_rtt_rows(session_id=sid)),
        ("node_status.csv", NODE_STATUS_FIELDS, lambda: db.query_status_rows(sid)),
    ):
        rows = _read_csv(os.path.join(folder, name), fields)
        db_rows = from_db()
        use_db = len(db_rows) > len(rows)
        out[name] = ([{**r, **info} for r in db_rows] if use_db else rows, use_db)
    return out


def _t6_marks(folder: str, meta: dict) -> List[dict]:
    """Cac moc bam nut T6: tu t6_moc.csv hoac session.json, ben nao du hon."""
    saved = meta.get("t6_moc") or []
    try:
        with open(os.path.join(folder, t6.MARK_FILE), newline="", encoding="utf-8-sig", errors="replace") as f:
            rows = [r for r in csv.DictReader(f) if None not in r.values()]
    except OSError:
        rows = []
    return rows if len(rows) > len(saved) else saved


# ---------------- tinh summary ----------------
def build_summary(meta: dict, telemetry: List[dict], rtt: List[dict], status: List[dict]) -> List[dict]:
    """Chay lai du lieu qua cung bo dem voi wsn_node.py. Tra ve mot dong moi node."""
    chosen = meta["node_ids"]
    end = float(meta["end_epoch"])
    stats: Dict[int, NodeStats] = {}
    rssi: Dict[int, List[int]] = {}
    lqi: Dict[int, List[int]] = {}

    def get(node_id):
        if node_id is None or (chosen and node_id not in chosen):
            return None
        if node_id not in stats:
            node = TOPOLOGY_BY_ID.get(node_id)
            stats[node_id] = NodeStats(node_id, node.hop if node else None)
            rssi[node_id], lqi[node_id] = [], []
        return stats[node_id]

    for node_id in chosen:
        get(node_id)
    for r in telemetry:
        node_id = _int(r["node_id"])
        st = get(node_id)
        if st is None or r["seq"] in (None, ""):
            continue
        st.hop = _int(r["hop"]) or st.hop
        is_new, _ = st.add_seq(int(r["seq"]), _int(r["ts"]))
        if is_new:
            for values, key in ((rssi[node_id], "rssi"), (lqi[node_id], "lqi")):
                if r[key] not in (None, ""):
                    values.append(int(r[key]))
    for r in rtt:
        st = get(_int(r["node_id"]))
        if st is not None:
            st.add_rtt(int(r["rtt_ms"]))
    # Offline: theo node_status cua gateway; goi telemetry moi cung ket thuc dot offline
    events = [(float(r["pc_epoch"]), 0, r) for r in status] + [
        (float(r["pc_epoch"]), 1, r) for r in telemetry
    ]
    for epoch, kind, r in sorted(events, key=lambda e: e[:2]):
        st = stats.get(_int(r["node_id"]))
        if st is None:
            continue
        if kind == 1:
            st.mark_status("online", "packet_received", 0, epoch)
        else:
            age = r["last_seen_age_ms"]
            st.mark_status(r["status"], r["reason"], None if age in (None, "") else float(age), epoch)

    rows = []
    for node_id, st in sorted(stats.items()):
        node = TOPOLOGY_BY_ID.get(node_id)
        tx, rx, gap = st.packet_counts()
        pdr = round(100 * rx / tx, 2) if tx else None
        r = st.rtt_summary()
        notes = []
        if not tx:
            notes.append("khong nhan duoc goi nao")
        if st.resets:
            notes.append(f"node reset {st.resets} lan, nen do lai")
        if 0 < tx < 100:
            notes.append("mau duoi 100 goi")
        if not st.rtt:
            notes.append("khong co RTT hop le (mat het ACK)" if st.ack_lost else "chua do RTT")
        if meta.get("period_s"):
            notes.append(f"chu ky {meta['period_s']} s, {'co' if meta.get('sleep') else 'khong'} deep sleep")
        if meta.get("interrupted"):
            notes.append("server tat dot ngot khi dang do")
        if meta.get("simulated"):
            notes.append("DU LIEU GIA LAP")
        one_hop = node is not None and node.hop == 1
        rows.append({
            "test": meta["test"], "scenario": meta["scenario"],
            "bat_dau": datetime.fromtimestamp(meta["start_epoch"]).isoformat(timespec="seconds"),
            "thoi_gian_s": round(end - meta["start_epoch"]),
            "node_id": node_id, "name": node.name if node else f"id{node_id}",
            "hop": st.hop, "khoang_cach_m": meta["distance_m"],
            "so_goi_phat": tx, "so_goi_nhan": rx, "so_goi_mat": tx - rx,
            "so_goi_trung": st.dup, "mat_lien_tiep_max": gap,
            "pdr_pct": pdr, "pdr_muc_tieu": PDR_TARGET.get(st.hop),
            "rtt_tb_ms": r["rtt_avg_ms"], "rtt_max_ms": r["rtt_max_ms"],
            "so_mau_rtt": r["rtt_count"], "so_ack_mat": st.ack_lost,
            "rtt_muc_tieu_ms": rtt_goal(meta["test"], st.hop),
            # RSSI/LQI la cua chang cuoi N -> GW: chi co nghia cho node 1 hop (N)
            "rssi_tb_dbm": mean(rssi[node_id]) if one_hop else None,
            "lqi_tb": mean(lqi[node_id]) if one_hop else None,
            "so_lan_offline": st.offline_count,
            "phat_hien_mat_s": mean(st.detect_latencies),
            "thoi_gian_offline_s": round(st.offline_seconds(end), 1) if st.offline_count else None,
            "ket_qua": ket_luan(meta["test"], st.hop, tx, rx, st.rtt),
            "ghi_chu": "; ".join(notes),
            "ti_le_ack_mat_pct": r["ack_lost_pct"],
        })
    return rows


# ---------------- ghi file ----------------
def write_csv(path: str, rows: List[dict], fields: List[str]) -> None:
    def write(f):
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    write_atomic(path, write)


def _row_key(row: dict) -> Tuple[str, ...]:
    return tuple(str(row.get(k) or "") for k in ("test", "scenario", "khoang_cach_m", "bat_dau", "node_id"))


def append_tong_hop(logs_dir: str, rows: List[dict]) -> None:
    """Noi them vao tong_hop.csv. File cu khac cot thi doi ten de giu lai. Khong ghi trung dong."""
    path = os.path.join(logs_dir, TONG_HOP)
    old: List[dict] = []
    ends_with_newline = True
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            text = f.read()
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if list(reader.fieldnames or []) == SUMMARY_FIELDS:
            old = list(reader)
            ends_with_newline = text.endswith("\n")
        else:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup, i = os.path.join(logs_dir, f"tong_hop_cu_{stamp}.csv"), 1
            while os.path.exists(backup):
                i += 1
                backup = os.path.join(logs_dir, f"tong_hop_cu_{stamp}_{i}.csv")
            os.rename(path, backup)
    have = {_row_key(r) for r in old}
    rows = [r for r in rows if _row_key(r) not in have]
    if not rows:
        return
    if not os.path.exists(path):
        write_csv(path, rows, SUMMARY_FIELDS)
        return
    with open(path, "a", newline="", encoding="utf-8") as f:
        if not ends_with_newline:
            f.write("\r\n")
        csv.DictWriter(f, fieldnames=SUMMARY_FIELDS).writerows(rows)
        f.flush()
        os.fsync(f.fileno())


def finalize(folder: str, logs_dir: str, meta: dict, db: WsnDatabase) -> List[dict]:
    """Lam not cac buoc chua xong, cap nhat meta (state, done_steps, errors). Tra ve cac dong summary."""
    errors: List[str] = []
    try:
        data = load_session(folder, meta, db)
    except OSError as exc:
        meta["errors"] = [f"Không đọc được file của phiên: {exc}"]
        return []
    telemetry, rtt, status = (data[n][0] for n in ("telemetry.csv", "rtt.csv", "node_status.csv"))
    if meta.get("end_epoch") is None:  # tat dot ngot: lay gio cua dong du lieu cuoi cung
        epochs = [float(r["pc_epoch"]) for r in telemetry + rtt + status]
        meta["end_epoch"] = max(epochs + [meta["start_epoch"]])
    merge_rtt(telemetry, rtt)
    summary = build_summary(meta, telemetry, rtt, status)

    def step(name: str, action) -> None:
        if name in meta["done_steps"]:
            return
        try:
            action()
            meta["done_steps"].append(name)
        except PermissionError:
            errors.append(f"Không ghi được {name}: file đang mở trong chương trình khác (Excel?). "
                          "Đóng file rồi bấm “Ghi lại”.")
        except OSError as exc:
            errors.append(f"Không ghi được {name}: {exc}")

    step("telemetry.csv", lambda: write_csv(
        os.path.join(folder, "telemetry.csv"), telemetry, SESSION_TELEMETRY_FIELDS))
    for name, fields in (("rtt.csv", RTT_FIELDS), ("node_status.csv", NODE_STATUS_FIELDS)):
        rows, from_db = data[name]
        if from_db:  # file thieu dong (mat dien, dia loi): ghi lai day du tu SQLite
            step(name, lambda rows=rows, name=name, fields=fields: write_csv(
                os.path.join(folder, name), rows, fields))
    marks = _t6_marks(folder, meta)
    if marks:
        meta["t6_ket_qua"] = t6.replay(marks, telemetry, status).rows(meta)
        step(t6.MARK_FILE, lambda: write_csv(os.path.join(folder, t6.MARK_FILE), marks, t6.MARK_FIELDS))
        step(t6.RESULT_FILE, lambda: write_csv(
            os.path.join(folder, t6.RESULT_FILE), meta["t6_ket_qua"], t6.RESULT_FIELDS))
    step("summary.csv", lambda: write_csv(os.path.join(folder, "summary.csv"), summary, SUMMARY_FIELDS))
    step(TONG_HOP, lambda: append_tong_hop(logs_dir, summary))
    meta["errors"] = errors
    meta["state"] = "pending" if errors else "done"
    return summary
