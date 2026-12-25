"""Isolated adapter to NegPy 0.71.1. No production library connections."""

from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass, fields, replace
from math import ceil, floor
import json
import traceback
from threading import Lock
from pathlib import Path
from tempfile import TemporaryDirectory

from negpy.desktop.workers.render import (
    BatchAutoCropWorker,
    BatchAutoCropTask,
    BatchAutoCropInput,
    NormalizationWorker,
    NormalizationTask,
    NormalizationInput,
)
from negpy.desktop.workers.export import ExportWorker, ExportTask
from negpy.domain.models import WorkspaceConfig, ExportResolutionMode, ExportPresetOutputMode, preset_from_export_config
from negpy.features.exposure.models import EXPOSURE_CONSTANTS
from negpy.features.process.models import ProcessMode
from negpy.infrastructure.display.color_spaces import WORKING_COLOR_SPACE
from negpy.kernel.image.logic import calculate_file_hash
from negpy.services.export.contact_sheet_roll import FrameFacts, SheetFrame, read_frame_facts, read_scan_size, straight_proof
from negpy.infrastructure.loaders.factory import loader_factory
from negpy.kernel.system.config import APP_CONFIG
from negpy.services.rendering.preview_cache import PreviewBufferCache
from negpy.services.rendering.image_processor import ImageProcessor
from negpy.services.rendering.preview_manager import PreviewManager
from safelight_app.files import file_revision
from safelight_app.orientation import Orientation
from safelight_app.print_settings import PrintControls, PrintSettings, saved_orientation
from safelight_app.roll import FrameData


class ProofPreviews(PreviewManager):
    """Share the import decode across crop detection, roll metering and display."""

    def __init__(self, count: int):
        config = replace(APP_CONFIG, preview_cache_max_entries=count)
        self._facts: dict[str, FrameFacts] = {}
        self._lock = Lock()
        retouch = WorkspaceConfig().retouch
        detect = bool(retouch.dust_remove or retouch.manual_heal_strokes or retouch.manual_dust_spots)
        super().__init__(cache=PreviewBufferCache(config, retain_first=True), include_detection=detect, on_raw_open=self._record_facts)

    def _record_facts(self, path, raw):
        facts = read_frame_facts({"path": path}, opened_raw=raw)
        with self._lock:
            self._facts[path] = facts

    def facts(self, asset):
        return self._facts.get(asset["path"]) or read_frame_facts(asset)


def needs_previews(paths) -> bool:
    """Small scans can go straight to the protected proof."""
    for path in paths:
        if loader_factory.is_camera_raw(str(path)):
            return True
        size = read_scan_size({"path": str(path)})
        if size and max(size) > APP_CONFIG.preview_render_size:
            return True
    return False


def prepare(paths, bw=False, crop=True, *, previews: ProofPreviews | None = None):
    p = previews if previews is not None else PreviewManager()
    base = WorkspaceConfig()
    base = replace(base, process=replace(base.process, process_mode=ProcessMode.BW if bw else ProcessMode.C41, source_color=not bw))
    frames = []
    for path in paths:
        a = dict(path=str(path), name=path.name, hash=calculate_file_hash(str(path)))
        frames.append(SheetFrame(a, base))
    errors = []
    if crop:
        from safelight_app.crop import import_geometry

        worker = BatchAutoCropWorker(p)
        results = []
        worker.finished.connect(results.extend)
        worker.process(BatchAutoCropTask([BatchAutoCropInput(f.asset, f.config, ()) for f in frames], WORKING_COLOR_SPACE))
        crops = {v.file_info["path"]: v for v in results}
        for i, f in enumerate(frames):
            geometry = import_geometry(p, f, crops.get(f.asset["path"]))
            frames[i] = replace(f, config=replace(f.config, geometry=geometry))
    meter = NormalizationWorker(p)
    data = {}
    meter.error.connect(errors.append)
    meter.finished.connect(lambda lo, hi, *_: data.update(floors=lo, ceils=hi))
    meter.process(NormalizationTask([NormalizationInput(f.asset, f.config) for f in frames], WORKING_COLOR_SPACE))
    if errors or not data:
        raise RuntimeError(str(errors or "No usable negatives"))
    facts = previews.facts if previews is not None else read_frame_facts
    frames = [replace(f, facts=facts(f.asset)) for f in frames]
    proof = straight_proof(frames, data)
    if not proof.frames:
        raise RuntimeError(proof.reason)
    return proof.frames


_LEGACY_FIELDS = frozenset(field.name for field in fields(PrintSettings))
_DENSITY_STEP = 0.005
_GRADE_STEP = -0.45
_FILTER_STEP = 0.003


def print_config(proof: WorkspaceConfig, settings: PrintSettings, *, use_proof_paper_and_finish: bool = False) -> WorkspaceConfig:
    # Only density and grade are relative to the straight proof.
    exposure = replace(
        proof.exposure,
        density=proof.exposure.density + settings.density * _DENSITY_STEP,
        grade=proof.exposure.grade + settings.contrast * _GRADE_STEP,
        wb_yellow=settings.warmth * _FILTER_STEP,
        wb_magenta=settings.tint * _FILTER_STEP,
        paper_profile=proof.exposure.paper_profile if use_proof_paper_and_finish else settings.paper,
    )
    lab = replace(
        proof.lab,
        saturation=1 + settings.color_intensity / 100,
        sharpen=proof.lab.sharpen if use_proof_paper_and_finish else settings.sharpen / 100,
        glow_amount=proof.lab.glow_amount if use_proof_paper_and_finish else settings.glow / 100,
    )
    finish = proof.finish if use_proof_paper_and_finish else replace(proof.finish, vignette_stops=settings.vignette / 100)

    geometry = settings.orientation.apply_to_geometry(proof.geometry)
    return replace(proof, exposure=exposure, lab=lab, finish=finish, geometry=geometry)


def _read_config(data: dict) -> WorkspaceConfig:
    # NegPy removes local_masks from the dictionary it reads.
    return WorkspaceConfig.from_flat_dict(data.copy())


def print_base(row: FrameData, saved: dict) -> WorkspaceConfig:
    """Return the print before Safelight applies the frame orientation."""
    if "negpy_v1" in saved:
        return _read_config(saved["negpy_v1"])
    settings = replace(PrintSettings.from_dict(saved), orientation=Orientation())
    return print_config(_read_config(row["config"]), settings)


def snapshot(saved: dict, config: WorkspaceConfig) -> dict:
    extra = {k: v for k, v in saved.items() if k not in ("values", "paper", "sharp", "vignette", "glow", "negpy_v1")}
    return dict(extra, negpy_v1=json.loads(json.dumps(config.to_dict())))


@dataclass(frozen=True)
class _Scale:
    field: str
    origin: float
    step: float
    low: float
    high: float

    def bounds(self) -> tuple[int, int]:
        # Include the partial step at each end of the NegPy range.
        a, b = sorted(round((limit - self.origin) / self.step, 10) for limit in (self.low, self.high))
        return floor(a), ceil(b)

    def position(self, value: float) -> float:
        position = round((value - self.origin) / self.step, 10)
        if value in (self.low, self.high):
            return floor(position) if position < 0 else ceil(position)
        return position

    def setting(self, position: float) -> float:
        if position == 0:
            return self.origin
        start, stop = self.bounds()
        if position <= start:
            return self.low if self.step > 0 else self.high
        if position >= stop:
            return self.high if self.step > 0 else self.low
        return self.origin + (position / 100 if self.step == 0.01 else position * self.step)

    def fits_legacy(self, value: float) -> bool:
        return -100 <= value <= 100 and self.low <= self.origin + value * self.step <= self.high


def _scales(row: FrameData) -> dict[str, _Scale]:
    proof = _read_config(row["config"]).exposure
    return {
        "density": _Scale("density", proof.density, _DENSITY_STEP, 0, 2),
        "contrast": _Scale("grade", proof.grade, _GRADE_STEP, EXPOSURE_CONSTANTS["iso_r_min"], EXPOSURE_CONSTANTS["iso_r_max"]),
        "shadow_density": _Scale("shadow_density", 0, 0.01, -1, 1),
        "shadow_contrast": _Scale("shadow_grade", 0, -1, -50, 50),
        "highlight_density": _Scale("highlight_density", 0, 0.01, -1, 1),
        "highlight_contrast": _Scale("highlight_grade", 0, -1, -50, 50),
        "warmth": _Scale("wb_yellow", 0, _FILTER_STEP, -1, 1),
        "tint": _Scale("wb_magenta", 0, _FILTER_STEP, -1, 1),
        "cyan": _Scale("wb_cyan", 0, _FILTER_STEP, -1, 1),
        "color_intensity": _Scale("saturation", 1, 0.01, 0, 2),
        "sharpen": _Scale("sharpen", 0, 0.01, 0, 1),
        "glow": _Scale("glow_amount", 0, 0.01, 0, 1),
        "vignette": _Scale("vignette_stops", 0, 0.01, -2, 2),
    }


def control_ranges(row: FrameData) -> dict[str, tuple[int, int]]:
    return {key: scale.bounds() for key, scale in _scales(row).items()}


def controls(row: FrameData, saved: dict) -> PrintControls:
    native = "negpy_v1" in saved
    flat = saved["negpy_v1"] if native else row["config"]
    settings = (
        PrintControls(paper=flat["paper_profile"], orientation=saved_orientation(saved)) if native else PrintControls.from_dict(saved)
    )
    values = {
        name: scale.position(flat.get(scale.field, scale.origin))
        for name, scale in _scales(row).items()
        if native or name not in _LEGACY_FIELDS
    }
    return replace(settings, **values)


def adjust(row: FrameData, saved: dict, **changes) -> dict:
    settings = controls(row, saved)
    changes = {name: value for name, value in changes.items() if value != getattr(settings, name)}
    if not changes:
        return saved
    scales = _scales(row)
    if "negpy_v1" not in saved:
        if changes.keys() <= _LEGACY_FIELDS and all(scales[key].fits_legacy(changes[key]) for key in changes.keys() & scales.keys()):
            return replace(PrintSettings.from_dict(saved), **changes).to_dict(saved)
        saved = snapshot(saved, print_base(row, saved))
    # Patch only the requested fields. Comparison results can fall between scale marks.
    flat = saved["negpy_v1"].copy()
    orientation = changes.pop("orientation", settings.orientation)
    if "paper" in changes:
        flat["paper_profile"] = changes.pop("paper")
    for name, value in changes.items():
        scale = scales[name]
        flat[scale.field] = scale.setting(value)
    return dict(saved, negpy_v1=flat, q=orientation.quarter_turns, m=orientation.mirror)


def _verified_asset(row: FrameData) -> dict:
    asset = row["asset"]
    if calculate_file_hash(asset["path"]) != asset["hash"]:
        raise ValueError("The source scan has changed. Reimport the folder as a new roll.")
    return asset


def _oriented(row: FrameData, saved: dict) -> WorkspaceConfig:
    cfg = print_base(row, saved)
    return replace(cfg, geometry=saved_orientation(saved).apply_to_geometry(cfg.geometry))


def develop(row: FrameData, saved: dict, edge: int) -> bytes:
    return _render(SheetFrame(_verified_asset(row), _oriented(row, saved)), edge)


def render_comparisons(row: FrameData, choices: list[dict], edge: int = 580, *, cancelled: Callable[[], bool] | None = None) -> list[bytes]:
    revision = file_revision(row["asset"]["path"])
    asset = _verified_asset(row)
    processor = ImageProcessor(use_gpu=False)
    try:
        results = []
        for saved in choices:
            if cancelled and cancelled():
                raise CancelledError
            cfg = _oriented(row, saved)
            out = _output(cfg, edge)
            data, status = processor.process_export(
                asset["path"], replace(cfg, export=out), preset_from_export_config(out), asset["hash"], prefer_gpu=False
            )
            if data is None:
                raise RuntimeError(status)
            current = file_revision(asset["path"])
            if current != revision:
                _verified_asset(row)
                revision = current
            results.append(data)
        return results
    finally:
        processor.cleanup()


def original_config(config: WorkspaceConfig) -> WorkspaceConfig:
    return print_config(config, PrintSettings(), use_proof_paper_and_finish=True)


def original_proof(row: FrameData) -> bytes:
    revision = file_revision(row["asset"]["path"])
    frame = SheetFrame(_verified_asset(row), _read_config(row["config"]))
    completed = []
    render_proofs([frame], lambda _, data: completed.append(data))
    data = completed[0] if completed else render(frame)
    if file_revision(frame.asset["path"]) != revision:
        _verified_asset(row)
    return data


def render(frame, values=(0, 0, 0, 0, 0), edge=1600, quarter=0, mirror=False):
    """Imports and browser previews keep the proof's paper and finishing adjustments."""
    settings = PrintSettings.from_values(values, orientation=Orientation(quarter, mirror))
    config = print_config(frame.config, settings, use_proof_paper_and_finish=True)
    return _render(replace(frame, config=config), edge)


def _output(cfg: WorkspaceConfig, edge: int):
    return replace(
        cfg.export,
        output_mode=ExportPresetOutputMode.ABSOLUTE,
        export_resolution_mode=ExportResolutionMode.TARGET_PX if edge else ExportResolutionMode.ORIGINAL,
        export_target_long_edge_px=edge or 1600,
        jpeg_quality=96,
        filename_pattern="safelight",
    )


def render_proofs(frames: list[SheetFrame], publish: Callable[[int, bytes], None]) -> None:
    """Publish completed proofs by input index. The caller retries missing results on the CPU."""
    if not APP_CONFIG.use_gpu:
        return
    indices = {frame.asset["path"]: i for i, frame in enumerate(frames)}

    def accept(task: ExportTask, data: bytes) -> None:
        publish(indices[task.file_info["path"]], data)

    tasks = []
    for frame in frames:
        cfg = original_config(frame.config)
        out = _output(cfg, 1600)
        tasks.append(
            ExportTask(
                frame.asset, replace(cfg, export=out), preset_from_export_config(out), gpu_enabled=True, metadata_config=cfg.metadata
            )
        )
    try:
        worker = ExportWorker(memory_bounded=True, encoded_sink=accept)
        worker.run_batch(tasks)
    except Exception:
        traceback.print_exc()


def _render(frame: SheetFrame, edge: int) -> bytes:
    cfg = frame.config
    with TemporaryDirectory(prefix="proof-") as dest:
        out = replace(_output(cfg, edge), export_path=dest)
        task = ExportTask(
            frame.asset, replace(cfg, export=out), preset_from_export_config(out), gpu_enabled=False, metadata_config=cfg.metadata
        )
        worker = ExportWorker()
        errors = []
        worker.error.connect(errors.append)
        worker.run_batch([task])
        files = [p for p in Path(dest).rglob("*") if p.suffix.lower() in (".jpeg", ".jpg")]
        if errors or len(files) != 1:
            raise RuntimeError(str(errors or "Missing output"))
        return files[0].read_bytes()
