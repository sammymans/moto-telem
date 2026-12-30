import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from volkswagen.log import main as log_main
from volkswagen.poll import main as poll_main
from volkswagen.simulate import ReplayBus, write_fixture
from volkswagen.sweep import cases, main as sweep_main


class PollLogSweepTests(unittest.TestCase):
    def test_sweep_dry_run_and_simulate(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(sweep_main(["--dry-run"]), 0)
        self.assertIn("11-bit functional 500k", output.getvalue())
        self.assertEqual(len(cases()), 4)
        with tempfile.TemporaryDirectory() as temporary:
            summary = Path(temporary) / "found.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sweep_main(["--simulate", "--output", str(summary)]), 0)
            data = json.loads(summary.read_text())
            self.assertEqual(data["status"], "found")
            self.assertIn(0x0C, data["selected"]["supported"])

    def test_poll_simulate_once_and_log(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(poll_main(["--simulate", "--once"]), 0)
        text = output.getvalue()
        self.assertIn("RPM", text)
        self.assertIn("P0301", text)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "session.jsonl"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(log_main(["--simulate", "--seconds", "0.4",
                                           "--interval", "0.1", "--output", str(path)]), 0)
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(rows[0]["type"], "meta")
            self.assertTrue(any(row.get("type") == "sample" for row in rows))

    def test_replay_fixture_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "idle.jsonl"
            write_fixture(path, samples=3)
            bus = ReplayBus(path)
            sample = bus.current_sample()
            self.assertIn("rpm", sample["pids"])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(poll_main(["--replay", str(path), "--once"]), 0)
            self.assertIn("RPM", output.getvalue())
