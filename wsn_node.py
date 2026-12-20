import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime

try:
    import serial
except ImportError:
    serial = None

# Cau hinh danh sach cac node theo wsn_topology.h
NODES = {1: "N1", 2: "N2", 3: "N", 5: "N1_1", 6: "N2_1"}
# So hop theo cay GW <- N <- N1, N2 ; N1 <- N1_1 ; N2 <- N2_1
TOPO_HOP = {3: 1, 1: 2, 2: 2, 5: 3, 6: 3}
# Chi tieu theo so hop (doi tai day neu giang vien duyet so khac)
PDR_TARGET = {1: 95.0, 2: 90.0, 3: 90.0}
RTT_TARGET = {1: 300, 2: 500, 3: 600}

CSV_FIELDS = [
    "pc_time", "pc_epoch", "scenario", "node_id", "name", "seq", "ts", "temp",
    "sensor_ok", "sensor_error_code", "sensor_error", "vbat", "flags",
    "src_addr", "relay_cnt", "hop", "rtt_ms", "rssi", "lqi", "dup",
]

SUMMARY_FIELDS = [
    "test", "scenario", "bat_dau", "thoi_gian_s", "node_id", "name", "hop",
    "khoang_cach_m", "so_goi_phat", "so_goi_nhan", "so_goi_mat", "so_goi_trung",
    "mat_lien_tiep_max", "pdr_pct", "pdr_muc_tieu", "rtt_tb_ms", "rtt_max_ms",
    "rtt_muc_tieu_ms", "rssi_tb_dbm", "lqi_tb", "so_lan_offline",
    "phat_hien_mat_s", "thoi_gian_offline_s", "ket_qua", "ghi_chu",
]


def ask(label: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    return input(f"{label}{hint}: ").strip() or default


def fill_config(args):
    """Hoi nhung thong tin chua truyen qua dong lenh."""
    questions = [
        ("test", "Ma bai test (T2/T3/T4/T5/T6)", "T2"),
        ("scenario", "Ten kich ban (vd: gan, xa, xuyen_tuong)", "gan"),
        ("distance", "Khoang cach (m)", ""),
    ]
    for key, label, default in questions:
        if getattr(args, key) is None:
            setattr(args, key, ask(label, default))
    args.node_ids = [int(x) for x in (args.nodes or "").split(",") if x.strip()]


def safe(text: str) -> str:
    return re.sub(r"[^\w\-]+", "_", str(text)).strip("_")


class NodeStats:
    """Thong ke mot node trong mot lan do."""

    def __init__(self, hop):
        self.hop = hop
        self.segments = []  # moi lan node reset tao mot doan SEQ moi
        self.dup = 0
        self.rtt, self.rssi, self.lqi = [], [], []
        self.offline_count = 0
        self.offline_since = None
        self.offline_total = 0.0
        self.detect = []

    def add(self, seq: int, ts) -> bool:
        """Tra ve True neu la goi moi, False neu la goi trung."""
        if not self.segments:
            self.segments.append({"raw": seq, "u": seq, "seen": {seq: ts}})
            return True
        seg = self.segments[-1]
        # Hieu SEQ co dau, xu ly duoc quay vong 65535 -> 0
        diff = ((seq - seg["raw"] + 32768) % 65536) - 32768
        u = seg["u"] + diff
        if u in seg["seen"] and seg["seen"][u] == ts:
            self.dup += 1
            return False
        if u in seg["seen"] or diff < -10:  # SEQ quay lui: node da reset
            self.segments.append({"raw": seq, "u": seq, "seen": {seq: ts}})
            return True
        seg["seen"][u] = ts
        if diff > 0:
            seg["raw"], seg["u"] = seq, u
        return True

    def result(self, expected: int):
        """Tra ve (so phat, so nhan, mat lien tiep lon nhat, ghi chu)."""
        if not self.segments:
            return 0, 0, 0, "khong nhan duoc goi nao"
        tx = rx = gap_max = 0
        notes = []
        resets = len(self.segments) - 1
        for seg in self.segments:
            first, last = min(seg["seen"]), max(seg["seen"])
            # Chi cat cua so N goi khi node da gui du N va khong bi reset
            if expected and resets == 0 and last >= first + expected - 1:
                last = first + expected - 1
            got = sorted(u for u in seg["seen"] if u <= last)
            tx += last - first + 1
            rx += len(got)
            gaps = [b - a - 1 for a, b in zip(got, got[1:] + [last + 1])]
            gap_max = max([gap_max] + gaps)
        if resets:
            notes.append(f"node reset {resets} lan, nen do lai")
        if expected and tx < expected:
            notes.append(f"chua du {expected} goi")
        return tx, rx, gap_max, "; ".join(notes)


class Run:
    """Mot lan do = mot thu muc rieng."""

    def __init__(self, args):
        self.args = args
        self.start = time.time()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        parts = [args.test, args.scenario,
                 f"{args.distance}m" if args.distance else "", stamp]
        self.name = "_".join(safe(p) for p in parts if p)
        self.dir = os.path.join(args.out, self.name)
        os.makedirs(self.dir, exist_ok=True)
        self.files, self.writers = {}, {}
        self.stats = {i: NodeStats(TOPO_HOP.get(i)) for i in args.node_ids}

        with open(os.path.join(self.dir, "config.json"), "w", encoding="utf-8") as f:
            json.dump(vars(args), f, ensure_ascii=False, indent=2)

        self.conn = sqlite3.connect(os.path.join(self.dir, "wsn_data.db"), timeout=10)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(
            f"CREATE TABLE IF NOT EXISTS telemetry ({', '.join(CSV_FIELDS)})")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS node_status "
            "(pc_time, node_id, name, parent_id, status, reason, last_seen_age_ms)")

    def write_csv(self, key: str, row: dict):
        if key not in self.writers:
            path = os.path.join(self.dir, f"{key}.csv")
            f = open(path, "a", newline="", encoding="utf-8-sig")
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            w.writeheader()
            self.files[key], self.writers[key] = f, w
        self.writers[key].writerow(row)
        self.files[key].flush()

    def handle(self, msg: dict, now: float):
        node_id = msg.get("node_id")
        msg_type = msg.get("type")
        if node_id is None or msg_type not in ("telemetry", "node_status"):
            return
        name = msg.get("name") or NODES.get(node_id, f"id{node_id}")
        pc_time = datetime.fromtimestamp(now).isoformat(timespec="milliseconds")
        stats = self.stats.get(node_id)
        # Khong chon --nodes: them node ngay khi nhan goi du lieu dau tien
        if stats is None and msg_type == "telemetry" and not self.args.node_ids:
            stats = self.stats[node_id] = NodeStats(TOPO_HOP.get(node_id))
            print(f"[NODE] Phat hien {name} (id={node_id})")

        if msg_type == "node_status":
            status = str(msg.get("status"))
            age = msg.get("last_seen_age_ms")
            self.conn.execute(
                "INSERT INTO node_status VALUES (?,?,?,?,?,?,?)",
                (pc_time, node_id, name, msg.get("parent_id"), status,
                 msg.get("reason"), age))
            self.conn.commit()
            if stats and status == "offline" and stats.offline_since is None:
                stats.offline_count += 1
                stats.offline_since = now
                if age is not None and msg.get("reason") != "startup_no_data":
                    stats.detect.append(age / 1000)
            elif stats and status == "online" and stats.offline_since:
                stats.offline_total += now - stats.offline_since
                stats.offline_since = None
            print(f"[STATUS] {pc_time} | {name} -> {status.upper()} ({msg.get('reason')})")
            return

        ok = 1 if msg.get("sensor_ok") else 0
        row = {k: msg.get(k) for k in CSV_FIELDS}
        row.update({
            "pc_time": pc_time,
            "pc_epoch": round(now, 3),
            "scenario": self.args.scenario,
            "name": name,
            "temp": msg.get("temp") if ok else None,
            "sensor_ok": ok,
            "hop": msg.get("hop") or TOPO_HOP.get(node_id),
            "rtt_ms": msg.get("rtt_ms"),
            "dup": int(msg.get("dup", 0)),
        })

        if stats and row["seq"] is not None:
            stats.hop = row["hop"]
            if stats.add(int(row["seq"]), row["ts"]):
                for values, key in ((stats.rtt, "rtt_ms"), (stats.rssi, "rssi"),
                                    (stats.lqi, "lqi")):
                    if row[key] is not None:
                        values.append(row[key])
            else:
                row["dup"] = 1

        self.write_csv("all_nodes", row)
        self.write_csv(f"node_{node_id}_{safe(name)}", row)
        self.conn.execute(
            f"INSERT INTO telemetry VALUES ({','.join('?' * len(CSV_FIELDS))})",
            [row[k] for k in CSV_FIELDS])
        self.conn.commit()

        count = ""
        if stats and stats.segments:
            _, rx, _, _ = stats.result(self.args.expected)
            count = f" | nhan {rx}" + (f"/{self.args.expected}" if self.args.expected else "")
        print(f"[DATA] {pc_time} | {name} | seq={row['seq']} | temp={row['temp']} | "
              f"hop={row['hop']} | dup={row['dup']}{count}")

    def summary(self):
        a, now = self.args, time.time()

        def avg(values):
            return round(sum(values) / len(values), 1) if values else ""

        rows = []
        for node_id, s in sorted(self.stats.items()):
            tx, rx, gap, note = s.result(a.expected)
            pdr = round(100 * rx / tx, 2) if tx else ""
            if 0 < tx < 100:
                note = "; ".join(x for x in (note, "mau duoi 100 goi") if x)
            pdr_goal = PDR_TARGET.get(s.hop, "")
            rtt_goal = RTT_TARGET.get(s.hop, "")
            rtt_avg = avg(s.rtt)

            if not tx:
                verdict = "KHONG CO DU LIEU"
            elif a.test.upper() == "T6":
                verdict = "XEM THOI GIAN PHAT HIEN"
            elif a.expected and tx < a.expected:
                verdict = "CHUA DU MAU"
            elif pdr_goal == "":
                verdict = "THIEU SO HOP"
            else:
                passed = pdr >= pdr_goal and (rtt_avg == "" or rtt_avg <= rtt_goal)
                verdict = "DAT" if passed else "KHONG DAT"

            offline = s.offline_total + (now - s.offline_since if s.offline_since else 0)
            rows.append({
                "test": a.test, "scenario": a.scenario,
                "bat_dau": datetime.fromtimestamp(self.start).isoformat(timespec="seconds"),
                "thoi_gian_s": round(now - self.start),
                "node_id": node_id, "name": NODES.get(node_id, f"id{node_id}"),
                "hop": s.hop, "khoang_cach_m": a.distance,
                "so_goi_phat": tx, "so_goi_nhan": rx, "so_goi_mat": tx - rx,
                "so_goi_trung": s.dup, "mat_lien_tiep_max": gap,
                "pdr_pct": pdr, "pdr_muc_tieu": pdr_goal,
                "rtt_tb_ms": rtt_avg, "rtt_max_ms": max(s.rtt) if s.rtt else "",
                "rtt_muc_tieu_ms": rtt_goal,
                "rssi_tb_dbm": avg(s.rssi), "lqi_tb": avg(s.lqi),
                "so_lan_offline": s.offline_count,
                "phat_hien_mat_s": avg(s.detect),
                "thoi_gian_offline_s": round(offline, 1) if s.offline_count else "",
                "ket_qua": verdict, "ghi_chu": note,
            })
        return rows

    def close(self):
        rows = self.summary()
        # summary.csv cua lan do nay + tong_hop.csv gom moi kich ban
        for path, mode in ((os.path.join(self.dir, "summary.csv"), "w"),
                           (os.path.join(self.args.out, "tong_hop.csv"), "a")):
            new = mode == "w" or not os.path.exists(path)
            try:
                with open(path, mode, newline="",
                          encoding="utf-8-sig" if new else "utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)
                    if new:
                        w.writeheader()
                    w.writerows(rows)
            except PermissionError:
                print(f"[LOI] Khong ghi duoc {path}. Hay dong file trong Excel.")

        print(f"\n===== KET QUA {self.name} =====")
        if not rows:
            print("Khong nhan duoc goi nao. Kiem tra nguon node, gateway va cong COM.")
        for r in rows:
            print(f"{r['name']:5} hop={r['hop']} | nhan {r['so_goi_nhan']}/{r['so_goi_phat']} "
                  f"| PDR={r['pdr_pct']}% | trung={r['so_goi_trung']} | {r['ket_qua']} "
                  f"{r['ghi_chu']}")

        for f in self.files.values():
            f.close()
        self.conn.close()


def run_logger(args):
    run = Run(args)
    print(f"[INFO] Luu vao: {os.path.abspath(run.dir)}")
    try:
        while True:
            try:
                ser = serial.Serial()
                ser.port, ser.baudrate, ser.timeout = args.port, args.baud, 1
                ser.dtr = False
                ser.rts = False
                ser.open()
                print(f"[OK] Da ket noi {args.port}. Nhan Ctrl+C de ket thuc va tinh ket qua.")
                with ser:
                    ser.reset_input_buffer()  # bo du lieu cu cua kich ban truoc
                    while True:
                        line = ser.readline().decode("utf-8", errors="replace").strip()
                        idx = line.find("{")
                        if idx < 0:
                            continue
                        try:
                            msg = json.loads(line[idx:])
                        except json.JSONDecodeError:
                            continue
                        run.handle(msg, time.time())
            except serial.SerialException as e:
                print(f"[WARN] Mat ket noi {args.port} ({e}). Thu lai sau 2 giay...")
                time.sleep(2)
    except KeyboardInterrupt:
        print("\n[STOP] Ket thuc lan do.")
    finally:
        run.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Ghi log va tinh PDR cho WSN theo kich ban")
    p.add_argument("--port", required=True, help="Cong COM cua Gateway")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--out", default="wsn_logs", help="Thu muc goc luu ket qua")
    for flag in ("--test", "--scenario", "--distance"):
        p.add_argument(flag, help="Bo trong thi chuong trinh se hoi")
    p.add_argument("--expected", type=int, default=0,
                   help="Tuy chon. 0 = khong gioi han, tinh den luc bam Ctrl+C")
    p.add_argument("--nodes", help="vd: 1,3. Bo trong: tu nhan node dang gui du lieu")
    cli = p.parse_args()
    if serial is None:
        print("Loi: Chua cai pyserial. Chay: pip install pyserial")
        sys.exit(1)
    fill_config(cli)
    run_logger(cli)