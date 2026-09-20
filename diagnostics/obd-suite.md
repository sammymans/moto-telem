# One-command OBD discovery suite

The default 82-case sweep completed on September 17 with zero RX. These are
reproduction instructions; see the [experiment log](experiment-log.md) before
planning another field run.

Run `uv run scripts/obd_sweep.py` from the project directory with ignition ON,
engine OFF, bike stationary, engine-stop switch RUN, and the current R120 OFF
setting held fixed. Close other CAN programs. This uses the existing SH-C31G
and laptop. It does not reset USB, recover DFU, or flash firmware.

## Coverage

The default is **82 address/PID combinations at 500 kbit/s**, with sample
point 85% and 00 padding fixed. Allow about 4–5 minutes if every case is silent.
No 250 kbit/s cases are included, per the user's field-testing preference.

| Addressing | Requests covered |
| --- | --- |
| 11-bit functional | `0x7DF` |
| 11-bit physical | `0x7E0` through `0x7E7` |
| 29-bit functional | `0x18DB33F1` |
| 29-bit physical | `0x18DA10F1` through `0x18DA17F1` (destination byte 10–17) |

All requests are service 01, using supported PIDs (00), RPM (0C), speed (0D),
coolant temperature (05), or throttle position (11). Every frame has DLC 8 and
payload `02 01 PID PAD PAD PAD PAD PAD`. No session changes, resets, writes,
trouble-code clearing, flow-control frames, or other services are transmitted.
The 29-bit physical targets are a bounded candidate range, not verified Yamaha
addresses and not exhaustive address discovery.

Order:

1. 28 new physical-address cases: PID 00 across 7E1–7E7 and destinations 11–17,
   then PID 0C across those same addresses.
2. 54 new PID cases: speed, coolant, then throttle across all 18 addresses.
3. With `--include-baseline`, append the eight original address/PID pairs:
   PID 00/0C on 7DF, 7E0, 18DB33F1, and 18DA10F1. Total: 90 cases.

The exclusion of baseline pairs is based on the September 17 field results,
not automatic log scanning or a general resume mechanism. The previous suite
completed all 32 of its 500 kbit/s cases without RX, then was interrupted after
five silent 250 kbit/s cases. The expanded 82-case suite then completed with
246 USB submissions, 246 echoes, zero RX and zero reported errors. Both original
[summaries are retained](README.md#sweep-summaries); these counts do not prove ACK.

## Commands

```sh
uv run scripts/obd_sweep.py
uv run scripts/obd_sweep.py --dry-run
```

The dry run lists cases without USB access or file writes. Optional controls:

```sh
uv run scripts/obd_sweep.py --include-baseline
uv run scripts/obd_sweep.py --padding CC --sample-point 80
uv run scripts/obd_sweep.py --requests 1
uv run scripts/obd_sweep.py --output-dir diagnostics/obd-suite-custom-001
```

Padding accepts 00, CC, or 55; sample point accepts 85 or 80. Each choice remains
fixed for the whole run. These options change the selected plan rather than
multiplying it. The default skips previously tested address/PID pairs even if
padding or sampling changes; use `--include-baseline` to include those pairs.
55 is an optional padding comparison, not a claim of Yamaha support.

Individual cases can use the shared listener, for example:

```sh
uv run scripts/listen_can.py --obd std-7e1-supported
uv run scripts/listen_can.py --obd ext-18da11f1-rpm
uv run scripts/listen_can.py --obd std-7df-speed
```

Names follow `std-CANID-PIDNAME` or `ext-CANID-PIDNAME` with lowercase hex IDs.
PID names are supported, rpm, speed, coolant, and throttle. Original presets
such as `--obd rpm` and `--obd physical` still work.

## Timing, stopping, and evidence

Each case allows up to three USB submissions at least 100 ms apart within one
two-second receive window. The deadline does not restart with each request.
CAN stops between cases, followed by a one-second gap. Default maximum is 246
USB submissions (270 with baselines). Hardware retries may occur until CAN
stops; these counts do not bound physical transmission attempts.

Any received frame suppresses further submissions. Capture continues for the
remaining case window, then the suite stops. Every RX ID is printed and logged,
including unrelated frames, negative responses, and unrecognized payloads.
Physical reply decoding matches 7En to 7E(n+8), or 18DAxxF1 to 18DAF1xx.
Functional requests accept the corresponding standard OBD responder range.
The five positive PID replies and service 01 negative responses are decoded;
zero RPM/speed and zero-valued data are valid responses.

Reported CAN errors stop the active case and suite. USB failures, rejected
configuration, missing adapter, or Ctrl+C also stop it. TX echoes remain
separate from RX and do not establish an ECU reply or verified physical ACK.
ACK-error/bus-off visibility is unverified on this firmware. This is not an
implementation of ISO 15765-4 initialization/error-timing conformance; zero
reported errors does not establish a healthy physical link.

A fresh timestamped `diagnostics/obd-suite-*` directory holds `summary.json`,
per-case terminal transcripts, and raw JSONL captures. Summary plan version is
`address-pid-discovery-v2`; every planned case includes its address, PID, payload,
phase, timing, and padding, even when not run. Results include returned counts,
status, and available error details. Engine and termination settings are logged
as operator instructions, not measurements. Summaries update atomically after
each case and on exit. Existing output directories cannot be reused.

Generated `obd-suite-*` directories are ignored by Git. Copy a useful summary
to `diagnostics/sweeps/`, retain meaningful raw/terminal evidence in
`diagnostics/evidence/`, and add its interpretation to the experiment log before
discarding the generated run. The retained September 17 summaries are unchanged;
their empty frame files and repetitive no-response transcripts were removed.

Exit status 0 means completed without reported failure, including a silent
suite; 1 means error/failure; 130 means interrupted. Read the summary and raw
captures to determine whether any ECU response was received.

## Sources and validation

- [Particle firmware](https://github.com/particle-iot/blueprint-tracker-can/blob/main/firmware/src/main.cpp)
  supplied the original 7DF RPM request, CC padding, and 100 ms request cadence.
  Its hardware-specific clock, power control, and reset code are not used.
- [ELM327 datasheet](https://www.elmelectronics.com/wp-content/uploads/2016/07/ELM327DS.pdf),
  pages 40–41 and 46–47, describes OBD CAN addressing and responder matching.
- [python-OBD commands](https://github.com/brendan-w/python-OBD/blob/master/obd/commands.py)
  and [decoders](https://github.com/brendan-w/python-OBD/blob/master/obd/decoders.py)
  provide a cross-check for the live-data PIDs and decoding formulas.

35 mocked tests passed on September 17 after the expansion. They cover exact
payloads/extended flags, physical responder matching, valid zero and boundary
data, malformed replies, unique coverage, baseline exclusion, option handling,
bounded cadence, all-ID capture, stop conditions, cleanup, and logs through the
actual runner/listener path. No hardware communication occurs in these tests.
