import inspect
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tests.support import FakeBLE, use_firmware


class BLETests(unittest.TestCase):
    def setUp(self):
        self.env = use_firmware(self, 'ble_scales')
        self.radio = FakeBLE()
        with redirect_stdout(io.StringIO()):
            self.scales = self.env.ble_scales.BLEScales(self.radio)
        self.weight_handle = 1
        self.battery_handle = 2

    def test_client_facing_services_and_permissions(self):
        weight, battery = self.radio.services
        self.assertEqual(bytes(weight[0]), b'\x1d\x18')
        self.assertEqual(bytes(weight[1][0][0]), b'\x9d\x2a')
        self.assertEqual(weight[1][0][1], 0x02 | 0x10)
        self.assertEqual(bytes(battery[0]), b'\x0f\x18')
        self.assertEqual(bytes(battery[1][0][0]), b'\x19\x2a')
        self.assertEqual(battery[1][0][1], 0x02)

    def test_display_connection_status_excludes_invalid_or_disconnecting_clients(self):
        self.assertFalse(self.scales.connected)
        self.scales.set_weight(100)
        self.radio.connect(7)
        self.assertTrue(self.scales.connected)
        self.scales._disconnecting.add(7)
        self.assertFalse(self.scales.connected)
        self.scales._disconnecting.clear()
        self.scales.invalidate_weight()
        self.assertFalse(self.scales.connected)
        self.scales.close(deactivate=False)
        self.assertFalse(self.scales.connected)

    def test_default_name_and_advertising_contract(self):
        signature = inspect.signature(self.env.ble_scales.BLEScales)
        self.assertEqual(signature.parameters['name'].default, 'mpy-coffee')
        self.scales.set_weight(0)
        interval, payload = self.radio.advertisements[-1]
        self.assertEqual(interval, 500000)
        self.assertLessEqual(len(payload), 31)
        self.assertEqual(self.env.ble_advertising.decode_name(payload), 'mpy-coffee')
        self.assertEqual(self.env.ble_advertising.decode_field(payload, 0x19), [b'\x80\x0c'])
        self.assertEqual([bytes(uuid) for uuid in self.env.ble_advertising.decode_services(payload)],
                         [b'\x1d\x18', b'\x0f\x18'])

    def test_weight_payload_is_big_endian_signed_hundredths(self):
        vectors = ((0, b'\x00\x00\x00\x00'), (1, b'\x00\x00\x00\x64'),
                   (18, b'\x00\x00\x07\x08'), (-1, b'\xff\xff\xff\x9c'),
                   (21474836.47, b'\x7f\xff\xff\xff'),
                   (-21474836.48, b'\x80\x00\x00\x00'))
        for weight, expected in vectors:
            with self.subTest(weight=weight):
                self.scales.set_weight(weight)
                self.assertEqual(self.radio.values[self.weight_handle], expected)

    def test_notifications_reach_each_connected_client(self):
        self.radio.connect(7)
        self.radio.connect(9)
        self.scales.set_weight(18, notify=True)
        self.assertEqual(set(self.radio.notifications), {(7, 1), (9, 1)})

    def test_local_reading_updates_without_clients(self):
        self.scales.set_weight(18, notify=True)
        self.assertEqual(self.radio.values[self.weight_handle], b'\x00\x00\x07\x08')
        self.assertEqual(self.radio.notifications, [])

    def test_disconnect_resumes_advertising_and_allows_reconnection(self):
        self.scales.set_weight(0)
        self.radio.connect(7)
        before = len(self.radio.advertisements)
        self.radio.disconnect(7)
        self.scales.poll()
        self.assertEqual(len(self.radio.advertisements), before + 1)
        self.radio.connect(9)
        self.scales.set_weight(1, notify=True)
        self.assertEqual(self.radio.notifications, [(9, self.weight_handle)])

    def test_battery_payload_is_one_unsigned_byte(self):
        for percent in (0, 57, 100):
            with self.subTest(percent=percent):
                self.scales.set_battery_level(percent)
                self.assertEqual(self.radio.values[self.battery_handle], bytes([percent]))

    def test_duplicate_or_unknown_disconnect_events_are_harmless(self):
        self.radio.connect(7)
        self.radio.disconnect(7)
        self.radio.disconnect(7)
        self.radio.disconnect(99)
        self.assertFalse(self.scales._connections)

    def test_disconnect_during_notification_does_not_mutate_live_iteration(self):
        self.radio.connect(7)
        self.radio.connect(9)
        sent = []

        def disconnect_current(handle, value_handle):
            sent.append(handle)
            self.radio.disconnect(handle)

        with patch.object(self.radio, 'gatts_notify', side_effect=disconnect_current):
            self.scales.set_weight(18, notify=True)
        self.assertEqual(set(sent), {7, 9})

    def test_one_failed_notification_does_not_skip_healthy_clients(self):
        self.radio.connect(7)
        self.radio.connect(9)
        sent = []

        def notify(handle, value_handle):
            if handle == 7:
                raise OSError('notification failed')
            sent.append(handle)

        with patch.object(self.radio, 'gatts_notify', side_effect=notify):
            self.assertFalse(self.scales.set_weight(18, notify=True))
        self.assertEqual(sent, [9])
        self.assertIn(7, self.scales._connections)
        self.assertTrue(self.scales.set_weight(19, notify=True))

    def test_invalid_weight_disconnects_without_sending_a_fabricated_value(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        before = list(self.radio.notifications)
        self.assertFalse(self.scales.set_weight(21474837, notify=True))
        self.assertEqual(self.radio.notifications, before)
        self.assertIn(7, self.radio.disconnect_calls)
        self.assertEqual(self.radio.values[self.weight_handle], b'')
        self.assertFalse(self.scales.weight_available)
        self.assertEqual(self.radio.advertisements[-1][0], None)

    def test_nonfinite_weights_do_not_reach_integer_packing(self):
        for weight in (float('nan'), float('inf'), -float('inf')):
            with self.subTest(weight=weight):
                self.assertFalse(self.scales.set_weight(weight, notify=True))

    def test_local_write_failure_closes_ble_without_raising(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        with patch.object(self.radio, 'gatts_write', side_effect=OSError('stack failed')):
            self.assertFalse(self.scales.set_weight(19, notify=True))
        self.assertTrue(self.scales.needs_restart)
        self.assertFalse(self.radio.enabled)

    def test_no_advertising_until_a_valid_weight_has_been_written(self):
        self.assertTrue(all(interval is None for interval, _ in self.radio.advertisements))
        self.scales.set_weight(18)
        self.assertEqual(self.radio.values[self.weight_handle], b'\x00\x00\x07\x08')
        self.assertEqual(self.radio.advertisements[-1][0], 500000)

    def test_disconnect_event_defers_advertising_until_main_loop_poll(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        before = len(self.radio.advertisements)
        self.radio.disconnect(7)
        self.assertEqual(len(self.radio.advertisements), before)
        self.assertTrue(self.scales.poll())
        self.assertEqual(len(self.radio.advertisements), before + 1)

    def test_advertising_failure_is_a_recoverable_stack_fault(self):
        with patch.object(self.radio, 'gap_advertise', side_effect=OSError('advertising failed')):
            self.assertFalse(self.scales.set_weight(18))
        self.assertTrue(self.scales.needs_restart)
        self.assertFalse(self.radio.enabled)

    def test_failed_disconnect_falls_back_to_radio_shutdown(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        with patch.object(self.radio, 'gap_disconnect', side_effect=OSError('disconnect failed')):
            self.scales.invalidate_weight()
        self.assertTrue(self.scales.needs_restart)
        self.assertFalse(self.radio.enabled)

    def test_returning_to_range_allows_a_new_connection(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        self.scales.set_weight(21474837)
        self.assertFalse(self.scales.weight_available)
        self.scales.set_weight(1)
        self.radio.connect(9)
        self.scales.set_weight(2, notify=True)
        self.assertEqual(self.radio.notifications[-1], (9, self.weight_handle))

    def test_large_positive_and_negative_weights_keep_clients_connected(self):
        self.scales.set_weight(0)
        self.radio.connect(7)
        for weight in (500, 2000, -500, -2000):
            with self.subTest(weight=weight):
                self.assertTrue(self.scales.set_weight(weight, notify=True))
                # Matches the browser's getInt32(0, false) / 100 decoder.
                payload = self.radio.values[self.weight_handle]
                self.assertEqual(len(payload), 4)
                self.assertEqual(int.from_bytes(payload, 'big', signed=True) / 100, weight)
                self.assertEqual(self.radio.notifications[-1], (7, self.weight_handle))
                self.assertTrue(self.scales.weight_available)
        self.assertEqual(self.radio.disconnect_calls, [])

    def test_closed_driver_does_not_restart_advertising_on_late_events(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        self.scales.close()
        before = list(self.radio.advertisements)
        self.radio.disconnect(7)
        self.assertFalse(self.scales.poll())
        self.assertEqual(self.radio.advertisements, before)

    def test_duplicate_disconnects_do_not_repeatedly_restart_advertising(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        self.radio.disconnect(7)
        self.scales.poll()
        before = len(self.radio.advertisements)
        self.radio.disconnect(7)
        self.radio.disconnect(99)
        self.scales.poll()
        self.assertEqual(len(self.radio.advertisements), before)

    def test_deep_sleep_cleanup_can_skip_the_native_ble_deactivation_wait(self):
        with patch.object(self.radio, 'active') as active:
            self.scales.close(deactivate=False)
        active.assert_not_called()
        self.assertFalse(self.scales.poll())

    def test_pending_disconnect_is_not_requested_again_before_its_event(self):
        self.scales.set_weight(18)
        self.radio.connect(7)
        with patch.object(self.radio, 'gap_disconnect', return_value=True) as disconnect:
            self.scales.invalidate_weight()
            self.scales.poll()
            disconnect.assert_called_once_with(7)
        self.radio.disconnect(7)
        self.assertFalse(self.scales._connections)
        self.assertFalse(self.scales._disconnecting)
