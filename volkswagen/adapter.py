"""gs_usb access for the verified 170 MHz SH-C31G (canable2, 1d50:606f).

Timing, serial match, listen-only default, and the no-USB-reset rule match
scripts/listen_can.py. Volkswagen OBD uses the same classic-CAN USB frames.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
import time

import usb.core
import usb.util


SERIAL = "0014003730364B0238323833"
VENDOR_ID = 0x1D50
PRODUCT_ID = 0x606F
CLOCK_HZ = 170_000_000
# 170 MHz / (BRP * 20 time quanta): BRP 17 = 500 kbit/s, BRP 34 = 250 kbit/s.
BITRATE_BRP = {500000: 17, 250000: 34}
SAMPLE_SEGMENTS = {85: (16, 3), 80: (15, 4)}
GS_USB_ECHO_ID = 0xFFFFFFFF
HOST_FORMAT_MAGIC = 0x0000BEEF
USB_TIMEOUT_MS = 100


class AdapterError(RuntimeError):
    """Adapter discovery, configuration, or USB transfer failed."""


@dataclass(frozen=True)
class CanFrame:
    elapsed_s: float
    can_id: int
    data: bytes
    extended: bool = False
    remote: bool = False
    error: bool = False
    echo: bool = False
    dlc: int = 0
    channel: int = 0

    def as_record(self):
        return {
            "elapsed_s": round(self.elapsed_s, 6),
            "id": hex(self.can_id),
            "extended": self.extended,
            "remote": self.remote,
            "error": self.error,
            "echo": self.echo,
            "channel": self.channel,
            "dlc": self.dlc,
            "data": "" if self.remote else self.data.hex(),
        }


def decode_usb_packet(packet, elapsed):
    """Decode one classic-CAN gs_usb packet. TX echoes are returned with echo=True."""
    if len(packet) != 20:
        raise AdapterError(f"Unexpected classic-CAN USB frame length: {len(packet)}")
    echo, raw_id, dlc, channel, flags, _reserved = struct.unpack("<IIBBBB", packet[:12])
    if dlc > 8 or flags & 2:
        raise AdapterError("Unexpected CAN FD frame in classic-CAN capture")
    remote = bool(raw_id & 0x40000000)
    data = b"" if remote else packet[12:12 + dlc]
    return CanFrame(
        elapsed_s=elapsed,
        can_id=raw_id & 0x1FFFFFFF,
        data=data,
        extended=bool(raw_id & 0x80000000),
        remote=remote,
        error=bool(raw_id & 0x20000000),
        echo=echo != GS_USB_ECHO_ID,
        dlc=dlc,
        channel=channel,
    )


def encode_usb_packet(echo_id, can_id, data, extended=False):
    if len(data) > 8:
        raise AdapterError("Classic CAN payload cannot exceed 8 bytes")
    wire_id = can_id | (0x80000000 if extended else 0)
    padded = data + bytes(8 - len(data))
    return struct.pack("<IIBBBB8s", echo_id, wire_id, len(data), 0, 0, 0, padded)


def timing_for(bitrate, sample_point):
    if bitrate not in BITRATE_BRP:
        raise AdapterError(f"Unsupported bitrate {bitrate}")
    if sample_point not in SAMPLE_SEGMENTS:
        raise AdapterError(f"Unsupported sample point {sample_point}")
    tseg1, tseg2 = SAMPLE_SEGMENTS[sample_point]
    return BITRATE_BRP[bitrate], tseg1, tseg2


def list_adapters():
    devices = list(usb.core.find(find_all=True, idVendor=VENDOR_ID, idProduct=PRODUCT_ID))
    found = []
    try:
        for device in devices:
            found.append({
                "product": device.product,
                "serial": device.serial_number,
                "ours": device.serial_number == SERIAL,
            })
    finally:
        for device in devices:
            usb.util.dispose_resources(device)
    return found


class GsUsbAdapter:
    """Claimed SH-C31G session. Never calls device.reset()."""

    def __init__(self, device, *, started):
        self.device = device
        self.started = started
        self._claimed = True
        self._tx_echo = 0

    @classmethod
    def open(cls, *, bitrate=500000, sample_point=85, listen_only=True, serial=SERIAL):
        devices = list(usb.core.find(find_all=True, idVendor=VENDOR_ID, idProduct=PRODUCT_ID))
        device = next((item for item in devices if item.serial_number == serial), None)
        for other in devices:
            if other is not device:
                usb.util.dispose_resources(other)
        if device is None:
            raise AdapterError("Our adapter was not found in CAN mode. Check USB visibility.")
        claimed = False
        try:
            caps = struct.unpack("<10I", device.ctrl_transfer(0xC1, 4, 0, 0, 40, timeout=1000))
            feature, clock, t1min, t1max, t2min, t2max, sjwmax, bmin, bmax, binc = caps
            if listen_only and not feature & 1:
                raise AdapterError("Adapter does not advertise listen-only; capture refused.")
            brp, tseg1, tseg2 = timing_for(bitrate, sample_point)
            if not (clock == CLOCK_HZ and t1min <= tseg1 <= t1max
                    and t2min <= tseg2 <= t2max and sjwmax >= 1
                    and bmin <= brp <= bmax and binc > 0
                    and (brp - bmin) % binc == 0):
                raise AdapterError("Adapter timing capabilities differ from our verified unit.")
            usb.util.claim_interface(device, 0)
            claimed = True

            def command(request, payload):
                device.ctrl_transfer(0x41, request, 0, 0, payload, timeout=1000)

            command(2, struct.pack("<II", 0, 0))
            command(0, struct.pack("<I", HOST_FORMAT_MAGIC))
            command(1, struct.pack("<5I", 1, tseg1 - 1, tseg2, 1, brp))
            command(2, struct.pack("<II", 1, 1 if listen_only else 0))
            adapter = cls(device, started=time.monotonic())
            adapter.bitrate = bitrate
            adapter.sample_point = sample_point
            adapter.listen_only = listen_only
            adapter.brp = brp
            adapter.tseg1 = tseg1
            adapter.tseg2 = tseg2
            adapter.product = device.product
            return adapter
        except Exception:
            if claimed:
                usb.util.release_interface(device, 0)
            usb.util.dispose_resources(device)
            raise

    def send(self, can_id, data, extended=False):
        if self.listen_only:
            raise AdapterError("Listen-only mode cannot transmit")
        packet = encode_usb_packet(self._tx_echo, can_id, data, extended=extended)
        written = self.device.write(0x02, packet, timeout=USB_TIMEOUT_MS)
        if written != len(packet):
            raise AdapterError("Incomplete CAN USB submission; stopping CAN")
        self._tx_echo += 1

    def recv(self, timeout=0.1):
        timeout_ms = max(1, int(timeout * 1000)) if timeout is not None else USB_TIMEOUT_MS
        try:
            packet = bytes(self.device.read(0x81, 64, timeout=timeout_ms))
        except usb.core.USBTimeoutError:
            return None
        return decode_usb_packet(packet, time.monotonic() - self.started)

    def close(self):
        if not self._claimed:
            return
        try:
            try:
                self.device.ctrl_transfer(0x41, 2, 0, 0, struct.pack("<II", 0, 0), timeout=1000)
            finally:
                usb.util.release_interface(self.device, 0)
        finally:
            usb.util.dispose_resources(self.device)
            self._claimed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def validate_seconds(seconds):
    if seconds is None:
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        raise AdapterError("--seconds must be a finite positive number")
    return seconds
