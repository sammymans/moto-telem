# ESP32 field listener and OBD transmission-status probe

One sketch covers all three field tests using the original ESP32 and MCP2562FD.
It starts in **listen-only at 500 kbit/s**, continuously prints all received
frames, and reports counts every two seconds. Entering **p** stops the listener
and runs **OBD SUITE v2: up to 11 read-only requests**, with hardware TX status
and all received frames printed for each case. One p run is allowed per boot.

**All three comparisons completed on September 18.** With the adapter absent,
the bike acknowledged all 11 requests and no RX frames appeared. The adapter
observer captured exactly those 11 requests; the reverse check showed ESP32
receiving the adapter's request. No bike diagnostic reply has been observed.
The [experiment log and code audit](../../diagnostics/experiment-log.md) records
the evidence, ACK interpretation, and receive-window/error-reporting limits.

| Test | Transmitter | Independent listener | Question tested |
| --- | --- | --- | --- |
| 1 | Laptop / SH-C31G | ESP32 in listen-only | Can ESP32 read the adapter's request? |
| 2 | ESP32 | SH-C31G in listen-only | Can a second receiver see the requests or additional frames? |
| 3 | ESP32, adapter disconnected | ESP32 also receives | Does a bike node ACK, and can the MCU receive a diagnostic answer? |

The procedures below preserve how to reproduce the tests. They were performed
in order **3, 2, 1**; repeating them requires a new reason.

## What p runs now

At 500 kbit/s using the same timing and zero padding as the acknowledged test:

| Cases | Request ID | Service 01 PIDs |
| --- | --- | --- |
| 1–5 | 7DF, standard functional | 00 supported (baseline), 0C RPM, 0D speed, 05 coolant, 11 throttle |
| 6–7 | 7E0, standard physical | 00 supported, 0C RPM |
| 8–9 | 18DB33F1, 29-bit functional | 00 supported, 0C RPM |
| 10–11 | 18DA10F1, 29-bit physical candidate | 00 supported, 0C RPM |

Each case submits exactly one single-shot frame (no automatic retransmission),
payload `02 01 PID 00 00 00 00 00`, DLC 8. It listens for up to two seconds,
stops/uninstalls CAN, and prints TX status, RX count, errors, and cleanup status.
After an acknowledged, error-free case with no RX, CAN remains stopped for
500 ms before the next case. Total about 30 seconds, maximum 11 attempts.

Any received frame stops progression to the next case; the current receive
window continues to capture more frames. A reported CAN error, failed or
unconfirmed transmission, arbitration loss, RX queue overflow, reported API failure, nonzero
error counters, or cleanup failure stops the suite. Error alerts end the active
window early. There is no automatic retry/resume. Reset returns to passive
listening and rearms p. PIDs/addresses are discovery candidates, not verified
Yamaha support. The suite sends no session changes, resets, writes, or code clears.

Addressing reference: [ELM327 datasheet](https://www.elmelectronics.com/wp-content/uploads/2016/07/ELM327DS.pdf),
OBD CAN headers and responder addressing. All RX IDs are printed without OBD
filtering or decoding; retain the complete Serial Monitor output for inspection.

## Test 3: ESP32 sends and receives without the adapter

Use the same sketch and breadboard, with the SH-C31G disconnected from the CAN
network. Bike CAN-H goes to
chip pin7's row, CAN-L to pin6's row, and diagnostic ground to ESP32/chip ground.
Remove the breadboard 120 ohm resistor; retain the capacitors and proven supply
wiring. Connect only the ESP32 USB to the laptop for power and Serial Monitor.
Do not connect the bike's power wire to the board.

Upload with the bike disconnected, then wire with ignition OFF and USB unplugged.
Power up, confirm `LISTEN ONLY READY` at 115200 baud, and turn ignition ON with
engine OFF. Watch incoming frames, then enter **p** once for the suite. Inspect
per-case TX status and all RX in Serial Monitor; allow about 30 seconds.
No laptop CAN script is needed. Reset returns to passive listening and rearms p.
This setup connects bike ground to laptop ground through the ESP32 USB.

The diagram and comparison instructions below include an optional CAN-adapter
branch. **Omit that branch for the ESP32-only test.** Firmware is the same.

[Bike wiring diagram (SVG)](../../diagnostics/wiring/esp32-mcp2562fd-bike-wiring.svg)
shows the existing breadboard plus the three new bike connections, the removed
120 ohm resistor, and R120 OFF.

## Setup

1. Disconnect the motorcycle while uploading `esp32_obd_probe.ino`. In Arduino
   IDE select **ESP32 Dev Module**, using the installed Espressif core. Serial
   Monitor is **115200 baud**. There is no automatic transmission on boot.
   Confirm `LISTEN ONLY READY` after upload. Do not use the old bench sketch:
   even its receiver mode sends acknowledgements.
2. With ignition OFF and equipment unpowered, reuse the
   [bench transceiver wiring](../../diagnostics/wiring/esp32-mcp2562fd-breadboard.svg):
   GPIO21 to TXD, GPIO22 to RXD, VDD 5 V, VIO 3.3 V, STBY grounded, and the two
   100 nF bypass capacitors. Do not connect the bike's supply pin to the board.
3. Remove both bench terminators. SH-C31G R120 remains OFF for the measured
   bike connection. Connect CAN-H and CAN-L in parallel to both transceivers,
   and bike diagnostic ground to MCP2562FD/ESP32 ground and SH-C31G GND-CAN.
   Keep leads short. The old bench sketch must not be running on the bike.
4. The ESP32 board is not isolated: using its laptop USB connection for Serial
   Monitor connects vehicle ground to laptop ground, bypassing the SH-C31G's
   isolation. Account for this when choosing the wiring/power arrangement;
   do not connect the adapter's +5 V output to anything.
5. Power up. Keep the bike stationary with ignition ON, engine-stop switch RUN.
   Keep the engine OFF. Confirm Serial Monitor says **LISTEN ONLY READY**.

### Exact connections

Keep the proven breadboard wiring. For the eight-pin MCP2562FD (top view,
notch at top: pins 1–4 down the left, 5–8 up the right):

| MCP2562FD pin | Connect to |
| --- | --- |
| 1 TXD | ESP32 GPIO21 |
| 2 VSS/GND | ESP32 GND and bike diagnostic ground |
| 3 VDD | Existing verified USB-derived 5 V supply |
| 4 RXD | ESP32 GPIO22 |
| 5 VIO | ESP32 3V3 |
| 6 CANL | Bike CAN-L and SH-C31G CAN-L |
| 7 CANH | Bike CAN-H and SH-C31G CAN-H |
| 8 STBY | ESP32 GND |

The shared ground also connects to the adapter's **GND-CAN**. Both USB devices
connect to the laptop. Leave bike battery supply and adapter +5 V unused.
Keep the 100 nF capacitors across VDD–GND and VIO–GND. Do not feed VDD from an
unverified VIN pin. Pinout and supplies follow the
[Microchip datasheet](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP2561-2FD-High-Speed-CAN-Flexible-Data-Rate-Transceiver-DS20005284.pdf).

This joins the three nodes in parallel: CAN-H to CAN-H, CAN-L to CAN-L, ground
to ground. CAN does not pass through the ESP32 on its way to the USB adapter.
The bench diagram includes a 120 ohm resistor at h11–h12: **remove that resistor
for this bike setup**, and keep the SH-C31G R120 switch OFF. Retain both capacitors.

## Test 1: ESP32 listens to a laptop request

With ignition ON, engine OFF, and `LISTEN ONLY READY` visible, leave the ESP32
listening. Run one laptop request (not the sweep):

```sh
uv run scripts/listen_can.py --obd --output diagnostics/bike-esp-listens-new-001.jsonl
```

Look in **ESP32 Serial Monitor** for:

```text
RX ID=0x7DF STD DLC=8 DATA=02 01 00 00 00 00 00 00
```

That is the laptop's request, not a bike reply. Seeing it establishes that the
request was readable at the ESP32 connection. The laptop capture does not log
the ESP32's passive reception; save/copy the Serial Monitor evidence separately.
An absence of received frames does not locate a fault or distinguish an invalid
attempt from absent signalling. The ESP32 supplies no ACK in this test.

## Test 2: ESP32 sends, laptop adapter listens

Wait for the laptop OBD command to finish and CAN to stop. The wiring and ESP32
firmware stay the same. Do not run an OBD sweep or normal-mode capture concurrently.

Start the laptop capture in its default **LISTEN ONLY** mode:

```sh
uv run scripts/listen_can.py --seconds 60 --output diagnostics/bike-esp32-obd-new-001.jsonl
```

Do not add `--normal`, `--obd`, or `--bench-send`. The laptop adapter must not
acknowledge the ESP32 request for this experiment to tell us about the bike.

While capture is running, enter **p** in ESP32 Serial Monitor. The board stops
and uninstalls the passive controller, then runs the 11-case suite described
above, starting with the acknowledged 7DF/PID 00 baseline. It accepts at most
one suite per boot. Reset to re-arm, then enter p explicitly for another run.
Save output from both receivers; a frame seen by either is worth inspecting.

## Interpret

| Result | Meaning |
| --- | --- |
| `Submitted once` | Driver accepted the attempt; no success established yet |
| `TX_SUCCESS` | Another CAN node acknowledged the transmission in normal mode |
| `TX_FAILED` | Single attempt failed; does not uniquely identify missing ACK, wiring, bitrate, or arbitration loss |
| `TX_UNCONFIRMED` | No completion alert within the window; controller stopped |
| `RX ...` | Received CAN frame; inspect separately for a diagnostic response |

The sketch also reports alerts, TX/RX error counters, bus errors, arbitration
losses, and missed receive frames. `BUS_ERROR` alone does not identify an ACK
error. The SH-C31G capture may see the ESP32's outgoing `0x7DF` request; that is
**not a frame from the motorcycle**. TX_SUCCESS does not identify which bike
module acknowledged or prove it understood OBD. An actual diagnostic reply is
stronger evidence.

Optional bench validation before bike use: with the motorcycle disconnected
and the original bench termination restored, compare the SH-C31G in normal
receive mode (expected TX_SUCCESS) against listen-only (no acknowledging node;
expected failed or unconfirmed transmission). Use new output files and reset
the ESP32 between runs. Each reset starts in listen-only; enter p explicitly
to transmit again. Restore vehicle wiring and R120 OFF afterward.

## Validation

The September 18 audit passed all 36 repository test methods, including 21
native C++ scenarios against this sketch with a simulated TWAI driver. The
unchanged sketch compiled with Espressif Arduino core 3.3.11 for
`esp32:esp32:esp32` (280140 flash bytes / 22124 RAM bytes). Simulations verify
software behavior; the separate owner-run field results establish physical ACK
and reception. See the [audit](../../diagnostics/experiment-log.md#september-18-code-audit)
for coverage, source hash, and known observation limits.

```sh
uv run python -m unittest discover -s tests -p test_esp32_probe.py -v
```

Reference: [Espressif TWAI documentation](https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32/api-reference/peripherals/twai.html)
explains normal mode, single-shot transmission, and TX_SUCCESS/TX_FAILED alerts.
