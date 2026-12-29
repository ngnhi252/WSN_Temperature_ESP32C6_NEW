"""FastAPI local server with WebSocket realtime broadcast, SQLite storage, and REST APIs."""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, Set

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .blynk import BlynkBridge
from .database import SUMMARY_CSV_FIELDS, TELEMETRY_CSV_FIELDS, WsnDatabase, rows_to_csv_bytes
from .ingest import DemoSimulator, SerialGatewayReader, list_serial_ports
from .stats import NetworkState
from .topology import TOPOLOGY_LIST

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "data", "wsn_dashboard.db")


class SerialConnectRequest(BaseModel):
    port: str = Field(..., min_length=1)
    baud: int = Field(default=115200, ge=9600, le=2000000)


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
    initial_port: Optional[str] = None,
    initial_baud: int = 115200,
    initial_simulate: bool = False,
    db_path: str = DEFAULT_DB_PATH,
    initial_blynk_token: Optional[str] = None,
    initial_blynk_server: str = "blynk.cloud",
) -> FastAPI:
    db = WsnDatabase(db_path)
    state = NetworkState()
    ws_mgr = ConnectionManager()

    def on_blynk_status(st: dict) -> None:
        ws_mgr.broadcast_threadsafe({"type": "blynk_status", "data": st})

    blynk_cfg_path = os.path.join(os.path.dirname(os.path.abspath(db_path)), "blynk_config.json")
    blynk = BlynkBridge(config_path=blynk_cfg_path, on_status=on_blynk_status)
    if initial_blynk_token:
        blynk.configure(enabled=True, token=initial_blynk_token, server=initial_blynk_server)

    def handle_incoming(msg: dict, now: float) -> None:
        msg_type = msg.get("type")
        if msg.get("node_id") is None:
            return
        if msg_type == "telemetry":
            row, events = state.apply_telemetry(msg, now)
            db.insert_telemetry(row)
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

    def on_serial_status(st: dict) -> None:
        ws_mgr.broadcast_threadsafe({"type": "serial_status", "data": st})

    def on_sim_status(st: dict) -> None:
        ws_mgr.broadcast_threadsafe({"type": "simulator_status", "data": st})

    serial_reader = SerialGatewayReader(handle_incoming, on_serial_status)
    simulator = DemoSimulator(handle_incoming, on_sim_status)

    def build_snapshot() -> dict:
        snap = state.get_snapshot()
        snap["topology"] = [n.to_dict() for n in TOPOLOGY_LIST]
        snap["serial"] = serial_reader.status()
        snap["simulator"] = simulator.status()
        snap["blynk"] = blynk.status()
        snap["ports"] = list_serial_ports()
        return snap

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ws_mgr.bind_loop(asyncio.get_running_loop())
        blynk.start()
        if initial_port:
            serial_reader.connect(initial_port, initial_baud)
        elif initial_simulate:
            simulator.start(interval_s=3.0)
        try:
            yield
        finally:
            blynk.stop()
            simulator.stop()
            serial_reader.disconnect()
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
        return {"ports": list_serial_ports(), "serial": serial_reader.status()}

    @app.post("/api/serial/connect")
    async def api_serial_connect(req: SerialConnectRequest) -> dict:
        if simulator.status()["enabled"]:
            simulator.stop()
        st = serial_reader.connect(req.port, req.baud)
        return {"serial": st, "simulator": simulator.status()}

    @app.post("/api/serial/disconnect")
    async def api_serial_disconnect() -> dict:
        st = serial_reader.disconnect()
        return {"serial": st}

    @app.post("/api/simulator/toggle")
    async def api_simulator_toggle(req: SimulatorToggleRequest) -> dict:
        if req.enabled:
            if serial_reader.status()["state"] in ("connected", "connecting"):
                serial_reader.disconnect()
            sim = simulator.start(req.interval_s)
        else:
            sim = simulator.stop()
        return {"simulator": sim, "serial": serial_reader.status()}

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

    @app.post("/api/session/reset")
    async def api_session_reset() -> dict:
        info = state.reset_session()
        snap = build_snapshot()
        await ws_mgr.broadcast({"type": "snapshot", "data": snap})
        return {"reset": info, "snapshot": snap}

    @app.post("/api/ingest")
    async def api_ingest(payload: Dict[str, Any]) -> dict:
        """HTTP JSON ingest endpoint (compatible with Gateway UART JSON schema)."""
        if payload.get("type") not in ("telemetry", "node_status") or payload.get("node_id") is None:
            raise HTTPException(status_code=400, detail="Payload must include 'type' and 'node_id'")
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
        data = rows_to_csv_bytes(rows, TELEMETRY_CSV_FIELDS)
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
