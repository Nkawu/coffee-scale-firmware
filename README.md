# DIY Smart Coffee and Espresso Scale

This is a modified version of the amazing project by **Valentin Bersier**, original repo at https://github.com/beeb/coffee-scale-app. This repo only contains the firmware for the **ESP32 microcontroller**, go to the original repo for the rest of the software.

## Modification details
For this version of the scale, the 3D printed housing was completely redesigned to fit on a Breville Dual Boiler espresso machine. The 3D printable parts are available from [Printables - Bluetooth Espresso Scale ESP32 Feather based](https://www.printables.com/model/213101-bluetooth-espresso-scale-esp32-feather-based)

An ESP32-based **Feather** microcontroller board is used in place of the **ESP32 Thing** of the original. This board is available from [EzSBC.com](https://www.ezsbc.com/product/esp32-feather/) and vastly reduces the original Adafruit Feather's high deepsleep current draw of 160mA (IIRC) down to 10uA.

The power switch is removed from the housing to free up space in the scale body, and now uses the ESP32 deepsleep mode instead to preserve battery life. An additional button is added to the front panel, with both buttons activating tactile switches mounted inside the body. Holding the left button down > 1sec puts the ESP32 into deepsleep mode. The right button wakes the ESP32 from deepsleep, and while powered on tares/resets the scale. Both buttons use internal pull-up/down resistors in the ESP32, so no extra components are required.

The `firmware` folder contains the `.py` files that need to be uploaded into the root of the ESP32 running the [MicroPython](https://micropython.org/) interpreter.

:heavy_exclamation_mark: Be sure to enter your WiFi SSID & password in the `boot.py` file.

The firmware code was historically tested on [`esp32-idf4-20200930-unstable-v1.13-77-g0fd0eb00a.bin`](https://micropython.org/download/esp32/). Compatibility with newer versions has not been verified. The interpreter can be flashed with [esptool](https://github.com/espressif/esptool) according to the instructions on the MicroPython site; replacing it is separate from uploading Python source files.

To upload the source files to the microcontroller, either use [WebREPL](https://docs.micropython.org/en/latest/esp8266/tutorial/repl.html) or [ampy](https://github.com/scientifichackers/ampy).

## Reliability upgrade baseline

The [pre-upgrade baseline](docs/upgrade-baseline.md), recorded on 2026-12-01,
captures the source checkpoint, hardware pin assignments, calibration settings,
BLE compatibility contract, known defects, and pending device verification.
It documents the historical source configuration. The subsequent source upload,
installed interpreter and initial live checks are recorded in
[device validation](docs/device-validation.md); final physical/browser acceptance
checks are still pending.

## Host tests

Run the host regression suite from the repository root:

```sh
python3 -m unittest discover -s tests -v
```

No scale or third-party Python packages are required. See
[tests/README.md](tests/README.md) for coverage, hardware substitutes, and limits.
Host tests cover baseline behavior and completed reliability fixes. Device
compatibility still requires on-scale verification; further failure-path tests
should accompany future fixes. The [step 8 validation report](docs/validation-report.md)
records the final host checks and the device checks still pending before release.

Hardware setup now runs through `initialize_hardware()`, called explicitly by
`main()` when the application starts. Importing `main.py` defines settings and
functions without starting hardware. Host tests provide a MicroPython substitute
and hardware substitutes for startup checks. Display, BLE, battery ADC, and
load-cell faults are handled as described below.

## Load-cell and button reliability

- Tare and sleep callbacks set request flags. The main loop handles them between
  complete HX711 clock frames, with sleep taking priority. Buttons are registered
  before load-cell initialization so sleep can cancel sensor waits.
- Both the main application and calibration script explicitly use timer IDs 0 and
  1. Debounce uses one-shot timers and restores the button IRQ after timer-start
  or scheduler errors. Each `DebouncedSwitch` requires an explicit timer ID.
- HX711 readiness waits use wrap-safe one-second timeouts for normal and
  initialization/gain-settling reads. Field testing caught readiness timeouts
  under the original 250 ms normal limit immediately before BLE disconnects.
  Successful normal reads taking over 250 ms now log their wait time, allowing
  delayed conversions to be investigated without declaring an early failure.
  These are per-read limits;
  multi-sample tare takes multiple conversions. Sleep requests can cancel waits
  and interrupt a multi-sample tare between frames.
- The startup margin allows for the 400 ms settling time listed at 10 samples
  per second in the [AVIA HX711 datasheet](https://cdn.sparkfun.com/assets/b/f/5/a/e/hx711F_EN.pdf).
  The input uses an internal pull-up so a disconnected DOUT wire is biased toward
  not-ready instead of appearing to deliver zero readings. Timing and electrical
  behavior still need verification on the scale.
- A sensor failure displays `SENSOR ERROR` and invalidates the BLE reading.
  Recovery is attempted after a two-second backoff; pressing tare can request an
  earlier attempt. Failure messages are printed on the serial console.
- The first successful startup tare still averages 15 readings. Its offset is
  retained in RAM and restored after a transient fault, so automatic recovery
  does not silently tare a cup or extraction already on the platform. An explicit
  button tare still averages three readings. The current calibration factor is
  `1957.728`; see the [100 g calibration record](docs/calibration-2026-12-02.md).

Deploy the updated main program, HX711/debounce/BLE drivers, and new
`lib/scale_protocol.py` together after backing up the device. The source set was
uploaded and hash-verified on 2026-12-02 after a fresh filesystem backup. A short
live check passed on the scale. The operator confirmed visible OLED readings and
matching live values in the hosted app, loaded tare, and positive/negative
readings near ±693 g with a stable short Bluefy retest, sleep/wake and post-wake
reconnection. The requested calibration also passed its final 100 g OLED/app
reference check. Accuracy at other reference masses, recording and longer-run
checks remain open. See
[device validation](docs/device-validation.md), including the observed legacy
interpreter soft-restart limitation.

## Display, battery, and shutdown

- The main loop owns hardware operations; there is no display thread. Normal
  display frames are scheduled at intervals of at least 100 ms, subject to sensor
  and I2C latency. Startup/recovery also renders the existing logo.
- An unavailable OLED or I2C bus does not prevent weighing. Failed display
  updates are logged and reinitialization is attempted after a five-second
  backoff. Weight rounding and the OLED address `0x3C` are preserved. Normal
  readings retain the large font; values too wide for it use complete small text
  so leading digits and the minus sign are not clipped.
- Battery sampling runs on the first available loop and then every 30 seconds.
  It retains the existing 10 ms settling delay, ten ADC samples, and conversion
  formula. Sensing is disabled in cleanup even when a read fails or sleep is
  requested. A failed read preserves the last good percentage; an unmeasured
  battery does not produce a false low-battery warning.
- Shutdown stops further updates and disables button callbacks. Battery sensing,
  OLED power-off, HX711 power-down, and GPIO cleanup are attempted independently,
  so an OLED error cannot skip the other operations or prevent deep sleep.
  Partial display initialization and missing HX711 objects have fallback
  power-down paths. Failures are reported on the serial console.
- Right-button wake must be configured successfully before deep sleep. A wake
  configuration error propagates instead of entering indefinite sleep without a
  configured wake source. Physical sleep current and wake reliability still need
  verification on the scale.

## BLE reliability and range

Following steps 1–8, the BLE protocol was upgraded to the upstream browser's
**32-bit format**: service `0x181D`, characteristic `0x2A9D`, and four-byte signed,
big-endian weight values in hundredths of a gram. The device name remains
`mpy-coffee`; battery format and 0.05 g weight rounding are unchanged. The current
[upstream browser source](https://github.com/beeb/coffee-scale-app/blob/main/src/lib/bt.svelte.ts)
selects its 32-bit decoder using the service UUID, irrespective of firmware
language. Hosted-app agreement at the 100 g reference, positive/negative readings
near ±693 g, sleep/wake and post-wake reconnection are confirmed. Recording and
longer-use acceptance checks remain pending.
Older clients that support only the original 16-bit service are incompatible.

The former ±327.65 g restriction is removed. The encoded range is now
-21474836.48 through +21474836.47 g, with rounded endpoints of ±21474836.45 g.
This is numeric capacity, not a verified load-cell capacity or measurement
accuracy; stay within the installed load cell's rating. Unsupported
weights show `OUT OF RANGE`; sensor faults show `SENSOR ERROR`. Both stop
advertising and disconnect clients rather than sending a wrapped or fabricated
weight. Valid readings restore advertising; reconnect the browser as needed.
Disconnect races and individual notification failures do not stop local weighing.
BLE stack failures are retried after five seconds without changing tare.
Advertising begins only after a valid weight is available.

The upstream recording logic does not automatically stop an active recording on
disconnect. Stop/discard an affected recording and start a new one after recovery.
See [BLE compatibility notes](docs/ble-compatibility.md) for source references,
unknown-battery behavior, native-stack limits, deployment requirements, and
remaining device/browser checks.

## Deliberate calibration

Importing `calibrate.py` no longer starts hardware or measurement. To deliberately
calibrate on the ESP32 with an operator and a known reference weight, stop the
running application and invoke the tool from its MicroPython REPL:

```python
import calibrate
calibrate.main()
```

The default reference is **100 g**. Follow the serial prompts to remove weight,
place the reference, remove it for tare, and replace it for verification. The tool
retains ten batches of 100 raw samples for each empty/loaded measurement; at
10 samples per second, sampling takes about 100 seconds per measurement phase.

Adjustment buttons become active only after a finite, nonzero factor and final
tare exist. Left decrements and right increments the factor by one; queued
adjustments are applied between preview reads, which update every three seconds.
Invalid measurements or a zero response abort calibration. Negative factors are
allowed for reversed load-cell polarity. Ctrl-C and failure paths disable both
button handlers.

The result is printed and kept only in the calibration tool's RAM. It does not
modify `main.py`, NVS, or any stored calibration. Record the reference weight and
observed readings before deliberately changing the production factor; that factor
was explicitly updated from **`1963.525`** to **`1957.728`** using the operator's
100 g reference on 2026-12-02. This separate source/upload operation is recorded
in the [calibration report](docs/calibration-2026-12-02.md); running the helper
alone still does not persist a factor.

## Advertising helpers

The advertising decoder now accepts 16-, 32-, and 128-bit UUID lists, including
multiple UUIDs per field and complete/incomplete lists. It ignores truncated or
partial UUID fields. UUID buffers preserve the advertised bytes and support the
legacy MicroPython runtime. The BLE driver now advertises the 32-bit service
described above; UUID width is separate from weight payload width.

## Modified Espresso Workflow

- Power on the scale by pressing the right button. It should take a few seconds to start up and enable the display.
- Place a measuring cup on the scale and tare with the right button.
- Place the desired amount of coffee beans into the measuring cup.
- Grind the beans in your grinder.
- Place the empty portafiler on the scale and tare. If you grind directly into the portafilter, do this before grinding the beans.
- Place the portafilter filled with ground coffee back on the portafilter, adjust the required coffee dose, e.g. 18g
- Connect to the [Scale Web App](http://beeb.li/coffee) on your phone or tablet as prompted. If it's an Apple device, you may need to use [Bluefy – Web BLE Browser](https://apps.apple.com/us/app/bluefy-web-ble-browser/id1492822055).
- Enter the parameters for your shot in the app:
  - My espresso machine has automatic pre-infusion, so I just set `Pre-infusion time` to 0 and `Total time` to my required shot time.
  - The "Read" button next to the "Coffee Weight" input can be clicked to read the current scale value into it.
- Place a cup on the scale and tare with the right button
- Press the "Start recording" button (only available when the scale reads ~0g). The app now waits for an increase in weight.
- Start the shot extraction on your espresso machine.
- As soon as the weight exceeds 0.5g, the timer starts counting from the pre-infusion time (default 5s).
- The extraction can be followed in real time and should match the grey reference curve.
- Stop the shot extraction when the required extracted coffee weight is shown on the scale.
- Lift the cup from the scale to stop the recording.

## License

Distributed under the MIT License
