import unittest

from tests.support import FakeUUID, use_firmware


class AdvertisingTests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'ble_advertising')
        self.ad = self.env.ble_advertising

    def test_flags_name_and_appearance_have_expected_bytes(self):
        payload = self.ad.advertising_payload(name=b'mpy-coffee', appearance=3200)
        self.assertEqual(self.ad.decode_field(payload, 0x01), [b'\x06'])
        self.assertEqual(self.ad.decode_name(payload), 'mpy-coffee')
        self.assertEqual(self.ad.decode_field(payload, 0x19), [b'\x80\x0c'])

    def test_sixteen_bit_service_uuids_round_trip(self):
        services = [FakeUUID(0x1815), FakeUUID(0x180F)]
        payload = self.ad.advertising_payload(services=services)
        self.assertEqual(self.ad.decode_field(payload, 0x03), [b'\x15\x18', b'\x0f\x18'])
        self.assertEqual(self.ad.decode_services(payload), services)

    def test_128_bit_service_uuid_round_trips(self):
        services = [FakeUUID(bytes(range(16)))]
        payload = self.ad.advertising_payload(services=services)
        self.assertEqual(self.ad.decode_services(payload), services)

    def test_32_bit_service_uuid_is_encoded_as_four_bytes(self):
        payload = self.ad.advertising_payload(services=[FakeUUID(b'\x78\x56\x34\x12')])
        self.assertEqual(self.ad.decode_field(payload, 0x05), [b'\x78\x56\x34\x12'])

    def test_missing_name_and_unknown_fields_are_empty(self):
        payload = self.ad.advertising_payload()
        self.assertEqual(self.ad.decode_name(payload), '')
        self.assertEqual(self.ad.decode_field(payload, 0xFF), [])

    def test_32_bit_uuid_decoding_preserves_its_four_little_endian_bytes(self):
        payload = bytes([5, 0x05, 0x78, 0x56, 0x34, 0x12])
        self.assertEqual([bytes(value) for value in self.ad.decode_services(payload)],
                         [b'\x78\x56\x34\x12'])

    def test_multiple_16_bit_uuids_in_one_field_include_high_unsigned_values(self):
        payload = bytes([5, 0x03, 0x15, 0x18, 0xAA, 0xFE])
        self.assertEqual([bytes(value) for value in self.ad.decode_services(payload)],
                         [b'\x15\x18', b'\xaa\xfe'])

    def test_incomplete_uuid_lists_are_also_decoded(self):
        payload = bytes([3, 0x02, 0x15, 0x18, 5, 0x04, 0x78, 0x56, 0x34, 0x12])
        self.assertEqual([bytes(value) for value in self.ad.decode_services(payload)],
                         [b'\x15\x18', b'\x78\x56\x34\x12'])

    def test_multiple_128_bit_uuids_in_a_field_are_not_combined(self):
        first, second = bytes(range(16)), bytes(range(16, 32))
        payload = bytes([33, 0x07]) + first + second
        self.assertEqual([bytes(value) for value in self.ad.decode_services(payload)],
                         [first, second])

    def test_truncated_fields_and_partial_uuid_lists_are_ignored(self):
        for payload in (bytes([5, 0x05, 0x78]), bytes([4, 0x05, 1, 2, 3]),
                        bytes([4, 0x03, 1, 2, 3])):
            with self.subTest(payload=payload):
                self.assertEqual(self.ad.decode_services(payload), [])

    def test_zero_length_field_terminates_the_payload(self):
        payload = bytes([0, 3, 0x03, 0x15, 0x18])
        self.assertEqual(self.ad.decode_services(payload), [])
