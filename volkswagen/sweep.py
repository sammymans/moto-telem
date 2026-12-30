"""Discover a working Volkswagen OBD2 address, bitrate, and supported PIDs.

Unlike the motorcycle 82-case suite, this helper stays on ISO 15765-4 defaults:
11-bit 500 kbit/s first, then 29-bit 500 kbit/s, then 250 kbit/s if needed.
It stops at the first combination that returns a Mode 01 PID 00 reply.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from volkswagen.adapter import AdapterError, GsUsbAdapter
from volkswagen.cli import add_source_args
from volkswagen.iso15765 import FUNCTIONAL_11, FUNCTIONAL_29, PAD_BYTES, PHYSICAL_11
from volkswagen.obd import ObdSession
from volkswagen.simulate import SimulatedBus


PLAN = [
    {"bitrate": 500000, "request_id": FUNCTIONAL_11, "extended": False, "label": "11-bit functional 500k"},
    {"bitrate": 500000, "request_id": 0x7E0, "extended": False, "label": "11-bit physical 7E0 500k"},
    {"bitrate": 500000, "request_id": FUNCTIONAL_29, "extended": True, "label": "29-bit functional 500k"},
    {"bitrate": 250000, "request_id": FUNCTIONAL_11, "extended": False, "label": "11-bit functional 250k"},
]


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    add_source_args(parser)
    parser.add_argument("--dry-run", action="store_true", help="Print the plan without USB or simulator I/O")
    parser.add_argument("--output", type=Path, help="Write the discovery summary JSON")
    parser.add_argument("--all-physical", action="store_true",
                        help="Also try 7E1–7E7 at 500 kbit/s if functional addressing is silent")
    return parser


def cases(all_physical=False):
    plan = list(PLAN)
    if all_physical:
        for can_id in PHYSICAL_11[1:]:
            plan.insert(2, {"bitrate": 500000, "request_id": can_id, "extended": False,
                            "label": f"11-bit physical {can_id:X} 500k"})
    return plan


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    plan = cases(args.all_physical)
    print(f"Volkswagen OBD discovery: {len(plan)} bounded cases. Stops at the first PID 00 reply.")
    print("Ignition ON, car stationary. Keep adapter R120 OFF unless a bench test needs termination.")
    if args.dry_run:
        for index, case in enumerate(plan, 1):
            print(f"{index:02d}: {case['label']} ID 0x{case['request_id']:X} "
                  f"{'EXT' if case['extended'] else 'STD'} {case['bitrate']} bit/s")
        return 0

    summary = {"status": "running", "cases": []}
    found = None
    for index, case in enumerate(plan, 1):
        record = dict(case, number=index, status="running")
        summary["cases"].append(record)
        print(f"[{index}/{len(plan)}] {case['label']}", flush=True)
        if args.simulate:
            bus = SimulatedBus()
        elif args.replay:
            parser.error("sweep talks to a car or --simulate; --replay is for the UI")
        else:
            bus = GsUsbAdapter.open(bitrate=case["bitrate"], sample_point=args.sample_point,
                                    listen_only=False)
        try:
            session = ObdSession(bus, request_id=case["request_id"], extended=case["extended"],
                                 padding=PAD_BYTES[args.padding], timeout=0.6)
            replies = session.request_pid(0x00)
            if replies:
                record["status"] = "reply"
                record["replies"] = [reply.as_record() for reply in replies]
                supported = session.discover_supported()
                record["supported"] = sorted(session.supported)
                found = record
                print("  PID 00 reply from " + ", ".join(hex(reply.response_id) for reply in replies))
                print("  Supported: " + ", ".join(f"{pid:02X}" for pid in sorted(session.supported)))
                break
            record["status"] = "no_response"
            print("  no PID 00 reply")
        except (AdapterError, RuntimeError, OSError) as exc:
            record["status"] = "failed"
            record["error"] = str(exc)
            summary["status"] = "failed"
            print(f"  failed: {exc}")
            break
        finally:
            bus.close()
    else:
        summary["status"] = "completed_no_response"
    if found:
        summary["status"] = "found"
        summary["selected"] = found
    if args.output:
        if args.output.exists():
            raise SystemExit(f"Refusing to overwrite {args.output}")
        args.output.write_text(json.dumps(summary, indent=2) + "\n")
        print(f"Wrote {args.output}")
    print(f"Discovery result: {summary['status']}")
    return 0 if summary["status"] in {"found", "completed_no_response"} else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AdapterError, OSError) as exc:
        print(f"Sweep error: {exc}", file=sys.stderr)
        raise SystemExit(1)
