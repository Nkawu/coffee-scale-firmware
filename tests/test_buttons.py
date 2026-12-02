import unittest
from unittest.mock import patch

from tests.support import use_firmware


class ButtonTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'debounce')
        self.pin = self.env.pin(15)
        self.calls = []
        self.switch = self.env.debounce.DebouncedSwitch(
            self.pin, self.calls.append, arg='tare', tid=0)

    def test_press_is_debounced_and_callback_is_deferred(self):
        self.pin.edge(1)
        self.env.advance(49)
        self.assertEqual(self.calls, [])
        self.env.advance(1)
        self.assertEqual(self.calls, [])
        self.assertIsNotNone(self.pin.handler)
        self.env.run_scheduled()
        self.assertEqual(self.calls, ['tare'])

    def test_short_press_is_rejected_by_long_press_delay(self):
        self.switch.delay = 1000
        self.pin.edge(1)
        self.env.advance(50)
        self.pin.edge(0)
        self.env.advance(950)
        self.env.run_scheduled()
        self.assertEqual(self.calls, [])
        self.assertIsNotNone(self.pin.handler)

    def test_separate_timers_allow_overlapping_button_presses(self):
        sleep_pin = self.env.pin(27)
        sleep_switch = self.env.debounce.DebouncedSwitch(
            sleep_pin, self.calls.append, arg='sleep', delay=1000, tid=1)
        self.pin.edge(1)
        sleep_pin.edge(1)
        self.env.advance(50)
        self.env.run_scheduled()
        self.assertEqual(self.calls, ['tare'])
        self.env.advance(950)
        self.env.run_scheduled()
        self.assertEqual(self.calls, ['tare', 'sleep'])
        self.assertIsNot(self.switch.tim, sleep_switch.tim)
        self.assertIsNotNone(self.pin.handler)
        self.assertIsNotNone(sleep_pin.handler)

    def test_callback_can_be_disabled(self):
        self.switch.callback(None)
        self.pin.edge(1)
        self.env.advance(1000)
        self.env.run_scheduled()
        self.assertEqual(self.calls, [])

    def test_timer_id_must_be_explicit(self):
        with self.assertRaises(ValueError):
            self.env.debounce.DebouncedSwitch(self.pin, self.calls.append)

    def test_debounce_timer_is_one_shot(self):
        self.pin.edge(1)
        self.assertEqual(self.switch.tim.mode, 0)

    def test_scheduler_failure_does_not_leave_the_button_disabled(self):
        self.pin.edge(1)
        with patch.object(self.env.debounce.micropython, 'schedule',
                          side_effect=RuntimeError('scheduler full')):
            with self.assertRaises(RuntimeError):
                self.env.advance(50)
        self.assertIsNotNone(self.pin.handler)
        self.pin.edge(1)
        self.env.advance(50)
        self.env.run_scheduled()
        self.assertEqual(self.calls, ['tare'])

    def test_timer_start_failure_restores_the_button_irq(self):
        with patch.object(self.switch.tim, 'init', side_effect=OSError('timer failed')):
            with self.assertRaises(OSError):
                self.pin.edge(1)
        self.assertIsNotNone(self.pin.handler)
