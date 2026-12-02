import unittest

from tests.support import use_firmware


class BatteryEstimatorTests(unittest.TestCase):
    def setUp(self):
        self.battery = use_firmware(self, 'battery').battery

    def test_vendor_adc_conversion_vectors_include_the_divider(self):
        for raw, millivolts in ((1900, 3311.9), (2100, 3635.9), (2300, 3963.0),
                                (2400, 4127.1)):
            self.assertAlmostEqual(self.battery.adc_to_cell_mv(raw), millivolts, delta=0.1)

    def test_measured_calibration_replaces_the_generic_adc_formula(self):
        points = ((2000, 3500), (2400, 4200))
        self.assertEqual(self.battery.adc_to_cell_mv(2200, points), 3850)
        self.assertEqual(self.battery.adc_to_cell_mv(1900, points), 3325)

    def test_voltage_curve_interpolates_and_clamps(self):
        curve = ((3300, 0), (3700, 50), (4200, 100))
        for mv, percent in ((3000, 0), (3500, 25), (3700, 50), (3950, 75), (4300, 100)):
            self.assertEqual(self.battery.voltage_to_percent(mv, curve), percent)

    def test_percentage_curve_can_be_replaced_for_the_installed_cell(self):
        estimate = self.battery.BatteryEstimator(
            calibration=((2000, 3500), (2400, 4200)),
            curve=((3300, 0), (3850, 50), (4200, 100)))
        self.assertEqual(estimate.update([2200] * 16), 50)

    def test_percentage_is_monotonic_and_bounded(self):
        percentages = [self.battery.voltage_to_percent(mv) for mv in range(2500, 4501)]
        self.assertEqual(percentages, sorted(percentages))
        self.assertTrue(all(0 <= value <= 100 for value in percentages))

    def test_trimmed_mean_rejects_isolated_adc_spikes(self):
        estimate = self.battery.BatteryEstimator()
        estimate.update([0, 4095] + [2300] * 14)
        self.assertAlmostEqual(estimate.voltage_mv, 3963.0, delta=0.1)

    def test_first_sample_has_no_smoothing_ramp_from_zero(self):
        estimate = self.battery.BatteryEstimator()
        self.assertEqual(estimate.update([2300] * 16), 79)
        self.assertEqual(estimate.filtered_mv, estimate.voltage_mv)

    def test_repeated_updates_smooth_noise_and_allow_charge_increases(self):
        estimate = self.battery.BatteryEstimator()
        before = estimate.update([2200] * 16)
        estimate.update([2300] * 16)
        self.assertGreater(estimate.filtered_mv, 3799)
        self.assertLess(estimate.filtered_mv, 3963)
        for _ in range(40):
            after = estimate.update([2300] * 16)
        self.assertGreater(after, before)
        self.assertEqual(after, 79)

    def test_small_percentage_changes_do_not_flicker(self):
        estimate = self.battery.BatteryEstimator()
        before = estimate.update([2300] * 16)
        self.assertEqual(estimate.update([2299] * 16), before)

    def test_low_voltage_bypasses_smoothing_delay(self):
        estimate = self.battery.BatteryEstimator()
        estimate.update([2400] * 16)
        self.assertEqual(estimate.update([1900] * 16), 1)
        self.assertEqual(estimate.filtered_mv, estimate.voltage_mv)

    def test_full_and_empty_endpoints_are_reachable(self):
        estimate = self.battery.BatteryEstimator()
        self.assertEqual(estimate.update([2450] * 16), 100)
        self.assertEqual(estimate.update([1850] * 16), 0)

    def test_invalid_measurements_preserve_all_previous_state(self):
        estimate = self.battery.BatteryEstimator()
        estimate.update([2300] * 16)
        before = (estimate.percent, estimate.voltage_mv, estimate.filtered_mv)
        for samples in ([0] * 16, [4095] * 16, [float('nan')] * 16,
                        [float('inf')] * 16, [-1] * 16, [2300] * 3):
            with self.subTest(samples=samples):
                with self.assertRaises(ValueError):
                    estimate.update(samples)
                self.assertEqual((estimate.percent, estimate.voltage_mv, estimate.filtered_mv), before)

    def test_invalid_calibration_and_curves_are_rejected(self):
        for calibration in (((2000, 3500),), ((2400, 4200), (2000, 3500)),
                            ((2000, 3500), (2000, 4200)),
                            ((2000, 3500), (2400, float('nan')))):
            with self.assertRaises(ValueError):
                self.battery.BatteryEstimator(calibration=calibration)
        for curve in (((3300, 0),), ((3300, 100), (4200, 0)),
                      ((3300, 0), (4200, 110)), ((3300, 5), (4200, 100))):
            with self.assertRaises(ValueError):
                self.battery.BatteryEstimator(curve=curve)
