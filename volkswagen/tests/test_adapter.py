import struct
import unittest
from unittest.mock import MagicMock, patch

from volkswagen.adapter import (
    SERIAL,
    GsUsbAdapter,
    decode_usb_packet,
    encode_usb_packet,
    timing_for,
)
from volkswagen.listen import main as listen_main


class AdapterTests(unittest.TestCase):
    def test_verified_timing_and_usb_frames(self):
        self.assertEqual(timing_for(500000, 85), (17, 16, 3))
        self.assertEqual(timing_for(250000, 80), (34, 15, 4))
        packet = encode_usb_packet(0, 0x7DF, bytes.fromhex("02 01 0C 00 00 00 00 00"))
        self.assertEqual(len(packet), 20)
        echo = decode_usb_packet(packet, 0.1)
        self.assertTrue(echo.echo)
        rx = decode_usb_packet(struct.pack("<IIBBBB8s", 0xFFFFFFFF, 0x7E8, 8, 0, 0, 0,
                                           bytes.fromhex("04 41 0C 0C F0 00 00")), 0.2)
        self.assertFalse(rx.echo)
        self.assertEqual(rx.can_id, 0x7E8)
        self.assertEqual(SERIAL, "0014003730364B0238323833")

    def test_open_uses_listen_only_and_never_resets(self):
        device = MagicMock()
        device.serial_number = SERIAL
        device.product = "canable2 gs_usb"
        device.ctrl_transfer.return_value = struct.pack(
            "<10I", 0xF3, 170000000, 2, 256, 2, 128, 128, 1, 512, 1)
        with patch("volkswagen.adapter.usb.core.find", return_value=[device]), \
                patch("volkswagen.adapter.usb.util.claim_interface"), \
                patch("volkswagen.adapter.usb.util.release_interface") as release, \
                patch("volkswagen.adapter.usb.util.dispose_resources"):
            adapter = GsUsbAdapter.open(listen_only=True)
            adapter.close()
        device.reset.assert_not_called()
        modes = [struct.unpack("<II", call.args[4]) for call in device.ctrl_transfer.call_args_list
                 if call.args[0] == 0x41 and call.args[1] == 2]
        self.assertEqual(modes, [(0, 0), (1, 1), (0, 0)])
        release.assert_called()

    def test_listen_list_without_hardware(self):
        with patch("volkswagen.listen.list_adapters", return_value=[]):
            with self.assertRaises(SystemExit):
                listen_main(["--list"])
