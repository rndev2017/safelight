"""NegPy previews for one Darkroom frame. The render worker owns all resources."""

from dataclasses import dataclass

import numpy as np
from PyQt6.QtGui import QColorSpace, QImage

from negpy.desktop.converters import ImageConverter
from negpy.desktop.gpu_preview import PreviewReadback
from negpy.desktop.workers.render import _decode_asset_preview_with_meta, gain_slices_for_asset
from negpy.domain.models import ColorSpace, WorkspaceConfig
from negpy.features.retouch.logic import downsample_ir
from negpy.infrastructure.display.color_spaces import WORKING_COLOR_SPACE
from negpy.infrastructure.gpu.resources import GPUTexture
from negpy.kernel.system.config import APP_CONFIG
from negpy.kernel.system.logging import get_logger
from negpy.services.rendering.image_processor import ImageProcessor, _downsample_to_long_edge
from negpy.services.rendering.preview_manager import PreviewManager
from negpy.services.rendering.source_identity import source_token
from safelight_engine import _oriented, _verified_asset, develop

from .files import FileRevision, file_revision
from .roll import FrameData

logger = get_logger(__name__)
DRAG_EDGE = 960
_CPU_DRAG_EDGE = 640


@dataclass
class _Source:
    asset: dict
    revision: FileRevision | None
    token: str
    raw: np.ndarray
    meta: dict
    proxy: tuple[int, np.ndarray, dict] | None = None

    def at(self, edge: int) -> tuple[np.ndarray, dict]:
        if max(self.raw.shape[:2]) <= edge:
            return self.raw, self.meta
        if self.proxy is None or self.proxy[0] != edge:
            raw = _downsample_to_long_edge(self.raw, edge)
            h, w = raw.shape[:2]
            meta = self.meta.copy()
            for plane in ("ir_preview", "detect_preview"):
                if meta.get(plane) is not None:
                    meta[plane] = downsample_ir(meta[plane], edge, dims=(w, h))
            self.proxy = edge, raw, meta
        return self.proxy[1], self.proxy[2]


def _needs_export(config: WorkspaceConfig) -> bool:
    out = config.export
    return bool(out.icc_input_path or out.icc_output_path or out.export_color_space != ColorSpace.SRGB.value)


class LiveRenderer:
    """Use one serial worker for preparation, rendering and cleanup."""

    def __init__(self, previews: PreviewManager | None = None):
        self._previews = previews
        self._display: PreviewReadback | None = None
        self._display_failed = False
        self._source: _Source | None = None
        self._processor: ImageProcessor | None = None
        self._use_gpu = True

    def _load(self, row: FrameData, config: WorkspaceConfig) -> tuple[_Source, ImageProcessor]:
        asset = row["asset"]
        revision = file_revision(asset["path"])
        token = source_token(config)
        source = self._source
        if source is None or source.asset != asset or source.revision != revision or source.token != token:
            _verified_asset(row)
            raw, meta = _decode_asset_preview_with_meta(self._previews or PreviewManager(), asset, config, WORKING_COLOR_SPACE)
            if file_revision(asset["path"]) != revision:
                _verified_asset(row)
            self._source = source = _Source(asset.copy(), revision, token, raw, meta)
        if self._processor is None:
            self._processor = ImageProcessor()
            self._use_gpu = self._processor.engine_gpu is not None
        return source, self._processor

    def prepare(self, row: FrameData, saved: dict) -> None:
        config = _oriented(row, saved)
        if not _needs_export(config):
            self._load(row, config)

    def source(self, row: FrameData, config: WorkspaceConfig) -> tuple[np.ndarray, dict]:
        """Borrow the full linear preview and its metadata on the render worker."""
        source, _ = self._load(row, config)
        return source.raw, source.meta

    def render(self, row: FrameData, saved: dict, edge: int = 1600) -> QImage:
        config = _oriented(row, saved)
        path = row["asset"]["path"]
        if _needs_export(config):
            revision = file_revision(path)
            image = QImage.fromData(develop(row, saved, edge))
        else:
            source, processor = self._load(row, config)
            revision = source.revision
            image = self._preview(source, processor, config, edge)
        if file_revision(path) != revision:
            _verified_asset(row)
        return image

    def _preview(self, source: _Source, processor: ImageProcessor, config: WorkspaceConfig, edge: int) -> QImage:
        raw, meta = source.at(_CPU_DRAG_EDGE if edge == DRAG_EDGE and not self._use_gpu else edge)

        def run():
            return processor.run_pipeline(
                raw,
                config,
                source.asset["hash"],
                render_size_ref=float(APP_CONFIG.preview_render_size),
                prefer_gpu=self._use_gpu,
                readback_metrics=False,
                wants_uv_grid=False,
                ir_buffer=meta.get("ir_preview"),
                detect_buffer=meta.get("detect_preview"),
                cam_xyz=meta.get("cam_xyz"),
                camera_wb=meta.get("camera_wb"),
                gain_slices=gain_slices_for_asset(source.asset),
                source_orientation=meta.get("orientation", 1),
            )

        pixels, metrics = run()
        if metrics.get("gpu_fallback"):
            self._use_gpu = False
        if isinstance(pixels, GPUTexture) and not self._display_failed:
            try:
                if self._display is None:
                    self._display = PreviewReadback()
                image = self._display.read(pixels)
                image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
                return image
            except Exception:
                logger.warning("GPU display transform failed, using float readback", exc_info=True)
                self._display_failed = True
                self._close_display()
        if isinstance(pixels, GPUTexture):
            # NegPy reuses the output texture on the next render.
            try:
                pixels = np.ascontiguousarray(pixels.readback()[:, :, :3])
            except Exception:
                logger.warning("GPU preview readback failed", exc_info=True)
                self._use_gpu = False
                processor.cleanup(collect=False)
                pixels, _ = run()
        image = ImageConverter.to_qimage(pixels)
        image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
        return image

    def _close_display(self) -> None:
        if self._display is not None:
            display, self._display = self._display, None
            try:
                display.close()
            except Exception:
                logger.warning("GPU preview cleanup failed", exc_info=True)

    def close(self) -> None:
        self._close_display()
        self._display_failed = False
        self._source = None
        if self._processor is not None:
            self._processor.cleanup(collect=False)
            self._processor = None
