import unittest

from volkswagen.iso15765 import (
    IsoTpReassembler,
    encode_single_frame,
    flow_control_id,
    response_matches,
)
from volkswagen.obd import ObdSession, build_request, interpret_payload
from volkswagen.pids import decode_dtc_pair, decode_pid, decode_supported
from volkswagen.simulate import SimulatedBus


class PidTests(unittest.TestCase):
    def test_common_formulas(self):
        self.assertEqual(decode_pid(0x0C, bytes.fromhex("0C F0"))["value"], 828)
        self.assertEqual(decode_pid(0x0D, bytes([0]))["value"], 0)
        self.assertEqual(decode_pid(0x05, bytes([129]))["value"], 89)
        self.assertAlmostEqual(decode_pid(0x11, bytes([255]))["value"], 100)
        self.assertEqual(decode_pid(0x0F, bytes([71]))["value"], 31)
        self.assertAlmostEqual(decode_pid(0x2F, bytes([158]))["value"], 61.961)
        self.assertEqual(decode_pid(0x42, bytes.fromhex("37 20"))["value"], 14.112)

    def test_supported_bitmap_and_dtcs(self):
        supported = decode_supported(bytes.fromhex("08 18 00 00"), 0x00)
        self.assertEqual(supported, [0x05, 0x0C, 0x0D])
        self.assertEqual(decode_dtc_pair(0x03, 0x01), "P0301")
        self.assertEqual(decode_dtc_pair(0xC1, 0x00), "U0100")
        status = decode_pid(0x01, bytes([0x84, 0x07, 0x65, 0x04]))
        self.assertTrue(status["mil"])
        self.assertEqual(status["dtc_count"], 4)


class IsoTpTests(unittest.TestCase):
    def test_single_frame_and_response_matching(self):
        frame = encode_single_frame(bytes([0x01, 0x0C]))
        self.assertEqual(frame[:4], bytes.fromhex("02 01 0C 00"))
        self.assertTrue(response_matches(0x7DF, False, 0x7E8, False))
        self.assertTrue(response_matches(0x7E0, False, 0x7E8, False))
        self.assertFalse(response_matches(0x7E0, False, 0x7E9, False))
        self.assertEqual(flow_control_id(0x7E8, False), (0x7E0, False))

    def test_multi_frame_reassembly(self):
        assembler = IsoTpReassembler()
        first = bytes.fromhex("10 09 43 03 01 01 33 04")
        self.assertEqual(assembler.feed(first), "need_flow_control")
        done = assembler.feed(bytes.fromhex("21 20 C1 00 00 00 00 00"))
        self.assertEqual(done.payload, bytes.fromhex("43 03 01 01 33 04 20 C1 00"))


class SessionTests(unittest.TestCase):
    def test_simulated_live_pids_and_multiframe_dtcs(self):
        bus = SimulatedBus()
        session = ObdSession(bus, timeout=0.3)
        supported = session.discover_supported()
        self.assertTrue(supported)
        self.assertIn(0x0C, session.supported)
        rpm = session.request_pid(0x0C)[0].decoded["value"]
        self.assertGreater(rpm, 700)
        self.assertLess(rpm, 1000)
        sample = session.poll_live()
        for name in ("rpm", "speed_kph", "coolant_c", "throttle_pct", "intake_c",
                     "fuel_pct", "voltage_v"):
            self.assertIn(name, sample["pids"])
        stored = session.read_dtcs()["stored"]
        codes = stored[0].decoded["codes"]
        self.assertEqual(codes, ["P0301", "P0133", "P0420", "U0100"])
        self.assertGreaterEqual(stored[0].payload[0], 0x43)

    def test_negative_response(self):
        result = interpret_payload(bytes.fromhex("7F 01 12"), 0x01, 0x0C)
        self.assertTrue(result["negative"])
        self.assertEqual(result["nrc"], 0x12)
        self.assertEqual(build_request(0x01, 0x00)[:3], bytes.fromhex("02 01 00"))
