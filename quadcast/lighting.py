"""Apertura del controlador USB y envío de los informes de luz."""

from __future__ import annotations

import os
from dataclasses import dataclass

from quadcast.protocol import (
    KNOWN_IDS,
    QC2S_USAGE_PAGE,
    QC2S_ZONE_SPLIT,
    brightness_reports,
    direct_packets,
    quadcast_s_packets,
    save_packets,
)

COLOR_LIGHTING = {"rgb", "rgb_s"}
_PREFERENCE = ("quadcast2s", "quadcasts", "quadcast2")


class LightingError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeviceInfo:
    model: str
    name: str
    lighting: str
    vid: int
    pid: int
    path: bytes
    interface: int
    usage_page: int
    product: str
    serial: str

    @property
    def usb_id(self) -> str:
        return f"{self.vid:04x}:{self.pid:04x}"


def select_device(devices: list[DeviceInfo]) -> DeviceInfo | None:
    for model in _PREFERENCE:
        pool = [device for device in devices if device.model == model]
        if not pool:
            continue
        if model == "quadcast2s":
            pool = [device for device in pool if device.usage_page == QC2S_USAGE_PAGE] or pool
            return ([device for device in pool if device.interface == 1] or pool)[0]
        if model == "quadcast2":
            return ([device for device in pool if device.interface == 0] or pool)[0]
        return pool[0]
    return None


def _as_bytes(path) -> bytes:
    if isinstance(path, bytes):
        return path
    return os.fsencode(path)


def _usb_location(path: bytes) -> tuple[int, int]:
    _prefix, bus, address = path.decode().split(":")
    return int(bus), int(address)


class LightingService:
    def __init__(self, hid_module=None, usb=None):
        self._hid = hid_module
        self._usb = usb
        self._usb_checked = usb is not None
        self.device: DeviceInfo | None = None
        self._handle = None
        self.last_error = ""

    def scan(self) -> list[DeviceInfo]:
        found: list[DeviceInfo] = []
        try:
            hid = self._module()
            entries = hid.enumerate()
        except LightingError as exc:
            self.last_error = str(exc)
            entries = []
        except OSError as exc:
            self.last_error = f"No se pudo enumerar HID: {exc}"
            entries = []
        for entry in entries:
            described = self._describe(entry)
            if described is not None:
                found.append(described)
        usb = self._usb_backend()
        hid_s = [device for device in found if device.model == "quadcasts"]
        found = [device for device in found if device.model != "quadcasts"]
        if usb is None:
            found += [
                DeviceInfo("unknown", device.name, "none", device.vid, device.pid, device.path,
                           device.interface, device.usage_page, device.product, device.serial)
                for device in hid_s
            ]
            return found
        for vid, pid, bus, address in usb.devices():
            known = KNOWN_IDS.get((vid, pid))
            if known is None or known[2] != "rgb_s":
                continue
            model, name, lighting = known
            found.append(
                DeviceInfo(model, name, lighting, vid, pid, f"usb:{bus}:{address}".encode(), 0, 0, name, "")
            )
        return found

    def open_selected(self) -> DeviceInfo | None:
        chosen = select_device(self.scan())
        if chosen is None:
            self.close()
            return None
        if self.device and self._handle is not None and self.device.path == chosen.path:
            return self.device
        self.close()
        try:
            if chosen.model == "quadcasts":
                bus, address = _usb_location(chosen.path)
                handle = self._usb_backend().open(chosen.vid, chosen.pid, bus, address)
            else:
                handle = self._module().device()
                handle.open_path(chosen.path)
                if hasattr(handle, "set_nonblocking"):
                    handle.set_nonblocking(True)
        except OSError as exc:
            self.last_error = _open_error(exc)
            self.device = None
            self._handle = None
            raise LightingError(self.last_error) from exc
        self._handle = handle
        self.device = chosen
        self.last_error = ""
        return chosen

    def close(self) -> None:
        handle = self._handle
        self._handle = None
        self.device = None
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass

    def reset_usb(self) -> bool:
        """Reinicia el puerto del QuadCast S. Devuelve True si se pudo pedir el reinicio."""
        handle = self._handle
        device = self.device
        if device is not None and device.model == "quadcasts" and hasattr(handle, "reset"):
            self._handle = None
            self.device = None
            try:
                handle.reset()
                return True
            except OSError:
                return False
        self.close()
        usb = self._usb_backend()
        if usb is None:
            return False
        target = next((item for item in self.scan() if item.model == "quadcasts"), None)
        if target is None:
            return False
        bus, address = _usb_location(target.path)
        try:
            usb.reset(target.vid, target.pid, bus, address)
        except OSError:
            return False
        return True

    def send_brightness(self, percent: int, commit: bool = True) -> None:
        reports = brightness_reports(percent)
        if not commit:
            reports = reports[:1]
        self._features(reports)

    def send_frame(self, colors) -> None:
        if self.device is not None and self.device.model == "quadcasts":
            handle = self._require()
            try:
                for report in quadcast_s_packets(colors[0], colors[QC2S_ZONE_SPLIT]):
                    handle.set_report(report)
            except OSError as exc:
                self.last_error = str(exc)
                raise LightingError(self.last_error) from exc
            return
        self._writes(direct_packets(colors))

    def save_frame(self, colors) -> None:
        if self.device is None or self.device.lighting != "rgb":
            raise LightingError("Este micrófono no guarda el color.")
        self._writes(save_packets(colors))

    def _features(self, reports: list[bytes]) -> None:
        handle = self._require()
        for report in reports:
            count = handle.send_feature_report(list(report))
            if isinstance(count, int) and count < 0:
                raise LightingError(self._hid_error(handle))

    def _writes(self, reports: list[bytes]) -> None:
        handle = self._require()
        for report in reports:
            count = handle.write(list(report))
            if isinstance(count, int) and count < 0:
                raise LightingError(self._hid_error(handle))

    def _require(self):
        if self._handle is None or self.device is None:
            raise LightingError("El micrófono no está abierto.")
        return self._handle

    def _hid_error(self, handle) -> str:
        detail = ""
        if hasattr(handle, "error"):
            detail = str(handle.error() or "")
        self.last_error = detail or "El micrófono rechazó el informe."
        return self.last_error

    def _usb_backend(self):
        if self._usb_checked:
            return self._usb
        self._usb_checked = True
        try:
            from quadcast.usb import LibUsb

            self._usb = LibUsb()
        except OSError:
            self._usb = None
        return self._usb

    def _module(self):
        if self._hid is not None:
            return self._hid
        try:
            import hid
        except ImportError as exc:
            raise LightingError(
                "Falta python-hidapi. En CachyOS: sudo pacman -S python-hidapi hidapi"
            ) from exc
        if not hasattr(hid, "enumerate") or not hasattr(hid, "device"):
            raise LightingError(
                "La biblioteca hid instalada no es python-hidapi. "
                "En CachyOS instala ese paquete, no python-hid."
            )
        self._hid = hid
        return hid

    @staticmethod
    def _describe(entry: dict) -> DeviceInfo | None:
        vid = int(entry.get("vendor_id") or 0)
        pid = int(entry.get("product_id") or 0)
        product = entry.get("product_string") or ""
        known = KNOWN_IDS.get((vid, pid))
        if known is None and "quadcast" not in product.lower():
            return None
        if known is None:
            model, name, lighting = "unknown", product or "HyperX QuadCast", "none"
        else:
            model, name, lighting = known
        path = entry.get("path")
        if path is None:
            return None
        interface = entry.get("interface_number")
        usage_page = entry.get("usage_page")
        return DeviceInfo(
            model=model,
            name=name,
            lighting=lighting,
            vid=vid,
            pid=pid,
            path=_as_bytes(path),
            interface=-1 if interface is None else int(interface),
            usage_page=0 if usage_page is None else int(usage_page),
            product=product or name,
            serial=entry.get("serial_number") or "",
        )


def _open_error(exc: OSError) -> str:
    text = str(exc).lower()
    code = getattr(exc, "errno", None)
    if code in {1, 13} or "permission" in text or "denied" in text:
        return (
            "Sin permiso para abrir el micrófono. Instala la regla udev y vuelve a conectarlo. "
            f"Detalle: {exc}"
        )
    if code == 16:
        return str(exc)
    return f"No se pudo abrir el micrófono: {exc}"
