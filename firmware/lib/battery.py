"""Voltage-only single-cell estimate; pure helpers, no hardware access.

ADC polynomial adapted from Daniel deBeer's public-domain EzSBC example:
https://github.com/EzSBC/ESP32_Feather/blob/main/ESP32_Feather_Vbat_Test.ino
The default charge curve retains this scale's provisional voltage/percentage
anchors. It is not a measured discharge profile for the installed 18650 cell.
"""
from math import isfinite


DEFAULT_CURVE_MV = ((3300, 0), (3400, 6), (3500, 15), (3600, 33),
                    (3700, 50), (3800, 59), (3900, 72), (4000, 83),
                    (4100, 94), (4200, 100))


def finite(value):
    try:
        return isfinite(value)
    except (TypeError, ValueError, OverflowError):
        return False


def validate_points(points):
    if len(points) < 2:
        raise ValueError('At least two calibration/curve points are required')
    previous = None
    for x, y in points:
        if not finite(x) or not finite(y):
            raise ValueError('Battery calibration/curve must be finite')
        if previous is not None and (x <= previous[0] or y <= previous[1]):
            raise ValueError('Battery calibration/curve points must increase')
        previous = (x, y)


def interpolate(value, points):
    # Use the nearest end segment for voltage calibration outside its anchors.
    left, right = points[-2], points[-1]
    for index in range(1, len(points)):
        if value <= points[index][0]:
            left, right = points[index - 1], points[index]
            break
    return left[1] + (value - left[0]) * (right[1] - left[1]) / (right[0] - left[0])


def adc_to_cell_mv(raw, calibration=()):
    if not finite(raw) or not 0 <= raw <= 4095:
        raise ValueError('Invalid 12-bit battery ADC value')
    if calibration:
        validate_points(calibration)
        return interpolate(raw, calibration)
    # EzSBC's approximate ADC nonlinearity correction, evaluated with Horner's
    # method. Output is ADC-pin volts; the board's two 100k resistors divide
    # cell voltage by two. This is a fallback, not per-device calibration.
    pin_volts = (((-1.6e-14 * raw + 1.18171e-10) * raw
                  - 3.01211691e-7) * raw + 0.001109019271794) * raw + 0.034143524634089
    return pin_volts * 2000


def voltage_to_percent(millivolts, curve=DEFAULT_CURVE_MV):
    if not finite(millivolts):
        raise ValueError('Invalid battery voltage')
    validate_points(curve)
    if curve[0][1] != 0 or curve[-1][1] != 100:
        raise ValueError('Battery curve must span 0 to 100 percent')
    return max(0, min(100, interpolate(millivolts, curve)))


class BatteryEstimator:
    def __init__(self, calibration=(), curve=DEFAULT_CURVE_MV):
        if calibration:
            validate_points(calibration)
            if calibration[0][0] < 0 or calibration[-1][0] > 4095:
                raise ValueError('Calibration must use 12-bit ADC counts')
        voltage_to_percent(3700, curve)  # validate configuration before sampling
        self.calibration = calibration
        self.curve = curve
        self.voltage_mv = None
        self.filtered_mv = None
        self.percent = None

    def update(self, samples):
        if len(samples) < 8 or any(not finite(s) or not 0 <= s <= 4095 for s in samples):
            raise ValueError('Invalid battery ADC sample window')
        ordered = sorted(samples)
        middle = ordered[2:-2]
        raw = sum(middle) / len(middle)
        voltage = adc_to_cell_mv(raw, self.calibration)
        # Covers a single conventional 4.2 V Li-ion cell. Rails, a disconnected
        # divider and implausible readings must not become a valid 0/100 percent.
        if not 2500 <= voltage <= 4500:
            raise ValueError('Battery voltage is implausible')
        if self.filtered_mv is None or voltage <= 3500:
            filtered = voltage  # do not delay a low-battery indication
        else:
            filtered = self.filtered_mv + 0.25 * (voltage - self.filtered_mv)
        percent = int(voltage_to_percent(filtered, self.curve) + 0.5)
        if self.percent is not None and percent not in (0, 100) and abs(percent - self.percent) < 2:
            percent = self.percent
        # Commit together only after the entire measurement has been validated.
        self.voltage_mv = voltage
        self.filtered_mv = filtered
        self.percent = percent
        return percent
