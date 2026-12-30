"""Shared CLI helpers for Volkswagen scripts."""

from __future__ import annotations

import argparse
from pathlib import Path

from volkswagen.adapter import AdapterError, GsUsbAdapter, validate_seconds


def add_source_args(parser):
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--simulate", action="store_true",
                        help="Use the in-process Golf ECU; no USB adapter required")
    source.add_argument("--replay", type=Path,
                        help="Replay decoded JSONL samples; no USB adapter required")
    parser.add_argument("--bitrate", type=int, default=500000, choices=[250000, 500000])
    parser.add_argument("--sample-point", type=int, default=85, choices=[80, 85])
    parser.add_argument("--padding", choices=["00", "CC", "55"], default="00", type=str.upper)
    parser.add_argument("--request-id", default="7DF",
                        help="Hex request ID (default 7DF functional 11-bit)")
    parser.add_argument("--extended", action="store_true", help="Use 29-bit CAN IDs")
    parser.add_argument("--seconds", type=float, help="Stop after this many seconds")
    return parser


def parse_request_id(text, extended):
    value = int(text, 16)
    if extended and value == 0x7DF:
        return 0x18DB33F1
    if extended and value <= 0x7FF:
        raise AdapterError("Extended mode needs a 29-bit request ID such as 18DB33F1")
    return value


def open_bus(args, *, listen_only=False):
    validate_seconds(getattr(args, "seconds", None))
    if getattr(args, "simulate", False):
        from volkswagen.simulate import SimulatedBus
        return SimulatedBus()
    if getattr(args, "replay", None):
        from volkswagen.simulate import ReplayBus
        return ReplayBus(args.replay)
    return GsUsbAdapter.open(
        bitrate=args.bitrate,
        sample_point=args.sample_point,
        listen_only=listen_only,
    )


def session_kwargs(args):
    from volkswagen.iso15765 import PAD_BYTES
    request_id = parse_request_id(args.request_id, args.extended)
    if args.extended and request_id == 0x7DF:
        request_id = 0x18DB33F1
    return {
        "request_id": request_id,
        "extended": args.extended,
        "padding": PAD_BYTES[args.padding],
    }


def default_log_path(prefix):
    directory = Path("volkswagen") / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    from datetime import datetime, timezone
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return directory / f"{prefix}-{stamp}.jsonl"
