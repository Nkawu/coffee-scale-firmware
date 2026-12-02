import builtins
import importlib.util
import io
import sys
import types
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, call, patch

from tests.support import ROOT, use_firmware


class ImportSafetyTests(unittest.TestCase):
    def test_import_does_not_load_hardware_or_start_the_application(self):
        real_import = builtins.__import__
        hardware_modules = {'esp32', 'machine', '_thread', 'bluetooth', 'art',
                            'ble_scales', 'debounce', 'filtering', 'hx711', 'ssd1306', 'sh1107'}

        def guarded_import(name, *args, **kwargs):
            if name in hardware_modules:
                raise AssertionError('Hardware dependency imported during main import: ' + name)
            return real_import(name, *args, **kwargs)

        micropython = types.ModuleType('micropython')
        micropython.const = lambda value: value
        spec = importlib.util.spec_from_file_location(
            'coffee_scale_import_probe', ROOT / 'firmware' / 'main.py')
        app = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'micropython': micropython}):
            with patch.object(sys, 'path', [str(ROOT / 'firmware' / 'lib')] + sys.path):
                with patch('builtins.__import__', side_effect=guarded_import):
                    spec.loader.exec_module(app)
        self.assertTrue(callable(app.main))
        self.assertNotIn('screen', app.__dict__)
        self.assertNotIn('hx', app.__dict__)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'hx711', 'debounce', 'ble_scales', 'filtering', 'main')
        self.app = self.env.main
        self.steps = []
        self.display = Mock()
        self.hx = Mock()
        self.hx.OFFSET = 1000
        self.hx.get_units.return_value = 12.5
        self.hx.tare.side_effect = lambda: self.steps.append('tare')
        self.radio = object()
        self.scales = Mock()
        self.scales.needs_restart = False
        self.scales.weight_available = False
        self.scales.set_weight.return_value = True
        self.scales.set_battery_level.return_value = True
        self.scales.poll.return_value = True
        self.bus = object()
        self.adc = Mock()
        self.adc.read.return_value = 2300
        self.real_hx_class = self.env.hx711.HX711
        self.real_button_class = self.env.debounce.DebouncedSwitch

        def factory(label, result):
            def build(*args, **kwargs):
                self.steps.append(label)
                return result
            return Mock(side_effect=build)

        self.display_factory = factory('display', self.display)
        self.legacy_display_factory = factory('legacy display', self.display)
        self.ble_factory = factory('ble', self.radio)
        self.scales_factory = Mock(return_value=self.scales)
        self.hx_factory = factory('hx', self.hx)
        self.button_factory = factory('button', object())
        self.filter_factory = Mock(side_effect=self.env.filtering.KalmanFilter)
        machine = sys.modules['machine']
        machine.I2C = factory('i2c', self.bus)
        machine.ADC = Mock(return_value=self.adc)
        machine.ADC.ATTN_11DB = 3
        machine.reset_cause = Mock(return_value=0)
        machine.DEEPSLEEP_RESET = 5
        self.machine = machine
        self.art = types.ModuleType('art')
        for name in ('BATTERY', 'DOT', 'GRAM', 'LOGO'):
            setattr(self.art, name, object())
        self.art.show_digit = Mock()
        self.art.show_sprite = Mock()
        display_module = types.ModuleType('ssd1306')
        display_module.SSD1306_I2C = self.legacy_display_factory
        sh1107_module = types.ModuleType('sh1107')
        sh1107_module.SH1107_I2C = self.display_factory
        patches = [
            patch.dict(sys.modules, {'esp32': types.ModuleType('esp32'),
                                     'art': self.art,
                                     'ssd1306': display_module, 'sh1107': sh1107_module}),
            patch.object(sys.modules['bluetooth'], 'BLE', self.ble_factory),
            patch.object(self.env.ble_scales, 'BLEScales', self.scales_factory),
            patch.object(self.env.hx711, 'HX711', self.hx_factory),
            patch.object(self.env.debounce, 'DebouncedSwitch', self.button_factory),
            patch.object(self.env.filtering, 'KalmanFilter', self.filter_factory),
        ]
        for replacement in patches:
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_import_leaves_peripherals_and_threads_uninitialized(self):
        self.assertEqual(self.env.pins, {})
        self.assertEqual(self.env.timers, {})
        self.assertEqual(self.steps, [])
        self.assertNotIn('hx', self.app.__dict__)
        self.assertNotIn('_thread', self.app.__dict__)

    def test_explicit_initialization_preserves_hardware_settings_and_order(self):
        self.app.initialize_hardware()
        self.assertEqual(self.steps, ['i2c', 'display', 'ble', 'button', 'button', 'hx', 'tare'])
        self.machine.I2C.assert_called_once_with(
            -1, scl=self.env.pins[22], sda=self.env.pins[23])
        self.display_factory.assert_called_once_with(width=128, height=64, i2c=self.bus, addr=0x3C, rotate=0)
        self.display.fill.assert_called_once_with(0)
        self.display.pixel.assert_called()
        self.assertEqual(self.app._logo_started_ms, 0)
        self.display.show.assert_called_once_with()
        self.scales_factory.assert_called_once_with(self.radio)
        self.filter_factory.assert_called_once_with(0.03, q=0.1)
        self.hx_factory.assert_called_once_with(
            dout=14, pd_sck=13, gain=64, timeout_ms=1000, startup_timeout_ms=1000,
            cancelled=self.app.sleep_requested)
        self.assertEqual(self.hx.mock_calls, [call.set_scale(1957.728), call.tare(),
                                             call.get_units(times=1)])
        self.assertAlmostEqual(self.app.kf.last_estimate, 6.25)
        self.machine.ADC.assert_called_once_with(self.env.pins[35])
        self.adc.atten.assert_called_once_with(3)
        self.assertEqual(self.env.pins[2].mode, self.machine.Pin.OUT)
        for number in (15, 27):
            self.assertEqual(self.env.pins[number].mode, self.machine.Pin.IN)
            self.assertEqual(self.env.pins[number].pull, self.machine.Pin.PULL_DOWN)
        self.assertEqual(self.app.bat_percent, 0)
        self.assertEqual(self.app.filtered_weight, 0)
        self.assertNotIn('_thread', self.app.__dict__)

    def test_opposite_landscape_mounting_passes_rotation_to_the_driver(self):
        self.app._DISPLAY_ROTATION = 180
        self.app.initialize_hardware()
        self.assertEqual(self.display_factory.call_args.kwargs['rotate'], 180)

    def test_legacy_ssd1306_profile_retains_the_original_layout(self):
        self.app._DISPLAY_DRIVER = 'ssd1306'
        self.app._DISPLAY_HEIGHT = 32
        self.app.initialize_hardware()
        self.display_factory.assert_not_called()
        self.legacy_display_factory.assert_called_once_with(
            width=128, height=32, i2c=self.bus, addr=0x3C)
        self.display.pixel.assert_called()
        self.assertTrue(all(0 <= call.args[1] < 32 for call in self.display.pixel.call_args_list))

    def test_unknown_display_profile_is_rejected_before_initialization(self):
        self.app._DISPLAY_DRIVER = 'unknown'
        with self.assertRaises(ValueError):
            self.app.initialize_hardware()
        self.assertEqual(self.steps, [])

    def test_display_initialization_failure_allows_headless_weighing(self):
        error = OSError('display unavailable')
        self.display_factory.side_effect = error
        with redirect_stdout(io.StringIO()):
            self.app.initialize_hardware()
        self.assertIsNone(self.app.screen)
        self.assertFalse(self.app._display_ready)
        self.assertTrue(self.app._sensor_ready)
        self.ble_factory.assert_called_once_with()
        self.hx_factory.assert_called_once()
        self.assertEqual(self.button_factory.call_count, 2)

    def test_ble_initialization_failure_allows_local_weighing(self):
        error = OSError('radio unavailable')
        self.ble_factory.side_effect = error
        with redirect_stdout(io.StringIO()):
            self.app.initialize_hardware()
        self.assertIsNone(self.app.scales)
        self.assertTrue(self.app._sensor_ready)
        self.hx_factory.assert_called_once()
        self.assertEqual(self.button_factory.call_count, 2)

    def test_load_cell_failure_keeps_buttons_registered_and_marks_reading_invalid(self):
        error = OSError('load cell unavailable')
        self.hx_factory.side_effect = error
        with redirect_stdout(io.StringIO()):
            self.app.initialize_hardware()
        self.assertEqual(self.button_factory.call_count, 2)
        self.assertFalse(self.app._sensor_ready)
        self.assertFalse(self.app._weight_valid)
        self.assertNotIn('_thread', self.app.__dict__)

    def test_button_initialization_failure_is_not_hidden(self):
        error = ValueError('timer unavailable')
        self.button_factory.side_effect = error
        with self.assertRaises(ValueError) as raised:
            self.app.initialize_hardware()
        self.assertIs(raised.exception, error)
        self.assertNotIn('_thread', self.app.__dict__)

    def test_application_allocates_distinct_valid_button_timers(self):
        with patch.object(self.env.debounce, 'DebouncedSwitch', self.real_button_class):
            self.app.initialize_hardware()
        self.assertEqual(set(self.env.timers), {0, 1})
        self.assertIsNot(self.app.reset_sw.tim, self.app.sleep_sw.tim)
        self.env.pins[15].edge(1)
        self.env.pins[27].edge(1)
        self.env.advance(50)
        self.env.run_scheduled()
        self.assertTrue(self.app._tare_requested)
        self.assertFalse(self.app._sleep_requested)
        self.env.advance(950)
        self.env.run_scheduled()
        self.assertTrue(self.app._sleep_requested)

    def test_missing_adc_with_real_driver_leaves_buttons_available(self):
        self.env.pin(14).level = 1
        with patch.object(self.env.hx711, 'HX711', self.real_hx_class):
            with patch.object(self.env.debounce, 'DebouncedSwitch', self.real_button_class):
                with redirect_stdout(io.StringIO()):
                    self.app.initialize_hardware()
        self.assertEqual(self.env.clock.now, 1000)
        self.assertFalse(self.app._weight_valid)
        self.assertFalse(self.app._sensor_ready)
        self.assertIsNotNone(self.env.pins[15].handler)
        self.assertIsNotNone(self.env.pins[27].handler)
        self.env.pins[27].edge(1)
        self.env.advance(1000)
        self.env.run_scheduled()
        with patch.object(self.app, 'enter_sleep') as sleep:
            self.assertTrue(self.app.process_requests())
        sleep.assert_called_once_with()

    def test_sleep_request_cancels_real_driver_initialization(self):
        self.env.pin(14).level = 1
        sleep_ms = self.env.hx711.sleep_ms

        def request_sleep(milliseconds):
            sleep_ms(milliseconds)
            if self.env.clock.now >= 3:
                self.app.sleep_callback(None)

        with patch.object(self.env.hx711, 'HX711', self.real_hx_class):
            with patch.object(self.env.hx711, 'sleep_ms', side_effect=request_sleep):
                self.app.initialize_hardware()
        self.assertEqual(self.env.clock.now, 3)
        self.assertFalse(self.app._sensor_ready)
        self.assertTrue(self.app._sleep_requested)
        self.assertIsNone(self.app.hx)

    def test_main_stays_responsive_after_a_load_cell_startup_failure(self):
        self.hx_factory.side_effect = OSError('missing ADC')
        clock_sleep = self.env.clock.sleep_ms

        def request_sleep(milliseconds):
            clock_sleep(milliseconds)
            if self.env.clock.now >= 11:
                self.app.sleep_callback(None)

        with patch.object(sys.modules['time'], 'sleep_ms', side_effect=request_sleep):
            with patch.object(self.app, 'enter_sleep') as sleep:
                with redirect_stdout(io.StringIO()):
                    self.app.main()
        sleep.assert_called_once_with()
        self.scales.set_weight.assert_not_called()
        self.assertEqual(self.hx_factory.call_count, 1)
        self.assertEqual(self.env.pins[2].level, 0)

    def test_main_initializes_hardware_before_sampling_or_starting_threads(self):
        class StopStartup(Exception):
            pass

        with patch.object(self.app, 'initialize_hardware', side_effect=StopStartup) as initialize:
            with self.assertRaises(StopStartup):
                self.app.main()
        initialize.assert_called_once_with()
        self.hx.get_units.assert_not_called()
        self.scales.set_battery_level.assert_not_called()
        self.assertNotIn('_thread', self.app.__dict__)

    def test_missing_i2c_bus_does_not_abort_other_startup(self):
        self.machine.I2C.side_effect = OSError('I2C unavailable')
        with redirect_stdout(io.StringIO()):
            self.app.initialize_hardware()
        self.display_factory.assert_not_called()
        self.assertFalse(self.app._display_ready)
        self.assertTrue(self.app._sensor_ready)
        self.assertEqual(self.button_factory.call_count, 2)

    def test_battery_adc_initialization_failure_does_not_abort_weighing(self):
        self.machine.ADC.side_effect = OSError('ADC unavailable')
        with redirect_stdout(io.StringIO()):
            self.app.initialize_hardware()
        self.assertIsNone(self.app.vsense)
        self.assertFalse(self.app._battery_valid)
        self.assertTrue(self.app._sensor_ready)
        self.assertEqual(self.env.pins[2].level, 0)
