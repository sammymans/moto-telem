# Vehicle hacking

This repository holds two separate vehicle projects that share a laptop and a
DSD TECH SH-C31G USB-CAN adapter. They are not the same vehicle, the same
connector, or the same result.

## 2019 Yamaha YZF-R3 motorcycle telemetry

The motorcycle work tries to read telemetry from a 2019 Yamaha YZF-R3. The
hardware is an original ESP32, an MCP2562FD CAN transceiver, and the SH-C31G
on a Mac. The longer-term goal is a custom PCB with an MCU, transceiver, bike
power, and protection. The laptop and USB adapter are development tools.

A bike node acknowledges ESP32 requests at 500 kbit/s, and both test devices
can send and receive in the field wiring. No bike data frame or OBD reply was
observed. Motorcycle telemetry did not work. A Rev A KiCad project was started
and currently has an MCP2562FD symbol; the schematic and board are otherwise
empty.

Bench tests of the ESP32 and adapter passed at 500 kbit/s. Field notes,
captures, and wiring live under `diagnostics/` and `firmware/`. The KiCad
files are under `hardware/`.

## Friend's Volkswagen Golf OBD2

After the motorcycle path stalled, the same SH-C31G is being used on a
friend's Volkswagen Golf through the car's OBD2 port. Passenger-car OBD is
typically ISO 15765-4 CAN at 500 kbit/s. The new `volkswagen/` folder has
Python tools to listen, discover a working request, poll common live PIDs,
read trouble codes, log samples, and show a local live gauge UI.

That Golf work has not been proven on the car. The scripts and UI can be
checked here with a simulator or a replay file. Wiring, commands, and the
current limits are in [volkswagen/README.md](volkswagen/README.md).

## Shared adapter notes

Install [uv](https://docs.astral.sh/uv/) and libusb, then `uv sync`. Identify
the adapter with `uv run scripts/listen_can.py --list` or
`uv run python -m volkswagen.listen --list`. Normal USB identity is
`canable2 gs_usb` (`1d50:606f`). If the adapter appears as DFU instead, use
the recovery notes that were written for the motorcycle setup; recovery does
not flash firmware.

Motorcycle host tests:

```sh
uv run python -m unittest discover -s tests -v
```

Volkswagen host tests:

```sh
uv run python -m unittest discover -s volkswagen/tests -t . -v
```
