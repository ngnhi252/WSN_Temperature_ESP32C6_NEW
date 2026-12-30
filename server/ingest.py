"""Doc cong COM cua gateway va cac node; bo gia lap WSN de thu khong can mach."""

from __future__ import annotations

import json
import logging
import math
import random
import re
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover
    serial = None
    list_ports = None

from .topology import (
    FLAG_ALARM,
    FLAG_SENSOR_ERR,
    RELAY_CNT_SHIFT,
    SENSOR_ERR_SHIFT,
    SENSOR_NODES,
)

log = logging.getLogger("wsn")

LineCallback = Callable[[str, str, float], None]  # (ten cong, dong chu, gio may tinh)
StatusCallback = Callable[[dict], None]


def list_serial_ports() -> List[dict]:
    """Return available COM ports on Windows/Linux/macOS."""
    if list_ports is None:
        return []
    ports = []
    for p in sorted(list_ports.comports(), key=lambda x: x.device):
        ports.append(
            {
                "device": p.device,
                "description": p.description or p.device,
                "hwid": p.hwid or "",
            }
        )
    return ports


class LineBuffer:
    """Ghep cac manh readline() bi cat do timeout thanh dong day du (giong wsn_node.py)."""

    def __init__(self) -> None:
        self.buf = b""

    def feed(self, chunk: bytes) -> Optional[str]:
        self.buf += chunk
        if not self.buf.endswith(b"\n") and len(self.buf) < 4096:
            return None
        line, self.buf = self.buf, b""
        return line.decode("utf-8", errors="replace").rstrip("\r\n")


def open_port(port: str, baud: int):
    ser = serial.Serial()
    ser.port, ser.baudrate, ser.timeout = port, baud, 0.5
    ser.write_timeout = 1.0
    ser.dtr = False  # khong reset ESP32-C6 khi mo cong
    ser.rts = False
    ser.open()
    return ser


class SerialPortReader:
    """Mot luong doc mot cong COM (gateway hoac node).

    Moi dong doc duoc giao cho on_line(name, text, now). Mat cong thi tu thu lai moi 2 s,
    khong anh huong cong khac. Dong "### ..." danh dau luc noi / mat cong trong log tho.
    """

    RETRY_S = 2.0

    def __init__(self, name: str, on_line: LineCallback, on_status: StatusCallback) -> None:
        self.name = name
        self._on_line = on_line
        self._on_status = on_status
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._port: Optional[str] = None
        self._baud: int = 115200
        self._state: str = "disconnected"  # disconnected | connecting | connected | error
        self._last_error: Optional[str] = None
        self._warning: Optional[str] = None
        self._lines_rx: int = 0
        self._data_rx: int = 0
        self._ser = None  # cong dang mo, de gui lenh

    def status(self) -> dict:
        with self._lock:
            return {
                "name": self.name,
                "port": self._port,
                "baud": self._baud,
                "state": self._state,
                "error": self._last_error,
                "warning": self._warning,
                "lines_rx": self._lines_rx,
                "data_rx": self._data_rx,  # so dong JSON (gateway) hoac RTT_CSV (node)
                "pyserial_available": serial is not None,
            }

    def is_active(self) -> bool:
        return self.status()["state"] != "disconnected"

    def count_data(self) -> None:
        with self._lock:
            self._data_rx += 1

    def write_line(self, text: str) -> bool:
        """Gui mot dong lenh xuong thiet bi (chi gateway nhan lenh). False neu cong chua mo hoac loi."""
        with self._lock:
            ser = self._ser
        if ser is None:
            return False
        try:
            ser.write(text.encode("ascii") + b"\n")
            return True
        except Exception as exc:  # cong vua mat: luong doc se bao loi va noi lai
            log.warning("Khong gui duoc lenh toi %s: %s", self.name, exc)
            return False

    def set_warning(self, text: Optional[str]) -> None:
        with self._lock:
            changed = self._warning != text
            self._warning = text
        if changed:
            self._on_status(self.status())

    def _set_status(self, state: str, error: Optional[str] = None) -> None:
        with self._lock:
            changed = (self._state, self._last_error) != (state, error)
            self._state = state
            self._last_error = error
        if changed:
            self._on_status(self.status())

    def connect(self, port: str, baud: int = 115200) -> dict:
        port = port.strip()
        st = self.status()
        if st["state"] != "disconnected" and st["port"] == port and st["baud"] == int(baud):
            return st  # dang doc dung cong nay roi: khong ngat
        self.disconnect()
        with self._lock:
            self._port = port
            self._baud = int(baud)
            self._lines_rx = 0
            self._data_rx = 0
            self._warning = None
        if serial is None:
            self._set_status("error", "Chua cai pyserial (pip install pyserial)")
            return self.status()
        self._set_status("connecting", None)
        # Moi luong co co hieu dung rieng, luong cu khong the song lai khi noi cong moi
        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(port, int(baud), self._stop_event),
            name=f"wsn-serial-{self.name}",
            daemon=True,
        )
        self._thread.start()
        return self.status()

    def disconnect(self) -> dict:
        self._stop_event.set()
        t, self._thread = self._thread, None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.5)
        self._set_status("disconnected", None)
        return self.status()

    def _emit(self, text: str) -> None:
        try:
            self._on_line(self.name, text, time.time())
        except Exception:  # loi xu ly mot dong khong duoc lam mat cong
            log.exception("Loi xu ly dong tu %s: %r", self.name, text[:200])

    def _run_loop(self, port: str, baud: int, stop: threading.Event) -> None:
        reported = False  # chi ghi "mat ket noi" mot lan cho moi dot mat cong
        while not stop.is_set():
            ser = None
            try:
                ser = open_port(port, baud)
                ser.reset_input_buffer()
                if stop.is_set():
                    break
                buf = LineBuffer()
                reported = False
                with self._lock:
                    self._ser = ser
                self._set_status("connected", None)
                self._emit(f"### ket noi {port}")
                while not stop.is_set():
                    chunk = ser.readline()
                    if not chunk:
                        continue
                    line = buf.feed(chunk)
                    if line is None:
                        continue
                    with self._lock:
                        self._lines_rx += 1
                    self._emit(line)
            except Exception as exc:
                if stop.is_set():
                    break
                self._set_status("error", str(exc))
                if not reported:
                    reported = True
                    self._emit(f"### mat ket noi {port}: {exc}")
                stop.wait(self.RETRY_S)
            finally:
                with self._lock:
                    if self._ser is ser:
                        self._ser = None
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        pass


def parse_gateway_line(line: str) -> Optional[dict]:
    """Tach JSON telemetry / node_status / config tu mot dong cua gateway."""
    idx = line.find("{")
    if idx < 0:
        return None
    try:
        msg = json.loads(line[idx:])
    except json.JSONDecodeError:
        return None
    if isinstance(msg, dict) and msg.get("type") in ("telemetry", "node_status", "config", "config_error"):
        return msg
    return None


# Dong node in sau moi goi: RTT_CSV,<ten>,<seq>,<rtt_ms> (-1 = khong nhan ACK trong 2 s)
RTT_RE = re.compile(r"RTT_CSV,([^,\s]+),(\d+),(-?\d+)")


def parse_rtt_line(line: str) -> Optional[Tuple[str, int, int]]:
    m = RTT_RE.search(line)
    return (m.group(1), int(m.group(2)), int(m.group(3))) if m else None


class DemoSimulator:
    """Sinh dong JSON cua gateway va dong RTT_CSV cua 5 node, di cung duong voi cong that."""

    _BASE_TEMPS: Dict[int, float] = {
        3: 24.5,  # N (18..40)
        1: 26.0,  # N1 (18..30)
        2: 30.0,  # N2 (<= 35)
        5: 24.6,  # N1.1 (18..26) - thinh thoang vuot 26 C de thu ALARM
        6: 40.0,  # N2.1 (<= 45)
    }

    # Moi goi vao GW qua chang cuoi N -> GW, nen src_addr luon la dia chi cua N (0x923C)
    _SRC_ADDR_N = "0x923C"
    _ALARM_HYST_C = 1.0        # = ALARM_HYST_C trong firmware/node/main/main.c
    _ALARM_CONFIRM_COUNT = 2   # = WSN_ALARM_CONFIRM_COUNT trong wsn_alarm.h

    def __init__(self, on_line: LineCallback, on_status: StatusCallback) -> None:
        self._on_line = on_line
        self._on_status = on_status
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._interval_s: float = 3.0
        self._sleep: bool = False
        self._pending: List[int] = []  # node chua gui goi nao sau khi doi cau hinh
        self._running: bool = False
        self._start_mono: float = time.monotonic()
        self._seq: Dict[int, int] = {n.id: 0 for n in SENSOR_NODES}
        self._alarm_state: Dict[int, bool] = {n.id: False for n in SENSOR_NODES}
        self._exceed: Dict[int, int] = {n.id: 0 for n in SENSOR_NODES}

    def status(self) -> dict:
        return {
            "enabled": self._running,
            "interval_s": self._interval_s,
        }

    def start(self, interval_s: float = 3.0) -> dict:
        self.stop()
        self._interval_s = max(1.0, min(30.0, float(interval_s)))
        self._sleep = False
        self._pending = []
        self._stop_event.clear()
        self._running = True
        self._start_mono = time.monotonic()
        self._seq = {n.id: 0 for n in SENSOR_NODES}
        self._alarm_state = {n.id: False for n in SENSOR_NODES}
        self._exceed = {n.id: 0 for n in SENSOR_NODES}
        self._thread = threading.Thread(target=self._run, name="wsn-simulator", daemon=True)
        self._thread.start()
        self._on_status(self.status())
        return self.status()

    def stop(self) -> dict:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._running = False
        self._on_status(self.status())
        return self.status()

    def _emit_json(self, msg: dict) -> None:
        self._on_line("GW", json.dumps(msg), time.time())

    def write_line(self, text: str) -> bool:
        """Nhan lenh CFG nhu gateway that (handle_command trong gateway_coordinator/main/main.c)."""
        if not self._running:
            return False
        parts = text.split()
        if len(parts) == 3 and parts[0] == "CFG":
            period, sleep = int(parts[1]), parts[2] == "1"
            if (period, sleep) != (int(self._interval_s), self._sleep):
                self._interval_s, self._sleep = float(period), sleep
                self._pending = [n.id for n in SENSOR_NODES]
        self._emit_config()
        return True

    def _emit_config(self) -> None:
        self._emit_json({"type": "config", "period_s": int(self._interval_s), "sleep": self._sleep,
                         "pending": list(self._pending)})

    def _emit_rtt(self, node, seq: int, rtt_ms: int) -> None:
        self._on_line(node.name, f"RTT_CSV,{node.name},{seq},{rtt_ms}", time.time())

    def _run(self) -> None:
        self._emit_config()
        # Emit initial online events
        for node in SENSOR_NODES:
            self._emit_json(
                {
                    "type": "node_status",
                    "node_id": node.id,
                    "name": node.name,
                    "parent_id": node.parent_id,
                    "status": "online",
                    "reason": "packet_received",
                    "last_seen_age_ms": 0,
                }
            )

        tick = 0
        while not self._stop_event.is_set():
            tick += 1
            uptime_ms = int((time.monotonic() - self._start_mono) * 1000)
            for node in SENSOR_NODES:
                if self._stop_event.is_set():
                    break
                seq = self._seq[node.id]
                self._seq[node.id] = (seq + 1) & 0xFFFF

                # Simulate minor realistic packet loss on deeper hops (~1% hop1, ~2.5% hop2, ~4% hop3)
                drop_prob = 0.01 * node.hop
                if tick > 2 and random.random() < drop_prob:
                    self._emit_rtt(node, seq, -1)  # goi mat thi node khong nhan duoc ACK
                    continue

                base = self._BASE_TEMPS.get(node.id, 24.0)
                wave = math.sin(tick * 0.28 + node.id) * (1.8 if node.id == 5 else 1.2)
                temp = round(base + wave + random.uniform(-0.3, 0.3), 1)

                relay_cnt = max(0, node.hop - 1)
                # Rare simulated checksum glitch (~1%)
                sensor_err = 4 if (tick > 5 and random.random() < 0.01) else 0

                # Giong wsn_alarm_update(): bat sau 2 lan vuot lien tiep, tat khi vao lai [low+1, high-1].
                # Loi cam bien thi giu nguyen trang thai cu.
                alarm = self._alarm_state[node.id]
                low, high = node.temp_low_c, node.temp_high_c
                if not sensor_err and low is not None and high is not None:
                    if not alarm:
                        if temp < low or temp > high:
                            self._exceed[node.id] += 1
                            alarm = self._exceed[node.id] >= self._ALARM_CONFIRM_COUNT
                        else:
                            self._exceed[node.id] = 0
                    elif low + self._ALARM_HYST_C <= temp <= high - self._ALARM_HYST_C:
                        alarm = False
                        self._exceed[node.id] = 0
                    self._alarm_state[node.id] = alarm
                flags = (relay_cnt << RELAY_CNT_SHIFT)
                if alarm:
                    flags |= FLAG_ALARM
                if sensor_err:
                    flags |= FLAG_SENSOR_ERR | (sensor_err << SENSOR_ERR_SHIFT)

                pkt = {
                    "type": "telemetry",
                    "node_id": node.id,
                    "name": node.name,
                    "seq": seq,
                    "ts": uptime_ms,
                    "temp": None if sensor_err else temp,
                    "sensor_ok": sensor_err == 0,
                    "sensor_error_code": sensor_err,
                    "sensor_error": "CHECKSUM" if sensor_err else None,
                    "vbat": 0,  # firmware chua do pin, gui 0
                    "flags": flags,
                    "src_addr": self._SRC_ADDR_N,
                    "relay_cnt": relay_cnt,
                    "hop": node.hop,
                    # RSSI/LQI cua chang cuoi N -> GW (giong JSON cua gateway)
                    "rssi": random.randint(-66, -52),
                    "lqi": random.randint(70, 140),
                    "dup": 0,
                }
                self._emit_json(pkt)
                if node.id in self._pending:
                    self._pending.remove(node.id)
                    self._emit_config()
                # RTT ~30 ms moi hop; thinh thoang goi toi noi nhung mat ACK
                lost_ack = random.random() < 0.005 * node.hop
                self._emit_rtt(node, seq, -1 if lost_ack else random.randint(28, 45) * node.hop)
                self._stop_event.wait(0.18)

            self._stop_event.wait(self._interval_s)
