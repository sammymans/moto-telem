"""OBD2 request/response handling over ISO 15765-4 CAN."""

from __future__ import annotations

from dataclasses import dataclass, field
import time

from volkswagen.iso15765 import (
    FUNCTIONAL_11,
    IsoTpError,
    IsoTpReassembler,
    encode_flow_control,
    encode_single_frame,
    flow_control_id,
    response_matches,
)
from volkswagen.pids import LIVE_PIDS, SUPPORT_PIDS, decode_dtcs, decode_pid


NRC_NAMES = {
    0x10: "generalReject",
    0x11: "serviceNotSupported",
    0x12: "subFunctionNotSupported",
    0x22: "conditionsNotCorrect",
    0x31: "requestOutOfRange",
    0x78: "responsePending",
}


@dataclass
class ObdReply:
    request_id: int
    response_id: int
    extended: bool
    service: int
    payload: bytes
    decoded: dict | None = None
    negative: bool = False
    nrc: int | None = None
    frames: list = field(default_factory=list)

    def as_record(self):
        return {
            "request_id": hex(self.request_id),
            "response_id": hex(self.response_id),
            "extended": self.extended,
            "service": self.service,
            "payload": self.payload.hex(),
            "decoded": self.decoded,
            "negative": self.negative,
            "nrc": self.nrc,
        }


class ObdError(RuntimeError):
    """OBD request failed or timed out."""


def build_request(service, pid=None, padding=0x00):
    body = bytes([service] if pid is None else [service, pid])
    return encode_single_frame(body, padding=padding)


def interpret_payload(payload, service, pid=None):
    if not payload:
        raise ObdError("Empty OBD payload")
    if payload[0] == 0x7F:
        nrc = payload[2] if len(payload) >= 3 else None
        return {"negative": True, "nrc": nrc, "service": payload[1] if len(payload) > 1 else None,
                "name": NRC_NAMES.get(nrc, "unknown")}
    expected = 0x40 + service
    if payload[0] != expected:
        raise ObdError(f"Unexpected service 0x{payload[0]:02X}, wanted 0x{expected:02X}")
    if service == 0x01:
        if pid is None or len(payload) < 2 or payload[1] != pid:
            raise ObdError("Mode 01 reply PID mismatch")
        decoded = decode_pid(pid, payload[2:])
        return {"negative": False, "decoded": decoded}
    if service in (0x03, 0x07, 0x0A):
        codes = decode_dtcs(payload[1:])
        key = {0x03: "stored", 0x07: "pending", 0x0A: "permanent"}[service]
        return {"negative": False, "decoded": {"name": f"{key}_dtcs", "value": codes, "codes": codes}}
    if service == 0x09:
        return {"negative": False, "decoded": {"name": "vehicle_info", "raw": payload[1:].hex(),
                                               "value": payload[2:].decode("ascii", "replace").strip("\x00")
                                               if len(payload) > 2 else payload[1:].hex()}}
    return {"negative": False, "decoded": {"name": f"service_{service:02X}", "raw": payload.hex()}}


class ObdSession:
    def __init__(self, bus, *, request_id=FUNCTIONAL_11, extended=False, padding=0x00,
                 timeout=0.4, collect_window=0.15):
        self.bus = bus
        self.request_id = request_id
        self.extended = extended
        self.padding = padding
        self.timeout = timeout
        self.collect_window = collect_window
        self.supported = set()
        self.last_frames = []

    def _recv_until(self, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        return self.bus.recv(timeout=min(0.05, remaining))

    def request(self, service, pid=None):
        payload = build_request(service, pid, padding=self.padding)
        self.bus.send(self.request_id, payload, extended=self.extended)
        deadline = time.monotonic() + self.timeout
        replies = []
        assemblers = {}
        frames = []
        while time.monotonic() < deadline:
            frame = self._recv_until(deadline)
            if frame is None:
                if replies and time.monotonic() >= deadline - self.timeout + self.collect_window:
                    break
                continue
            frames.append(frame)
            if frame.echo or frame.error or frame.remote:
                if frame.error:
                    raise ObdError("Reported CAN error during OBD request")
                continue
            if not response_matches(self.request_id, self.extended, frame.can_id, frame.extended):
                continue
            assembler = assemblers.setdefault(frame.can_id, IsoTpReassembler())
            try:
                result = assembler.feed(frame.data)
            except IsoTpError:
                continue
            if result == "need_flow_control":
                fc_id, fc_ext = flow_control_id(frame.can_id, frame.extended)
                self.bus.send(fc_id, encode_flow_control(self.padding), extended=fc_ext)
                continue
            if result is None:
                continue
            try:
                interpreted = interpret_payload(result.payload, service, pid)
            except ObdError:
                continue
            reply = ObdReply(
                request_id=self.request_id,
                response_id=frame.can_id,
                extended=frame.extended,
                service=service,
                payload=result.payload,
                decoded=interpreted.get("decoded"),
                negative=interpreted.get("negative", False),
                nrc=interpreted.get("nrc"),
                frames=list(frames),
            )
            replies.append(reply)
            if not reply.negative and service == 0x01:
                # Functional requests can produce several ECU replies; keep collecting briefly.
                deadline = min(deadline, time.monotonic() + self.collect_window)
        self.last_frames = frames
        return replies

    def request_pid(self, pid):
        replies = [reply for reply in self.request(0x01, pid) if not reply.negative and reply.decoded]
        if pid in SUPPORT_PIDS:
            for reply in replies:
                self.supported.update(reply.decoded.get("supported") or [])
        return replies

    def discover_supported(self):
        found = []
        for pid in SUPPORT_PIDS:
            replies = self.request_pid(pid)
            if not replies:
                break
            found.extend(replies)
            supported = set()
            for reply in replies:
                supported.update(reply.decoded.get("supported") or [])
            if (pid + 0x20) not in supported:
                break
        return found

    def read_dtcs(self):
        stored = self.request(0x03)
        pending = self.request(0x07)
        return {"stored": stored, "pending": pending}

    def poll_live(self, pids=LIVE_PIDS):
        sample = {"pids": {}, "raw": []}
        wanted = [pid for pid in pids if not self.supported or pid in self.supported or pid == 0x01]
        if not wanted:
            wanted = list(pids)
        for pid in wanted:
            replies = self.request_pid(pid)
            if not replies:
                continue
            decoded = replies[0].decoded
            sample["pids"][decoded["name"]] = decoded
            sample["raw"].append(replies[0].as_record())
        return sample
