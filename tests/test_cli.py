from quadcast.__main__ import main
from quadcast.audio import AudioDevice, AudioService, AudioSnapshot
from quadcast.lighting import LightingService


class Handle:
    def __init__(self):
        self.features = []
        self.writes = []

    def open_path(self, path):
        self.path = path

    def set_nonblocking(self, _value):
        pass

    def send_feature_report(self, data):
        self.features.append(bytes(data))
        return len(data)

    def write(self, data):
        self.writes.append(bytes(data))
        return len(data)

    def close(self):
        pass

    def error(self):
        return ""


class FakeHid:
    def __init__(self, pid, interface=0, usage=0, product="HyperX QuadCast"):
        self.handle = Handle()
        self.pid = pid
        self.interface = interface
        self.usage = usage
        self.product = product

    def enumerate(self):
        return [
            {
                "vendor_id": 0x03F0,
                "product_id": self.pid,
                "path": b"mic",
                "interface_number": self.interface,
                "usage_page": self.usage,
                "product_string": self.product,
                "serial_number": "",
            }
        ]

    def device(self):
        return self.handle


class FakeAudio(AudioService):
    def __init__(self):
        self.levels = []
        self.muted = None
        self._snap = AudioSnapshot(
            mic=AudioDevice("source", "mic", "HyperX QuadCast 2", 20, False),
            output=AudioDevice("sink", "speakers", "Altavoces", 30, False),
            monitor=AudioDevice("sink", "phones", "HyperX QuadCast 2", 15, False),
            default_sink="speakers",
            default_source="mic",
        )

    def snapshot(self):
        return self._snap

    def set_volume(self, device, percent):
        self.levels.append((device.name, percent))

    def set_mute(self, device, mute):
        self.muted = (device.name, mute)


def test_status_without_hardware(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(
        "quadcast.__main__.LightingService",
        lambda: LightingService(FakeHid(0, product="Teclado")),
    )
    audio = FakeAudio()
    monkeypatch.setattr("quadcast.__main__.AudioService", lambda: audio)
    assert main(["--status"]) == 0
    out = capsys.readouterr().out
    assert "no conectado" in out
    assert "Altavoces, 30%" in out


def test_brightness_is_sent_to_the_plain_model(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    hid = FakeHid(0x09AF)
    monkeypatch.setattr("quadcast.__main__.LightingService", lambda: LightingService(hid))
    monkeypatch.setattr("quadcast.__main__.AudioService", FakeAudio)
    assert main(["--brightness", "25"]) == 0
    assert hid.handle.features[0][13] == round(25 * 255 / 100)
    assert "Brillo 25%" in capsys.readouterr().out


def test_color_is_refused_on_the_plain_model(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr("quadcast.__main__.LightingService", lambda: LightingService(FakeHid(0x09AF)))
    monkeypatch.setattr("quadcast.__main__.AudioService", FakeAudio)
    assert main(["--color", "ff0000"]) == 1
    assert "solo admite brillo" in capsys.readouterr().err


def test_color_is_sent_to_the_s_model(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    hid = FakeHid(0x02B5, interface=1, usage=0xFF13)
    monkeypatch.setattr("quadcast.__main__.LightingService", lambda: LightingService(hid))
    monkeypatch.setattr("quadcast.__main__.AudioService", FakeAudio)
    assert main(["--color", "#00ff00", "--brightness", "100", "--save"]) == 0
    assert hid.handle.writes[0][0] == 0x44
    assert hid.handle.writes[1][5] == 255
    assert "guardado" in capsys.readouterr().out


def test_volume_commands(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    audio = FakeAudio()
    monkeypatch.setattr("quadcast.__main__.LightingService", lambda: LightingService(FakeHid(0)))
    monkeypatch.setattr("quadcast.__main__.AudioService", lambda: audio)
    assert main(["--mic-volume", "80", "--audio-volume", "40", "--mute-mic"]) == 0
    assert ("mic", 80) in audio.levels
    assert ("speakers", 40) in audio.levels
    assert audio.muted == ("mic", True)


def test_rejects_a_bad_color():
    assert main(["--color", "verde"]) == 2
