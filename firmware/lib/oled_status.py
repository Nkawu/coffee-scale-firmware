"""Small monochrome status graphics and measurement stability; no device IO on import."""
from math import isfinite


# Five-pixel-wide glyphs in eight-pixel character cells match the UI preview.
_FONT = {
    ' ': ('00000',) * 7,
    'A': ('01110','10001','10001','11111','10001','10001','10001'),
    'B': ('11110','10001','10001','11110','10001','10001','11110'),
    'C': ('01111','10000','10000','10000','10000','10000','01111'),
    'E': ('11111','10000','10000','11110','10000','10000','11111'),
    'F': ('11111','10000','10000','11110','10000','10000','10000'),
    'G': ('01111','10000','10000','10111','10001','10001','01111'),
    'I': ('11111','00100','00100','00100','00100','00100','11111'),
    'K': ('10001','10010','10100','11000','10100','10010','10001'),
    'L': ('10000','10000','10000','10000','10000','10000','11111'),
    'M': ('10001','11011','10101','10101','10001','10001','10001'),
    'N': ('10001','11001','11001','10101','10011','10011','10001'),
    'O': ('01110','10001','10001','10001','10001','10001','01110'),
    'S': ('01111','10000','10000','01110','00001','00001','11110'),
    'T': ('11111','00100','00100','00100','00100','00100','00100'),
    'V': ('10001','10001','10001','10001','10001','01010','00100'),
    '0': ('01110','10001','10011','10101','11001','10001','01110'),
    '1': ('00100','01100','00100','00100','00100','00100','01110'),
    '2': ('01110','10001','00001','00010','00100','01000','11111'),
    '3': ('11110','00001','00001','01110','00001','00001','11110'),
    '4': ('00010','00110','01010','10010','11111','00010','00010'),
    '5': ('11111','10000','10000','11110','00001','00001','11110'),
    '6': ('01110','10000','10000','11110','10001','10001','01110'),
    '7': ('11111','00001','00010','00100','01000','01000','01000'),
    '8': ('01110','10001','10001','01110','10001','10001','01110'),
    '9': ('01110','10001','10001','01111','00001','00001','01110'),
    '%': ('11001','11010','00010','00100','01000','01011','10011'),
    '~': ('00000','00000','01001','10110','00000','00000','00000'),
    '.': ('00000','00000','00000','00000','00000','00110','00110'),
    '-': ('00000','00000','00000','11111','00000','00000','00000'),
}


def draw_text(screen, value, x, y, pitch=8, bold=False):
    for char in value:
        for yy, row in enumerate(_FONT[char]):
            for xx, bit in enumerate(row):
                if bit == '1':
                    screen.pixel(x + xx, y + yy, 1)
                    if bold:
                        screen.pixel(x + xx + 1, y + yy, 1)
                        screen.pixel(x + xx, y + yy + 1, 1)
                        screen.pixel(x + xx + 1, y + yy + 1, 1)
        x += pitch


def _box(screen, x, y, width, height, filled=False):
    for yy in range(y, y + height):
        for xx in range(x, x + width):
            if filled or xx in (x, x + width - 1) or yy in (y, y + height - 1):
                screen.pixel(xx, yy, 1)


def draw_status_rows(screen, ble_label, percent, millivolts, stable):
    draw_text(screen, ble_label, 2, 4)
    _box(screen, 68, 3, 18, 9)
    _box(screen, 86, 6, 2, 3, True)
    if percent is None:
        percentage = '--%'
    else:
        percent = max(0, min(100, int(percent)))
        for bar in range((percent + 10) // 20):
            _box(screen, 70 + bar * 3, 5, 2, 5, True)
        percentage = '~{}%'.format(percent)
    # 100% needs five characters; compact their pitch by two pixels to fit.
    draw_text(screen, percentage, 94, 4, pitch=6 if len(percentage) > 4 else 8)
    for x in range(2, 126):
        screen.pixel(x, 14, 1)
        screen.pixel(x, 50, 1)
    draw_text(screen, '--' if stable is None else ('STABLE' if stable else 'MOVING'), 2, 54)
    volts = '--.--V' if millivolts is None else '{:.2f}V'.format(millivolts / 1000)
    draw_text(screen, volts, 126 - 8 * len(volts), 54)


def draw_startup_logo(screen, width=128, height=64):
    # A tilted, filled bean with an S-shaped dark crease. Rasterize a 32 x 32
    # silhouette directly; the old 32-row screen uses every second pixel.
    step = 1 if height >= 64 else 2
    size = 32 // step
    x0, y0 = (width - size) // 2, 4 if height >= 64 else 1
    for y in range(0, 32, step):
        for x in range(0, 32, step):
            dx, dy = x - 15.5, y - 15.5
            u, v = 0.866 * dx + 0.5 * dy, -0.5 * dx + 0.866 * dy
            crease = 2.8 * (v / 15.0) ** 3 - 2.2 * (v / 15.0)
            if (u / 10.5) ** 2 + (v / 15.0) ** 2 <= 1 and abs(u - crease) > 1.2:
                screen.pixel(x0 + x // step, y0 + y // step, 1)
    label = 'COFFEE SCALE'
    draw_text(screen, label, (width - ((len(label) - 1) * 8 + 6)) // 2,
              46 if height >= 64 else 23, bold=True)


class StabilityTracker:
    """At least one second in a 0.10 g band; gaps over 500 ms restart the window."""
    def __init__(self, ticks_diff):
        self.ticks_diff = ticks_diff
        self.reset()

    def reset(self):
        self.since = None
        self.last = None
        self.low = None
        self.high = None
        self.steady = False

    def update(self, weight, now):
        try:
            valid = isfinite(weight)
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            self.reset()
            return
        if self.last is None or self.ticks_diff(now, self.last) > 500:
            self.since, self.low, self.high = now, weight, weight
            self.steady = False
        else:
            self.low, self.high = min(self.low, weight), max(self.high, weight)
            if self.high - self.low > 0.100001:
                self.since, self.low, self.high = now, weight, weight
                self.steady = False
        if self.ticks_diff(now, self.since) >= 1000:
            self.steady = True
            self.since = now  # keep the time anchor recent across long uptime
        self.last = now

    def is_stable(self, now):
        return self.steady and self.last is not None and 0 <= self.ticks_diff(now, self.last) <= 500
