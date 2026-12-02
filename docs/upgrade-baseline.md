# Firmware baseline before the reliability upgrade

Recorded on **2026-12-01** for step 1 of the planned reliability upgrade.
This is a historical source checkpoint, not evidence that the firmware on the
physical scale matches it or that the known defects have been fixed.

## Source checkpoint

| Item | Baseline |
| --- | --- |
| Repository | `Nkawu/coffee-scale-firmware` |
| Branch at capture | `main` |
| Commit | `613a938aafdc4654b765ee9279028f49e2ecce95` |
| Commit subject | Update scale calibration and ignore local device files |
| Firmware working tree | Matches that commit; no staged or unstaged firmware changes |
| Python files | 11 files under `firmware/` |

The existing Git commit preserves the source before any reliability fixes. This
step changes documentation only; it does not create another firmware image,
modify calibration, reset the scale, or access the device. The previously created
`AGENTS.md` was present as an untracked file when this baseline was captured.

To inspect the historical implementation without replacing working files:

```sh
git show 613a938:firmware/main.py
git show 613a938:firmware/lib/hx711.py
git show 613a938:firmware/lib/ble_scales.py
```

Do not dump credential-bearing files or device images as part of a comparison.

## Runtime assumptions

- This repository contains modified **MicroPython** firmware derived from
  [beeb/coffee-scale-app](https://github.com/beeb/coffee-scale-app), not upstream's
  current Rust implementation. The browser application is outside this repo.
- The README's historical tested interpreter image is
  `esp32-idf4-20200930-unstable-v1.13-77-g0fd0eb00a.bin`. This is a compatibility
  reference, not a verified reading from the installed scale.
- The installed interpreter version, board revision, serial port, and device
  filesystem have **not been inspected** for this upgrade. Do not assume that a
  newer MicroPython release is compatible without testing its APIs on the board.
- Device-specific modules include `machine`, `micropython`, `esp32`, `bluetooth`,
  `network`, `framebuf`, and `_thread`. Host CPython syntax checks cannot establish
  that these device APIs work.
- `firmware/requirements.in` and `requirements.txt` describe legacy host tooling,
  including ampy, esptool, and lint/format tools. They are not device dependencies
  and are not being upgraded in this step.
- There is no automated test suite or CI configuration at this checkpoint. The
  host test foundation is the next upgrade step.

## Hardware configuration to preserve

The following values come from `firmware/main.py`; wiring and hardware identity
still need confirmation on the physical scale.

| Function | Source configuration |
| --- | --- |
| Board family | EzSBC ESP32 Feather-based scale, as described in README |
| Load-cell ADC | HX711, DOUT GPIO14, SCK GPIO13, gain 64 |
| Display | SSD1306, 128 x 32, default I2C address `0x3C` |
| Display I2C | SDA GPIO23, SCL GPIO22; software I2C via `I2C(-1, ...)` |
| Right / tare / wake button | GPIO15, input with pull-down, active high |
| Left / sleep button | GPIO27, input with pull-down, active high |
| Battery sense enable | GPIO2 |
| Battery ADC | GPIO35, `ADC.ATTN_11DB` |

`sh1107.py` is present but is not the selected display driver. Do not substitute
another project's display, pinout, or battery-divider assumptions.

## Measurement and power behavior

| Setting | Source baseline |
| --- | --- |
| Calibration factor | `1963.525` |
| Debug flag | `_DEBUG = False`; driver prints are not all controlled by it |
| Startup tare | 15 readings, using `HX711.tare()`'s default |
| Button tare | 3 readings; resets `kf.last_estimate` to `0.0` |
| Foreground weight read | One HX711 sample per loop |
| Filter | `KalmanFilter(0.03, q=0.1)` |
| Display and BLE rounding | Nearest `0.05` g using the existing rounding expression |
| Sleep button delay | 1000 ms; tare button debounce defaults to 50 ms |
| Wake source | GPIO15 high, configured through `esp32.wake_on_ext0` |

Calibration is installation-specific and has **not been validated with a known
weight for this upgrade**. Preserve the factor until a deliberate calibration
test records the reference weight, observed readings, and any resulting change.

At present the battery is sampled only at startup: enable GPIO2, wait 10 ms,
sum 10 ADC readings, disable GPIO2, and pass
`int(battery_sum * 0.10375685943436)` to `adc_to_percent()`. Preserve the existing
conversion function until measurements justify changing it; periodic refresh is
a planned fix, not current behavior.

The OLED refreshes continuously in a separate thread. The sleep callback requests
OLED power-off and HX711 power-down before configuring wake and entering deep
sleep. These paths currently lack coordinated ownership and fault handling.

## BLE compatibility contract

Keep these client-visible settings during the reliability fixes unless a separate,
coordinated browser-client protocol change is approved:

| Item | Source baseline |
| --- | --- |
| Advertising name | `mpy-coffee` |
| Appearance | 3200, generic weight scale |
| Advertising interval | 500000 microseconds |
| Weight service / characteristic | `0x1815` / `0x2A59`, read and notify |
| Weight encoding | `struct.pack("!h", int(weight * 100))` |
| Weight units / byte order | Hundredths of a gram; signed 16-bit, big-endian |
| Battery service / characteristic | `0x180F` / `0x2A19`, read only |
| Battery encoding | `struct.pack("!B", int(battery))`, unsigned one-byte percentage |
| Weight notification scheduling | When elapsed time is greater than 100 ms; actual rate depends on loop progress |

Reference weight payloads within the current representable range:

| Input weight | Encoded integer | Bytes, hexadecimal |
| --- | --- | --- |
| 0 g | 0 | `00 00` |
| 1 g | 100 | `00 64` |
| 18 g | 1800 | `07 08` |
| -1 g | -100 | `FF 9C` |

The encoding can represent only **-327.68 to +327.67 g**. The baseline has no
out-of-range guard. Range handling must be added without silently changing units,
byte order, or width; a wider range needs a matching client change. Client behavior
on invalid or missing readings also needs checking during BLE verification.

## Known defects, not behavior to preserve

The review identified the following work. None is fixed by this baseline step.

| Finding | Planned upgrade step |
| --- | --- |
| Default timer ID 4 is unsupported by documented ESP32 v1.13; buttons also share an ID | 4: buttons and HX711 |
| HX711 data-ready wait is unbounded | 4: buttons and HX711 |
| Scheduled tare can interrupt a partially completed HX711 read | 4: buttons and HX711 |
| OLED errors can abort startup/sleep; display thread shares hardware with shutdown | 3 and 5: startup, hardware ownership |
| Battery percentage is sampled only once | 5: scheduled hardware operations |
| Weight format has no range guard; notification errors can escape the main loop | 6: BLE |
| Calibration callbacks become active before `scale_factor` exists | 7: calibration and helpers |
| Advertising decoder uses `<d` instead of `<I` for a 32-bit UUID | 7: calibration and helpers |

See the [MicroPython v1.13 ESP32 timer documentation](https://docs.micropython.org/en/v1.13/esp32/quickref.html#timers)
for the supported timer IDs 0 through 3. Confirm the installed interpreter during
device verification; do not treat a host timer substitute as hardware evidence.

## Validation and device evidence

Completed for this baseline:

- Verified that all tracked files under `firmware/` match the checkpoint commit.
- Parsed all 11 Python files with host `ast.parse`, without importing or executing
  device entry points. This checks syntax, not MicroPython or electrical behavior.
- Recorded source settings and compatibility constraints without changing runtime
  files, dependencies, local connection settings, or device images.

Pending until the scale is available for authorized device work:

- Identify the board/port, read the installed MicroPython version, and compare
  deployed Python files with the source checkpoint.
- Create and verify a fresh backup before deployment. The ignored local
  `fw-backup-4M.bin` has **not** been verified as a current backup of this scale;
  a local interpreter image also does not establish what is installed.
- Verify unloaded zero, repeated tare, known weights, removal/negative readings,
  display/BLE agreement, BLE reconnects, battery refresh, and sleep/wake behavior
  after the relevant fixes. Calibration accuracy and power consumption remain
  unmeasured.

Keep device backups private and outside version control. No flash erase,
interpreter upgrade, firmware upload, commit, or push is part of step 1.
