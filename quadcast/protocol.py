"""Informes USB del anillo de luz.

QuadCast 2 (03f0:09af) recibe un informe HID de características de 65 bytes.
El byte 13 es el brillo. Un segundo informe confirma el cambio. Ese modelo
no acepta un color: el tono del anillo lo fija el micrófono.

QuadCast 2 S (03f0:02b5) recibe informes de salida de 64 bytes, con
identificador 0x44. Hay 108 LED. Hay que repetir el cuadro mientras se
quiere un color distinto del que está guardado en el micrófono.

QuadCast S y DuoCast reciben, por la interfaz 0, un encabezado y un paquete
con dos colores: arriba y abajo. Hay que repetirlos sin pausa larga; si se
dejan de enviar, el micrófono vuelve a su efecto propio.
"""

from __future__ import annotations

import colorsys
import math

QC2_VID = 0x03F0
QC2_PID = 0x09AF
QC2S_PID = 0x02B5

QC2_REPORT_LEN = 65
QC2S_PACKET_LEN = 64
QC2S_REPORT_ID = 0x44
QC2S_LED_COUNT = 108
QC2S_LEDS_PER_PACKET = 20
QC2S_ZONE_SPLIT = 54
QC2S_USAGE_PAGE = 0xFF13

QCS_PACKET_LEN = 64
KINGSTON_VID = 0x0951
QCS_IDS = (
    (KINGSTON_VID, 0x171F),
    (QC2_VID, 0x0F8B),
    (QC2_VID, 0x068C),
    (QC2_VID, 0x0294),
    (QC2_VID, 0x028C),
    (QC2_VID, 0x048C),
    (QC2_VID, 0x0D8B),
)
DUOCAST_ID = (QC2_VID, 0x098C)

KNOWN_IDS = {
    (QC2_VID, QC2_PID): ("quadcast2", "HyperX QuadCast 2", "brightness"),
    (QC2_VID, QC2S_PID): ("quadcast2s", "HyperX QuadCast 2 S", "rgb"),
    **{ids: ("quadcasts", "HyperX QuadCast S", "rgb_s") for ids in QCS_IDS},
    DUOCAST_ID: ("quadcasts", "HyperX DuoCast", "rgb_s"),
}


def clamp_percent(value: int) -> int:
    return max(0, min(100, int(value)))


def parse_color(text: str) -> tuple[int, int, int]:
    raw = text.strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in raw):
        raise ValueError(f"Color inválido: {text}")
    return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))


def format_color(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def scale_color(rgb: tuple[int, int, int], percent: float) -> tuple[int, int, int]:
    factor = max(0.0, min(100.0, float(percent))) / 100.0
    return tuple(max(0, min(255, int(round(channel * factor)))) for channel in rgb)


def brightness_reports(percent: int) -> list[bytes]:
    """Informe de brillo y el informe que lo confirma, para el QuadCast 2."""
    level = int(round(clamp_percent(percent) * 255 / 100))
    setting = bytearray(QC2_REPORT_LEN)
    setting[13] = level
    commit = bytearray(QC2_REPORT_LEN)
    commit[1] = 4
    commit[2] = 253
    return [bytes(setting), bytes(commit)]


def build_led_frame(
    top: tuple[int, int, int],
    bottom: tuple[int, int, int],
    split: bool,
    brightness: float,
) -> list[tuple[int, int, int]]:
    upper = scale_color(top, brightness)
    lower = scale_color(bottom if split else top, brightness)
    return [upper] * QC2S_ZONE_SPLIT + [lower] * (QC2S_LED_COUNT - QC2S_ZONE_SPLIT)


def _pack(colors: list[tuple[int, int, int]], command: int) -> list[bytes]:
    if len(colors) != QC2S_LED_COUNT:
        raise ValueError(f"Se esperaban {QC2S_LED_COUNT} LED y llegaron {len(colors)}")
    packets: list[bytes] = []
    total = 0
    for index in range(6):
        buf = bytearray(QC2S_PACKET_LEN)
        buf[0] = QC2S_REPORT_ID
        buf[1] = command
        buf[2] = index
        slot = 0
        while slot < QC2S_LEDS_PER_PACKET and total < QC2S_LED_COUNT:
            red, green, blue = colors[total]
            base = 4 + 3 * slot
            buf[base] = red
            buf[base + 1] = green
            buf[base + 2] = blue
            slot += 1
            total += 1
        packets.append(bytes(buf))
    return packets


def direct_packets(colors: list[tuple[int, int, int]]) -> list[bytes]:
    header = bytearray(QC2S_PACKET_LEN)
    header[0] = QC2S_REPORT_ID
    header[1] = 0x01
    header[2] = 0x06
    return [bytes(header), *_pack(colors, 0x02)]


def save_packets(colors: list[tuple[int, int, int]]) -> list[bytes]:
    header = bytearray(QC2S_PACKET_LEN)
    header[0] = QC2S_REPORT_ID
    header[1] = 0x03
    header[2] = 0x01
    header[3] = 0x06
    timing = bytearray(QC2S_PACKET_LEN)
    timing[0] = 0x42
    timing[1] = 0x02
    timing[5] = 0xE8
    timing[6] = 0x03
    end = bytearray(QC2S_PACKET_LEN)
    end[0] = 0x40
    end[1] = 0x01
    end[4] = 0xFF
    return [bytes(header), *_pack(colors, 0x04), bytes(timing), bytes(end)]


def quadcast_s_packets(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> list[bytes]:
    header = bytearray(QCS_PACKET_LEN)
    header[0] = 0x04
    header[1] = 0xF2
    header[8] = 0x01
    data = bytearray(QCS_PACKET_LEN)
    data[0] = 0x81
    data[1:4] = bytes(top)
    data[4] = 0x81
    data[5:8] = bytes(bottom)
    return [bytes(header), bytes(data)]


def _mix(
    dim: tuple[int, int, int],
    hot: tuple[int, int, int],
    amount: float,
) -> tuple[int, int, int]:
    return tuple(int(round(dim[i] + (hot[i] - dim[i]) * amount)) for i in range(3))


def effect_frame(
    effect: str,
    top: tuple[int, int, int],
    bottom: tuple[int, int, int],
    split: bool,
    brightness: int,
    phase: float,
) -> list[tuple[int, int, int]]:
    level = clamp_percent(brightness)
    if effect == "breath":
        wave = 0.12 + 0.88 * (0.5 - 0.5 * math.cos(phase * 2 * math.pi))
        return build_led_frame(top, bottom, split, level * wave)
    if effect == "cycle":
        hue, saturation, _value = colorsys.rgb_to_hsv(*(channel / 255 for channel in top))
        saturation = max(saturation, 0.85)
        value = level / 100
        shifted = colorsys.hsv_to_rgb((hue + phase) % 1, saturation, value)
        top_rgb = tuple(int(round(channel * 255)) for channel in shifted)
        if split:
            other = colorsys.hsv_to_rgb((hue + phase + 0.5) % 1, saturation, value)
            bottom_rgb = tuple(int(round(channel * 255)) for channel in other)
        else:
            bottom_rgb = top_rgb
        return build_led_frame(top_rgb, bottom_rgb, split, 100)
    if effect == "wave":
        colors: list[tuple[int, int, int]] = []
        center = (phase % 1) * QC2S_LED_COUNT
        for index in range(QC2S_LED_COUNT):
            source = top if (not split or index < QC2S_ZONE_SPLIT) else bottom
            ahead = (index - center) % QC2S_LED_COUNT
            behind = (center - index) % QC2S_LED_COUNT
            distance = min(ahead, behind)
            amount = max(0.0, 1 - distance / 14)
            amount *= amount
            dim = scale_color(source, level * 0.1)
            hot = scale_color(source, level)
            colors.append(_mix(dim, hot, amount))
        return colors
    return build_led_frame(top, bottom, split, level)
