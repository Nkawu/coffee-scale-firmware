import unittest

from tests.support import use_firmware


class PixelScreen:
    def __init__(self):
        self.pixels = set()

    def pixel(self, x, y, value):
        if not 0 <= x < 128 or not 0 <= y < 64:
            raise AssertionError('Status drawing clipped outside the display')
        if value:
            self.pixels.add((x, y))
        else:
            self.pixels.discard((x, y))


class OLEDStatusTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'oled_status')
        self.ui = self.env.oled_status
        self.tracker = self.ui.StabilityTracker(self.env.clock.ticks_diff)

    def test_stability_requires_a_full_second_of_fresh_measurements(self):
        for now in (0, 200, 400, 600, 800):
            self.tracker.update(100, now)
            self.assertFalse(self.tracker.is_stable(now))
        self.tracker.update(100.05, 1000)
        self.assertTrue(self.tracker.is_stable(1000))

    def test_changing_weight_resets_stability_immediately(self):
        for now in range(0, 1001, 200):
            self.tracker.update(100, now)
        self.assertTrue(self.tracker.is_stable(1000))
        self.tracker.update(100.2, 1100)
        self.assertFalse(self.tracker.is_stable(1100))

    def test_gradual_drift_cannot_appear_stable(self):
        for now in range(0, 4001, 100):
            self.tracker.update(now * 0.0003, now)
            self.assertFalse(self.tracker.is_stable(now))

    def test_missing_samples_and_reset_clear_stability(self):
        for now in range(0, 1001, 200):
            self.tracker.update(0, now)
        self.assertFalse(self.tracker.is_stable(1501))
        self.tracker.update(0, 1600)
        self.assertFalse(self.tracker.is_stable(1600))
        self.tracker.reset()
        self.assertFalse(self.tracker.is_stable(1600))

    def test_stability_handles_tick_wraparound(self):
        start = self.env.clock.PERIOD - 400
        for delta in range(0, 1001, 200):
            now = (start + delta) % self.env.clock.PERIOD
            self.tracker.update(-100, now)
        self.assertTrue(self.tracker.is_stable(now))

    def test_invalid_weights_cannot_be_stable(self):
        for value in (float('nan'), float('inf'), None):
            self.tracker.update(value, 0)
            self.assertFalse(self.tracker.is_stable(1000))

    def test_all_status_states_fit_and_keep_weight_area_clear(self):
        for label in ('BLE OK', 'BLE...', 'BLE --'):
            for percent in (None, 0, 1, 20, 78, 99, 100):
                for stable in (None, False, True):
                    screen = PixelScreen()
                    self.ui.draw_status_rows(screen, label, percent, 3960 if percent is not None else None, stable)
                    self.assertTrue(screen.pixels)
                    self.assertFalse(any(15 <= y < 50 for x, y in screen.pixels))

    def test_unknown_battery_has_no_filled_gauge(self):
        screen = PixelScreen()
        self.ui.draw_status_rows(screen, 'BLE --', None, None, None)
        self.assertFalse(any(70 <= x <= 83 and 5 <= y <= 9 for x, y in screen.pixels))

    def test_gauge_fills_in_proportion_to_charge(self):
        fills = []
        for percent in (0, 20, 40, 60, 80, 100):
            screen = PixelScreen()
            self.ui.draw_status_rows(screen, 'BLE OK', percent, 4000, True)
            fills.append(sum(70 <= x <= 83 and 5 <= y <= 9 for x, y in screen.pixels))
        self.assertEqual(fills, sorted(set(fills)))
        self.assertEqual(fills[0], 0)
        self.assertEqual(fills[-1], 50)

    def test_startup_bean_and_text_fit_both_supported_screen_heights(self):
        for height in (32, 64):
            screen = PixelScreen()
            self.ui.draw_startup_logo(screen, 128, height)
            self.assertTrue(all(0 <= y < height for x, y in screen.pixels))
            bean = {(x, y) for x, y in screen.pixels if y < (36 if height == 64 else 18)}
            label = {(x, y) for x, y in screen.pixels if y >= (46 if height == 64 else 23)}
            self.assertGreater(len(bean), 50)
            self.assertGreater(len(label), 100)
            self.assertFalse(any(x in (0, 127) for x, y in screen.pixels))

    def test_startup_lettering_is_bolder_than_status_text_and_centered(self):
        regular, logo = PixelScreen(), PixelScreen()
        self.ui.draw_text(regular, 'COFFEE SCALE', 17, 46)
        self.ui.draw_startup_logo(logo)
        lettering = {(x, y) for x, y in logo.pixels if y >= 46}
        self.assertTrue(regular.pixels < lettering)
        self.assertGreater(len(lettering), len(regular.pixels) * 1.5)
        self.assertEqual(min(x for x, y in lettering), 17)
        self.assertEqual(max(x for x, y in lettering), 110)
        self.assertEqual(max(y for x, y in lettering), 53)
