"""FastAPI local server with WebSocket realtime broadcast, SQLite storage, and REST APIs."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional, Set

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .blynk import BlynkBridge
from .database import (
    RTT_MATCH_WINDOW_S,
    SESSION_TELEMETRY_FIELDS,
    SUMMARY_CSV_FIELDS,
    WsnDatabase,
    merge_rtt,
    rows_to_csv_bytes,
)
from .ingest import DemoSimulator, list_serial_ports, parse_gateway_line, parse_rtt_line
from .measure import MeasureError, MeasureManager
from .ports import GATEWAY, PortError, PortManager
from .results import TONG_HOP
from .stats import NetworkState
from .t6 import CUT, RELAY_IDS
from .topology import SENSOR_NODES, TOPOLOGY_LIST

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "data", "wsn_dashboard.db")
DEFAULT_LOGS_DIR = os.path.join(os.path.dirname(BASE_DIR), "wsn_logs")

LOCAL_HOSTS = {"127.0.0.1", "::1"}


class PortsRequest(BaseModel):
    ports: Dict[str, Optional[str]]  # {"GW": "COM12", "N": "COM7", ...}; bo trong = khong cam
    baud: int = Field(default=115200, ge=9600, le=2000000)


class MeasureStartRequest(BaseModel):
    test: str = Field(..., pattern=r"^T[1-8]$")
    scenario: str = Field(default="", max_length=80)
    distance_m: Optional[float] = Field(default=None, ge=0, le=100000, allow_inf_nan=False)
    node_ids: List[int] = Field(default_factory=list)  # rong = moi node co du lieu


PERIOD_MIN_S, PERIOD_MAX_S, SLEEP_MIN_S = 3, 120, 30  # = wsn_cfg.h
CONFIG_REPLY_S = 3.0


class RunConfigRequest(BaseModel):
    period_s: int = Field(..., ge=PERIOD_MIN_S, le=PERIOD_MAX_S)
    sleep: bool = False


class T6MarkRequest(BaseModel):
    moc: Literal["rut_nguon", "cam_lai"]
    relay_id: Optional[int] = None  # chi can khi rut nguon


class SimulatorToggleRequest(BaseModel):
    enabled: bool
    interval_s: float = Field(default=3.0, ge=1.0, le=30.0)


class BlynkConfigRequest(BaseModel):
    enabled: bool = True
    token: Optional[str] = None
    server: str = Field(default="blynk.cloud")
    push_interval_s: float = Field(default=2.0, ge=1.0, le=60.0)
    event_code: str = Field(default="")


class BlynkTestRequest(BaseModel):
    token: Optional[str] = None
    server: Optional[str] = None


class ConnectionManager:
    """Manages active WebSocket clients and broadcasts JSON events safely from any thread."""

    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, payload: dict) -> None:
        if not self._clients:
            return
        dead: List[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    def broadcast_threadsafe(self, payload: dict) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(self.broadcast(payload), self._loop)


def create_app(
    initial_ports: Optional[Dict[str, str]] = None,
    initial_baud: int = 115200,
    initial_simulate: bool = False,
    db_path: str = DEFAULT_DB_PATH,
    logs_dir: str = DEFAULT_LOGS_DIR,
    initial_blynk_token: Optional[str] = None,
    initial_blynk_server: str = "blynk.cloud",
) -> FastAPI:
    db = WsnDatabase(db_path)
    state = NetworkState()
    ws_mgr = ConnectionManager()
    ingest_lock = threading.RLock()  # moi cong mot luong; xu ly tung dong mot
    measure = MeasureManager(logs_dir, db, state, ingest_lock)

    def on_blynk_status(st: dict) -> None:
        ws_mgr.broadcast_threadsafe({"type": "blynk_status", "data": st})

    blynk_cfg_path = os.path.join(os.path.dirname(os.path.abspath(db_path)), "blynk_config.json")
    blynk = BlynkBridge(config_path=blynk_cfg_path, on_status=on_blynk_status)
    if initial_blynk_token:
        blynk.configure(enabled=True, token=initial_blynk_token, server=initial_blynk_server)

    # Chu ky va che do ngu gateway dang phat. None = gateway chua bao (chua noi, hoac firmware cu)
    run_config: Dict[str, Any] = {"value": None}
    config_changed = threading.Condition()
    config_lock = threading.Lock()  # moi luc mot lenh doi cau hinh

    def set_run_config(value: Optional[dict]) -> None:
        with config_changed:
            run_config["value"] = value
            config_changed.notify_all()
        ws_mgr.broadcast_threadsafe({"type": "config", "data": value})

    def handle_incoming(msg: dict, now: float) -> None:
        msg_type = msg.get("type")
        if msg_type == "config":
            set_run_config({
                "period_s": msg.get("period_s"),
                "sleep": bool(msg.get("sleep")),
                "pending": msg.get("pending") or [],
            })
            return
        if msg.get("node_id") is None:
            return
        if msg_type == "telemetry":
            row, events = state.apply_telemetry(msg, now)
            db.insert_telemetry(row)
            measure.on_row("telemetry.csv", row)
            pdr_rows = state.get_pdr_summary()
            latest_ev_msg = events[0]["message"] if events else None
            blynk.queue_snapshot(state.nodes, pdr_rows, latest_event=latest_ev_msg)
            for ev in events:
                if ev.get("level") == "error":
                    blynk.send_alert_event(f"{ev.get('kind')}:{ev.get('node_id')}", ev.get("message", ""))
            ws_mgr.broadcast_threadsafe(
                {
                    "type": "telemetry",
                    "data": row,
                    "node": state.nodes.get(row["node_id"]),
                    "pdr": pdr_rows,
                    "events": events,
                }
            )
        elif msg_type == "node_status":
            row, evt = state.apply_node_status(msg, now)
            db.insert_node_status(row)
            measure.on_row("node_status.csv", row)
            pdr_rows = state.get_pdr_summary()
            blynk.queue_snapshot(state.nodes, pdr_rows, latest_event=evt.get("message"))
            if evt.get("level") == "error":
                blynk.send_alert_event(f"offline:{row['node_id']}", evt.get("message", ""))
            ws_mgr.broadcast_threadsafe(
                {
                    "type": "node_status",
                    "data": row,
                    "node": state.nodes.get(row["node_id"]),
                    "pdr": pdr_rows,
                    "events": [evt],
                }
            )

    def handle_node_line(name: str, line: str, now: float) -> None:
        sample = parse_rtt_line(line)
        if sample is None:
            return
        row = state.apply_rtt(*sample, now)
        db.insert_rtt(row)
        measure.on_row("rtt.csv", row)
        ws_mgr.broadcast_threadsafe({"type": "rtt", "data": row, "pdr": state.get_pdr_summary()})
        rtt_name = row["node"]
        reader = ports.readers.get(name)
        if reader is not None:
            reader.count_data()
            reader.set_warning(
                None if rtt_name == name else f"cổng này là của {rtt_name}, không phải {name}"
            )

    def handle_line(name: str, line: str, now: float) -> None:
        """Mot dong tu mot cong (that hoac gia lap). GW: JSON; node: RTT_CSV."""
        with ingest_lock:
            measure.on_raw(name, line, now)
            if name != GATEWAY:
                handle_node_line(name, line, now)
                return
            msg = parse_gateway_line(line)
            if msg is not None:
                ports.gateway.count_data()
                handle_incoming(msg, now)

    def on_source_change(name: str, alive: bool) -> None:
        """Nguon du lieu gateway (cong that / gia lap) vua mat: khong giu ONLINE cu."""
        if name == GATEWAY and not alive:
            state.mark_link_lost()
            set_run_config(None)
            blynk.queue_snapshot(state.nodes, state.get_pdr_summary())
            ws_mgr.broadcast_threadsafe({"type": "nodes", "data": state.get_snapshot()["nodes"]})

    def on_port_status(st: dict) -> None:
        on_source_change(st["name"], st["state"] == "connected")
        if st["name"] == GATEWAY and st["state"] == "connected" and run_config["value"] is None:
            ports.gateway.write_line("CFG?")
        ws_mgr.broadcast_threadsafe({"type": "ports_status", "data": ports.status()})

    def on_sim_status(st: dict) -> None:
        on_source_change(GATEWAY, st["enabled"])
        ws_mgr.broadcast_threadsafe({"type": "simulator_status", "data": st})

    ports = PortManager(
        os.path.join(os.path.dirname(os.path.abspath(db_path)), "ports.json"),
        handle_line,
        on_port_status,
    )
    simulator = DemoSimulator(handle_line, on_sim_status)

    def build_snapshot() -> dict:
        snap = state.get_snapshot()
        snap["topology"] = [n.to_dict() for n in TOPOLOGY_LIST]
        snap["ports_status"] = ports.status()
        snap["measure"] = measure.status()
        snap["config"] = run_config["value"]
        snap["simulator"] = simulator.status()
        snap["blynk"] = blynk.status()
        snap["ports"] = list_serial_ports()
        return snap

    async def tick_loop() -> None:
        """Nhip 2 s: cap nhat so dong tung cong; web khong thay nhip thi biet la mat server."""
        while True:
            await asyncio.sleep(2)
            await ws_mgr.broadcast(
                {"type": "ports_status", "data": ports.status(), "measure": measure.status()}
            )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ws_mgr.bind_loop(asyncio.get_running_loop())
        await asyncio.to_thread(measure.startup)
        blynk.start()
        if initial_ports:
            ports.apply(initial_ports, initial_baud, keep_saved=True)
        elif initial_simulate:
            simulator.start(interval_s=3.0)
        ticker = asyncio.create_task(tick_loop())
        try:
            yield
        finally:
            ticker.cancel()
            blynk.stop()
            simulator.stop()
            ports.disconnect_all()
            await asyncio.to_thread(measure.shutdown)
            db.close()

    app = FastAPI(title="WSN Temperature Dashboard Server", version="1.0.0", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))

    @app.get("/api/snapshot")
    async def api_snapshot() -> dict:
        return build_snapshot()

    @app.get("/api/history")
    async def api_history(
        node_id: Optional[int] = Query(default=None),
        minutes: Optional[int] = Query(default=60, ge=0, le=10080),
        session_only: bool = Query(default=False),
        limit: int = Query(default=2000, ge=10, le=10000),
    ) -> dict:
        since_epoch = (time.time() - minutes * 60) if (minutes and minutes > 0) else None
        sid = state.session_id if session_only else None
        rows = db.query_history(node_id=node_id, since_epoch=since_epoch, session_id=sid, limit=limit)
        return {"count": len(rows), "points": rows}

    @app.get("/api/pdr")
    async def api_pdr() -> dict:
        return {"session_id": state.session_id, "rows": state.get_pdr_summary()}

    @app.get("/api/events")
    async def api_events(limit: int = Query(default=80, ge=1, le=200)) -> dict:
        return {"events": state.get_snapshot()["events"][:limit]}

    @app.get("/api/serial/ports")
    async def api_serial_ports() -> dict:
        return {"ports": list_serial_ports(), "ports_status": ports.status()}

    @app.post("/api/ports/connect")
    def api_ports_connect(req: PortsRequest) -> dict:
        try:
            if simulator.status()["enabled"]:
                simulator.stop()
            return {"ports_status": ports.apply(req.ports, req.baud)}
        except PortError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/ports/disconnect")
    def api_ports_disconnect() -> dict:
        return {"ports_status": ports.disconnect_all()}

    @app.post("/api/simulator/toggle")
    def api_simulator_toggle(req: SimulatorToggleRequest) -> dict:
        if req.enabled:
            if measure.current is not None:
                raise HTTPException(status_code=409, detail="Đang đo: kết thúc phiên trước khi bật giả lập.")
            ports.disconnect_all()  # khong tron du lieu gia voi du lieu that
            sim = simulator.start(req.interval_s)
        else:
            sim = simulator.stop()
        return {"simulator": sim, "ports_status": ports.status()}

    @app.get("/api/blynk/status")
    async def api_blynk_status() -> dict:
        return {"blynk": blynk.status()}

    @app.post("/api/blynk/config")
    async def api_blynk_config(req: BlynkConfigRequest) -> dict:
        st = blynk.configure(
            enabled=req.enabled,
            token=req.token,
            server=req.server,
            push_interval_s=req.push_interval_s,
            event_code=req.event_code,
        )
        if st["enabled"] and st["has_token"]:
            blynk.queue_snapshot(state.nodes, state.get_pdr_summary())
        return {"blynk": st}

    @app.post("/api/blynk/test")
    async def api_blynk_test(req: BlynkTestRequest) -> dict:
        res = await asyncio.to_thread(blynk.test_connection, req.token, req.server)
        return res

    @app.post("/api/config")
    def api_config(req: RunConfigRequest) -> dict:
        """Doi chu ky / che do ngu: gui lenh cho gateway, doi gateway bao lai dung gia tri do."""
        if req.sleep and req.period_s < SLEEP_MIN_S:
            raise HTTPException(status_code=400, detail=f"Chế độ ngủ cần chu kỳ từ {SLEEP_MIN_S} s trở lên.")
        if measure.current is not None:
            raise HTTPException(status_code=409, detail="Đang đo: kết thúc phiên trước khi đổi chu kỳ.")
        source = simulator if simulator.status()["enabled"] else ports.gateway

        def applied() -> bool:
            v = run_config["value"]
            return v is not None and (v["period_s"], v["sleep"]) == (req.period_s, req.sleep)

        with config_lock:
            for _ in range(2):  # dong lenh co the hong tren duong day: gui lai mot lan
                if not source.write_line(f"CFG {req.period_s} {int(req.sleep)}"):
                    raise HTTPException(status_code=409, detail="Chưa kết nối cổng gateway.")
                with config_changed:
                    if config_changed.wait_for(applied, timeout=CONFIG_REPLY_S / 2):
                        return {"config": run_config["value"]}
        raise HTTPException(
            status_code=504,
            detail="Gateway không trả lời. Kiểm tra gateway đã nạp firmware mới và đúng cổng COM.",
        )

    async def broadcast_snapshot() -> None:
        await ws_mgr.broadcast({"type": "snapshot", "data": build_snapshot()})

    @app.post("/api/measure/start")
    async def api_measure_start(req: MeasureStartRequest) -> dict:
        known = {n.id for n in SENSOR_NODES}
        if not set(req.node_ids) <= known:
            raise HTTPException(status_code=400, detail="Có ID node không nằm trong topology")
        simulated = bool(simulator.status()["enabled"])
        active = {
            name: ("GIA LAP" if simulated else r["port"])
            for name, r in ports.status()["readers"].items()
            if simulated or r["state"] != "disconnected"
        }
        try:
            st = await asyncio.to_thread(
                measure.start, req.test, req.scenario, req.distance_m, sorted(set(req.node_ids)), active, simulated,
                run_config["value"],
            )
        except MeasureError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        await broadcast_snapshot()
        return {"measure": st}

    @app.post("/api/measure/stop")
    async def api_measure_stop() -> dict:
        try:
            st = await asyncio.to_thread(measure.stop)
        except MeasureError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        await broadcast_snapshot()
        return {"measure": st}

    @app.post("/api/measure/t6")
    def api_measure_t6(req: T6MarkRequest) -> dict:
        if req.moc == CUT and req.relay_id not in RELAY_IDS:
            raise HTTPException(status_code=400, detail="Chọn relay N, N1 hoặc N2")
        try:
            return {"measure": measure.mark_t6(req.moc, req.relay_id)}
        except MeasureError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    def find_session(sid: str):
        try:
            return measure.find(sid)
        except KeyError:
            raise HTTPException(status_code=404, detail="Không có phiên đo này trong wsn_logs")

    @app.get("/api/sessions")
    def api_sessions() -> dict:
        return {"sessions": measure.sessions()}

    @app.post("/api/sessions/{sid}/retry")
    def api_session_retry(sid: str) -> dict:
        find_session(sid)
        try:
            return {"measure": measure.retry(sid), "sessions": measure.sessions()}
        except MeasureError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/api/sessions/{sid}/open")
    def api_session_open(sid: str, request: Request) -> dict:
        """Mo thu muc phien do bang Explorer. Chi khi web dang mo tren chinh may nay."""
        host = (request.url.hostname or "").lower()
        client = request.client.host if request.client else ""
        if client not in LOCAL_HOSTS or host not in LOCAL_HOSTS | {"localhost"}:
            raise HTTPException(status_code=403, detail="Chỉ mở được thư mục khi truy cập từ http://127.0.0.1")
        folder, _ = find_session(sid)
        if not hasattr(os, "startfile"):
            raise HTTPException(status_code=501, detail="Chỉ hỗ trợ trên Windows")
        os.startfile(folder)
        return {"ok": True, "dir": folder}

    @app.get("/api/sessions/{sid}/files/{name}")
    def api_session_file(sid: str, name: str) -> FileResponse:
        folder, _ = find_session(sid)
        if name not in measure.files(folder):
            raise HTTPException(status_code=404, detail="Phiên này không có file đó")
        return FileResponse(os.path.join(folder, name), filename=f"{sid}_{name}",
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/export/tong_hop.csv")
    def export_tong_hop() -> FileResponse:
        path = os.path.join(measure.logs_dir, TONG_HOP)
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail="Chưa có phiên đo nào kết thúc")
        return FileResponse(path, media_type="text/csv", filename=TONG_HOP,
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/session/reset")
    async def api_session_reset() -> dict:
        if measure.current is not None:
            raise HTTPException(status_code=409, detail="Đang đo: hãy bấm Kết thúc đo trước khi reset.")
        info = state.reset_session()
        snap = build_snapshot()
        await ws_mgr.broadcast({"type": "snapshot", "data": snap})
        return {"reset": info, "snapshot": snap}

    @app.post("/api/ingest")
    async def api_ingest(payload: Dict[str, Any]) -> dict:
        """HTTP JSON ingest endpoint (compatible with Gateway UART JSON schema)."""
        if payload.get("type") not in ("telemetry", "node_status") or payload.get("node_id") is None:
            raise HTTPException(status_code=400, detail="Payload must include 'type' and 'node_id'")
        with ingest_lock:
            measure.on_raw(GATEWAY, json.dumps(payload, ensure_ascii=False), time.time())
            handle_incoming(payload, time.time())
        return {"ok": True}

    @app.get("/api/export/telemetry.csv")
    async def export_telemetry_csv(
        node_id: Optional[int] = Query(default=None),
        minutes: Optional[int] = Query(default=None, ge=0),
        session_only: bool = Query(default=False),
    ) -> Response:
        since_epoch = (time.time() - minutes * 60) if (minutes and minutes > 0) else None
        sid = state.session_id if session_only else None
        rows = db.query_telemetry_rows(node_id=node_id, since_epoch=since_epoch, session_id=sid)
        rtt_since = since_epoch - RTT_MATCH_WINDOW_S if since_epoch else None
        merge_rtt(rows, db.query_rtt_rows(since_epoch=rtt_since, session_id=sid))
        sessions = db.query_sessions()
        for r in rows:
            info = sessions.get(r["session_id"], {})
            r.update({k: info.get(k) for k in ("test", "scenario", "distance_m")})
        data = rows_to_csv_bytes(rows, SESSION_TELEMETRY_FIELDS)
        filename = f"wsn_telemetry_{state.session_id}.csv"
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/export/summary.csv")
    async def export_summary_csv() -> Response:
        rows = state.get_pdr_summary()
        for r in rows:
            r["session_id"] = state.session_id
        data = rows_to_csv_bytes(rows, SUMMARY_CSV_FIELDS)
        filename = f"wsn_pdr_summary_{state.session_id}.csv"
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws_mgr.connect(ws)
        try:
            await ws.send_json({"type": "snapshot", "data": build_snapshot()})
            while True:
                # Keep connection alive; ignore client pings/messages
                await ws.receive_text()
        except WebSocketDisconnect:
            ws_mgr.disconnect(ws)
        except Exception:
            ws_mgr.disconnect(ws)

    return app
