"""Main file running on the scales ESP32."""
from micropython import const
from scale_protocol import weight_is_finite, weight_is_supported
from battery import BatteryEstimator, DEFAULT_CURVE_MV
from oled_status import StabilityTracker, draw_startup_logo, draw_status_rows

### constants ###

_BAT_SWITCH_PIN   = const(2) # en/disables A13/IO35 to read battery voltage
_BAT_VOLTAGE_PIN  = const(35) # A13
_RESET_BUTTON_PIN = const(15) # short press to tare scale
_SLEEP_BUTTON_PIN = const(27) # press 1s to deepsleep, short press to wake
_I2C_SCL = const(22)
_I2C_SDA = const(23)
_DISPLAY_DRIVER = 'sh1107' # GME64128-11, mounted landscape
_DISPLAY_WIDTH = const(128)
_DISPLAY_HEIGHT = const(64)
_DISPLAY_ADDR = const(0x3C)
_DISPLAY_ROTATION = const(0) # SH1107: set to 180 for the opposite mounting direction
_HX711_DOUT = const(14)
_HX711_SCK  = const(13)
_CALIBRATION_FACTOR = 1957.728 # 100 g reference, calibrated 2026-12-02
_HX711_TIMEOUT_MS = const(1000)
_HX711_STARTUP_TIMEOUT_MS = const(1000)
_HX711_LATE_READ_MS = const(250)
_HX711_RETRY_MS = const(2000)
_DISPLAY_INTERVAL_MS = const(100)
_DISPLAY_RETRY_MS = const(5000)
_LOGO_HOLD_MS = const(2000)
_BATTERY_INTERVAL_MS = const(30000)
_BATTERY_STALE_MS = const(120000)
_BATTERY_CALIBRATION = () # optional measured (raw ADC, cell millivolts) pairs
_BATTERY_CURVE_MV = DEFAULT_CURVE_MV # Samsung ICR18650-26J: provisional voltage-only estimate
_BLE_RETRY_MS = const(5000)
_DEBUG = False
stability = None
_logo_started_ms = None
_last_battery_success = None

### pin/module setup ###

def initialize_hardware():
    """Initialize hardware explicitly; importing this module performs no device IO.

    Buttons are registered before bounded load-cell initialization so a sleep
    request can cancel an unavailable ADC. An unavailable display is optional.
    """
    global machine, esp32, time, DisplayI2C
    global BLE, BLEScales
    global BATTERY, DOT, GRAM, LOGO, show_digit, show_sprite
    global i2c, screen, ble, scales, kf, vsense_switch, vsense, hx
    global reset_button, sleep_button, reset_sw, sleep_sw
    global bat_percent, filtered_weight, battery_estimator
    global HX711, HX711Cancelled
    global _tare_requested, _sleep_requested, _sensor_ready, _weight_valid
    global _zero_offset, _last_sensor_attempt
    global _shutting_down, _display_ready, _last_display_attempt, _last_display_update
    global _battery_valid, _last_battery_attempt
    global _weight_in_range, _last_ble_attempt, _last_weight_publish
    global stability, _logo_started_ms, _last_battery_success

    import micropython
    import esp32
    import machine
    import time
    from bluetooth import BLE
    from machine import Pin
    from art import BATTERY, DOT, GRAM, LOGO, show_digit, show_sprite
    from ble_scales import BLEScales
    from debounce import DebouncedSwitch
    from filtering import KalmanFilter
    from hx711 import HX711, HX711Cancelled
    if _DISPLAY_DRIVER == 'sh1107':
        from sh1107 import SH1107_I2C as DisplayI2C
    elif _DISPLAY_DRIVER == 'ssd1306':
        from ssd1306 import SSD1306_I2C as DisplayI2C
    else:
        raise ValueError('Unsupported display driver')

    if machine.reset_cause() == machine.DEEPSLEEP_RESET:
        if _DEBUG: print('woke up from deepsleep')

    micropython.alloc_emergency_exception_buf(100)
    stability = StabilityTracker(time.ticks_diff)
    _logo_started_ms = None
    _last_battery_success = None
    _tare_requested = False
    _sleep_requested = False
    _sensor_ready = False
    _weight_valid = False
    _weight_in_range = False
    _zero_offset = None
    _last_sensor_attempt = time.ticks_ms()
    _shutting_down = False
    _display_ready = False
    _last_display_attempt = None
    _last_display_update = None
    _battery_valid = False
    _last_battery_attempt = None
    _last_ble_attempt = None
    _last_weight_publish = None
    ble = None
    scales = None
    hx = None
    screen = None
    i2c = None
    vsense = None
    filtered_weight = 0

    # oled display
    initialize_display()

    # bluetooth
    initialize_ble()
    kf = KalmanFilter(0.03, q=0.1)

    # voltage sense
    vsense_switch = Pin(_BAT_SWITCH_PIN, Pin.OUT)
    disable_battery_sense()
    initialize_battery()
    battery_estimator = BatteryEstimator(_BATTERY_CALIBRATION, _BATTERY_CURVE_MV)
    bat_percent = 0

    # Callbacks only request actions; they do not access the ADC or display.
    reset_button = Pin(_RESET_BUTTON_PIN, Pin.IN, Pin.PULL_DOWN)
    sleep_button = Pin(_SLEEP_BUTTON_PIN, Pin.IN, Pin.PULL_DOWN)
    reset_sw = DebouncedSwitch(sw=reset_button, cb=reset_callback, tid=0)
    sleep_sw = DebouncedSwitch(sw=sleep_button, cb=sleep_callback, delay=1000, tid=1)
    initialize_load_cell()

### callback functions ###

def reset_callback(arg):
    global _tare_requested
    if not _shutting_down:
        _tare_requested = True

def sleep_callback(arg):
    global _sleep_requested
    _sleep_requested = True


def sleep_requested():
    return _sleep_requested


def enter_sleep():
    global _shutting_down, _sleep_requested, _tare_requested, _display_ready
    if _shutting_down:
        return
    _shutting_down = True
    _sleep_requested = True
    _tare_requested = False
    _display_ready = False
    if _DEBUG: print('deepsleep')
    # Optional cleanup must not prevent independent cleanup or wake setup.
    shutdown_action('tare button', reset_sw.callback, None)
    shutdown_action('sleep button', sleep_sw.callback, None)
    shutdown_action('battery sensing', disable_battery_sense)
    # Deep sleep powers off the radio; avoid a separate native stack-stop wait.
    shutdown_action('BLE', close_ble, False)
    shutdown_action('display', power_down_display)
    shutdown_action('load cell', power_down_load_cell)
    shutdown_action('sleep button pull', sleep_button.init, pull=None)
    shutdown_action('wake button IRQ', reset_button.irq, handler=None)
    # Wake configuration is mandatory: do not sleep indefinitely if this fails.
    esp32.wake_on_ext0(pin=reset_button, level=esp32.WAKEUP_ANY_HIGH)
    machine.deepsleep()


def shutdown_action(label, action, *args, **kwargs):
    try:
        action(*args, **kwargs)
    except Exception as error:
        print('Shutdown cleanup failed:', label, error)


def power_down_load_cell():
    if hx is not None:
        try:
            hx.power_down()
        except OSError as error:
            print('Load-cell power-down failed:', error)
    # Always assert and hold the clock, including partial/failed driver setup.
    # GPIO13 is RTC-capable: ESP-IDF routes PULL_HOLD to rtc_gpio_hold_en.
    clock = machine.Pin(_HX711_SCK, machine.Pin.OUT, pull=None)
    clock.value(1)
    clock.init(pull=machine.Pin.PULL_HOLD)
    # HX711 needs HIGH for >60 us. The hold then preserves it during sleep.
    time.sleep_ms(1)


def power_down_display():
    if screen is not None:
        screen.poweroff()
    elif i2c is not None:
        # The constructor can fail after enabling the OLED but before returning it.
        i2c.writeto(_DISPLAY_ADDR, b'\x80\xae')


def disable_battery_sense():
    try:
        vsense_switch.off()
    except OSError:
        machine.Pin(_BAT_SWITCH_PIN, machine.Pin.OUT).value(0)

### functions ###

def load_cell_failed(error):
    global _sensor_ready, _weight_valid, _last_sensor_attempt, _weight_in_range
    _sensor_ready = False
    _weight_valid = False
    _weight_in_range = False
    _last_sensor_attempt = time.ticks_ms()
    if stability is not None:
        stability.reset()
    print('Load cell unavailable:', error)


def initialize_load_cell():
    """Try once; preserve an established zero when recovering under a load."""
    global hx, _sensor_ready, _weight_valid, _zero_offset
    global _last_sensor_attempt, filtered_weight, _weight_in_range
    if _shutting_down or _sleep_requested:
        return False
    _sensor_ready = False
    _weight_valid = False
    if stability is not None:
        stability.reset()
    hx = None
    try:
        hx = HX711(dout=_HX711_DOUT, pd_sck=_HX711_SCK, gain=64,
                   timeout_ms=_HX711_TIMEOUT_MS,
                   startup_timeout_ms=_HX711_STARTUP_TIMEOUT_MS,
                   cancelled=sleep_requested)
        hx.set_scale(_CALIBRATION_FACTOR)
        if _zero_offset is None:
            hx.tare()
            _zero_offset = hx.OFFSET
            initial_weight = hx.get_units(times=1)
            if not weight_is_finite(initial_weight):
                raise OSError('Invalid load-cell reading')
            kf.last_estimate = 0.0
            kf.update_estimate(initial_weight)
            filtered_weight = 0
        else:
            # Retaring automatically could zero a cup or an extraction in progress.
            hx.set_offset(_zero_offset)
            initial_weight = hx.get_units(times=1)
            if not weight_is_finite(initial_weight):
                raise OSError('Invalid load-cell reading')
            filtered_weight = initial_weight
            kf.last_estimate = filtered_weight
        _sensor_ready = True
        _weight_valid = True
        _weight_in_range = (weight_is_supported(initial_weight) and
                            weight_is_supported(round(filtered_weight / 0.05) * 0.05))
        return True
    except HX711Cancelled:
        return False
    except OSError as error:
        load_cell_failed(error)
        return False
    finally:
        _last_sensor_attempt = time.ticks_ms()


def process_requests():
    """Perform requested hardware actions only between complete ADC reads."""
    global _tare_requested, _zero_offset, filtered_weight, _weight_valid, _weight_in_range
    if _shutting_down:
        return True
    if _sleep_requested:
        enter_sleep()
        return True
    if _tare_requested:
        # Clear before IO so another request arriving during the operation survives.
        _tare_requested = False
        if stability is not None:
            stability.reset()
        if not _sensor_ready and not initialize_load_cell():
            return False
        if _sleep_requested:
            return False
        try:
            hx.tare(times=3)
            _zero_offset = hx.OFFSET
            kf.last_estimate = 0.0
            filtered_weight = 0
            _weight_valid = True
            _weight_in_range = True
        except HX711Cancelled:
            pass
        except OSError as error:
            load_cell_failed(error)
    return False


def update_weight():
    """Return whether a fresh valid sample is available for BLE publication."""
    global filtered_weight, _weight_valid, _weight_in_range
    if _shutting_down or _sleep_requested or _tare_requested:
        return False
    if not _sensor_ready:
        if time.ticks_diff(time.ticks_ms(), _last_sensor_attempt) >= _HX711_RETRY_MS:
            initialize_load_cell()
        return False
    try:
        weight = hx.get_units(times=1)
    except HX711Cancelled:
        return False
    except OSError as error:
        load_cell_failed(error)
        return False
    if hx.last_wait_ms > _HX711_LATE_READ_MS:
        print('Load-cell conversion delayed:', hx.last_wait_ms, 'ms')
    if _sleep_requested or _tare_requested:
        return False
    if not weight_is_finite(weight):
        load_cell_failed(OSError('Invalid load-cell reading'))
        return False
    filtered_weight = kf.update_estimate(weight)
    _weight_valid = True
    _weight_in_range = (weight_is_supported(weight) and
                        weight_is_supported(round(filtered_weight / 0.05) * 0.05))
    if stability is not None:
        if _weight_in_range:
            stability.update(weight, time.ticks_ms())
        else:
            stability.reset()
    return True


def initialize_display():
    global i2c, screen, _display_ready, _last_display_attempt, _last_display_update
    global _logo_started_ms
    if _shutting_down or _sleep_requested:
        return False
    _display_ready = False
    screen = None
    try:
        i2c = machine.I2C(-1, scl=machine.Pin(_I2C_SCL), sda=machine.Pin(_I2C_SDA))
        if _DISPLAY_DRIVER == 'sh1107':
            screen = DisplayI2C(width=_DISPLAY_WIDTH, height=_DISPLAY_HEIGHT,
                                i2c=i2c, addr=_DISPLAY_ADDR, rotate=_DISPLAY_ROTATION)
        else:
            screen = DisplayI2C(width=_DISPLAY_WIDTH, height=_DISPLAY_HEIGHT,
                                i2c=i2c, addr=_DISPLAY_ADDR)
        screen.fill(0)
        draw_startup_logo(screen, _DISPLAY_WIDTH, _DISPLAY_HEIGHT)
        screen.show()
        _logo_started_ms = time.ticks_ms()
        _display_ready = True
        _last_display_update = None
        return True
    except OSError as error:
        print('Display unavailable:', error)
        return False
    finally:
        _last_display_attempt = time.ticks_ms()


def update_display():
    global _display_ready, _last_display_attempt, _last_display_update, _logo_started_ms
    if _shutting_down or _sleep_requested:
        return False
    now = time.ticks_ms()
    if not _display_ready:
        if (_last_display_attempt is not None and
                time.ticks_diff(now, _last_display_attempt) < _DISPLAY_RETRY_MS):
            return False
        if not initialize_display():
            return False
        now = time.ticks_ms()
    if _logo_started_ms is not None:
        if time.ticks_diff(now, _logo_started_ms) < _LOGO_HOLD_MS:
            return False
        _logo_started_ms = None
    if (_last_display_update is not None and
            time.ticks_diff(now, _last_display_update) < _DISPLAY_INTERVAL_MS):
        return False
    _last_display_update = now
    try:
        display_weight()
        return True
    except OSError as error:
        _display_ready = False
        _last_display_attempt = time.ticks_ms()
        print('Display unavailable:', error)
        return False


def initialize_battery():
    global vsense, _last_battery_attempt
    if _shutting_down or _sleep_requested:
        return False
    try:
        vsense = machine.ADC(machine.Pin(_BAT_VOLTAGE_PIN))
        vsense.atten(machine.ADC.ATTN_11DB)
        return True
    except OSError as error:
        vsense = None
        _last_battery_attempt = time.ticks_ms()
        print('Battery ADC unavailable:', error)
        return False


def update_battery():
    global bat_percent, _battery_valid, _last_battery_attempt, _last_battery_success
    if _shutting_down or _sleep_requested:
        return False
    now = time.ticks_ms()
    if (_last_battery_attempt is not None and
            time.ticks_diff(now, _last_battery_attempt) < _BATTERY_INTERVAL_MS):
        return False
    try:
        try:
            if vsense is None and not initialize_battery():
                return False
            vsense_switch.on()
            time.sleep_ms(10)
            if _sleep_requested:
                return False
            vsense.read() # discard the first conversion after enabling the divider
            samples = []
            for index in range(16):
                if _sleep_requested:
                    return False
                samples.append(vsense.read())
                if index < 15:
                    time.sleep_ms(1)
        finally:
            disable_battery_sense()
        if _sleep_requested:
            return False
        bat_percent = battery_estimator.update(samples)
        _battery_valid = True
        _last_battery_success = time.ticks_ms()
        if _DEBUG: print('bat_percent={}'.format(bat_percent))
        return True
    except (OSError, ValueError) as error:
        print('Battery update failed:', error)
        return False
    finally:
        _last_battery_attempt = time.ticks_ms()


def close_ble(deactivate=True):
    global scales
    try:
        if scales is not None:
            scales.close(deactivate=deactivate)
        elif ble is not None and deactivate:
            ble.active(False)
    finally:
        scales = None


def initialize_ble():
    global ble, scales, _last_ble_attempt, _last_weight_publish
    if _shutting_down or _sleep_requested:
        return False
    try:
        close_ble()
        ble = BLE()
        scales = BLEScales(ble)
        _last_weight_publish = None
        return True
    except OSError as error:
        print('BLE unavailable:', error)
        try:
            close_ble()
        except OSError:
            pass
        return False
    finally:
        _last_ble_attempt = time.ticks_ms()


def ble_failed(error):
    global _last_ble_attempt
    print('BLE unavailable:', error)
    try:
        close_ble()
    except OSError:
        pass
    _last_ble_attempt = time.ticks_ms()


def update_ble(fresh_weight=False):
    global _last_weight_publish
    if _shutting_down or _sleep_requested or _tare_requested:
        return False
    now = time.ticks_ms()
    if scales is None:
        if (_last_ble_attempt is not None and
                time.ticks_diff(now, _last_ble_attempt) < _BLE_RETRY_MS):
            return False
        if not initialize_ble():
            return False
        now = time.ticks_ms()
    try:
        if scales.needs_restart:
            ble_failed(scales.last_error)
            return False
        supported = _weight_valid and _weight_in_range and weight_is_finite(filtered_weight)
        rounded_weight = round(filtered_weight / 0.05) * 0.05 if supported else None
        supported = supported and weight_is_supported(rounded_weight)
        success = True
        if not supported:
            scales.invalidate_weight()
            success = False
        if _battery_valid:
            success = scales.set_battery_level(bat_percent) and success
        if supported and (not scales.weight_available or
                          (fresh_weight and (_last_weight_publish is None or
                           time.ticks_diff(now, _last_weight_publish) > 100))):
            _last_weight_publish = now
            success = scales.set_weight(rounded_weight, notify=fresh_weight) and success
        success = scales.poll() and success
        if scales.needs_restart:
            ble_failed(scales.last_error)
            return False
        return success
    except OSError as error:
        ble_failed(error)
        return False


def display_weight():
    """Render one frame; the main loop controls refresh and hardware ownership."""
    screen.fill(0)
    if _DISPLAY_HEIGHT >= 64:
        now = time.ticks_ms()
        battery_fresh = (_battery_valid and _last_battery_success is not None
                         and 0 <= time.ticks_diff(now, _last_battery_success) < _BATTERY_STALE_MS)
        label = 'BLE --'
        if scales is not None and not scales.needs_restart:
            label = 'BLE OK' if scales.connected else ('BLE...' if scales.weight_available else 'BLE --')
        steady = None
        if _weight_valid and _weight_in_range and stability is not None:
            steady = stability.is_stable(now)
        draw_status_rows(screen, label, bat_percent if battery_fresh else None,
                         battery_estimator.filtered_mv if battery_fresh else None, steady)
    top = (_DISPLAY_HEIGHT - 32) // 2
    text_y = (_DISPLAY_HEIGHT - 8) // 2
    if not _weight_valid:
        screen.text('SENSOR ERROR', 0, text_y)
        screen.show()
        return
    if not _weight_in_range:
        screen.text('OUT OF RANGE', 0, text_y)
        screen.show()
        return
    rounded_weight = round(filtered_weight / 0.05) * 0.05
    string = '{:.2f}'.format(rounded_weight)
    if len(string) > 6:
        string = '{:.1f}'.format(rounded_weight)
    if string == '-0.00':
        string = '0.00'
    glyph_width = 22 * len(string.replace('.', '')) + (7 if '.' in string else 0)
    if glyph_width > 118:
        # The 32-bit range can exceed the large font's width. Keep every digit
        # and the sign visible; even the protocol endpoints fit in this font.
        screen.text('{:.2f} g'.format(rounded_weight), 0, text_y)
    else:
        position = 118
        for char in reversed(string):
            if char == '-':
                char = 'MINUS'
            if char == '.':
                position -= 7
                show_sprite(screen, DOT, position, top + 27)
            else:
                position -= 22
                show_digit(screen, char, position, top + 1)
        show_sprite(screen, GRAM, 117, top + 16)
    if _DISPLAY_HEIGHT < 64 and _battery_valid and bat_percent <= 20:
        show_sprite(screen, BATTERY, 117, top + 1)
    screen.show()


### main block ###

def main():
    initialize_hardware()
    if process_requests():
        return

    # uncomment next 2 lines to get a load cell reading for calibration (in the console/serial)
    # while True:
    #    print(hx.read_average(times=100))

    while True:
        if process_requests():
            return
        fresh_weight = update_weight()
        if _sleep_requested or _tare_requested:
            continue
        update_battery()
        if _sleep_requested or _tare_requested:
            continue
        update_display()
        if _sleep_requested or _tare_requested:
            continue
        update_ble(fresh_weight=fresh_weight)
        time.sleep_ms(1)


if __name__ == "__main__":
    main()
