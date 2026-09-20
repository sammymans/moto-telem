# R3 CAN investigation: challenges, tests, and discoveries

Results through 2026-09-18; reorganized 2026-09-19. This is the consolidated record requested by the owner.
It summarizes the conversation, saved captures, reported Serial Monitor output,
and the September 18 code audit. Superseded planning notes were consolidated
here during cleanup; use this document for the current interpretation.

## What we are trying to achieve

Read useful telemetry from the 2019 Yamaha R3 using an ESP32 and CAN transceiver.
Eventually put the MCU, transceiver, suitable bike power supply/protection, and
chosen peripherals on a custom PCB. USB and the laptop are development tools.

The immediate remaining milestone is **a received data frame from the bike**, ideally
an OBD diagnostic reply. Receiving our own test equipment's requests on a second
device is a successful equipment check, but does not achieve that milestone.

## Where we are now

**A bike CAN node acknowledges our ESP32 transmissions at 500 kbit/s. Both the
ESP32 and USB adapter have independently demonstrated transmission and reception
in the field setup. No bike data frame or diagnostic reply has been observed.**

That narrows the investigation substantially. We are trying to establish why
these standard OBD-II requests produce no observed diagnostic answer on this
connection. The evidence does not yet identify the acknowledging bike module or
prove that the engine ECU accepts these requests through this connector.

| Layer / observation | What it means here |
| --- | --- |
| ESP32 TWAI controller | The MCU peripheral handles Classical CAN frames, timing, arbitration, and error/ACK detection. It does not automatically implement OBD. |
| MCP2562FD transceiver | Converts the controller's TX/RX signals to/from CAN-H and CAN-L. This experiment uses Classical CAN even though the transceiver also supports CAN FD. |
| CAN acknowledgement | Another active node signalled successful receipt of a valid CAN frame. The ACK is a bit within that transmission, not a separate reply frame. It does not increment our received-data-frame count or identify which module acknowledged. |
| OBD diagnostic response | A separate CAN data frame from a bike module containing the diagnostic answer. We have not captured one. |
| Adapter USB TX echo | A USB notification about our submitted transmission. We deliberately count it separately; it is not evidence of a bike data reply or, by itself, physical ACK. |

Thus **TX_SUCCESS together with RX=0 is possible and consistent**: successful
CAN delivery and no separate received data frame. An ACK does not establish that
the receiving module's diagnostic software accepted the address, service, or PID.
Espressif documents normal-mode ACK requirements and that controllers can ACK
frames discarded by their acceptance filter in its
[TWAI guide](https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32/api-reference/peripherals/twai.html#operating-modes).

## Evidence conventions

- **Capture:** saved raw frames or suite summary inspected locally.
- **Reported:** owner-supplied terminal/Serial Monitor text or a stated result.
  Where the transcript is partial, missing lines are not reconstructed.
- **Audit:** software/source inspection or simulated tests, not a fresh bike test.
- A silent trial means no frames were observed during that trial. It does not
  prove every possible request, protocol, operating condition, or bike variant
  would be silent. Zero reported errors alone does not prove all hardware is healthy.
- Test numbers below preserve the original plan; execution order was **3, 2, 1**.

## Chronological investigation log

### Early setup and bench work — by September 17

| Challenge / hypothesis | Test or action | Result and discovery | Evidence / status |
| --- | --- | --- | --- |
| Does a CAN diagnostic connection exist, and does it continuously broadcast? | Consulted AiM's R3 connection documentation; tried passive listening. | AiM documents OBDII/CAN via a four-pin ABS diagnostic connector. Our passive silence did not establish that requests would fail or that CAN was absent. | [AiM guide](https://dwls.aim-sportline.com/ecu/stock/yamaha/Yamaha_R3_2018_eng.pdf); applicability to the exact variant remains unverified. |
| Adapter sometimes appears in DFU instead of CAN mode. | Identified `0483:df11`, used the saved leave-DFU command, then verified `1d50:606f` / `canable2 gs_usb`. Retained an original firmware backup. | Existing CAN firmware can be restarted without flashing or erasing. The leave command sometimes returns exit 74 despite recovery; verify the resulting USB identity. DFU recurrence is still unresolved. | [Recovery instructions](../README.md#adapter-recovery), [backup](README.md#local-firmware-backup). |
| Could the USB reset/start sequence explain instability? | Host capture stops/starts CAN without resetting USB. A USB-only idle/passive/idle observation did not reproduce the DFU transition. | Avoiding USB reset is useful operationally, but did not establish the cause of intermittent DFU. | [Detailed USB observations](README.md#usb-identity-and-dfu). |
| Could timing settings be accepted over USB but unusable by firmware? | Compared advertised timing limits with reference candleLight code; replaced large segments with BRP 17, TSEG1 16, TSEG2 3, SJW 1 at 170 MHz. | New adapter timing is 500 kbit/s, 85% sample point, and later passed physical communication. Reference firmware could reject the old large segments, but the installed firmware revision was not identified; that historical cause remains a hypothesis. | [Timing/loopback record](evidence/loopback-usb-only-002.txt). |
| Is the adapter broken because internal loopback receives nothing? | Tried internal loopback through both direct USB code and the installed library, including timestamp-mode comparison. | Only USB echoes appeared. Loopback stayed unverified; this did not prove a failed external transceiver. We moved to a two-node physical bench test. | [First loopback](evidence/loopback-usb-only-001.txt), [second loopback](evidence/loopback-usb-only-002.txt). |
| Can the adapter/laptop receive a known physical frame? | ESP32/MCP2562FD sent known `0x123` frames on the bench at 500 kbit/s. | Laptop captured 10 exact frames in about 10 seconds. Physical ESP32 transmission and adapter reception worked. | [Raw capture](evidence/esp32-bench-001.jsonl), inspected. |
| Can the adapter physically transmit, and can ESP32 receive? | Laptop sent `0x321`, payload `10 20 30 40 50 60 70 80`; ESP32 listened on the bench. | Owner reported the exact frame on ESP32 Serial Monitor. Both physical directions worked. | [Reported reverse result](evidence/esp32-bench-reverse-001.txt). |
| Could the early voltage readings, passive bitrate trials, or short receive windows explain silence? | Owner reported both CAN wires around 2.5–3 V relative to diagnostic ground, without separate values. Early five-second passive trials at 500k, 250k, and 1 Mbit/s were silent; initial standard/extended PID 00 probes had roughly 104/105 ms windows. Later standard probes used two seconds, including after adding ground; a normal-mode receive observation lasted 20.6 seconds. | No received frames were observed. Adding ground and longer windows did not produce a reply. The voltage readings alone did not establish CAN traffic; these early trials do not override the later positive 500k ACK evidence. | Historical observations consolidated from the original diagnostic notes; no full raw capture for these trials remains. |


### Motorcycle session — September 17

| Challenge / hypothesis | Test or action | Result and discovery | Evidence / status |
| --- | --- | --- | --- |
| Could wiring, ground, or termination explain silence? | Owner measured 0 V and approximately 70 ohms between CAN-H and CAN-L unpowered; clarified that this already included the connection path we later proposed rechecking. Ground was connected. | Use that measurement as completed evidence. Keep adapter R120 OFF and remove the bench resistor for the field setup. 70 ohms is not an exact measurement of two ideal 120-ohm resistors; adding another 120 ohms would produce about 44 ohms. Do not repeat the same measurement as a new test. | Owner report; the measurement already covered the proposed connection-path recheck. |
| Is the bus broadcasting with ignition ON? | Multiple passive captures at 500 kbit/s; ignition explicitly confirmed for the later run. | Zero received frames. Exact ignition-on timing in the first assistant-run capture was uncertain, so it was not the sole basis for the result. | Owner terminal reports; the empty captures were removed during cleanup. |
| Does standard OBD polling make it answer? | Sent functional supported-PID request `0x7DF`, `02 01 00 00 00 00 00 00`, and recorded all RX IDs. | One USB echo, no received frames or reported error frames. At that stage USB echo did not settle whether the bike had ACKed. | Owner terminal output; the empty `bike-20260917-obd-001.jsonl` was removed during cleanup. |
| Does the engine need to run? | Owner tried passive listening and the laptop OBD probe with the engine running. | No useful reception reported. Engine running did not resolve the observed silence in these trials. | Owner reports; full transcripts were not supplied for both runs. |
| Are PID or addressing choices the issue? | Individual RPM (`7DF`/PID `0C`), physical supported-PID (`7E0`/PID `00`), and extended functional (`18DB33F1`/PID `00`) trials. | USB echoes only, zero RX and zero reported error frames. Those particular combinations did not produce an observed reply. | Owner-pasted terminal output; the three empty captures were removed during cleanup. |
| Is there another baud-rate setting? Could sample point matter? | Distinguished CAN bit timing from the separate 115200-baud USB serial console. Tried adapter sample point 80% instead of 85% at the same 500 kbit/s. | Passive and OBD trials remained silent. A newline accidentally split one output filename and caused a shell error after the capture; that did not invalidate the completed CAN observation. | Owner-pasted terminal output; the empty normal and incomplete-filename captures were removed during cleanup. |
| Would enabling adapter termination help? | Tried R120 ON with the supported-PID probe, engine stopped and idling; subsequently restored R120 OFF. | Both trials had USB echo only and no received frames. Adding termination produced no observed improvement. | Owner terminal output; both empty captures were removed during cleanup. |
| Could 250 kbit/s work? | Tried passive comparison; later the initial suite reached five 250-kbit/s cases before the owner stopped it. | No reception reported. Owner explicitly declined further 250k probing. September 18 bike ACKs subsequently gave positive evidence for 500k. | Owner report and first sweep summary below; do not automatically resume 250k. |
| Are repeated individual commands missing combinations? | Built a bounded suite informed by Particle's example: eight address/PID presets, 00/CC padding, 80/85% sample points, 500/250k. | All 32 cases at 500k and five at 250k completed without response; 27 planned cases were not run. Totals: 111 USB submissions, 111 echoes, zero RX/errors. | [64-case plan / interrupted result](sweeps/2026-09-17-initial.json), inspected. |
| Would broader address/PID diversity find an ECU? | Expanded to 82 new pairs at 500k, including standard physical `7E0–7E7`, extended physical destination candidates `10–17`, both functional IDs, PIDs `00/0C/0D/05/11`. Held padding 00 and sample point 85%. | All 82 completed: 246 submissions, 246 USB echoes, zero RX/errors. This did not prove Yamaha supports those candidate addresses or that each submission was ACKed. | [82-case result](sweeps/2026-09-17-expanded.json), inspected. Padding 55 exists as an option; no completed 55-padding field sweep is recorded. |
| Could relying on the laptop/adapter obscure the problem? | Planned three independent comparisons and prepared ESP32 firmware that starts listen-only and runs a bounded probe on `p`. | Established a way to obtain controller TX status and compare receivers, with a standalone MCU/transceiver path matching the product goal. | [Three-test plan](../firmware/esp32_obd_probe/README.md), [field firmware](../firmware/esp32_obd_probe/esp32_obd_probe.ino). |

### ESP32 field session — September 18

| Challenge / hypothesis | Test or action | Result and discovery | Evidence / status |
| --- | --- | --- | --- |
| How should the ESP32 connect without replacing the entire breadboard? | Retained proven GPIO21 TX/GPIO22 RX, MCP2562FD supplies and bypass capacitors. Added bike CAN-H to pin 7, CAN-L to pin 6, and diagnostic ground to common ground. Removed breadboard 120-ohm resistor. | ESP32 USB provides development power/Serial Monitor. Adapter is absent for the bike-only test, or joins CAN-H/CAN-L/GND in parallel for comparisons. Bike supply and adapter +5 V remain unused. This USB-powered ESP32 setup connects bike ground to laptop ground. | [Field wiring diagram](wiring/esp32-mcp2562fd-bike-wiring.svg), owner setup reports. |
| Does starting the sketch itself interfere with the test? | Field sketch boots in hardware listen-only, unlike the old bench receiver's normal mode. | Boot listener receives without transmitting data, ACK, or error frames. `p` explicitly starts the active test once per boot. Reset/re-upload rearms it. | Firmware audit; owner observed periodic listen-only counters. |
| Does the ESP32 always claim success? | Owner accidentally sent the initial single request with ignition OFF. | `TX_FAILED`, alerts `0x600`, TEC 8, one TX failure and bus error. The sketch did not claim ACK. This alone does not prove the particular error was missing ACK. | [Ignition-off transcript](evidence/bike-20260918-esp32-ignition-off-001.txt). |
| Can the bike acknowledge a frame with no adapter present? **Test 3** | Re-armed, ignition ON, ESP32/MCP2562FD as the only attached test node; sent `7DF`/PID `00`. Owner explicitly confirmed adapter CAN wires disconnected. | `TX_SUCCESS`, alerts `0x2`, TEC/REC and reported error/loss counts zero. This establishes acknowledgement by a bike CAN node at 500k, but no data reply or module identity. | [Ignition-on transcript](evidence/bike-20260918-esp32-ignition-on-001.txt). |
| Was the single supported-PID request too narrow? **Test 3 extended** | At the owner's request, `p` was expanded to 11 single-shot Mode 01 probes: five PIDs on `7DF`, then supported-PID/RPM pairs on `7E0`, `18DB33F1`, `18DA10F1`. | Owner supplied completion: all 11 acknowledged, no RX. Complete case blocks supplied for cases 9 and 11 show success and zero reported errors. The full per-case console transcript was not supplied. | [Partial suite transcript](evidence/bike-20260918-esp32-suite-001.txt). |
| Could engine running change the ESP32-only result? | Owner reported trying the test with the engine running before adding the adapter. | No success reported. No transcript was supplied, so do not invent per-case ACK/error counts for that particular run. | Owner report only; no per-case transcript for that run. |
| Could the ESP32 be missing replies? **Test 2** | Added SH-C31G as a listen-only observer. Recovered it from DFU and verified CAN identity. Ran a 60-second laptop capture while ESP32 ran its 11-case suite. | Exactly 11 frames, matching the requests byte-for-byte and in order; no additional frames or recorded error frames. Owner confirmed final count at 60 seconds. Adapter saw ESP32 transmission but did not reveal a hidden bike reply. | [Raw capture](evidence/bike-esp32-obd-001.jsonl). Capture details below; ESP32 console for this observer run was not supplied. |
| Is ESP32 reception working with this field firmware? **Test 1** | Reset ESP32 to listen-only, did not enter `p`; laptop sent one `7DF`/PID `00` request. | ESP32 printed that exact frame. Laptop reported a USB TX echo, zero RX/errors, then stopped. Those counts are consistent: the adapter does not count its own request as an incoming frame, while ESP32 receives it. Both equipment directions are now demonstrated in field wiring. | [Reverse-check transcript](evidence/bike-20260918-esp32-listens-001.txt). Host capture is empty because it records adapter RX, not ESP32 Serial Monitor. |
| Could a different market/ABS variant explain the mismatch with documentation? | Asked about market and ABS, then tried to locate the model sticker. | Bought used in Canada; original market remains unconfirmed. Owner explicitly saw the ABS lamp illuminate, supporting ABS equipment. The supplied photo showed component moulding markings, not the model sticker. Model-label search was dropped as optional; it is not a prerequisite for continuing. | Owner statements and image inspection. No unsupported model code was assigned. |
| Is different hardware the next requirement? | Compared the two-direction checks and bike-only ACK evidence. | No present evidence justifies replacement hardware. Exact protocol/variant support still needs investigation; these tests do not guarantee every component or condition is fault-free. | Synthesis of the three completed field tests. |
| Who may know the missing diagnostic detail? | Verified AiM's Canada support contact and drafted a message asking about North American variants, engine ECU access, addressing, and any required initialization/polling. | A concrete inquiry is prepared. No message was sent by the assistant; no support reply or successful external control experiment has been recorded. | [AiM support contact](https://community.aimshop.com/contact-us): support@aimsports.com. |
| Could the ACK message or receive output itself be misleading? | Audited current field sketch, installed SDK headers, host receive code, captured bytes, and simulated failure paths. | Current code only prints TX_SUCCESS when the driver's success alert is observed. The request submission result alone cannot trigger it. Details and limitations follow. | September 18 audit below. |

### Test 2 capture details

The adapter startup output explicitly showed LISTEN ONLY, 500000 bit/s, 85%
sampling, BRP 17, TSEG1 16, TSEG2 3, SJW 1. It began receiving before the ESP32
suite: first request at 7.869925 seconds, last at 32.978687 seconds, spaced about
2.511 seconds apart. The 11 frames match the firmware case table: five PIDs on
7DF, then supported-PID/RPM pairs on 7E0, 18DB33F1, and 18DA10F1. All are
non-error, non-remote, DLC-8 frames.

The owner pasted output through 35.3 seconds with zero error frames and later
confirmed the 60-second run finished at 11 frames. JSONL contains frames, not
capture duration. Instructions retained ignition ON, engine OFF, R120 OFF and no
breadboard terminator; these states were not separately reconfirmed in the final
completion message. DFU recovery before this run returned exit 74, then USB
inspection and `--list` confirmed the expected CAN identity without flashing.

## September 18 code audit

Audited [ESP32 suite v2](../firmware/esp32_obd_probe/esp32_obd_probe.ino),
[host capture](../scripts/listen_can.py), and installed Espressif headers from
Arduino-ESP32 3.3.11 (`esp32-libs/3.3.11`, ESP-IDF version macros 5.5.5).
The externally linked v5.4 guide describes the legacy `driver/twai.h` API used
here; the local installed headers were used to verify actual constants.

### Why the ACK report is supported

1. `runProbe()` installs `TWAI_MODE_NORMAL`. It never enables no-ACK/self-test
   mode. The message is zero-initialized; `self` remains zero, and `ss=1`
   requests single-shot transmission.
2. `twai_transmit()` returning ESP_OK prints only **Submitted once ... awaiting
   hardware result**. The SDK explicitly says this return value means queued or
   initiated, not successful transmission.
3. The code separately obtains alerts using `twai_read_alerts()`. It prints
   **TX_SUCCESS** only when `observed & TWAI_ALERT_TX_SUCCESS` is nonzero.
   The installed SDK defines this flag as **0x00000002**, matching the supplied
   `Alerts=0x2` logs. TX_IDLE is a different flag, 0x1.
4. `observed` starts at zero inside every case, and each case installs/starts
   a fresh driver after the preceding driver was stopped/uninstalled. No earlier
   case's local success flag is reused.
5. The full-suite success summary is printed only after every case passes the
   TX-success, no-stop-alert, no-RX, reported-counter, and cleanup checks.
6. With the adapter physically disconnected in Test 3, an external ACK must
   come from a node on the bike connection. The ignition-OFF failure is an
   additional real-world check against a message that always prints success.

**Finding:** the reviewed current firmware does not turn an ordinary successful
API submission into a false claim of CAN acknowledgement. We have strong evidence
of a bike-node ACK. This is not a claim of a diagnostic reply or of the engine
ECU specifically acknowledging.

### Receive path and request bytes

- Both ESP32 modes use `TWAI_FILTER_CONFIG_ACCEPT_ALL()` and an RX queue of 64.
  Every successful `twai_receive()` is printed, including standard, extended,
  and remote frames. There is no `0x7E8`-only or OBD-service receive filter.
- The active ESP32 controller can receive while transmitting; fast incoming
  frames can queue before the polling loop reads them. The first submission
  message printed to Serial does not deliberately disable reception.
- The host also prints/saves raw received frames before trying OBD interpretation.
  Its stricter OBD decoder cannot turn an unexpected reply ID into zero raw RX.
  USB TX echoes are excluded separately using the gs_usb echo identifier.
- Request bytes in the actual observer capture match the sketch's 11 cases,
  DLC 8 and standard/extended flags included. The base payload is
  `02 01 PID 00 00 00 00 00`: a two-byte ISO-TP single-frame payload containing
  service 01 and its PID, followed by padding.
- The functional `7DF` and candidate physical/extended requests follow standard
  OBD-over-CAN conventions. No basic request-framing mistake was found.
  This does not establish this bike's support for every tested request. See
  [ELM327 CAN addressing and message-format reference](https://www.elmelectronics.com/wp-content/uploads/2016/07/ELM327DS.pdf),
  printed pages 40–44. AiM's guide supports continuing with OBDII/CAN as the
  working hypothesis; a proprietary Yamaha protocol has not been established.

### Limits and small audit findings

- ESP32 listens for up to two seconds per probe, then stops CAN for the 500 ms
  inter-case gap and after the suite. It does not continuously receive through
  those gaps. The independent 60-second adapter capture covered the entire
  request sequence and the following interval, with no additional frames.
- The code does not drain queued frames after the receive deadline before
  uninstalling. A frame arriving at the end of the window could be omitted from
  the ESP32 output. No such extra frame appears in the adapter capture.
- Unexpected non-timeout failures from `twai_read_alerts()` are not separately
  reported. The code also does not print/check `rx_overrun_count` or enable the
  separate RX FIFO overrun alert. These are observability limits to address if
  instrumenting a future experiment; they are not evidence that a reply was lost
  here, and do not generate the TX_SUCCESS bit.
- The current `.ino` is suite v2. The earlier single-request source was replaced;
  its reported logs remain, but no claim is made to have audited a preserved
  copy of that historical source or read the running board's flash back.
- Simulated test fixtures had several inaccurate numeric failure-alert/mode
  values. Corrected those fixtures to match the installed SDK and added explicit
  checks that queued-only, TX_IDLE-only, and failed attempts never print success;
  a prior successful case cannot make the next unconfirmed case print success.
  Added an unexpected extended-RX case. The real firmware includes Espressif's
  headers, not these fixtures; its recorded hardware flags are unaffected.
- The field firmware and host capture behavior were not changed during this
  audit. No new bike transmission or firmware upload was performed.

### Validation performed

- `uv run python -m unittest discover -s tests -v`: **36 test methods passed**.
  The ESP32 method runs **21 simulated scenarios** against the actual sketch,
  covering bounded submissions, exact payloads, standard/extended RX, false
  success prevention, error stops, and rearming behavior. Simulations verify
  software behavior, not physical ACK generation.
- Recompiled for `esp32:esp32:esp32`: **280140 bytes flash, 22124 bytes RAM**.
- Rechecked the observer JSONL: **11 exact expected requests**, no other or error
  frames. Recomputed both sweep summaries: first 37 completed/27 unrun, second
  82 completed, with the totals in the chronology above.
- Audited sketch SHA-256:
  `e397419c03163becaba768803cf1102f2e0d05d3fe5c7d6e1b4e1c92e9e03f73`.

## Remaining hypotheses and useful next evidence

| Open question | Current evidence | What would distinguish it |
| --- | --- | --- |
| Which bike module ACKs, and does the engine ECU accept these diagnostics on this connector? | Bike-node ACK established; module identity unknown. Connector matches the documented CAN connection, but ACK alone cannot identify a module. | Verified wiring/service information for the relevant variant, or an actual diagnostic reply identifying its source. |
| Are we matching the working OBD request sequence and conditions? | Valid standard Mode 01 single frames tried; no reply. No Yamaha-specific initialization requirement has been demonstrated. | AiM clarification or a published/available trace from a working same-generation R3 setup. Any new sequence must have a specific documented basis. |
| Does the documented R3 support cover this original-market variant? | 2019 R3, ABS lamp observed, bought used in Canada. Original market/code unknown; optional model-label search abandoned. | Compatibility confirmation from AiM/Yamaha or existing ownership/model information if readily available. This is not a reason to block all progress. |
| Could an intermittent electrical, firmware, or capture issue still exist? | Both equipment directions and bike ACK passed; neither receiver found bike replies. Adapter DFU recurrence remains real. | New inconsistent TX/RX/error evidence or a trace showing a reply one receiver misses. Current results do not justify replacing hardware. |

Next work can happen away from the motorcycle. The prepared AiM inquiry asks
about compatibility and standard request behavior. Keep the measured setup and
500k baseline; do not automatically repeat termination/sample-point/PID sweeps,
restart 250k trials, require a model label, or recommend a scanner purchase as a
prerequisite. A future bike session should test a specific new hypothesis.

For each future entry, record: **challenge/hypothesis → setup and exact change →
command/request → raw evidence → result → what it establishes → what remains open**.
