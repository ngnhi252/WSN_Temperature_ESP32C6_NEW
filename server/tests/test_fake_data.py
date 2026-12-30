"""Kiem tra dashboard bang du lieu gia, khong can mach.

Chay tu thu muc goc:  server\\.venv\\Scripts\\python -m unittest server.tests.test_fake_data -v

Server va wsn_node.py chay that; chi serial.Serial bi thay bang cong gia, hai ben nhan cung cac dong.
"""

import argparse
import contextlib
import csv
import ctypes
import json
import os
import queue
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import serial
import uvicorn

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import wsn_node  # noqa: E402

from server import results  # noqa: E402
from server.app import create_app  # noqa: E402
from server.ingest import SerialPortReader  # noqa: E402
from server.stats import NetworkState  # noqa: E402
from server.topology import SENSOR_NODES  # noqa: E402

STOP = object()


class FakeSerial:
    """Thay serial.Serial: moi ten cong la mot hang doi dong chu."""

    lines: dict = {}
    unplugged: set = set()
    opened: list = []

    def __init__(self):
        self.port = self.baudrate = self.timeout = None
        self.dtr = self.rts = True
        self.is_open = False

    def open(self):
        if self.port in self.unplugged:
            raise serial.SerialException(f"could not open port {self.port}")
        self.opened.append((self.port, self.dtr, self.rts))
        self.is_open = True

    def reset_input_buffer(self):
        pass

    def readline(self):
        if self.port in self.unplugged:
            raise serial.SerialException("ClearCommError failed")
        try:
            item = self.lines.setdefault(self.port, queue.Queue()).get(timeout=0.02)
        except queue.Empty:
            return b""
        if item is STOP:
            raise KeyboardInterrupt
        return item

    def close(self):
        self.is_open = False

    __enter__ = lambda self: self
    __exit__ = lambda self, *a: self.close()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(url, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
    return json.loads(raw) if r.headers["Content-Type"].startswith("application/json") else raw.decode("utf-8-sig")


def http_error(url, body=None, headers=None):
    try:
        http(url, body, headers)
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code
    return None


def wait_until(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("het thoi gian cho")


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def tel(node_id, seq, ts, **kw):
    hop = {3: 1, 1: 2, 2: 2, 5: 3, 6: 3}[node_id]
    name = {3: "N", 1: "N1", 2: "N2", 5: "N1.1", 6: "N2.1"}[node_id]
    return json.dumps({
        "type": "telemetry", "node_id": node_id, "name": name, "seq": seq, "ts": ts, "temp": 24.0,
        "sensor_ok": True, "sensor_error_code": 0, "sensor_error": None, "vbat": 0, "flags": (hop - 1) << 6,
        "src_addr": "0x923C", "relay_cnt": hop - 1, "hop": hop, "rssi": -60 - seq % 7, "lqi": 80 + seq % 5,
        "dup": 0, **kw})


def node_status(node_id, name, status, reason, age):
    return json.dumps({"type": "node_status", "node_id": node_id, "name": name, "parent_id": 3,
                       "status": status, "reason": reason, "last_seen_age_ms": age})


class Server:
    """Dashboard that, chay uvicorn trong mot luong."""

    def __init__(self, base):
        self.logs, self.db = os.path.join(base, "wsn_logs"), os.path.join(base, "db", "x.db")
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        app = create_app(db_path=self.db, logs_dir=self.logs)
        self.srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error"))
        self.thread = threading.Thread(target=self.srv.run, daemon=True)
        self.thread.start()
        wait_until(lambda: self.srv.started)

    def stop(self):
        self.srv.should_exit = True
        self.thread.join(15)

    def get(self, path):
        return http(self.url + path)

    def post(self, path, body=None):
        return http(self.url + path, body or {})

    def start(self, **kw):
        return self.post("/api/measure/start", kw)["measure"]["active"]

    def finish(self):
        return self.post("/api/measure/stop")["measure"]["last"]

    def pdr(self, node_id):
        return next(r for r in self.get("/api/pdr")["rows"] if r["node_id"] == node_id)


class FakeCase(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="wsn_test_")
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        FakeSerial.lines, FakeSerial.unplugged, FakeSerial.opened = {}, set(), []
        for p in (mock.patch.object(serial, "Serial", FakeSerial), mock.patch.object(SerialPortReader, "RETRY_S", 0.1)):
            p.start()
            self.addCleanup(p.stop)
        self.s = Server(self.base)
        self.addCleanup(lambda: self.s.stop())
        self.sent = 0

    def feed(self, port, text, copies=("",)):
        """copies: ten cong con di kem, vd ('', '_B') de wsn_node.py nhan cung dong."""
        for c in copies:
            FakeSerial.lines.setdefault(port + c, queue.Queue()).put(text.encode() + b"\r\n")

    def connect(self, **ports):
        self.s.post("/api/ports/connect", {"ports": ports})
        wait_until(lambda: all(self.readers()[n]["state"] == "connected" for n in ports))

    def readers(self):
        return self.s.get("/api/serial/ports")["ports_status"]["readers"]

    def drained(self, *names):
        """Cho server doc het hang doi."""
        wait_until(lambda: all(q.empty() for p, q in FakeSerial.lines.items() if not p.endswith("_B")))
        time.sleep(0.15)


class TestKetLuan(unittest.TestCase):
    """ket_qua tren web va trong summary.csv deu la ket_luan() cua tieu_chi.py."""

    def both(self, test, packets, rtts, node_id=1):
        """(dong summary.csv, dong bang tren web) cua cung mot du lieu."""
        name = {3: "N", 1: "N1"}[node_id]
        state, now = NetworkState(), 1000.0
        state.begin_session("x", now, test=test)
        telemetry, rtt = [], []
        for i in range(packets):
            telemetry.append(state.apply_telemetry(json.loads(tel(node_id, i, i)), now + i)[0])
        for i, ms in enumerate(rtts):
            rtt.append(state.apply_rtt(name, i, ms, now + i))
        meta = {"test": test, "scenario": "", "distance_m": "", "node_ids": [node_id],
                "start_epoch": now, "end_epoch": now + packets}
        row, = results.build_summary(meta, telemetry, rtt, [])
        live = next(r for r in state.get_pdr_summary() if r["node_id"] == node_id)
        self.assertEqual((live["verdict"], live["rtt_avg_ms"], live["rtt_count"], live["ack_lost"], live["rtt_target"]),
                         (row["ket_qua"], row["rtt_tb_ms"], row["so_mau_rtt"], row["so_ack_mat"], row["rtt_muc_tieu_ms"]))
        return row

    def test_theo_bao_cao(self):
        few = [100, 110, 120, 120] + [-1] * 92  # nhu N1 trong phien T8_1_20261230_121826
        r = self.both("T8", 96, few)
        self.assertEqual((r["ket_qua"], r["rtt_tb_ms"], r["so_mau_rtt"], r["so_ack_mat"]),
                         ("XEM TIEU CHI RIENG", 112.5, 4, 92))
        self.assertEqual(self.both("T3", 96, few)["ket_qua"], "CHUA DU MAU (96/100)")
        self.assertEqual(self.both("T3", 120, few[:4])["ket_qua"], "DAT PDR, CHUA DU MAU RTT (4/100)")
        self.assertEqual(self.both("T3", 120, [500] * 100)["ket_qua"], "DAT")
        self.assertEqual(self.both("T3", 120, [501] * 100 + [-1] * 50)["ket_qua"], "KHONG DAT")
        # mat het ACK: khong co RTT trung binh, khong tinh -1
        r = self.both("T2", 120, [-1] * 120, node_id=3)
        self.assertEqual((r["rtt_tb_ms"], r["so_mau_rtt"], r["so_ack_mat"], r["ket_qua"]),
                         (None, 0, 120, "DAT PDR, CHUA DU MAU RTT (0/100)"))
        for t in range(1, 9):  # muc tieu RTT chi co o T2, T3
            self.assertEqual(self.both(f"T{t}", 5, [30])["rtt_muc_tieu_ms"], 500 if t in (2, 3) else None)


class TestNguong(unittest.TestCase):
    def test_giong_firmware(self):
        with open(os.path.join(ROOT, "components", "wsn_topology", "wsn_topology.c"), encoding="utf-8") as f:
            text = f.read()
        firmware = {}
        for name, low, high in re.findall(r'"(N[\d.]*)",\s*(-?[\d.]+)f,\s*(-?[\d.]+)f', text):
            firmware[name] = (float(low), float(high))
        self.assertEqual(firmware, {"N": (18, 40), "N1": (18, 30), "N1.1": (18, 26), "N2": (0, 35), "N2.1": (0, 45)})
        self.assertEqual({n.name: (n.temp_low_c, n.temp_high_c) for n in SENSOR_NODES}, firmware)

    def test_alarm_chi_theo_bit_firmware(self):
        state = NetworkState()
        row, events = state.apply_telemetry(json.loads(tel(2, 0, 0, temp=50.0)), 1000.0)
        self.assertEqual((row["alarm"], events, row["src_addr"]), (0, [], "0x923C"))
        row, events = state.apply_telemetry(json.loads(tel(2, 1, 1, temp=36.0, flags=(1 << 6) | 4)), 1005.0)
        self.assertEqual((row["alarm"], events[0]["kind"]), (1, "alarm"))
        self.assertTrue(events[0]["message"].endswith("ngoai nguong ≤ 35°C"), events[0]["message"])


class TestSoVoiWsnNode(FakeCase):
    """PDR, RTT, RSSI, offline phai khop wsn_node.py tren cung du lieu."""

    def test_khop(self):
        both = ("", "_B")
        ports = {"GW": "GW", "N": "PN", "N1": "P1", "N1.1": "P5"}
        self.connect(**ports)
        args = argparse.Namespace(
            port="GW_B", baud=115200, out=os.path.join(self.base, "wsn_node"), test="T3", scenario="gia", distance="5",
            nodes=None, node_ids=[], expected=0, node_ports="",
            node_port_list=[(n, p + "_B") for n, p in ports.items() if n != "GW"])
        ref = threading.Thread(target=wsn_node.run_logger, args=(args,), daemon=True)
        with mock.patch("builtins.print"):
            act = self.s.start(test="T3", scenario="gia", distance_m=5)
            ref.start()
            wait_until(lambda: sum(p.endswith("_B") for p, *_ in FakeSerial.opened) == 4)

            gw = lambda text: self.feed("GW", text, both)
            # N: 120 goi, mat 3 goi lien tiep (40-42), RTT hop le, goi 50 mat ACK
            for i in range(120):
                if i not in (40, 41, 42):
                    gw(tel(3, i, 1000 + i))
                self.feed("PN", f"RTT_CSV,N,{i},{-1 if i in (40, 41, 42, 50) else 30 + i % 9}", both)
            gw(tel(3, 119, 1119, dup=1))  # goi trung
            # N1: seq quay vong 65535 -> 0, sau do node reset seq ve 0; mat het ACK
            for i in range(65530, 65546):
                gw(tel(1, i % 65536, i))
            for i in range(0, 12):
                gw(tel(1, i, 50 + i))
                self.feed("P1", f"RTT_CSV,N1,{i},-1", both)
            # N2: khong cam cong node
            for i in range(20):
                gw(tel(2, i, i))
            # N1.1: RTT den TRUOC telemetry
            for i in range(10):
                self.feed("P5", "I (123) log binh thuong", both)
                self.feed("P5", f"RTT_CSV,N1.1,{i},{90 + i}", both)
            self.drained()
            for i in range(10):
                if i != 4:
                    gw(tel(5, i, 7 + i))
            # N1 mat 0,6 s roi co lai
            gw(node_status(1, "N1", "offline", "data_timeout", 20012))
            gw("dong rac {khong phai json")
            self.drained()
            time.sleep(0.6)
            gw(node_status(1, "N1", "online", "packet_received", 0))
            gw(tel(1, 12, 99))
            self.drained()
            wait_until(lambda: all(q.empty() for q in FakeSerial.lines.values()))
            time.sleep(0.2)
            live = {r["node_id"]: r for r in self.s.get("/api/pdr")["rows"]}
            last = self.s.finish()
            FakeSerial.lines["GW_B"].put(STOP)
            ref.join(10)

        ref_dir = os.path.join(args.out, os.listdir(args.out)[0] if os.path.isdir(
            os.path.join(args.out, os.listdir(args.out)[0])) else os.listdir(args.out)[1])
        theirs = {r["node_id"]: r for r in read_csv(os.path.join(ref_dir, "summary.csv"))}
        mine = {r["node_id"]: r for r in read_csv(os.path.join(act["dir"], "summary.csv"))}
        self.assertEqual(set(mine), {"1", "2", "3", "5"})
        self.assertEqual(set(mine), set(theirs))
        same = [c for c in wsn_node.SUMMARY_FIELDS
                if c not in ("bat_dau", "thoi_gian_s", "name", "ghi_chu", "thoi_gian_offline_s")]
        for nid in mine:
            with self.subTest(node=nid):
                self.assertEqual({c: mine[nid][c] for c in same}, {c: theirs[nid][c] for c in same})
        self.assertAlmostEqual(float(mine["1"]["thoi_gian_offline_s"]), float(theirs["1"]["thoi_gian_offline_s"]), delta=0.11)
        # so tren web = so trong summary.csv
        for nid, r in mine.items():
            self.assertEqual(float(r["pdr_pct"]), live[int(nid)]["pdr_pct"])
            self.assertEqual(r["rtt_tb_ms"], str(live[int(nid)]["rtt_avg_ms"] or ""))
        # gia tri tinh tay
        self.assertEqual((mine["3"]["so_goi_phat"], mine["3"]["so_goi_nhan"], mine["3"]["pdr_pct"]), ("120", "117", "97.5"))
        self.assertEqual((mine["3"]["so_ack_mat"], mine["3"]["ti_le_ack_mat_pct"]), ("4", "3.33"))
        self.assertIn("node reset", mine["1"]["ghi_chu"])
        # ket luan T3
        self.assertEqual([mine[n]["ket_qua"] for n in ("3", "1", "2", "5")],
                         ["DAT", "CHUA DU MAU (29/100)", "CHUA DU MAU (20/100)", "CHUA DU MAU (10/100)"])
        # RSSI chi co o N
        self.assertTrue(mine["3"]["rssi_tb_dbm"] and mine["3"]["lqi_tb"])
        self.assertEqual({mine[n]["rssi_tb_dbm"] for n in ("1", "2", "5")}, {""})

        # telemetry.csv da ghep RTT; rtt.csv giu moi mau
        t = read_csv(os.path.join(act["dir"], "telemetry.csv"))
        n = {r["seq"]: r for r in t if r["node_id"] == "3" and r["dup"] == "0"}
        self.assertEqual((n["50"]["rtt_ms"], n["50"]["ack_lost"], n["51"]["rtt_ms"]), ("-1", "1", str(30 + 51 % 9)))
        early = {r["seq"]: r["rtt_ms"] for r in t if r["node_id"] == "5"}
        self.assertEqual(early, {str(i): str(90 + i) for i in range(10) if i != 4})
        n1 = [r["rtt_ms"] for r in t if r["node_id"] == "1"]
        self.assertEqual(n1.count("-1"), 12)
        rtt = read_csv(os.path.join(act["dir"], "rtt.csv"))
        self.assertEqual(len(rtt), 120 + 12 + 10)  # ke ca mau khong co telemetry (N 40-42, N1.1 seq 4)
        st = read_csv(os.path.join(act["dir"], "node_status.csv"))
        self.assertEqual([r["status"] for r in st], ["offline", "online"])
        self.assertEqual(last["state"], "done")
        # log tho: du dong, dau dong co gio toi mili giay
        with open(os.path.join(act["dir"], "log_N1_1.txt"), encoding="utf-8") as f:
            log = f.read().splitlines()
        self.assertEqual(sum("RTT_CSV" in x for x in log), 10)
        self.assertTrue(all(re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3} ", x) for x in log))
        # DTR/RTS = False tren moi cong
        self.assertTrue(all(o[1:] == (False, False) for o in FakeSerial.opened))
        # nut Telemetry CSV (T8) cung co RTT
        rows = list(csv.DictReader(self.s.get("/api/export/telemetry.csv").splitlines()))
        self.assertEqual(sum(r["rtt_ms"] not in ("", "-1") for r in rows), 116 + 9)


class TestCongCom(FakeCase):
    def test_rut_cam_va_mat_gateway(self):
        self.connect(GW="GW", N="PN", N1="P1")
        act = self.s.start(test="T4", scenario="rut cong", node_ids=[3, 1])
        self.feed("GW", tel(3, 0, 0))
        self.feed("PN", "RTT_CSV,N,0,31")
        self.drained()
        FakeSerial.unplugged.add("PN")
        wait_until(lambda: self.readers()["N"]["state"] == "error")
        # rut cong N: gateway va N1 van doc binh thuong
        self.feed("GW", tel(1, 0, 0))
        self.feed("P1", "RTT_CSV,N1,0,66")
        self.drained()
        self.assertEqual(self.s.pdr(1)["rtt_last"], 66)
        self.assertEqual(self.readers()["GW"]["state"], "connected")
        FakeSerial.unplugged.clear()
        wait_until(lambda: self.readers()["N"]["state"] == "connected")
        self.feed("PN", "RTT_CSV,N,1,-1")
        self.drained()
        r = self.s.pdr(3)
        self.assertEqual((r["rtt_last"], r["rtt_avg_ms"], r["ack_lost"], r["ack_lost_pct"]), (-1, 31, 1, 50.0))
        self.assertIsNone(self.s.pdr(6)["rtt_last"])

        # mat gateway: khong con node nao ONLINE; cam lai van phai cho goi moi
        status = lambda: {n["name"]: n["status"] for n in self.s.get("/api/snapshot")["nodes"]}
        self.assertEqual(status()["N"], "online")
        FakeSerial.unplugged.add("GW")
        wait_until(lambda: "online" not in status().values())
        FakeSerial.unplugged.clear()
        wait_until(lambda: self.readers()["GW"]["state"] == "connected")
        self.assertNotIn("online", status().values())
        self.feed("GW", tel(3, 1, 5000))
        self.drained()
        self.assertEqual(status()["N"], "online")
        self.s.finish()
        with open(os.path.join(act["dir"], "log_N.txt"), encoding="utf-8") as f:
            log = f.read()
        self.assertEqual((log.count("### mat ket noi"), log.count("### ket noi")), (1, 1))

        # nho lua chon; bo trong mot node thi chi ngat node do; cong trung bi tu choi
        self.assertEqual(self.s.get("/api/serial/ports")["ports_status"]["saved"], {"GW": "GW", "N": "PN", "N1": "P1"})
        n_open = len(FakeSerial.opened)
        self.s.post("/api/ports/connect", {"ports": {"GW": "GW", "N": "", "N1": "P1"}})
        self.assertEqual([self.readers()[n]["state"] for n in ("GW", "N", "N1")], ["connected", "disconnected", "connected"])
        self.assertEqual(len(FakeSerial.opened), n_open)
        self.assertEqual(http_error(self.s.url + "/api/ports/connect", {"ports": {"GW": "GW", "N": "gw"}}), 400)


class TestPhienDo(FakeCase):
    def tong_hop(self):
        return read_csv(os.path.join(self.s.logs, "tong_hop.csv"))

    def run_once(self, **kw):
        act = self.s.start(**{"test": "T2", "scenario": "gan", "distance_m": 2.5, **kw})
        for i in range(3):
            self.feed("GW", tel(3, i, i))
            self.feed("PN", f"RTT_CSV,N,{i},40")
        self.drained()
        return act, self.s.finish()

    def test_hai_lan_do_va_excel(self):
        with open(os.path.join(self.s.logs, "tong_hop.csv"), "w", encoding="utf-8-sig") as f:
            f.write("test,cot_cu\nT2,1\n")
        self.connect(GW="GW", N="PN")
        self.feed("GW", tel(3, 900, 1))  # ngoai luc do: chi vao SQLite
        self.drained()
        self.assertEqual([d for d in os.listdir(self.s.logs) if os.path.isdir(os.path.join(self.s.logs, d))], [])

        a, ra = self.run_once()
        b, rb = self.run_once()  # cung tham so, lien ngay sau
        self.assertNotEqual(a["dir"], b["dir"])
        self.assertRegex(a["dir"], r"wsn_logs[\\/]T2[\\/]T2_gan_2\.5m_\d{8}_\d{6}$")
        rows = self.tong_hop()
        self.assertEqual([(r["so_goi_nhan"], r["ket_qua"]) for r in rows], [("3", "CHUA DU MAU (3/100)")] * 2)
        self.assertEqual(list(rows[0]), results.SUMMARY_FIELDS)
        old = [f for f in os.listdir(self.s.logs) if f.startswith("tong_hop_cu_")]
        self.assertEqual(len(old), 1)
        with open(os.path.join(self.s.logs, old[0]), encoding="utf-8-sig") as f:
            self.assertEqual(f.read(), "test,cot_cu\nT2,1\n")
        with contextlib.closing(sqlite3.connect(self.s.db)) as c:
            sid = c.execute("SELECT session_id FROM telemetry WHERE seq = 900").fetchone()[0]
        self.assertRegex(sid, r"^\d{8}_\d{6}$")

        # ky tu khong hop le trong ten kich ban
        c, _ = self.run_once(scenario='..\\x/y:*?"<>| tường', distance_m=None)
        self.assertEqual(os.path.dirname(c["dir"]), os.path.join(self.s.logs, "T2"))
        self.assertRegex(os.path.basename(c["dir"]), r"^T2_x_y_tường_\d{8}_\d{6}$")

        # tong_hop.csv dang mo trong Excel (cam ghi): bao loi, khong mat so lieu, ghi lai duoc
        handle = lock_like_excel(os.path.join(self.s.logs, "tong_hop.csv"))
        d, rd = self.run_once()
        self.assertEqual(rd["state"], "pending")
        self.assertIn("tong_hop.csv", rd["errors"][0])
        self.assertTrue(os.path.exists(os.path.join(d["dir"], "summary.csv")))
        sid = d["session_id"]
        self.assertEqual(self.s.post(f"/api/sessions/{sid}/retry")["measure"]["last"]["state"], "pending")
        ctypes.windll.kernel32.CloseHandle(handle)
        self.assertEqual(self.s.post(f"/api/sessions/{sid}/retry")["measure"]["last"]["state"], "done")
        self.s.post(f"/api/sessions/{sid}/retry")
        self.assertEqual(len(self.tong_hop()), 4)

        # telemetry.csv dang mo trong Excel luc bam Ket thuc do
        e = self.s.start(test="T2", scenario="gan")
        self.feed("GW", tel(3, 0, 0))
        self.feed("PN", "RTT_CSV,N,0,40")
        self.drained()
        handle = lock_like_excel(os.path.join(e["dir"], "telemetry.csv"), while_writing=True)
        self.assertEqual(self.s.finish()["state"], "pending")
        ctypes.windll.kernel32.CloseHandle(handle)
        self.s.post(f"/api/sessions/{e['session_id']}/retry")
        self.assertEqual(read_csv(os.path.join(e["dir"], "telemetry.csv"))[0]["rtt_ms"], "40")

        # khoi dong lai server: van thay va tai duoc phien cu; server thu hai khong duoc do chong
        self.s.stop()
        self.s = Server(self.base)
        ids = [x["session_id"] for x in self.s.get("/api/sessions")["sessions"]]
        self.assertEqual(len(ids), 5)
        for name in ("telemetry.csv", "rtt.csv", "summary.csv", "node_status.csv", "log_GW.txt", "log_N.txt"):
            with open(os.path.join(a["dir"], name), encoding="utf-8-sig", newline="") as f:
                self.assertEqual(self.s.get(f"/api/sessions/{a['session_id']}/files/{name}"), f.read())
        self.assertEqual(len(self.s.get("/api/export/tong_hop.csv").splitlines()), 6)
        second = Server(self.base)
        self.addCleanup(second.stop)
        self.assertEqual(http_error(second.url + "/api/measure/start", {"test": "T2"}), 409)

        # Mo thu muc: chi 127.0.0.1, chi phien co that
        url = f"{self.s.url}/api/sessions/{a['session_id']}/open"
        with mock.patch.object(os, "startfile") as opened:
            http(url, {})
            opened.assert_called_once_with(a["dir"])
            self.assertEqual(http_error(url, {}, {"Host": "192.168.1.5:8000"}), 403)
            for bad in ("..", "..%5C..", "T2", "C:%5CWindows"):
                self.assertIn(http_error(f"{self.s.url}/api/sessions/{bad}/open", {}), (404, 405))
            self.assertEqual(opened.call_count, 1)
        self.assertEqual(http_error(f"{self.s.url}/api/sessions/{a['session_id']}/files/session.json"), 404)


class TestT6(FakeCase):
    def mark(self, moc, relay_id=None):
        return self.s.post("/api/measure/t6", {"moc": moc, "relay_id": relay_id})["measure"]["active"]

    def beat(self, *ids):
        """Moi node gui mot goi."""
        for i in ids:
            self.sent += 1
            self.feed("GW", tel(i, self.sent, self.sent))
        self.drained()

    def offline(self, *ids):
        names = {3: "N", 1: "N1", 2: "N2", 5: "N1.1", 6: "N2.1"}
        for i in ids:
            self.feed("GW", node_status(i, names[i], "offline", "data_timeout", 14200))
        self.drained()

    def test_ngat_relay_nhieu_lan(self):
        t6_url = self.s.url + "/api/measure/t6"
        self.connect(GW="GW")
        self.assertEqual(http_error(t6_url, {"moc": "rut_nguon", "relay_id": 1}), 409)  # chua do
        self.s.start(test="T3")
        self.assertEqual(http_error(t6_url, {"moc": "rut_nguon", "relay_id": 1}), 409)  # khong phai T6
        self.assertFalse(os.path.exists(os.path.join(self.s.finish()["dir"], "t6_ket_qua.csv")))

        act = self.s.start(test="T6", scenario="tat_N1", node_ids=[1])
        self.beat(3, 1, 5, 2, 6)
        self.assertEqual(http_error(t6_url, {"moc": "cam_lai"}), 409)  # chua rut
        self.assertEqual(http_error(t6_url, {"moc": "rut_nguon", "relay_id": 5}), 400)  # N1.1 khong phai relay

        # lan 1: ngat N1
        t_cut = time.time()
        self.assertEqual(self.mark("rut_nguon", 1)["t6_dang_ngat"], 1)
        self.beat(3, 2, 6)
        time.sleep(0.4)
        self.offline(1)
        time.sleep(0.3)
        self.offline(5)
        t_plug = time.time()
        self.assertIsNone(self.mark("cam_lai")["t6_dang_ngat"])
        time.sleep(0.3)
        self.beat(3, 1)
        time.sleep(0.3)
        self.beat(5, 1, 5)
        # lan 2: ngat N, moi node deu mat; N1.1 chua kip ve
        self.mark("rut_nguon", 3)
        self.offline(3, 1, 2, 5, 6)
        live = self.mark("cam_lai")
        self.beat(3, 1, 2, 6)
        live = self.s.get("/api/snapshot")["measure"]["active"]["t6_ket_qua"]

        # server tat dot ngot luc nay: mo lai van tinh ra dung ket qua do
        base2 = os.path.join(self.base, "cuu")
        shutil.copytree(self.s.logs, os.path.join(base2, "wsn_logs"), ignore=shutil.ignore_patterns(".dashboard.lock"))
        other = Server(base2)
        self.addCleanup(other.stop)
        saved = os.path.join(base2, "wsn_logs", "T6", act["session_id"], "t6_ket_qua.csv")

        last = self.s.finish()
        self.assertEqual((last["state"], last["t6_ket_qua"]), ("done", live))
        rows = read_csv(os.path.join(act["dir"], "t6_ket_qua.csv"))
        self.assertEqual(rows, read_csv(saved))
        self.assertEqual([(r["lan"], r["relay"], r["node"]) for r in rows],
                         [("1", "N1", "N1"), ("1", "N1", "N1.1")] + [("2", "N", n) for n in ("N", "N1", "N2", "N1.1", "N2.1")])
        n1, n11 = rows[:2]
        first = {r["node_id"]: float(r["pc_epoch"]) for r in reversed(read_csv(os.path.join(act["dir"], "telemetry.csv")))
                 if t_plug < float(r["pc_epoch"])}
        off = {r["node_id"]: float(r["pc_epoch"]) for r in reversed(read_csv(os.path.join(act["dir"], "node_status.csv")))}
        for r in (n1, n11):  # tinh tay tu file tho
            self.assertAlmostEqual(float(r["phat_hien_s"]), off[r["node_id"]] - t_cut, delta=0.1)
            self.assertAlmostEqual(float(r["phuc_hoi_s"]), first[r["node_id"]] - t_plug, delta=0.1)
            self.assertEqual((r["phat_hien_muc_tieu_s"], r["ghi_chu"]), ("< 15", ""))
        self.assertGreater(float(n11["phat_hien_s"]), float(n1["phat_hien_s"]))
        self.assertGreater(float(n11["phuc_hoi_s"]), float(n1["phuc_hoi_s"]))
        self.assertEqual((rows[5]["phuc_hoi_s"], rows[5]["ghi_chu"]), ("", "chua nhan goi nao sau khi cam lai"))
        marks = read_csv(os.path.join(act["dir"], "t6_moc.csv"))
        self.assertEqual([(m["lan"], m["moc"], m["relay"]) for m in marks],
                         [("1", "rut_nguon", "N1"), ("1", "cam_lai", "N1"), ("2", "rut_nguon", "N"), ("2", "cam_lai", "N")])
        self.assertAlmostEqual(float(marks[0]["pc_epoch"]), t_cut, delta=0.1)
        self.assertEqual([r["ket_qua"] for r in read_csv(os.path.join(act["dir"], "summary.csv"))], ["XEM THOI GIAN"])
        self.assertIn("phat_hien_s", self.s.get(f"/api/sessions/{act['session_id']}/files/t6_ket_qua.csv"))

    def test_t6_moc_dang_mo_trong_excel(self):
        self.connect(GW="GW")
        act = self.s.start(test="T6")
        self.beat(3, 1, 5)
        self.mark("rut_nguon", 1)
        handle = lock_like_excel(os.path.join(act["dir"], "t6_moc.csv"))
        self.assertIn("t6_moc.csv", self.mark("cam_lai")["write_error"])
        self.beat(1)
        self.assertEqual(self.s.finish()["state"], "pending")
        ctypes.windll.kernel32.CloseHandle(handle)
        self.assertEqual(self.s.post(f"/api/sessions/{act['session_id']}/retry")["measure"]["last"]["state"], "done")
        self.assertEqual(len(read_csv(os.path.join(act["dir"], "t6_moc.csv"))), 2)
        rows = read_csv(os.path.join(act["dir"], "t6_ket_qua.csv"))
        self.assertEqual([(r["node"], r["ghi_chu"]) for r in rows], [
            ("N1", "gateway chua bao OFFLINE"),
            ("N1.1", "gateway chua bao OFFLINE; chua nhan goi nao sau khi cam lai")])


def lock_like_excel(path, while_writing=False):
    """Mo file nhu Excel: chuong trinh khac doc duoc nhung khong ghi / doi ten duoc.

    while_writing: server dang mo san file de ghi, Excel phai chap nhan (FILE_SHARE_WRITE).
    """
    create = ctypes.windll.kernel32.CreateFileW
    create.restype = ctypes.c_void_p
    create.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                       ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    ctypes.windll.kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = create(path, 0x80000000, 0x1 | (0x2 if while_writing else 0), None, 3, 0, None)
    assert h != ctypes.c_void_p(-1).value, "khong khoa duoc file"
    return h


class ProcessCase(unittest.TestCase):
    """Chay server that trong tien trinh rieng (che do gia lap) roi tat."""

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="wsn_test_")
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.proc = None

    def launch(self, *extra):
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        self.logs = os.path.join(self.base, "wsn_logs")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--web-port", str(port),
             "--db", os.path.join(self.base, "db", "x.db"), "--logs-dir", self.logs, *extra],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self.addCleanup(self.kill, self.proc)

        def up():
            try:
                return http(self.url + "/api/pdr")
            except OSError:
                return False
        wait_until(up, 20)

    def kill(self, proc):
        proc.kill()
        proc.wait()

    def measure(self):
        act = http(self.url + "/api/measure/start", {"test": "T3", "scenario": "tat", "node_ids": [3, 5]})["measure"]["active"]
        wait_until(lambda: len(read_csv(os.path.join(act["dir"], "telemetry.csv"))) >= 8, 15)
        return act


class TestTatDotNgot(ProcessCase):
    def test_kill_roi_mo_lai(self):
        self.launch("--simulate")
        act = self.measure()
        self.kill(self.proc)
        d = act["dir"]
        self.assertFalse(os.path.exists(os.path.join(d, "summary.csv")))
        before = {n: len(read_csv(os.path.join(d, n))) for n in ("telemetry.csv", "rtt.csv")}
        with open(os.path.join(d, "telemetry.csv"), "ab") as f:  # dong cuoi bi cat + rac khi mat dien
            f.write(b"T3_x,2026-12-30T1\0\0")
        self.launch()
        s = http(self.url + "/api/sessions")["sessions"][0]
        self.assertEqual((s["state"], s["interrupted"]), ("done", True))
        for n, count in before.items():
            self.assertEqual(len(read_csv(os.path.join(d, n))), count)
        self.assertTrue(any(r["rtt_ms"] for r in read_csv(os.path.join(d, "telemetry.csv"))))
        rows = read_csv(os.path.join(d, "summary.csv"))
        self.assertEqual([r["node_id"] for r in rows], ["3", "5"])
        self.assertIn("server tat dot ngot", rows[0]["ghi_chu"])
        self.assertIn("DU LIEU GIA LAP", rows[0]["ghi_chu"])
        self.assertEqual(len(read_csv(os.path.join(self.logs, "tong_hop.csv"))), 2)
        self.assertIn("so_goi_nhan", http(f"{self.url}/api/sessions/{s['session_id']}/files/summary.csv"))


class TestTatBinhThuong(ProcessCase):
    def test_ctrl_break_khi_dang_do(self):
        self.launch("--simulate")
        act = self.measure()
        self.proc.send_signal(signal.CTRL_BREAK_EVENT)
        self.proc.wait(15)
        with open(os.path.join(act["dir"], "session.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual((meta["state"], meta["interrupted"]), ("done", False))
        self.assertEqual(len(read_csv(os.path.join(act["dir"], "summary.csv"))), 2)
        self.assertEqual(len(read_csv(os.path.join(self.logs, "tong_hop.csv"))), 2)


if __name__ == "__main__":
    unittest.main()
