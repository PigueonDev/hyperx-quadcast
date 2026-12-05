"""Vista 3D del micrófono, dibujada con QPainter.

No usa OpenGL ni Qt3D para que funcione igual en cualquier PySide6 de
CachyOS. La malla es pequeña y se ordena por profundidad en cada cuadro.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

Vec = tuple[float, float, float]

CAMERA = 7.0
MODEL_TOP = 1.66
MODEL_BOTTOM = -1.67
MODEL_HEIGHT = MODEL_TOP - MODEL_BOTTOM
RADIUS = 0.40
GRILLE_LOW = -0.20
GRILLE_HIGH = 1.25
GRILLE_ROWS = 24
GRILLE_SEGMENTS = 36
OFFSET = 0.28

MATERIALS = {
    "grille": {"base": (12, 13, 16), "spec": 0.35, "shine": 30},
    "body": {"base": (26, 27, 31), "spec": 0.30, "shine": 22},
    "metal": {"base": (70, 73, 80), "spec": 0.85, "shine": 48},
    "mount": {"base": (22, 23, 27), "spec": 0.45, "shine": 30},
}

KEY_LIGHT = (-0.42, 0.58, 0.70)
FILL_LIGHT = (0.75, 0.15, 0.35)
BACK_LIGHT = (0.55, 0.35, -0.75)

HEX = [(0.5 + 0.40 * math.cos(math.radians(30 + 60 * k)), 0.5 + 0.43 * math.sin(math.radians(30 + 60 * k))) for k in range(6)]


def _norm(v: Vec) -> Vec:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / length, v[1] / length, v[2] / length)


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


KEY_LIGHT = _norm(KEY_LIGHT)
FILL_LIGHT = _norm(FILL_LIGHT)
BACK_LIGHT = _norm(BACK_LIGHT)


def _center(points: list[Vec]) -> Vec:
    count = len(points)
    return (
        sum(p[0] for p in points) / count,
        sum(p[1] for p in points) / count,
        sum(p[2] for p in points) / count,
    )


def _newell(points: list[Vec]) -> Vec:
    nx = ny = nz = 0.0
    for index, current in enumerate(points):
        following = points[(index + 1) % len(points)]
        nx += (current[1] - following[1]) * (current[2] + following[2])
        ny += (current[2] - following[2]) * (current[0] + following[0])
        nz += (current[0] - following[0]) * (current[1] + following[1])
    return _norm((nx, ny, nz))


class Mesh:
    """Caras de cuatro vértices. En la rejilla, ``zone`` es la altura relativa (0 abajo, 1 arriba)."""

    def __init__(self) -> None:
        self.vertices: list[Vec] = []
        self.faces: list[tuple[tuple[int, ...], str, float, Vec]] = []
        self.cords: list[tuple[Vec, Vec]] = []

    def _add(self, point: Vec) -> int:
        self.vertices.append(point)
        return len(self.vertices) - 1

    def _face(self, quad, material: str, centroid: Vec, zone: float = -1.0) -> None:
        points = [self.vertices[index] for index in quad]
        center = _center(points)
        normal = _newell(points)
        outward = (center[0] - centroid[0], center[1] - centroid[1], center[2] - centroid[2])
        if _dot(normal, outward) < 0:
            normal = (-normal[0], -normal[1], -normal[2])
        self.faces.append((quad, material, zone, normal))

    def lathe(self, profile, segments: int, centroid: Vec) -> None:
        rings = []
        for radius, y, _material in profile:
            ring = []
            for step in range(segments):
                angle = 2 * math.pi * step / segments
                ring.append(self._add((radius * math.cos(angle), y, radius * math.sin(angle))))
            rings.append(ring)
        for level in range(len(profile) - 1):
            for step in range(segments):
                nxt = (step + 1) % segments
                quad = (rings[level][step], rings[level][nxt], rings[level + 1][nxt], rings[level + 1][step])
                self._face(quad, profile[level][2], centroid)

    def grille(self) -> None:
        height = (GRILLE_HIGH - GRILLE_LOW) / GRILLE_ROWS
        step = 2 * math.pi / GRILLE_SEGMENTS
        for row in range(GRILLE_ROWS):
            y0 = GRILLE_LOW + row * height
            y1 = y0 + height
            shift = step / 2 if row % 2 else 0.0
            zone = (row + 0.5) / GRILLE_ROWS
            for column in range(GRILLE_SEGMENTS):
                a0 = column * step + shift
                a1 = a0 + step
                quad = (
                    self._add((RADIUS * math.cos(a0), y0, RADIUS * math.sin(a0))),
                    self._add((RADIUS * math.cos(a1), y0, RADIUS * math.sin(a1))),
                    self._add((RADIUS * math.cos(a1), y1, RADIUS * math.sin(a1))),
                    self._add((RADIUS * math.cos(a0), y1, RADIUS * math.sin(a0))),
                )
                self._face(quad, "grille", (0.0, (y0 + y1) / 2, 0.0), zone)

    def ring(self, y: float, major: float, minor: float, steps: int, material: str) -> None:
        tube = 8
        grid = []
        for i in range(steps):
            theta = 2 * math.pi * i / steps
            row = []
            for j in range(tube):
                phi = 2 * math.pi * j / tube
                radial = major + minor * math.cos(phi)
                row.append(self._add((radial * math.cos(theta), y + minor * math.sin(phi), radial * math.sin(theta))))
            grid.append(row)
        for i in range(steps):
            ni = (i + 1) % steps
            theta = 2 * math.pi * (i + 0.5) / steps
            core = (major * math.cos(theta), y, major * math.sin(theta))
            for j in range(tube):
                nj = (j + 1) % tube
                self._face((grid[i][j], grid[ni][j], grid[ni][nj], grid[i][nj]), material, core)

    def tube(self, start: Vec, end: Vec, radius: float, material: str, sides: int = 10) -> None:
        axis = _norm((end[0] - start[0], end[1] - start[1], end[2] - start[2]))
        helper = (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0.0, 0.0)
        u = _norm(_cross(axis, helper))
        v = _cross(axis, u)
        caps = []
        for origin in (start, end):
            ring = []
            for k in range(sides):
                angle = 2 * math.pi * k / sides
                c, s = math.cos(angle) * radius, math.sin(angle) * radius
                ring.append(self._add((origin[0] + u[0] * c + v[0] * s, origin[1] + u[1] * c + v[1] * s, origin[2] + u[2] * c + v[2] * s)))
            caps.append(ring)
        middle = _center([start, end])
        for k in range(sides):
            nk = (k + 1) % sides
            self._face((caps[0][k], caps[0][nk], caps[1][nk], caps[1][k]), material, middle)

    def offset(self, dy: float) -> None:
        self.vertices = [(x, y + dy, z) for x, y, z in self.vertices]
        self.cords = [((a[0], a[1] + dy, a[2]), (b[0], b[1] + dy, b[2])) for a, b in self.cords]


def build_quadcast() -> Mesh:
    """QuadCast S: cuerpo negro, rejilla hexagonal iluminada y suspensión antivibración."""
    mesh = Mesh()
    lower = [
        (0.0, -1.13, "body"),
        (0.30, -1.12, "body"),
        (0.37, -1.08, "body"),
        (RADIUS, -1.02, "body"),
        (RADIUS, -0.62, "body"),
        (RADIUS, -0.24, "metal"),
        (RADIUS + 0.008, -0.20, "metal"),
    ]
    mesh.lathe(lower, 36, (0.0, -0.6, 0.0))
    mesh.grille()
    top = [
        (RADIUS, GRILLE_HIGH, "metal"),
        (RADIUS + 0.01, GRILLE_HIGH + 0.04, "body"),
        (RADIUS + 0.01, 1.33, "body"),
        (0.37, 1.37, "body"),
        (0.0, 1.38, "body"),
    ]
    mesh.lathe(top, 36, (0.0, 1.3, 0.0))

    for y in (-0.32, -0.86):
        mesh.ring(y, 0.64, 0.04, 40, "mount")
    for angle in (45, 135, 225, 315):
        theta = math.radians(angle)
        x, z = 0.64 * math.cos(theta), 0.64 * math.sin(theta)
        mesh.tube((x, -0.86, z), (x, -0.32, z), 0.032, "mount", 6)
    mesh.tube((0.66, -0.86, 0.0), (0.66, -1.26, 0.0), 0.04, "mount")
    mesh.tube((-0.66, -0.86, 0.0), (-0.66, -1.26, 0.0), 0.04, "mount")
    mesh.tube((-0.68, -1.28, 0.0), (0.68, -1.28, 0.0), 0.045, "mount")
    mesh.tube((0.0, -1.30, 0.0), (0.0, -1.83, 0.0), 0.07, "metal", 14)
    base = [
        (0.0, -1.80, "mount"),
        (0.66, -1.80, "mount"),
        (0.82, -1.84, "metal"),
        (0.86, -1.89, "mount"),
        (0.86, -1.93, "mount"),
        (0.0, -1.95, "mount"),
    ]
    mesh.lathe(base, 40, (0.0, -1.88, 0.0))
    mesh.offset(OFFSET)
    return mesh


def _mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


class Mic3DWidget(QWidget):
    def __init__(self, parent=None, framed: bool = False):
        super().__init__(parent)
        self._framed = framed
        self._mesh = build_quadcast()
        self._top = QColor(0, 0, 0)
        self._bottom = QColor(0, 0, 0)
        self._caption = "Sin micrófono"
        self._title = ""
        self._yaw = -0.35
        self._pitch = 0.12
        self._spin = True
        self._drag: QPointF | None = None
        self._resume = QTimer(self)
        self._resume.setSingleShot(True)
        self._resume.timeout.connect(self._resume_spin)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        self.setMinimumSize(260, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Arrastra para girar el micrófono. Doble clic para volver al frente.")
        if not framed:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_look(self, top: tuple[int, int, int], bottom: tuple[int, int, int], caption: str) -> None:
        self._top = QColor(*top)
        self._bottom = QColor(*bottom)
        self._caption = caption
        self.update()

    def set_title(self, title: str) -> None:
        self._title = title
        self.update()

    def showEvent(self, event) -> None:
        self._clock.restart()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.position()
            self._spin = False
            self._resume.stop()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            return
        delta = event.position() - self._drag
        self._drag = event.position()
        self._yaw += delta.x() * 0.012
        self._pitch = max(-0.35, min(0.75, self._pitch + delta.y() * 0.008))
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._resume.start(2500)

    def mouseDoubleClickEvent(self, _event) -> None:
        self._yaw = 0.0
        self._pitch = 0.12
        self.update()

    def _resume_spin(self) -> None:
        self._spin = True

    def _advance(self) -> None:
        elapsed = self._clock.restart() / 1000.0
        if self._spin:
            self._yaw += 0.35 * min(elapsed, 0.1)
        self.update()

    def _glow(self) -> float:
        peak = max(
            self._top.red(), self._top.green(), self._top.blue(),
            self._bottom.red(), self._bottom.green(), self._bottom.blue(),
        )
        return peak / 255.0

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        if self._framed:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(14, 16, 20))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 18, 18)
        if self._framed:
            stage = rect.adjusted(0, 8, 0, -26)
            scale = min(stage.height() * 0.94 / MODEL_HEIGHT, stage.width() * 0.84 / 2.0)
            cy = stage.top() + stage.height() / 2 + (MODEL_TOP + MODEL_BOTTOM) / 2 * scale
        else:
            # La base queda cortada por el borde inferior, como si el micrófono siguiera detrás del panel.
            stage = rect.adjusted(0, 10, 0, 0)
            scale = min(stage.height() * 1.12 / MODEL_HEIGHT, stage.width() * 0.84 / 2.0)
            cy = stage.top() + MODEL_TOP * scale
        cx = stage.center().x()
        self._paint_halo(painter, cx, cy, scale)
        self._paint_floor(painter, cx, cy, scale)
        self._paint_mesh(painter, cx, cy, scale)
        self._paint_bloom(painter, cx, cy, scale)
        if self._framed:
            self._paint_text(painter, rect)

    def _mixed(self) -> QColor:
        return QColor(
            (self._top.red() + self._bottom.red()) // 2,
            (self._top.green() + self._bottom.green()) // 2,
            (self._top.blue() + self._bottom.blue()) // 2,
        )

    def _paint_halo(self, painter: QPainter, cx: float, cy: float, scale: float) -> None:
        glow = self._glow()
        if glow <= 0.03:
            return
        center = QPointF(cx, cy - (0.52 + OFFSET) * scale)
        radius = scale * 1.6
        halo = QRadialGradient(QPointF(0, 0), radius)
        for stop, alpha in ((0.0, 110), (0.35, 50), (1.0, 0)):
            color = self._mixed()
            color.setAlpha(int(alpha * glow))
            halo.setColorAt(stop, color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(halo))
        painter.save()
        painter.translate(center)
        painter.scale(0.7, 1.0)
        painter.drawEllipse(QPointF(0, 0), radius, radius)
        painter.restore()

    def _paint_bloom(self, painter: QPainter, cx: float, cy: float, scale: float) -> None:
        glow = self._glow()
        if glow <= 0.03:
            return
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        painter.setPen(Qt.PenStyle.NoPen)
        for color, offset in ((self._top, 0.88), (self._bottom, 0.15)):
            center = QPointF(cx, cy - (offset + OFFSET) * scale)
            radius = scale * 0.75
            bloom = QRadialGradient(QPointF(0, 0), radius)
            inner = QColor(color)
            inner.setAlpha(int(46 * glow))
            outer = QColor(color)
            outer.setAlpha(0)
            bloom.setColorAt(0, inner)
            bloom.setColorAt(1, outer)
            painter.setBrush(QBrush(bloom))
            painter.save()
            painter.translate(center)
            painter.scale(0.85, 1.0)
            painter.drawEllipse(QPointF(0, 0), radius, radius)
            painter.restore()
        painter.restore()

    def _rotation(self):
        cy, sy = math.cos(self._yaw), math.sin(self._yaw)
        cp, sp = math.cos(self._pitch), math.sin(self._pitch)

        def rotate(v: Vec) -> Vec:
            x = v[0] * cy + v[2] * sy
            z = -v[0] * sy + v[2] * cy
            y = v[1]
            return (x, y * cp - z * sp, y * sp + z * cp)

        return rotate

    def _paint_floor(self, painter: QPainter, cx: float, cy: float, scale: float) -> None:
        rotate = self._rotation()
        center = rotate((0.0, -1.95 + OFFSET, 0.0))
        factor = scale * CAMERA / (CAMERA - center[2])
        x = cx + center[0] * factor
        y = cy - center[1] * factor
        width = 1.3 * factor
        height = width * max(0.16, math.sin(self._pitch) + 0.1)
        shadow = QRadialGradient(QPointF(0, 0), width)
        shadow.setColorAt(0, QColor(0, 0, 0, 190))
        shadow.setColorAt(1, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.save()
        painter.translate(x, y)
        painter.scale(1.0, height / width)
        painter.setBrush(QBrush(shadow))
        painter.drawEllipse(QPointF(0, 0), width, width)
        glow = self._glow()
        if glow > 0.03:
            pool = QRadialGradient(QPointF(0, 0), width * 1.1)
            color = QColor(self._bottom)
            color.setAlpha(int(70 * glow))
            fade = QColor(self._bottom)
            fade.setAlpha(0)
            pool.setColorAt(0, color)
            pool.setColorAt(1, fade)
            painter.setBrush(QBrush(pool))
            painter.drawEllipse(QPointF(0, 0), width * 1.1, width * 1.1)
        painter.restore()

    def _paint_mesh(self, painter: QPainter, cx: float, cy: float, scale: float) -> None:
        rotate = self._rotation()
        rotated = [rotate(v) for v in self._mesh.vertices]
        projected = []
        for x, y, z in rotated:
            factor = scale * CAMERA / (CAMERA - z)
            projected.append((cx + x * factor, cy - y * factor))

        top = (self._top.red(), self._top.green(), self._top.blue())
        bottom = (self._bottom.red(), self._bottom.green(), self._bottom.blue())
        lit = self._glow() > 0.03
        items = []
        for quad, material, zone, normal in self._mesh.faces:
            pts = [rotated[index] for index in quad]
            center = _center(pts)
            n = rotate(normal)
            view = _norm((-center[0], -center[1], CAMERA - center[2]))
            facing = _dot(n, view)
            if facing <= 0:
                continue
            base, shine = self._shade(material, n, view, facing)
            hole = None
            if material == "grille":
                t = min(1.0, max(0.0, (zone - 0.44) / 0.12))
                led = _mix(bottom, top, t * t * (3 - 2 * t))
                if lit:
                    power = 0.42 + 0.58 * facing ** 0.6
                    hole = QColor(*(int(min(255, led[i] * power + shine * 90)) for i in range(3)))
                else:
                    hole = QColor(*(int(min(255, 30 + shine * 120)) for _ in range(3)))
            items.append((center[2], quad, base, hole))
        cords = []
        for start, end in self._mesh.cords:
            a, b = rotate(start), rotate(end)
            cords.append(((a[2] + b[2]) / 2, a, b))
        items.extend((depth, None, a, b) for depth, a, b in cords)
        items.sort(key=lambda item: item[0])

        cord_pen = QPen(QColor(46, 48, 54), max(1.2, scale * 0.022))
        cord_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        for _depth, quad, first, second in items:
            if quad is None:
                fa = scale * CAMERA / (CAMERA - first[2])
                fb = scale * CAMERA / (CAMERA - second[2])
                painter.setPen(cord_pen)
                painter.drawLine(QPointF(cx + first[0] * fa, cy - first[1] * fa), QPointF(cx + second[0] * fb, cy - second[1] * fb))
                continue
            corners = [projected[index] for index in quad]
            painter.setPen(QPen(first, 0.9))
            painter.setBrush(first)
            painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in corners]))
            if second is not None:
                (x0, y0), (x1, y1), (x2, y2), (x3, y3) = corners
                points = []
                for u, v in HEX:
                    a = (1 - u) * (1 - v)
                    b = u * (1 - v)
                    c = u * v
                    d = (1 - u) * v
                    points.append(QPointF(a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(second)
                painter.drawPolygon(QPolygonF(points))

    @staticmethod
    def _shade(material, n, view, facing) -> tuple[QColor, float]:
        spec = MATERIALS[material]
        base = spec["base"]
        key = max(0.0, _dot(n, KEY_LIGHT))
        fill = max(0.0, _dot(n, FILL_LIGHT))
        back = max(0.0, _dot(n, BACK_LIGHT))
        half = _norm((KEY_LIGHT[0] + view[0], KEY_LIGHT[1] + view[1], KEY_LIGHT[2] + view[2]))
        shine = max(0.0, _dot(n, half)) ** spec["shine"] * spec["spec"]
        rim = (1.0 - facing) ** 3
        light = 0.30 + key * 0.80 + fill * 0.30
        channels = [int(max(0, min(255, base[i] * light + shine * 200 + back * 30 + rim * 38))) for i in range(3)]
        return QColor(*channels), shine

    def _paint_text(self, painter: QPainter, rect: QRectF) -> None:
        small = QFont(self.font())
        small.setPointSizeF(max(7.5, small.pointSizeF() - 1))
        painter.setFont(small)
        painter.setPen(QColor(255, 255, 255, 110))
        text = f"{self._caption}   ·   Arrastra para girar" if self._caption else "Arrastra para girar"
        painter.drawText(rect.adjusted(12, 0, -12, -4), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, text)
