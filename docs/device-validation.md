# Scale deployment and initial device checks

Recorded on **2026-12-02** for step 9. The source update is installed. Initial
100 g reference checks and agreement with the hosted browser are recorded below;
loaded tare, positive/negative range, short connected stability, sleep/wake and
post-wake reconnection have now passed. Requested calibration and the final
100 g OLED/app check also passed. Accuracy at other reference masses, recording,
longer-use and additional power checks remain open. This is not a claim that all
extended validation has passed.

## Device and backup

- USB identifies the board as **EzSBC ESP32 Feather**, on
  `/dev/cu.usbserial-015E0000`. The device's unique identity is recorded privately.
- The installed interpreter reports **MicroPython v1.13 on 2020-09-02**, ESP32.
  Its required finite-number checks, signed 32-bit packing, and one-shot timer API
  passed preflight on the actual board.
- Before replacing any files, all **11 existing files (35,648 bytes)** were
  copied from the device. Each copy matched an independently computed device
  SHA-256 and passed local disk readback verification.
- The private backup and manifests are under
  `.device-backups/2026-12-02-step9-before/`. The directory is Git-ignored and
  access-restricted. It includes boot configuration; do not publish its contents.
- At initial deployment, the installed calibration factor matched the source:
  **1963.525**. The subsequent requested calibration is recorded separately below.

## Deployment

The following seven source files were staged on the device, hash-verified and
compiled with its installed MicroPython before promotion. Their final hashes
were checked after installation and again during startup verification:

```text
lib/scale_protocol.py
lib/hx711.py
lib/debounce.py
lib/ble_advertising.py
lib/ble_scales.py
calibrate.py
main.py
```

`main.py` was installed last. Boot configuration, unchanged drivers/graphics,
the MicroPython interpreter, partitions and NVS were preserved. The calibration
tool was compiled but never run during the initial deployment. No full-flash
erase or interpreter replacement was performed.

## Live checks

A bounded **35.1-second** run used the real main-loop functions and attached
hardware. The operator was asked to leave the platform empty.

| Observation | Result |
| --- | --- |
| Fresh HX711 samples | 318 |
| Iterations with invalid sensor state | 0 |
| Filtered weight during the check | Approximately -0.014 to +0.006 g; rounded BLE value 0.00 g |
| OLED updates returning successfully | 318; display ready |
| Successful battery samples | 2, including the 30-second refresh; reported 66% |
| Battery sensing after sampling | Switched off |
| BLE service / characteristic | `0x181D` / `0x2A9D` |
| Local GATT weight value | 4 bytes; `00 00 00 00` decoded as 0.00 g |
| Local GATT battery value | 1 byte |
| Advertising state | Active according to the driver |
| Free MicroPython heap after collection | 69,440 bytes |

These are device/API observations. They do not establish calibration accuracy,
visible display correctness, on-air notification delivery, or hosted browser
compatibility. Battery percentage accuracy and sleep current remain unmeasured.

## Operator reference check

On 2026-12-02 the operator reported **99.80 g on the OLED for a 100 g weight**:
an indicated error of **-0.20 g (-0.2%)**. This confirms a visible OLED reading.
Following a request for empty-platform tare and three settled placements, the
operator reported **99.70, 99.75 and 99.70 g** on the OLED. These average
**99.7167 g**, with a **0.05 g** spread and an indicated mean error of
**-0.2833 g (-0.2833%)** relative to the stated 100 g reference. A separate
explicit zero reading and the reference weight's tolerance were not reported.

Assuming the reference is accurate and zero was established, the candidate
factor is `1963.525 * (99.71666667 / 100) = 1957.96167917`, approximately
**1957.96**. This is an estimate from rounded display readings, not a completed
raw-sample calibration or validation across the load range. **At that checkpoint,
calibration was unchanged at 1963.525**. The later user-requested raw calibration
and final adjustment are recorded in [the calibration report](calibration-2026-12-02.md).
The operator subsequently confirmed that the hosted app connects and its live
readings are always identical to the OLED. This verifies hosted-client
connectivity and agreement with the installed protocol at the tested weights.
That 100 g comparison alone did not verify physical loads beyond the old
327.65 g boundary, reconnect/recording behavior or correct the calibration error.

## Extended-range and link-stability check

The operator next reported **692.60 g on both the OLED and hosted app**, confirming
positive readings beyond the old 327.65 g limit. The operator also reported that
the browser **keeps disconnecting**. The operator clarified that the OLED keeps
showing weight after the app disconnects, and later confirmed that removing the
load still returns the OLED to near zero. Weighing therefore continues after
the link drops; the last frame is not simply frozen. Link stability initially
failed acceptance; the correction and successful short retest are recorded below.
The client is Bluefy on iPhone/iPad; the operator confirmed
disconnects while it stays foregrounded with the screen awake. Exact software
versions and whether the issue also occurs unloaded remain under investigation.
Following the timeout correction, the operator reported **+693.00 g** on both
displays with the app connected, confirmed that a brief right-button tare with
the load present produced **0.00 g** on both, and then confirmed approximately
**-693.00 g** on both after removing the load, with the app still connected.
Loaded tare and positive/negative range beyond the former ±327.65 g limit have
therefore passed the operator check. The heavy load was not stated to be a
calibrated reference mass; these readings do not establish its absolute accuracy.

Firmware review confirms that invalid sensor data triggers an intentional client
disconnect, and fatal local GATT/advertising errors can restart BLE. The passive
capture below subsequently identified the sensor-timeout path in this report. No
calibration change has been made in response to the disconnects.

### Readiness-timeout follow-up

A passive **136.15-second** console capture ran the unmodified application while
the operator reproduced a Bluefy disconnect. It logged three
`HX711 data-ready timeout` errors at approximately **32.60, 84.76 and 108.72 s**.
Each was followed immediately by advertising stopping or connection termination,
then advertising resuming roughly two seconds later. No local BLE API error,
display error or traceback was logged. This establishes an observed firmware
disconnect path, while the electrical/native cause of the delayed readiness is
not established. The OLED can resume weighing after recovery even though the
browser has lost its connection.

The follow-up raises the normal readiness bound from 250 to **1000 ms**,
matching the existing startup bound, and logs successful waits above 250 ms.
It keeps finite/range validation and the persistent-fault disconnect policy.
The three new focused regressions failed before the change; all **163 host
tests** pass afterward.

Before this follow-up upload, all **12 installed files (58,718 bytes)** were
backed up and verified against device SHA-256 under
`.device-backups/2026-12-02-before-read-timeout-fix/`. Only `lib/hx711.py` and
`main.py` were changed, with `main.py` installed last and both final hashes
verified. The driver compiled before promotion. A full main-program precheck
exhausted heap while the old application was loaded, so main's compilation was
verified by its subsequent normal hardware startup instead. Boot settings,
the interpreter, partitions, NVS and calibration were preserved.

A repeated passive capture lasted **196.06 seconds**, including startup. It
measured two successful readiness waits of **315 ms and 312 ms**, both longer
than the old bound. Neither produced a sensor failure or BLE advertising stop.
The capture logged **zero sensor errors, BLE API errors, display errors,
tracebacks or native disconnect messages**, and no `MemoryError`. The normal
application was left running. This confirms that the relaxed bound accepts real
delayed conversions that the original bound would reject. The operator then
confirmed that **Bluefy remained connected for the full three-minute test** with
the screen awake. The short connected retest passed; long-term reliability and
the remaining physical acceptance checks are not established by this result.

### Sleep/wake operator check

With the platform empty, the operator confirmed that holding the left button
for about one second turned the OLED off, and a brief right-button press woke
the display and returned it near **0.00 g**. The functional sleep/wake check
passed. The operator then confirmed that **Bluefy reconnected after wake and
again matched the OLED**. Actual sleep current and a separate power-cycle
sequence were not measured.

### Requested calibration

The operator then requested calibration using the 100 g reference. A separate
raw empty/loaded measurement, zero check and reference verification produced an
initial factor of 1958.676 and a final fine-adjusted factor of **1957.728**.
The new factor is installed. The operator confirmed **100.0 g on both the OLED
and Bluefy app with the 100 g reference** after startup and settling, completing
the requested calibration and this reference-point check.
See [the calibration report](calibration-2026-12-02.md) for measurements, fresh
backup, upload verification and limits of the reference check.

Readiness waits remain bounded: a genuinely unavailable sensor still invalidates
the weight and disconnects after one second. A delayed read can temporarily
postpone display/notification updates while waiting, without changing tare or
publishing a fabricated value. The precise reason for the readiness delays is
not established by these measurements.

Temporary RAM tracing attempts were inconclusive on this legacy runtime and
did not change device files. The successful capture above used only existing
console output while the normal weighing program ran.

## Startup and interpreter limitation

One software restart logged `HX711 data-ready timeout`. A subsequent inspection
of the normal application found valid sensor/display/battery state and a
four-byte BLE value. Additional Ctrl-D testing stalled after the native BLE
message `GAP procedure initiated: stop advertising.` The precise native cause
was not established; this is consistent with the previously documented risk
that legacy native BLE shutdown can block.

Controlled hardware resets were used for final verification instead of further
soft-restart attempts. The checked hardware startup reached healthy sensor,
OLED, battery, advertising and four-byte GATT state. Final startup was monitored
for 16 seconds without sensor, display, BLE, traceback or memory-error messages,
and the updated application was left running.

The successful initial live run does not remove the soft-restart limitation.
The later normal-read timeout correction is described separately above and
does not fix native BLE shutdown. The interpreter was not upgraded; such a
change would require separate compatibility testing.

## Remaining acceptance checks

1. The post-calibration 100 g OLED/app reference check passed. The installed
   factor is **1957.728**; zero/raw measurements and final confirmation are
   recorded in the calibration report. Reference tolerance and accuracy at
   other known masses have not been established.
2. Positive/negative readings near ±693 g, loaded right-button tare to zero,
   matching app/OLED values and a connected removal check have passed. The
   readiness-timeout correction passed its short connected retest. Longer
   normal-use behavior and recording remain pending. Do not use the numeric
   protocol endpoints as physical test loads.
3. Hosted-app connection, matching live readings and post-wake reconnection have
   passed the operator check. Recording behavior remains pending. Stop/discard
   an affected recording after a disconnect. The exact deployed browser revision
   has not been identified.
4. The sleep-button hold, right-button wake to unloaded zero and post-wake
   Bluefy reconnection have passed. Practical power cycles, sleep-current
   measurement and a longer normal-use/recording session remain pending.

The [host validation report](validation-report.md) and
[BLE compatibility notes](ble-compatibility.md) provide the source-level checks,
wire format and remaining limitations.

## SH1107 OLED follow-up, 2026-12-02

The operator replaced the former 0.91-inch SSD1306 128 x 32 display with a
GME64128-11 and confirmed landscape mounting and a USB connection. The
[manufacturer's module specification](https://goldenmorninglcd.com/oled-display-module/0.96-inch-64x128-sh1107-gme64128-11/)
identifies SH1107, native 64 x 128, four-pin I2C. The selected logical framebuffer
is 128 x 64 (1024 bytes), address 0x3C, with the existing GPIO23/GPIO22 wiring.
The former 32-pixel-high graphics are centered vertically. An optional 180-degree
scan setting accommodates the opposite physical mounting direction.

Host validation: all 176 tests passed, 25 Python files parsed without executing
entry points, and `git diff --check` passed. Driver tests cover initialization,
full/changed/cleared framebuffer transfers, first/last addressing, retry after
transfer failure and rotation validation. Startup tests retain the old SSD1306
profile. Calibration factor 1957.728 and the four-byte BLE protocol are unchanged.

After the operator confirmed an empty platform, a fresh private filesystem backup
was created in `.device-backups/2026-12-02-before-sh1107-upgrade/`: all 12 files
(59,038 bytes) matched device SHA-256 and local readback. The identified scale
was unchanged (UID `44179358ea98`, `/dev/cu.usbserial-015E0000`, MicroPython 1.13).
`lib/sh1107.py` and then `main.py` were staged and installed with matching hashes.
Boot configuration, interpreter, partitions and NVS were preserved. The driver
was compiled before promotion; the larger main module was compiled during cold
startup rather than alongside the old application in its limited heap.

An EN hardware reset avoided the existing native soft-restart limitation. A
40-second startup capture contained no traceback, memory, sensor, display or BLE
error messages. The live application reported a ready SH1107 128 x 64 display,
1024-byte framebuffer, healthy sensor/battery state, BLE advertising and a
four-byte weight value. Unloaded filtered weight was about -0.0042 g, rounding
to 0.00 g. The installed calibration factor remained 1957.728. Installed source
hashes and the unchanged boot configuration were checked again after startup.
A final EN reset and second 40-second capture also contained none of those error
messages; the normal application was left running. Private backup/deployment
manifests and captures remain ignored.

After deployment, the operator confirmed that the replacement OLED displays
correctly. The installed orientation and visible layout are accepted without
changing the default rotation. Matching 100 g OLED/app readings, OLED power-off
during sleep, right-button wake and browser reconnection remain to be checked
with the replacement display. Earlier SSD1306 results above remain historical
and do not establish those checks for the replacement display.

## Battery estimator source follow-up, 2026-12-02

The operator identified the cell as Samsung ICR18650-26J M and reported around
2600 mAh during recharge. Source now includes `lib/battery.py` and uses the
manufacturer's approximate ADC correction, optional measured voltage anchors,
trimmed acquisition, interpolation and smoothing as described in the README.
All 189 host tests pass and 27 Python files parse; device voltage/SOC accuracy
has not been checked. The provisional percentage curve has not been measured
for this cell in this scale. Recharge capacity is not a discharge characterization.

At this source checkpoint the battery changes had not been uploaded or
committed; the scale was running the accepted OLED update with its prior
battery conversion. The subsequent deployment is recorded below. The
additional operator-supplied forum note
(`https://forum.ezsbc.com/viewtopic.php?p=11180&hilit=feather#p11180`) initially
returned HTTP 406. The operator subsequently supplied its text and graph, which
were reviewed. The report's four boards read 3.87, 3.66, 3.61 and 3.58 V against
a common 3.72 V meter reading. The graph shows intermittent downward outliers
and an apparent offset between ADC and INA219 trends. This supports the new
outlier filtering and optional per-board calibration; it does not validate the
generic polynomial or calibrate this scale. The firmware's explicit 11 dB
attenuation must be retained when collecting measured anchors. A meter reading
for the installed board is still needed; a second voltage point would allow
both gain and offset to be corrected. No further source algorithm change was
required by the supplied forum text.

Before battery deployment, create a fresh backup and upload `lib/battery.py`
before `main.py`. Compare the estimate with actual cell voltage on battery
power and while charging. Preserve the existing load-cell calibration and boot
configuration. The battery percentage, BLE status and stability additions were
subsequently approved and implemented as recorded below; the deployed OLED
layout was unchanged until the subsequent USB update.

## Approved status rows and coffee-bean logo, 2026-12-02

The operator approved the display preview and requested USB deployment. They
initially marked the scale **not ready yet**, so no serial access was attempted
then. They subsequently confirmed readiness and approved the new startup logo,
authorizing the combined upload with an empty platform.

Source now includes `lib/oled_status.py`, an updated BLE driver's read-only
usable-connection property and main-loop integration. The status rows preserve
large weight graphics and add BLE link state, an approximate battery gauge and
percentage, raw-reading stability, and filtered cell voltage. A subsequent
request replaced the startup logo with a stylized bean and `COFFEE SCALE`, held
for at least two seconds without delaying sleep handling or blocking weighing,
battery updates or BLE. Native preview images are under `docs/images/`.

All 204 host tests passed. Physical layout/readings, minimum visible logo time,
BLE connection/disconnection status, battery voltage and sleep/wake/reconnect
remain to be verified after deployment. The generic voltage/charge estimate is
not meter-calibrated. Required source uploads are `lib/battery.py`,
`lib/oled_status.py`, `lib/ble_scales.py` and `main.py` last, following a fresh
verified backup. Retain boot settings, interpreter, partitions, NVS and the
measured load-cell factor 1957.728.

### USB deployment and bolder lettering

A fresh verified backup in
`.device-backups/2026-12-02-before-logo-status-upgrade/` contains all 12 device
files (60,030 bytes). The same UID `44179358ea98` and USB port were verified.
The battery, status-rendering and BLE modules were staged, hash-verified and
compiled on the device. `main.py` was uploaded last, hash-verified and compiled
during cold startup to avoid holding both applications in the legacy heap.
Every unrelated device file, including boot configuration, was verified unchanged.

The application reported healthy sensor/display/battery state, BLE advertising,
four-byte weight values and an unloaded filtered reading of about 0.0096 g.
The battery estimate was 90% at approximately 4.064 V; this is not a multimeter
comparison or a validated charge measurement. Calibration remained 1957.728,
and battery sensing was switched off after measurement. Two 40-second startup
captures contained no traceback, memory, sensor, display or BLE error messages.
An initial diagnostic expected a private `const()` name in globals; MicroPython
optimized it out. The probe was corrected and the 2000 ms setting was verified
in the hash-matched main source. Its recovery startup was also clean; this was
a diagnostic correction, not a firmware startup fault.

During verification, the operator requested bolder `COFFEE SCALE` lettering.
The logo now uses thicker strokes while keeping the bean silhouette and timing
unchanged. Its bounds/centering regression brings the suite to 205 passing
tests, and the native preview was regenerated. A second verified backup in
`.device-backups/2026-12-02-before-bold-logo-upgrade/` contains all 14 files
(71,900 bytes). Only `lib/oled_status.py` needed replacement for this follow-up;
it was compiled, installed and hash-verified. The interpreter, partitions, NVS,
boot configuration and all other device source files were preserved.

The bolder version passed both 40-second startup captures without traceback,
memory, sensor, display or BLE error messages. Its live status again showed a
healthy 128 x 64 SH1107 display, sensor and battery state, initialized stability
tracking and completed logo hold. A BLE client was connected and the weight
characteristic still contained four bytes. The empty filtered reading was about
-0.0073 g, rounding to 0.00 g; the battery estimate was 91% with filtered voltage
about 4.067 V. All 13 non-boot firmware files match the workspace by SHA-256;
29 Python files parse and `git diff --check` passes. The application was left
running. The operator subsequently confirmed that the bolder startup logo and
updated display look correct. Known-weight/app agreement, the physical logo
duration and sleep/wake/reconnect confirmation remain pending for this version.
The voltage estimate remains uncalibrated against a meter.

## HX711 deep-sleep clock hold, 2026-12-02

The operator requested a software fix for retaining HX711 power-down during
ESP32 deep sleep. Source now drives GPIO13 HIGH, enables its RTC pad hold via
the legacy `Pin.PULL_HOLD` API and waits 1 ms. This is applied even without a
working HX711 object. HX711 construction and `power_up()` explicitly clear the
hold before driving the clock LOW. EXT0 wake on GPIO15 and the load-cell factor
1957.728 are unchanged.

The implementation was checked against official MicroPython v1.13
`machine_pin.c` and ESP-IDF v4.0.1 `gpio.c`: pull omission preserves the hold,
explicit `None` releases it, and GPIO13's generic hold calls route to RTC hold.
All 211 tests pass; five new regressions failed before the source fix, and a
sixth tests cleanup after a hold API error. The test substitute models held pad
levels separately from requested output values and does not establish native
electrical behavior or a measured battery saving.

The operator confirmed that the scale was USB-connected and empty for upload.
A fresh verified backup in
`.device-backups/2026-12-02-before-hx711-hold-fix/` contains all 14 device files
(72,136 bytes), with device hashes and local readback checked. The same board
identity and interpreter were verified. `lib/hx711.py` was staged, hash-verified,
compiled on the device and installed; `main.py` was uploaded last, hash-verified
and compiled during cold startup. Boot configuration, interpreter, partitions,
NVS and unrelated source files were preserved.

The first 40-second startup capture was clean. A native ESP32 probe exercised
the new `power_down_load_cell()` path, observed GPIO13 HIGH, requested LOW while
held and still observed HIGH. `power_up()` released the hold and produced LOW;
gain selection and ADC readings resumed. A second hold followed by HX711
reconstruction also released the clock and resumed readings. Measured net
readings after the two release paths were about -0.053 g and -0.023 g. The probe
preserved calibration 1957.728 and the existing zero offset and made no device
file changes. These are awake native hold/release checks, not a measured deep
sleep waveform or current test.

Live application status was healthy for sensor, SH1107 display, battery and
four-byte BLE data, with advertising active. The empty filtered reading was
about -0.0082 g. The final 40-second cold-start capture was also clean, and the
normal application was left running. All 13 non-boot firmware files match the
workspace by SHA-256; 29 Python files parse and `git diff --check` passes.
The operator subsequently confirmed that left-button sleep, right-button wake
and Bluefy reconnection all work as expected. This confirms the functional
sleep/wake/reconnect sequence; a separate known-weight accuracy check has not
been repeated for this version. The operator has no current-measurement setup;
sleep current remains unmeasured.
