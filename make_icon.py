from pathlib import Path
import sys
from PyQt6.QtGui import QImage, QPainter, QColor, QPen
from PyQt6.QtCore import Qt, QRectF

folder = Path(sys.argv[1])
folder.mkdir(exist_ok=True)
for side in [16, 32, 128, 256, 512]:
    for scale in [1, 2]:
        size = side * scale
        im = QImage(size, size, QImage.Format.Format_ARGB32)
        im.fill(Qt.GlobalColor.transparent)
        p = QPainter(im)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 100, size / 100)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#201f1e"))
        p.drawRoundedRect(QRectF(6, 6, 88, 88), 21, 21)
        p.setBrush(QColor("#ff5237"))
        p.drawEllipse(QRectF(27, 27, 46, 46))
        p.setPen(QPen(QColor("#fff3dc"), 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(20, 31, 60, 38), 3, 3)
        p.end()
        assert im.save(str(folder / f"icon_{side}x{side}{'@2x' if scale == 2 else ''}.png"))
