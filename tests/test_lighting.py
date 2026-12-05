import pytest

from quadcast.lighting import DeviceInfo, LightingError, LightingService, select_device
from quadcast.protocol import QC2S_USAGE_PAGE


def _entry(pid, path, interface, usage=0, product="HyperX QuadCast"):
    return {
        "vendor_id": 0x03F0,
        "product_id": pid,
        "path": path,
        "interface_number": interface,
        "usage_page": usage,
        "usage": 0,
        "product_string": product,
        "serial_number": "ABC",
    }


class Handle:
    def __init__(self, fail=None):
        self.fail = fail
        self.features = []
        self.writes = []
        self.closed = False

    def open_path(self, path):
        self.path = path
        if self.fail:
            raise OSError(13, "Permission denied")

    def set_nonblocking(self, _value):
        pass

    def send_feature_report(self, data):
        self.features.append(bytes(data))
        return len(data)

    def write(self, data):
        self.writes.append(bytes(data))
        return len(data)

    def close(self):
        self.closed = True

    def error(self):
        return "falló"


class FakeHid:
    def __init__(self, entries, fail=False):
        self.entries = entries
        self.handle = Handle(fail=fail)

    def enumerate(self):
        return self.entries

    def device(self):
        return self.handle


def test_prefers_the_rgb_controller_and_its_vendor_page():
    plain = DeviceInfo("quadcast2", "HyperX QuadCast 2", "brightness", 0x03F0, 0x09AF, b"a", 0, 0, "", "")
    other = DeviceInfo("quadcast2s", "HyperX QuadCast 2 S", "rgb", 0x03F0, 0x02B5, b"b", 0, 0, "", "")
    right = DeviceInfo("quadcast2s", "HyperX QuadCast 2 S", "rgb", 0x03F0, 0x02B5, b"c", 1, QC2S_USAGE_PAGE, "", "")
    assert select_device([plain, other, right]) is right


def test_quadcast2_uses_interface_zero_and_sends_brightness():
    hid = FakeHid(
        [
            _entry(0x09AF, b"iface1", 1, product="HyperX QuadCast 2 Controller"),
            _entry(0x09AF, b"iface0", 0, product="HyperX QuadCast 2 Controller"),
        ]
    )
    service = LightingService(hid, FakeUsb([]))
    device = service.open_selected()
    assert device is not None
    assert device.path == b"iface0"
    service.send_brightness(100)
    assert hid.handle.features[0][13] == 255
    assert hid.handle.features[1][1:3] == bytes((4, 253))
    service.close()
    assert hid.handle.closed


def test_permission_error_explains_the_udev_rule():
    hid = FakeHid([_entry(0x09AF, b"iface0", 0)], fail=True)
    service = LightingService(hid)
    with pytest.raises(LightingError, match="permiso"):
        service.open_selected()


class FakeUsbHandle:
    def __init__(self):
        self.reports = []
        self.closed = False

    def set_report(self, data):
        self.reports.append(bytes(data))

    def close(self):
        self.closed = True

    def reset(self):
        self.was_reset = True


class FakeUsb:
    def __init__(self, devices, fail=None):
        self._devices = devices
        self.fail = fail
        self.handle = FakeUsbHandle()
        self.opened = None

    def devices(self):
        return self._devices

    def open(self, vid, pid, bus, address):
        if self.fail:
            raise self.fail
        self.opened = (vid, pid, bus, address)
        return self.handle

    def reset(self, vid, pid, bus, address):
        self.reset_at = (vid, pid, bus, address)


def test_quadcast_s_is_found_over_libusb_and_gets_two_colors():
    hid = FakeHid([_entry(0x171F, b"hidraw-iface1", 1, product="HyperX QuadCast S")])
    hid.entries[0]["vendor_id"] = 0x0951
    usb = FakeUsb([(0x0951, 0x171F, 3, 7), (0x046D, 0xC52B, 1, 2)])
    service = LightingService(hid, usb)
    device = service.open_selected()
    assert device is not None
    assert device.model == "quadcasts"
    assert device.lighting == "rgb_s"
    assert usb.opened == (0x0951, 0x171F, 3, 7)
    colors = [(10, 20, 30)] * 54 + [(40, 50, 60)] * 54
    service.send_frame(colors)
    header, data = usb.handle.reports
    assert header[:2] == bytes((0x04, 0xF2))
    assert header[8] == 1
    assert data[:8] == bytes((0x81, 10, 20, 30, 0x81, 40, 50, 60))
    assert len(data) == 64
    with pytest.raises(LightingError):
        service.save_frame(colors)
    service.close()
    assert usb.handle.closed


def test_quadcast_s_permission_error_points_to_udev():
    import errno

    usb = FakeUsb([(0x03F0, 0x0F8B, 1, 4)], fail=OSError(errno.EACCES, "Permission denied"))
    service = LightingService(FakeHid([]), usb)
    with pytest.raises(LightingError, match="permiso"):
        service.open_selected()


def test_real_libusb_loads_and_lists_devices():
    from quadcast.usb import LibUsb, UsbError

    try:
        usb = LibUsb()
    except UsbError:
        pytest.skip("libusb no está instalado aquí")
    assert isinstance(usb.devices(), list)


def test_quadcast2s_writes_a_direct_frame():
    hid = FakeHid([_entry(0x02B5, b"rgb", 1, QC2S_USAGE_PAGE, "HyperX QuadCast 2 S Controller")])
    service = LightingService(hid)
    assert service.open_selected() is not None
    service.send_frame([(9, 8, 7)] * 108)
    assert hid.handle.writes[0][0:3] == bytes((0x44, 0x01, 0x06))
    assert hid.handle.writes[1][4:7] == bytes((9, 8, 7))


def test_quadcast_s_reset_works_with_and_without_an_open_handle():
    usb = FakeUsb([(0x0951, 0x171F, 3, 7)])
    service = LightingService(FakeHid([]), usb)
    service.open_selected()
    assert service.reset_usb()
    assert usb.handle.was_reset
    assert service.device is None

    usb.fail = OSError(5, "Input/output error")
    assert service.reset_usb()
    assert usb.reset_at == (0x0951, 0x171F, 3, 7)
