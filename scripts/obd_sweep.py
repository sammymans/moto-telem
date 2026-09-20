"""Run a bounded OBD field suite inspired by Particle's blueprint-tracker-can.

82 new address/PID cases at 500 kbit/s; optional eight baseline comparisons.
Each case submits at most three requests at >=100 ms intervals within 2 seconds.
CAN stops between cases. Stop the suite on any received frame, CAN/USB error,
or Ctrl+C. No USB resets or DFU recovery are performed by this runner.
"""

import argparse
import contextlib
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

if __package__:
    from . import listen_can
else:
    import listen_can


SOURCE = "https://github.com/particle-iot/blueprint-tracker-can/blob/main/firmware/src/main.cpp"


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
            stream.flush()
        return len(text)

    def flush(self):
        for stream in self.streams:
            stream.flush()


def build_plan(sample_point=85, padding="00", include_baseline=False):
    cases, baseline = [], []
    # Try both discovery PIDs across new addresses before adding new live PIDs.
    # This is an ordered selection, not a padding/timing Cartesian product.
    for name, pid in listen_can.OBD_PIDS.items():
        for can_id, extended in listen_can.OBD_ADDRESSES:
            tested = (can_id, extended, pid) in listen_can.PREVIOUSLY_TESTED_PROBES
            case = {"bitrate": 500000, "sample_point": sample_point,
                    "probe": f"{'ext' if extended else 'std'}-{can_id:x}-{name}",
                    "padding": padding, "status": "not_run",
                    "phase": "baseline" if tested else "new_addresses" if pid in (0, 12) else "new_pids",
                    "request_id": hex(can_id), "extended": extended, "pid": f"{pid:02X}",
                    "payload": (bytes([2, 1, pid]) + bytes([int(padding, 16)]) * 5).hex()}
            (baseline if tested else cases).append(case)
    if include_baseline:
        cases.extend(baseline)
    for number, case in enumerate(cases, 1):
        case["number"] = number
    return cases


def case_args(case, output_dir, requests):
    return ["--bitrate", str(case["bitrate"]), "--sample-point", str(case["sample_point"]),
            "--obd", case["probe"], "--padding", case["padding"],
            "--requests", str(requests), "--seconds", "2",
            "--output", str(output_dir / f"{case['number']:02d}-frames.jsonl")]


def save_summary(path, summary):
    # Atomic replacement preserves the previous completed summary if interrupted.
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(summary, indent=2) + "\n")
    temporary.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="List cases without USB access or file writes")
    parser.add_argument("--output-dir", type=Path, help="New results directory (default: timestamped diagnostics folder)")
    parser.add_argument("--requests", type=int, default=3, choices=[1, 2, 3],
                        help="Maximum submissions per case (default 3)")
    parser.add_argument("--sample-point", type=int, choices=[80, 85], default=85)
    parser.add_argument("--padding", type=str.upper, choices=["00", "CC", "55"], default="00")
    parser.add_argument("--include-baseline", action="store_true",
                        help="Append the eight previously tested address/PID pairs")
    args = parser.parse_args(argv)
    cases = build_plan(args.sample_point, args.padding, args.include_baseline)
    print(f"OBD suite: {len(cases)} cases at 500000 bit/s, up to {args.requests} submissions each; about 4–5 minutes if all are silent.")
    print("Ignition ON, engine OFF, bike stationary. Keep the current R120 OFF setting fixed.")
    print("Stops on any received frame, reported error, or Ctrl+C. TX echoes are not replies.")
    print("Physical addresses are candidates. ACK/bus-off detection is not verified on this firmware.")
    if args.dry_run:
        for case in cases:
            can_id, extended, pid = listen_can.OBD_PROBES[case["probe"]]
            print(f"{case['number']:02d}: {case['phase']} {case['bitrate']} bit/s SP {case['sample_point']}% "
                  f"{case['probe']} ID 0x{can_id:X} {'EXT' if extended else 'STD'} "
                  f"PID {pid:02X} padding {case['padding']}")
        return 0

    output_dir = args.output_dir or Path("diagnostics") / datetime.now(timezone.utc).strftime("obd-suite-%Y%m%dT%H%M%S-%fZ")
    output_dir.mkdir(parents=True, exist_ok=False)
    summary_path = output_dir / "summary.json"
    summary = {"started_utc": datetime.now(timezone.utc).isoformat(), "source": SOURCE,
               "plan_version": "address-pid-discovery-v2", "include_baseline": args.include_baseline,
               "engine_state": "off (operator instruction; not measured)",
               "termination": "R120 OFF (operator instruction; not measured)",
               "ack_bus_off_detection_verified": False,
               "adapter_serial": listen_can.SERIAL, "status": "running",
               "max_requests_per_case": args.requests, "receive_window_s": 2,
               "minimum_request_interval_ms": 100, "gap_s": 1, "cases": cases}
    save_summary(summary_path, summary)
    print(f"Results: {output_dir}", flush=True)
    current = None
    exit_code = 0
    try:
        for current in cases:
            current["status"] = "running"
            current["started_utc"] = datetime.now(timezone.utc).isoformat()
            save_summary(summary_path, summary)
            print(f"\n[{current['number']}/{len(cases)}] {current['probe']} "
                  f"{current['bitrate']} bit/s SP {current['sample_point']}% padding {current['padding']}", flush=True)
            with (output_dir / f"{current['number']:02d}-terminal.txt").open("x", buffering=1) as transcript:
                with contextlib.redirect_stdout(Tee(sys.stdout, transcript)), \
                        contextlib.redirect_stderr(Tee(sys.stderr, transcript)):
                    try:
                        result = listen_can.main(case_args(current, output_dir, args.requests))
                    except (SystemExit, OSError, RuntimeError, listen_can.usb.core.USBError) as exc:
                        print(f"Probe failed: {exc}", file=sys.stderr)
                        current.update({"status": "failed", "error": str(exc)})
                        summary["status"] = "failed"
                        exit_code = 1
                        break
            current["result"] = result
            if result["interrupted"]:
                current["status"] = summary["status"] = "interrupted"
                exit_code = 130
            elif result["errors"]:
                current["status"] = summary["status"] = "can_error"
                exit_code = 1
            elif result["received"]:
                current["status"] = summary["status"] = "received_frames"
            else:
                current["status"] = "no_response"
            save_summary(summary_path, summary)
            if summary["status"] != "running":
                break
            if current["number"] < len(cases):
                time.sleep(1)  # CAN has stopped and USB resources were released.
        else:
            summary["status"] = "completed_no_response"
    except KeyboardInterrupt:
        summary["status"] = "interrupted"
        if current is not None and current["status"] == "running":
            current["status"] = "interrupted"
        exit_code = 130
    except (OSError, RuntimeError) as exc:
        summary["status"] = "failed"
        summary["error"] = str(exc)
        if current is not None and current["status"] == "running":
            current.update({"status": "failed", "error": str(exc)})
        exit_code = 1
    finally:
        summary["finished_utc"] = datetime.now(timezone.utc).isoformat()
        save_summary(summary_path, summary)

    attempted = [case for case in cases if case["status"] != "not_run"]
    print(f"\nSuite result: {summary['status']} ({len(attempted)}/{len(cases)} cases attempted)")
    for case in attempted:
        result = case.get("result", {})
        print(f"  {case['number']:02d} {case['probe']} {case['bitrate']} SP{case['sample_point']} "
              f"pad{case['padding']}: {case['status']} "
              f"RX={result.get('received', '?')} echoes={result.get('tx_echoes', '?')}")
    print(f"Saved summary and per-test logs: {summary_path}")
    return exit_code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as exc:
        print(f"Suite file error: {exc}", file=sys.stderr)
        sys.exit(1)
