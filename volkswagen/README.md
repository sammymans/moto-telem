# Volkswagen Golf OBD2

This folder is for a friend's **Volkswagen Golf**. It is separate from the
2019 Yamaha YZF-R3 motorcycle work in the rest of this repository.

The tools talk ISO 15765-4 OBD2 over classic CAN with the same DSD TECH
SH-C31G USB-CAN adapter used on the bike (`canable2 gs_usb`, `1d50:606f`).
Passenger-car OBD is typically **500 kbit/s**, 11-bit IDs, functional request
`0x7DF`. That has **not** been proven on this Golf yet.

## Hardware and wiring

The SH-C31G is a CAN adapter, not an OBD dongle. Make a short cable from the
car's 16-pin OBD2 socket to the adapter. Confirm the pinout on the actual car
before connecting.

| OBD2 pin | Signal | SH-C31G |
| --- | --- | --- |
| 6 | CAN-H | CAN-H |
| 14 | CAN-L | CAN-L |
| 4 or 5 | Ground | Isolated `GND-CAN` |
| 16 | Battery +12 V | Leave disconnected |

Leave the adapter **+5 V** output disconnected. Keep **BOOT OFF**. Keep
**R120 OFF** on a car that already terminates the diagnostic CAN bus. Change
wiring with ignition OFF and USB unplugged. Use ignition ON; the engine may
be stopped or idling. Run only one CAN program at a time.

The adapter timing matches the verified motorcycle setup: 170 MHz clock,
500 kbit/s, sample point 85%, and no USB reset. Listen-only capture is the
passive default. Polling, logging, discovery, and the live UI use normal mode
so the adapter can ACK and send requests.

## Setup

From the repository root:

```sh
uv sync
uv run python -m volkswagen.listen --list
```

`--list` only identifies the adapter. The Golf commands below need the cable
and the car. Until that has been tried, use `--simulate` or `--replay`.

## Scripts

```sh
# Passive capture
uv run python -m volkswagen.listen --seconds 10 --output volkswagen/logs/listen.jsonl

# Find a working address / bitrate, then stop
uv run python -m volkswagen.sweep --dry-run
uv run python -m volkswagen.sweep

# Live PIDs in the terminal: RPM, speed, coolant, throttle, intake,
# fuel, battery voltage, plus stored/pending DTCs
uv run python -m volkswagen.poll
uv run python -m volkswagen.poll --once

# Record decoded samples
uv run python -m volkswagen.log --seconds 30
```

Discovery tries 11-bit 500 kbit/s first, then `0x7E0`, then 29-bit 500 kbit/s,
then 250 kbit/s. It stops at the first Mode 01 PID 00 reply. These scripts
read data; they do not clear trouble codes.

## Live UI without the car

```sh
uv run python -m volkswagen.server --simulate
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). The simulator is a
stand-in Golf ECU with moving idle values and example DTCs. Replay a recorded
or fixture log with:

```sh
uv run python -m volkswagen.server --replay volkswagen/fixtures/simulated-idle.jsonl
```

On the car, after wiring:

```sh
uv run python -m volkswagen.server
```

## Tests

```sh
uv run python -m unittest discover -s volkswagen/tests -t . -v
```

These tests use the simulator, replay files, and a mocked adapter. They do
not contact the Golf.
