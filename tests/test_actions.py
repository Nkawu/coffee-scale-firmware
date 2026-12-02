import io
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from tests.support import hx711_frame, use_firmware


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'main', 'hx711', 'filtering')
        self.app = self.env.main
        self.app.time = sys.modules['time']
        self.app.HX711 = self.env.hx711.HX711
        self.app.HX711Cancelled = self.env.hx711.HX711Cancelled
        self.app.hx = Mock()
        self.app.hx.OFFSET = 1000
        self.app.hx.get_units.return_value = 18
        self.app.hx.last_wait_ms = 0
        self.app.kf = self.env.filtering.KalmanFilter(0.03, q=0.1)
        self.app.kf.last_estimate = 18
        self.app.scales = Mock()
        self.app.screen = Mock()
        self.app.i2c = None
        self.app.reset_button = Mock()
        self.app.sleep_button = Mock()
        self.app.reset_sw = Mock()
        self.app.sleep_sw = Mock()
        self.app.vsense_switch = Mock()
        self.app.esp32 = Mock()
        self.app.machine = Mock()
        self.app.filtered_weight = 18
        self.app._tare_requested = False
        self.app._sleep_requested = False
        self.app._sensor_ready = True
        self.app._weight_valid = True
        self.app._weight_in_range = True
        self.app._zero_offset = 1000
        self.app._last_sensor_attempt = 0
        self.app._shutting_down = False
        self.app._display_ready = True
        self.app._battery_valid = False

    def test_tare_callback_only_requests_an_action(self):
        self.app.reset_callback(None)
        self.assertTrue(self.app._tare_requested)
        self.app.hx.tare.assert_not_called()
        self.assertEqual(self.app.kf.last_estimate, 18)

    def test_sleep_callback_does_not_touch_hardware(self):
        self.app.sleep_callback(None)
        self.assertTrue(self.app._sleep_requested)
        self.app.hx.power_down.assert_not_called()
        self.app.screen.poweroff.assert_not_called()
        self.app.machine.deepsleep.assert_not_called()

    def test_tare_is_performed_at_the_main_loop_boundary(self):
        self.app.reset_callback(None)
        self.assertFalse(self.app.process_requests())
        self.app.hx.tare.assert_called_once_with(times=3)
        self.assertFalse(self.app._tare_requested)
        self.assertEqual(self.app.filtered_weight, 0)
        self.assertEqual(self.app.kf.last_estimate, 0)
        self.assertEqual(self.app._zero_offset, 1000)

    def test_sleep_takes_priority_over_tare(self):
        self.app.reset_callback(None)
        self.app.sleep_callback(None)
        with patch.object(self.app, 'enter_sleep') as sleep:
            self.assertTrue(self.app.process_requests())
        sleep.assert_called_once_with()
        self.app.hx.tare.assert_not_called()

    def test_tare_callback_cannot_insert_clocks_into_an_active_read(self):
        data = self.env.pin(14)
        data.reads.extend(hx711_frame(0) + hx711_frame(0))
        self.app.hx = self.env.hx711.HX711(dout=14, pd_sck=13, gain=64)
        self.app._zero_offset = 0
        clock = self.env.pin(13)
        clock.writes.clear()
        data.reads.extend(hx711_frame(1234) + hx711_frame(1000) * 3)
        delivered = [False]
        restore = self.env.hx711.enable_irq

        def deliver_tare(previous):
            restore(previous)
            if not delivered[0] and sum(clock.writes) == 5:
                delivered[0] = True
                self.app.reset_callback(None)

        with patch.object(self.env.hx711, 'enable_irq', side_effect=deliver_tare):
            reading = self.app.hx.read()
        self.assertEqual(sum(clock.writes), 27)
        self.assertEqual(reading, 1234)
        self.assertEqual(self.app.hx.OFFSET, 0)
        self.assertTrue(self.app._tare_requested)
        self.app.process_requests()
        self.assertEqual(sum(clock.writes), 108)
        self.assertEqual(self.app.hx.OFFSET, 1000)

    def test_sleep_request_finishes_the_clock_frame_before_sleeping(self):
        data = self.env.pin(14)
        data.reads.extend(hx711_frame(0) * 2)
        self.app.hx = self.env.hx711.HX711(
            dout=14, pd_sck=13, gain=64, cancelled=self.app.sleep_requested)
        clock = self.env.pin(13)
        clock.writes.clear()
        data.reads.extend(hx711_frame(1234))
        delivered = [False]
        restore = self.env.hx711.enable_irq

        def deliver_sleep(previous):
            restore(previous)
            if not delivered[0] and sum(clock.writes) == 5:
                delivered[0] = True
                self.app.sleep_callback(None)

        with patch.object(self.app, 'enter_sleep') as sleep:
            with patch.object(self.env.hx711, 'enable_irq', side_effect=deliver_sleep):
                self.assertEqual(self.app.hx.read(), 1234)
            self.assertEqual(sum(clock.writes), 27)
            self.assertFalse(clock.level)
            sleep.assert_not_called()
            self.assertTrue(self.app.process_requests())
        sleep.assert_called_once_with()

    def test_manual_tare_can_request_recovery_before_the_backoff_expires(self):
        self.app._sensor_ready = False
        recovered = Mock()
        recovered.OFFSET = 2000
        recovered.get_units.return_value = 18
        self.app.reset_callback(None)
        with patch.object(self.app, 'HX711', return_value=recovered) as constructor:
            self.assertFalse(self.app.process_requests())
        constructor.assert_called_once()
        recovered.set_offset.assert_called_once_with(1000)
        recovered.tare.assert_called_once_with(times=3)
        self.assertEqual(self.app._zero_offset, 2000)

    def test_a_new_tare_request_during_tare_is_not_lost(self):
        self.app.hx.tare.side_effect = lambda times: self.app.reset_callback(None)
        self.app.reset_callback(None)
        self.app.process_requests()
        self.assertTrue(self.app._tare_requested)

    def test_cancelled_tare_leaves_sleep_pending(self):
        def request_sleep(times):
            self.app.sleep_callback(None)
            raise self.app.HX711Cancelled('sleep')

        self.app.hx.tare.side_effect = request_sleep
        self.app.reset_callback(None)
        self.app.process_requests()
        self.assertTrue(self.app._sleep_requested)
        self.assertEqual(self.app._zero_offset, 1000)
        with patch.object(self.app, 'enter_sleep') as sleep:
            self.assertTrue(self.app.process_requests())
        sleep.assert_called_once_with()

    def test_failed_read_marks_the_weight_invalid_without_publishing_zero(self):
        self.app.hx.get_units.side_effect = self.env.hx711.HX711Timeout('not ready')
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_weight())
        self.assertFalse(self.app._sensor_ready)
        self.assertFalse(self.app._weight_valid)
        self.assertEqual(self.app.filtered_weight, 18)
        self.app.scales.set_weight.assert_not_called()

    def test_failed_tare_keeps_the_previous_zero_offset(self):
        self.app.hx.tare.side_effect = self.env.hx711.HX711Timeout('not ready')
        self.app.reset_callback(None)
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.process_requests())
        self.assertFalse(self.app._weight_valid)
        self.assertFalse(self.app._sensor_ready)
        self.assertEqual(self.app._zero_offset, 1000)

    def test_recovery_waits_for_backoff_and_preserves_zero_with_a_load_present(self):
        self.app._sensor_ready = False
        recovered = Mock()
        recovered.get_units.return_value = 18
        with patch.object(self.app, 'HX711', return_value=recovered) as constructor:
            self.env.advance(1999)
            self.assertFalse(self.app.update_weight())
            constructor.assert_not_called()
            self.env.advance(1)
            self.assertFalse(self.app.update_weight())
        constructor.assert_called_once()
        recovered.set_offset.assert_called_once_with(1000)
        recovered.tare.assert_not_called()
        self.assertTrue(self.app._sensor_ready)
        self.assertTrue(self.app._weight_valid)
        self.assertEqual(self.app.filtered_weight, 18)

    def test_failed_recovery_restarts_backoff(self):
        self.app._sensor_ready = False
        self.env.advance(2000)
        with patch.object(self.app, 'HX711', side_effect=OSError('missing')) as constructor:
            with redirect_stdout(io.StringIO()):
                self.assertFalse(self.app.update_weight())
                self.env.advance(1999)
                self.assertFalse(self.app.update_weight())
                self.assertEqual(constructor.call_count, 1)
                self.env.advance(1)
                self.assertFalse(self.app.update_weight())
                self.assertEqual(constructor.call_count, 2)

    def test_recovery_backoff_handles_ticks_wrapping(self):
        self.app._sensor_ready = False
        self.env.clock.now = self.env.clock.PERIOD - 1000
        self.app._last_sensor_attempt = self.env.clock.ticks_ms()
        self.env.advance(2000)
        with patch.object(self.app, 'initialize_load_cell', return_value=False) as initialize:
            self.assertFalse(self.app.update_weight())
        initialize.assert_called_once_with()

    def test_sleep_is_serviced_even_when_the_load_cell_is_unavailable(self):
        self.app._sensor_ready = False
        self.app.sleep_callback(None)
        with patch.object(self.app, 'enter_sleep') as sleep:
            self.assertTrue(self.app.process_requests())
        sleep.assert_called_once_with()

    def test_tare_arriving_during_a_read_discards_the_pre_tare_sample(self):
        def request_tare(times):
            self.app.reset_callback(None)
            return 25

        self.app.hx.get_units.side_effect = request_tare
        self.assertFalse(self.app.update_weight())
        self.assertEqual(self.app.filtered_weight, 18)
        self.assertTrue(self.app._tare_requested)

    def test_invalid_reading_is_displayed_as_a_sensor_error(self):
        class StopFrame(Exception):
            pass

        self.app._weight_valid = False
        self.app.screen.show.side_effect = StopFrame
        with self.assertRaises(StopFrame):
            self.app.display_weight()
        self.app.screen.text.assert_called_once_with('SENSOR ERROR', 0, 28)

    def test_sleep_after_failed_construction_still_drives_adc_power_down(self):
        self.app.hx = None
        self.app.machine = sys.modules['machine']
        self.app.machine.deepsleep = Mock()
        self.app.enter_sleep()
        self.assertEqual(self.env.pins[13].level, 1)
        self.app.machine.deepsleep.assert_called_once_with()
