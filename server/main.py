"""CLI entrypoint for the WSN Temperature Local Dashboard Server."""

from __future__ import annotations

import argparse
import os
import socket

import uvicorn

from .app import DEFAULT_DB_PATH, DEFAULT_LOGS_DIR, create_app
from .ports import GATEWAY, PortError, parse_node_ports


def _lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="WSN Temperature Local Server (FastAPI + WebSocket + SQLite + Dashboard)"
    )
    parser.add_argument("--host", default="0.0.0.0", help="Dia chi lang nghe (mac dinh 0.0.0.0 de xem qua LAN)")
    parser.add_argument("--web-port", type=int, default=8000, help="Cong HTTP/WebSocket (mac dinh 8000)")
    parser.add_argument("--port", default=None, help="Cong COM cua Gateway (vd: COM5). Bo trong de chon tren giao dien.")
    parser.add_argument("--node-ports", default=None,
                        help='Cong COM cua cac node, vd: "N=COM7,N1=COM10,N1.1=COM11". Bo trong de chon tren web.')
    parser.add_argument("--baud", type=int, default=115200, help="Toc do baud UART (mac dinh 115200)")
    parser.add_argument("--simulate", action="store_true", help="Bat che do gia lap 5 node de thu giao dien khong can mach")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help="Duong dan file SQLite")
    parser.add_argument("--logs-dir", default=DEFAULT_LOGS_DIR, help="Thu muc goc luu ket qua do (mac dinh wsn_logs)")
    parser.add_argument("--blynk-token", default=None, help="Blynk Auth Token (tuy chon, co the nhap tren web)")
    parser.add_argument("--blynk-server", default="blynk.cloud", help="Blynk Cloud host (mac dinh blynk.cloud)")
    args = parser.parse_args()
    try:
        initial_ports = parse_node_ports(args.node_ports)
    except PortError as exc:
        parser.error(f"--node-ports: {exc}")
    if args.port:
        initial_ports[GATEWAY] = args.port

    lan_ip = _lan_ip()
    print("=" * 64)
    print("  WSN TEMPERATURE DASHBOARD SERVER (ESP32-C6 ZIGBEE)")
    print("=" * 64)
    print(f"  Local URL : http://127.0.0.1:{args.web_port}")
    if args.host == "0.0.0.0":
        print(f"  LAN URL   : http://{lan_ip}:{args.web_port}")
    if args.port:
        print(f"  Gateway   : {args.port} @ {args.baud} baud")
    elif args.simulate:
        print("  Che do    : GIA LAP (Demo Simulator)")
    else:
        print("  Gateway   : Chua ket noi (chon cong COM hoac bat Gia lap tren giao dien)")
    for name, port in initial_ports.items():
        if name != GATEWAY:
            print(f"  Node {name:<5}: {port}")
    print(f"  SQLite DB : {os.path.abspath(args.db)}")
    print(f"  Ket qua do: {os.path.abspath(args.logs_dir)}")
    print("=" * 64)

    app = create_app(
        initial_ports=initial_ports,
        initial_baud=args.baud,
        initial_simulate=args.simulate,
        db_path=args.db,
        logs_dir=args.logs_dir,
        initial_blynk_token=args.blynk_token,
        initial_blynk_server=args.blynk_server,
    )
    uvicorn.run(app, host=args.host, port=args.web_port, log_level="info",
                timeout_graceful_shutdown=3)  # khong cho trinh duyet dong tab roi moi tat


if __name__ == "__main__":
    main()
