import io
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from tests.support import FakeBLE, hx711_frame, use_firmware


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'main', 'ble_scales', 'hx711')
        self.app = self.env.main
        self.app.time = sys.modules['time']
        self.app.machine = sys.modules['machine']
        self.app.machine.deepsleep = Mock()
        self.app.esp32 = Mock()
        self.app.screen = Mock()
        self.app.DisplayI2C = Mock(return_value=self.app.screen)
        self.app.i2c = Mock()
        self.app.machine.I2C = Mock(return_value=self.app.i2c)
        self.app.vsense = Mock()
        self.app.vsense.read.return_value = 2300
        self.app.machine.ADC = Mock(return_value=self.app.vsense)
        self.app.machine.ADC.ATTN_11DB = 3
        self.app.vsense_switch = self.env.pin(2)
        self.app.reset_button = self.env.pin(15, mode=0, pull=2)
        self.app.sleep_button = self.env.pin(27, mode=0, pull=2)
        self.app.reset_sw = Mock()
        self.app.sleep_sw = Mock()
        self.app.hx = Mock()
        self.app.hx.get_units.return_value = 18
        self.app.hx.last_wait_ms = 0
        self.app.kf = Mock()
        self.app.kf.update_estimate.return_value = 18
        self.app.scales = Mock()
        self.app.scales.needs_restart = False
        self.app.scales.weight_available = True
        self.app.scales.set_weight.return_value = True
        self.app.scales.set_battery_level.return_value = True
        self.app.scales.poll.return_value = True
        self.radio = FakeBLE()
        self.app.ble = self.radio
        self.app.BLE = Mock(return_value=self.radio)
        self.app.BLEScales = self.env.ble_scales.BLEScales
        self.app.show_digit = Mock()
        self.app.show_sprite = Mock()
        for name in ('BATTERY', 'GRAM', 'DOT', 'LOGO'):
            setattr(self.app, name, object())
        self.app.filtered_weight = 18
        self.app.bat_percent = 57
        self.app.battery_estimator = self.env.battery.BatteryEstimator()
        self.app.stability = self.env.oled_status.StabilityTracker(self.env.clock.ticks_diff)
        self.app._battery_valid = True
        self.app._last_battery_attempt = None
        self.app._last_display_attempt = 0
        self.app._last_display_update = None
        self.app._display_ready = True
        self.app._weight_valid = True
        self.app._weight_in_range = True
        self.app._last_ble_attempt = None
        self.app._last_weight_publish = None
        self.app._zero_offset = 1000
        self.app._sensor_ready = True
        self.app._sleep_requested = False
        self.app._tare_requested = False
        self.app._shutting_down = False

    def load_real_adc(self):
        data = self.env.pin(14)
        data.reads.extend(hx711_frame(0) * 2)
        self.app.hx = self.env.hx711.HX711(
            dout=14, pd_sck=13, gain=64, timeout_ms=self.app._HX711_TIMEOUT_MS,
            cancelled=self.app.sleep_requested)
        self.app.hx.set_scale(self.app._CALIBRATION_FACTOR)
        self.app.hx.set_offset(1000)
        self.app.HX711Cancelled = self.env.hx711.HX711Cancelled
        self.assertTrue(self.app.initialize_ble())
        self.assertTrue(self.app.update_ble())
        self.radio.connect(7)
        return data

    def test_delayed_adc_conversion_preserves_ble_and_zero_offset(self):
        data = self.load_real_adc()
        raw_count = round(1000 + 500 * self.app._CALIBRATION_FACTOR)
        data.reads.extend([1] * 400 + hx711_frame(raw_count))
        self.app.kf.update_estimate.return_value = 500
        with redirect_stdout(io.StringIO()) as log:
            self.assertTrue(self.app.update_weight())
        self.assertIn('Load-cell conversion delayed:', log.getvalue())
        self.assertEqual(self.app.hx.last_wait_ms, 400)
        self.assertTrue(self.app._weight_valid)
        self.assertTrue(self.app.update_ble(fresh_weight=True))
        self.assertEqual(self.radio.values[1], b'\x00\x00\xc3\x50')
        self.assertEqual(self.radio.disconnect_calls, [])
        self.assertEqual(self.app._zero_offset, 1000)
        self.assertEqual(self.app.hx.OFFSET, 1000)

    def test_persistent_adc_timeout_still_disconnects_within_a_bounded_wait(self):
        data = self.load_real_adc()
        data.level = 1
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_weight())
        self.assertEqual(self.env.clock.now, 1000)
        self.assertFalse(self.app._weight_valid)
        self.assertFalse(self.app.update_ble())
        self.assertEqual(self.radio.disconnect_calls, [7])
        self.assertEqual(self.radio.values[1], b'')
        self.assertEqual(self.app._zero_offset, 1000)

    def test_rendering_returns_after_one_frame(self):
        self.app.screen.show.side_effect = [None, AssertionError('rendered twice')]
        self.app.display_weight()
        self.app.screen.show.assert_called_once_with()

    def test_weight_graphics_are_centered_on_the_taller_display(self):
        self.app._DISPLAY_HEIGHT = 64
        self.app.display_weight()
        self.app.show_digit.assert_called()
        self.assertTrue(all(args[3] == 17 for args, kwargs in self.app.show_digit.call_args_list))

    def test_sensor_error_is_centered_on_the_taller_display(self):
        self.app._DISPLAY_HEIGHT = 64
        self.app._weight_valid = False
        self.app.display_weight()
        self.app.screen.text.assert_called_once_with('SENSOR ERROR', 0, 28)

    def test_large_readings_use_complete_text_instead_of_clipping_digits_or_sign(self):
        for weight in (10000, -10000, 21474836.45, -21474836.45):
            with self.subTest(weight=weight):
                self.app.screen.reset_mock()
                self.app.show_digit.reset_mock()
                self.app.filtered_weight = weight
                self.app.display_weight()
                label = '{:.2f} g'.format(weight)
                self.app.screen.text.assert_called_once_with(label, 0, 28)
                self.assertLessEqual(len(label) * 8, 128)
                self.app.show_digit.assert_not_called()
                self.app.screen.show.assert_called_once_with()

    def test_half_kilogram_readings_keep_the_existing_large_digits(self):
        for weight in (500, -500):
            with self.subTest(weight=weight):
                self.app.screen.reset_mock()
                self.app.show_digit.reset_mock()
                self.app.filtered_weight = weight
                self.app.display_weight()
                self.app.screen.text.assert_not_called()
                self.app.show_digit.assert_called()

    def test_display_updates_are_limited_to_ten_hz(self):
        self.assertTrue(self.app.update_display())
        self.env.advance(99)
        self.assertFalse(self.app.update_display())
        self.env.advance(1)
        self.assertTrue(self.app.update_display())
        self.assertEqual(self.app.screen.show.call_count, 2)

    def test_display_schedule_handles_tick_wraparound(self):
        self.env.clock.now = self.env.clock.PERIOD - 50
        self.assertTrue(self.app.update_display())
        self.env.advance(100)
        self.assertTrue(self.app.update_display())

    def test_display_failure_is_isolated_and_recovery_uses_backoff(self):
        old_screen = self.app.screen
        old_screen.show.side_effect = OSError('display missing')
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_display())
        self.assertFalse(self.app._display_ready)
        self.env.advance(4999)
        self.assertFalse(self.app.update_display())
        self.app.DisplayI2C.assert_not_called()
        replacement = Mock()
        self.app.DisplayI2C.return_value = replacement
        self.env.advance(1)
        self.assertFalse(self.app.update_display())
        self.assertTrue(self.app._display_ready)
        self.assertIs(self.app.screen, replacement)
        self.env.advance(2000)
        self.assertTrue(self.app.update_display())

    def test_logo_hold_is_two_seconds_and_does_not_block_sensor_battery_or_ble(self):
        self.app._logo_started_ms = 0
        self.assertFalse(self.app.update_display())
        self.app.screen.fill.assert_not_called()
        self.assertTrue(self.app.update_weight())
        self.assertTrue(self.app.update_battery())
        self.assertTrue(self.app.update_ble(fresh_weight=True))
        self.env.clock.now = 1999
        self.assertFalse(self.app.update_display())
        self.env.clock.now = 2000
        self.assertTrue(self.app.update_display())
        self.assertIsNone(self.app._logo_started_ms)
        self.env.clock.now += self.env.clock.PERIOD // 2
        self.app._last_display_update = None
        self.assertTrue(self.app.update_display())

    def test_logo_hold_handles_tick_wraparound_and_sleep_has_priority(self):
        self.app._logo_started_ms = self.env.clock.PERIOD - 500
        self.env.clock.now = self.env.clock.PERIOD - 1
        self.assertFalse(self.app.update_display())
        self.env.clock.now = self.env.clock.PERIOD + 1499
        self.assertFalse(self.app.update_display())
        self.env.clock.now += 1
        self.app._sleep_requested = True
        self.assertFalse(self.app.update_display())
        self.app._sleep_requested = False
        self.assertTrue(self.app.update_display())

    def test_status_rows_show_measured_battery_and_actual_link_state(self):
        self.assertTrue(self.app.update_battery())
        self.app.scales.connected = False
        with patch.object(self.app, 'draw_status_rows') as draw:
            self.app.display_weight()
            args = draw.call_args.args
            self.assertEqual(args[:3], (self.app.screen, 'BLE...', 79))
            self.assertAlmostEqual(args[3], 3963, delta=0.1)
            self.app.scales.connected = True
            self.app.display_weight()
            self.assertEqual(draw.call_args.args[1], 'BLE OK')
            self.env.clock.now += 120000
            self.app.display_weight()
            self.assertIsNone(draw.call_args.args[2])
            self.assertIsNone(draw.call_args.args[3])

    def test_stability_uses_raw_measurements_and_resets_after_tare_or_fault(self):
        for now in range(0, 1001, 200):
            self.env.clock.now = now
            self.assertTrue(self.app.update_weight())
        self.assertTrue(self.app.stability.is_stable(1000))
        self.app._tare_requested = True
        self.assertFalse(self.app.process_requests())
        self.assertFalse(self.app.stability.is_stable(1000))
        for now in range(1200, 2201, 200):
            self.env.clock.now = now
            self.app.update_weight()
        self.assertTrue(self.app.stability.is_stable(2200))
        with redirect_stdout(io.StringIO()):
            self.app.load_cell_failed(OSError('unavailable'))
        self.assertFalse(self.app.stability.is_stable(2200))

    def test_missing_display_can_fail_reinitialization_without_stopping_the_loop(self):
        self.app._display_ready = False
        self.app._last_display_attempt = None
        self.app.DisplayI2C.side_effect = OSError('no OLED')
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_display())
        self.assertFalse(self.app._display_ready)
        self.assertTrue(self.app.update_weight())
        self.assertEqual(self.app.filtered_weight, 18)

    def test_unknown_battery_does_not_show_a_false_low_battery_warning(self):
        self.app._battery_valid = False
        self.app.bat_percent = 0
        self.app.display_weight()
        sprites = [args[1] for args, _ in self.app.show_sprite.call_args_list]
        self.assertNotIn(self.app.BATTERY, sprites)

    def test_battery_refreshes_after_thirty_seconds(self):
        self.assertTrue(self.app.update_battery())
        self.assertTrue(self.app.update_ble())
        self.assertEqual(self.app.bat_percent, 79)
        self.assertEqual(self.app.vsense_switch.writes, [1, 0])
        self.assertEqual(self.app.vsense.read.call_count, 17)
        self.env.clock.now += 29999
        self.assertFalse(self.app.update_battery())
        self.app.vsense.read.return_value = 1900
        self.env.clock.now += 1
        self.assertTrue(self.app.update_battery())
        self.assertTrue(self.app.update_ble())
        self.assertEqual(self.app.bat_percent, 1)
        self.assertEqual(self.app.vsense.read.call_count, 34)
        self.assertEqual(self.app.scales.set_battery_level.call_count, 2)
        self.assertEqual(self.app.vsense_switch.level, 0)

    def test_battery_schedule_handles_tick_wraparound(self):
        self.env.clock.now = self.env.clock.PERIOD - 10
        self.assertTrue(self.app.update_battery())
        self.env.clock.now += 30000
        self.assertTrue(self.app.update_battery())

    def test_adc_read_failure_preserves_last_good_battery_and_disables_sensing(self):
        self.app.vsense.read.side_effect = OSError('ADC unavailable')
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_battery())
        self.assertEqual(self.app.bat_percent, 57)
        self.assertEqual(self.app.vsense_switch.level, 0)
        self.app.scales.set_battery_level.assert_not_called()
        self.assertFalse(self.app.update_battery())

    def test_disconnected_battery_divider_is_not_published_as_empty(self):
        self.app.vsense.read.return_value = 0
        self.app._battery_valid = False
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_battery())
        self.assertFalse(self.app._battery_valid)
        self.assertEqual(self.app.bat_percent, 57)
        self.assertEqual(self.app.vsense_switch.level, 0)

    def test_battery_sampling_discards_the_first_conversion_and_outliers(self):
        self.app.vsense.read.side_effect = [100, 0, 4095] + [2300] * 14
        self.assertTrue(self.app.update_battery())
        self.assertEqual(self.app.bat_percent, 79)
        self.assertEqual(self.app.vsense.read.call_count, 17)
        self.assertAlmostEqual(self.app.battery_estimator.voltage_mv, 3963, delta=0.1)
        self.assertEqual(self.app.vsense_switch.level, 0)

    def test_battery_adc_can_recover_after_constructor_failure(self):
        self.app.vsense = None
        adc = Mock()
        adc.read.return_value = 2300
        self.app.machine.ADC.side_effect = [OSError('ADC unavailable'), adc]
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_battery())
        self.env.clock.now += 30000
        self.assertTrue(self.app.update_battery())
        self.assertEqual(self.app.bat_percent, 79)
        adc.atten.assert_called_once_with(3)

    def test_sleep_during_battery_settling_turns_sensing_off_without_reading(self):
        sleep_ms = self.env.clock.sleep_ms

        def request_sleep(duration):
            sleep_ms(duration)
            self.app.sleep_callback(None)

        with patch.object(self.app.time, 'sleep_ms', side_effect=request_sleep):
            self.assertFalse(self.app.update_battery())
        self.assertEqual(self.app.vsense_switch.level, 0)
        self.app.vsense.read.assert_not_called()
        self.app.scales.set_battery_level.assert_not_called()

    def test_sleep_during_battery_samples_cancels_and_keeps_the_previous_estimate(self):
        sleep_ms = self.env.clock.sleep_ms

        def request_sleep(duration):
            sleep_ms(duration)
            if duration == 1:
                self.app.sleep_callback(None)

        with patch.object(self.app.time, 'sleep_ms', side_effect=request_sleep):
            self.assertFalse(self.app.update_battery())
        self.assertEqual(self.app.vsense.read.call_count, 2)
        self.assertEqual(self.app.vsense_switch.level, 0)
        self.assertEqual(self.app.bat_percent, 57)
        self.assertIsNone(self.app.battery_estimator.voltage_mv)

    def test_battery_publication_error_does_not_lose_the_valid_adc_reading(self):
        self.app.scales.set_battery_level.side_effect = OSError('BLE unavailable')
        self.assertTrue(self.app.update_battery())
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_ble())
        self.assertEqual(self.app.bat_percent, 79)
        self.assertTrue(self.app._battery_valid)
        self.assertEqual(self.app.vsense_switch.level, 0)

    def test_oled_shutdown_error_does_not_prevent_sensor_cleanup_or_sleep(self):
        self.app.screen.poweroff.side_effect = OSError('OLED missing')
        self.app.vsense_switch.on()
        with redirect_stdout(io.StringIO()):
            self.app.enter_sleep()
        self.app.hx.power_down.assert_called_once_with()
        self.app.machine.deepsleep.assert_called_once_with()
        self.assertEqual(self.app.vsense_switch.level, 0)
        self.app.reset_sw.callback.assert_called_once_with(None)
        self.app.sleep_sw.callback.assert_called_once_with(None)

    def test_sleep_holds_the_clock_high_before_entering_deep_sleep(self):
        def check_sleep():
            clock = self.env.pin(13)
            self.assertEqual(clock.level, 1)
            self.assertTrue(clock.held)
            self.assertGreaterEqual(self.env.clock.now, 1)
            clock.value(0)
            self.assertEqual(clock.level, 1)
        self.app.machine.deepsleep.side_effect = check_sleep
        self.app.enter_sleep()
        self.app.machine.deepsleep.assert_called_once_with()

    def test_sleep_holds_the_clock_when_the_adc_is_missing(self):
        self.app.hx = None
        self.app.enter_sleep()
        self.assertTrue(self.env.pin(13).held)
        self.assertEqual(self.env.pin(13).level, 1)
        self.app.machine.deepsleep.assert_called_once_with()

    def test_sleep_holds_the_clock_when_driver_power_down_fails(self):
        self.app.hx.power_down.side_effect = OSError('driver failure')
        with redirect_stdout(io.StringIO()):
            self.app.enter_sleep()
        self.assertTrue(self.env.pin(13).held)
        self.assertEqual(self.env.pin(13).level, 1)
        self.app.machine.deepsleep.assert_called_once_with()

    def test_hold_failure_is_reported_without_skipping_other_sleep_cleanup(self):
        clock = self.env.pin(13)
        initialize = clock.init

        def fail_hold(*args, **kwargs):
            if kwargs.get('pull') == clock.PULL_HOLD:
                raise OSError('hold unavailable')
            return initialize(*args, **kwargs)

        with patch.object(clock, 'init', side_effect=fail_hold):
            with redirect_stdout(io.StringIO()) as log:
                self.app.enter_sleep()
        self.assertIn('Shutdown cleanup failed: load cell', log.getvalue())
        self.app.screen.poweroff.assert_called_once_with()
        self.assertEqual(self.app.vsense_switch.level, 0)
        self.app.esp32.wake_on_ext0.assert_called_once()
        self.app.machine.deepsleep.assert_called_once_with()

    def test_failed_adc_power_down_falls_back_to_driving_the_clock_high(self):
        self.app.hx.power_down.side_effect = OSError('driver failure')
        with redirect_stdout(io.StringIO()):
            self.app.enter_sleep()
        self.assertEqual(self.env.pins[13].level, 1)
        self.app.machine.deepsleep.assert_called_once_with()

    def test_battery_switch_off_failure_falls_back_to_gpio_low(self):
        self.app.vsense_switch.on()
        with patch.object(self.app.vsense_switch, 'off', side_effect=OSError('switch failure')):
            with redirect_stdout(io.StringIO()):
                self.app.enter_sleep()
        self.assertEqual(self.app.vsense_switch.level, 0)
        self.app.machine.deepsleep.assert_called_once_with()

    def test_failed_button_cleanup_does_not_skip_other_cleanup(self):
        self.app.reset_sw.callback.side_effect = OSError('timer failure')
        with redirect_stdout(io.StringIO()):
            self.app.enter_sleep()
        self.app.sleep_sw.callback.assert_called_once_with(None)
        self.app.screen.poweroff.assert_called_once_with()
        self.app.machine.deepsleep.assert_called_once_with()

    def test_sleep_without_a_display_or_adc_still_configures_wake(self):
        self.app.screen = None
        self.app.hx = None
        self.app.enter_sleep()
        self.assertEqual(self.env.pins[13].level, 1)
        self.app.esp32.wake_on_ext0.assert_called_once_with(
            pin=self.app.reset_button, level=self.app.esp32.WAKEUP_ANY_HIGH)
        self.assertIsNone(self.app.sleep_button.pull)
        self.app.machine.deepsleep.assert_called_once_with()

    def test_partially_initialized_oled_still_gets_a_power_off_command(self):
        self.app.screen = None
        self.app.enter_sleep()
        self.app.i2c.writeto.assert_called_once_with(0x3C, b'\x80\xae')
        self.app.machine.deepsleep.assert_called_once_with()

    def test_failed_wake_configuration_does_not_enter_unwakeable_sleep(self):
        self.app.esp32.wake_on_ext0.side_effect = OSError('wake setup failed')
        with self.assertRaises(OSError):
            self.app.enter_sleep()
        self.app.machine.deepsleep.assert_not_called()

    def test_no_hardware_updates_run_after_shutdown(self):
        self.app.enter_sleep()
        self.app.screen.reset_mock()
        self.app.hx.reset_mock()
        self.app.vsense.reset_mock()
        self.assertFalse(self.app.update_display())
        self.assertFalse(self.app.update_battery())
        self.assertFalse(self.app.update_weight())
        self.assertFalse(self.app.initialize_load_cell())
        self.app.screen.show.assert_not_called()
        self.app.hx.get_units.assert_not_called()
        self.app.vsense.read.assert_not_called()

    def test_main_services_sleep_before_any_more_display_or_battery_io(self):
        driver = self.app.scales
        def request_sleep(times):
            self.app.sleep_callback(None)
            return 18

        self.app.hx.get_units.side_effect = request_sleep
        with patch.object(self.app, 'initialize_hardware'):
            self.app.main()
        self.app.screen.show.assert_not_called()
        self.app.vsense.read.assert_not_called()
        driver.set_weight.assert_not_called()
        self.app.machine.deepsleep.assert_called_once_with()

    def test_tare_during_render_does_not_publish_a_pre_tare_weight(self):
        driver = self.app.scales
        self.app._last_battery_attempt = 0
        self.app.hx.OFFSET = 1000

        def sample(times):
            self.env.clock.now += 101
            return 18

        def finish_tare(times):
            self.app.sleep_callback(None)

        self.app.hx.get_units.side_effect = sample
        self.app.hx.tare.side_effect = finish_tare
        self.app.screen.show.side_effect = lambda: self.app.reset_callback(None)
        self.app.scales.set_weight.side_effect = AssertionError('published pre-tare reading')
        with patch.object(self.app, 'initialize_hardware'):
            self.app.main()
        driver.set_weight.assert_not_called()
        self.app.hx.tare.assert_called_once_with(times=3)
        self.app.machine.deepsleep.assert_called_once_with()

    def test_raw_out_of_range_weight_is_rejected_even_if_filter_lags_within_range(self):
        self.app.hx.get_units.return_value = 21474837
        self.app.kf.update_estimate.return_value = 250
        self.assertTrue(self.app.update_weight())
        self.assertFalse(self.app._weight_in_range)
        self.app.display_weight()
        self.app.screen.text.assert_called_once_with('OUT OF RANGE', 0, 28)
        self.assertFalse(self.app.update_ble(fresh_weight=True))
        self.app.scales.invalidate_weight.assert_called_once_with()
        self.app.scales.set_weight.assert_not_called()

    def test_measurements_beyond_the_old_limit_reach_ble_without_retaring(self):
        self.assertTrue(self.app.initialize_ble())
        # Clients can connect only after the first valid weight starts advertising.
        self.assertTrue(self.app.update_ble())
        self.radio.connect(7)
        for weight in (500, 2000, -500, -2000):
            with self.subTest(weight=weight):
                self.app.hx.get_units.return_value = weight
                self.app.kf.update_estimate.return_value = weight
                self.env.advance(101)
                self.assertTrue(self.app.update_weight())
                self.assertTrue(self.app._weight_in_range)
                self.assertTrue(self.app.update_display())
                self.assertTrue(self.app.update_ble(fresh_weight=True))
                payload = self.radio.values[1]
                self.assertEqual(len(payload), 4)
                self.assertEqual(int.from_bytes(payload, 'big', signed=True) / 100, weight)
        self.assertEqual(self.radio.disconnect_calls, [])
        self.app.hx.tare.assert_not_called()
        self.assertEqual(self.app._zero_offset, 1000)

    def test_nonfinite_sensor_data_does_not_poison_the_filter(self):
        for value in (float('nan'), float('inf'), None):
            with self.subTest(value=value):
                self.app._sensor_ready = True
                self.app.hx.get_units.return_value = value
                with redirect_stdout(io.StringIO()):
                    self.assertFalse(self.app.update_weight())
                self.assertFalse(self.app._weight_valid)
                self.app.kf.update_estimate.assert_not_called()

    def test_ble_startup_failure_does_not_stop_local_weighing(self):
        self.app.scales = None
        self.app.BLE.side_effect = OSError('radio unavailable')
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.app.update_ble(fresh_weight=True))
        self.assertTrue(self.app.update_weight())
        self.assertTrue(self.app.update_display())

    def test_ble_restart_uses_backoff_and_restores_cached_measurements(self):
        self.app.scales = None
        self.app._last_ble_attempt = 0
        self.env.advance(4999)
        self.assertFalse(self.app.update_ble())
        self.app.BLE.assert_not_called()
        self.env.advance(1)
        self.assertTrue(self.app.update_ble())
        self.app.BLE.assert_called_once_with()
        self.assertEqual(self.radio.values[1], b'\x00\x00\x07\x08')
        self.assertEqual(self.radio.values[2], b'\x39')
        self.assertEqual(self.radio.advertisements[-1][0], 500000)
        self.app.hx.tare.assert_not_called()

    def test_notification_failure_does_not_force_a_stack_restart(self):
        driver = self.app.scales
        driver.set_weight.return_value = False
        self.assertFalse(self.app.update_ble(fresh_weight=True))
        self.assertIs(self.app.scales, driver)
        driver.close.assert_not_called()
        self.env.advance(101)
        driver.set_weight.return_value = True
        self.assertTrue(self.app.update_ble(fresh_weight=True))
        self.assertEqual(driver.set_weight.call_count, 2)

    def test_local_gatt_failure_is_restarted_without_changing_tare(self):
        self.assertTrue(self.app.initialize_ble())
        with patch.object(self.radio, 'gatts_write', side_effect=OSError('GATT failure')):
            with redirect_stdout(io.StringIO()):
                self.assertFalse(self.app.update_ble(fresh_weight=True))
        self.assertIsNone(self.app.scales)
        self.assertEqual(self.app._zero_offset, 1000)
        self.env.advance(5000)
        self.assertTrue(self.app.update_ble())
        self.app.hx.tare.assert_not_called()

    def test_sensor_failure_invalidates_the_bluetooth_reading(self):
        self.app._weight_valid = False
        self.assertFalse(self.app.update_ble())
        self.app.scales.invalidate_weight.assert_called_once_with()
        self.app.scales.set_weight.assert_not_called()

    def test_ble_servicing_stops_after_shutdown(self):
        driver = self.app.scales
        self.app.enter_sleep()
        driver.close.assert_called_once_with(deactivate=False)
        self.app.BLE.reset_mock()
        self.assertFalse(self.app.update_ble(fresh_weight=True))
        self.app.BLE.assert_not_called()

    def test_ble_recovery_backoff_handles_tick_wraparound(self):
        self.app.scales = None
        self.env.clock.now = self.env.clock.PERIOD - 2500
        self.app._last_ble_attempt = self.env.clock.ticks_ms()
        self.env.advance(5000)
        self.assertTrue(self.app.update_ble())
        self.app.BLE.assert_called_once_with()
