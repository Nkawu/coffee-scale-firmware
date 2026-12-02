import sys
import types
import unittest
from unittest.mock import patch

from tests.support import use_firmware


class BufferOnly:
    """Driver-transport tests use raw bytes, without emulating graphics APIs."""
    def __init__(self, buffer, width, height, format):
        self.frame_format = format


class RecordingI2C:
    def __init__(self):
        self.operations = []
        self.fail_next_data = False

    def writeto(self, address, data):
        self.operations.append(('command', address, bytes(data)))

    def writevto(self, address, parts):
        self.operations.append(('data', address, b''.join(bytes(part) for part in parts)))
        if self.fail_next_data:
            self.fail_next_data = False
            raise OSError('display transfer failed')


class SH1107Tests(unittest.TestCase):
    def setUp(self):
        framebuf = types.ModuleType('framebuf')
        framebuf.FrameBuffer = BufferOnly
        framebuf.MONO_VLSB = 0
        framebuf.MONO_HMSB = 4
        replacement = patch.dict(sys.modules, {'framebuf': framebuf})
        replacement.start()
        self.addCleanup(replacement.stop)
        self.driver = use_firmware(self, 'sh1107').sh1107
        self.bus = RecordingI2C()

    def build(self, **kwargs):
        return self.driver.SH1107_I2C(128, 64, self.bus, **kwargs)

    def commands(self):
        return [data[1] for kind, address, data in self.bus.operations if kind == 'command']

    def test_landscape_initialization_and_full_frame_transfer(self):
        display = self.build()
        self.assertEqual((display.width, display.height), (128, 64))
        self.assertEqual(len(display.curr_buffer), 1024)
        self.assertEqual(display.frame_format, 4)
        commands = self.commands()
        self.assertEqual(commands[:2], [0xAE, 0x21])
        self.assertIn((0xD3, 0x60), list(zip(commands, commands[1:])))
        self.assertIn((0xA8, 0x7F), list(zip(commands, commands[1:])))
        self.assertEqual(commands[-1], 0xAF)
        transfers = [data for kind, address, data in self.bus.operations if kind == 'data']
        self.assertEqual(len(transfers), 64)
        self.assertEqual(sum(len(data) - 1 for data in transfers), 1024)
        self.assertTrue(all(data[0] == 0x40 for data in transfers))
        self.assertTrue(all(address == 0x3C for kind, address, data in self.bus.operations))

    def test_first_and_last_landscape_bytes_address_all_edges(self):
        display = self.build()
        self.bus.operations.clear()
        display.curr_buffer[0] = 1
        display.curr_buffer[-1] = 0x80
        display.show()
        self.assertEqual(self.bus.operations, [
            ('command', 0x3C, b'\x80\xb0'),
            ('command', 0x3C, b'\x80\x00'),
            ('command', 0x3C, b'\x80\x10'),
            ('data', 0x3C, b'\x40\x01' + bytes(7)),
            ('command', 0x3C, b'\x80\xb8'),
            ('command', 0x3C, b'\x80\x0f'),
            ('command', 0x3C, b'\x80\x13'),
            ('data', 0x3C, b'\x40' + bytes(7) + b'\x80'),
        ])

    def test_unchanged_frame_does_not_repeat_transfers(self):
        display = self.build()
        self.bus.operations.clear()
        display.show()
        self.assertEqual(self.bus.operations, [])

    def test_clearing_a_changed_region_reaches_the_controller(self):
        display = self.build()
        display.curr_buffer[0] = 0xFF
        display.show()
        self.bus.operations.clear()
        display.curr_buffer[0] = 0
        display.show()
        self.assertIn(('data', 0x3C, b'\x40' + bytes(8)), self.bus.operations)

    def test_failed_transfer_keeps_previous_frame_for_retry(self):
        display = self.build()
        display.curr_buffer[0] = 0x0F
        self.bus.fail_next_data = True
        with self.assertRaises(OSError):
            display.show()
        self.assertEqual(display.prev_buffer[0], 0)
        self.bus.operations.clear()
        display.show()
        self.assertEqual(display.prev_buffer[0], 0x0F)
        self.assertIn(('data', 0x3C, b'\x40\x0f' + bytes(7)), self.bus.operations)

    def test_optional_half_turn_changes_both_scan_directions(self):
        self.build(rotate=180)
        commands = self.commands()
        self.assertIn(0xA1, commands)
        self.assertIn(0xC0, commands)
        self.assertNotIn(0xC8, commands)

    def test_invalid_rotation_is_rejected(self):
        with self.assertRaises(ValueError):
            self.build(rotate=90)

    def test_invalid_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            self.driver.SH1107_I2C(128, 32, self.bus)
