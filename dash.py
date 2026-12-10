"""The car dash unit: reads the car, shows health, code meanings and oil reminders.

    python dash.py                       find the adapter by itself
    python dash.py --port /dev/ttyUSB0   a USB adapter
    python dash.py --port bt:AA:BB:CC:DD:EE:FF   a paired Bluetooth adapter
    python dash.py --port tcp:192.168.0.10:35000 a Wi-Fi adapter
    python dash.py --demo                fake data, no car needed
    python dash.py --no-display          no screen: use the phone page only

The phone page is at http://<this unit's address>:8000/dash once started with --host 0.0.0.0.
"""
import argparse
import os
import signal
import sys
import threading
from pathlib import Path

import db
import obd
import runtime
from alerts import make_buzzer
from clock import Clock
from dashboard import Dashboard
from maintenance import Maintenance
from monitor import DemoSource, Monitor, ObdSource

PORT_CANDIDATES = ("/dev/rfcomm0", "/dev/ttyUSB0", "/dev/ttyACM0", "/dev/ttyUSB1")


def find_port(explicit: str | None) -> str:
    """The port to use. Without --port, the first adapter that exists right now."""
    if explicit:
        return explicit
    for candidate in PORT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return PORT_CANDIDATES[0]


def build(args) -> tuple[Monitor, Dashboard]:
    maintenance = Maintenance()
    if maintenance.load_problem:
        print(maintenance.load_problem)
    if args.demo:
        codes = [c.strip().upper() for c in args.demo_codes.split(",") if c.strip()]
        source = DemoSource(codes=codes)
    else:
        # Looked up again on every retry, so plugging the adapter in later works.
        source = ObdSource(lambda: obd.open_target(find_port(args.port)))
    monitor = Monitor(source, maintenance, demo=args.demo)
    dashboard = Dashboard(monitor, maintenance, Clock(), make_buzzer())
    monitor.on_cycle = dashboard.tick
    return monitor, dashboard


def start_web(host: str, port: int):
    import uvicorn

    from app import app
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, name="web", daemon=True)
    thread.start()
    return server, thread


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Car dash unit")
    ap.add_argument("--port", default=os.environ.get("OBD_PORT"),
                    help="serial port, bt:MAC, or tcp:host:port (default: find one)")
    ap.add_argument("--demo", action="store_true", help="use fake data instead of a car")
    ap.add_argument("--demo-codes", default="P0420", help="codes the demo car reports")
    ap.add_argument("--no-display", action="store_true", help="skip the screen")
    ap.add_argument("--windowed", action="store_true", help="a window instead of fullscreen")
    ap.add_argument("--size", default="800x480", help="screen size, default 800x480")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--http-port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--no-web", action="store_true", help="do not start the phone page")
    args = ap.parse_args(argv)

    db.init_db()
    monitor, dashboard = build(args)
    runtime.dashboard = dashboard
    monitor.start()

    server = None
    if not args.no_web:
        server, _ = start_web(args.host, args.http_port)
        print(f"Phone page: http://{args.host}:{args.http_port}/dash")

    stop = threading.Event()
    try:
        if args.no_display:
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
            stop.wait()
        else:
            run_screen(args, dashboard, stop)
    except KeyboardInterrupt:
        pass
    finally:
        monitor.stop()  # also saves the oil count
        if server:
            server.should_exit = True
    return 0


def run_screen(args, dashboard, stop) -> None:
    try:
        import pygame

        from dash_ui import DashUI, run_display
        w, h = (int(n) for n in args.size.lower().split("x"))
        signal.signal(signal.SIGTERM, lambda *_: pygame.event.post(pygame.event.Event(pygame.QUIT)))
        run_display(DashUI(dashboard.view, dashboard), fullscreen=not args.windowed, size=(w, h))
    except Exception as exc:  # no screen attached, bad size, pygame missing
        print(f"Display not available ({exc}). Continuing with the phone page only.",
              file=sys.stderr)
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        stop.wait()


if __name__ == "__main__":
    sys.exit(main())
