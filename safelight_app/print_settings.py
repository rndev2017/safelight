"""Safelight print controls and their representation in a roll."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from typing import Self

from .orientation import Orientation

_VALUE_FIELDS = ("density", "contrast", "warmth", "tint", "color_intensity")


def crop_proof_digest(settings: Mapping) -> str | None:
    if "crop_proof_sha256" not in settings:
        return None
    digest = settings["crop_proof_sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid crop proof checksum")
    return digest


def validate_settings(settings: dict | None) -> None:
    if not isinstance(settings, dict) or type(settings.get("q")) is not int or settings["q"] not in range(4):
        raise ValueError("Invalid proof rotation")
    if not isinstance(settings.get("m"), bool):
        raise ValueError("Invalid proof mirror")
    if crop_proof_digest(settings) is not None and "negpy_v1" not in settings:
        raise ValueError("Missing crop settings")
    if "negpy_v1" in settings:
        native = settings["negpy_v1"]
        if not isinstance(native, dict) or any(k in settings for k in ("values", "paper", "sharp", "vignette", "glow")):
            raise ValueError("Invalid native print")
        if not isinstance(native.get("process_mode"), str) or not isinstance(native.get("paper_profile"), str):
            raise ValueError("Invalid print process")
        fields = ("density", "grade", "wb_yellow", "wb_magenta", "wb_cyan", "sharpen", "glow_amount", "vignette_stops", "saturation")
        fields += tuple(k for k in ("shadow_density", "highlight_density", "shadow_grade", "highlight_grade") if k in native)
        if any(type(native.get(k)) not in (int, float) or not isfinite(native[k]) for k in fields):
            raise ValueError("Invalid native print adjustment")
        masks = native.get("local_masks")
        if not isinstance(masks, dict) or not isinstance(masks.get("masks"), (tuple, list)):
            raise ValueError("Invalid print masks")
        return
    if not isinstance(settings.get("paper"), str):
        raise ValueError("Invalid proof settings")
    values = settings.get("values")
    if not isinstance(values, list) or len(values) != len(_VALUE_FIELDS):
        raise ValueError("Invalid print values")
    if not all(type(v) in (int, float) for v in [*values, settings.get("sharp"), settings.get("vignette"), settings.get("glow")]):
        raise ValueError("Invalid print adjustment")


def saved_orientation(settings: dict) -> Orientation:
    return Orientation(settings["q"], settings["m"])


@dataclass(frozen=True, kw_only=True)
class _PrintValues:
    density: float = 0
    contrast: float = 0
    warmth: float = 0
    tint: float = 0
    color_intensity: float = 0
    paper: str = "neutral"
    sharpen: float = 25
    vignette: float = 0
    glow: float = 0
    orientation: Orientation = Orientation()

    @classmethod
    def from_values(cls, values: Sequence[float], **settings) -> Self:
        settings.update(zip(_VALUE_FIELDS, values, strict=True))
        return cls(**settings)

    @classmethod
    def from_dict(cls, saved: dict) -> Self:
        return cls.from_values(
            saved["values"],
            paper=saved["paper"],
            sharpen=saved["sharp"],
            vignette=saved["vignette"],
            glow=saved["glow"],
            orientation=saved_orientation(saved),
        )


@dataclass(frozen=True, kw_only=True)
class PrintSettings(_PrintValues):
    """The original Safelight roll format."""

    def to_dict(self, original: dict | None = None) -> dict:
        """Retain unknown fields when writing a new version of an existing print."""
        return dict(
            original or {},
            values=[getattr(self, name) for name in _VALUE_FIELDS],
            q=self.orientation.quarter_turns,
            m=self.orientation.mirror,
            paper=self.paper,
            sharp=self.sharpen,
            vignette=self.vignette,
            glow=self.glow,
        )


@dataclass(frozen=True, kw_only=True)
class PrintControls(_PrintValues):
    """The scale positions for the current print, including native adjustments."""

    cyan: float = 0
    shadow_density: float = 0
    shadow_contrast: float = 0
    highlight_density: float = 0
    highlight_contrast: float = 0
