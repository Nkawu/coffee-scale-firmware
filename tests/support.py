"""Small hardware substitutes for library tests, not an ESP32 simulator."""

import importlib.util
import struct
import sys
import time as host_time
import types
import uuid
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
_UNSET = object()


def hx711_frame(value, gain_pulses=3):
    """DOUT: ready-low, 24 MSB-first data bits, then gain-selection clocks."""
    word = value & 0xFFFFFF
    return [0] + [(word >> bit) & 1 for bit in range(23, -1, -1)] + [1] * gain_pulses


class FakePin:
    IN = 0
    OUT = 1
    PULL_DOWN = 2
    PULL_UP = 3
    PULL_HOLD = 4

    def __init__(self, number):
        self.number = number
        self.level = 0
        self.output_level = 0
        self.held = False
        self.reads = deque()
        self.writes = []
        self.handler = None

    def __call__(self, value=_UNSET):
        if value is not _UNSET:
            self.output_level = int(bool(value))
            if not self.held:
                self.level = self.output_level
            self.writes.append(self.output_level)
        elif self.reads:
            return self.reads.popleft()
        return self.level

    value = __call__

    def on(self):
        self(1)

    def off(self):
        self(0)

    def init(self, mode=_UNSET, pull=_UNSET):
        if mode is not _UNSET:
            self.mode = mode
        if pull is not _UNSET:
            self.pull = pull
            was_held = self.held
            self.held = pull is not None and bool(pull & self.PULL_HOLD)
            if was_held and not self.held:
                self.level = self.output_level

    def irq(self, handler=None):
        self.handler = handler

    def edge(self, level):
        self.level = level
        if self.handler is not None:
            self.handler(self)


class FakeClock:
    PERIOD = 1 << 30

    def __init__(self):
        self.now = 0
        self.slept_ms = 0

    def ticks_ms(self):
        return self.now % self.PERIOD

    @classmethod
    def ticks_diff(cls, newer, older):
        half = cls.PERIOD // 2
        return (newer - older + half) % cls.PERIOD - half

    def sleep_ms(self, duration):
        self.slept_ms += duration
        if self.slept_ms > 30000:
            raise AssertionError('Test exhausted its virtual-time budget')
        self.now += duration


class FakeTimer:
    def __init__(self, clock):
        self.clock = clock
        self.handler = None

    def init(self, period, callback, mode=1):
        self.mode = mode
        self.deadline = self.clock.now + period
        self.handler = callback

    def deinit(self):
        self.handler = None

    def fire_if_due(self):
        if self.handler is not None and self.clock.now >= self.deadline:
            handler = self.handler
            if self.mode == 0:
                self.handler = None
            handler(self)


class FakeUUID:
    def __init__(self, value):
        if isinstance(value, int):
            if not 0 <= value <= 0xFFFF:
                raise ValueError('MicroPython v1.13 integer UUIDs are 16-bit')
            self.data = struct.pack('<H', value)
        elif isinstance(value, str):
            self.data = uuid.UUID(value).bytes[::-1]
        else:
            self.data = bytes(value)
            if len(self.data) not in (2, 4, 16):
                raise ValueError('UUID buffers must contain 2, 4, or 16 bytes')

    def __bytes__(self):
        return self.data

    def __eq__(self, other):
        return isinstance(other, FakeUUID) and self.data == other.data


class FakeBLE:
    def __init__(self):
        self.values = {}
        self.notifications = []
        self.advertisements = []
        self.links = set()
        self.disconnect_calls = []

    def active(self, value):
        self.enabled = value
        if not value:
            for handle in tuple(self.links):
                self.disconnect(handle)

    def irq(self, handler):
        self.handler = handler

    def gatts_register_services(self, services):
        self.services = services
        handle = 0
        result = []
        for _, characteristics in services:
            handles = []
            for _ in characteristics:
                handle += 1
                handles.append(handle)
            result.append(tuple(handles))
        return tuple(result)

    def gatts_write(self, handle, data):
        self.values[handle] = bytes(data)

    def gatts_notify(self, connection, handle):
        self.notifications.append((connection, handle))

    def gap_advertise(self, interval_us, adv_data=None):
        self.advertisements.append((interval_us, bytes(adv_data or b'')))

    def gap_disconnect(self, handle):
        self.disconnect_calls.append(handle)
        if handle not in self.links:
            return False
        self.disconnect(handle)
        return True

    def connect(self, handle):
        self.links.add(handle)
        self.handler(1, (handle, 0, bytes(6)))

    def disconnect(self, handle):
        self.links.discard(handle)
        self.handler(2, (handle, 0, bytes(6)))


class Hardware:
    def __init__(self):
        self.pins = {}
        self.timers = {}
        self.clock = FakeClock()
        self.scheduled = deque()
        self.idle_calls = 0
        self.irq_enabled = True

    def pin(self, number, mode=_UNSET, pull=_UNSET):
        if number not in self.pins:
            self.pins[number] = FakePin(number)
        self.pins[number].init(mode=mode, pull=pull)
        return self.pins[number]

    def timer(self, number):
        if number not in range(4):
            raise ValueError('ESP32 timer IDs are 0..3')
        if number not in self.timers:
            self.timers[number] = FakeTimer(self.clock)
        return self.timers[number]

    def idle(self):
        self.idle_calls += 1
        if self.idle_calls > 1000:
            raise AssertionError('Test exhausted its hardware-wait budget')
        self.clock.sleep_ms(1)

    def disable_irq(self):
        previous = self.irq_enabled
        self.irq_enabled = False
        return previous

    def enable_irq(self, previous):
        self.irq_enabled = previous

    def advance(self, milliseconds):
        self.clock.sleep_ms(milliseconds)
        for timer in list(self.timers.values()):
            timer.fire_if_due()

    def run_scheduled(self):
        while self.scheduled:
            callback, argument = self.scheduled.popleft()
            callback(argument)


@contextmanager
def firmware_modules(*names):
    """Load inert modules with isolated, per-test hardware state."""
    allowed = {'hx711', 'filtering', 'debounce', 'ble_advertising', 'ble_scales',
               'scale_protocol', 'main', 'calibrate', 'sh1107', 'battery', 'oled_status'}
    if not set(names) <= allowed:
        raise ValueError('Device entry points must not be imported by host tests')
    hardware = Hardware()
    machine = types.ModuleType('machine')
    # Use a callable carrying Pin's constants, as the driver expects.
    def pin_factory(*args, **kwargs):
        return hardware.pin(*args, **kwargs)
    for name in ('IN', 'OUT', 'PULL_DOWN', 'PULL_UP', 'PULL_HOLD'):
        setattr(pin_factory, name, getattr(FakePin, name))
    machine.Pin = pin_factory
    def timer_factory(number):
        return hardware.timer(number)
    timer_factory.ONE_SHOT = 0
    timer_factory.PERIODIC = 1
    machine.Timer = timer_factory
    machine.idle = hardware.idle
    machine.disable_irq = hardware.disable_irq
    machine.enable_irq = hardware.enable_irq
    micropython = types.ModuleType('micropython')
    micropython.const = lambda value: value
    micropython.alloc_emergency_exception_buf = lambda size: None
    micropython.schedule = lambda cb, arg: hardware.scheduled.append((cb, arg))
    bluetooth = types.ModuleType('bluetooth')
    bluetooth.UUID = FakeUUID
    bluetooth.BLE = FakeBLE
    bluetooth.FLAG_READ = 0x02
    bluetooth.FLAG_NOTIFY = 0x10
    time = types.ModuleType('time')
    time.__dict__.update(vars(host_time))
    time.ticks_ms = hardware.clock.ticks_ms
    time.ticks_diff = hardware.clock.ticks_diff
    time.sleep_ms = hardware.clock.sleep_ms
    names = list(names)
    if 'main' in names and 'oled_status' not in names:
        names.insert(0, 'oled_status')
    if 'main' in names and 'battery' not in names:
        names.insert(0, 'battery')
    if 'ble_scales' in names and 'ble_advertising' not in names:
        names.insert(0, 'ble_advertising')
    if {'main', 'ble_scales', 'calibrate'} & set(names) and 'scale_protocol' not in names:
        names.insert(0, 'scale_protocol')
    with patch.dict(sys.modules, {
        'machine': machine, 'micropython': micropython, 'bluetooth': bluetooth,
        'time': time,
    }):
        for name in names:
            folder = ROOT / 'firmware' if name in ('main', 'calibrate') else ROOT / 'firmware' / 'lib'
            path = folder / (name + '.py')
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            setattr(hardware, name, module)
        yield hardware


def use_firmware(testcase, *names):
    """Keep a firmware context open until unittest runs its cleanup hooks."""
    context = firmware_modules(*names)
    hardware = context.__enter__()
    testcase.addCleanup(context.__exit__, None, None, None)
    return hardware
