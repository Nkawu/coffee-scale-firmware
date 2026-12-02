# Reliability and 32-bit protocol validation

Step 8 completed on **2026-12-02** with 154 tests, originally retaining the 16-bit
protocol. A subsequent user-requested 32-bit upgrade was validated on the same
date using CPython **3.9.6**. A later HX711 field follow-up on the same date
expanded the suite to 163 passing tests; the current results include that fix.
This report covers the upgrade developed from baseline commit
`613a938aafdc4654b765ee9279028f49e2ecce95`. It is not a device acceptance report.

## Result

The host checks pass. Review of the changed runtime code, test substitutes,
compatibility requirements, and failure paths found no additional runtime change
needed after the requested 32-bit upgrade. During steps 1–8 and the source-level
protocol upgrade, no device was accessed or updated. Subsequent step 9 work has
now completed a verified backup, source upload and initial live device checks;
see [device validation](device-validation.md). Immediate physical/browser checks
and the requested 100 g calibration passed; recording, longer-use and additional
power checks remain open.

## Checks completed

| Check | Result |
| --- | --- |
| `python3 -m unittest discover -s tests -v` | 163 tests passed |
| Host `ast.parse` on firmware and test Python files | All 24 files parsed; entry points were not executed |
| `git diff --check` | Passed |
| Pin assignments and calibration factor | Pins match baseline; subsequent requested 100 g calibration selected `1957.728`, documented separately |
| Source scope | Boot configuration, dependency files, license, and unrelated drivers unchanged |
| Python file permissions | `0644` |

The following original findings now have host regression coverage. See
[test coverage](../tests/README.md) for the complete scope and isolation model.

| Original finding | Implemented behavior covered by tests |
| --- | --- |
| Unsupported/shared button timers | Explicit distinct timer IDs 0/1, one-shot debounce, IRQ restoration after scheduling errors |
| Unbounded HX711 readiness wait | Per-read timeouts, wrap-safe timing, startup settling margin, cancellation and recovery backoff |
| Tare interleaving with an ADC read | Callbacks request actions; hardware actions occur between complete clock frames |
| OLED failures and display/shutdown races | Main-loop ownership, headless recovery, independent shutdown cleanup, mandatory wake configuration |
| Battery sampled only at startup | Periodic sampling, sensing-off cleanup, retained last-good value and unknown-state handling |
| BLE range overflow and notification failures | Validated 32-bit payloads, per-client fault isolation, invalidation, asynchronous disconnect tracking and stack recovery |
| Calibration callbacks using incomplete state | Inert import, validated factor, callbacks enabled after final tare, deferred adjustments and cleanup |
| Incorrect 32-bit UUID decoding | Legacy-compatible UUID buffers, grouped complete/incomplete lists and malformed-field bounds checks |

Hardware substitutes reject unsupported timer IDs and 32-bit integer UUID
construction. Tests exercise the real HX711 clock loop over substitute pins and
model both immediate and deferred BLE disconnect completion. They do not emulate
the interpreter, radio, electrical signals, or browser.

The protocol follow-up adds regressions for four-byte vectors and boundaries,
new service/advertised UUIDs, valid positive and negative loads beyond the old
limit, and an OLED fallback that keeps large values/signs visible. The changed
contract tests were run first against the old implementation and failed before
the runtime update. All 160 tests passed at that checkpoint. Main-loop tests now
exercise ±500 g and ±2000 g through BLE without disconnecting or changing tare.

The readiness-timeout follow-up adds three regressions, bringing the current
suite to **163 passing tests**. It covers a 400 ms delayed conversion through the
real driver/main/BLE path, retained tare and connection state, and a persistent
failure that still disconnects after the one-second bound. Subsequent on-scale
capture measured valid 315 ms and 312 ms waits with no logged sensor/BLE errors;
see [device validation](device-validation.md) for deployment and operator status.

## Limits that remain

- The scale has now been identified as MicroPython v1.13 (2020-09-02) and passed
  initial live/API checks. This does not validate other interpreter versions,
  long-term stability or all physical timing. CPython tests alone do not establish
  device compatibility. The device record includes an observed native BLE
  soft-restart limitation and the hardware-reset startup checks.
- The signed 32-bit weight format supports **-21474836.48..21474836.47 g**,
  or **±21474836.45 g** on the application's 0.05 g grid. Raw and rounded values
  must both fit. This removes the old ±327.65 g restriction but does not establish
  the load cell's capacity or accuracy. The operator has confirmed connection
  and matching OLED/live readings in the hosted browser, including readings near
  ±693 g and post-wake reconnection. Recording and longer-use checks remain open.
- Readiness timeouts do not detect every electrical failure. A stuck-low data
  input or a plausible but incorrect reading can appear ready. Host tests cannot
  establish load-cell health or calibration accuracy.
- Native BLE and I2C operations are not made time-bounded by Python exception
  handling. A call that never returns cannot be recovered by these handlers.
  Normal deep sleep avoids an extra native BLE deactivation wait; BLE stack
  recovery still uses deactivation. No watchdog or interpreter upgrade was added.
- The browser may require manual reconnection after a sensor/range fault. Its
  reviewed recording logic does not stop recording automatically on disconnect;
  stop/discard an affected recording. A battery that has never been measured
  leaves an empty characteristic, which can fail the client's battery read.
  See [BLE compatibility notes](ble-compatibility.md).
- Zero offset is retained across automatic recovery only in RAM. Restart and
  wake still perform startup tare. Battery accuracy, sleep current, and long-run
  reliability remain unmeasured. No CI is configured.

## Step 9: device acceptance checklist

Backup/deployment and immediate weighing, tare, ±693 g, short BLE stability,
sleep/wake, reconnection and the requested 100 g calibration checks have passed
on the identified scale. The checklist below describes the scope; recording,
longer-use, additional power/current checks and accuracy at other reference
masses remain open. See [device validation](device-validation.md).

1. Completed: identified the board/port/runtime and created a fresh private
   filesystem backup. All 11 files matched device SHA-256 and local readback.
   An older ignored flash image was not substituted for this backup.
2. Completed: staged, compiled, installed and hash-verified the seven updated
   source files with `main.py` last. Preserved boot settings, the interpreter,
   partitions and NVS.
3. Confirm cold startup with an empty platform, unloaded zero, repeated tare,
   and stable known weights within the supported net range. Record reference
   weight and observed values without changing calibration automatically. Check
   load removal/negative readings and response while adding weight.
4. Compare display and BLE readings with the hosted browser, test
   disconnect/reconnect, and confirm service `0x181D`, characteristic `0x2A9D`,
   and four-byte notifications. Test a safe known load above 327.65 g if within
   the load cell's rating, then tare and remove it to check negative values.
   Protocol endpoints and overflow are host-test cases; do not attempt to reach
   them with physical loads. Confirm that faults do not appear as a valid
   connected zero. Discard faulted recordings.
5. Confirm that battery values refresh after at least 30 seconds. Exercise tare,
   the one-second sleep hold, right-button wake, and several power cycles. Check
   that the display stays off in sleep; measure sleep current if practical.
6. Run a normal weighing/recording session and a longer idle/connected session;
   record duration, errors, and responsiveness. If peripherals can be safely
   accessed, verify fault/recovery behavior without disturbing wiring under power.
   Keep unperformed fault tests explicitly unverified.

If deployment or acceptance fails, stop device writes and diagnose against the
verified backup. Restore the prior application files if needed, retaining boot
configuration and the interpreter. Do not substitute an erase or an unverified
interpreter image for a source rollback.
