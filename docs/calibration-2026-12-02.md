# Calibration with the 100 g reference

Performed on **2026-12-02**, at the operator's request, on the same USB-connected
EzSBC ESP32 Feather scale used for the reliability checks. The operator supplied
a **100 g reference weight** and confirmed an empty platform and centered weight
placement at each requested stage. The reference's grade/tolerance was not
provided; no claim of certified accuracy is made.

## Procedure and measurements

A fresh backup of all **12 installed files (59,024 bytes)** was copied and
verified against device SHA-256 before calibration. The private backup, phase
logs and measurement manifest are under
`.device-backups/2026-12-02-before-calibration/`; do not publish their contents.

The normal application was stopped and its button callbacks disabled. Bluefy was
disconnected for the calibration. The existing `calibrate.collect_mean()` and
`calculate_scale_factor()` helpers ran on the ESP32 with the real HX711 at
**gain 64**, using the original **ten batches of 100 raw readings** for each of
the empty and loaded phases. Five-second settling periods preceded samples.
Operator-paced prompts allowed weight changes between phases without restarting
the sampling session. No adjustment-button callbacks were enabled.

| Measurement | Result |
| --- | --- |
| Previous installed factor | 1963.525 counts/g |
| Empty mean, 1,000 raw readings | 449972.6 counts |
| 100 g loaded mean, 1,000 raw readings | 645840.2 counts |
| Initial factor: `(loaded - empty) / 100` | 1958.676 counts/g |
| Zero after removal and 15-reading tare | -0.007658234 g |
| Reference verification, three 15-reading averages | 99.95008, 99.95100, 99.95378 g |
| Verification mean | 99.95162 g |
| Final fine adjustment: `1958.676 * 99.95162 / 100` | 1957.7283925512 counts/g |
| Factor selected for storage, rounded to three decimals | **1957.728 counts/g** |

The empty batch range was equivalent to about **0.016 g**, and the loaded batch
range about **0.073 g**. This sampling variation/creep is why a verification
measurement followed the initial calculation. The final adjustment uses the
same proportional relationship as preview adjustment of the scale factor; it
does not alter the tare offset. It is calculated from the in-memory verification
measurements. The final normal-firmware/display check subsequently passed below.

## Persistence and verification status

The source and installed factor in `firmware/main.py` are now **1957.728**.
Only `main.py` was uploaded after rechecking the verified backup and device
identity. The staged and installed file hashes matched. Full compilation of the
main program was checked by normal hardware startup to avoid the known live-heap
precompile limit. A 40-second startup capture contained no traceback, memory,
sensor, BLE or display errors, and the normal application was left running.
All **163 host tests** pass, and all **24 Python files** parsed successfully.
After restart and settling with the 100 g reference, the operator reported
**100.0 g on both the OLED and Bluefy app**. The requested calibration and
reference-point display/app verification are complete.

Only the main-program factor changes for this calibration; the 32-bit BLE
protocol, gain, pinout, one-second readiness bound, rounding and driver behavior
are retained. Boot configuration, interpreter, partitions and NVS are unchanged.

The calibration helper itself does not write source, files or NVS. Persisting the
factor is a separate, authorized source upload after the operator removes the
reference weight. Production startup still tares an empty platform and retains
its zero in RAM; the raw offset above is not written to NVS.

Verification against this reference at the display's 0.05 g resolution does not
establish accuracy across the full load range. Other known reference masses,
temperature changes and longer-use behavior have not been checked by this run.
