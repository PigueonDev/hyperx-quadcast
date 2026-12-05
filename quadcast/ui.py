"""Ventana para KDE Plasma."""

from __future__ import annotations

import logging
import math
import sys
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QProcess, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPalette, QPen, QPixmap, QPolygonF, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from quadcast import __version__
from quadcast.audio import AudioError, AudioService, AudioSnapshot
from quadcast.config import load_settings, save_settings
from quadcast.lighting import COLOR_LIGHTING, DeviceInfo, LightingError, LightingService
from quadcast.mic3d import Mic3DWidget
from quadcast.protocol import QC2_PID, QC2_VID, QC2S_PID, QC2S_USAGE_PAGE, effect_frame, format_color, parse_color

ROOT = Path(__file__).resolve().parents[1]
ICON_PATH = Path(__file__).resolve().parent / "assets" / "icon.svg"
STARTUP_GRACE = 45.0
RESET_COOLDOWN = 15.0
MAX_RESETS = 2

log = logging.getLogger("quadcast")

PRESETS = (
    ("Rojo HyperX", "#F0263A"),
    ("Ámbar", "#FF8A00"),
    ("Blanco cálido", "#F4F1EA"),
    ("Menta", "#1FCB8A"),
    ("Cian", "#18C8E8"),
    ("Azul", "#3D7EFF"),
    ("Violeta", "#8B5CFF"),
    ("Magenta", "#E021C8"),
)
BRIGHTNESS_PRESETS = (("Apagar", 0), ("Tenue", 22), ("Medio", 55), ("Alto", 100))
EFFECT_LABELS = (
    ("solid", "Fijo"),
    ("breath", "Respiración"),
    ("cycle", "Ciclo"),
    ("wave", "Onda"),
)


def app_icon() -> QIcon:
    icon = QIcon(str(ICON_PATH))
    if not icon.isNull():
        return icon
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor("#2b3035"))
    return QIcon(pixmap)


def autostart_path() -> Path:
    import os

    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "autostart" / "hyperx-quadcast.desktop"


def _demo_device(kind: str) -> DeviceInfo:
    if kind == "s":
        return DeviceInfo(
            model="quadcasts",
            name="HyperX QuadCast S",
            lighting="rgb_s",
            vid=0x0951,
            pid=0x171F,
            path=b"usb:1:9",
            interface=0,
            usage_page=0,
            product="HyperX QuadCast S",
            serial="demo",
        )
    if kind == "2s":
        return DeviceInfo(
            model="quadcast2s",
            name="HyperX QuadCast 2 S",
            lighting="rgb",
            vid=QC2_VID,
            pid=QC2S_PID,
            path=b"demo-2s",
            interface=1,
            usage_page=QC2S_USAGE_PAGE,
            product="HyperX QuadCast 2 S Controller",
            serial="demo",
        )
    return DeviceInfo(
        model="quadcast2",
        name="HyperX QuadCast 2",
        lighting="brightness",
        vid=QC2_VID,
        pid=QC2_PID,
        path=b"demo-2",
        interface=0,
        usage_page=0,
        product="HyperX QuadCast 2 Controller",
        serial="demo",
    )


def _rgba(color: QColor, alpha: int) -> str:
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})"


def _readable_accent(color: QColor, fallback: QColor) -> QColor:
    if max(color.red(), color.green(), color.blue()) < 60:
        return QColor(fallback)
    return QColor(color)


class Swatch(QPushButton):
    def __init__(self, color: str, parent=None, size: int = 30):
        super().__init__(parent)
        self.color = QColor(color)
        self.selected = False
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setStyleSheet("QPushButton { border: none; background: transparent; }")

    def set_color(self, color: QColor) -> None:
        self.color = QColor(color)
        self.update()

    def set_selected(self, selected: bool) -> None:
        if selected != self.selected:
            self.selected = selected
            self.update()

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        outer = QRectF(1.5, 1.5, side - 3, side - 3)
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        if self.selected:
            painter.setPen(QPen(ink, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(outer)
        inset = side * (0.18 if self.selected else (0.06 if self._hover else 0.1))
        inner = outer.adjusted(inset, inset, -inset, -inset)
        edge = QColor(ink)
        edge.setAlpha(45)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(self.color)
        painter.drawEllipse(inner)
        shine = QColor(255, 255, 255, 60)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shine)
        painter.drawEllipse(QRectF(inner.left() + inner.width() * 0.22, inner.top() + inner.height() * 0.14, inner.width() * 0.34, inner.height() * 0.22))


class Segmented(QFrame):
    """Fila de botones exclusivos con la misma interfaz que un QComboBox sencillo."""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("segmented")
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._data: list[object] = []
        self._group.idClicked.connect(self._on_clicked)

    def addItem(self, text: str, data=None) -> None:
        button = QPushButton(text)
        button.setObjectName("segment")
        button.setCheckable(True)
        button.setAutoDefault(False)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        index = len(self._data)
        self._group.addButton(button, index)
        self._layout.addWidget(button)
        self._data.append(data)
        if index == 0:
            button.setChecked(True)

    def count(self) -> int:
        return len(self._data)

    def currentIndex(self) -> int:
        return self._group.checkedId()

    def currentData(self):
        index = self.currentIndex()
        return self._data[index] if 0 <= index < len(self._data) else None

    def findData(self, data) -> int:
        try:
            return self._data.index(data)
        except ValueError:
            return -1

    def setCurrentIndex(self, index: int) -> None:
        button = self._group.button(index)
        if button is None or button.isChecked():
            return
        button.setChecked(True)
        if not self.signalsBlocked():
            self.currentIndexChanged.emit(index)

    def _on_clicked(self, index: int) -> None:
        self.currentIndexChanged.emit(index)


class Toggle(QCheckBox):
    TRACK_W = 38
    TRACK_H = 22

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        return QSize(self.TRACK_W + 12 + metrics.horizontalAdvance(self.text()) + 4, max(self.TRACK_H + 4, metrics.height() + 4))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        ink = palette.color(QPalette.ColorRole.WindowText)
        accent = palette.color(QPalette.ColorRole.Highlight)
        top = (self.height() - self.TRACK_H) / 2
        track = QRectF(1, top, self.TRACK_W, self.TRACK_H)
        if self.isChecked():
            fill = QColor(accent)
        else:
            fill = QColor(ink)
            fill.setAlpha(55)
        if not self.isEnabled():
            fill.setAlpha(40)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(track, self.TRACK_H / 2, self.TRACK_H / 2)
        knob = self.TRACK_H - 6
        x = track.right() - knob - 3 if self.isChecked() else track.left() + 3
        painter.setBrush(QColor(255, 255, 255) if self.isEnabled() else QColor(200, 200, 200))
        painter.drawEllipse(QRectF(x, top + 3, knob, knob))
        text = QColor(ink)
        if not self.isEnabled():
            text.setAlpha(110)
        painter.setPen(text)
        painter.drawText(
            QRectF(track.right() + 12, 0, self.width() - track.right() - 12, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )


BG_TOP = QColor("#0e3a85")
BG_BOTTOM = QColor("#05112b")
ACCENT = QColor("#2f8cff")
PANEL = QColor("#11141a")
TILE = QColor("#181c24")
INK = QColor("#e9eef7")
MUTED = "rgba(200, 212, 232, 150)"
BORDER = "rgba(255, 255, 255, 18)"
TRACK = "rgba(255, 255, 255, 34)"


def _section(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("section")
    return label


def _glyph(kind: str, color: QColor, size: int = 22) -> QPixmap:
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 22, size / 22)
    pen = QPen(color, 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    if kind == "audio":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([QPointF(3, 8.5), QPointF(7, 8.5), QPointF(12, 4.5), QPointF(12, 17.5), QPointF(7, 13.5), QPointF(3, 13.5)]))
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(10, 7, 6, 8), -60 * 16, 120 * 16)
        painter.drawArc(QRectF(10, 3.5, 10, 15), -60 * 16, 120 * 16)
    elif kind == "light":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(11, 11), 4, 4)
        painter.setPen(pen)
        for step in range(8):
            angle = math.radians(step * 45)
            painter.drawLine(
                QPointF(11 + math.cos(angle) * 6.8, 11 + math.sin(angle) * 6.8),
                QPointF(11 + math.cos(angle) * 9.2, 11 + math.sin(angle) * 9.2),
            )
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        for step in range(8):
            painter.save()
            painter.translate(11, 11)
            painter.rotate(step * 45)
            painter.drawRoundedRect(QRectF(-1.8, -9.5, 3.6, 4.5), 1, 1)
            painter.restore()
        painter.setPen(QPen(color, 2.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(11, 11), 5.6, 5.6)
    painter.end()
    return pixmap


def _tab_icon(kind: str) -> QIcon:
    icon = QIcon()
    icon.addPixmap(_glyph(kind, QColor(160, 172, 194)), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(_glyph(kind, QColor(255, 255, 255)), QIcon.Mode.Normal, QIcon.State.On)
    return icon


class Stage(QWidget):
    """Fondo azul con planos de luz, al estilo del software de HyperX."""

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        base = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        base.setColorAt(0.0, BG_TOP)
        base.setColorAt(0.55, QColor("#0a2556"))
        base.setColorAt(1.0, BG_BOTTOM)
        painter.fillRect(rect, base)
        w, h = rect.width(), rect.height()
        painter.setPen(Qt.PenStyle.NoPen)
        shapes = (
            ((0.00, 0.10), (0.42, 0.00), (0.30, 0.62), (0.00, 0.78), 26),
            ((0.62, 0.00), (1.00, 0.00), (1.00, 0.55), (0.80, 0.70), 22),
            ((0.10, 0.55), (0.48, 0.35), (0.62, 0.95), (0.05, 1.00), 16),
            ((0.70, 0.40), (1.00, 0.30), (1.00, 1.00), (0.55, 1.00), 14),
        )
        for *corners, alpha in shapes:
            painter.setBrush(QColor(90, 150, 255, alpha))
            painter.drawPolygon(QPolygonF([QPointF(x * w, y * h) for x, y in corners]))
        spot = QRadialGradient(QPointF(w * 0.5, h * 0.32), max(w, h) * 0.45)
        spot.setColorAt(0, QColor(70, 140, 255, 70))
        spot.setColorAt(1, QColor(70, 140, 255, 0))
        painter.fillRect(rect, QBrush(spot))
        shade = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        shade.setColorAt(0.55, QColor(0, 0, 0, 0))
        shade.setColorAt(1.0, QColor(0, 0, 0, 120))
        painter.fillRect(rect, shade)


def _tile(title: str) -> tuple[QFrame, QVBoxLayout]:
    tile = QFrame()
    tile.setObjectName("tile")
    layout = QVBoxLayout(tile)
    layout.setContentsMargins(16, 14, 16, 16)
    layout.setSpacing(10)
    layout.addWidget(_section(title))
    return tile, layout


class VolumeRow(QWidget):
    changed = Signal(int)
    mute_changed = Signal(bool)

    def __init__(self, title: str, with_mute: bool = False, maximum: int = 150, parent=None):
        super().__init__(parent)
        self._mute_button: QPushButton | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        head = QHBoxLayout()
        self.title = QLabel(title.upper())
        self.title.setObjectName("rowTitle")
        self.percent = QLabel("—")
        self.percent.setObjectName("value")
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.percent)
        layout.addLayout(head)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, maximum)
        self.slider.setPageStep(5)
        self.slider.setSingleStep(1)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.setAccessibleName(title)
        controls.addWidget(self.slider, 1)
        if with_mute:
            self._mute_button = QPushButton("Silenciar")
            self._mute_button.setObjectName("pill")
            self._mute_button.setCheckable(True)
            self._mute_button.setAutoDefault(False)
            self._mute_button.setMinimumWidth(96)
            self._mute_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._mute_button.toggled.connect(self._on_mute)
            controls.addWidget(self._mute_button)
        layout.addLayout(controls)
        self.detail = QLabel("Buscando…")
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.slider.valueChanged.connect(self._on_slider)
        self.set_available(False, "Buscando…")

    def set_available(self, available: bool, detail: str) -> None:
        self.detail.setText(detail)
        self.slider.setEnabled(available)
        if self._mute_button is not None:
            self._mute_button.setEnabled(available)
        if not available:
            self.percent.setText("—")

    def set_volume(self, value: int, muted: bool | None = None) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.percent.setText(f"{value}%")
        if muted is not None and self._mute_button is not None:
            self._mute_button.blockSignals(True)
            self._mute_button.setChecked(muted)
            self._mute_button.setText("Activar" if muted else "Silenciar")
            self._mute_button.blockSignals(False)

    def _on_slider(self, value: int) -> None:
        self.percent.setText(f"{value}%")
        self.changed.emit(value)

    def _on_mute(self, checked: bool) -> None:
        if self._mute_button is not None:
            self._mute_button.setText("Activar" if checked else "Silenciar")
        self.mute_changed.emit(checked)


def _slider_css(selector: str, accent: QColor, track: str) -> str:
    return (
        f"{selector}::groove:horizontal {{ height: 4px; border-radius: 2px; background: {track}; }}"
        f"{selector}::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {accent.name()}; }}"
        f"{selector}::add-page:horizontal {{ height: 4px; border-radius: 2px; background: {track}; }}"
        f"{selector}::handle:horizontal {{ width: 16px; height: 16px; margin: -7px 0; border-radius: 9px;"
        f" background: {accent.name()}; border: 2px solid #ffffff; }}"
        f"{selector}::handle:horizontal:hover {{ background: {accent.lighter(120).name()}; }}"
        f"{selector}::sub-page:horizontal:disabled {{ background: {track}; }}"
        f"{selector}::handle:horizontal:disabled {{ background: #3a404c; border-color: #5a6170; }}"
    )


def _dark_palette() -> QPalette:
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: PANEL,
        QPalette.ColorRole.WindowText: INK,
        QPalette.ColorRole.Base: QColor("#0d1015"),
        QPalette.ColorRole.AlternateBase: TILE,
        QPalette.ColorRole.Text: INK,
        QPalette.ColorRole.Button: QColor("#232833"),
        QPalette.ColorRole.ButtonText: INK,
        QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: QColor("#ffffff"),
        QPalette.ColorRole.ToolTipBase: QColor("#1d222c"),
        QPalette.ColorRole.ToolTipText: INK,
        QPalette.ColorRole.PlaceholderText: QColor(150, 160, 180),
    }
    for role, color in roles.items():
        palette.setColor(role, color)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(120, 128, 142))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(120, 128, 142))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(120, 128, 142))
    return palette


TABS = (("audio", "Audio"), ("light", "Iluminación"), ("settings", "Ajustes"))


class MainWindow(QMainWindow):
    def __init__(self, demo: str | None = None, config_path: Path | None = None, lighting=None, audio=None):
        super().__init__()
        self._demo = demo
        self._config_path = config_path
        self.lighting = lighting or LightingService()
        self.audio = audio or AudioService()
        self.settings = load_settings(config_path)
        self._active: DeviceInfo | None = None
        self._snapshot = AudioSnapshot(None, None, None, "", "")
        self._phase = 0.0
        self._tick = 0
        self._hid_to_tray = False
        self._tray = None
        self._led_accent = ""
        self._started = time.monotonic()
        self._last_reset = -RESET_COOLDOWN
        self._resets = 0
        self._repair: QProcess | None = None
        self._accent = QColor(ACCENT)
        self._track = TRACK
        self.setWindowTitle("HyperX QuadCast")
        self.setWindowIcon(app_icon())
        self.setPalette(_dark_palette())
        self.resize(1200, 880)
        self.setMinimumSize(980, 760)
        self._build()
        self._restore_controls()
        self._wire()
        self.refresh_devices()
        self.poll_audio()
        self._effect_timer = QTimer(self)
        self._effect_timer.setInterval(100)
        self._effect_timer.timeout.connect(self._on_effect_tick)
        self._effect_timer.start()
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(2500)
        self._scan_timer.timeout.connect(self._scan_if_needed)
        self._scan_timer.start()
        self._send_timer = QTimer(self)
        self._send_timer.setSingleShot(True)
        self._send_timer.timeout.connect(self._flush_send)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._persist)
        self._volume_timer = QTimer(self)
        self._volume_timer.setSingleShot(True)
        self._volume_timer.timeout.connect(self._flush_volume)
        self._monitoring_timer = QTimer(self)
        self._monitoring_timer.setSingleShot(True)
        self._monitoring_timer.timeout.connect(self._flush_monitoring)
        self._pending_volume: dict[str, int] = {}
        self._setup_tray()

    def _build(self) -> None:
        stage = Stage()
        stage.setObjectName("stage")
        self.setCentralWidget(stage)
        root = QVBoxLayout(stage)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(0)

        top = QGridLayout()
        top.setColumnStretch(0, 1)
        top.setColumnStretch(2, 1)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(30, 30))
        brand.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel("HyperX QuadCast")
        self.title.setObjectName("brand")
        self.subtitle = QLabel("Buscando el micrófono…")
        self.subtitle.setObjectName("muted")
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        brand.addLayout(titles)
        brand.addStretch(1)
        top.addLayout(brand, 0, 0)
        self.chip = QLabel("Buscando")
        self.chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.chip, 0, 1, Qt.AlignmentFlag.AlignCenter)
        right = QHBoxLayout()
        right.addStretch(1)
        self.refresh_button = QPushButton("Buscar micrófono")
        self.refresh_button.setObjectName("glass")
        self.refresh_button.setAutoDefault(False)
        self.refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        right.addWidget(self.refresh_button)
        top.addLayout(right, 0, 2)
        root.addLayout(top)

        self.mic = Mic3DWidget()
        root.addWidget(self.mic, 1)

        strip = QHBoxLayout()
        strip.addStretch(1)
        tabs = QFrame()
        tabs.setObjectName("tabs")
        tab_layout = QHBoxLayout(tabs)
        tab_layout.setContentsMargins(8, 6, 8, 0)
        tab_layout.setSpacing(4)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: dict[str, QToolButton] = {}
        for index, (key, label) in enumerate(TABS):
            button = QToolButton()
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setIcon(_tab_icon(key))
            button.setIconSize(QSize(22, 22))
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(56, 38)
            self.tab_group.addButton(button, index)
            tab_layout.addWidget(button)
            self.tab_buttons[key] = button
        strip.addWidget(tabs)
        strip.addStretch(1)
        root.addLayout(strip)

        dock = QFrame()
        dock.setObjectName("dock")
        dock_layout = QVBoxLayout(dock)
        dock_layout.setContentsMargins(14, 10, 14, 14)
        dock_layout.setSpacing(10)
        self.dock_title = QLabel()
        self.dock_title.setObjectName("dockTitle")
        dock_layout.addWidget(self.dock_title)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_audio_page())
        self.pages.addWidget(self._build_light_page())
        self.pages.addWidget(self._build_settings_page())
        dock_layout.addWidget(self.pages)
        root.addWidget(dock)
        self.tab_group.idClicked.connect(self._show_tab)
        self.tab_buttons["light"].setChecked(True)
        self._show_tab(1)
        self.statusBar().showMessage("Listo")
        self._apply_style()
        for index in range(self.pages.count()):
            self.pages.widget(index).ensurePolished()
            for child in self.pages.widget(index).findChildren(QWidget):
                child.ensurePolished()
        self.pages.setFixedHeight(max(self.pages.widget(i).sizeHint().height() for i in range(self.pages.count())))

    def _show_tab(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.dock_title.setText(TABS[index][1].upper())

    def _row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        return row

    def _build_audio_page(self) -> QWidget:
        page = QWidget()
        row = self._row()
        page.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)

        tile, layout = _tile("Volumen")
        self.mic_row = VolumeRow("Micrófono", with_mute=True)
        self.output_row = VolumeRow("Salida del sistema")
        self.monitor_row = VolumeRow("Auriculares del micrófono")
        self.monitor_row.hide()
        layout.addWidget(self.mic_row)
        layout.addWidget(self.output_row)
        layout.addWidget(self.monitor_row)
        self.monitoring_row = VolumeRow("Monitoreo del micrófono", maximum=100)
        layout.addWidget(self.monitoring_row)
        layout.addStretch(1)
        row.addWidget(tile, 3)

        tile, layout = _tile("Ganancia y mezclador")
        self.audio_hint = QLabel(
            "Monitoreo es lo que el QuadCast mezcla en los auriculares enchufados en él: tu voz, el teclado y el ruido. "
            "En 0% eso se apaga y solo queda el audio del PC. La perilla del micrófono sigue siendo la ganancia."
        )
        self.audio_hint.setObjectName("muted")
        self.audio_hint.setWordWrap(True)
        layout.addWidget(self.audio_hint)
        self.mixer_button = QPushButton("Abrir sonido de Plasma")
        self.mixer_button.setObjectName("pill")
        self.mixer_button.setAutoDefault(False)
        self.mixer_button.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.mixer_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        row.addWidget(tile, 2)
        return page

    def _build_light_page(self) -> QWidget:
        page = QWidget()
        row = self._row()
        page.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)

        tile, layout = _tile("Color")
        self.color_tile = tile
        color_row = QHBoxLayout()
        color_row.setSpacing(12)
        self.color_swatch = Swatch(self.settings["color"], size=46)
        self.color_swatch.setToolTip("Elegir cualquier color")
        color_text = QVBoxLayout()
        color_text.setSpacing(0)
        self.color_label = QLabel("Color del anillo")
        self.color_label.setObjectName("muted")
        self.color_hex = QLabel(self.settings["color"])
        self.color_hex.setObjectName("value")
        color_text.addWidget(self.color_label)
        color_text.addWidget(self.color_hex)
        self.color_button = QPushButton("Elegir…")
        self.color_button.setObjectName("pill")
        self.color_button.setAutoDefault(False)
        self.color_button.setCursor(Qt.CursorShape.PointingHandCursor)
        color_row.addWidget(self.color_swatch)
        color_row.addLayout(color_text)
        color_row.addStretch(1)
        color_row.addWidget(self.color_button)
        self.color_widgets = (self.color_label, self.color_swatch, self.color_hex, self.color_button)
        layout.addLayout(color_row)

        self.preset_bar = QWidget()
        presets = QHBoxLayout(self.preset_bar)
        presets.setContentsMargins(0, 0, 0, 0)
        presets.setSpacing(4)
        self.preset_buttons: list[tuple[str, Swatch]] = []
        for name, color in PRESETS:
            button = Swatch(color, size=30)
            button.setToolTip(name)
            button.clicked.connect(lambda _checked=False, value=color: self._set_color(value))
            presets.addWidget(button)
            self.preset_buttons.append((color, button))
        presets.addStretch(1)
        layout.addWidget(self.preset_bar)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        self.split = Toggle("Otro color abajo")
        self.bottom_swatch = Swatch(self.settings["bottom"], size=28)
        self.bottom_button = QPushButton("Elegir…")
        self.bottom_button.setObjectName("pill")
        self.bottom_button.setAutoDefault(False)
        self.bottom_button.setCursor(Qt.CursorShape.PointingHandCursor)
        bottom_row.addWidget(self.split)
        bottom_row.addStretch(1)
        bottom_row.addWidget(self.bottom_swatch)
        bottom_row.addWidget(self.bottom_button)
        layout.addLayout(bottom_row)
        layout.addStretch(1)
        row.addWidget(tile, 4)

        tile, layout = _tile("Efecto y brillo")
        self.effect_divider = QWidget()
        self.effect_divider.setFixedHeight(0)
        self.effect_label = QLabel("Efecto")
        self.effect_label.setObjectName("muted")
        layout.addWidget(self.effect_label)
        self.effect = Segmented()
        for key, label in EFFECT_LABELS:
            self.effect.addItem(label, key)
        layout.addWidget(self.effect)
        layout.addWidget(self.effect_divider)
        bright_head = QHBoxLayout()
        self.brightness_label = QLabel("Brillo")
        self.brightness_label.setObjectName("muted")
        self.brightness_value = QLabel("70%")
        self.brightness_value.setObjectName("value")
        bright_head.addWidget(self.brightness_label)
        bright_head.addStretch(1)
        bright_head.addWidget(self.brightness_value)
        layout.addLayout(bright_head)
        self.brightness = QSlider(Qt.Orientation.Horizontal)
        self.brightness.setObjectName("brightness")
        self.brightness.setRange(0, 100)
        self.brightness.setPageStep(5)
        self.brightness.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.brightness)
        levels = QHBoxLayout()
        levels.setSpacing(4)
        self.level_buttons = []
        for label, value in BRIGHTNESS_PRESETS:
            button = QPushButton(label)
            button.setObjectName("chipButton")
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, level=value: self.brightness.setValue(level))
            levels.addWidget(button)
            self.level_buttons.append(button)
        layout.addLayout(levels)
        layout.addStretch(1)
        row.addWidget(tile, 4)

        tile, layout = _tile("Micrófono")
        self.light_hint = QLabel()
        self.light_hint.setObjectName("muted")
        self.light_hint.setWordWrap(True)
        layout.addWidget(self.light_hint)
        self.permission = QLabel()
        self.permission.setObjectName("warning")
        self.permission.setWordWrap(True)
        self.permission.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_rule = QPushButton("Copiar comando")
        self.copy_rule.setObjectName("pill")
        self.copy_rule.setAutoDefault(False)
        self.copy_rule.hide()
        self.fix_permission = QPushButton("Reparar permiso")
        self.fix_permission.setObjectName("primary")
        self.fix_permission.setAutoDefault(False)
        self.fix_permission.setToolTip("Instala o vuelve a aplicar la regla USB. Pide tu contraseña.")
        self.fix_permission.hide()
        layout.addWidget(self.permission)
        repair_row = QHBoxLayout()
        repair_row.addWidget(self.fix_permission)
        repair_row.addWidget(self.copy_rule)
        repair_row.addStretch(1)
        layout.addLayout(repair_row)
        layout.addStretch(1)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.flash_button = QPushButton("Destello")
        self.flash_button.setObjectName("pill")
        self.flash_button.setToolTip("Enciende el anillo en blanco un instante para comprobar la conexión")
        self.save_button = QPushButton("Guardar en el micrófono")
        self.save_button.setObjectName("primary")
        for button in (self.flash_button, self.save_button):
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        actions.addWidget(self.flash_button)
        actions.addWidget(self.save_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        row.addWidget(tile, 4)
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        row = self._row()
        page.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)

        tile, layout = _tile("Inicio")
        self.autostart = Toggle("Iniciar con la sesión de Plasma")
        layout.addWidget(self.autostart)
        note = QLabel(
            "El programa queda en la bandeja del sistema. El QuadCast S necesita que siga abierto para mantener el color."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.tray_button = QPushButton("Ocultar en la bandeja")
        self.quit_button = QPushButton("Salir")
        for button in (self.tray_button, self.quit_button):
            button.setObjectName("pill")
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        row.addWidget(tile, 1)

        tile, layout = _tile("Ayuda")
        about = QLabel(
            "Detecta el QuadCast S, el QuadCast 2 y el QuadCast 2 S por USB. Si no aparece, revisa el cable y pulsa «Buscar micrófono»."
        )
        about.setObjectName("muted")
        about.setWordWrap(True)
        layout.addWidget(about)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.models_button = QPushButton("Qué modelo tengo")
        self.about_button = QPushButton("Acerca de")
        for button in (self.models_button, self.about_button):
            button.setObjectName("pill")
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        row.addWidget(tile, 1)
        return page

    def _apply_style(self) -> None:
        accent = ACCENT
        self.setStyleSheet(
            f"""
            QMainWindow {{ background: {BG_BOTTOM.name()}; }}
            QStatusBar {{ background: {BG_BOTTOM.name()}; color: {MUTED}; }}
            QWidget {{ color: {INK.name()}; }}
            QLabel {{ background: transparent; }}
            QLabel#brand {{ font-size: 13pt; font-weight: 700; letter-spacing: 0.5px; }}
            QLabel#muted {{ color: {MUTED}; }}
            QLabel#section {{ color: #ffffff; font-size: 8.5pt; font-weight: 700; letter-spacing: 1px; }}
            QLabel#rowTitle {{ font-size: 8.5pt; font-weight: 700; letter-spacing: 1px; color: rgba(233, 238, 247, 210); }}
            QLabel#value {{ font-size: 12pt; font-weight: 700; }}
            QLabel#dockTitle {{ color: rgba(233, 238, 247, 170); font-size: 9pt; font-weight: 700; letter-spacing: 2px; }}
            QLabel#warning {{ background: rgba(240, 160, 32, 30); border: 1px solid rgba(240, 160, 32, 110);
                border-radius: 8px; padding: 8px 10px; }}
            QFrame#tabs {{ background: {PANEL.name()}; border: 1px solid {BORDER}; border-bottom: none;
                border-top-left-radius: 12px; border-top-right-radius: 12px; }}
            QToolButton#tab {{ background: transparent; border: none; border-radius: 8px; }}
            QToolButton#tab:hover {{ background: rgba(255, 255, 255, 14); }}
            QToolButton#tab:checked {{ background: rgba(47, 140, 255, 46); border-bottom: 2px solid {accent.name()};
                border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
            QFrame#dock {{ background: {PANEL.name()}; border: 1px solid {BORDER}; border-radius: 12px; }}
            QFrame#tile {{ background: {TILE.name()}; border: 1px solid {BORDER}; border-radius: 8px; }}
            QStackedWidget, QStackedWidget > QWidget {{ background: transparent; }}
            QPushButton#pill, QPushButton#primary, QPushButton#chipButton, QPushButton#glass {{
                background: #232833; border: 1px solid rgba(255, 255, 255, 26); border-radius: 6px; padding: 6px 14px; }}
            QPushButton#pill:hover, QPushButton#chipButton:hover {{ background: #2b3140; border-color: rgba(47, 140, 255, 160); }}
            QPushButton#pill:checked {{ background: rgba(240, 60, 70, 60); border-color: rgba(240, 80, 90, 200); }}
            QPushButton#pill:disabled, QPushButton#primary:disabled, QPushButton#chipButton:disabled {{
                color: rgba(233, 238, 247, 80); background: rgba(255, 255, 255, 8); border-color: rgba(255, 255, 255, 12); }}
            QPushButton#chipButton {{ padding: 4px 8px; font-size: 9pt; }}
            QPushButton#primary {{ background: {accent.name()}; border: none; color: #ffffff; font-weight: 600; }}
            QPushButton#primary:hover {{ background: {accent.lighter(115).name()}; }}
            QPushButton#glass {{ background: rgba(255, 255, 255, 22); border: 1px solid rgba(255, 255, 255, 40); border-radius: 15px; }}
            QPushButton#glass:hover {{ background: rgba(255, 255, 255, 36); }}
            QFrame#segmented {{ background: #0f1217; border: 1px solid {BORDER}; border-radius: 8px; }}
            QPushButton#segment {{ background: transparent; border: none; border-radius: 6px; padding: 5px 4px; min-height: 22px;
                color: {MUTED}; font-weight: 600; font-size: 9pt; }}
            QPushButton#segment:hover {{ color: #ffffff; }}
            QPushButton#segment:checked {{ background: rgba(47, 140, 255, 60); color: #ffffff; border: 1px solid {accent.name()}; }}
            QPushButton#segment:disabled {{ color: rgba(233, 238, 247, 70); }}
            {_slider_css("QSlider", accent, TRACK)}
            QToolTip {{ background: #1d222c; color: {INK.name()}; border: 1px solid {BORDER}; padding: 4px 6px; }}
            QMenu {{ background: #1a1e26; border: 1px solid {BORDER}; padding: 4px; }}
            QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
            QMenu::item:selected {{ background: rgba(47, 140, 255, 70); }}
            """
        )
        self._led_accent = ""
        self._tint_brightness()

    def _tint_brightness(self) -> None:
        accent = _readable_accent(QColor(self.settings["color"]), self._accent)
        if self._active is not None and self._active.lighting == "brightness":
            accent = QColor(self._accent)
        if accent.name() == self._led_accent:
            return
        self._led_accent = accent.name()
        self.brightness.setStyleSheet(_slider_css("QSlider#brightness", accent, self._track))

    def _sync_swatches(self) -> None:
        current = self.settings["color"].upper()
        for color, button in self.preset_buttons:
            button.set_selected(color.upper() == current)
        self._tint_brightness()

    def _wire(self) -> None:
        self.refresh_button.clicked.connect(self.refresh_devices)
        self.color_button.clicked.connect(self._pick_color)
        self.color_swatch.clicked.connect(self._pick_color)
        self.bottom_button.clicked.connect(self._pick_bottom)
        self.bottom_swatch.clicked.connect(self._pick_bottom)
        self.split.toggled.connect(self._on_split)
        self.effect.currentIndexChanged.connect(self._on_effect_choice)
        self.brightness.valueChanged.connect(self._on_brightness)
        self.flash_button.clicked.connect(self._flash)
        self.save_button.clicked.connect(self._save_to_device)
        self.autostart.toggled.connect(self._toggle_autostart)
        self.copy_rule.clicked.connect(self._copy_rule)
        self.fix_permission.clicked.connect(self._repair_permission)
        self.mixer_button.clicked.connect(self._open_mixer)
        self.tray_button.clicked.connect(self.hide)
        self.quit_button.clicked.connect(self.quit_app)
        self.models_button.clicked.connect(self._about_models)
        self.about_button.clicked.connect(self._about)
        self.mic_row.changed.connect(lambda value: self._schedule_volume("mic", value))
        self.output_row.changed.connect(lambda value: self._schedule_volume("output", value))
        self.monitor_row.changed.connect(lambda value: self._schedule_volume("monitor", value))
        self.monitoring_row.changed.connect(self._on_monitoring)
        self.mic_row.mute_changed.connect(self._mute_mic)
        self.autostart.blockSignals(True)
        self.autostart.setChecked(autostart_path().is_file())
        self.autostart.blockSignals(False)

    def _open_mixer(self) -> None:
        for program, args in (("systemsettings", ["kcm_pulseaudio"]), ("kcmshell6", ["kcm_pulseaudio"]), ("pavucontrol", [])):
            if QProcess.startDetached(program, args):
                return
        self.statusBar().showMessage("No se encontró el mezclador de sonido de Plasma.", 4000)

    def _restore_controls(self) -> None:
        self.brightness.blockSignals(True)
        self.brightness.setValue(int(self.settings["brightness"]))
        self.brightness.blockSignals(False)
        self.brightness_value.setText(f"{self.settings['brightness']}%")
        self.split.blockSignals(True)
        self.split.setChecked(bool(self.settings["split"]))
        self.split.blockSignals(False)
        index = self.effect.findData(self.settings["effect"])
        if index >= 0:
            self.effect.blockSignals(True)
            self.effect.setCurrentIndex(index)
            self.effect.blockSignals(False)
        self.color_hex.setText(self.settings["color"])
        self.color_swatch.set_color(QColor(self.settings["color"]))
        self.bottom_swatch.set_color(QColor(self.settings["bottom"]))
        self._sync_swatches()
        self._update_preview()

    def _set_chip(self, kind: str, text: str) -> None:
        colors = {
            "ok": ("#9ff5c4", "rgba(30, 200, 110, 46)", "rgba(80, 230, 150, 120)"),
            "warn": ("#ffd28a", "rgba(240, 160, 30, 46)", "rgba(250, 180, 60, 120)"),
            "bad": ("#ffb3bb", "rgba(240, 40, 70, 50)", "rgba(250, 90, 110, 130)"),
            "idle": ("#d5deea", "rgba(255, 255, 255, 22)", "rgba(255, 255, 255, 50)"),
        }
        foreground, background, edge = colors[kind]
        self.chip.setText(f"●  {text}")
        self.chip.setStyleSheet(
            "QLabel {"
            f"background: {background}; color: {foreground}; border: 1px solid {edge};"
            "border-radius: 14px; padding: 5px 16px; font-weight: 600;"
            "}"
        )

    def refresh_devices(self) -> None:
        if self._demo:
            self._active = _demo_device(self._demo)
            self.lighting.last_error = ""
            self._show_device()
            return
        previous = self.lighting.device.path if self.lighting.device else None
        self.lighting.last_error = ""
        try:
            opened = self.lighting.open_selected()
        except LightingError as exc:
            opened = None
            self.lighting.last_error = str(exc)
            log.warning("No se pudo abrir el micrófono: %s", exc)
        if opened is not None:
            self._resets = 0
            self._active = opened
            self._show_device()
            if opened.path != previous:
                self._flush_send()
            return
        found = self.lighting.scan()
        error = self.lighting.last_error
        if error:
            self._active = next((item for item in found if item.model in {"quadcasts", "quadcast2", "quadcast2s"}), None)
            if self._active is not None and self._active.model == "quadcasts" and _resettable(error):
                if self._reset_usb():
                    return
            self.lighting.last_error = error
        else:
            unknown = [item for item in found if item.model == "unknown"]
            self._active = unknown[0] if unknown else None
        self._show_device()

    def _starting(self) -> bool:
        return time.monotonic() - self._started < STARTUP_GRACE

    def _reset_usb(self) -> bool:
        """Reinicia el USB del QuadCast S, lo mismo que desconectarlo y conectarlo."""
        if self._demo or self._resets >= MAX_RESETS or time.monotonic() - self._last_reset < RESET_COOLDOWN:
            return False
        self._last_reset = time.monotonic()
        self._resets += 1
        done = self.lighting.reset_usb()
        log.info("Reinicio USB del micrófono: %s", "pedido" if done else "no se pudo")
        if not done:
            return False
        self.lighting.last_error = ""
        self._set_chip("warn", "Reconectando")
        self.light_hint.setText("El micrófono no respondía. Se reinició su conexión USB y se vuelve a conectar solo.")
        self.statusBar().showMessage("Reiniciando la conexión USB del micrófono…", 4000)
        QTimer.singleShot(2500, self.refresh_devices)
        return True

    def _show_device(self) -> None:
        device = self._active
        opened = self._demo or self.lighting.device is not None
        rgb = bool(device and device.lighting in COLOR_LIGHTING and opened)
        saves = bool(device and device.lighting == "rgb" and opened)
        bright = bool(device and device.lighting == "brightness" and opened)
        for widget in self.color_widgets:
            widget.setVisible(rgb)
        self.preset_bar.setVisible(rgb)
        self.color_tile.setVisible(rgb)
        self.split.setVisible(rgb)
        self.bottom_swatch.setVisible(rgb and self.split.isChecked())
        self.bottom_button.setVisible(rgb and self.split.isChecked())
        self.effect_divider.setVisible(rgb)
        self.effect_label.setVisible(rgb)
        self.effect.setVisible(rgb)
        self.effect.setEnabled(rgb)
        self.save_button.setVisible(saves)
        self.save_button.setEnabled(saves and not self._demo)
        self.brightness.setEnabled(rgb or bright)
        for button in self.level_buttons:
            button.setEnabled(rgb or bright)
        self.flash_button.setEnabled((rgb or bright) and not self._demo)
        self.permission.hide()
        self.copy_rule.hide()
        self.fix_permission.hide()
        waiting = (
            not self._demo
            and not (device is not None and opened)
            and bool(self.lighting.last_error)
            and self._starting()
        )

        if waiting:
            self.subtitle.setText("Esperando a que el micrófono termine de iniciar…")
            self._set_chip("warn", "Conectando")
            self.light_hint.setText(
                "Al encender el PC el micrófono tarda unos segundos en estar listo. El programa lo intenta solo."
            )
        elif self._demo and device is not None:
            self.subtitle.setText(f"Simulación de {device.name}. No se envía nada por USB.")
            self._set_chip("warn", "Simulación")
            self.light_hint.setText(self._hint(device, True))
        elif device is not None and opened and device.lighting in {"rgb", "rgb_s", "brightness"}:
            self.subtitle.setText(f"{device.product} · {device.usb_id}")
            self._set_chip("ok", "Conectado")
            self.light_hint.setText(self._hint(device, True))
            self.statusBar().showMessage(f"{device.name} listo", 3000)
        elif device is not None and device.lighting == "none":
            self.subtitle.setText(f"{device.product} · {device.usb_id}")
            self._set_chip("warn", "Sin protocolo de luz")
            self.light_hint.setText(
                "El sistema ve un QuadCast, pero este programa no conoce el protocolo de sus luces. "
                "El volumen de abajo se puede usar igual."
            )
        elif device is not None and self.lighting.last_error:
            self.subtitle.setText(f"{device.product} · {device.usb_id}")
            self._set_chip("bad", "Sin permiso" if _is_permission(self.lighting.last_error) else "Error")
            self.light_hint.setText(self.lighting.last_error)
            if "permiso" in self.lighting.last_error.lower():
                self._show_permission()
        else:
            self.subtitle.setText("Enchufa el QuadCast por USB para controlar el anillo y su volumen.")
            if self.lighting.last_error:
                self._set_chip("bad", "Sin acceso")
                self.light_hint.setText(self.lighting.last_error)
                if "permiso" in self.lighting.last_error.lower():
                    self._show_permission()
            else:
                self._set_chip("idle", "Desconectado")
                self.light_hint.setText(
                    "Cuando el micrófono esté conectado, aquí aparecen el color y el brillo del anillo."
                )
        self._tint_brightness()
        self._update_preview()

    def _hint(self, device: DeviceInfo, _opened: bool) -> str:
        if device.lighting == "rgb_s":
            return (
                "El QuadCast S no guarda el color: lo mantiene mientras este programa sigue abierto, "
                "también si lo dejas en la bandeja. Activa «Iniciar con la sesión» para que vuelva al entrar a Plasma."
            )
        if device.lighting == "rgb":
            return (
                "El color se mantiene mientras este programa sigue abierto, también si lo dejas en la bandeja. "
                "«Guardar en el micrófono» lo deja puesto después de salir."
            )
        return (
            "Este QuadCast 2 cambia el brillo del anillo, no el color: el tono lo trae el propio micrófono. "
            "El QuadCast 2 S sí permite elegir el color, y este programa lo detecta solo."
        )

    def _show_permission(self) -> None:
        self.permission.setText(
            "El sistema no dio permiso a las luces. «Reparar permiso» aplica la regla USB sin desconectar el micrófono."
        )
        self.permission.show()
        self.copy_rule.show()
        self.fix_permission.show()
        self.fix_permission.setEnabled(self._repair is None)

    def _repair_permission(self) -> None:
        if self._repair is not None:
            return
        process = QProcess(self)
        process.finished.connect(self._repair_finished)
        process.errorOccurred.connect(lambda _error: self._repair_finished(-1, None))
        self._repair = process
        self.fix_permission.setEnabled(False)
        self.statusBar().showMessage("Escribe tu contraseña en la ventana del sistema…", 6000)
        process.start("pkexec", ["bash", str(ROOT / "scripts" / "install-udev.sh")])

    def _repair_finished(self, code, _status) -> None:
        if self._repair is None:
            return
        self._repair.deleteLater()
        self._repair = None
        self.fix_permission.setEnabled(True)
        if code == 0:
            log.info("Regla USB aplicada con pkexec")
            self.statusBar().showMessage("Permiso aplicado. Conectando…", 4000)
            QTimer.singleShot(1500, self.refresh_devices)
        else:
            log.warning("pkexec terminó con código %s", code)
            self.statusBar().showMessage("No se aplicó el permiso. Usa «Copiar comando» y pégalo en una terminal.", 6000)

    def _rule_command(self) -> str:
        return f"sudo {ROOT / 'scripts' / 'install-udev.sh'}"

    def _copy_rule(self) -> None:
        QApplication.clipboard().setText(self._rule_command())
        self.statusBar().showMessage("Comando copiado. Pégalo en una terminal.", 3000)

    def _scan_if_needed(self) -> None:
        if self._demo or self.lighting.device is not None:
            return
        self.refresh_devices()

    def _current_colors(self, effect: str | None = None):
        top = parse_color(self.settings["color"])
        bottom = parse_color(self.settings["bottom"])
        return effect_frame(
            effect or self.settings["effect"],
            top,
            bottom,
            bool(self.settings["split"]),
            int(self.settings["brightness"]),
            self._phase,
        )

    def _update_preview(self) -> None:
        colors = self._current_colors()
        top = colors[0]
        bottom = colors[54]
        if self._active and (self._demo or self.lighting.device is not None) and self._active.lighting == "brightness":
            caption = f"Brillo {self.settings['brightness']}%"
        elif self._active and self._active.lighting in COLOR_LIGHTING and (self._demo or self.lighting.device is not None):
            caption = self.settings["color"]
            if self.settings["split"]:
                caption = f"{self.settings['color']}  ·  {self.settings['bottom']}"
        elif self._active and self._active.lighting == "none":
            caption = "Volumen disponible"
        else:
            caption = "Sin micrófono"
            top = (0, 0, 0)
            bottom = top
        self.mic.set_title(self._active.name if self._active else "HyperX QuadCast")
        self.mic.set_look(top, bottom, caption)

    def _on_effect_tick(self) -> None:
        effect = self.settings["effect"]
        if effect == "breath":
            self._phase = (self._phase + 0.012) % 1
        elif effect == "cycle":
            self._phase = (self._phase + 0.007) % 1
        elif effect == "wave":
            self._phase = (self._phase + 0.009) % 1
        else:
            self._phase = 0
        rgb = bool(self._active and self._active.lighting in COLOR_LIGHTING and (self._demo or self.lighting.device))
        if rgb and effect != "solid":
            self._update_preview()
        if not rgb or self._demo or self.lighting.device is None:
            return
        if self._active.lighting == "rgb_s":
            period = 1
        else:
            period = 2 if effect != "solid" else 10
        self._tick = (self._tick + 1) % period
        if self._tick == 0:
            try:
                self.lighting.send_frame(self._current_colors())
            except LightingError as exc:
                self._handle_loss(exc)

    def _mark_dirty(self) -> None:
        self._save_timer.start(200)
        self._update_preview()
        self._send_timer.start(120)

    def _persist(self) -> None:
        save_settings(self.settings, self._config_path)

    def _flush_send(self) -> None:
        if self._demo or self.lighting.device is None or self._active is None:
            return
        try:
            if self._active.lighting == "brightness":
                self.lighting.send_brightness(int(self.settings["brightness"]), commit=True)
            elif self._active.lighting in COLOR_LIGHTING:
                self.lighting.send_frame(self._current_colors())
        except LightingError as exc:
            self._handle_loss(exc)

    def _handle_loss(self, exc: LightingError) -> None:
        log.warning("Se perdió el micrófono: %s", exc)
        if self._active is not None and self._active.model == "quadcasts" and self._reset_usb():
            return
        self.lighting.close()
        self.lighting.last_error = str(exc)
        self.statusBar().showMessage(str(exc), 5000)
        self._show_device()

    def _set_color(self, value: str) -> None:
        self.settings["color"] = format_color(parse_color(value))
        self.color_hex.setText(self.settings["color"])
        self.color_swatch.set_color(QColor(self.settings["color"]))
        self._sync_swatches()
        self._mark_dirty()

    def _pick_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self.settings["color"]), self, "Color del anillo")
        if chosen.isValid():
            self._set_color(chosen.name())

    def _pick_bottom(self) -> None:
        chosen = QColorDialog.getColor(QColor(self.settings["bottom"]), self, "Color inferior")
        if chosen.isValid():
            self.settings["bottom"] = format_color(parse_color(chosen.name()))
            self.bottom_swatch.set_color(chosen)
            self._mark_dirty()

    def _on_split(self, checked: bool) -> None:
        self.settings["split"] = checked
        self.bottom_swatch.setVisible(checked and not self.effect.isHidden())
        self.bottom_button.setVisible(checked and not self.effect.isHidden())
        self._mark_dirty()

    def _on_effect_choice(self) -> None:
        self.settings["effect"] = self.effect.currentData()
        self._phase = 0
        self._mark_dirty()

    def _on_brightness(self, value: int) -> None:
        self.settings["brightness"] = value
        self.brightness_value.setText(f"{value}%")
        self._mark_dirty()

    def _flash(self) -> None:
        if not (self._active and self.lighting.device and not self._demo):
            self.statusBar().showMessage("Conecta el micrófono para probar las luces.", 3000)
            return
        try:
            if self._active.lighting == "brightness":
                self.lighting.send_brightness(100, commit=True)
                QTimer.singleShot(180, lambda: self._safe_brightness(0))
                QTimer.singleShot(360, self._flush_send)
            else:
                white = [(255, 255, 255)] * 108
                black = [(0, 0, 0)] * 108
                self.lighting.send_frame(white)
                QTimer.singleShot(160, lambda: self._safe_frame(black))
                QTimer.singleShot(320, self._flush_send)
        except LightingError as exc:
            self._handle_loss(exc)

    def _safe_brightness(self, level: int) -> None:
        try:
            if self.lighting.device is not None:
                self.lighting.send_brightness(level, commit=True)
        except LightingError as exc:
            self._handle_loss(exc)

    def _safe_frame(self, colors) -> None:
        try:
            if self.lighting.device is not None:
                self.lighting.send_frame(colors)
        except LightingError as exc:
            self._handle_loss(exc)

    def _save_to_device(self) -> None:
        if self._demo or self.lighting.device is None or not self._active or self._active.lighting != "rgb":
            return
        try:
            self.lighting.save_frame(self._current_colors("solid"))
        except LightingError as exc:
            self._handle_loss(exc)
            return
        self.statusBar().showMessage("Color guardado en el micrófono.", 4000)

    def _toggle_autostart(self, enabled: bool) -> None:
        path = autostart_path()
        if not enabled:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            self.statusBar().showMessage("No se abrirá al iniciar sesión.", 3000)
            return
        launcher = Path.home() / ".local" / "bin" / "hyperx-quadcast"
        command = str(launcher) if launcher.is_file() else f"{sys.executable} -m quadcast"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(
                [
                    "[Desktop Entry]",
                    "Type=Application",
                    "Name=HyperX QuadCast",
                    f"Exec={command}",
                    f"Path={ROOT}",
                    "Terminal=false",
                    "X-KDE-autostart-phase=2",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        self.statusBar().showMessage("Se abrirá al iniciar la sesión de Plasma.", 3000)

    def poll_audio(self) -> None:
        self._snapshot = self.audio.snapshot()
        self._show_audio()
        self._sync_monitoring()
        if not hasattr(self, "_audio_timer"):
            self._audio_timer = QTimer(self)
            self._audio_timer.setInterval(1000)
            self._audio_timer.timeout.connect(self.poll_audio)
            self._audio_timer.start()

    def _show_audio(self) -> None:
        snap = self._snapshot
        if snap.error:
            self.mic_row.set_available(False, snap.error)
            self.output_row.set_available(False, snap.error)
            self.monitor_row.hide()
            return
        self._show_endpoint(self.mic_row, snap.mic, "El QuadCast no aparece como entrada. Revisa el cable y el mezclador de KDE.")
        if snap.output is None:
            self.output_row.set_available(False, "No hay una salida de audio activa.")
        else:
            self._show_endpoint(self.output_row, snap.output, "")
        if snap.monitor is None:
            self.monitor_row.hide()
        else:
            self.monitor_row.show()
            self._show_endpoint(self.monitor_row, snap.monitor, "")
        if self._tray is not None and snap.mic is not None:
            state = "silenciado" if snap.mic.mute else f"{snap.mic.volume}%"
            self._tray.setToolTip(f"HyperX QuadCast\nMicrófono {state}")

    def _show_endpoint(self, row: VolumeRow, device, empty: str) -> None:
        if device is None:
            row.set_available(False, empty)
            return
        detail = device.description
        if device.mute:
            detail += " · silenciado"
        row.set_available(True, detail)
        if not row.slider.isSliderDown():
            row.set_volume(device.volume, device.mute if row is self.mic_row else None)

    def _sync_monitoring(self) -> None:
        state = self.audio.sync_monitoring(
            int(self.settings.get("monitoring", 0)),
            apply=not self.monitoring_row.slider.isSliderDown(),
        )
        if not state.present:
            detail = state.error or "Conecta el QuadCast para apagar lo que se cuela en sus auriculares."
            self.monitoring_row.set_available(False, detail)
            return
        if int(self.settings.get("monitoring", 0)) == 0:
            detail = "Apagado. Por los auriculares del micrófono solo se oye el audio del PC."
        else:
            detail = "Se escucha el micrófono en los auriculares. En 0% desaparecen el teclado y el ruido."
        if state.error:
            detail = state.error
        self.monitoring_row.set_available(state.error is None, detail)
        if state.error is None and not self.monitoring_row.slider.isSliderDown():
            self.monitoring_row.set_volume(int(self.settings["monitoring"]))

    def _on_monitoring(self, value: int) -> None:
        self.settings["monitoring"] = value
        self._save_timer.start(200)
        self._monitoring_timer.start(80)
        if value == 0:
            self.monitoring_row.detail.setText("Apagado. Por los auriculares del micrófono solo se oye el audio del PC.")
        else:
            self.monitoring_row.detail.setText("Se escucha el micrófono en los auriculares. En 0% desaparecen el teclado y el ruido.")

    def _flush_monitoring(self) -> None:
        try:
            self.audio.set_monitoring(int(self.settings["monitoring"]))
        except AudioError as exc:
            self.monitoring_row.set_available(False, str(exc))

    def _schedule_volume(self, key: str, value: int) -> None:
        self._pending_volume[key] = value
        self._volume_timer.start(60)

    def _flush_volume(self) -> None:
        mapping = {
            "mic": self._snapshot.mic,
            "output": self._snapshot.output,
            "monitor": self._snapshot.monitor,
        }
        for key, value in list(self._pending_volume.items()):
            device = mapping.get(key)
            if device is None:
                continue
            try:
                self.audio.set_volume(device, value)
            except AudioError as exc:
                self.statusBar().showMessage(str(exc), 4000)
        self._pending_volume.clear()

    def _mute_mic(self, muted: bool) -> None:
        if self._snapshot.mic is None:
            return
        try:
            self.audio.set_mute(self._snapshot.mic, muted)
        except AudioError as exc:
            self.statusBar().showMessage(str(exc), 4000)

    def _setup_tray(self) -> None:
        self._tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(app_icon(), self)
        menu = QMenu()
        menu.addAction("Mostrar", self._present)
        menu.addAction("Silenciar micrófono", self._tray_mute)
        menu.addAction("Salir", self.quit_app)
        tray.setContextMenu(menu)
        tray.activated.connect(self._tray_activated)
        tray.setToolTip("HyperX QuadCast")
        tray.show()
        self._tray = tray

    def _tray_activated(self, reason) -> None:
        if reason in {QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick}:
            self._present() if not self.isVisible() else self.hide()

    def _present(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_mute(self) -> None:
        if self._snapshot.mic is None:
            self.statusBar().showMessage("No hay un micrófono QuadCast en PipeWire.", 3000)
            return
        self._mute_mic(not self._snapshot.mic.mute)
        self.poll_audio()

    def _about_models(self) -> None:
        QMessageBox.information(
            self,
            "Modelos",
            "El QuadCast S (USB 0951:171f o 03f0:0f8b, 028c, 048c, 068c, 0294, 0d8b) deja elegir "
            "el color de arriba y de abajo mientras el programa está abierto.\n\n"
            "El QuadCast 2 (USB 03f0:09af) solo deja cambiar el brillo del anillo.\n\n"
            "El QuadCast 2 S (USB 03f0:02b5) deja elegir el color, partir el anillo en dos "
            "y guardar ese color en el micrófono.\n\n"
            "En todos, el volumen del micrófono y el de la salida se mueven por PipeWire. "
            "La perilla física sigue siendo la ganancia analógica.",
        )

    def _about(self) -> None:
        QMessageBox.information(
            self,
            "HyperX QuadCast",
            f"Versión {__version__}\n\n"
            "Programa para CachyOS y KDE Plasma. Usa el color del esquema de Plasma "
            "y el mismo audio que el mezclador del sistema.",
        )

    def closeEvent(self, event) -> None:
        if self._tray is not None and not self._really_quit():
            event.ignore()
            self.hide()
            if not self._hid_to_tray:
                self._hid_to_tray = True
                self.statusBar().showMessage("Sigue en la bandeja del sistema para mantener el color.", 4000)
            return
        self._shutdown()
        event.accept()

    def _really_quit(self) -> bool:
        return getattr(self, "_quitting", False)

    def quit_app(self) -> None:
        self._quitting = True
        self._shutdown()
        QApplication.quit()

    def _shutdown(self) -> None:
        if hasattr(self, "_effect_timer"):
            self._effect_timer.stop()
        self._persist()
        self.lighting.close()


def _is_permission(text: str) -> bool:
    lowered = text.lower()
    return "permiso" in lowered or "permission" in lowered


def _resettable(text: str) -> bool:
    lowered = text.lower()
    return not _is_permission(text) and "otro programa" not in lowered and "libusb" not in lowered


def setup_logging() -> Path:
    import os
    from logging.handlers import RotatingFileHandler

    base = os.environ.get("XDG_STATE_HOME")
    folder = (Path(base) if base else Path.home() / ".local" / "state") / "hyperx-quadcast"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "hyperx-quadcast.log"
    handler = RotatingFileHandler(path, maxBytes=200_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    return path


def run_gui(demo: str | None = None, config_path: Path | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("hyperx-quadcast")
    app.setDesktopFileName("hyperx-quadcast")
    app.setOrganizationName("hyperx-quadcast")
    from quadcast.kde import apply_theme

    apply_theme(app)
    if demo is None:
        try:
            setup_logging()
            log.info("Inicio del programa")
        except OSError:
            pass
    window = MainWindow(demo=demo, config_path=config_path)
    if QSystemTrayIcon.isSystemTrayAvailable():
        app.setQuitOnLastWindowClosed(False)
    window.show()
    return app.exec()
