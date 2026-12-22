"""NegPy frame detection and reversible crops for the Darkroom."""

from dataclasses import replace
from typing import TYPE_CHECKING

from negpy.desktop.workers.render import BatchAutoCropResult, _decode_asset_preview_with_meta, gain_slices_for_asset
from negpy.domain.models import WorkspaceConfig
from negpy.features.geometry.logic import compute_geometry_crop_rect, mirror_normalized_rect, resolve_autocrop_rect, rotate_normalized_rect
from negpy.features.geometry.models import FINE_ROTATION_LIMIT, GeometryConfig
from negpy.infrastructure.display.color_spaces import WORKING_COLOR_SPACE
from negpy.kernel.system.config import APP_CONFIG
from negpy.kernel.system.logging import get_logger
from negpy.services.export.contact_sheet_roll import SheetFrame, read_scan_size, straight_proof_config
from negpy.services.rendering.image_processor import precorrect_source
from negpy.services.rendering.preview_manager import PreviewManager
from safelight_engine import _oriented, _read_config, _verified_asset, develop, print_base, snapshot

from .files import file_revision
from .orientation import Orientation, OrientationAction
from .print_settings import saved_orientation
from .roll import FrameData

if TYPE_CHECKING:
    from .live_render import LiveRenderer

type Box = tuple[float, float, float, float]
FULL = (0.0, 0.0, 1.0, 1.0)
logger = get_logger(__name__)


def _same(a: Box | None, b: Box | None) -> bool:
    # The inverse of a quarter turn can leave a rounding difference at a corner.
    return all(abs(x - y) < 1e-12 for x, y in zip(a or FULL, b or FULL, strict=True))


def _framed(geometry: GeometryConfig, box: Box | None, *, trim: bool = False) -> GeometryConfig:
    return replace(geometry, crop_rect=box, crop_from_auto=False, crop_detect_key="", autocrop_offset=0, crop_to_valid=trim)


def _find(service: PreviewManager, asset: dict, config: WorkspaceConfig) -> Box | None:
    raw, meta = _decode_asset_preview_with_meta(service, asset, config, WORKING_COLOR_SPACE)
    return _detect(raw, meta, asset, config)


def _detect(raw, meta: dict, asset: dict, config: WorkspaceConfig) -> Box | None:
    raw = precorrect_source(raw, config, gain_slices_for_asset(asset), meta.get("orientation", 1))
    # Resolve the rectangle alone. The frame already has its own angle.
    return resolve_autocrop_rect(raw, _framed(config.geometry, None), APP_CONFIG.preview_render_size)


def import_geometry(service: PreviewManager, frame: SheetFrame, batch: BatchAutoCropResult | None) -> GeometryConfig:
    geometry = frame.config.geometry
    if batch and batch.crop_rect:
        geometry = replace(geometry, crop_rect=batch.crop_rect, fine_rotation=batch.correction_angle)
        left, top, right, bottom = batch.crop_rect
        # A one-pixel gap in a full-width or full-height box can be rounding at the scan edge.
        if max(right - left, bottom - top) < 1 - 1 / APP_CONFIG.preview_render_size:
            return geometry
    try:
        box = _find(service, frame.asset, replace(frame.config, geometry=geometry))
    except Exception:
        # The roll can still use the other frames if this scan cannot be decoded.
        logger.warning("Frame detection failed for %s", frame.name, exc_info=True)
        return geometry
    return _framed(geometry, box) if box is not None else geometry


def rotated(row: FrameData, saved: dict, orientation: Orientation, angle_degrees: float) -> dict:
    """Apply a displayed turn and clockwise tilt before the view supplies its crop."""
    if not -FINE_ROTATION_LIMIT <= angle_degrees <= FINE_ROTATION_LIMIT:
        raise ValueError("Invalid fine rotation")
    start = saved_orientation(saved)
    if orientation.mirror:
        start = start.changed(OrientationAction.FLIP_HORIZONTAL)
    result = dict(saved, q=(start.quarter_turns + orientation.quarter_turns) % 4, m=start.mirror)
    if not angle_degrees:
        return result
    current = print_base(row, saved)
    # NegPy turns counterclockwise. Its mirror reverses the tilt on display.
    angle = current.geometry.fine_rotation + (angle_degrees if start.mirror else -angle_degrees)
    original = _read_config(row["config"]).geometry
    if abs(angle - original.fine_rotation) < 1e-12:
        angle = original.fine_rotation
    geometry = _framed(current.geometry, None, trim=angle != original.fine_rotation)
    return snapshot(result, replace(current, geometry=replace(geometry, fine_rotation=angle)))


def _trim(geometry: GeometryConfig) -> bool:
    return geometry.crop_to_valid and not geometry.crop_from_auto


def _usable(row: FrameData, saved: dict, base: WorkspaceConfig, size: tuple[int, int] | None = None) -> Box:
    """NegPy trims empty corners only in the absence of a manual rectangle."""
    geo = base.geometry
    if not _trim(geo):
        return FULL
    size = size or read_scan_size(row["asset"])
    if size is None:
        # Some loaders, including JPEG XL, have no header-only size reader.
        raw, _ = _decode_asset_preview_with_meta(PreviewManager(), _verified_asset(row), base, WORKING_COLOR_SPACE)
        size = raw.shape[1], raw.shape[0]
    # The valid area depends on pixel centers. Use the PreviewManager dimensions of the crop view.
    w, h = reversed(size) if geo.rotation % 2 else size
    if max(w, h) > APP_CONFIG.preview_render_size:
        scale = APP_CONFIG.preview_render_size / max(w, h)
        w, h = int(w * scale), int(h * scale)
    rect = compute_geometry_crop_rect(geo.fine_rotation, geo.converge_v, geo.converge_h, w, h)
    return saved_orientation(saved).apply_to_geometry(replace(geo, crop_rect=rect)).crop_rect or FULL


def _relative(box: Box, usable: Box) -> Box | None:
    x0, y0, x1, y1 = usable
    w, h = x1 - x0, y1 - y0
    left, top, right, bottom = box
    left, top = max(0.0, (left - x0) / w), max(0.0, (top - y0) / h)
    right, bottom = min(1.0, (right - x0) / w), min(1.0, (bottom - y0) / h)
    return (left, top, right, bottom) if left < right and top < bottom else None


def frame_box(row: FrameData, saved: dict) -> Box:
    base = print_base(row, saved)
    rect = saved_orientation(saved).apply_to_geometry(base.geometry).crop_rect
    if rect is None:
        return FULL
    return _relative(rect, _usable(row, saved, base)) or FULL


def uncropped(row: FrameData, saved: dict) -> dict:
    config = print_base(row, saved)
    return snapshot(saved, replace(config, geometry=_framed(config.geometry, None, trim=_trim(config.geometry))))


def detect(row: FrameData, saved: dict) -> Box | None:
    return detect_from_live(row, saved, None)


def detect_from_live(row: FrameData, saved: dict, renderer: "LiveRenderer | None") -> Box | None:
    path = row["asset"]["path"]
    revision = file_revision(path)
    config = _oriented(row, saved)
    size = None
    if renderer is None:
        result = _find(PreviewManager(), _verified_asset(row), config)
    else:
        raw, meta = renderer.source(row, config)
        size = raw.shape[1], raw.shape[0]
        result = _detect(raw, meta, row["asset"], config)
    if result is not None and _trim(config.geometry):
        result = _relative(result, _usable(row, saved, print_base(row, saved), size))
    if file_revision(path) != revision:
        _verified_asset(row)
    return result


def crop_settings(row: FrameData, saved: dict, box: Box) -> dict:
    """Store the displayed rectangle before Safelight applies the mirror and quarter turns."""
    left, top, right, bottom = box
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("Invalid crop rectangle")
    current = print_base(row, saved)
    if _trim(current.geometry) and not _same(box, FULL):
        x0, y0, x1, y1 = _usable(row, saved, current)
        w, h = x1 - x0, y1 - y0
        box = (x0 + left * w, y0 + top * h, x0 + right * w, y0 + bottom * h)
    orientation = saved_orientation(saved)
    rect = rotate_normalized_rect(box, orientation.quarter_turns)
    if orientation.mirror:
        rect = mirror_normalized_rect(rect, horizontal=True)
    original = _read_config(row["config"]).geometry
    restored = _same(rect, original.crop_rect) and current.geometry.fine_rotation == original.fine_rotation
    if _same(rect, current.geometry.crop_rect) and not (restored and "crop_proof_sha256" in saved):
        return saved
    geometry = original if restored else _framed(current.geometry, None if _same(rect, FULL) else rect, trim=_trim(current.geometry))
    result = snapshot(saved, replace(current, geometry=geometry))
    if restored:
        result.pop("crop_proof_sha256", None)
    return result


def proof_settings(row: FrameData, saved: dict) -> dict:
    """Keep the imported roll measurements, including this scan's exposure compensation."""
    original = _read_config(row["config"])
    geometry = print_base(row, saved).geometry
    if geometry == original.geometry:
        return dict(row["history"][0]["settings"], q=saved["q"], m=saved["m"])
    # The imported process already carries its own roll bounds and scan shift.
    proof = straight_proof_config(replace(original, geometry=geometry), None, None)
    return snapshot(saved, proof)


def render_proof(row: FrameData, saved: dict) -> bytes:
    # The contact sheet applies the current orientation to the stored proof.
    path = row["asset"]["path"]
    revision = file_revision(path)
    data = develop(row, dict(proof_settings(row, saved), q=0, m=False), 1600)
    if file_revision(path) != revision:
        _verified_asset(row)
    return data
