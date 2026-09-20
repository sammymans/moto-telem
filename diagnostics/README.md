# Diagnostic evidence

Updated 2026-09-19. Start with the [experiment log](experiment-log.md) for the
complete investigation, all three field tests, the ACK/code audit, and next steps.

**Current result:** the bike acknowledges ESP32 transmissions at 500 kbit/s;
both test devices transmit and receive in the field wiring. No bike data frame
or diagnostic reply has been observed. A CAN ACK does not identify the module
or establish that its diagnostic software accepted the request.

## Retained evidence

Original capture and transcript contents are preserved. Owner-reported or
partial console output is labelled within the records and experiment log.

| Evidence | What it records |
| --- | --- |
| [Bench ESP32 → adapter](evidence/esp32-bench-001.jsonl) | 10 exact `0x123` frames |
| [Bench adapter → ESP32](evidence/esp32-bench-reverse-001.txt) | Owner-reported exact `0x321` reception |
| [ESP32, ignition OFF](evidence/bike-20260918-esp32-ignition-off-001.txt) | Failed single attempt; alerts `0x600` |
| [ESP32, ignition ON](evidence/bike-20260918-esp32-ignition-on-001.txt) | Bike-only ACK; alerts `0x2`, no RX |
| [ESP32 11-case suite](evidence/bike-20260918-esp32-suite-001.txt) | Partial transcript and completion: all ACKed, no RX |
| [Adapter observes ESP32](evidence/bike-esp32-obd-001.jsonl) | Exactly 11 outgoing requests, no additional frames |
| [ESP32 observes adapter](evidence/bike-20260918-esp32-listens-001.txt) | Exact adapter request received on ESP32 |
| [Loopback attempt 1](evidence/loopback-usb-only-001.txt), [attempt 2](evidence/loopback-usb-only-002.txt) | Historical loopback/timing investigation; loopback stayed unverified, later physical bench tests passed |

## Sweep summaries

| Run | Cases completed / planned | USB submissions / echoes | RX / reported errors |
| --- | --- | --- | --- |
| [September 17 initial](sweeps/2026-09-17-initial.json) | 37 / 64: 32 at 500k, 5 at 250k; interrupted | 111 / 111 | 0 / 0 |
| [September 17 expanded](sweeps/2026-09-17-expanded.json) | 82 / 82, all at 500k | 246 / 246 | 0 / 0 |

Both summaries retain the original planned cases, parameters, statuses, and
returned counts, including the 27 unrun cases. USB echoes do not prove physical
ACK. The owner stopped further 250k testing. See the [runner guide](obd-suite.md)
for coverage and limits; completed sweeps are not a recommendation to rerun them.

## Wiring and firmware

- [Bike wiring](wiring/esp32-mcp2562fd-bike-wiring.svg): no breadboard terminator;
  adapter R120 OFF for the measured bike connection.
- [Bench wiring](wiring/esp32-mcp2562fd-breadboard.svg): disconnected from bike;
  both bench terminators fitted.
- [Field sketch, upload, and three test procedures](../firmware/esp32_obd_probe/README.md).
- [Bench sketch and procedures](../firmware/esp32_can_sender/README.md).

## USB identity and DFU

| Field | Value |
| --- | --- |
| Adapter | DSD TECH SH-C31G |
| Normal USB | `canable2 gs_usb`, manufacturer `canable.io`, `1d50:606f` |
| CAN serial | `0014003730364B0238323833` |
| Version fields | Firmware `2`, hardware `1` (raw protocol values, not a release name) |
| Capabilities | One channel, 170 MHz clock, feature mask `0xF3`; listen-only and loopback advertised |
| Bootloader | STMicroelectronics `DFU in FS Mode`, `0483:df11` |
| DFU serial | `3846386A3036` |

DFU appeared with BOOT reportedly OFF, both before motorcycle connection and on
reconnection before ignition-on. It also recurred after earlier OBD testing with
USB reportedly still attached; the reset trigger is unknown. A USB-only stability
test (30 seconds idle, five-second passive capture, ten seconds after stop) did not
reproduce it. Recovery and the physical bench tests left the unit in normal mode.

The [manufacturer schematic](https://github.com/dsdtech-official/can-adapters/tree/main/SH-C31G/hardware)
connects RXD and BOOT to MCU PB8-BOOT0. Boot-pin sampling is a possible explanation
for entering DFU after reset, not proof of the reset cause or option-byte settings.
No firmware was flashed or erased. See the [recovery procedure](../README.md#adapter-recovery).

## Local firmware backup

The original 131,072-byte adapter flash backup is retained on this machine at
`.local/adapter-backups/sh-c31g-original-flash-20260916.bin` relative to the repo
root. `.local/` is ignored by Git; a clone will not contain this binary.
Normal DFU recovery starts the already-installed firmware and does not need it.

SHA-256:

```text
4795aaad2360c721822d6a1d1df859fc2801cb65a114d90c68a17943a8cfa990
```

## Reference findings

- [AiM R3 connection guide](https://dwls.aim-sportline.com/ecu/stock/yamaha/Yamaha_R3_2018_eng.pdf)
  documents the four-pin ABS diagnostic connector, wire functions, and OBDII/CAN driver.
  The [kit guide](https://www.aim-sportline.com/download/doc/eng/bike_kits/yamaha/aim_kits_for_sports_bikes_yamaha_doc_04_eng.pdf)
  covers 2018–2021 and shows 500 kbit/s, silent mode, and termination disabled.
  Neither supplies the exact request sequence or market compatibility matrix.
- [I2M's dashboard manual](https://i2m.it/wp-content/uploads/2023/01/Plugplay-manual.pdf),
  printed pages 71–72, describes K-line conversion for R3 dashboard connections.
  This does not contradict diagnostic CAN at a different connector or establish
  that our wires are K-line.
- [FIM's 2019 regulations](https://www.fim-moto.com/fileadmin/library/2019_SBK_SS_SS300_World_Championships_Regulations__update_24_May_.pdf),
  printed page 153, list Euro 3 and Euro 4 variants; no CAN/K-line mapping follows from that.
- Yamaha service manual B7P-F8197-S0, examined through a
  [third-party Spanish copy](https://es.scribd.com/document/637126845/Untitled),
  identifies generic scan-tool kit 90890-03249 and diagnostic blue/red and blue/black
  wires. Applicability to this exact motorcycle remains unverified.
- The R3 owner manual examined was
  [B7P-F8199-E0](https://www.yamaha-parts.ca/thumbs/y/pdf/pb7pf8199e0e.pdf), for YZF320-A.
  Previously supplied PBW3F8199E0E is an XTZ690 manual, not an R3 wiring reference.
- [DSD hardware](https://github.com/dsdtech-official/can-adapters/tree/main/SH-C31G/hardware)
  places GND-CAN on the isolated side. Its warning against PC ground does not prohibit
  vehicle ground. [General termination guidance](https://github.com/dsdtech-official/can-adapters/blob/main/docs/termination.md)
  recommends common ground. The model-specific manual was unavailable during research;
  no mandatory two-wire/three-wire requirement was established from it.

## Keeping this directory small

The September 19 cleanup removed 133 empty frame files (including the incomplete
filename), 119 repetitive no-response transcripts, three superseded planning/result
notes, and the duplicate PNG diagram. The two sweep summaries were checked against
all 119 case transcripts before removal. The experiment log retains the silent
trial outcomes and distinctions between reported results and captured evidence.
The firmware backup was moved to the ignored local directory above.

New root-level JSONL captures and `obd-suite-*` output directories stay local via
`.gitignore`; the runner still writes its full output. Before discarding a run,
record its setup and outcome in the experiment log and copy useful raw evidence
and its summary into `evidence/` and `sweeps/`. Keep unexpected RX or error output
with enough context to investigate it. Historical filenames in retained transcripts
refer to their original locations.
