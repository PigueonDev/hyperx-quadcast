"""libusb por ctypes, para el QuadCast S y el DuoCast.

Linux no deja la interfaz 0 de ese controlador como dispositivo HID, así que
hidraw no la ve. Los informes van como SET_REPORT por el endpoint de control,
igual que en OpenRGB y QuadcastRGB.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import errno

LIBUSB_ERROR_ACCESS = -3
LIBUSB_ERROR_NO_DEVICE = -4
LIBUSB_ERROR_BUSY = -6


class UsbError(OSError):
    def __str__(self) -> str:
        return self.strerror or super().__str__()


class _Descriptor(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_uint8),
        ("bDescriptorType", ctypes.c_uint8),
        ("bcdUSB", ctypes.c_uint16),
        ("bDeviceClass", ctypes.c_uint8),
        ("bDeviceSubClass", ctypes.c_uint8),
        ("bDeviceProtocol", ctypes.c_uint8),
        ("bMaxPacketSize0", ctypes.c_uint8),
        ("idVendor", ctypes.c_uint16),
        ("idProduct", ctypes.c_uint16),
        ("bcdDevice", ctypes.c_uint16),
        ("iManufacturer", ctypes.c_uint8),
        ("iProduct", ctypes.c_uint8),
        ("iSerialNumber", ctypes.c_uint8),
        ("bNumConfigurations", ctypes.c_uint8),
    ]


def _load():
    names = []
    found = ctypes.util.find_library("usb-1.0")
    if found:
        names.append(found)
    names += ["libusb-1.0.so.0", "libusb-1.0.so"]
    for name in names:
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    raise UsbError(errno.ENOENT, "No se encontró libusb-1.0. En CachyOS: sudo pacman -S libusb")


class UsbHandle:
    def __init__(self, owner: "LibUsb", handle):
        self._owner = owner
        self._handle = handle

    def set_report(self, data: bytes) -> None:
        if self._handle is None:
            raise UsbError(errno.ENODEV, "El micrófono no está abierto.")
        lib = self._owner.lib
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        sent = lib.libusb_control_transfer(self._handle, 0x21, 0x09, 0x0300, 0, buf, len(data), 1000)
        if sent < 0:
            raise UsbError(errno.EIO, f"El micrófono rechazó el envío: {self._owner.describe(sent)}")

    def reset(self) -> None:
        """Reinicia el puerto USB del micrófono, como desconectarlo y conectarlo."""
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        lib = self._owner.lib
        lib.libusb_release_interface(handle, 0)
        lib.libusb_reset_device(handle)
        lib.libusb_close(handle)

    def close(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        lib = self._owner.lib
        lib.libusb_release_interface(handle, 0)
        lib.libusb_close(handle)


class LibUsb:
    def __init__(self):
        lib = _load()
        ptr = ctypes.c_void_p
        lib.libusb_init.argtypes = [ctypes.POINTER(ptr)]
        lib.libusb_init.restype = ctypes.c_int
        lib.libusb_get_device_list.argtypes = [ptr, ctypes.POINTER(ctypes.POINTER(ptr))]
        lib.libusb_get_device_list.restype = ctypes.c_ssize_t
        lib.libusb_free_device_list.argtypes = [ctypes.POINTER(ptr), ctypes.c_int]
        lib.libusb_free_device_list.restype = None
        lib.libusb_get_device_descriptor.argtypes = [ptr, ctypes.POINTER(_Descriptor)]
        lib.libusb_get_device_descriptor.restype = ctypes.c_int
        lib.libusb_get_bus_number.argtypes = [ptr]
        lib.libusb_get_bus_number.restype = ctypes.c_uint8
        lib.libusb_get_device_address.argtypes = [ptr]
        lib.libusb_get_device_address.restype = ctypes.c_uint8
        lib.libusb_open.argtypes = [ptr, ctypes.POINTER(ptr)]
        lib.libusb_open.restype = ctypes.c_int
        lib.libusb_close.argtypes = [ptr]
        lib.libusb_close.restype = None
        lib.libusb_set_auto_detach_kernel_driver.argtypes = [ptr, ctypes.c_int]
        lib.libusb_set_auto_detach_kernel_driver.restype = ctypes.c_int
        lib.libusb_claim_interface.argtypes = [ptr, ctypes.c_int]
        lib.libusb_claim_interface.restype = ctypes.c_int
        lib.libusb_release_interface.argtypes = [ptr, ctypes.c_int]
        lib.libusb_release_interface.restype = ctypes.c_int
        lib.libusb_control_transfer.argtypes = [
            ptr,
            ctypes.c_uint8,
            ctypes.c_uint8,
            ctypes.c_uint16,
            ctypes.c_uint16,
            ctypes.POINTER(ctypes.c_ubyte),
            ctypes.c_uint16,
            ctypes.c_uint,
        ]
        lib.libusb_control_transfer.restype = ctypes.c_int
        lib.libusb_reset_device.argtypes = [ptr]
        lib.libusb_reset_device.restype = ctypes.c_int
        lib.libusb_strerror.argtypes = [ctypes.c_int]
        lib.libusb_strerror.restype = ctypes.c_char_p
        ctx = ptr()
        code = lib.libusb_init(ctypes.byref(ctx))
        if code < 0:
            raise UsbError(errno.EIO, "No se pudo iniciar libusb.")
        self.lib = lib
        self._ctx = ctx

    def describe(self, code: int) -> str:
        text = self.lib.libusb_strerror(code)
        return text.decode(errors="replace") if text else str(code)

    def devices(self) -> list[tuple[int, int, int, int]]:
        found: list[tuple[int, int, int, int]] = []
        listing = ctypes.POINTER(ctypes.c_void_p)()
        count = self.lib.libusb_get_device_list(self._ctx, ctypes.byref(listing))
        if count < 0:
            return found
        try:
            for index in range(count):
                device = listing[index]
                descriptor = _Descriptor()
                if self.lib.libusb_get_device_descriptor(device, ctypes.byref(descriptor)) != 0:
                    continue
                found.append(
                    (
                        descriptor.idVendor,
                        descriptor.idProduct,
                        self.lib.libusb_get_bus_number(device),
                        self.lib.libusb_get_device_address(device),
                    )
                )
        finally:
            self.lib.libusb_free_device_list(listing, 1)
        return found

    def reset(self, vid: int, pid: int, bus: int, address: int) -> None:
        handle = self._open_raw(vid, pid, bus, address)
        self.lib.libusb_reset_device(handle)
        self.lib.libusb_close(handle)

    def open(self, vid: int, pid: int, bus: int, address: int) -> UsbHandle:
        lib = self.lib
        handle = self._open_raw(vid, pid, bus, address)
        lib.libusb_set_auto_detach_kernel_driver(handle, 1)
        code = lib.libusb_claim_interface(handle, 0)
        if code < 0:
            lib.libusb_close(handle)
            if code == LIBUSB_ERROR_BUSY:
                raise UsbError(
                    errno.EBUSY,
                    "Otro programa está usando las luces del micrófono (OpenRGB o quadcastrgb). Ciérralo y pulsa «Buscar de nuevo».",
                )
            if code == LIBUSB_ERROR_ACCESS:
                raise UsbError(errno.EACCES, "Permission denied")
            raise UsbError(errno.EIO, f"No se pudo tomar el micrófono: {self.describe(code)}")
        return UsbHandle(self, handle)

    def _open_raw(self, vid: int, pid: int, bus: int, address: int):
        lib = self.lib
        listing = ctypes.POINTER(ctypes.c_void_p)()
        count = lib.libusb_get_device_list(self._ctx, ctypes.byref(listing))
        if count < 0:
            raise UsbError(errno.EIO, "No se pudo leer la lista de USB.")
        handle = ctypes.c_void_p()
        code = None
        try:
            for index in range(count):
                device = listing[index]
                descriptor = _Descriptor()
                if lib.libusb_get_device_descriptor(device, ctypes.byref(descriptor)) != 0:
                    continue
                if (descriptor.idVendor, descriptor.idProduct) != (vid, pid):
                    continue
                if (lib.libusb_get_bus_number(device), lib.libusb_get_device_address(device)) != (bus, address):
                    continue
                code = lib.libusb_open(device, ctypes.byref(handle))
                break
        finally:
            lib.libusb_free_device_list(listing, 1)
        if code is None:
            raise UsbError(errno.ENODEV, "El micrófono se desconectó.")
        if code == LIBUSB_ERROR_ACCESS:
            raise UsbError(errno.EACCES, "Permission denied")
        if code < 0:
            raise UsbError(errno.EIO, f"No se pudo abrir el micrófono: {self.describe(code)}")
        return handle
