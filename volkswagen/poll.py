"""Live-poll common OBD2 PIDs from the Golf (or the simulator)."""

from __future__ import annotations

import argparse
import json
import sys
import time

from volkswagen.adapter import AdapterError
from volkswagen.cli import add_source_args, open_bus, session_kwargs
from volkswagen.obd import ObdSession
from volkswagen.pids import LIVE_PIDS, PID_NAMES
from volkswagen.simulate import ReplayBus


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    add_source_args(parser)
    parser.add_argument("--once", action="store_true", help="Discover, print one sample, then exit")
    parser.add_argument("--interval", type=float, default=0.25, help="Seconds between live samples")
    parser.add_argument("--pid", action="append", choices=sorted(PID_NAMES),
                        help="Limit polling to named PIDs; repeatable")
    parser.add_argument("--json", action="store_true", help="Print samples as JSON lines")
    return parser


def format_sample(sample, dtcs=None):
    parts = []
    labels = [
        ("rpm", "RPM", "{:.0f}"),
        ("speed_kph", "SPD", "{:.0f} km/h"),
        ("coolant_c", "CLT", "{:.0f} °C"),
        ("throttle_pct", "TPS", "{:.1f}%"),
        ("intake_c", "IAT", "{:.0f} °C"),
        ("fuel_pct", "FUEL", "{:.0f}%"),
        ("voltage_v", "BAT", "{:.2f} V"),
        ("engine_load", "LOAD", "{:.0f}%"),
    ]
    pids = sample.get("pids", {})
    for key, label, fmt in labels:
        item = pids.get(key)
        if item and item.get("value") is not None:
            parts.append(f"{label} {fmt.format(item['value'])}")
    if dtcs:
        stored = ",".join(dtcs.get("stored") or []) or "none"
        parts.append(f"DTC {stored}")
    return "  ".join(parts) if parts else "no PID replies"


def collect_dtc_codes(session):
    result = session.read_dtcs()
    codes = {"stored": [], "pending": []}
    for kind in codes:
        for reply in result[kind]:
            if reply.decoded:
                codes[kind].extend(reply.decoded.get("codes") or [])
    return codes


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    pids = tuple(PID_NAMES[name] for name in args.pid) if args.pid else LIVE_PIDS
    bus = open_bus(args, listen_only=False)
    started = time.monotonic()
    if isinstance(bus, ReplayBus):
        try:
            print(f"{bus.product} | replaying decoded samples", flush=True)
            while True:
                sample = bus.current_sample()
                if args.json:
                    print(json.dumps(sample), flush=True)
                else:
                    print(format_sample(sample, sample.get("dtcs")), flush=True)
                if args.once:
                    return 0
                if args.seconds is not None and time.monotonic() - started >= args.seconds:
                    return 0
                time.sleep(max(0.05, args.interval))
        except KeyboardInterrupt:
            print("\nStopping replay…", flush=True)
            return 0
        finally:
            bus.close()
    session = ObdSession(bus, **session_kwargs(args))
    try:
        print(f"{bus.product} | polling OBD2 | {'simulate' if args.simulate else 'adapter'}", flush=True)
        supported = session.discover_supported()
        if supported:
            ids = sorted({pid for reply in supported for pid in (reply.decoded or {}).get("supported") or []})
            print("Supported PIDs: " + ", ".join(f"{pid:02X}" for pid in ids), flush=True)
        else:
            print("No supported-PID reply yet; polling the default live set.", flush=True)
        dtcs = collect_dtc_codes(session)
        print("Stored DTCs: " + (", ".join(dtcs["stored"]) or "none"), flush=True)
        print("Pending DTCs: " + (", ".join(dtcs["pending"]) or "none"), flush=True)
        while True:
            sample = session.poll_live(pids)
            sample["dtcs"] = dtcs
            sample["elapsed_s"] = round(time.monotonic() - started, 3)
            if args.json:
                print(json.dumps(sample), flush=True)
            else:
                print(format_sample(sample, dtcs), flush=True)
            if args.once:
                return 0
            if args.seconds is not None and time.monotonic() - started >= args.seconds:
                return 0
            time.sleep(max(0.05, args.interval))
    except KeyboardInterrupt:
        print("\nStopping poll…", flush=True)
        return 0
    finally:
        bus.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AdapterError, OSError, RuntimeError) as exc:
        print(f"Poll error: {exc}", file=sys.stderr)
        raise SystemExit(1)
