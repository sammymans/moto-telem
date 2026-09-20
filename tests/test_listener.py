import contextlib
import io
import itertools
import struct
import unittest
from unittest.mock import MagicMock, patch

from scripts import listen_can


def frame(can_id=0x123, data=b"\x01\x02", echo=0xFFFFFFFF, flags=0):
    return struct.pack("<IIBBBB8s", echo, can_id, len(data), 0, flags, 0, data)


class ListenerTests(unittest.TestCase):
    def test_frame_types(self):
        standard = listen_can.decode_frame(frame(), 1.5)
        self.assertEqual(standard["id"], "0x123")
        self.assertEqual(standard["data"], "0102")
        extended = listen_can.decode_frame(frame(0x801ABCDE), 0)
        self.assertTrue(extended["extended"])
        self.assertEqual(extended["id"], "0x1abcde")
        self.assertEqual(listen_can.decode_frame(frame(0x40000123), 0)["data"], "")
        self.assertTrue(listen_can.decode_frame(frame(0x20000001), 0)["error"])
        self.assertIsNone(listen_can.decode_frame(frame(echo=0), 0))

    def test_rejects_invalid_frames(self):
        for packet in (b"short", frame(flags=2)):
            with self.subTest(packet=packet), self.assertRaises(RuntimeError):
                listen_can.decode_frame(packet, 0)

    def run_mock_capture(self, reads, feature=0xF3, args=(), write_effect=None):
        device = MagicMock()
        device.serial_number = listen_can.SERIAL
        device.product = "canable2 gs_usb"
        caps = struct.pack("<10I", feature, 170000000, 2, 256, 2, 128, 128, 1, 512, 1)
        device.ctrl_transfer.return_value = caps
        device.read.side_effect = reads
        device.write.return_value = 20
        device.write.side_effect = write_effect
        output = io.StringIO()
        with (patch.object(listen_can.usb.core, "find", return_value=[device]),
              patch.object(listen_can.usb.util, "claim_interface"),
              patch.object(listen_can.usb.util, "release_interface") as release,
              patch.object(listen_can.usb.util, "dispose_resources") as dispose,
              patch("sys.argv", ["listen_can.py", *args]), contextlib.redirect_stdout(output)):
            try:
                self.last_result = listen_can.main()
            finally:
                self.last_device = device
                self.last_release = release
                self.last_dispose = dispose
                device.reset.assert_not_called()
                if "--obd" not in args and "--bench-send" not in args:
                    device.write.assert_not_called()
        return device, output.getvalue()

    def test_listen_only_and_ctrl_c_cleanup(self):
        device, output = self.run_mock_capture([
            listen_can.usb.core.USBTimeoutError("timeout"), frame(), KeyboardInterrupt(),
        ])
        transfers = [c.args for c in device.ctrl_transfer.call_args_list]
        modes = [struct.unpack("<II", c[4]) for c in transfers if c[0] == 0x41 and c[1] == 2]
        self.assertEqual(modes, [(0, 0), (1, 1), (0, 0)])
        timing = next(struct.unpack("<5I", c[4]) for c in transfers if c[0] == 0x41 and c[1] == 1)
        prop, phase1, phase2, sjw, brp = timing
        self.assertEqual(170000000 / (brp * (1 + prop + phase1 + phase2)), 500000)
        # Older CANable firmware silently rejects segments above these limits.
        self.assertLessEqual(prop + phase1, 16)
        self.assertLessEqual(phase2, 8)
        self.assertLessEqual(sjw, 4)
        device.write.assert_not_called()
        self.last_release.assert_called_once_with(device, 0)
        self.last_dispose.assert_called_once_with(device)
        self.assertIn("Received 1 CAN frames", output)

    def test_malformed_packet_stops_can(self):
        with self.assertRaises(RuntimeError):
            self.run_mock_capture([b"bad"])
        last = self.last_device.ctrl_transfer.call_args.args
        self.assertEqual(last[:4], (0x41, 2, 0, 0))
        self.assertEqual(struct.unpack("<II", last[4]), (0, 0))
        self.last_release.assert_called_once()

    def test_sample_point_changes_sampling_without_changing_bitrate_or_request(self):
        for sample, expected in ((85, (1, 15, 3, 1, 17)), (80, (1, 14, 4, 1, 17))):
            for mode_args in ([], ["--obd"]):
                with self.subTest(sample=sample, mode=mode_args):
                    device, output = self.run_mock_capture([KeyboardInterrupt()],
                        args=["--sample-point", str(sample), *mode_args])
                    timing = next(struct.unpack("<5I", c.args[4]) for c in device.ctrl_transfer.call_args_list
                                  if c.args[0] == 0x41 and c.args[1] == 1)
                    self.assertEqual(timing, expected)
                    prop, phase1, phase2, sjw, brp = timing
                    quanta = 1 + prop + phase1 + phase2
                    self.assertEqual(170000000 / (brp * quanta), 500000)
                    self.assertEqual(100 * (1 + prop + phase1) / quanta, sample)
                    self.assertIn(f"sample point {sample}%", output)
                    if mode_args:
                        device.write.assert_called_once_with(0x02, struct.pack(
                            "<IIBBBB8s", 0, 0x7DF, 8, 0, 0, 0,
                            bytes.fromhex("02 01 00 00 00 00 00 00")), timeout=100)

    def test_refuses_non_passive_adapter(self):
        with self.assertRaises(SystemExit):
            self.run_mock_capture([], feature=0xF2)
        self.assertTrue(all(c.args[0] == 0xC1 for c in self.last_device.ctrl_transfer.call_args_list))
        self.last_device.read.assert_not_called()

    def test_250k_timing_and_listen_only_mode(self):
        for sample in (80, 85):
            with self.subTest(sample=sample):
                device, output = self.run_mock_capture([frame(), KeyboardInterrupt()],
                    args=["--bitrate", "250000", "--sample-point", str(sample)])
                timing = next(struct.unpack("<5I", c.args[4]) for c in device.ctrl_transfer.call_args_list
                              if c.args[0] == 0x41 and c.args[1] == 1)
                prop, phase1, phase2, sjw, brp = timing
                self.assertEqual(brp, 34)
                self.assertEqual(170000000 / (brp * (1 + prop + phase1 + phase2)), 250000)
                self.assertEqual(100 * (1 + prop + phase1) / (1 + prop + phase1 + phase2), sample)
                modes = [struct.unpack("<II", c.args[4]) for c in device.ctrl_transfer.call_args_list
                         if c.args[0] == 0x41 and c.args[1] == 2]
                self.assertEqual(modes, [(0, 0), (1, 1), (0, 0)])
                self.assertIn("250000 bit/s", output)
                device.write.assert_not_called()

    def test_250k_rejects_unbounded_active_modes_before_usb_access(self):
        for mode_args in (["--normal"], ["--bench-send"],
                          ["--obd", "--seconds", "3"], ["--obd", "--list"]):
            with self.subTest(mode=mode_args), patch.object(listen_can.usb.core, "find") as find:
                with patch("sys.argv", ["listen_can.py", "--bitrate", "250000", *mode_args]), \
                        contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        listen_can.main()
                find.assert_not_called()

    def test_normal_receive_is_explicit_and_stops_on_exit(self):
        device, output = self.run_mock_capture([frame(), KeyboardInterrupt()], args=["--normal"])
        modes = [struct.unpack("<II", c.args[4]) for c in device.ctrl_transfer.call_args_list
                 if c.args[0] == 0x41 and c.args[1] == 2]
        self.assertEqual(modes, [(0, 0), (1, 0), (0, 0)])
        self.assertIn("NORMAL (ACKs/error signalling enabled)", output)
        self.assertIn("Received 1 CAN frames", output)
        self.last_release.assert_called_once_with(device, 0)
        self.last_dispose.assert_called_once_with(device)

    def test_obd_request_and_real_reply(self):
        response = bytes.fromhex("06 41 00 08 10 00 00 00")
        device, output = self.run_mock_capture([
            frame(0x7DF, bytes.fromhex("02 01 00 00 00 00 00 00"), echo=0),
            frame(0x7E8, response),
            KeyboardInterrupt(),
        ], args=["--obd"])
        device.write.assert_called_once_with(0x02, struct.pack(
            "<IIBBBB8s", 0, 0x7DF, 8, 0, 0, 0,
            bytes.fromhex("02 01 00 00 00 00 00 00")), timeout=100)
        self.assertIn("not an ECU reply", output)
        self.assertIn("ECU replied. Supported PIDs 01–20: 05, 0C", output)
        modes = [struct.unpack("<II", c.args[4]) for c in device.ctrl_transfer.call_args_list
                 if c.args[0] == 0x41 and c.args[1] == 2]
        self.assertEqual(modes, [(0, 0), (1, 0), (0, 0)])

    def test_probe_variants_send_exact_frames_and_decode_replies(self):
        cases = [
            ("rpm", 0x7DF, "02 01 0C 00 00 00 00 00", 0x7E8,
             "04 41 0C 1F 40 00 00 00", "RPM: 2000"),
            ("physical", 0x7E0, "02 01 00 00 00 00 00 00", 0x7E8,
             "06 41 00 08 10 00 00 00", "Supported PIDs 01–20: 05, 0C"),
            ("physical-rpm", 0x7E0, "02 01 0C 00 00 00 00 00", 0x7E8,
             "04 41 0C 1F 40 00 00 00", "RPM: 2000"),
            ("extended-rpm", 0x98DB33F1, "02 01 0C 00 00 00 00 00", 0x98DAF110,
             "04 41 0C 1F 40 00 00 00", "RPM: 2000"),
            ("extended-physical", 0x98DA10F1, "02 01 00 00 00 00 00 00", 0x98DAF110,
             "06 41 00 08 10 00 00 00", "Supported PIDs 01–20: 05, 0C"),
            ("extended-physical-rpm", 0x98DA10F1, "02 01 0C 00 00 00 00 00", 0x98DAF110,
             "04 41 0C 1F 40 00 00 00", "RPM: 2000"),
            ("extended", 0x98DB33F1, "02 01 00 00 00 00 00 00", 0x98DAF110,
             "06 41 00 08 10 00 00 00", "Supported PIDs 01–20: 05, 0C"),
        ]
        for probe, tx_id, payload, rx_id, reply, decoded in cases:
            with self.subTest(probe=probe):
                device, output = self.run_mock_capture([
                    frame(tx_id, bytes.fromhex(payload), echo=0),
                    frame(rx_id, bytes.fromhex(reply)), frame(0x456), KeyboardInterrupt(),
                ], args=["--obd", probe])
                device.write.assert_called_once_with(0x02, struct.pack(
                    "<IIBBBB8s", 0, tx_id, 8, 0, 0, 0, bytes.fromhex(payload)), timeout=100)
                self.assertIn(decoded, output)
                self.assertIn("Received 2 CAN frames", output)
                self.assertIn("456", output)  # Raw capture continues after a valid reply.

    def test_response_validation_and_negative_response(self):
        cases = [
            ("rpm", 0x7E8, "04 41 0C 00 00", "RPM: 0"),
            ("rpm", 0x7E8, "04 41 0C 00", None),
            ("rpm", 0x7E8, "06 41 00 00 00 00 00", None),
            ("physical", 0x7E9, "06 41 00 00 00 00 00", None),
            ("extended", 0x18DAF110, "06 41 00 00 00 00 00", None),
            ("extended", 0x98DAF210, "06 41 00 00 00 00 00", None),
            ("extended", 0x98DAF110, "03 7F 01 11", "NRC 0x11"),
            ("extended-physical", 0x98DAF111, "06 41 00 00 00 00 00", None),
            ("extended-physical-rpm", 0x98DAF111, "04 41 0C 00 00", None),
            ("extended-physical-rpm", 0x98DAF110, "04 41 0C 00 00", "RPM: 0"),
            ("supported", 0x7E8, "10 08 41 00 00 00 00 00", None),
            ("supported", 0x400007E8, "06 41 00 00 00 00 00", None),
            ("supported", 0x200007E8, "06 41 00 00 00 00 00", None),
        ]
        for probe, can_id, payload, expected in cases:
            with self.subTest(probe=probe, can_id=can_id, payload=payload):
                record = listen_can.decode_frame(frame(can_id, bytes.fromhex(payload)), 0)
                result = listen_can.obd_response(record, probe)
                if expected is None:
                    self.assertIsNone(result)
                else:
                    self.assertIn(expected, result)

    def test_new_physical_addresses_require_the_corresponding_responder(self):
        for request, response, wrong, prefix in (
            (0x7E1, 0x7E9, 0x7E8, "std"),
            (0x7E7, 0x7EF, 0x7E9, "std"),
            (0x18DA11F1, 0x98DAF111, 0x98DAF110, "ext"),
            (0x18DA17F1, 0x98DAF117, 0x98DAF111, "ext"),
        ):
            probe = f"{prefix}-{request:x}-rpm"
            with self.subTest(probe=probe):
                record = listen_can.decode_frame(frame(response, bytes.fromhex("04 41 0C 1A F8")), 0)
                self.assertIn("RPM: 1726", listen_can.obd_response(record, probe))
                record["id"] = hex(wrong & 0x1FFFFFFF)
                self.assertIsNone(listen_can.obd_response(record, probe))

    def test_new_pid_payloads_decoding_and_length_validation(self):
        for name, pid, value, expected in (
            ("speed", 0x0D, 0, "Speed: 0 km/h"),
            ("coolant", 0x05, 0, "Coolant: -40 °C"),
            ("coolant", 0x05, 130, "Coolant: 90 °C"),
            ("throttle", 0x11, 255, "Throttle: 100.0%"),
        ):
            with self.subTest(name=name, value=value):
                probe = f"ext-18da17f1-{name}"
                reply = bytes([3, 0x41, pid, value])
                device, output = self.run_mock_capture([
                    frame(0x98DAF117, reply), KeyboardInterrupt()],
                    args=["--obd", probe, "--padding", "55"])
                device.write.assert_called_once_with(0x02, struct.pack(
                    "<IIBBBB8s", 0, 0x98DA17F1, 8, 0, 0, 0,
                    bytes([2, 1, pid]) + b"\x55" * 5), timeout=100)
                self.assertIn(expected, output)
                for malformed in (reply[:-1], bytes([4, 0x41, pid, value, 0])):
                    record = listen_can.decode_frame(frame(0x98DAF117, malformed), 0)
                    self.assertIsNone(listen_can.obd_response(record, probe))

    def test_all_variants_stop_on_deadline_and_can_error(self):
        for probe in listen_can.OBD_PROBES:
            with self.subTest(probe=probe):
                with patch.object(listen_can.time, "monotonic", side_effect=itertools.count(0, 0.25)):
                    device, output = self.run_mock_capture(
                        listen_can.usb.core.USBTimeoutError("timeout"), args=["--obd", probe])
                device.write.assert_called_once()
                self.assertIn("No valid service 01/PID", output)
                self.assertEqual(struct.unpack("<II", device.ctrl_transfer.call_args.args[4]), (0, 0))
                device, output = self.run_mock_capture([frame(0x20000001)], args=["--obd", probe])
                self.assertIn("Reported CAN error; stopping", output)
                self.assertEqual(struct.unpack("<II", device.ctrl_transfer.call_args.args[4]), (0, 0))

    def test_250k_obd_matrix_remains_one_request_and_stops(self):
        for probe, (can_id, extended, pid) in listen_can.OBD_PROBES.items():
            for sample in (80, 85):
                with self.subTest(probe=probe, sample=sample):
                    with patch.object(listen_can.time, "monotonic", side_effect=itertools.count(0, 0.25)):
                        device, output = self.run_mock_capture(
                            listen_can.usb.core.USBTimeoutError("timeout"),
                            args=["--bitrate", "250000", "--sample-point", str(sample), "--obd", probe])
                    device.write.assert_called_once_with(0x02, struct.pack(
                        "<IIBBBB8s", 0, can_id | (0x80000000 if extended else 0), 8, 0, 0, 0,
                        bytes([2, 1, pid, 0, 0, 0, 0, 0])), timeout=100)
                    modes = [struct.unpack("<II", c.args[4]) for c in device.ctrl_transfer.call_args_list
                             if c.args[0] == 0x41 and c.args[1] == 2]
                    self.assertEqual(modes, [(0, 0), (1, 0), (0, 0)])
                    self.assertIn("250000 bit/s", output)
                    self.assertIn("No valid service", output)

    def test_obd_negative_and_multiple_responses_remain_visible(self):
        _, output = self.run_mock_capture([
            frame(0x7E8, bytes.fromhex("03 7F 01 11")),
            frame(0x7E9, bytes.fromhex("06 41 00 08 10 00 00")), KeyboardInterrupt(),
        ], args=["--obd"])
        self.assertIn("NRC 0x11", output)
        self.assertIn("Supported PIDs", output)
        self.assertNotIn("No valid", output)

    def test_obd_silence_stops_at_deadline(self):
        with patch.object(listen_can.time, "monotonic", side_effect=itertools.count(0, 0.25)):
            device, output = self.run_mock_capture(
                listen_can.usb.core.USBTimeoutError("timeout"), args=["--obd"])
        device.write.assert_called_once()
        self.assertIn("No valid service 01/PID 00 ECU reply", output)
        self.assertEqual(struct.unpack("<II", device.ctrl_transfer.call_args.args[4]), (0, 0))

    def test_particle_padding_and_bounded_request_cadence(self):
        sent_at = []
        elapsed = [0.0]

        def monotonic():
            elapsed[0] += 0.01
            return elapsed[0]

        def write_packet(*args, **kwargs):
            sent_at.append(elapsed[0])
            return 20

        with patch.object(listen_can.time, "monotonic", side_effect=monotonic):
            device, output = self.run_mock_capture(
                itertools.repeat(frame(0x7DF, bytes.fromhex("02 01 0C CC CC CC CC CC"), echo=0)),
                args=["--obd", "rpm", "--padding", "CC", "--requests", "3"],
                write_effect=write_packet)
        self.assertEqual(device.write.call_count, 3)
        for index, call in enumerate(device.write.call_args_list):
            self.assertEqual(call.args[1], struct.pack("<IIBBBB8s", index, 0x7DF, 8, 0, 0, 0,
                bytes.fromhex("02 01 0C CC CC CC CC CC")))
        self.assertEqual(len(sent_at), 3)
        self.assertTrue(all(b - a >= 0.1 for a, b in zip(sent_at, sent_at[1:])))
        self.assertEqual(self.last_result["submitted"], 3)
        self.assertEqual(self.last_result["received"], 0)
        self.assertGreater(self.last_result["tx_echoes"], 0)
        self.assertFalse(self.last_result["interrupted"])

    def test_burst_stops_submitting_on_any_frame_or_error(self):
        for packet in (frame(0x123), frame(0x7E8, bytes.fromhex("03 7F 01 11")),
                       frame(0x20000001)):
            with self.subTest(packet=packet):
                reads = itertools.chain([packet], itertools.repeat(listen_can.usb.core.USBTimeoutError("timeout")))
                with patch.object(listen_can.time, "monotonic", side_effect=itertools.count(0, 0.01)):
                    device, output = self.run_mock_capture(reads, args=["--obd", "--requests", "3"])
                device.write.assert_called_once()

    def test_burst_usb_failure_stops_can(self):
        with self.assertRaises(listen_can.usb.core.USBError):
            self.run_mock_capture(listen_can.usb.core.USBError("lost"),
                                  args=["--obd", "--requests", "3"])
        self.last_device.write.assert_called_once()
        self.assertEqual(struct.unpack("<II", self.last_device.ctrl_transfer.call_args.args[4]), (0, 0))

    def test_bench_probe_is_bounded_and_does_not_claim_echo_is_reception(self):
        payload = bytes.fromhex("10 20 30 40 50 60 70 80")
        reads = itertools.chain([frame(0x321, payload, echo=0)], itertools.repeat(
            listen_can.usb.core.USBTimeoutError("timeout")))
        with patch.object(listen_can.time, "monotonic", side_effect=itertools.count(0, 0.1)):
            device, output = self.run_mock_capture(reads, args=["--bench-send"])
        device.write.assert_called_once_with(0x02, struct.pack(
            "<IIBBBB8s", 0, 0x321, 8, 0, 0, 0, payload), timeout=100)
        self.assertIn("not proof of ESP32 reception", output)
        self.assertIn("Received 0 CAN frames", output)
        modes = [struct.unpack("<II", c.args[4]) for c in device.ctrl_transfer.call_args_list
                 if c.args[0] == 0x41 and c.args[1] == 2]
        self.assertEqual(modes, [(0, 0), (1, 0), (0, 0)])

    def test_bench_probe_stops_on_can_or_usb_error(self):
        self.run_mock_capture([frame(0x20000001)], args=["--bench-send"])
        self.assertEqual(struct.unpack("<II", self.last_device.ctrl_transfer.call_args.args[4]), (0, 0))
        with self.assertRaises(listen_can.usb.core.USBError):
            self.run_mock_capture(listen_can.usb.core.USBError("disconnected"), args=["--bench-send"])
        self.last_release.assert_called_once()
        self.assertEqual(struct.unpack("<II", self.last_device.ctrl_transfer.call_args.args[4]), (0, 0))

    def test_transmit_options_cannot_be_combined_or_left_running(self):
        for args in (["--bench-send", "--obd"], ["--bench-send", "--seconds", "3"],
                     ["--bench-send", "--list"], ["--obd", "unknown"],
                     ["--obd", "rpm", "--seconds", "3"], ["--obd", "physical", "--list"],
                     ["--obd", "extended", "--bench-send"], ["--obd", "--seconds", "nan"],
                     ["--obd", "--seconds", "0"], ["--sample-point", "90"],
                     ["--requests", "3"], ["--bench-send", "--requests", "3"],
                     ["--padding", "CC"], ["--obd", "--requests", "4"], ["--obd", "--padding", "FF"]):
            with self.subTest(args=args), patch.object(listen_can.usb.core, "find") as find:
                with patch("sys.argv", ["listen_can.py", *args]), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        listen_can.main()
                find.assert_not_called()

    def test_obd_stops_on_reported_error(self):
        device, output = self.run_mock_capture([frame(0x20000001)], args=["--obd"])
        self.assertIn("Reported CAN error; stopping", output)
        self.assertNotIn("ECU replied", output)
        self.assertEqual(struct.unpack("<II", device.ctrl_transfer.call_args.args[4]), (0, 0))

    def test_obd_echo_and_unrelated_frames_are_not_replies(self):
        response = bytes.fromhex("06 41 00 08 10 00 00 00")
        _, output = self.run_mock_capture([
            frame(0x7E8, response, echo=0), frame(0x123, response),
            frame(0x800007E8, response), frame(0x7E8, b"\x06\x41\x00"),
            KeyboardInterrupt(),
        ], args=["--obd"])
        self.assertNotIn("ECU replied", output)


if __name__ == "__main__":
    unittest.main()
