"""Live classic-CAN capture for our 170 MHz SH-C31G; defaults to listen-only.

Run with: uv run scripts/listen_can.py
Stop with Ctrl+C, or use --seconds 10 for a bounded capture.
AiM documents 500 kbit/s for the R3; 250 kbit/s is an alternate OBD comparison.
"""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import struct
import sys
import time

import usb.core
import usb.util


SERIAL = "0014003730364B0238323833"
# name: (CAN ID, extended frame, service 01 PID)
OBD_PROBES = {
    "supported": (0x7DF, False, 0x00),
    "rpm": (0x7DF, False, 0x0C),
    "physical": (0x7E0, False, 0x00),
    "physical-rpm": (0x7E0, False, 0x0C),
    "extended": (0x18DB33F1, True, 0x00),
    "extended-rpm": (0x18DB33F1, True, 0x0C),
    "extended-physical": (0x18DA10F1, True, 0x00),
    "extended-physical-rpm": (0x18DA10F1, True, 0x0C),
}
PREVIOUSLY_TESTED_PROBES = frozenset(OBD_PROBES.values())
OBD_PIDS = {"supported": 0x00, "rpm": 0x0C, "speed": 0x0D,
            "coolant": 0x05, "throttle": 0x11}
# The extended physical destinations are bounded discovery candidates, not
# known Yamaha ECU addresses. Retain the original preset names above as aliases.
OBD_ADDRESSES = [(0x7DF, False), (0x18DB33F1, True)] + [
    (can_id, False) for can_id in range(0x7E0, 0x7E8)
] + [(0x18DA00F1 | (target << 8), True) for target in range(0x10, 0x18)]
for _can_id, _extended in OBD_ADDRESSES:
    for _name, _pid in OBD_PIDS.items():
        OBD_PROBES[f"{'ext' if _extended else 'std'}-{_can_id:x}-{_name}"] = (
            _can_id, _extended, _pid)


def obd_response(record, probe):
    """Interpret matching single-frame replies; raw capture is never filtered."""
    request_id, extended, pid = OBD_PROBES[probe]
    if record["error"] or record["remote"] or record["extended"] != extended:
        return None
    can_id = int(record["id"], 16)
    if extended:
        matches = (can_id == (0x18DAF100 | ((request_id >> 8) & 0xFF))
                   if (request_id & 0x1FFF00FF) == 0x18DA00F1
                   else (can_id & 0x1FFFFF00) == 0x18DAF100)
    else:
        matches = (can_id == request_id + 8 if 0x7E0 <= request_id <= 0x7E7
                   else 0x7E8 <= can_id <= 0x7EF)
    data = bytes.fromhex(record["data"])
    if not matches or not data or not 1 <= data[0] <= 7 or len(data) < data[0] + 1:
        return None
    message = data[1:1 + data[0]]
    if len(message) == 3 and message[:2] == b"\x7f\x01":
        return f"ECU negative response to service 01: NRC 0x{message[2]:02X}"
    if len(message) < 2 or message[:2] != bytes([0x41, pid]):
        return None
    if pid == 0x00 and len(message) == 6:
        bitmap = int.from_bytes(message[2:], "big")
        supported = [f"{n:02X}" for n in range(1, 33) if bitmap & (1 << (32 - n))]
        return "ECU replied. Supported PIDs 01–20: " + (", ".join(supported) or "none")
    if pid == 0x0C and len(message) == 4:
        return f"ECU replied. RPM: {int.from_bytes(message[2:], 'big') / 4:g}"
    if len(message) == 3:
        if pid == 0x0D:
            return f"ECU replied. Speed: {message[2]} km/h"
        if pid == 0x05:
            return f"ECU replied. Coolant: {message[2] - 40} °C"
        if pid == 0x11:
            return f"ECU replied. Throttle: {message[2] * 100 / 255:.1f}%"
    return None


def decode_frame(packet, elapsed):
    if len(packet) != 20:
        raise RuntimeError(f"Unexpected classic-CAN USB frame length: {len(packet)}")
    echo, can_id, dlc, channel, flags, reserved = struct.unpack("<IIBBBB", packet[:12])
    if echo != 0xFFFFFFFF:
        return None
    if dlc > 8 or flags & 2:
        raise RuntimeError("Unexpected CAN FD frame in classic-CAN capture")
    return {"elapsed_s": round(elapsed, 6), "id": hex(can_id & 0x1FFFFFFF),
            "extended": bool(can_id & 0x80000000),
            "remote": bool(can_id & 0x40000000),
            "error": bool(can_id & 0x20000000), "channel": channel, "dlc": dlc,
            "data": "" if can_id & 0x40000000 else packet[12:12 + dlc].hex()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bitrate", type=int, default=500000,
                        choices=[250000, 500000])
    parser.add_argument("--sample-point", type=int, default=85, choices=[80, 85],
                        help="CAN sample point in percent: 85 (bench-proven default) or 80 (comparison)")
    parser.add_argument("--seconds", type=float, help="Stop after this many seconds")
    parser.add_argument("--output", type=Path, help="Save every frame as JSONL (new file)")
    parser.add_argument("--list", action="store_true", help="Identify adapters without starting CAN")
    parser.add_argument("--normal", action="store_true",
                        help="Enable normal CAN receive mode (allows ACKs and error signalling)")
    parser.add_argument("--padding", choices=["00", "CC", "55"], default="00",
                        type=str.upper, help="OBD padding byte (default 00; Particle example uses CC)")
    parser.add_argument("--requests", type=int, choices=[1, 2, 3], default=1,
                        help="Maximum OBD submissions, at least 100 ms apart (default 1)")
    transmit = parser.add_mutually_exclusive_group()
    transmit.add_argument("--obd", nargs="?", const="supported", choices=OBD_PROBES,
                         help="One service 01 probe (default: supported); see README OBD matrix; at most 2 seconds")
    transmit.add_argument("--bench-send", action="store_true",
                          help="Bike disconnected: send 0x321 to ESP32; normal mode, at most 2 seconds")
    args = parser.parse_args(argv)
    if not args.obd and (args.padding != "00" or args.requests != 1):
        parser.error("--padding and multiple --requests require --obd")
    transmitting = args.obd or args.bench_send
    probe = "OBD probe" if args.obd else "bench transmission"
    if transmitting:
        args.normal = True
        if args.seconds is None:
            args.seconds = 2
        if args.seconds > 2 or args.list:
            parser.error("Transmit probes require at most --seconds 2 and no --list")
    if args.seconds is not None and (not math.isfinite(args.seconds) or args.seconds <= 0):
        parser.error("--seconds must be a finite positive number")
    if args.bitrate != 500000 and args.normal and not args.obd:
        parser.error("250000 bit/s active mode requires an explicit bounded --obd probe; no --normal alone or --bench-send")

    devices = list(usb.core.find(find_all=True, idVendor=0x1D50,
                                 idProduct=0x606F))
    if args.list:
        if not devices:
            raise SystemExit("No gs_usb adapters found. Check USB visibility.")
        for device in devices:
            try:
                print(f"{device.product}  USB 1d50:606f  serial={device.serial_number}")
            finally:
                usb.util.dispose_resources(device)
        return
    device = next((d for d in devices if d.serial_number == SERIAL), None)
    if device is None:
        raise SystemExit("Our adapter was not found in CAN mode. Check USB visibility.")

    log = None
    claimed = False
    counts = Counter()
    errors = 0
    received = 0
    obd_replies = 0
    tx_echoes = 0
    submitted = 0
    interrupted = False
    try:
        caps = struct.unpack("<10I", device.ctrl_transfer(0xC1, 4, 0, 0, 40,
                                                         timeout=1000))
        feature, clock, t1min, t1max, t2min, t2max, sjwmax, bmin, bmax, binc = caps
        if not args.normal and not feature & 1:
            raise SystemExit("Adapter does not advertise listen-only; capture refused.")
        # 170 MHz / (BRP * 20 time quanta): BRP 17 = 500k, BRP 34 = 250k.
        # Fits both advertised limits and older firmware's smaller segment limits.
        brp = {500000: 17, 250000: 34}[args.bitrate]
        tseg1, tseg2 = {85: (16, 3), 80: (15, 4)}[args.sample_point]
        if not (clock == 170000000 and t1min <= tseg1 <= t1max
                and t2min <= tseg2 <= t2max and sjwmax >= 1
                and bmin <= brp <= bmax and binc > 0
                and (brp - bmin) % binc == 0):
            raise SystemExit("Adapter timing capabilities differ from our verified unit.")
        if args.output:
            # Refuse to overwrite an existing capture.
            log = args.output.open("x", buffering=1)
        usb.util.claim_interface(device, 0)
        claimed = True

        def command(request, payload):
            device.ctrl_transfer(0x41, request, 0, 0, payload, timeout=1000)

        # Keep USB enumerated: never call device.reset(). Only stop/start CAN.
        command(2, struct.pack("<II", 0, 0))  # Stop CAN before configuring.
        command(0, struct.pack("<I", 0x0000BEEF))  # Little-endian host format.
        command(1, struct.pack("<5I", 1, tseg1 - 1, tseg2, 1, brp))
        command(2, struct.pack("<II", 1, 0 if args.normal else 1))
        mode = "NORMAL (ACKs/error signalling enabled)" if args.normal else "LISTEN ONLY"
        duration = f"for {args.seconds:g}s" if args.seconds is not None else "until Ctrl+C"
        print(f"{device.product} | {args.bitrate} bit/s | {mode} | {duration}", flush=True)
        print(f"Timing: sample point {args.sample_point}%, BRP {brp}, TSEG1 {tseg1}, TSEG2 {tseg2}, SJW 1", flush=True)
        if args.obd:
            print(f"OBD probe '{args.obd}': ignition ON, bike stationary; engine may be stopped or idling.", flush=True)
        elif args.bench_send:
            print("BENCH ONLY: motorcycle disconnected; ESP32 receiver running.", flush=True)
        else:
            print("Waiting for CAN traffic…", flush=True)
        if transmitting:
            print(f"Up to {args.requests} USB submission(s); hardware retries may occur until CAN stops.", flush=True)
        print("  ELAPSED      CAN ID   TYPE   DLC  DATA", flush=True)
        started = time.monotonic()
        deadline = started + args.seconds if args.seconds is not None else math.inf
        next_status = started + 2
        if transmitting:
            if args.obd:
                send_id, extended, pid = OBD_PROBES[args.obd]
                payload = bytes([2, 1, pid]) + bytes([int(args.padding, 16)]) * 5
            else:
                send_id, extended = 0x321, False
                payload = bytes.fromhex("10 20 30 40 50 60 70 80")
            wire_id = send_id | (0x80000000 if extended else 0)

            def submit():
                nonlocal submitted
                request = struct.pack("<IIBBBB8s", submitted, wire_id, 8, 0, 0, 0, payload)
                if device.write(0x02, request, timeout=100) != len(request):
                    raise RuntimeError("Incomplete CAN USB submission; stopping CAN")
                submitted += 1
                print(f"Submitted 0x{send_id:X} {'EXT' if extended else 'STD'}: {payload.hex(' ').upper()} ({submitted}/{args.requests})", flush=True)

            submit()
            next_submit = time.monotonic() + 0.1
        while time.monotonic() < deadline:
            now = time.monotonic()
            if now >= deadline:
                break
            # Any received frame stops further submissions, but capture continues.
            if args.obd and not received and submitted < args.requests and now >= next_submit:
                submit()
                next_submit = time.monotonic() + 0.1
            if now >= next_status:
                print(f"[{now - started:6.1f}s] {received} frames, {errors} error frames; "
                      "listening…", flush=True)
                next_status = now + 2
            try:
                packet = bytes(device.read(0x81, 64, timeout=100))
            except usb.core.USBTimeoutError:
                continue
            record = decode_frame(packet, time.monotonic() - started)
            if record is None:
                tx_echoes += 1
                if transmitting:
                    meaning = "not an ECU reply" if args.obd else "not proof of ESP32 reception"
                    print(f"Adapter TX echo received ({meaning}).", flush=True)
                continue
            if record["error"]:
                errors += 1
            else:
                received += 1
                counts[(record["id"], record["extended"], record["remote"])] += 1
            kind = "ERR" if record["error"] else "EXT" if record["extended"] else "STD"
            data = "RTR" if record["remote"] else bytes.fromhex(record["data"]).hex(" ").upper()
            print(f"{record['elapsed_s']:9.3f}  {int(record['id'], 16):10X}   {kind}    "
                  f"{record['dlc']}  {data}", flush=True)
            if log:
                log.write(json.dumps(record) + "\n")
            if transmitting and record["error"]:
                print(f"Reported CAN error; stopping {probe}.", flush=True)
                break
            if args.obd:
                response = obd_response(record, args.obd)
                if response is not None:
                    obd_replies += 1
                    print(response, flush=True)
    except KeyboardInterrupt:
        interrupted = True
        print("\nStopping listener…", flush=True)
    finally:
        try:
            if claimed:
                try:
                    device.ctrl_transfer(0x41, 2, 0, 0, struct.pack("<II", 0, 0),
                                         timeout=1000)
                finally:
                    usb.util.release_interface(device, 0)
        finally:
            usb.util.dispose_resources(device)
            if log:
                log.close()
    print(f"Received {received} CAN frames; {errors} error frames.")
    if args.obd and not obd_replies:
        print(f"No valid service 01/PID {OBD_PROBES[args.obd][2]:02X} ECU reply received. CAN stopped.")
    if args.bench_send:
        print("CAN stopped. Verify this exact line in ESP32 Serial Monitor:")
        print("RX ID=0x321 STD DLC=8 DATA=10 20 30 40 50 60 70 80")
    for (can_id, extended, remote), count in counts.most_common():
        print(f"  {can_id} extended={extended} remote={remote}: {count}")
    return {"received": received, "errors": errors, "obd_replies": obd_replies,
            "tx_echoes": tx_echoes, "submitted": submitted, "interrupted": interrupted}


if __name__ == "__main__":
    try:
        main()
    except (usb.core.USBError, OSError, RuntimeError) as exc:
        print(f"Listener error: {exc}", file=sys.stderr)
        sys.exit(1)
