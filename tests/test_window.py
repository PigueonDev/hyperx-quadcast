import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from quadcast.audio import AudioDevice, AudioSnapshot
from quadcast.ui import MainWindow


class SilentAudio:
    def __init__(self):
        self.volumes = []
        self.snapshot_value = AudioSnapshot(
            mic=AudioDevice("source", "mic", "HyperX QuadCast 2 Analogue Stereo", 35, False),
            output=AudioDevice("sink", "speakers", "Altavoces internos", 48, False),
            monitor=None,
            default_sink="speakers",
            default_source="mic",
        )

    def snapshot(self):
        return self.snapshot_value

    def set_volume(self, device, percent):
        self.volumes.append((device.name, percent))

    def set_mute(self, device, mute):
        self.muted = mute

    def sync_monitoring(self, desired, apply=True):
        from quadcast.audio import MonitoringState

        return MonitoringState(False, 0, True)

    def set_monitoring(self, percent):
        self.monitoring = percent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _window(qapp, tmp_path, demo):
    audio = SilentAudio()
    window = MainWindow(demo=demo, config_path=tmp_path / "config.json", audio=audio)
    window.resize(1100, 820)
    window.show()
    qapp.processEvents()
    return window, audio


def test_plain_model_offers_brightness_only(qapp, tmp_path):
    window, _audio = _window(qapp, tmp_path, "2")
    assert window.brightness.isEnabled()
    assert not window.flash_button.isEnabled()
    assert not window.preset_bar.isVisible()
    assert not window.save_button.isVisible()
    assert "brillo" in window.light_hint.text()
    assert "Brillo" in window.mic._caption
    window.close()


def test_original_s_offers_color_without_saving(qapp, tmp_path):
    window, _audio = _window(qapp, tmp_path, "s")
    assert window.preset_bar.isVisible()
    assert not window.save_button.isVisible()
    assert "no guarda" in window.light_hint.text()
    window.close()


def test_s_model_offers_color_and_saves_the_choice(qapp, tmp_path):
    window, audio = _window(qapp, tmp_path, "2s")
    assert window.preset_bar.isVisible()
    assert window.save_button.isVisible()
    window._set_color("#112233")
    window.split.setChecked(True)
    qapp.processEvents()
    assert window.bottom_button.isVisible()
    assert "112233" in window.mic._caption
    window.mic_row.slider.setValue(64)
    window._flush_volume()
    assert audio.volumes == [("mic", 64)]
    window.grab().save(str(tmp_path / "window.png"))
    assert (tmp_path / "window.png").stat().st_size > 1000
    window.close()


class BrokenLighting:
    """Un QuadCast S que el sistema ve pero que todavía no se deja abrir."""

    def __init__(self, error):
        from quadcast.ui import _demo_device

        self.device = None
        self.last_error = ""
        self.error = error
        self.resets = 0
        self.found = [_demo_device("s")]

    def open_selected(self):
        from quadcast.lighting import LightingError

        self.last_error = self.error
        raise LightingError(self.error)

    def scan(self):
        return self.found

    def reset_usb(self):
        self.resets += 1
        return True

    def close(self):
        self.device = None


def test_boot_permission_error_waits_instead_of_failing(qapp, tmp_path):
    lighting = BrokenLighting("Sin permiso para abrir el micrófono.")
    window = MainWindow(config_path=tmp_path / "config.json", audio=SilentAudio(), lighting=lighting)
    assert "Conectando" in window.chip.text()
    assert lighting.resets == 0
    window._started -= 60
    window.refresh_devices()
    assert "Sin permiso" in window.chip.text()
    assert not window.fix_permission.isHidden()
    window._shutdown()


def test_unresponsive_quadcast_s_gets_a_usb_reset(qapp, tmp_path):
    lighting = BrokenLighting("El micrófono rechazó el envío: Pipe error")
    window = MainWindow(config_path=tmp_path / "config.json", audio=SilentAudio(), lighting=lighting)
    assert lighting.resets == 1
    assert "Reconectando" in window.chip.text()
    window._last_reset -= 60
    window.refresh_devices()
    window._last_reset -= 60
    window.refresh_devices()
    assert lighting.resets == 2
    window._shutdown()
