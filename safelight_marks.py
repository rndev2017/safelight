"""Grease pencil for contact prints. The proof and print history stay clean."""

from functools import lru_cache
from math import hypot, pi, sin, sqrt
from random import Random

import numpy as np
from PIL import Image, ImageDraw


@lru_cache(maxsize=96)
def pencil(size: tuple[int, int], status: str, index: int) -> Image.Image:
    w, h = size
    rng = Random(index + 17)
    unit = max(0.45, min(1.65, sqrt(w * h) / 490))
    mask = Image.new("L", size)
    pen = ImageDraw.Draw(mask)

    def drift(n):
        return rng.uniform(-0.5, 0.5) * n * unit

    def stroke(x, y, ex, ey, weight):
        length = max(1, hypot(ex - x, ey - y))
        a, b = (ex - x) / length, (ey - y) / length
        arc = drift(12 if status == "keep" else 42)
        tilt, speed = rng.uniform(0, 6), rng.uniform(4, 12)
        weight *= rng.uniform(0.88, 1.12)
        bend = drift(3)
        points = []
        for j in range(56):
            t = j / 55
            wave = sin(t * pi) * arc + sin(t * speed + tilt) * unit * 1.6 + sin(t * pi * 2) * bend + drift(1.2)
            pressure = (0.83 + 0.21 * sin(t * 9 + tilt) + 0.17 * rng.random()) * min(1, 0.6 + 9 * t, 0.18 + 7 * (1 - t))
            points.append((x + a * t * length - b * wave, y + b * t * length + a * wave, pressure))
        for _ in range(32):
            offset, drag = drift(weight), drift(3)
            path = []
            for j in range(rng.randrange(3), 56 - rng.randrange(4)):
                px, py, p = points[j]
                d = offset * p + drag * (j / 55 - 0.5) + drift(0.7)
                path.append((px - b * d, py + a * d))
            pen.line(path, fill=rng.randint(185, 255), width=max(1, round(unit * rng.uniform(0.6, 1.6))))

    if status == "reject":

        def corner(right: bool, bottom: bool) -> tuple[float, float]:
            x, y = rng.uniform(0.025, 0.11), rng.uniform(0.03, 0.09)
            return (w * (1 - x if right else x), h * (1 - y if bottom else y))

        stroke(*corner(False, False), *corner(True, True), 12)
        stroke(*corner(True, False), *corner(False, True), 11)
    elif status == "keep":

        def inset():
            return rng.uniform(8, 19) * unit

        def tip():
            return rng.uniform(3, 9) * unit

        stroke(tip(), inset(), w - tip(), inset(), 9)
        stroke(w - inset(), tip(), w - inset(), h - tip(), 8)
        stroke(w - tip(), h - inset(), tip(), h - inset(), 9)
        stroke(inset(), h - tip(), inset(), tip(), 8)
    # A separate grain seed keeps the stroke geometry stable at print resolution.
    grain = np.random.default_rng(index).random((h, w), dtype=np.float32)
    ink = Image.new("RGBA", size, "#ff5135")
    ink.putalpha(Image.fromarray((np.asarray(mask) * (1 - 0.96 * grain**6)).astype(np.uint8)))
    return ink
