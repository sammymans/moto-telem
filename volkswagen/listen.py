"""Passive or adapter-identify capture on the SH-C31G for the Golf OBD CAN bus.

Defaults to listen-only at 500 kbit/s, matching the verified motorcycle adapter
timing. Use --normal only when a second node must ACK. This script does not
send OBD requests.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time

from volkswagen.adapter import AdapterError, list_adapters, validate_seconds
from volkswagen.cli import add_source_args, open_bus


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    add_source_args(parser)
    parser.add_argument("--list", action="store_true", help="Identify adapters without starting CAN")
    parser.add_argument("--normal", action="store_true",
                        help="Enable normal CAN receive mode (ACKs and error signalling)")
    parser.add_argument("--output", type=Path,
                        help="Save every frame as JSONL (new file)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list:
        found = list_adapters()
        if not found:
            raise SystemExit("No gs_usb adapters found. Check USB visibility.")
        for item in found:
            mark = " (ours)" if item["ours"] else ""
            print(f"{item['product']}  USB 1d50:606f  serial={item['serial']}{mark}")
        return 0
    if args.simulate or args.replay:
        parser.error("listen.py talks to the adapter or --list; use poll/server --simulate for a dry run")
    validate_seconds(args.seconds)
    listen_only = not args.normal
    counts = Counter()
    received = errors = echoes = 0
    started = time.monotonic()
    deadline = started + args.seconds if args.seconds is not None else None
    log = None
    if args.output:
        if args.output.exists():
            raise SystemExit(f"Refusing to overwrite {args.output}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        log = args.output.open("x", buffering=1)
    bus = open_bus(args, listen_only=listen_only)
    try:
        mode = "LISTEN ONLY" if listen_only else "NORMAL (ACKs/error signalling enabled)"
        duration = f"for {args.seconds:g}s" if args.seconds is not None else "until Ctrl+C"
        print(f"{bus.product} | {args.bitrate} bit/s | {mode} | {duration}", flush=True)
        print("Volkswagen OBD CAN is typically ISO 15765-4 at 500 kbit/s.", flush=True)
        print("  ELAPSED      CAN ID   TYPE   DLC  DATA", flush=True)
        while deadline is None or time.monotonic() < deadline:
            frame = bus.recv(timeout=0.1)
            if frame is None:
                continue
            if frame.echo:
                echoes += 1
                continue
            if frame.error:
                errors += 1
            else:
                received += 1
                counts[(hex(frame.can_id), frame.extended, frame.remote)] += 1
            kind = "ERR" if frame.error else "EXT" if frame.extended else "STD"
            data = "RTR" if frame.remote else frame.data.hex(" ").upper()
            print(f"{frame.elapsed_s:9.3f}  {frame.can_id:10X}   {kind}    {frame.dlc}  {data}", flush=True)
            if log:
                log.write(json.dumps(frame.as_record()) + "\n")
    except KeyboardInterrupt:
        print("\nStopping listener…", flush=True)
    finally:
        bus.close()
        if log:
            log.close()
    print(f"Received {received} CAN frames; {errors} error frames; {echoes} TX echoes.")
    for (can_id, extended, remote), count in counts.most_common():
        print(f"  {can_id} extended={extended} remote={remote}: {count}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AdapterError, OSError) as exc:
        print(f"Listener error: {exc}", file=sys.stderr)
        raise SystemExit(1)
