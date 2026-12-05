"""Volumen del QuadCast y de la salida de PipeWire, vía pactl.

CachyOS con KDE Plasma usa PipeWire. El mezclador de Plasma y este programa
hablan con el mismo servidor a través de pactl.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


class AudioError(RuntimeError):
    pass


@dataclass
class AudioDevice:
    kind: str
    name: str
    description: str
    volume: int
    mute: bool


@dataclass
class AudioSnapshot:
    mic: AudioDevice | None
    output: AudioDevice | None
    monitor: AudioDevice | None
    default_sink: str
    default_source: str
    error: str | None = None


_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")


def is_quadcast(name: str, description: str) -> bool:
    blob = f"{name} {description}".lower().replace(" ", "")
    return "quadcast" in blob


def _average_percent(text: str) -> int | None:
    found = [float(match.replace(",", ".")) for match in _PERCENT.findall(text)]
    if not found:
        return None
    return int(round(sum(found) / len(found)))


def _volume_from_json(volume) -> int:
    if not isinstance(volume, dict):
        return 0
    percents: list[float] = []
    for channel in volume.values():
        if isinstance(channel, dict) and "value_percent" in channel:
            parsed = _average_percent(str(channel["value_percent"]))
            if parsed is not None:
                percents.append(parsed)
        elif isinstance(channel, (int, float)):
            percents.append(float(channel))
    if not percents:
        return 0
    return int(round(sum(percents) / len(percents)))


def _device_from_mapping(kind: str, item: dict) -> AudioDevice | None:
    name = item.get("name")
    if not name:
        return None
    description = item.get("description") or name
    return AudioDevice(
        kind=kind,
        name=str(name),
        description=str(description),
        volume=_volume_from_json(item.get("volume")),
        mute=bool(item.get("mute", False)),
    )


def parse_pactl_json(text: str, kind: str) -> list[AudioDevice]:
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get(kind) or data.get(f"{kind}s") or []
    devices: list[AudioDevice] = []
    for item in data:
        if isinstance(item, dict):
            device = _device_from_mapping(kind, item)
            if device is not None:
                devices.append(device)
    return devices


def parse_pactl_text(text: str, kind: str) -> list[AudioDevice]:
    title = "Source" if kind == "source" else "Sink"
    chunks = re.split(rf"\n(?={title} #)", "\n" + text)
    devices: list[AudioDevice] = []
    for chunk in chunks:
        if f"{title} #" not in chunk and "Name:" not in chunk:
            continue
        name = _field(chunk, "Name")
        if not name:
            continue
        description = _field(chunk, "Description") or name
        mute = (_field(chunk, "Mute") or "").lower() == "yes"
        volume_line = ""
        for line in chunk.splitlines():
            stripped = line.strip()
            if stripped.startswith("Volume:"):
                volume_line = stripped
                break
        devices.append(
            AudioDevice(
                kind=kind,
                name=name,
                description=description,
                volume=_average_percent(volume_line) or 0,
                mute=mute,
            )
        )
    return devices


def _field(chunk: str, label: str) -> str:
    match = re.search(rf"^\s*{label}:\s*(.+)$", chunk, re.MULTILINE)
    return match.group(1).strip() if match else ""


def choose_microphone(sources: list[AudioDevice], default_source: str) -> AudioDevice | None:
    found = [
        device
        for device in sources
        if is_quadcast(device.name, device.description) and ".monitor" not in device.name
    ]
    return _prefer(found, default_source)


def choose_monitor(sinks: list[AudioDevice]) -> AudioDevice | None:
    found = [device for device in sinks if is_quadcast(device.name, device.description)]
    return found[0] if found else None


@dataclass
class MonitoringState:
    present: bool
    percent: int
    muted: bool
    error: str | None = None


def parse_alsa_cards(text: str) -> list[tuple[str, str]]:
    """Tarjetas cuyo nombre contiene QuadCast. Devuelve (número, descripción)."""
    cards: list[tuple[str, str]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        match = re.match(r"\s*(\d+)\s+\[", lines[index])
        if match is None:
            index += 1
            continue
        description = lines[index + 1].strip() if index + 1 < len(lines) else ""
        if is_quadcast(lines[index], description):
            cards.append((match.group(1), description or lines[index].strip()))
        index += 2
    return cards


def parse_mic_playback(text: str) -> tuple[int, bool] | None:
    """Porcentaje y silencio del control Playback de Mic, sin tocar la captura."""
    percents: list[int] = []
    muted: bool | None = None
    for line in text.splitlines():
        playback = line.split("Capture")[0]
        if "Playback" not in playback or "%" not in playback:
            continue
        percents.extend(int(value) for value in re.findall(r"\[(\d+)%\]", playback))
        switches = re.findall(r"\[(on|off)\]", playback)
        if switches:
            muted = switches[-1] == "off"
    if not percents:
        return None
    return int(round(sum(percents) / len(percents))), bool(muted)


def monitoring_matches(percent: int, muted: bool, desired: int) -> bool:
    """El control del QuadCast tiene pocos pasos, así que 8 puntos cuentan como el mismo nivel."""
    if desired <= 0:
        return muted or percent == 0
    return (not muted) and abs(percent - desired) <= 8


def choose_output(sinks: list[AudioDevice], default_sink: str) -> AudioDevice | None:
    if not sinks:
        return None
    for device in sinks:
        if device.name == default_sink:
            return device
    return sinks[0]


def _prefer(devices: list[AudioDevice], default_name: str) -> AudioDevice | None:
    if not devices:
        return None
    for device in devices:
        if device.name == default_name:
            return device
    stereo = [device for device in devices if "stereo" in device.name]
    return stereo[0] if stereo else devices[0]


def build_snapshot(
    sources: list[AudioDevice],
    sinks: list[AudioDevice],
    default_sink: str,
    default_source: str,
    error: str | None = None,
) -> AudioSnapshot:
    mic = choose_microphone(sources, default_source)
    monitor = choose_monitor(sinks)
    output = choose_output(sinks, default_sink)
    if monitor is not None and output is not None and monitor.name == output.name:
        monitor = None
    return AudioSnapshot(
        mic=mic,
        output=output,
        monitor=monitor,
        default_sink=default_sink.strip(),
        default_source=default_source.strip(),
        error=error,
    )


def _command_env() -> dict[str, str]:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


def _read_cards() -> str:
    try:
        return Path("/proc/asound/cards").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _run_amixer(args: list[str]) -> str:
    try:
        proc = subprocess.run(
            ["amixer", *args],
            check=False,
            capture_output=True,
            text=True,
            env=_command_env(),
            timeout=2,
        )
    except FileNotFoundError as exc:
        raise AudioError("Falta amixer. En CachyOS: sudo pacman -S alsa-utils") from exc
    except subprocess.TimeoutExpired as exc:
        raise AudioError("El mezclador de ALSA no respondió.") from exc
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "amixer falló"
        raise AudioError(detail)
    return proc.stdout


def _run_pactl(args: list[str]) -> str:
    try:
        proc = subprocess.run(
            ["pactl", *args],
            check=False,
            capture_output=True,
            text=True,
            env=_command_env(),
            timeout=2,
        )
    except FileNotFoundError as exc:
        raise AudioError("No está instalado pactl. En CachyOS hace falta pipewire-pulse.") from exc
    except subprocess.TimeoutExpired as exc:
        raise AudioError("PipeWire no respondió.") from exc
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "pactl falló"
        raise AudioError(detail)
    return proc.stdout


class AudioService:
    def __init__(self, runner=None, cards_reader=None, amixer=None):
        self._run = runner or _run_pactl
        self._cards = cards_reader or _read_cards
        self._amixer = amixer or _run_amixer

    def snapshot(self) -> AudioSnapshot:
        try:
            sources = self._list("source")
            sinks = self._list("sink")
            default_sink = self._run(["get-default-sink"])
            default_source = self._run(["get-default-source"])
        except AudioError as exc:
            return AudioSnapshot(None, None, None, "", "", str(exc))
        return build_snapshot(sources, sinks, default_sink, default_source)

    def set_volume(self, device: AudioDevice, percent: int) -> None:
        level = max(0, min(150, int(percent)))
        verb = "set-source-volume" if device.kind == "source" else "set-sink-volume"
        self._run([verb, device.name, f"{level}%"])

    def quadcast_card(self) -> str | None:
        found = parse_alsa_cards(self._cards())
        return found[0][0] if found else None

    def sync_monitoring(self, desired: int, apply: bool = True) -> MonitoringState:
        """Lee el monitoreo y, si hace falta, lo deja en el nivel guardado.

        Solo cambia «Mic Playback». La captura, que es el volumen de grabación, no se toca.
        """
        card = self.quadcast_card()
        if card is None:
            return MonitoringState(False, 0, True)
        level = max(0, min(100, int(desired)))
        try:
            parsed = parse_mic_playback(self._amixer(["-c", card, "sget", "Mic"]))
        except AudioError as exc:
            return MonitoringState(False, level, level == 0, str(exc))
        if parsed is None:
            return MonitoringState(False, level, level == 0, "Este micrófono no tiene monitoreo por auriculares.")
        percent, muted = parsed
        if apply and not monitoring_matches(percent, muted, level):
            try:
                self.set_monitoring(level)
            except AudioError as exc:
                return MonitoringState(True, percent, muted, str(exc))
            return MonitoringState(True, level, level == 0)
        return MonitoringState(True, percent, muted)

    def set_monitoring(self, percent: int) -> None:
        card = self.quadcast_card()
        if card is None:
            raise AudioError("No encuentro el QuadCast en el mezclador de ALSA.")
        level = max(0, min(100, int(percent)))
        switch = "mute" if level == 0 else "unmute"
        self._amixer(["-c", card, "sset", "Mic", "playback", f"{level}%", switch])

    def set_mute(self, device: AudioDevice, mute: bool) -> None:
        verb = "set-source-mute" if device.kind == "source" else "set-sink-mute"
        self._run([verb, device.name, "1" if mute else "0"])

    def _list(self, kind: str) -> list[AudioDevice]:
        try:
            text = self._run(["-f", "json", "list", f"{kind}s"])
            if text.strip().startswith(("{", "[")):
                return parse_pactl_json(text, kind)
        except (AudioError, json.JSONDecodeError):
            pass
        text = self._run(["list", f"{kind}s"])
        return parse_pactl_text(text, kind)
