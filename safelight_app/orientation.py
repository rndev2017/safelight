"""Safelight mirrors the source horizontally before clockwise quarter turns."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image

    from negpy.features.geometry.models import GeometryConfig
    from negpy.services.film_edge.geometry import FilmGeometry


class OrientationAction(IntEnum):
    ROTATE_LEFT = -1
    ROTATE_RIGHT = 1
    FLIP_HORIZONTAL = 0
    FLIP_VERTICAL = 2


@dataclass(frozen=True)
class Orientation:
    quarter_turns: int = 0
    mirror: bool = False

    def changed(self, action: OrientationAction) -> Orientation:
        if action in (OrientationAction.ROTATE_LEFT, OrientationAction.ROTATE_RIGHT):
            return Orientation((self.quarter_turns + action) % 4, self.mirror)

        # A flip acts on the displayed frame, so it reverses the preceding turns.
        offset = 2 if action == OrientationAction.FLIP_VERTICAL else 0
        return Orientation((offset - self.quarter_turns) % 4, not self.mirror)

    def apply_to_proof(self, image: Image) -> Image:
        from PIL import ImageOps

        if self.mirror:
            image = ImageOps.mirror(image)
        return image.rotate(-90 * self.quarter_turns, expand=True)

    def apply_to_geometry(self, geometry: GeometryConfig) -> GeometryConfig:
        from negpy.features.geometry.logic import flip_geometry_and_analysis, rotate_geometry_and_analysis

        if self.mirror:
            geometry, _ = flip_geometry_and_analysis(geometry, None, horizontal=True)
        for _ in range(self.quarter_turns):
            geometry, _ = rotate_geometry_and_analysis(geometry, None, direction=-1)
        return geometry

    def strip_turns(self, upright_aspect: float, film: FilmGeometry) -> int:
        from negpy.services.export.contact_sheet_layout import frame_turns

        # NegPy describes counterclockwise turns before the mirror.
        rotation = self.quarter_turns if self.mirror else -self.quarter_turns
        return frame_turns(upright_aspect, film, rotation, self.mirror, False)
