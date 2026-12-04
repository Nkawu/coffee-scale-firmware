# DIY Smart Coffee and Espresso Scale

> [!IMPORTANT]
> This MicroPython repository has been retired. The current firmware and setup guides are available in [Nkawu/coffee-scale-firmware-cpp](https://github.com/Nkawu/coffee-scale-firmware-cpp) and its [Wiki](https://github.com/Nkawu/coffee-scale-firmware-cpp/wiki).

This is a modified version of the amazing project by **Valentin Bersier**, original repo at https://github.com/beeb/coffee-scale-app. This repo only contains the firmware for the **ESP32 microcontroller**, go to the original repo for the rest of the software.

## Documentation
Refer to the [Wiki](https://github.com/Nkawu/coffee-scale-firmware/wiki) for detailed instructions on how to install this firmware on your scale

## Modification details
For this version of the scale, the 3D printed housing was completely redesigned to fit on a Breville Dual Boiler espresso machine. The 3D printable parts are available from [Printables - Bluetooth Espresso Scale ESP32 Feather based](https://www.printables.com/model/213101-bluetooth-espresso-scale-esp32-feather-based)

An ESP32-based **Feather** microcontroller board is used in place of the **ESP32 Thing** of the original. This board is available from [EzSBC.com](https://www.ezsbc.com/product/esp32-feather/) and vastly reduces the original Adafruit Feather's high deepsleep current draw of 160mA (IIRC) down to 10uA.

The power switch is removed from the housing to free up space in the scale body, and now uses the ESP32 deepsleep mode instead to preserve battery life. An additional button is added to the front panel, with both buttons activating tactile switches mounted inside the body. Holding the left button down > 1sec puts the ESP32 into deepsleep mode. The right button wakes the ESP32 from deepsleep, and while powered on tares/resets the scale. Both buttons use internal pull-up/down resistors in the ESP32, so no extra components are required.

The `firmware` folder contains the `.py` files that need to be uploaded into the root of the ESP32 running the [MicroPython](https://micropython.org/) interpreter.

## Runtime compatibility

The firmware code was historically tested on [`esp32-idf4-20200930-unstable-v1.13-77-g0fd0eb00a.bin`](https://micropython.org/download/esp32/).
The installed scale runs MicroPython 1.13; compatibility with newer interpreter
versions has not been verified. Replacing the interpreter is separate from
uploading Python source files. See the Wiki linked above for installation steps.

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

The installed replacement is a **GME64128-11**, which the
[manufacturer identifies as SH1107, native 64 × 128, four-pin I2C](https://goldenmorninglcd.com/oled-display-module/0.96-inch-64x128-sh1107-gme64128-11/).
It is mounted sideways for a **128 × 64 landscape** display. The firmware now
selects `lib/sh1107.py`; screen size alone does not identify the controller.
The existing weight graphics and logo are centered vertically in the taller
screen. Calibration and the BLE protocol are unchanged.

Display settings are near the top of `firmware/main.py`: `_DISPLAY_DRIVER =
'sh1107'`, width `128`, height `64`, address `0x3C`, rotation `0`. Set
`_DISPLAY_ROTATION` to `180` if the installed panel is upside down. Wiring remains
SDA GPIO23, SCL GPIO22, GND and 3.3 V; follow the replacement board's printed pin
labels rather than assuming the connector order matches the old display.
To return to the former SSD1306 screen, select `'ssd1306'` and height `32`; retain
`lib/ssd1306.py`. Back up device files before uploading the selected driver and
`main.py` (last). See the OLED follow-up in
[device validation](docs/device-validation.md) for deployment and visual checks.

- The main loop owns hardware operations; there is no display thread. Normal
  display frames are scheduled at intervals of at least 100 ms, subject to sensor
  and I2C latency. Startup/recovery renders a stylized coffee bean and
  `COFFEE SCALE` for at least two seconds. The hold is timed in the main loop;
  weighing, battery updates, BLE and sleep handling continue without a blocking
  two-second delay.
- An unavailable OLED or I2C bus does not prevent weighing. Failed display
  updates are logged and reinitialization is attempted after a five-second
  backoff. Weight rounding and the OLED address `0x3C` are preserved. Normal
  readings retain the large font; values too wide for it use complete small text
  so leading digits and the minus sign are not clipped.
- Battery sampling runs on the first available loop and then every 30 seconds.
  After a 10 ms settling delay it discards the first conversion, takes 16 samples
  spaced 1 ms apart, and averages after discarding the two highest and two lowest.
  Sensing is disabled in cleanup even when a read fails or sleep is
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

The HX711 sleep-hold follow-up additionally latches GPIO13 HIGH with
`Pin.PULL_HOLD`, then waits 1 ms before continuing to deep sleep. This exceeds
the HX711's required 60 microseconds of HIGH for power-down. GPIO13 is
RTC-capable: the installed ESP-IDF generation routes its GPIO hold through the
RTC pad hold function. HX711 initialization and `power_up()` explicitly use
`pull=None` to release the hold before clocking data. Omitting the pull argument
would leave the old hold unchanged on MicroPython 1.13. The hold also applies
when the driver is missing or its power-down operation fails; a hold API error
is logged and does not skip the remaining sleep cleanup.

This follow-up passed 211 host tests and was uploaded on 2026-12-02 after a
fresh verified backup. A native ESP32 probe confirmed that the held clock stays
HIGH despite a LOW write and that `power_up()` and driver reconstruction release
it and resume readings without changing calibration or tare. EXT0 wake on GPIO15
and the existing button wiring are preserved. For future updates, deploy
`lib/hx711.py` before `main.py`. The operator confirmed left-button sleep,
right-button wake and Bluefy reconnection all work as expected with this fix.
Known-weight accuracy has not been rechecked for this version.
Sleep-current reduction and the clock waveform during actual deep sleep have
not been measured. See [device validation](docs/device-validation.md). References:
[MicroPython 1.13 pin implementation](https://github.com/micropython/micropython/blob/v1.13/ports/esp32/machine_pin.c),
[ESP-IDF 4.0.1 GPIO hold routing](https://github.com/espressif/esp-idf/blob/v4.0.1/components/driver/gpio.c),
[RTC GPIO hold](https://docs.espressif.com/projects/esp-idf/en/v4.0.4/api-reference/peripherals/gpio.html#_CPPv416rtc_gpio_hold_en10gpio_num_t),
[HX711 power-down requirements](https://cdn.sparkfun.com/datasheets/Sensors/ForceFlex/hx711_english.pdf).

### OLED status layout

The approved 128 x 64 layout is now implemented in source:

![OLED status example](docs/images/oled-status-example.png)

- Top row: `BLE OK` for a usable connected client, `BLE...` while waiting for
  a client with valid weight available, and `BLE --` when unavailable. A five-bar
  battery gauge and approximate whole-number percentage fill the right side.
- Centre: the existing large weight digits. Sensor/range errors and complete
  small-text fallback for large values retain their existing behavior.
- Bottom row: `STABLE` after at least one second of raw readings within a
  0.10 g band, otherwise `MOVING`; unavailable readings show `--`. Gaps longer
  than 500 ms, tare, sensor recovery/failure and invalid weights reset stability.
  This is an indication of short-term steadiness, not calibrated accuracy.
  Filtered cell voltage appears on the right.
- Battery values appear as unknown before a valid measurement and after
  120 seconds without a successful refresh. The last good estimate remains in
  RAM; the existing BLE battery byte format and retention policy are unchanged.
- The former 128 x 32 profile keeps its compact weighing layout and low-battery
  icon. It does not attempt to draw the new status rows.

The startup screen replaces the old geometric logo:

![Coffee bean startup logo](docs/images/oled-startup.png)

These images are native 128 x 64 renders from the implemented graphics; runtime
values are illustrative. Status/logo changes and the battery estimator were
uploaded and hash-verified on 2026-12-02 after fresh filesystem backups. The
operator subsequently requested bolder `COFFEE SCALE` lettering; that version
is also installed. Calibration factor 1957.728, boot settings and the installed
interpreter are preserved. See [device validation](docs/device-validation.md)
for startup checks and remaining visual/browser/meter checks.

### Battery estimate and calibration

The installed cell is a **Samsung ICR18650-26J**; the operator reports about
2600 mAh during a recharge cycle. Samsung's
[cell specification](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/196/ICR18650_2D00_26J_2D00_Samsung.pdf)
gives a 4.2 V charging voltage and 2550 mAh minimum discharge capacity at 520 mA
to 2.75 V. A charger-side capacity reading does not establish remaining usable
capacity in the scale.

The battery follow-up uses `lib/battery.py` to separate ADC-to-cell-voltage
conversion from voltage-to-estimated-percentage interpolation. The fallback
polynomial comes from Daniel deBeer's public-domain
[EzSBC battery example](https://github.com/EzSBC/ESP32_Feather/blob/main/ESP32_Feather_Vbat_Test.ino),
including the board's 2:1 divider. GPIO2 enables sensing, GPIO35 measures it, and
GPIO2 is switched off afterward, as described in the
[EzSBC power-sensing notes](https://news.ezsbc.com/esp32-in-feather-format/).
The fallback is an approximate correction, not calibration of this individual
ESP32. It targets the installed MicroPython 1.13 `ADC.read()` API.

The operator supplied the text and graph from the
[EzSBC forum battery-measurement report](https://forum.ezsbc.com/viewtopic.php?p=11180&hilit=feather#p11180).
At a meter reading of 3.72 V, its four boards reported 3.87, 3.66, 3.61 and
3.58 V using an approximate linear conversion. The long-term comparison showed
similar discharge trends with an offset and occasional large downward spikes.
This supports per-board calibration and robust sampling; it does not establish
the offset or error curve of this scale's ESP32. Neither the forum formula nor
the vendor polynomial is a substitute for that calibration.

The report's labels for the formula need care: the ESP32's nominal 1.1 V is its
ADC reference, while attenuation is configured in dB. Its 3.3 multiplier is part
of an assumed ADC conversion scale, not a measured or nominal battery voltage.
This firmware explicitly uses `ADC.ATTN_11DB` with the MicroPython 1.13 default
12-bit readings. Match the ADC configuration when taking calibration samples;
do not copy Arduino default assumptions. See
[MicroPython's ESP32 ADC reference](https://docs.micropython.org/en/v1.13/esp32/quickref.html#adc-analog-to-digital-conversion)
and [Espressif's ADC calibration notes](https://docs.espressif.com/projects/esp-idf/en/v4.2/esp32/api-reference/peripherals/adc.html#adc-calibration).

`_BATTERY_CALIBRATION` accepts two or more increasing `(raw ADC, measured cell
millivolts)` pairs; use simultaneous ADC and multimeter measurements at multiple
normal cell voltages. These replace the generic polynomial. Interpolation uses
the nearest end segment outside the measured anchors. `_BATTERY_CURVE_MV`
separately accepts increasing `(cell millivolts, percentage)` pairs spanning
0 to 100 percent. Until characterized on this scale, it retains the former
provisional voltage/percentage anchors. A 3.3 V indication of 0% reserves charge
for reliable scale operation; it is not the Samsung cell's 2.75 V discharge
limit and does not implement battery protection or automatic shutdown.

One simultaneous meter/ADC pair checks error at that particular voltage. Two
well-separated measured pairs can correct both slope and offset; additional
pairs help with nonlinearity. Take readings close together in time under stable
conditions. Prefer calibration on battery power, and check charging separately.
Keep measurements within normal use: the indicated reserve is not a reason to
discharge the cell to its datasheet limit. Do not copy an offset measured on
another ESP32, or assume a generic correction is more accurate on this board
before comparing it with the meter.

Updates smooth voltage with a 0.25 exponential factor and suppress one-point
percentage jitter. A reading at or below 3.5 V bypasses smoothing to avoid
delaying the low-battery indication. Invalid sample windows or implausible cell
voltage (outside 2.5–4.5 V) retain the previous estimate. Stored voltage and
percentage change together only after validation. Values are held in RAM;
no extra flash writes occur. The BLE battery format remains one unsigned byte.

Percentage is approximate while the scale is loaded and particularly while
charging. Do not infer USB power, charging completion, runtime or remaining mAh
from voltage alone. Current, temperature, aging and recent load affect the
voltage/SOC relationship; see
[Analog Devices' fuel-gauging explanation](https://ez.analog.com/power/battery-management-system/a/documents/do6946/max17048-datasheet-shows-a-particular-voltage-level-on-battery-pack-can-have-various-state-of-charge-level).
A measured discharge profile or dedicated fuel gauge would be needed for a
better capacity estimate. The battery follow-up passed host tests and has been
uploaded. For future deployments, upload `lib/battery.py`, `lib/oled_status.py` and the updated
`lib/ble_scales.py` before `main.py` after a fresh
verified backup, and compare voltage with a meter on battery power and during
charging before claiming improved hardware accuracy.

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
