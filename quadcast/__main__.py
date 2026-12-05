"""Punto de entrada: ventana de Plasma o comandos de una sola vez."""

from __future__ import annotations

import argparse
import sys

from quadcast import __version__
from quadcast.audio import AudioError, AudioService, AudioSnapshot
from quadcast.config import EFFECTS, load_settings, save_settings
from quadcast.lighting import LightingError, LightingService
from quadcast.protocol import clamp_percent, effect_frame, format_color, parse_color


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="hyperx-quadcast",
        description="Brillo, color y volumen del HyperX QuadCast 2 en Linux.",
    )
    parser.add_argument("--version", action="version", version=f"hyperx-quadcast {__version__}")
    parser.add_argument("--status", action="store_true", help="Muestra el micrófono y los volúmenes")
    parser.add_argument("--brightness", type=int, metavar="0-100", help="Brillo del anillo")
    parser.add_argument("--color", metavar="#RRGGBB", help="Color del QuadCast 2 S")
    parser.add_argument("--bottom-color", metavar="#RRGGBB", help="Color de la mitad inferior")
    parser.add_argument("--split", action="store_true", help="Usa un color distinto abajo")
    parser.add_argument("--effect", choices=EFFECTS, help="Efecto que se guarda en la configuración")
    parser.add_argument("--save", action="store_true", help="Guarda el color fijo en el QuadCast 2 S")
    parser.add_argument("--mic-volume", type=int, metavar="0-150", help="Volumen digital del micrófono")
    parser.add_argument("--audio-volume", type=int, metavar="0-150", help="Volumen de la salida del sistema")
    parser.add_argument("--monitor-volume", type=int, metavar="0-150", help="Volumen de los auriculares del micrófono")
    parser.add_argument("--mute-mic", action="store_true", help="Silencia el micrófono")
    parser.add_argument("--unmute-mic", action="store_true", help="Quita el silencio del micrófono")
    parser.add_argument("--demo", choices=("s", "2", "2s"), help="Abre la ventana sin un micrófono, para ver la interfaz")
    return parser.parse_args(argv)


def _cli_requested(args: argparse.Namespace) -> bool:
    return any(
        (
            args.status,
            args.brightness is not None,
            args.color,
            args.bottom_color,
            args.split,
            args.effect,
            args.save,
            args.mic_volume is not None,
            args.audio_volume is not None,
            args.monitor_volume is not None,
            args.mute_mic,
            args.unmute_mic,
        )
    )


def format_status(audio: AudioSnapshot, device_line: str) -> str:
    lines = [device_line]
    if audio.error:
        lines.append(f"Audio: {audio.error}")
        return "\n".join(lines)
    lines.append(_endpoint("Micrófono", audio.mic, "no aparece en PipeWire"))
    lines.append(_endpoint("Salida del sistema", audio.output, "no hay salida"))
    if audio.monitor is not None:
        lines.append(_endpoint("Auriculares del micrófono", audio.monitor, ""))
    return "\n".join(lines)


def _endpoint(label: str, device, missing: str) -> str:
    if device is None:
        return f"{label}: {missing}"
    state = "silenciado" if device.mute else "activo"
    return f"{label}: {device.description}, {device.volume}%, {state}"


def _validate(args: argparse.Namespace) -> str | None:
    if args.brightness is not None and not 0 <= args.brightness <= 100:
        return "El brillo va de 0 a 100."
    for value, name in (
        (args.mic_volume, "volumen del micrófono"),
        (args.audio_volume, "volumen de audio"),
        (args.monitor_volume, "volumen de monitoreo"),
    ):
        if value is not None and not 0 <= value <= 150:
            return f"El {name} va de 0 a 150."
    if args.mute_mic and args.unmute_mic:
        return "Elige silenciar o activar, no las dos cosas."
    for text in (args.color, args.bottom_color):
        if text:
            try:
                parse_color(text)
            except ValueError as exc:
                return str(exc)
    return None


def run_cli(
    args: argparse.Namespace,
    lighting: LightingService | None = None,
    audio: AudioService | None = None,
) -> int:
    problem = _validate(args)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    lighting = lighting or LightingService()
    audio = audio or AudioService()
    settings = load_settings()
    if args.brightness is not None:
        settings["brightness"] = clamp_percent(args.brightness)
    if args.color:
        settings["color"] = format_color(parse_color(args.color))
    if args.bottom_color:
        settings["bottom"] = format_color(parse_color(args.bottom_color))
        settings["split"] = True
    if args.split:
        settings["split"] = True
    if args.effect:
        settings["effect"] = args.effect
    config_changed = any((args.brightness is not None, args.color, args.bottom_color, args.split, args.effect))
    if config_changed:
        save_settings(settings)
    needs_device = any((args.brightness is not None, args.color, args.bottom_color, args.split, args.save))
    if needs_device:
        code = _apply_light(lighting, settings, args)
        if code != 0:
            return code
    if any(value is not None for value in (args.mic_volume, args.audio_volume, args.monitor_volume)) or args.mute_mic or args.unmute_mic:
        code = _apply_audio(audio, args)
        if code != 0:
            return code
    if args.status or not needs_device:
        print(_status_text(lighting, audio))
    return 0


def _apply_light(lighting: LightingService, settings: dict, args: argparse.Namespace) -> int:
    try:
        device = lighting.open_selected()
    except LightingError as exc:
        print(exc, file=sys.stderr)
        return 1
    if device is None:
        print("No hay un HyperX QuadCast 2 conectado.", file=sys.stderr)
        return 1
    if device.lighting == "none":
        print(f"{device.product} ({device.usb_id}) no tiene un protocolo de luces conocido.", file=sys.stderr)
        lighting.close()
        return 1
    colors = effect_frame(
        "solid",
        parse_color(settings["color"]),
        parse_color(settings["bottom"]),
        bool(settings["split"]),
        int(settings["brightness"]),
        0,
    )
    try:
        if device.lighting == "brightness":
            if (args.color or args.bottom_color or args.split or args.save) and args.brightness is None:
                print("Este QuadCast 2 solo admite brillo, no color.", file=sys.stderr)
                return 1
            if args.color or args.bottom_color or args.split or args.save:
                print("Este QuadCast 2 solo admite brillo; el color no se aplica.", file=sys.stderr)
            lighting.send_brightness(int(settings["brightness"]), commit=True)
            print(f"Brillo {settings['brightness']}% enviado a {device.name}.")
        elif device.lighting == "rgb_s":
            lighting.send_frame(colors)
            print(
                f"Color enviado a {device.name}. Este modelo no lo guarda: para que se mantenga, "
                "deja abierta la ventana del programa (puede quedar en la bandeja)."
            )
        else:
            lighting.send_frame(colors)
            if args.save:
                lighting.save_frame(colors)
                print(f"Color guardado en {device.name}.")
            else:
                print(f"Color enviado a {device.name}.")
    except LightingError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        lighting.close()
    return 0


def _apply_audio(audio: AudioService, args: argparse.Namespace) -> int:
    snapshot = audio.snapshot()
    if snapshot.error:
        print(snapshot.error, file=sys.stderr)
        return 1
    jobs = (
        (args.mic_volume, snapshot.mic, "No aparece el micrófono QuadCast."),
        (args.audio_volume, snapshot.output, "No hay una salida de audio."),
        (args.monitor_volume, snapshot.monitor, "El QuadCast no tiene una salida de auriculares aparte."),
    )
    try:
        for level, device, missing in jobs:
            if level is None:
                continue
            if device is None:
                print(missing, file=sys.stderr)
                return 1
            audio.set_volume(device, level)
        if args.mute_mic or args.unmute_mic:
            if snapshot.mic is None:
                print("No aparece el micrófono QuadCast.", file=sys.stderr)
                return 1
            audio.set_mute(snapshot.mic, args.mute_mic)
    except AudioError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def _status_text(lighting: LightingService, audio: AudioService) -> str:
    error = ""
    device = None
    try:
        device = lighting.open_selected()
    except LightingError as exc:
        error = str(exc)
        device = next((item for item in lighting.scan() if item.model in {"quadcast2", "quadcast2s"}), None)
    if device is None and not error:
        device = next((item for item in lighting.scan() if item.model == "unknown"), None)
    if lighting.device is not None:
        lighting.close()
    if device is None:
        line = "Micrófono USB: no conectado"
    else:
        kind = {
            "rgb": "color",
            "rgb_s": "color, mientras la ventana del programa esté abierta",
            "brightness": "brillo",
            "none": "sin control de luces",
        }[device.lighting]
        line = f"Micrófono USB: {device.name} ({device.usb_id}), luces: {kind}"
        if error:
            line = f"{line}\n{error}"
    return format_status(audio.snapshot(), line)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.demo and not _cli_requested(args):
        from quadcast.ui import run_gui

        return run_gui(demo=args.demo)
    if _cli_requested(args):
        return run_cli(args)
    from quadcast.ui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
