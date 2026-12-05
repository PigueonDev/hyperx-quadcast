import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from quadcast.mic3d import GRILLE_ROWS, GRILLE_SEGMENTS, Mic3DWidget, build_quadcast


def test_grille_covers_the_body_from_bottom_to_top():
    mesh = build_quadcast()
    heights = [face[2] for face in mesh.faces if face[1] == "grille"]
    assert len(heights) == GRILLE_ROWS * GRILLE_SEGMENTS
    assert min(heights) < 0.1 and max(heights) > 0.9


def test_widget_paints_the_led_color():
    app = QApplication.instance() or QApplication([])
    widget = Mic3DWidget()
    widget.resize(360, 560)
    widget.set_title("HyperX QuadCast S")
    widget.set_look((240, 20, 40), (240, 20, 40), "#F01428")
    image = widget.grab().toImage()
    reds = 0
    for y in range(0, image.height(), 6):
        for x in range(0, image.width(), 6):
            color = image.pixelColor(x, y)
            if color.red() > 150 and color.green() < 90 and color.blue() < 110:
                reds += 1
    assert reds > 100
    widget.close()
    app.processEvents()
