"""Simulated ISO 15765-4 ECU and JSONL replay for running without a car."""

from __future__ import annotations

from collections import deque
import json
import math
from pathlib import Path
import time

from volkswagen.adapter import CanFrame
from volkswagen.iso15765 import encode_single_frame, pad_payload, pci_type


# Golf-like idle snapshot. Values move slowly so the UI gauges are visibly live.
BASE_STATE = {
    0x0C: 820.0,     # rpm
    0x0D: 0,         # km/h
    0x05: 89,        # coolant °C
    0x11: 14.5,      # throttle %
    0x0F: 31,        # intake °C
    0x2F: 62.0,      # fuel %
    0x42: 14.12,     # V
    0x04: 22.0,      # load %
    0x0B: 34,        # MAP kPa
    0x10: 2.45,      # MAF g/s
}

SUPPORTED = [
    0x01, 0x04, 0x05, 0x0B, 0x0C, 0x0D, 0x0F, 0x10, 0x11, 0x1F,
    0x20, 0x21, 0x2F, 0x33, 0x40, 0x42, 0x46,
]
# Four stored codes force an ISO-TP multi-frame Mode 03 reply.
STORED_DTCS = [(0x03, 0x01), (0x01, 0x33), (0x04, 0x20), (0xC1, 0x00)]  # P0301 P0133 P0420 U0100
PENDING_DTCS = [(0x04, 0x20)]  # P0420


def _bitmap(base):
    bits = 0
    for pid in SUPPORTED:
        if base < pid <= base + 32:
            bits |= 1 << (32 - (pid - base))
    if base + 0x20 in SUPPORTED or any(pid > base + 32 for pid in SUPPORTED):
        bits |= 1
    return bits.to_bytes(4, "big")


def encode_pid_data(pid, state):
    if pid == 0x00:
        return _bitmap(0x00)
    if pid == 0x20:
        return _bitmap(0x20)
    if pid == 0x40:
        return _bitmap(0x40)
    if pid == 0x01:
        count = len(STORED_DTCS)
        return bytes([0x80 | count, 0x07, 0x65, 0x04])
    if pid == 0x04:
        return bytes([int(round(state[0x04] * 255 / 100)) & 0xFF])
    if pid == 0x05:
        return bytes([int(state[0x05] + 40) & 0xFF])
    if pid == 0x0B:
        return bytes([int(state[0x0B]) & 0xFF])
    if pid == 0x0C:
        raw = int(round(state[0x0C] * 4))
        return raw.to_bytes(2, "big")
    if pid == 0x0D:
        return bytes([int(state[0x0D]) & 0xFF])
    if pid == 0x0F:
        return bytes([int(state[0x0F] + 40) & 0xFF])
    if pid == 0x10:
        raw = int(round(state[0x10] * 100))
        return raw.to_bytes(2, "big")
    if pid == 0x11:
        return bytes([int(round(state[0x11] * 255 / 100)) & 0xFF])
    if pid == 0x1F:
        return int(state.get(0x1F, 640)).to_bytes(2, "big")
    if pid == 0x21:
        return (12).to_bytes(2, "big")
    if pid == 0x2F:
        return bytes([int(round(state[0x2F] * 255 / 100)) & 0xFF])
    if pid == 0x33:
        return bytes([101])
    if pid == 0x42:
        raw = int(round(state[0x42] * 1000))
        return raw.to_bytes(2, "big")
    if pid == 0x46:
        return bytes([28 + 40])
    return None


def iso_tp_frames(payload):
    if len(payload) <= 7:
        return [encode_single_frame(payload)]
    frames = [pad_payload(bytes([0x10 | ((len(payload) >> 8) & 0x0F), len(payload) & 0xFF]) + payload[:6])]
    rest = payload[6:]
    seq = 1
    while rest:
        chunk = rest[:7]
        rest = rest[7:]
        frames.append(pad_payload(bytes([0x20 | (seq & 0x0F)]) + chunk))
        seq += 1
    return frames


class SimulatedBus:
    """In-process stand-in for GsUsbAdapter. Answers 0x7DF / 0x7E0 OBD requests."""

    def __init__(self, *, speed=1.0):
        self.started = time.monotonic()
        self.speed = speed
        self.listen_only = False
        self.bitrate = 500000
        self.sample_point = 85
        self.product = "simulated Golf ECU"
        self._rx = deque()
        self._pending_cf = deque()
        self.tx = []

    def _now_state(self):
        t = (time.monotonic() - self.started) * self.speed
        state = dict(BASE_STATE)
        state[0x0C] = 820 + 40 * math.sin(t / 1.7)
        state[0x11] = 14.5 + 1.8 * math.sin(t / 2.3)
        state[0x42] = 14.12 + 0.04 * math.sin(t / 3.1)
        state[0x10] = 2.45 + 0.15 * math.sin(t / 1.9)
        state[0x04] = 22.0 + 1.5 * math.sin(t / 2.0)
        state[0x1F] = 640 + int(t)
        return state

    def _queue(self, can_id, data, *, echo=False):
        frame = CanFrame(
            elapsed_s=time.monotonic() - self.started,
            can_id=can_id,
            data=data[:8],
            dlc=min(8, len(data)),
            echo=echo,
        )
        self._rx.append(frame)

    def send(self, can_id, data, extended=False):
        if extended:
            return
        payload = bytes(data)
        self.tx.append((can_id, payload))
        self._queue(can_id, payload, echo=True)
        if pci_type(payload) == 3 and self._pending_cf:
            while self._pending_cf:
                self._rx.append(self._pending_cf.popleft())
            return
        if can_id not in (0x7DF, 0x7E0) or len(payload) < 2:
            return
        length = payload[0] & 0x0F
        body = payload[1:1 + length]
        if not body:
            return
        service = body[0]
        reply = self._reply(service, body[1] if len(body) > 1 else None)
        if reply is None:
            nrc = encode_single_frame(bytes([0x7F, service, 0x12]))
            self._queue(0x7E8, nrc)
            return
        frames = iso_tp_frames(reply)
        self._queue(0x7E8, frames[0])
        for extra in frames[1:]:
            self._pending_cf.append(CanFrame(
                elapsed_s=time.monotonic() - self.started,
                can_id=0x7E8, data=extra, dlc=8,
            ))

    def _reply(self, service, pid):
        state = self._now_state()
        if service == 0x01 and pid is not None:
            data = encode_pid_data(pid, state)
            if data is None:
                return None
            return bytes([0x41, pid]) + data
        if service == 0x03:
            payload = bytes([0x43])
            for high, low in STORED_DTCS:
                payload += bytes([high, low])
            return payload
        if service == 0x07:
            payload = bytes([0x47])
            for high, low in PENDING_DTCS:
                payload += bytes([high, low])
            return payload
        if service == 0x09 and pid == 0x02:
            vin = b"WVWZZZ1KZAW000001"
            return bytes([0x49, 0x02, 0x01]) + vin
        return None

    def recv(self, timeout=0.1):
        if self._rx:
            return self._rx.popleft()
        if timeout:
            time.sleep(min(timeout, 0.01))
        if self._rx:
            return self._rx.popleft()
        return None

    def close(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class ReplayBus:
    """Replays decoded JSONL samples; live OBD requests are not sent."""

    def __init__(self, path):
        self.path = Path(path)
        self.records = [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]
        self.samples = [row for row in self.records if row.get("type") == "sample"]
        if not self.samples:
            raise ValueError(f"No sample records in {path}")
        self.index = 0
        self.listen_only = True
        self.bitrate = 500000
        self.sample_point = 85
        self.product = f"replay {self.path.name}"
        self.started = time.monotonic()

    def current_sample(self):
        sample = self.samples[self.index % len(self.samples)]
        self.index += 1
        return sample

    def send(self, can_id, data, extended=False):
        raise RuntimeError("Replay mode does not transmit")

    def recv(self, timeout=0.1):
        time.sleep(min(timeout or 0, 0.01))
        return None

    def close(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def write_fixture(path, samples=12):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    bus = SimulatedBus(speed=8.0)
    from volkswagen.obd import ObdSession
    session = ObdSession(bus, timeout=0.2)
    session.discover_supported()
    with path.open("w") as handle:
        handle.write(json.dumps({"type": "meta", "source": "simulated", "vehicle": "Volkswagen Golf fixture"}) + "\n")
        for _ in range(samples):
            sample = session.poll_live()
            dtcs = session.read_dtcs()
            record = {
                "type": "sample",
                "elapsed_s": round(time.monotonic() - bus.started, 3),
                "pids": sample["pids"],
                "dtcs": {
                    "stored": [code for reply in dtcs["stored"] if reply.decoded for code in reply.decoded["codes"]],
                    "pending": [code for reply in dtcs["pending"] if reply.decoded for code in reply.decoded["codes"]],
                },
            }
            handle.write(json.dumps(record) + "\n")
            time.sleep(0.02)
    return path
