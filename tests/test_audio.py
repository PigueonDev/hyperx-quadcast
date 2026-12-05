from quadcast.audio import (
    AudioDevice,
    AudioService,
    build_snapshot,
    choose_microphone,
    monitoring_matches,
    parse_alsa_cards,
    parse_mic_playback,
    parse_pactl_json,
    parse_pactl_text,
)

SOURCES = """
Source #1
	State: RUNNING
	Name: alsa_output.pci-0000_00_1f.3.analog-stereo.monitor
	Description: Monitor of Starship
	Mute: no
	Volume: front-left: 65536 / 100% / 0.00 dB,   front-right: 65536 / 100% / 0.00 dB

Source #2
	State: RUNNING
	Name: alsa_input.usb-HP_Inc._HyperX_QuadCast_2-00.analog-stereo
	Description: HyperX QuadCast 2 Analogue Stereo
	Mute: yes
	Volume: front-left: 32768 / 50% / -18.06 dB,   front-right: 32768 / 50% / -18.06 dB
	Base Volume: 65536 / 100% / 0.00 dB

Source #3
	State: IDLE
	Name: alsa_output.usb-HP_Inc._HyperX_QuadCast_2.analog-stereo.monitor
	Description: Monitor of HyperX QuadCast 2
	Mute: no
	Volume: mono: 65536 / 80% / 0.00 dB
"""

SINKS = """
Sink #4
	Name: alsa_output.usb-HP_Inc._HyperX_QuadCast_2.analog-stereo
	Description: HyperX QuadCast 2 Analogue Stereo
	Mute: no
	Volume: front-left: 98304 / 150% / 10.56 dB,   front-right: 65536 / 100% / 0.00 dB

Sink #5
	Name: alsa_output.pci-0000_00_1f.3.analog-stereo
	Description: Starship/Matisse HD Audio Controller
	Mute: no
	Volume: front-left: 26214 / 40,0% / -23.88 dB,   front-right: 26214 / 40,0% / -23.88 dB
"""


def test_parser_finds_the_microphone_and_ignores_monitors():
    sources = parse_pactl_text(SOURCES, "source")
    mic = choose_microphone(sources, "")
    assert mic is not None
    assert mic.name.endswith("analog-stereo")
    assert mic.volume == 50
    assert mic.mute is True
    sinks = parse_pactl_text(SINKS, "sink")
    snap = build_snapshot(sources, sinks, "alsa_output.pci-0000_00_1f.3.analog-stereo", mic.name)
    assert snap.output is not None and snap.output.volume == 40
    assert snap.monitor is not None and "QuadCast" in snap.monitor.description
    assert snap.monitor.volume == 125


def test_monitor_is_hidden_when_it_is_the_system_output():
    sources = parse_pactl_text(SOURCES, "source")
    sinks = parse_pactl_text(SINKS, "sink")
    snap = build_snapshot(sources, sinks, "alsa_output.usb-HP_Inc._HyperX_QuadCast_2.analog-stereo", "")
    assert snap.monitor is None
    assert snap.output is not None
    assert "QuadCast" in snap.output.description


def test_json_volume_is_averaged():
    devices = parse_pactl_json(
        """
        [{
          "name": "alsa_input.usb-HyperX_QuadCast_2",
          "description": "HyperX QuadCast 2",
          "mute": false,
          "volume": {
            "front-left": {"value_percent": "40%"},
            "front-right": {"value_percent": "60%"}
          }
        }]
        """,
        "source",
    )
    assert devices == [
        AudioDevice("source", "alsa_input.usb-HyperX_QuadCast_2", "HyperX QuadCast 2", 50, False)
    ]


CARDS = """
 0 [PCH            ]: HDA-Intel - HDA Intel PCH
                      HDA Intel PCH at 0xf0000000 irq 140
 1 [S              ]: USB-Audio - HyperX QuadCast S
                      HP, Inc HyperX QuadCast S at usb-0000:00:14.0-1, full speed
"""

MIC_LOUD = """
Simple mixer control 'Mic',0
  Capabilities: pvolume cvolume pswitch pswitch-joined cswitch cswitch-joined
  Playback channels: Front Left - Front Right
  Capture channels: Front Left - Front Right
  Limits: Playback 0 - 17 Capture 0 - 23
  Front Left: Playback 14 [82%] [-1.00dB] [on] Capture 4 [17%] [-14.00dB] [on]
  Front Right: Playback 14 [82%] [-1.00dB] [on] Capture 4 [17%] [-14.00dB] [on]
"""

MIC_OFF = """
  Front Left: Playback 0 [0%] [-30.00dB] [off] Capture 23 [100%] [0.00dB] [on]
  Front Right: Playback 0 [0%] [-30.00dB] [off] Capture 23 [100%] [0.00dB] [on]
"""


def test_quadcast_card_is_found_and_playback_is_separate_from_capture():
    assert parse_alsa_cards(CARDS)[0][0] == "1"
    assert parse_alsa_cards(" 0 [PCH]: HDA\n  Intel\n") == []
    assert parse_mic_playback(MIC_LOUD) == (82, False)
    assert parse_mic_playback(MIC_OFF) == (0, True)
    assert monitoring_matches(0, True, 0)
    assert not monitoring_matches(82, False, 0)
    assert monitoring_matches(47, False, 50)


def test_sync_mutes_only_the_playback_path():
    calls = []
    reading = {"text": MIC_LOUD}

    def amixer(args):
        calls.append(list(args))
        if "sset" in args:
            reading["text"] = MIC_OFF
            return ""
        return reading["text"]

    service = AudioService(cards_reader=lambda: CARDS, amixer=amixer)
    state = service.sync_monitoring(0)
    assert state.present
    assert state.muted
    assert ["-c", "1", "sset", "Mic", "playback", "0%", "mute"] in calls
    calls.clear()
    service.sync_monitoring(0)
    assert calls == [["-c", "1", "sget", "Mic"]]
