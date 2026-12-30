"""Poll the Golf and write decoded samples plus raw frames to JSONL."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import sys
import time

from volkswagen.adapter import AdapterError
from volkswagen.cli import add_source_args, default_log_path, open_bus, session_kwargs
from volkswagen.obd import ObdSession
from volkswagen.poll import collect_dtc_codes


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    add_source_args(parser)
    parser.add_argument("--output", help="New JSONL path (default: volkswagen/logs/session-*.jsonl)")
    parser.add_argument("--interval", type=float, default=0.25)
    parser.add_argument("--raw-listen", action="store_true",
                        help="Listen-only raw capture instead of active OBD polling")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.replay:
        parser.error("log.py records live or simulated data; replay an existing file with server.py --replay")
    from pathlib import Path
    path = Path(args.output) if args.output else default_log_path("capture" if args.raw_listen else "session")
    if path.exists():
        raise SystemExit(f"Refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    bus = open_bus(args, listen_only=args.raw_listen)
    started = time.monotonic()
    count = 0
    try:
        with path.open("x", buffering=1) as handle:
            meta = {
                "type": "meta",
                "started_utc": datetime.now(timezone.utc).isoformat(),
                "source": "simulate" if args.simulate else "adapter",
                "bitrate": args.bitrate,
                "mode": "listen" if args.raw_listen else "obd-poll",
            }
            handle.write(json.dumps(meta) + "\n")
            print(f"Logging to {path}", flush=True)
            if args.raw_listen:
                deadline = started + args.seconds if args.seconds is not None else None
                while deadline is None or time.monotonic() < deadline:
                    frame = bus.recv(timeout=0.1)
                    if frame is None or frame.echo:
                        continue
                    record = frame.as_record()
                    record["type"] = "frame"
                    handle.write(json.dumps(record) + "\n")
                    count += 1
            else:
                session = ObdSession(bus, **session_kwargs(args))
                session.discover_supported()
                dtcs = collect_dtc_codes(session)
                while True:
                    sample = session.poll_live()
                    record = {
                        "type": "sample",
                        "elapsed_s": round(time.monotonic() - started, 3),
                        "pids": sample["pids"],
                        "dtcs": dtcs,
                    }
                    handle.write(json.dumps(record) + "\n")
                    for reply in sample.get("raw") or []:
                        handle.write(json.dumps({"type": "obd", **reply}) + "\n")
                    count += 1
                    print(f"sample {count}", flush=True)
                    if args.seconds is not None and time.monotonic() - started >= args.seconds:
                        break
                    time.sleep(max(0.05, args.interval))
    except KeyboardInterrupt:
        print("\nStopping logger…", flush=True)
    finally:
        bus.close()
    print(f"Wrote {count} records to {path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AdapterError, OSError, RuntimeError) as exc:
        print(f"Log error: {exc}", file=sys.stderr)
        raise SystemExit(1)
