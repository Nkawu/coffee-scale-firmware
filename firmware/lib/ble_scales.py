"""32-bit coffee-scale BLE services with fault-isolated main-loop servicing."""

import bluetooth
from ble_advertising import advertising_payload
from micropython import const
from scale_protocol import encode_weight, encode_battery

_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)

# Match the upstream browser's 32-bit branch. The payload is its custom
# big-endian hundredths format, not standard Weight Scale Service framing.
_WEIGHT_SCALE_UUID = bluetooth.UUID(0x181D)
_CHAR_WEIGHT_MEASUREMENT = (bluetooth.UUID(0x2A9D), bluetooth.FLAG_READ | bluetooth.FLAG_NOTIFY)

_WEIGHT_SCALE_SERVICE = (_WEIGHT_SCALE_UUID, (_CHAR_WEIGHT_MEASUREMENT,))

# org.bluetooth.service.battery_service
_BATTERY_UUID = bluetooth.UUID(0x180F)
# org.bluetooth.characteristic.battery_level
_CHAR_BATTERY_LEVEL = (bluetooth.UUID(0x2A19), bluetooth.FLAG_READ)

_BATTERY_SERVICE = (_BATTERY_UUID, (_CHAR_BATTERY_LEVEL,))

# org.bluetooth.characteristic.gap.appearance.xml
_ADV_APPEARANCE_GENERIC_WEIGHT_SCALE = const(3200)


class BLEScales:
    def __init__(self, ble, name='mpy-coffee'):
        self._ble = ble
        self._connections = set()
        self._disconnecting = set()
        self._closed = False
        self._advertising = False
        self._stop_pending = False
        self._advertise_pending = False
        self.weight_available = False
        self.needs_restart = False
        self.last_error = None
        self._weight_cleared = True
        self._battery_payload = None
        self._battery_dirty = False
        self._ble.active(True)
        self._ble.gap_advertise(None)
        self._ble.irq(self._irq)
        ((self._weight_handle,), (self._battery_handle,),) = self._ble.gatts_register_services(
            (_WEIGHT_SCALE_SERVICE, _BATTERY_SERVICE)
        )
        self._ble.gatts_write(self._weight_handle, b'')
        if isinstance(name, str):
            name = name.encode()
        self._payload = advertising_payload(
            name=name, services=[_WEIGHT_SCALE_UUID, _BATTERY_UUID], appearance=_ADV_APPEARANCE_GENERIC_WEIGHT_SCALE,
        )
        # Do not offer an empty/stale weight before the first valid measurement.

    @property
    def connected(self):
        """A usable client link, excluding disconnects still awaiting their IRQ."""
        return (not self._closed and self.weight_available and not self.needs_restart
                and any(handle not in self._disconnecting for handle in tuple(self._connections)))

    def _irq(self, event, data):
        if self._closed or event not in (_IRQ_CENTRAL_CONNECT, _IRQ_CENTRAL_DISCONNECT):
            return
        conn_handle = data[0]
        if event == _IRQ_CENTRAL_CONNECT:
            self._connections.add(conn_handle)
            self._advertising = False
        elif event == _IRQ_CENTRAL_DISCONNECT:
            self._connections.discard(conn_handle)
            self._disconnecting.discard(conn_handle)
            if self.weight_available:
                self._advertise_pending = True
        # Driver calls are deferred until poll(), not made from this callback.

    def _fail(self, error):
        self.last_error = error
        self.needs_restart = True
        self.close()
        return False

    def poll(self):
        """Apply pending link/advertising changes from the application's main loop."""
        if self._closed:
            return False
        try:
            if self._battery_dirty:
                self._ble.gatts_write(self._battery_handle, self._battery_payload)
                self._battery_dirty = False
            if not self.weight_available:
                if self._advertising or self._stop_pending:
                    self._ble.gap_advertise(None)
                    self._advertising = False
                    self._stop_pending = False
                for handle in tuple(self._connections):
                    if handle in self._disconnecting:
                        continue
                    self._disconnecting.add(handle)
                    if not self._ble.gap_disconnect(handle):
                        self._connections.discard(handle)
                        self._disconnecting.discard(handle)
                if not self._weight_cleared:
                    self._ble.gatts_write(self._weight_handle, b'')
                    self._weight_cleared = True
                return True
            if self._advertise_pending:
                if not self._advertising:
                    self._ble.gap_advertise(500000, adv_data=self._payload)
                    self._advertising = True
                self._advertise_pending = False
            return True
        except OSError as error:
            return self._fail(error)

    def set_weight(self, weight, notify=False):
        if self._closed:
            return False
        payload = encode_weight(weight)
        if payload is None:
            self.invalidate_weight()
            return False
        try:
            self._ble.gatts_write(self._weight_handle, payload)
        except OSError as error:
            return self._fail(error)
        if not self.weight_available:
            self._advertise_pending = True
        self.weight_available = True
        self._weight_cleared = False
        success = True
        if notify:
            for handle in tuple(self._connections):
                if handle not in self._connections or handle in self._disconnecting:
                    continue
                try:
                    self._ble.gatts_notify(handle, self._weight_handle)
                except OSError as error:
                    # Congestion can also cause a notify error: retain the link
                    # until a disconnect event establishes that it is gone.
                    self.last_error = error
                    success = False
        return self.poll() and success

    def invalidate_weight(self):
        if self.weight_available:
            self._stop_pending = True
        self.weight_available = False
        self._advertise_pending = False
        return self.poll()

    def set_battery_level(self, battery):
        if self._closed:
            return False
        payload = encode_battery(battery)
        if payload is None:
            return False
        if payload != self._battery_payload:
            self._battery_payload = payload
            self._battery_dirty = True
        return self.poll()

    def close(self, deactivate=True):
        self._closed = True
        self.weight_available = False
        self._advertise_pending = False
        try:
            self._ble.gap_advertise(None)
        except OSError as error:
            self.last_error = error
        if deactivate:
            try:
                self._ble.active(False)
            except OSError as error:
                self.last_error = error
        self._connections.clear()
        self._disconnecting.clear()
