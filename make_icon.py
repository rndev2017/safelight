"""Render the Safelight iconset at native macOS sizes."""

from pathlib import Path
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer


def make_iconset(folder: Path) -> None:
    folder.mkdir(exist_ok=True)
    art = Path(__file__).parent / "media" / "safelight"
    for side in [16, 32, 128, 256, 512]:
        for scale in [1, 2]:
            size = side * scale
            svg = QSvgRenderer(str(art / ("icon-small.svg" if size <= 32 else "icon.svg")))
            if not svg.isValid():
                raise ValueError("Invalid Safelight icon")
            image = QImage(size, size, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            with QPainter(image) as painter:
                svg.render(painter)
            path = folder / f"icon_{side}x{side}{'@2x' if scale == 2 else ''}.png"
            if not image.save(str(path)):
                raise OSError(path)


if __name__ == "__main__":
    make_iconset(Path(sys.argv[1]))
