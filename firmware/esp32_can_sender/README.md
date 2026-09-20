# ESP32 bench tests

Open `esp32_can_sender.ino` in Arduino IDE. Use the original ESP32 dev board,
with the `esp32 by Espressif Systems` board package and the matching USB port.
For a generic original ESP32 board, select **ESP32 Dev Module**, not an S3 board.

The sketch uses the bundled `driver/twai.h`; no separate CAN library is needed.
TX is **GPIO21**, RX is **GPIO22**, matching our wiring. Serial Monitor: 115200 baud.
`TRANSMIT_TEST_FRAMES` selects the direction; it now defaults to **false** for
the reverse test. The folder name stays the same so Arduino can reopen it.

## Reverse direction: laptop to ESP32

Reopen the updated sketch in Arduino IDE and upload it. Confirm Serial Monitor
shows `RECEIVER READY`. The controller stays in normal mode to acknowledge
frames but the application sends no data frames. It prints frames received
through `twai_receive()`, including their ID, format, DLC and payload.

Stop any Mac listener with Ctrl+C, then run:

```sh
uv run scripts/listen_can.py --bench-send
```

This uses our USB-reset-free path at 500 kbit/s and submits one standard frame,
ID **0x321**, data **10 20 30 40 50 60 70 80**. The adapter has no single-shot
support: hardware retries may occur until CAN stops after at most two seconds
of capture, or earlier if an error frame is received. No OBD request is sent.
The command cannot be combined with `--obd` or `--list`.

Passing evidence is this line in **ESP32 Serial Monitor**, not the laptop's
USB echo or its printed expected result:

```text
RX ID=0x321 STD DLC=8 DATA=10 20 30 40 50 60 70 80
```

This demonstrates SH-C31G physical transmission and ESP32 physical reception.
Zero received frames in the laptop's summary is expected because the ESP32
doesn't send a data reply. **Reverse test passed:** the owner reported the exact
line above in ESP32 Serial Monitor. See [record](../../diagnostics/evidence/esp32-bench-reverse-001.txt).

## Original direction: ESP32 to laptop

Set `TRANSMIT_TEST_FRAMES = true` and upload. It submits only standard
CAN data frame **0x123**, payload **01 02 03 04 05 06 07 08**, every second at
**500 kbit/s**. Single-shot transmission and a disabled TX queue avoid continuous
retries or queued bursts if the adapter isn't acknowledging. The serial message
`Submitted` only means that the driver accepted the attempt, not that CAN
transmission or reception succeeded. Serial Monitor speed: **115200 baud**.

Keep the motorcycle disconnected. Bench termination: SH-C31G **R120 ON**, plus
120 ohms across CAN-H/CAN-L at the MCP2562FD end. BOOT remains OFF. MCP2562FD
VDD uses a verified 5 V supply, VIO uses 3.3 V, STBY is grounded, and the two
100 nF bypass capacitors are fitted. Leave the SH-C31G +5V output unused.

Start the Mac listener in normal receive mode so the second node acknowledges:

```sh
uv run scripts/listen_can.py --normal --bitrate 500000
```

This listener configuration sends acknowledgements/error signalling but does
not submit CAN data messages. Do not use `--obd` for this test. Look for received
ID 0x123, DLC 8, data 01 02 03 04 05 06 07 08, approximately once per second.
Receiving that frame demonstrates the physical ESP32-to-adapter receive path.
No reception does not isolate which component or connection is at fault.

Validation: receiver mode compiled successfully on 2026-09-16 with installed
Espressif Arduino core 3.3.11, FQBN `esp32:esp32:esp32` (275552 bytes flash,
22116 bytes RAM). Host tests cover bounded bench submission, echo handling,
error cleanup and rejection of conflicting transmit options.
The original sender was uploaded by the owner and passed the physical bench
test: [10 exact frames received in 10 seconds](../../diagnostics/evidence/esp32-bench-001.jsonl),
with no reported error frames. This does not establish that every earlier
adapter mode or timing configuration worked.

References:
- [Espressif Arduino TWAI example](https://github.com/espressif/arduino-esp32/blob/master/libraries/ESP32/examples/TWAI/TWAItransmit/TWAItransmit.ino)
- [ESP-IDF 5.4 TWAI API](https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32/api-reference/peripherals/twai.html)
- [Breadboard diagram](../../diagnostics/wiring/esp32-mcp2562fd-breadboard.svg)
- MCP2562FD bypass capacitors: Figure 1-2, page 6 of the
  [Microchip datasheet](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP2561-2FD-High-Speed-CAN-Flexible-Data-Rate-Transceiver-DS20005284.pdf#page=6).
