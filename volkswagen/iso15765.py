"""ISO 15765-4 / ISO-TP helpers for classic CAN OBD2 frames."""

from __future__ import annotations

from dataclasses import dataclass, field


PAD_BYTES = {"00": 0x00, "CC": 0xCC, "55": 0x55}
FUNCTIONAL_11 = 0x7DF
PHYSICAL_11 = tuple(range(0x7E0, 0x7E8))
RESPONSE_11 = tuple(range(0x7E8, 0x7F0))
FUNCTIONAL_29 = 0x18DB33F1
PHYSICAL_29 = tuple(0x18DA00F1 | (target << 8) for target in range(0x10, 0x18))


class IsoTpError(ValueError):
    """ISO-TP PCI or payload was not usable."""


def pad_payload(payload, padding=0x00):
    if len(payload) > 8:
        raise IsoTpError("Single CAN frame cannot carry more than 8 bytes")
    return payload + bytes([padding]) * (8 - len(payload))


def encode_single_frame(payload, padding=0x00):
    if not 1 <= len(payload) <= 7:
        raise IsoTpError("Single-frame ISO-TP payload must be 1–7 bytes")
    return pad_payload(bytes([len(payload)]) + payload, padding)


def encode_flow_control(padding=0x00, block_size=0, st_min=0):
    return pad_payload(bytes([0x30, block_size, st_min]), padding)


def pci_type(data):
    if not data:
        raise IsoTpError("Empty CAN payload")
    return data[0] >> 4


@dataclass
class IsoTpMessage:
    payload: bytes
    frames: int = 1
    complete: bool = True


@dataclass
class IsoTpReassembler:
    expected: int = 0
    buffer: bytearray = field(default_factory=bytearray)
    next_seq: int = 1
    frames: int = 0
    active: bool = False

    def reset(self):
        self.expected = 0
        self.buffer = bytearray()
        self.next_seq = 1
        self.frames = 0
        self.active = False

    def feed(self, data):
        """Return a complete message, 'need_flow_control', or None."""
        kind = pci_type(data)
        if kind == 0:
            length = data[0] & 0x0F
            if length == 0 or len(data) < 1 + length:
                raise IsoTpError("Truncated ISO-TP single frame")
            self.reset()
            return IsoTpMessage(bytes(data[1:1 + length]), frames=1)
        if kind == 1:
            if len(data) < 2:
                raise IsoTpError("Truncated ISO-TP first frame")
            length = ((data[0] & 0x0F) << 8) | data[1]
            if length < 8:
                raise IsoTpError("ISO-TP first frame length is too small")
            self.reset()
            self.active = True
            self.expected = length
            self.buffer.extend(data[2:8])
            self.frames = 1
            self.next_seq = 1
            return "need_flow_control"
        if kind == 2:
            if not self.active:
                return None
            seq = data[0] & 0x0F
            if seq != (self.next_seq & 0x0F):
                raise IsoTpError(f"ISO-TP sequence {seq} != {self.next_seq & 0x0F}")
            remaining = self.expected - len(self.buffer)
            take = min(7, remaining, max(0, len(data) - 1))
            self.buffer.extend(data[1:1 + take])
            self.frames += 1
            self.next_seq += 1
            if len(self.buffer) >= self.expected:
                payload = bytes(self.buffer[:self.expected])
                frames = self.frames
                self.reset()
                return IsoTpMessage(payload, frames=frames)
            return None
        if kind == 3:
            return None
        raise IsoTpError(f"Unsupported ISO-TP PCI type {kind}")


def response_matches(request_id, extended, response_id, response_extended):
    if extended != response_extended:
        return False
    if extended:
        if request_id == FUNCTIONAL_29:
            return (response_id & 0x1FFFFF00) == 0x18DAF100
        if (request_id & 0x1FFF00FF) == 0x18DA00F1:
            target = (request_id >> 8) & 0xFF
            return response_id == (0x18DAF100 | target)
        return False
    if request_id == FUNCTIONAL_11:
        return 0x7E8 <= response_id <= 0x7EF
    if 0x7E0 <= request_id <= 0x7E7:
        return response_id == request_id + 8
    return False


def flow_control_id(response_id, extended):
    if extended:
        source = response_id & 0xFF
        target = (response_id >> 8) & 0xFF
        return 0x18DA0000 | (source << 8) | target, True
    if 0x7E8 <= response_id <= 0x7EF:
        return response_id - 8, False
    raise IsoTpError(f"No flow-control address for responder 0x{response_id:X}")
