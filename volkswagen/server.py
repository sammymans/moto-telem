"""Local web UI for live Volkswagen OBD2 gauges.

Serves volkswagen/ui and a JSON/SSE API. Use --simulate or --replay when the
car and adapter are not attached.
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlparse

from volkswagen.adapter import AdapterError
from volkswagen.cli import add_source_args, open_bus, session_kwargs
from volkswagen.obd import ObdSession
from volkswagen.poll import collect_dtc_codes
from volkswagen.simulate import ReplayBus


UI_DIR = Path(__file__).with_name("ui")
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json",
}


class LiveState:
    def __init__(self):
        self.lock = threading.Lock()
        self.snapshot = {
            "status": "starting",
            "source": "",
            "product": "",
            "updated_s": 0,
            "pids": {},
            "dtcs": {"stored": [], "pending": []},
            "supported": [],
            "error": None,
        }
        self.history = []

    def update(self, **changes):
        with self.lock:
            self.snapshot.update(changes)
            self.snapshot["updated_s"] = time.time()
            pids = self.snapshot.get("pids") or {}
            point = {
                "t": self.snapshot["updated_s"],
                "rpm": (pids.get("rpm") or {}).get("value"),
                "speed_kph": (pids.get("speed_kph") or {}).get("value"),
            }
            self.history.append(point)
            self.history = self.history[-120:]

    def read(self):
        with self.lock:
            data = dict(self.snapshot)
            data["history"] = list(self.history)
            return data


STATE = LiveState()
STOP = threading.Event()


def poll_loop(args):
    source = "simulate" if args.simulate else "replay" if args.replay else "adapter"
    try:
        bus = open_bus(args, listen_only=False)
    except (AdapterError, OSError, ValueError) as exc:
        STATE.update(status="error", source=source, error=str(exc), product="")
        return
    STATE.update(status="connected", source=source, product=getattr(bus, "product", source), error=None)
    try:
        if isinstance(bus, ReplayBus):
            while not STOP.is_set():
                sample = bus.current_sample()
                STATE.update(status="replaying", pids=sample.get("pids") or {},
                             dtcs=sample.get("dtcs") or {"stored": [], "pending": []})
                STOP.wait(args.interval)
            return
        session = ObdSession(bus, **session_kwargs(args))
        session.discover_supported()
        dtcs = collect_dtc_codes(session)
        STATE.update(supported=sorted(session.supported), dtcs=dtcs)
        while not STOP.is_set():
            sample = session.poll_live()
            STATE.update(status="live", pids=sample["pids"], dtcs=dtcs,
                         supported=sorted(session.supported), error=None)
            STOP.wait(args.interval)
    except Exception as exc:  # Keep the UI up and show the failure.
        STATE.update(status="error", error=str(exc))
    finally:
        bus.close()
        if STATE.read()["status"] != "error":
            STATE.update(status="stopped")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

    def _send(self, code, body, content_type):
        payload = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/live":
            self._send(200, json.dumps(STATE.read()), "application/json")
            return
        if path == "/api/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                while not STOP.is_set():
                    payload = json.dumps(STATE.read())
                    self.wfile.write(f"data: {payload}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(0.2)
            except BrokenPipeError:
                return
            return
        relative = "index.html" if path in {"/", "/index.html"} else path.lstrip("/")
        target = (UI_DIR / relative).resolve()
        if UI_DIR.resolve() not in target.parents and target != UI_DIR.resolve():
            self._send(403, "forbidden", "text/plain")
            return
        if not target.is_file():
            self._send(404, "not found", "text/plain")
            return
        self._send(200, target.read_bytes(), STATIC_TYPES.get(target.suffix, "application/octet-stream"))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    add_source_args(parser)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--interval", type=float, default=0.25)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    STOP.clear()
    worker = threading.Thread(target=poll_loop, args=(args,), daemon=True)
    worker.start()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Volkswagen live UI: http://{args.host}:{args.port}/", flush=True)
    print("Mode: " + ("simulate" if args.simulate else "replay" if args.replay else "adapter"), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping UI…", flush=True)
    finally:
        STOP.set()
        server.server_close()
        worker.join(timeout=2)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OSError as exc:
        print(f"UI server error: {exc}", file=sys.stderr)
        raise SystemExit(1)
