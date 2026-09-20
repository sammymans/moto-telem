import contextlib
import io
import itertools
import json
from pathlib import Path
import tempfile
import struct
import unittest
from unittest.mock import MagicMock, patch

from scripts import obd_sweep


def result(**changes):
    return dict({"received": 0, "errors": 0, "obd_replies": 0,
                 "tx_echoes": 3, "submitted": 3, "interrupted": False}, **changes)


class SweepTests(unittest.TestCase):
    def run_suite(self, directory, side_effect=None, gap_effect=None):
        with patch.object(obd_sweep.listen_can, "main", side_effect=side_effect,
                          return_value=result()) as run, \
                patch.object(obd_sweep.time, "sleep", side_effect=gap_effect) as sleep, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = obd_sweep.main(["--output-dir", str(directory)])
        return code, json.loads((directory / "summary.json").read_text()), run, sleep

    def test_diverse_plan_excludes_previous_pairs_and_alternate_bitrate(self):
        cases = obd_sweep.build_plan()
        self.assertEqual(len(cases), 82)
        unique = {obd_sweep.listen_can.OBD_PROBES[c["probe"]] for c in cases}
        self.assertEqual(len(unique), 82)
        self.assertTrue(unique.isdisjoint(obd_sweep.listen_can.PREVIOUSLY_TESTED_PROBES))
        self.assertEqual((cases[0]["probe"], cases[0]["bitrate"], cases[0]["padding"]),
                         ("std-7e1-supported", 500000, "00"))
        self.assertTrue(all(c["bitrate"] == 500000 and c["sample_point"] == 85 for c in cases))
        self.assertTrue(all(c["phase"] == "new_addresses" for c in cases[:28]))
        self.assertTrue(all(c["phase"] == "new_pids" for c in cases[28:]))
        addresses = {(can_id, ext) for can_id, ext, pid in unique}
        expected = {(0x7DF, False), (0x18DB33F1, True)}
        expected.update((i, False) for i in range(0x7E0, 0x7E8))
        expected.update((0x18DA00F1 | (i << 8), True) for i in range(0x10, 0x18))
        self.assertEqual(addresses, expected)
        self.assertEqual({pid for _, _, pid in unique}, {0, 12, 13, 5, 17})

    def test_optional_baselines_and_fixed_padding_sample(self):
        cases = obd_sweep.build_plan(sample_point=80, padding="55", include_baseline=True)
        self.assertEqual(len(cases), 90)
        self.assertEqual({c["phase"] for c in cases[-8:]}, {"baseline"})
        self.assertTrue(all(c["sample_point"] == 80 and c["padding"] == "55" for c in cases))
        for case in cases:
            payload = bytes.fromhex(case["payload"])
            self.assertEqual(payload[:2], b"\x02\x01")
            self.assertEqual(payload[3:], b"\x55" * 5)
        with patch.object(obd_sweep.listen_can, "main") as run, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(obd_sweep.main(["--dry-run", "--include-baseline",
                                            "--sample-point", "80", "--padding", "cc"]), 0)
        run.assert_not_called()
        self.assertIn("90:", out.getvalue())
        self.assertIn("SP 80%", out.getvalue())
        self.assertIn("padding CC", out.getvalue())

    def test_dry_run_never_accesses_usb_or_writes(self):
        with patch.object(obd_sweep.listen_can, "main") as run, \
                patch.object(Path, "mkdir") as mkdir, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(obd_sweep.main(["--dry-run"]), 0)
        run.assert_not_called()
        mkdir.assert_not_called()
        self.assertIn("82:", output.getvalue())

    def test_full_silent_suite_keeps_counts_and_exact_case_arguments(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            code, summary, run, sleep = self.run_suite(directory)
            self.assertEqual(code, 0)
            self.assertEqual(summary["status"], "completed_no_response")
            self.assertEqual(run.call_count, 82)
            self.assertEqual(sleep.call_count, 81)
            for case, call in zip(summary["cases"], run.call_args_list):
                self.assertEqual(call.args[0], obd_sweep.case_args(case, directory, 3))
                self.assertEqual(case["status"], "no_response")
                self.assertEqual(case["result"]["tx_echoes"], 3)
                self.assertTrue((directory / f"{case['number']:02d}-terminal.txt").exists())

    def test_stops_on_received_frames_errors_and_interrupt(self):
        for response, status, exit_code in (
            (result(received=1, obd_replies=1), "received_frames", 0),
            (result(received=1), "received_frames", 0),
            (result(errors=1), "can_error", 1),
            (result(interrupted=True), "interrupted", 130),
        ):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as temporary:
                code, summary, run, sleep = self.run_suite(Path(temporary) / "run",
                    side_effect=[result(), response])
                self.assertEqual(code, exit_code)
                self.assertEqual(run.call_count, 2)
                self.assertEqual(sleep.call_count, 1)
                self.assertEqual(summary["status"], status)
                self.assertTrue(all(c["status"] == "not_run" for c in summary["cases"][2:]))

    def test_failures_are_logged_and_never_advance(self):
        for failure in (SystemExit("No adapter"), RuntimeError("timing rejected"),
                        obd_sweep.listen_can.usb.core.USBError("USB lost")):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                code, summary, run, sleep = self.run_suite(directory, side_effect=failure)
                self.assertEqual(code, 1)
                run.assert_called_once()
                sleep.assert_not_called()
                self.assertEqual(summary["cases"][0]["status"], "failed")
                self.assertIn("Probe failed", (directory / "01-terminal.txt").read_text())

    def test_ctrl_c_between_cases_does_not_start_another(self):
        with tempfile.TemporaryDirectory() as temporary:
            code, summary, run, sleep = self.run_suite(Path(temporary) / "run", gap_effect=KeyboardInterrupt())
            self.assertEqual(code, 130)
            run.assert_called_once()
            self.assertEqual(summary["cases"][0]["status"], "no_response")
            self.assertEqual(summary["cases"][1]["status"], "not_run")

    def test_existing_directory_is_never_reused(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(obd_sweep.listen_can, "main") as run:
            with self.assertRaises(FileExistsError), contextlib.redirect_stdout(io.StringIO()):
                obd_sweep.main(["--output-dir", temporary])
            run.assert_not_called()

    def test_actual_listener_integration_recognizes_new_physical_address(self):
        listener = obd_sweep.listen_can
        device = MagicMock()
        device.serial_number = listener.SERIAL
        device.product = "mock gs_usb"
        device.ctrl_transfer.return_value = struct.pack(
            "<10I", 0xF3, 170000000, 2, 256, 2, 128, 128, 1, 512, 1)
        device.write.return_value = 20
        echo = struct.pack("<IIBBBB8s", 0, 0x7E1, 8, 0, 0, 0,
                           bytes.fromhex("02 01 00 00 00 00 00 00"))
        response = struct.pack("<IIBBBB8s", 0xFFFFFFFF, 0x7E9, 8, 0, 0, 0,
                               bytes.fromhex("06 41 00 08 10 00 00 00"))
        device.read.side_effect = itertools.chain([echo, response], itertools.repeat(
            listener.usb.core.USBTimeoutError("timeout")))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            with patch.object(listener.usb.core, "find", return_value=[device]), \
                    patch.object(listener.usb.util, "claim_interface"), \
                    patch.object(listener.usb.util, "release_interface") as release, \
                    patch.object(listener.usb.util, "dispose_resources"), \
                    patch.object(listener.time, "monotonic", side_effect=itertools.count(0, 0.01)), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = obd_sweep.main(["--output-dir", str(directory)])
            self.assertEqual(code, 0)
            summary = json.loads((directory / "summary.json").read_text())
            self.assertEqual(summary["status"], "received_frames")
            self.assertEqual(summary["cases"][0]["result"]["obd_replies"], 1)
            self.assertEqual(summary["cases"][0]["result"]["tx_echoes"], 1)
            self.assertEqual(summary["cases"][1]["status"], "not_run")
            self.assertIn("Supported PIDs 01–20: 05, 0C", (directory / "01-terminal.txt").read_text())
            records = [json.loads(line) for line in (directory / "01-frames.jsonl").read_text().splitlines()]
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["id"], "0x7e9")
            device.write.assert_called_once_with(0x02, echo, timeout=100)
            release.assert_called_once()
            device.reset.assert_not_called()
            self.assertEqual(struct.unpack("<II", device.ctrl_transfer.call_args.args[4]), (0, 0))


if __name__ == "__main__":
    unittest.main()
