import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tests.support import hx711_frame as frame, use_firmware


class HX711Tests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'hx711')
        self.data = self.env.pin(14)
        self.data.reads.extend(frame(0) + frame(0))
        with redirect_stdout(io.StringIO()):
            self.hx = self.env.hx711.HX711(dout=14, pd_sck=13, gain=64)
        self.clock = self.env.pin(13)

    def feed(self, *values, gain_pulses=3):
        for value in values:
            self.data.reads.extend(frame(value, gain_pulses))

    def test_constructor_selects_gain_and_consumes_initial_readings(self):
        self.assertEqual(self.hx.GAIN, 3)
        self.assertEqual(sum(self.clock.writes), 54)
        self.assertFalse(self.data.reads)
        self.assertFalse(self.clock.level)

    def test_constructor_releases_a_clock_held_high_after_deep_sleep(self):
        self.clock.value(1)
        self.clock.init(pull=self.clock.PULL_HOLD)
        self.clock.value(0)
        self.assertEqual(self.clock.level, 1)
        self.feed(0, 0)
        self.env.hx711.HX711(dout=14, pd_sck=13, gain=64)
        self.assertFalse(self.clock.held)
        self.assertEqual(self.clock.level, 0)
        self.assertFalse(self.data.reads)

    def test_power_up_releases_a_clock_hold_before_driving_it_low(self):
        self.clock.value(1)
        self.clock.init(pull=self.clock.PULL_HOLD)
        self.hx.power_up()
        self.assertFalse(self.clock.held)
        self.assertEqual(self.clock.level, 0)

    def test_reads_full_signed_24_bit_range(self):
        for value in (0, 1, 0x7FFFFF, -1, -0x800000):
            with self.subTest(value=value):
                self.feed(value)
                self.assertEqual(self.hx.read(), value)
                self.assertFalse(self.data.reads)

    def test_gain_changes_generate_correct_clock_counts(self):
        for gain, extra in ((128, 1), (32, 2), (64, 3)):
            with self.subTest(gain=gain):
                self.clock.writes.clear()
                self.feed(0, 0, gain_pulses=extra)
                with redirect_stdout(io.StringIO()):
                    self.hx.set_gain(gain)
                self.assertEqual(sum(self.clock.writes), 2 * (24 + extra))
                self.assertFalse(self.data.reads)

    def test_waits_for_ready_before_clocking_data(self):
        self.data.reads.extend([1, 1] + frame(123))
        self.assertEqual(self.hx.read(), 123)
        self.assertEqual(self.env.clock.now, 2)
        self.assertTrue(self.env.irq_enabled)

    def test_average_preserves_fractional_raw_counts(self):
        self.feed(100, 101, 103)
        self.assertAlmostEqual(self.hx.read_average(3), 101 + 1 / 3)

    def test_startup_tare_averages_fifteen_samples(self):
        self.feed(*range(1000, 1030, 2))
        self.hx.tare()
        self.assertEqual(self.hx.OFFSET, 1014)
        self.assertFalse(self.data.reads)

    def test_three_sample_tare_and_calibration_produce_known_weight(self):
        self.feed(998, 1000, 1002, 393705)
        self.hx.tare(times=3)
        self.hx.set_scale(1963.525)
        self.assertAlmostEqual(self.hx.get_units(times=1), 200.0)

    def test_removing_weight_can_produce_a_negative_reading(self):
        self.hx.set_offset(1000)
        self.hx.set_scale(100)
        self.feed(800)
        self.assertEqual(self.hx.get_units(times=1), -2)

    def test_power_down_and_up_leave_clock_at_expected_levels(self):
        self.clock.writes.clear()
        self.hx.power_down()
        self.hx.power_up()
        self.assertEqual(self.clock.writes, [0, 1, 0])

    def test_not_ready_times_out_without_clocking_data(self):
        self.data.level = 1
        self.clock.writes.clear()
        with self.assertRaises(self.env.hx711.HX711Timeout):
            self.hx.read()
        self.assertEqual(self.env.clock.now, 1000)
        self.assertEqual(self.clock.writes, [])
        self.assertTrue(self.env.irq_enabled)

    def test_late_conversion_completes_without_being_declared_a_failed_sensor(self):
        self.data.reads.extend([1] * 400 + frame(123))
        self.assertEqual(self.hx.read(), 123)
        self.assertEqual(self.env.clock.now, 400)
        self.assertEqual(self.hx.last_wait_ms, 400)

    def test_timeout_handles_ticks_wrapping(self):
        self.env.clock.now = self.env.clock.PERIOD - 10
        start = self.env.clock.now
        self.data.level = 1
        with self.assertRaises(self.env.hx711.HX711Timeout):
            self.hx.read(timeout_ms=25)
        self.assertEqual(self.env.clock.now - start, 25)

    def test_initialization_allows_slow_startup_and_gain_settling(self):
        self.data.reads.extend([1] * 500 + frame(0) + [1] * 500 + frame(0))
        with redirect_stdout(io.StringIO()):
            self.env.hx711.HX711(dout=14, pd_sck=13, gain=64)
        self.assertEqual(self.env.clock.now, 1000)
        self.assertFalse(self.data.reads)

    def test_missing_adc_during_construction_has_a_bounded_wait(self):
        self.data.level = 1
        with self.assertRaises(self.env.hx711.HX711Timeout):
            self.env.hx711.HX711(dout=14, pd_sck=13, gain=64)
        self.assertEqual(self.env.clock.now, 1000)

    def test_failed_tare_preserves_the_existing_offset(self):
        self.hx.set_offset(1234)
        self.feed(10)
        self.data.level = 1
        with self.assertRaises(self.env.hx711.HX711Timeout):
            self.hx.tare(times=3)
        self.assertEqual(self.hx.OFFSET, 1234)

    def test_sleep_request_can_cancel_a_wait_before_the_timeout(self):
        pending = [False]
        self.hx.cancelled = lambda: pending[0]
        self.data.level = 1
        sleep = self.env.hx711.sleep_ms

        def request_sleep(milliseconds):
            sleep(milliseconds)
            if self.env.clock.now >= 3:
                pending[0] = True

        with patch.object(self.env.hx711, 'sleep_ms', side_effect=request_sleep):
            with self.assertRaises(self.env.hx711.HX711Cancelled):
                self.hx.read()
        self.assertEqual(self.env.clock.now, 3)
        self.assertFalse(self.clock.level)

    def test_disconnected_data_input_is_biased_toward_not_ready(self):
        self.assertEqual(self.data.pull, self.env.hx711.Pin.PULL_UP)

    def test_invalid_waits_and_sample_counts_are_rejected(self):
        for value in (0, -1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.hx.read(timeout_ms=value)
                with self.assertRaises(ValueError):
                    self.hx.read_average(times=value)
                with self.assertRaises(ValueError):
                    self.env.hx711.HX711(14, 13, timeout_ms=value)
                with self.assertRaises(ValueError):
                    self.env.hx711.HX711(14, 13, startup_timeout_ms=value)
