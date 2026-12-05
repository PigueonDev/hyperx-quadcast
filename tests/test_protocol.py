from quadcast.protocol import (
    QC2S_LED_COUNT,
    QC2S_PACKET_LEN,
    brightness_reports,
    direct_packets,
    effect_frame,
    parse_color,
    save_packets,
    scale_color,
)


def test_brightness_reports_use_byte_13_and_commit():
    setting, commit = brightness_reports(100)
    assert len(setting) == 65
    assert setting[13] == 255
    assert setting[:13] == bytes(13)
    assert setting[14:] == bytes(51)
    assert commit[1] == 4
    assert commit[2] == 253
    assert commit[0] == 0
    off, _commit = brightness_reports(0)
    assert off[13] == 0
    half, _commit = brightness_reports(50)
    assert half[13] == 128


def test_parse_color_accepts_short_and_long_forms():
    assert parse_color("#abc") == (0xAA, 0xBB, 0xCC)
    assert parse_color("ff00aa") == (255, 0, 170)


def test_direct_packets_place_the_lower_half_where_the_device_reads_it():
    colors = [(index, 0, 1) for index in range(QC2S_LED_COUNT)]
    packets = direct_packets(colors)
    assert len(packets) == 7
    assert packets[0][0:3] == bytes((0x44, 0x01, 0x06))
    assert packets[1][0:3] == bytes((0x44, 0x02, 0x00))
    assert packets[1][4:7] == bytes((0, 0, 1))
    # LED 54 empieza en el paquete 2, byte 46.
    assert packets[3][2] == 2
    assert packets[3][46:49] == bytes((54, 0, 1))
    assert packets[6][4 + 7 * 3] == 107
    assert all(len(packet) == QC2S_PACKET_LEN for packet in packets)


def test_save_packets_follow_the_commit_sequence():
    colors = [(1, 2, 3)] * QC2S_LED_COUNT
    packets = save_packets(colors)
    assert packets[0][0:4] == bytes((0x44, 0x03, 0x01, 0x06))
    assert packets[1][1] == 0x04
    assert packets[-2][0:2] == bytes((0x42, 0x02))
    assert packets[-2][5:7] == bytes((0xE8, 0x03))
    assert packets[-1][0:2] == bytes((0x40, 0x01))
    assert packets[-1][4] == 0xFF


def test_brightness_scales_and_breath_dims_the_same_color():
    assert scale_color((200, 100, 0), 50) == (100, 50, 0)
    solid = effect_frame("solid", (200, 0, 0), (0, 0, 200), True, 100, 0)
    assert solid[0] == (200, 0, 0)
    assert solid[54] == (0, 0, 200)
    dim = effect_frame("breath", (200, 0, 0), (0, 0, 200), False, 100, 0)
    assert dim[0][0] < 80
    assert len(effect_frame("wave", (200, 0, 0), (0, 0, 200), False, 80, 0.25)) == 108
    cycle = effect_frame("cycle", (255, 0, 0), (0, 0, 0), False, 100, 0)
    assert cycle[0][0] > 200
