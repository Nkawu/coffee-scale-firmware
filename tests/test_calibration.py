import builtins
import importlib.util
import io
import sys
import types
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, call, patch

from tests.support import ROOT, use_firmware


class CalibrationImportTests(unittest.TestCase):
    def test_import_does_not_start_hardware_or_calibration(self):
        real_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name in {'hx711', 'machine', 'debounce'}:
                raise AssertionError('Hardware dependency imported during calibration import: ' + name)
            return real_import(name, *args, **kwargs)

        micropython = types.ModuleType('micropython')
        micropython.const = lambda value: value
        spec = importlib.util.spec_from_file_location(
            'coffee_calibration_import_probe', ROOT / 'firmware' / 'calibrate.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'micropython': micropython}):
            with patch.object(sys, 'path', [str(ROOT / 'firmware' / 'lib')] + sys.path):
                with patch('builtins.__import__', side_effect=guarded_import):
                    spec.loader.exec_module(module)
        self.assertTrue(callable(module.main))
        self.assertIsNone(module.hx)
        self.assertIsNone(module.scale_factor)


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'calibrate', 'hx711', 'debounce')
        self.cal = self.env.calibrate
        self.sensor = Mock()
        self.addCleanup(self.cal.disable_adjustments)

    def ready(self, factor=1963.525):
        self.cal.hx = self.sensor
        self.cal.scale_factor = factor
        self.cal.enable_adjustments()

    def test_callbacks_before_calibration_are_ignored(self):
        self.cal.left_callback(None)
        self.cal.right_callback(None)
        self.assertIsNone(self.cal.scale_factor)
        self.assertEqual(self.cal._adjustment_count, 0)
        self.sensor.set_scale.assert_not_called()

    def test_buttons_cannot_be_enabled_before_valid_state_exists(self):
        with self.assertRaises(RuntimeError):
            self.cal.enable_adjustments()
        self.assertFalse(self.env.pins)

    def test_known_reference_calculates_the_expected_factor(self):
        self.assertAlmostEqual(self.cal.calculate_scale_factor(1000, 197352.5, 100), 1963.525)

    def test_reversed_load_cell_polarity_can_produce_a_negative_factor(self):
        self.assertAlmostEqual(self.cal.calculate_scale_factor(1000, -195352.5, 100), -1963.525)

    def test_invalid_reference_weights_are_rejected(self):
        for weight in (0, -100, float('nan'), float('inf'), None):
            with self.subTest(weight=weight):
                with self.assertRaises(ValueError):
                    self.cal.calculate_scale_factor(1000, 2000, weight)

    def test_no_response_or_nonfinite_averages_are_rejected(self):
        for empty, loaded in ((1000, 1000), (float('nan'), 1000),
                              (1000, float('inf')), (None, 1000)):
            with self.subTest(empty=empty, loaded=loaded):
                with self.assertRaises(ValueError):
                    self.cal.calculate_scale_factor(empty, loaded, 100)

    def test_measurements_average_raw_values_without_changing_scale(self):
        self.sensor.read_average.side_effect = [100, 101, 103]
        with redirect_stdout(io.StringIO()):
            mean = self.cal.collect_mean(self.sensor, samples=3, readings=4)
        self.assertAlmostEqual(mean, 101 + 1 / 3)
        self.assertEqual(self.sensor.read_average.call_args_list, [call(times=4)] * 3)
        self.sensor.set_scale.assert_not_called()

    def test_invalid_measurements_and_sample_counts_are_rejected(self):
        for value in (float('nan'), float('inf'), None):
            with self.subTest(value=value):
                self.sensor.read_average.return_value = value
                with self.assertRaises(ValueError):
                    self.cal.collect_mean(self.sensor, samples=1, readings=1)
        for samples, readings in ((0, 1), (1, 0), (-1, 1)):
            with self.subTest(samples=samples, readings=readings):
                with self.assertRaises(ValueError):
                    self.cal.collect_mean(self.sensor, samples=samples, readings=readings)

    def test_buttons_request_adjustment_without_touching_the_driver(self):
        self.ready()
        self.env.pins[27].edge(1)
        self.env.advance(50)
        self.env.run_scheduled()
        self.sensor.set_scale.assert_not_called()
        self.assertEqual(self.cal.scale_factor, 1963.525)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.cal.apply_adjustments())
        self.sensor.set_scale.assert_called_once_with(1962.525)
        self.assertFalse(self.cal.apply_adjustments())
        self.assertEqual(set(self.env.timers), {0, 1})

    def test_multiple_pending_requests_are_applied_once(self):
        self.ready()
        self.cal.left_callback(None)
        self.cal.right_callback(None)
        self.cal.right_callback(None)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.cal.apply_adjustments())
        self.assertEqual(self.cal.scale_factor, 1964.525)
        self.assertFalse(self.cal.apply_adjustments())

    def test_request_arriving_during_apply_is_not_lost(self):
        self.ready()
        self.cal.right_callback(None)
        self.sensor.set_scale.side_effect = lambda value: self.cal.right_callback(None)
        with redirect_stdout(io.StringIO()):
            self.cal.apply_adjustments()
            self.sensor.set_scale.side_effect = None
            self.cal.apply_adjustments()
        self.assertEqual(self.cal.scale_factor, 1965.525)
        self.assertEqual(self.sensor.set_scale.call_count, 2)

    def test_adjustment_cannot_create_a_zero_scale_factor(self):
        self.ready(factor=1)
        self.cal.left_callback(None)
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.cal.apply_adjustments())
        self.assertEqual(self.cal.scale_factor, 1)
        self.sensor.set_scale.assert_not_called()
        self.assertFalse(self.cal.apply_adjustments())

    def test_disabling_buttons_ignores_late_callbacks(self):
        self.ready()
        self.cal.disable_adjustments()
        self.cal.right_callback(None)
        self.assertFalse(self.cal.apply_adjustments())
        self.assertEqual(self.cal._adjustment_count, 0)
        for number in (15, 27):
            self.assertIsNone(self.env.pins[number].handler)

    def test_partial_button_setup_is_cleaned_up(self):
        self.cal.hx = self.sensor
        self.cal.scale_factor = 1963.525
        original = self.env.debounce.DebouncedSwitch

        def create_switch(**kwargs):
            if kwargs['tid'] == 1:
                raise ValueError('second timer unavailable')
            return original(**kwargs)

        with patch.object(self.env.debounce, 'DebouncedSwitch', side_effect=create_switch):
            with self.assertRaises(ValueError):
                self.cal.enable_adjustments()
        self.assertFalse(self.cal._adjustments_enabled)
        self.assertIsNone(self.env.pins[27].handler)


class CalibrationWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'calibrate', 'hx711', 'debounce')
        self.cal = self.env.calibrate
        self.sensor = Mock()
        self.sensor.read_average.side_effect = [1000] * 10 + [197352.5] * 10
        self.sensor.get_units.return_value = 100
        self.hx_patch = patch.object(self.env.hx711, 'HX711', return_value=self.sensor)
        self.constructor = self.hx_patch.start()
        self.addCleanup(self.hx_patch.stop)
        countdown = patch.object(self.cal, 'wait_dot')
        self.wait = countdown.start()
        self.addCleanup(countdown.stop)

    def test_workflow_enables_buttons_only_after_measurement_and_tare(self):
        original = self.env.debounce.DebouncedSwitch
        registered = []

        def create_switch(**kwargs):
            self.assertEqual(self.sensor.read_average.call_count, 20)
            self.assertEqual(self.sensor.tare.call_count, 2)
            self.assertEqual(self.cal.scale_factor, 1963.525)
            self.assertFalse(self.cal._adjustments_enabled)
            kwargs['cb'](None)
            registered.append(kwargs['tid'])
            return original(**kwargs)

        def during_countdown(n):
            self.assertFalse(self.cal._adjustments_enabled)
            self.cal.left_callback(None)
            self.cal.right_callback(None)

        self.wait.side_effect = during_countdown
        with patch.object(self.env.debounce, 'DebouncedSwitch', side_effect=create_switch):
            with patch.object(sys.modules['time'], 'sleep_ms', side_effect=KeyboardInterrupt):
                with redirect_stdout(io.StringIO()):
                    with self.assertRaises(KeyboardInterrupt):
                        self.cal.main()
        self.constructor.assert_called_once_with(dout=14, pd_sck=13, gain=64)
        self.sensor.set_scale.assert_called_once_with(1963.525)
        self.sensor.get_units.assert_called_once_with(5)
        self.assertEqual(registered, [0, 1])
        self.assertFalse(self.cal._adjustments_enabled)
        for number in (15, 27):
            self.assertIsNone(self.env.pins[number].handler)

    def test_zero_response_aborts_before_enabling_buttons(self):
        self.sensor.read_average.side_effect = [1000] * 20
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(self.cal.main())
        self.assertIsNone(self.cal.scale_factor)
        self.assertFalse(self.env.timers)
        self.sensor.set_scale.assert_not_called()
        self.sensor.get_units.assert_not_called()

    def test_failed_final_tare_does_not_enable_adjustments(self):
        self.sensor.tare.side_effect = [None, OSError('ADC stopped')]
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(self.cal.main())
        self.assertIsNone(self.cal.scale_factor)
        self.assertFalse(self.env.timers)

    def test_preview_read_failure_disables_both_buttons(self):
        self.sensor.get_units.side_effect = OSError('ADC stopped')
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(self.cal.main())
        self.assertFalse(self.cal._adjustments_enabled)
        for number in (15, 27):
            self.assertIsNone(self.env.pins[number].handler)

    def test_constructor_timeout_aborts_without_starting_measurements(self):
        self.constructor.side_effect = OSError('ADC timeout')
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(self.cal.main())
        self.sensor.read_average.assert_not_called()
        self.assertFalse(self.env.timers)
