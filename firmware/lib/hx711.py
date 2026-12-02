from machine import Pin, enable_irq, disable_irq
from time import ticks_ms, ticks_diff, sleep_ms


class HX711Timeout(OSError):
    """The ADC did not become ready within the allowed interval."""


class HX711Cancelled(OSError):
    """The owner requested cancellation between complete clock frames."""


class HX711:
    def __init__(self, dout, pd_sck, gain=128, timeout_ms=1000,
                 startup_timeout_ms=1000, cancelled=None):
        if timeout_ms <= 0 or startup_timeout_ms <= 0:
            raise ValueError('HX711 timeouts must be positive')
        self.timeout_ms = timeout_ms
        self.startup_timeout_ms = startup_timeout_ms
        self.cancelled = cancelled
        self.last_wait_ms = 0

        # Explicit pull=None releases an RTC pad hold left by deep sleep on
        # MicroPython 1.13; omitting pull leaves the previous hold unchanged.
        self.pSCK = Pin(pd_sck, mode=Pin.OUT, pull=None)
        # An open/disconnected data wire must not look like ready-low data.
        self.pOUT = Pin(dout, mode=Pin.IN, pull=Pin.PULL_UP)
        self.pSCK.value(False)

        self.GAIN = 0
        self.OFFSET = 0
        self.SCALE = 1

        self.time_constant = 0.1
        self.filtered = 0

        self.set_gain(gain)

    def set_gain(self, gain):
        if gain == 128:
            self.GAIN = 1
        elif gain == 64:
            self.GAIN = 3
        elif gain == 32:
            self.GAIN = 2
        else:
            raise ValueError('HX711 gain must be 32, 64, or 128')

        # Allow startup and the gain change to settle even at 10 samples/second.
        self.read(timeout_ms=self.startup_timeout_ms)
        self.filtered = self.read(timeout_ms=self.startup_timeout_ms)

    def is_ready(self):
        return self.pOUT() == 0

    def read(self, timeout_ms=None):
        if timeout_ms is None:
            timeout_ms = self.timeout_ms
        if timeout_ms <= 0:
            raise ValueError('HX711 timeout must be positive')
        start = ticks_ms()
        while True:
            if self.cancelled is not None and self.cancelled():
                raise HX711Cancelled('HX711 read cancelled')
            if self.pOUT() == 0:
                break
            if ticks_diff(ticks_ms(), start) >= timeout_ms:
                self.last_wait_ms = ticks_diff(ticks_ms(), start)
                raise HX711Timeout('HX711 data-ready timeout')
            # Yield so scheduled button requests can run while the ADC is busy.
            sleep_ms(1)

        self.last_wait_ms = ticks_diff(ticks_ms(), start)

        # shift in data, and gain & channel info
        result = 0
        for j in range(24 + self.GAIN):
            state = disable_irq()
            try:
                self.pSCK(True)
                self.pSCK(False)
            finally:
                enable_irq(state)
            result = (result << 1) | self.pOUT()

        # shift back the extra bits
        result >>= self.GAIN

        # check sign
        if result > 0x7FFFFF:
            result -= 0x1000000

        return result

    def read_average(self, times=3):
        if times <= 0:
            raise ValueError('HX711 sample count must be positive')
        if times == 1:
            return self.read()
        sum = 0
        for i in range(times):
            sum += self.read()
        return sum / times

    def read_lowpass(self):
        self.filtered += self.time_constant * (self.read() - self.filtered)
        return self.filtered

    def get_value(self, times=3):
        return self.read_average(times) - self.OFFSET

    def get_units(self, times=3):
        return self.get_value(times) / self.SCALE

    def tare(self, times=15):
        sum = self.read_average(times)
        self.set_offset(sum)

    def set_scale(self, scale):
        self.SCALE = scale

    def set_offset(self, offset):
        self.OFFSET = offset

    def set_time_constant(self, time_constant=None):
        if time_constant is None:
            return self.time_constant
        elif 0 < time_constant < 1.0:
            self.time_constant = time_constant

    def power_down(self):
        self.pSCK.value(False)
        self.pSCK.value(True)

    def power_up(self):
        self.pSCK.init(mode=Pin.OUT, pull=None)
        self.pSCK.value(False)
