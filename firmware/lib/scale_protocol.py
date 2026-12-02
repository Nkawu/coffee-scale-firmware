"""Upstream browser's 32-bit wire format; no hardware dependencies."""

import struct
from math import isfinite


def weight_is_finite(weight):
    try:
        return isfinite(weight)
    except (TypeError, ValueError, OverflowError):
        return False


def weight_is_supported(weight):
    return weight_is_finite(weight) and -21474836.48 <= weight <= 21474836.47


def encode_weight(weight):
    if not weight_is_supported(weight):
        return None
    value = int(weight * 100)
    # Check explicitly rather than relying on a particular struct implementation.
    if not -2147483648 <= value <= 2147483647:
        return None
    return struct.pack('!i', value)


def encode_battery(percent):
    if not weight_is_finite(percent) or not 0 <= percent <= 100:
        return None
    return struct.pack('!B', int(percent))
