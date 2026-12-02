# Host test foundation

From the repository root, run:

```sh
python3 -m unittest discover -s tests -v
```

The suite uses only the Python standard library and was validated with CPython
3.9.6. It does not require installing the legacy firmware tool requirements,
connecting the scale, or uploading files. Nothing under `tests/` belongs on the
device.

## Baseline coverage

| Area | Current checks |
| --- | --- |
| HX711 | Signed 24-bit readings, gain pulses, averaging/tare, scale conversion, negative readings, power pin sequence, readiness timeouts, slow initialization, cancellation, tick wraparound, failed-tare offset preservation |
| Buttons | Debounce, deferred callbacks, short-press rejection, overlapping presses, explicit valid timer allocation, one-shot mode, IRQ restoration after timer/scheduler errors |
| BLE | Upstream 32-bit service/characteristic and advertised UUIDs, notification/disconnect races, duplicate and asynchronous disconnects, per-client failures, deferred advertising, invalid-weight disconnects, stack recovery/backoff, shutdown and late events |
| Protocol | Four-byte signed big-endian vectors, exact 32-bit boundaries, rounded endpoints, positive/negative weights beyond 327.65 g, values just outside range, nonfinite/invalid numbers, overflow protection, unchanged battery bytes |
| Measurement | Recorded pin assignments and calibration setting, filter response to added/removed weight |
| Battery | Vendor ADC/divider vectors, optional measured calibration and custom curves, monotonic bounded interpolation, trimmed spikes, smoothing/jitter suppression, immediate low-voltage response, invalid-measurement state preservation, periodic refresh and wraparound, ADC recovery, sensing-off cleanup and cancellation, unknown-battery warning suppression, publication errors |
| Advertising | Flags/name/appearance, 16/32/128-bit UUID buffers, multiple UUIDs per complete/incomplete field, truncated/partial fields, padding termination |
| Calibration | Inert imports, reference/factor validation, raw averaging, ignored early callbacks, deferred adjustments, request retention, zero-factor prevention, partial setup and Ctrl-C/error cleanup |
| Startup | Inert imports, initialization settings, headless startup after OLED/I2C faults, battery ADC startup failure, BLE/button constructor failures, real HX711 missing-ADC behavior, early button registration, cancellable initialization |
| Actions and recovery | Callback-only flags, sleep priority, noninterleaved clock frames, new requests retained during tare, pending-sleep cancellation, error display, backoff/wraparound, recovery without retaring a load |
| Display and shutdown | One-frame rendering, complete small-text fallback for large values/signs, normal large digits, refresh limits and wraparound, display retry backoff, independent cleanup after peripheral errors, partial OLED initialization, missing devices, mandatory wake setup, no IO after shutdown, late-tare publication prevention |
| SH1107 OLED | Landscape initialization, complete 1024-byte framebuffer transfer, first/last byte addressing, unchanged-frame suppression, clearing pixels, failed-transfer retry, 180-degree scan directions, invalid geometry/rotation, centered layout, legacy SSD1306 profile |
| OLED status/logo | No clipped status pixels across battery/link/stability states, gauge fill, raw-weight stability window/drift/gaps/reset/wraparound, usable BLE link state, stale battery suppression, bean/text fit on both screen heights, minimum two-second logo hold without blocking weight/battery/BLE or sleep |

The suite contains baseline checks plus regressions for completed reliability
steps. The [upgrade baseline](../docs/upgrade-baseline.md) is historical: timer
allocation, HX711 waits, hardware ownership, display recovery, periodic battery
refresh, shutdown cleanup, BLE failure/range handling, calibration initialization,
and advertising decoding have since been fixed and tested on the host.
The subsequent authorized protocol upgrade replaces the original two-byte weight
contract with the upstream app's four-byte branch (`0x181D` / `0x2A9D`). The suite
has 160 tests at the protocol checkpoint. New contract and display regressions were run against the
16-bit implementation first and failed before the runtime changes were made.
Integration tests exercise the main-loop measurement-to-BLE path with ±500 g
and ±2000 g and verify that those readings do not disconnect or retare the scale.
The byte-vector tests match the browser's signed big-endian 32-bit decoder;
they do not execute the actual hosted browser app.

The subsequent HX711 field follow-up brings the suite to **163 tests**. New
regressions reproduce a 400 ms readiness delay with the real driver and verify
that a valid reading preserves BLE and tare, while a persistent not-ready input
still invalidates weight and disconnects after the bounded one-second wait. The
three focused checks failed against the original 250 ms behavior before the fix.

The SH1107 landscape update brings the suite to **176 tests**. Transport tests
use the real driver with recording I2C and a buffer-only `framebuf` substitute;
they check commands and bytes without emulating pixel drawing. Layout tests
check application drawing coordinates. These checks do not establish the panel's
physical orientation, visible edges, brightness or electrical behavior.

The battery-estimation follow-up brings the suite to **189 tests**, replacing
three legacy conversion checks with estimator and acquisition regressions. Tests
reproduced disconnected sensing being published as empty and outlier distortion
before the sampling integration changed. Meter calibration and cell-specific
usable-charge accuracy remain unverified on hardware; passing ADC polynomial
vectors does not establish a calibrated voltage or SOC measurement.

The approved status layout and coffee-bean logo bring the suite to **204 tests**.
The pixel recorder checks actual status/logo rendering bounds. Integration checks
exercise live-state selection and the nonblocking logo hold; physical display,
performance and browser checks remain required after deployment.

The requested bolder startup lettering adds a regression for stronger strokes,
centering and bounds, bringing the suite to **205 passing tests**. The native
startup preview was regenerated from the implemented graphics.

The HX711 sleep-hold fix brings the suite to **211 tests**. The pin substitute
now distinguishes an omitted pull argument from explicit `None` and retains a
held pad's level despite output-register writes. Five regressions failed before
the fix: wake initialization/power-up failed to release an existing hold, and
normal/missing/failed-driver shutdown did not hold the clock HIGH. A further
check verifies reported hold failure does not skip other cleanup or wake setup.
The pin model checks software ordering; it does not measure electrical levels,
native pad retention or sleep current.

## Isolation and limits

`support.py` loads selected library modules and inert `main.py` with fresh GPIO,
timer, scheduler, and BLE substitutes for each test. Temporary modules are restored at cleanup. Serial
ports, networking, and device images are never opened. A wait-iteration guard
stops legacy idle loops, and a separate 30-second virtual-time budget bounds tests
using simulated sleeps. Neither guard is a firmware timeout or a real-time delay.

`boot.py` is not imported or run. Tests import inert `main.py` and `calibrate.py`
with a MicroPython substitute. Guarded-import tests reject hardware dependencies
during those imports. There is no AST extraction of application functions.
Calibration workflow tests replace the HX711 constructor, raw readings, and
countdowns; a simulated interrupt ends preview. They do not calibrate any device
or validate the scale's physical accuracy.

Only explicit calls to `initialize_hardware()` load drivers and initialize device
state. Startup tests use component mocks or real HX711/debounce drivers over fake
pins, timers, and time. The real clock-frame loop is exercised with injected
callbacks to detect interleaved ADC transactions. Bounded main-loop tests exit
through requested sleep to check fault responsiveness and action priority. Display
rendering now returns after one frame; production code does not create a thread.
Sleep and wake APIs are replaced so tests never sleep or reset a real device.
Successful tests still do not establish physical startup or electrical timing.

The substitutes model observable calls and data, not an ESP32 or a browser. Timer deadlines
advance only when requested; scheduled callbacks run only when tests dispatch
them. BLE tests model both immediate and deferred disconnect completion, but not
native stack blocking. Clock pulse counts do not establish electrical timing.
The BLE driver encodes its name as bytes for both runtimes; raw advertising-helper
tests pass bytes directly. CPython numeric and packing behavior
also cannot prove MicroPython precision or out-of-range behavior.

The UUID substitute accepts documented 16-bit integer values or 2/4/16-byte
buffers, matching the legacy constructor used by the decoder. A permissive
32-bit-integer substitute would mask the runtime incompatibility. Reference:
[MicroPython v1.13 UUID implementation](https://github.com/micropython/micropython/blob/v1.13/extmod/modbluetooth.c#L87).
Field bounds/padding follow the
[Bluetooth advertising data structure](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/host/generic-access-profile.html).

Add a failing regression for each defect before fixing it. Keep completed tests
passing; do not mask an unfixed defect by making substitutes more permissive.
Hardware verification must still check the installed MicroPython version,
readings against a known weight, BLE/browser behavior, and actual sleep/wake.
See [BLE compatibility notes](../docs/ble-compatibility.md) for browser recording
and unknown-battery limitations that host firmware tests cannot resolve.
