# moto-telem

Telemetry experiments for a **2019 Yamaha YZF-R3**, using an original ESP32,
MCP2562FD CAN transceiver, and DSD TECH SH-C31G USB-CAN adapter on a Mac.
The goal is a custom PCB with an MCU, transceiver, bike power supply/protection,
and chosen peripherals. The laptop and USB adapter are development tools.

**Status, September 18:** a bike node acknowledges ESP32 requests at 500 kbit/s
with the USB-CAN adapter disconnected. Both test devices can send and receive
in the field wiring. No bike data frame or OBD reply has been observed.
The three field comparisons and two laptop sweeps are recorded; next work is
finding a documented working diagnostic exchange for this connection.

- [Experiment log and ACK/code audit](diagnostics/experiment-log.md): challenges,
  tests, discoveries, and remaining questions.
- [Diagnostic evidence](diagnostics/README.md): retained captures, sweep summaries,
  wiring diagrams, and adapter details.
- [ESP32 field firmware and all three tests](firmware/esp32_obd_probe/README.md).
- [ESP32 bench setup](firmware/esp32_can_sender/README.md).

## Laptop setup and passive capture

Install [uv](https://docs.astral.sh/uv/) and Homebrew `libusb` (`brew install libusb`), then:

```sh
uv sync
uv run scripts/listen_can.py --list
uv run scripts/listen_can.py --seconds 30 --output diagnostics/bike-new-session-001.jsonl
```

Start capture before turning ignition ON, engine-stop switch RUN, engine stopped.
The listener defaults to **hardware listen-only at 500 kbit/s**, sample point 85%.
It prints all received IDs, separates USB TX echoes, and stops CAN on exit
without resetting USB. Omit `--seconds` to listen until Ctrl+C. Run only one CAN
application at a time. Existing output files are never overwritten.

Root-level JSONL captures and generated sweep folders are ignored by Git.
Keep meaningful captures in `diagnostics/evidence/`, summaries in
`diagnostics/sweeps/`, and record their setup and interpretation in the log.

## Diagnostic tools

The [OBD suite guide](diagnostics/obd-suite.md) documents request coverage,
options, stop conditions, and recorded outcomes. Preview its plan without USB
access or file writes:

```sh
uv run scripts/obd_sweep.py --dry-run
uv run scripts/listen_can.py --help
```

For a future experiment with a specific new hypothesis, the existing active
commands are `uv run scripts/listen_can.py --obd` for one supported-PID request
and `uv run scripts/obd_sweep.py` for the bounded 82-case suite. Use ignition ON,
engine OFF, bike stationary, and the measured wiring/termination below.
The completed runs found no response; repeating them is not the current next step.

The adapter can retry transmissions in hardware until CAN stops. Its USB TX echo
does not establish a bike ACK or diagnostic reply. The ESP32 field sketch reports
controller TX status and uses single-shot transmission; see its instructions.

## Motorcycle connection

[AiM's R3 guide](https://dwls.aim-sportline.com/ecu/stock/yamaha/Yamaha_R3_2018_eng.pdf)
identifies the four-pin ABS diagnostic connector under the tail.
Confirm the actual connector and any cable mapping before using these colours:

| Motorcycle wire | SH-C31G connection |
| --- | --- |
| Blue/red CAN-H | CAN-H |
| Blue/black CAN-L | CAN-L |
| Black GND | Isolated GND (`GND-CAN`) |
| Red/black battery supply | Leave disconnected |

Leave the adapter's **+5 V output disconnected**. Change wiring with ignition OFF
and USB unplugged. Keep **BOOT OFF** and **R120 OFF** when tapping the existing
vehicle bus. Remove the bench termination before motorcycle testing. For the
adapter-only setup, disconnect the ESP32 and connect vehicle ground on the
isolated CAN side. For the deliberate three-node ESP32 experiment, follow the
[field sketch wiring and upload instructions](firmware/esp32_obd_probe/README.md).
Its USB-powered ESP32 joins vehicle and laptop grounds, bypassing that isolation.
See [DSD hardware documentation](https://github.com/dsdtech-official/can-adapters/tree/main/SH-C31G/hardware)
and [termination guidance](https://github.com/dsdtech-official/can-adapters/blob/main/docs/termination.md).

The [AiM kit guide](https://www.aim-sportline.com/download/doc/eng/bike_kits/yamaha/aim_kits_for_sports_bikes_yamaha_doc_04_eng.pdf)
covers the 2018–2021 connector and shows 500 kbit/s, silent mode, and termination
disabled (section 4). Exact market/ABS applicability and the diagnostic request
sequence for this bike remain unverified.

## ESP32 bench tests

Follow the [bench setup](firmware/esp32_can_sender/README.md) and
[wiring diagram](diagnostics/wiring/esp32-mcp2562fd-breadboard.svg).
Both directions passed at 500 kbit/s. The bench sketch defaults to normal-mode
reception; use the separate field sketch for listen-only bike experiments.

## Adapter recovery

If `--list` cannot find the adapter, inspect USB:

```sh
ioreg -p IOUSB -w 0
```

Normal identity is `canable2 gs_usb` (`1d50:606f`); the bootloader appears as
`DFU in FS Mode` (`0483:df11`). If DFU is confirmed, disconnect the motorcycle,
check BOOT is OFF, then start the existing firmware:

```sh
dfu-util -d 0483:df11 -S 3846386A3036 -a 0 -s 0x08000000:leave
uv run scripts/listen_can.py --list
```

This does not flash or erase firmware. Recovery previously returned exit code 74
and a status error despite successfully starting CAN firmware; always verify USB
identity afterward. The startup cause is unresolved. The original firmware backup
is kept locally outside Git; see its [location and checksum](diagnostics/README.md#local-firmware-backup).

## Tests

```sh
uv run python -m unittest discover -s tests -v
```

The host tests and native ESP32 simulation cover parsing, transmit limits,
ACK/echo/reply distinctions, receive handling, and cleanup without contacting
hardware. The September 18 audit passed all 36 test methods, including 21 ESP32
scenarios; details and firmware compilation results are in the experiment log.
