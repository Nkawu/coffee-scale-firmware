# BLE compatibility and failure handling

This describes step 6 reliability handling and the subsequent user-requested
32-bit protocol upgrade on 2026-12-02. Steps 1–8 originally retained the legacy
16-bit protocol. The current source now uses the upstream browser's 32-bit
branch; no browser code or firmware language was changed.

## Current wire contract

| Item | Value |
| --- | --- |
| Device name | `mpy-coffee` |
| Weight service / characteristic | `0x181D` / `0x2A9D`, read and notify |
| Weight bytes | Signed 32-bit, big-endian, hundredths of a gram; `struct.pack('!i', int(weight * 100))` |
| Battery service / characteristic | `0x180F` / `0x2A19`, read only |
| Battery bytes | Unsigned one-byte percentage, 0 through 100 |
| Advertising interval | 500000 microseconds |
| Fresh-weight notification interval | Greater than 100 ms, subject to loop latency |

The pure `firmware/lib/scale_protocol.py` module checks values before packing.
The encoded weight range is **-21474836.48 through +21474836.47 g**. With this
application's 0.05 g rounding, the usable rounded endpoints are
**-21474836.45 and +21474836.45 g**. The old ±327.65 g restriction is removed.
Both the raw measurement and rounded filtered result must be supported. This
prevents filter lag from concealing a raw out-of-range reading. Nonfinite sensor
values are rejected before entering the Kalman filter.

This is a protocol limit, not a newly measured mechanical capacity or precision
guarantee. Use the installed load cell's actual rating. The protocol upgrade
preserved calibration; a separate requested 100 g calibration selected
`1957.728` on 2026-12-02. See the [calibration record](calibration-2026-12-02.md).

The service UUID change is essential: the browser first tries the old
`0x1815` / `0x2A59` service and chooses a 16-bit decoder if it exists. Otherwise
it tries `0x181D` / `0x2A9D` and uses `getInt32(0, false) / 100`. Only the new
weight service is exposed. Keep `mpy-coffee` for discovery; the decoder is
selected by service, not the name or programming language. Older clients that
implement only the 16-bit branch cannot read this firmware.

These are the upstream application's custom raw bytes under assigned Weight
Scale UUIDs, not the standard Bluetooth Weight Measurement packet structure.
Generic Bluetooth scale apps are not thereby guaranteed to work.

Example payloads, before any sensor filtering:

| Weight | Four bytes (hexadecimal) |
| --- | --- |
| 0 g | `00 00 00 00` |
| 18 g | `00 00 07 08` |
| 500 g | `00 00 C3 50` |
| -500 g | `FF FF 3C B0` |
| 2000 g | `00 03 0D 40` |

Normal OLED values retain their large-font layout. A value too wide for that
layout uses small text with both decimals and units, preserving every digit and
the minus sign rather than clipping a leading character.

## Validity and reconnection

The driver starts with an empty weight characteristic and does not advertise
until a valid value has been written. When a sensor fails or its weight is out of
range, the main loop invalidates the BLE reading: advertising stops, existing
links are disconnected, and the readable weight is cleared. It does not clamp,
wrap, or publish a fabricated zero/error weight. The OLED shows `SENSOR ERROR`
for sensor failures or `OUT OF RANGE` for unsupported weights.

Once readings are valid again, advertising resumes. The browser may need a manual
reconnection. Explicit tare can zero a heavy container; automatic BLE recovery
does not change the scale's tare offset or calibration.

Field follow-up on 2026-12-02 found that the original 250 ms HX711 wait caused
sensor invalidation and disconnects. The installed correction allows a bounded
one-second wait and logs successful waits above 250 ms; subsequent device
measurements captured valid 315 ms and 312 ms waits without invalidating BLE.
Persistent failure still disconnects, and updates can briefly pause during a
delayed conversion. The operator confirmed that Bluefy stayed connected for the
three-minute retest. See the [device record](device-validation.md) for evidence
and remaining physical/long-term checks.

## Driver and main-loop ownership

- BLE callbacks track connection handles and pending advertising work. SDK
  advertising/disconnect calls run through `poll()` on the main loop.
- Notifications iterate over a snapshot and recheck connection membership.
  Duplicate/unknown disconnect events are harmless. A pending asynchronous
  disconnect is not repeatedly requested before its completion event.
- An individual notification failure is recorded in `last_error`; other clients
  still receive updates and the next fresh reading retries the affected link.
  Such a failure does not by itself establish that a connection is gone.
- Fatal local GATT, advertising, or disconnect API errors close the driver and
  mark it for restart. BLE construction/recovery is retried after five seconds.
  Local weighing continues; recovery restores valid cached weight/battery values
  before advertising, without retaring.
- Battery sampling only updates the local cache. BLE servicing publishes that
  cache, and unchanged battery payloads are not repeatedly written to GATT.
- Shutdown closes advertising and marks the driver stopped. Normal deep sleep
  skips a separate native BLE deactivation wait; stack recovery uses explicit
  deactivation. Closed drivers ignore late link events and do not resume updates.

## Browser limitations and device verification

The upstream Bluetooth source checked on 2026-12-02 supports the service-based
decoder selection described above. This is source compatibility, not verification
of the actual hosted deployment or a browser's cached version. Its disconnect
callback marks the connection unavailable
and resets its displayed weight, but its recording logic does not automatically
stop an active recording. **Stop and discard an affected recording after a fault
or disconnect, then reconnect and start a new one.** Firmware cannot change this
client behavior without modifying the separate application. Sources:
[Bluetooth client](https://github.com/beeb/coffee-scale-app/blob/main/src/lib/bt.svelte.ts)
and [recording logic](https://github.com/beeb/coffee-scale-app/blob/main/src/lib/scale.svelte.ts).

There is no unknown/error status in the existing payloads. If the battery ADC has
never produced a valid reading, the battery characteristic remains empty; the
reviewed client's battery read may fail even while weight notifications work.
Do not invent a valid-looking battery level to hide that condition.

These changes have host regression coverage and an initial on-scale live check,
including local four-byte GATT reads. The operator confirmed hosted-app
connection and live readings identical to the OLED, loaded tare to zero, and
connected positive/negative readings near ±693 g, sleep/wake and post-wake
reconnection. Recording and longer-run acceptance remain pending. The scale reports MicroPython v1.13;
check the deployed browser version, actual notifications, reconnect behavior,
range transitions, and sleep/wake. Host substitutes do not model blocking inside
native BLE stack calls. Soft-restart testing encountered a stall after a native
BLE shutdown message; final startup used hardware reset. See the
[device record](device-validation.md) for completed checks and limitations.
The API compatibility reference is the
[MicroPython v1.13 BLE documentation](https://docs.micropython.org/en/v1.13/library/ubluetooth.html).

Deploy `main.py`, `lib/ble_scales.py`, and the new `lib/scale_protocol.py` together,
along with the earlier HX711/debounce changes, after backing up the device.
Reconnect using the browser's device chooser after the update. During device
verification, confirm the new service/characteristic and four-byte notifications
against the hosted app, including a safe known load above 327.65 g if the load
cell rating permits, tare, and removal into negative readings. Never use loads
near the numeric protocol endpoints to test the hardware; boundary checks belong
in host tests. Uploading only one module would leave an inconsistent protocol.
