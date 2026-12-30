"""SAE J1979 Mode 01 PID formulas used for live Golf gauges."""

from __future__ import annotations


def _u16(data):
    return int.from_bytes(data[:2], "big")


def _pct(value):
    return value * 100 / 255


PID_TABLE = {
    0x00: {"name": "supported_01_20", "bytes": 4, "unit": "", "decode": None},
    0x01: {"name": "monitor_status", "bytes": 4, "unit": "", "decode": None},
    0x04: {"name": "engine_load", "bytes": 1, "unit": "%", "decode": lambda d: _pct(d[0])},
    0x05: {"name": "coolant_c", "bytes": 1, "unit": "°C", "decode": lambda d: d[0] - 40},
    0x0B: {"name": "map_kpa", "bytes": 1, "unit": "kPa", "decode": lambda d: d[0]},
    0x0C: {"name": "rpm", "bytes": 2, "unit": "rpm", "decode": lambda d: _u16(d) / 4},
    0x0D: {"name": "speed_kph", "bytes": 1, "unit": "km/h", "decode": lambda d: d[0]},
    0x0F: {"name": "intake_c", "bytes": 1, "unit": "°C", "decode": lambda d: d[0] - 40},
    0x10: {"name": "maf_gps", "bytes": 2, "unit": "g/s", "decode": lambda d: _u16(d) / 100},
    0x11: {"name": "throttle_pct", "bytes": 1, "unit": "%", "decode": lambda d: _pct(d[0])},
    0x1F: {"name": "runtime_s", "bytes": 2, "unit": "s", "decode": lambda d: _u16(d)},
    0x20: {"name": "supported_21_40", "bytes": 4, "unit": "", "decode": None},
    0x21: {"name": "mil_distance_km", "bytes": 2, "unit": "km", "decode": lambda d: _u16(d)},
    0x2F: {"name": "fuel_pct", "bytes": 1, "unit": "%", "decode": lambda d: _pct(d[0])},
    0x33: {"name": "baro_kpa", "bytes": 1, "unit": "kPa", "decode": lambda d: d[0]},
    0x40: {"name": "supported_41_60", "bytes": 4, "unit": "", "decode": None},
    0x42: {"name": "voltage_v", "bytes": 2, "unit": "V", "decode": lambda d: _u16(d) / 1000},
    0x46: {"name": "ambient_c", "bytes": 1, "unit": "°C", "decode": lambda d: d[0] - 40},
    0x5C: {"name": "oil_c", "bytes": 1, "unit": "°C", "decode": lambda d: d[0] - 40},
}

LIVE_PIDS = (0x0C, 0x0D, 0x05, 0x11, 0x0F, 0x2F, 0x42, 0x04, 0x0B, 0x10, 0x01)
SUPPORT_PIDS = (0x00, 0x20, 0x40)
PID_NAMES = {
    "rpm": 0x0C,
    "speed": 0x0D,
    "coolant": 0x05,
    "throttle": 0x11,
    "intake": 0x0F,
    "fuel": 0x2F,
    "voltage": 0x42,
    "load": 0x04,
    "map": 0x0B,
    "maf": 0x10,
    "supported": 0x00,
}


def decode_supported(bitmap_bytes, base_pid):
    bitmap = int.from_bytes(bitmap_bytes, "big")
    return [base_pid + offset for offset in range(1, 33) if bitmap & (1 << (32 - offset))]


def decode_monitor_status(data):
    mil = bool(data[0] & 0x80)
    dtc_count = data[0] & 0x7F
    return {"mil": mil, "dtc_count": dtc_count}


def decode_pid(pid, data):
    spec = PID_TABLE.get(pid)
    if spec is None:
        return {"pid": pid, "name": f"pid_{pid:02X}", "raw": data.hex(), "value": None, "unit": ""}
    if len(data) < spec["bytes"]:
        raise ValueError(f"PID {pid:02X} needs {spec['bytes']} data bytes")
    payload = data[:spec["bytes"]]
    if pid in SUPPORT_PIDS:
        supported = decode_supported(payload, pid)
        return {"pid": pid, "name": spec["name"], "raw": payload.hex(),
                "value": supported, "unit": "", "supported": supported}
    if pid == 0x01:
        status = decode_monitor_status(payload)
        return {"pid": pid, "name": spec["name"], "raw": payload.hex(),
                "value": status, "unit": "", **status}
    value = spec["decode"](payload)
    if isinstance(value, float):
        value = round(value, 3)
    return {"pid": pid, "name": spec["name"], "raw": payload.hex(),
            "value": value, "unit": spec["unit"]}


def decode_dtc_pair(high, low):
    kind = "PCBU"[high >> 6]
    digits = f"{(high >> 4) & 0x3:X}{high & 0xF:X}{low:02X}"
    return f"{kind}{digits}"


def decode_dtcs(payload):
    if not payload:
        return []
    if len(payload) % 2:
        payload = payload[:-1]
    codes = []
    for index in range(0, len(payload), 2):
        high, low = payload[index], payload[index + 1]
        if high == 0 and low == 0:
            continue
        codes.append(decode_dtc_pair(high, low))
    return codes
