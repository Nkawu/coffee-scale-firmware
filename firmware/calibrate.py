"""Explicit, interactive HX711 calibration; importing this module is inert."""
from micropython import const
from scale_protocol import weight_is_finite

_HX711_DOUT = const(14)
_HX711_SCK  = const(13)
_HX711_GAIN = const(64)
_RESET_BUTTON_PIN = const(15) # short press to tare scale
_SLEEP_BUTTON_PIN = const(27) # press 1s to deepsleep, short press to wake
_SAMPLES = const(10)
_READINGS_PER_SAMPLE = const(100)
_TEST_WEIGHT = 100 # grams

hx = None
scale_factor = None
left_button = None
right_button = None
left_sw = None
right_sw = None
_adjustments_enabled = False
_adjustment_count = 0
_applied_adjustment = 0

### callback functions ###

def left_callback(arg):
    global _adjustment_count
    if _adjustments_enabled:
        _adjustment_count -= 1

def right_callback(arg):
    global _adjustment_count
    if _adjustments_enabled:
        _adjustment_count += 1


def disable_adjustments():
    global _adjustments_enabled, left_sw, right_sw
    _adjustments_enabled = False
    for switch in (left_sw, right_sw):
        if switch is not None:
            try:
                switch.callback(None)
            except Exception as error:
                print('Calibration button cleanup failed:', error)
    left_sw = None
    right_sw = None


def enable_adjustments():
    global left_button, right_button, left_sw, right_sw
    global _adjustments_enabled, _adjustment_count, _applied_adjustment
    if hx is None or not weight_is_finite(scale_factor) or scale_factor == 0:
        raise RuntimeError('Calibration is not ready for adjustment')
    from machine import Pin
    from debounce import DebouncedSwitch
    disable_adjustments()
    _adjustment_count = 0
    _applied_adjustment = 0
    left_button = Pin(_SLEEP_BUTTON_PIN, Pin.IN, Pin.PULL_DOWN)
    right_button = Pin(_RESET_BUTTON_PIN, Pin.IN, Pin.PULL_DOWN)
    try:
        left_sw = DebouncedSwitch(sw=left_button, cb=left_callback, tid=0)
        right_sw = DebouncedSwitch(sw=right_button, cb=right_callback, tid=1)
        _adjustments_enabled = True
    except Exception:
        disable_adjustments()
        raise


def apply_adjustments():
    """Apply a snapshot between reads, retaining requests arriving during apply."""
    global scale_factor, _applied_adjustment
    if not _adjustments_enabled:
        return False
    snapshot = _adjustment_count
    delta = snapshot - _applied_adjustment
    if delta == 0:
        return False
    candidate = scale_factor + delta
    if not weight_is_finite(candidate) or candidate == 0:
        _applied_adjustment = snapshot
        print('Adjustment rejected: scale factor must be finite and nonzero')
        return False
    hx.set_scale(candidate)
    scale_factor = candidate
    _applied_adjustment = snapshot
    print('Scale factor: {}'.format(scale_factor))
    return True

def wait_dot(n=5):
    for i in range(n):
        print("{}".format(n-i), end='')
        time.sleep_ms(1000)
    else:
        print("\n")

def collect_mean(sensor, samples=_SAMPLES, readings=_READINGS_PER_SAMPLE):
    if samples <= 0 or readings <= 0:
        raise ValueError('Calibration sample counts must be positive')
    total = 0
    for index in range(samples):
        value = sensor.read_average(times=readings)
        if not weight_is_finite(value):
            raise ValueError('Invalid calibration reading')
        print('Reading [{}]: {}'.format(index + 1, value))
        total += value
    mean = total / samples
    if not weight_is_finite(mean):
        raise ValueError('Invalid calibration average')
    return mean


def calculate_scale_factor(empty_mean, loaded_mean, reference_weight):
    if not weight_is_finite(reference_weight) or reference_weight <= 0:
        raise ValueError('Reference weight must be finite and positive')
    if not weight_is_finite(empty_mean) or not weight_is_finite(loaded_mean):
        raise ValueError('Calibration averages must be finite')
    factor = (loaded_mean - empty_mean) / reference_weight
    if not weight_is_finite(factor) or factor == 0:
        raise ValueError('No valid load-cell response to the reference weight')
    return factor


def main():
    """Run only with an operator and known reference weight; never saves files."""
    global hx, scale_factor, time
    import time
    from hx711 import HX711

    disable_adjustments()
    hx = None
    scale_factor = None
    try:
        if not weight_is_finite(_TEST_WEIGHT) or _TEST_WEIGHT <= 0:
            raise ValueError('Reference weight must be finite and positive')
        hx = HX711(dout=_HX711_DOUT, pd_sck=_HX711_SCK, gain=_HX711_GAIN)
        hx.tare()

        print('***** Remove weight')
        wait_dot(5)
        empty_mean = collect_mean(hx)
        print('Empty average: {}'.format(empty_mean))

        print('\n*** Place {}g reference weight'.format(_TEST_WEIGHT))
        wait_dot(5)
        loaded_mean = collect_mean(hx)
        print('Loaded average: {}'.format(loaded_mean))
        candidate = calculate_scale_factor(empty_mean, loaded_mean, _TEST_WEIGHT)

        print('\n*** Remove weight')
        wait_dot(5)
        hx.set_scale(candidate)
        hx.tare()
        scale_factor = candidate
        print('Calculated scale factor: {}'.format(scale_factor))
        print('Record this result; the main firmware calibration is not changed.')
        wait_dot(5)

        print('\n*** Replace {}g weight: left - / right + adjusts factor'.format(_TEST_WEIGHT))
        wait_dot(5)
        enable_adjustments()
        while True:
            apply_adjustments()
            print('Measured weight: {}g'.format(hx.get_units(5)))
            time.sleep_ms(3000)
    except (OSError, ValueError) as error:
        print('Calibration aborted:', error)
        return None
    finally:
        disable_adjustments()


if __name__ == '__main__':
    main()
