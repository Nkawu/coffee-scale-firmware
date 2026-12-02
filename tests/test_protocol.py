import unittest

from tests.support import use_firmware


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.protocol = use_firmware(self, 'scale_protocol').scale_protocol

    def test_exact_signed_boundaries_are_supported(self):
        self.assertEqual(self.protocol.encode_weight(-21474836.48), b'\x80\x00\x00\x00')
        self.assertEqual(self.protocol.encode_weight(21474836.47), b'\x7f\xff\xff\xff')

    def test_values_just_outside_range_are_not_truncated_into_valid_weights(self):
        for value in (-21474836.481, 21474836.471, -21474837, 21474837):
            with self.subTest(value=value):
                self.assertIsNone(self.protocol.encode_weight(value))

    def test_invalid_numbers_never_reach_integer_conversion(self):
        for value in (float('nan'), float('inf'), -float('inf'), None, '18'):
            with self.subTest(value=value):
                self.assertFalse(self.protocol.weight_is_finite(value))
                self.assertIsNone(self.protocol.encode_weight(value))

    def test_hundredths_and_negative_readings_use_four_bytes(self):
        for weight, payload in ((18, b'\x00\x00\x07\x08'), (-1, b'\xff\xff\xff\x9c'),
                                (0.05, b'\x00\x00\x00\x05'), (-0.05, b'\xff\xff\xff\xfb')):
            with self.subTest(weight=weight):
                self.assertEqual(self.protocol.encode_weight(weight), payload)

    def test_weights_beyond_the_old_limit_are_supported(self):
        for weight, payload in ((500, b'\x00\x00\xc3\x50'),
                                (-500, b'\xff\xff\x3c\xb0'),
                                (2000, b'\x00\x03\x0d\x40'),
                                (-2000, b'\xff\xfc\xf2\xc0')):
            with self.subTest(weight=weight):
                self.assertEqual(self.protocol.encode_weight(weight), payload)

    def test_rounded_endpoints_fit_but_the_next_steps_do_not(self):
        for weight in (-21474836.45, 21474836.45):
            self.assertIsNotNone(self.protocol.encode_weight(round(weight / 0.05) * 0.05))
        for weight in (-21474836.50, 21474836.50):
            self.assertIsNone(self.protocol.encode_weight(weight))

    def test_battery_encoding_rejects_out_of_range_and_nonfinite_values(self):
        for value in (-1, 101, 256, float('nan'), float('inf'), None):
            with self.subTest(value=value):
                self.assertIsNone(self.protocol.encode_battery(value))
        self.assertEqual(self.protocol.encode_battery(57), b'\x39')

    def test_extreme_integer_is_rejected_before_float_conversion_overflows(self):
        self.assertFalse(self.protocol.weight_is_finite(10 ** 1000))
        self.assertIsNone(self.protocol.encode_weight(10 ** 1000))
