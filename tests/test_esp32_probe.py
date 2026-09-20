"""Exercise the actual Arduino sketch's suite control flow with a fake TWAI driver.

These simulations do not validate electrical behavior; also compile for ESP32.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class Esp32ProbeTests(unittest.TestCase):
    def test_transmission_bounds_rx_and_failure_stop_conditions(self):
        compiler = shutil.which("c++")
        if compiler is None:
            self.skipTest("C++ compiler required for firmware control-flow simulation")
        fixtures = Path(__file__).parent / "esp32_probe"
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / "test_probe"
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", str(fixtures), str(fixtures / "test_probe.cpp"),
                            "-o", str(executable)], check=True, capture_output=True, text=True)
            for scenario in ("silent", "rx_first", "rx_later", "rx_extended", "tx_failed",
                             "tx_failed_bus_error", "bus_error", "idle_only", "ack_then_unconfirmed",
                             "bus_off", "arbitration", "overflow", "unconfirmed",
                             "submit_error", "receive_error", "status_error", "counter_error",
                             "stop_error", "uninstall_error", "install_error", "start_error"):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(executable), scenario], check=True, timeout=5,
                                   capture_output=True, text=True)
