"""Blynk Cloud HTTPS REST API bridge (runs in background thread, zero external deps).

Virtual Pin mapping (10 datastreams - fits Blynk Free Tier):
  V0 : Temp N (°C, Double)
  V1 : Temp N1 (°C, Double)
  V2 : Temp N2 (°C, Double)
  V3 : Temp N1.1 (°C, Double)
  V4 : Temp N2.1 (°C, Double)
  V5 : Online node count (Integer, 0..5)
  V6 : Active alarm + sensor error count (Integer)
  V7 : Network average PDR (Double, 0..100 %)
  V8 : Latest status / alert text (String)
  V9 : Total packets received (Integer)
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Dict, Optional

NODE_TO_VPIN: Dict[int, str] = {
    3: "v0",  # N
    1: "v1",  # N1
    2: "v2",  # N2
    5: "v3",  # N1.1
    6: "v4",  # N2.1
}

BLYNK_PIN_DOCS = [
    {"pin": "V0", "name": "Nhiệt độ N", "type": "Double", "unit": "°C", "range": "0..60"},
    {"pin": "V1", "name": "Nhiệt độ N1", "type": "Double", "unit": "°C", "range": "0..60"},
    {"pin": "V2", "name": "Nhiệt độ N2", "type": "Double", "unit": "°C", "range": "0..60"},
    {"pin": "V3", "name": "Nhiệt độ N1.1", "type": "Double", "unit": "°C", "range": "0..60"},
    {"pin": "V4", "name": "Nhiệt độ N2.1", "type": "Double", "unit": "°C", "range": "0..60"},
    {"pin": "V5", "name": "Số node Online", "type": "Integer", "unit": "node", "range": "0..5"},
    {"pin": "V6", "name": "Số cảnh báo", "type": "Integer", "unit": "cảnh báo", "range": "0..10"},
    {"pin": "V7", "name": "PDR trung bình mạng", "type": "Double", "unit": "%", "range": "0..100"},
    {"pin": "V8", "name": "Trạng thái / Cảnh báo", "type": "String", "unit": "", "range": "—"},
    {"pin": "V9", "name": "Tổng gói nhận (RX)", "type": "Integer", "unit": "gói", "range": "0..1000000"},
]

StatusCallback = Callable[[dict], None]


class BlynkBridge:
    """Rate-limited background uploader pushing WSN telemetry to Blynk Cloud HTTPS API."""

    def __init__(self, config_path: str, on_status: StatusCallback) -> None:
        self._config_path = config_path
        self._on_status = on_status
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._enabled: bool = False
        self._token: str = ""
        self._server: str = "blynk.cloud"
        self._push_interval_s: float = 2.0
        self._event_code: str = ""  # Optional Blynk event code for alerts (e.g. 'temp_alarm')

        self._pending_pins: Dict[str, str] = {}
        self._last_sent_epoch: Optional[float] = None
        self._push_ok: int = 0
        self._push_err: int = 0
        self._last_error: Optional[str] = None
        self._state: str = "disabled"  # disabled | idle | ok | error
        self._last_event_sent: Dict[str, float] = {}

        self._load_config()

    def _load_config(self) -> None:
        if not os.path.exists(self._config_path):
            return
        try:
            with open(self._config_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            self._enabled = bool(cfg.get("enabled", False))
            self._token = str(cfg.get("token", "")).strip()
            self._server = str(cfg.get("server", "blynk.cloud")).strip() or "blynk.cloud"
            self._push_interval_s = max(1.0, min(60.0, float(cfg.get("push_interval_s", 2.0))))
            self._event_code = str(cfg.get("event_code", "")).strip()
            self._state = "idle" if (self._enabled and self._token) else "disabled"
        except Exception:
            pass

    def _save_config(self) -> None:
        os.makedirs(os.path.dirname(self._config_path), exist_ok=True)
        data = {
            "enabled": self._enabled,
            "token": self._token,
            "server": self._server,
            "push_interval_s": self._push_interval_s,
            "event_code": self._event_code,
        }
        with open(self._config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._worker, name="wsn-blynk-bridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None

    def status(self) -> dict:
        with self._lock:
            masked = ""
            if self._token:
                masked = (
                    self._token[:4] + "..." + self._token[-4:]
                    if len(self._token) > 10
                    else "****"
                )
            return {
                "enabled": self._enabled,
                "has_token": bool(self._token),
                "token_masked": masked,
                "server": self._server,
                "push_interval_s": self._push_interval_s,
                "event_code": self._event_code,
                "state": self._state,
                "push_ok": self._push_ok,
                "push_err": self._push_err,
                "last_error": self._last_error,
                "last_sent_epoch": self._last_sent_epoch,
                "pin_docs": BLYNK_PIN_DOCS,
            }

    def configure(
        self,
        enabled: bool,
        token: Optional[str] = None,
        server: Optional[str] = None,
        push_interval_s: Optional[float] = None,
        event_code: Optional[str] = None,
    ) -> dict:
        with self._lock:
            self._enabled = bool(enabled)
            if token is not None and token.strip() != "":
                self._token = token.strip()
            if server is not None and server.strip() != "":
                self._server = server.strip().replace("https://", "").replace("http://", "").strip("/")
            if push_interval_s is not None:
                self._push_interval_s = max(1.0, min(60.0, float(push_interval_s)))
            if event_code is not None:
                self._event_code = event_code.strip()
            self._last_error = None
            self._state = "idle" if (self._enabled and self._token) else "disabled"
            self._save_config()
        st = self.status()
        self._on_status(st)
        return st

    def queue_snapshot(self, nodes_by_id: Dict[int, dict], pdr_rows: list, latest_event: Optional[str] = None) -> None:
        """Queue latest values for batched upload to Blynk Cloud."""
        with self._lock:
            if not (self._enabled and self._token):
                return

            online_cnt = 0
            alarm_cnt = 0
            for nid, nd in nodes_by_id.items():
                if nd.get("status") == "online":
                    online_cnt += 1
                if nd.get("alarm") or nd.get("sensor_ok") is False:
                    alarm_cnt += 1
                vpin = NODE_TO_VPIN.get(nid)
                if vpin and nd.get("sensor_ok") and nd.get("temp") is not None:
                    self._pending_pins[vpin] = f"{float(nd['temp']):.1f}"

            total_tx = sum(int(r.get("tx") or 0) for r in pdr_rows)
            total_rx = sum(int(r.get("rx") or 0) for r in pdr_rows)
            avg_pdr = round(100.0 * total_rx / total_tx, 2) if total_tx > 0 else 0.0

            self._pending_pins["v5"] = str(online_cnt)
            self._pending_pins["v6"] = str(alarm_cnt)
            self._pending_pins["v7"] = f"{avg_pdr:.2f}"
            self._pending_pins["v9"] = str(total_rx)

            if latest_event:
                self._pending_pins["v8"] = latest_event[:120]
            elif "v8" not in self._pending_pins:
                self._pending_pins["v8"] = f"Online {online_cnt}/5 | Canh bao: {alarm_cnt}"

    def send_alert_event(self, key: str, description: str) -> None:
        """Optionally trigger Blynk logEvent (rate-limited once per 60s per key)."""
        with self._lock:
            if not (self._enabled and self._token and self._event_code):
                return
            now = time.time()
            if now - self._last_event_sent.get(key, 0.0) < 60.0:
                return
            self._last_event_sent[key] = now
            token = self._token
            server = self._server
            code = self._event_code

        def _fire() -> None:
            try:
                qs = urllib.parse.urlencode(
                    {"token": token, "code": code, "description": description[:200]}
                )
                url = f"https://{server}/external/api/logEvent?{qs}"
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=6):
                    pass
            except Exception:
                pass

        threading.Thread(target=_fire, daemon=True).start()

    def test_connection(self, token: Optional[str] = None, server: Optional[str] = None) -> dict:
        """Verify Blynk Auth Token against Blynk Cloud REST API."""
        with self._lock:
            tok = (token.strip() if token and token.strip() else self._token)
            srv = (
                server.strip().replace("https://", "").replace("http://", "").strip("/")
                if server and server.strip()
                else self._server
            )
        if not tok:
            return {"ok": False, "message": "Chua nhap Blynk Auth Token"}

        qs = urllib.parse.urlencode({"token": tok})
        url = f"https://{srv}/external/api/isHardwareConnected?{qs}"
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=8) as resp:
                body = resp.read().decode("utf-8", errors="replace").strip()
                return {
                    "ok": resp.status == 200,
                    "message": f"Ket noi Blynk Cloud ({srv}) thanh cong! (HTTP {resp.status}, response={body})",
                }
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace").strip()
            return {
                "ok": False,
                "message": f"Blynk tu choi token (HTTP {e.code}): {detail or e.reason}",
            }
        except Exception as e:
            return {"ok": False, "message": f"Khong ket noi duoc toi {srv}: {e}"}

    def _worker(self) -> None:
        while not self._stop_event.is_set():
            interval = 2.0
            batch: Dict[str, str] = {}
            token = ""
            server = "blynk.cloud"

            with self._lock:
                interval = self._push_interval_s
                if self._enabled and self._token and self._pending_pins:
                    batch = dict(self._pending_pins)
                    self._pending_pins.clear()
                    token = self._token
                    server = self._server

            if batch and token:
                def _do_batch(pins: Dict[str, str]) -> int:
                    params = {"token": token}
                    params.update(pins)
                    qs = urllib.parse.urlencode(params)
                    url = f"https://{server}/external/api/batch/update?{qs}"
                    req = urllib.request.Request(url, method="GET")
                    with urllib.request.urlopen(req, timeout=8) as resp:
                        return resp.status

                try:
                    try:
                        status_code = _do_batch(batch)
                    except urllib.error.HTTPError as e:
                        # If template only defines V0..V4 (without V5..V9), retry with V0..V4 only
                        core_pins = {k: v for k, v in batch.items() if k in ("v0", "v1", "v2", "v3", "v4")}
                        if e.code == 400 and core_pins and len(core_pins) < len(batch):
                            status_code = _do_batch(core_pins)
                        else:
                            raise

                    if status_code == 200:
                        with self._lock:
                            self._push_ok += 1
                            self._last_sent_epoch = round(time.time(), 3)
                            self._last_error = None
                            self._state = "ok"
                    else:
                        raise RuntimeError(f"HTTP {status_code}")
                except urllib.error.HTTPError as e:
                    detail = e.read().decode("utf-8", errors="replace").strip()
                    with self._lock:
                        self._push_err += 1
                        self._last_error = f"HTTP {e.code}: {detail or e.reason}"
                        self._state = "error"
                except Exception as e:
                    with self._lock:
                        self._push_err += 1
                        self._last_error = str(e)
                        self._state = "error"
                self._on_status(self.status())

            self._stop_event.wait(interval)
