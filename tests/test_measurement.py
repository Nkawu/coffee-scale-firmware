import unittest

from tests.support import use_firmware


class BatteryTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'main')
        self.convert = self.env.main.adc_to_percent

    def test_existing_conversion_at_piecewise_boundaries(self):
        vectors = ((1931, 0), (1990, 5), (1991, 6), (2048, 15), (2049, 15),
                   (2107, 32), (2108, 33), (2165, 49), (2166, 50),
                   (2224, 59), (2225, 59), (2282, 71), (2283, 72),
                   (2341, 82), (2342, 83), (2399, 93), (2400, 94))
        for reading, percent in vectors:
            with self.subTest(reading=reading):
                self.assertEqual(self.convert(reading), percent)

    def test_empty_and_full_values_are_limited(self):
        for reading, percent in ((0, 0), (1900, 0), (2458, 100), (4095, 100)):
            with self.subTest(reading=reading):
                self.assertEqual(self.convert(reading), percent)

    def test_conversion_is_monotonic_and_within_percentage_range(self):
        values = [self.convert(reading) for reading in range(4096)]
        self.assertTrue(all(0 <= value <= 100 for value in values))
        self.assertEqual(values, sorted(values))


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'main', 'filtering')

    def test_pin_assignments_match_the_hardware_baseline(self):
        expected = {'_HX711_DOUT': 14, '_HX711_SCK': 13, '_I2C_SDA': 23,
                    '_I2C_SCL': 22, '_RESET_BUTTON_PIN': 15, '_SLEEP_BUTTON_PIN': 27,
                    '_BAT_SWITCH_PIN': 2, '_BAT_VOLTAGE_PIN': 35,
                    '_SSD1306_WIDTH': 128, '_SSD1306_HEIGHT': 32, '_SSD1306_ADDR': 0x3C}
        self.assertEqual({key: getattr(self.env.main, key) for key in expected}, expected)

    def test_calibration_factor_matches_the_recorded_installation(self):
        self.assertEqual(self.env.main._CALIBRATION_FACTOR, 1957.728)

    def test_filter_smooths_a_positive_step_and_converges(self):
        filt = self.env.filtering.KalmanFilter(0.03, q=0.1)
        readings = [filt.update_estimate(18) for _ in range(50)]
        self.assertTrue(0 < readings[0] < 18)
        self.assertEqual(readings, sorted(readings))
        self.assertAlmostEqual(readings[-1], 18, delta=0.05)

    def test_filter_tracks_removal_into_negative_weight(self):
        filt = self.env.filtering.KalmanFilter(0.03, q=0.1)
        for _ in range(50):
            filt.update_estimate(18)
        readings = [filt.update_estimate(-18) for _ in range(50)]
        self.assertEqual(readings, sorted(readings, reverse=True))
        self.assertAlmostEqual(readings[-1], -18, delta=0.05)
