"""Isolated adapter to NegPy 0.71.1. No production library connections."""

from dataclasses import replace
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
from negpy.features.process.models import ProcessMode
from negpy.infrastructure.display.color_spaces import WORKING_COLOR_SPACE
from negpy.kernel.image.logic import calculate_file_hash
from negpy.services.export.contact_sheet_roll import SheetFrame, read_frame_facts, straight_proof
from negpy.services.rendering.preview_manager import PreviewManager


def prepare(paths, bw=False, crop=True):
    p = PreviewManager()
    base = WorkspaceConfig()
    base = replace(base, process=replace(base.process, process_mode=ProcessMode.BW if bw else ProcessMode.C41, source_color=not bw))
    frames = []
    for path in paths:
        a = dict(path=str(path), name=path.name, hash=calculate_file_hash(str(path)))
        frames.append(SheetFrame(a, base, read_frame_facts(a)))
    errors = []
    if crop:
        worker = BatchAutoCropWorker(p)
        results = []
        worker.finished.connect(results.extend)
        worker.error.connect(errors.append)
        worker.process(BatchAutoCropTask([BatchAutoCropInput(f.asset, f.config, ()) for f in frames], WORKING_COLOR_SPACE))
        crops = {v.file_info["path"]: v for v in results}
        for i, f in enumerate(frames):
            v = crops.get(f.asset["path"])
            if v and v.crop_rect:
                g = replace(f.config.geometry, crop_rect=v.crop_rect, fine_rotation=v.correction_angle)
                frames[i] = replace(f, config=replace(f.config, geometry=g))
    meter = NormalizationWorker(p)
    data = {}
    meter.error.connect(errors.append)
    meter.finished.connect(lambda lo, hi, *_: data.update(floors=lo, ceils=hi))
    meter.process(NormalizationTask([NormalizationInput(f.asset, f.config) for f in frames], WORKING_COLOR_SPACE))
    if errors or not data:
        raise RuntimeError(str(errors or "No usable negatives"))
    proof = straight_proof(frames, data)
    if not proof.frames:
        raise RuntimeError(proof.reason)
    return proof.frames


def print_config(frame, values):
    e, k, w, t, s = values
    cfg = frame.config
    # UI scales are relative to the proof grade and density.
    return replace(
        cfg,
        exposure=replace(
            cfg.exposure,
            density=cfg.exposure.density + e * 0.005,
            grade=cfg.exposure.grade - k * 0.45,
            wb_yellow=w * 0.003,
            wb_magenta=t * 0.003,
        ),
        lab=replace(cfg.lab, saturation=1 + s / 100),
    )


def render(frame, values=(0, 0, 0, 0, 0), edge=1600, quarter=0, mirror=False):
    from negpy.features.geometry.logic import rotate_geometry_and_analysis, flip_geometry_and_analysis

    cfg = print_config(frame, values)
    geometry = cfg.geometry
    if mirror:
        geometry, _ = flip_geometry_and_analysis(geometry, None, True)
    for _ in range(quarter):
        geometry, _ = rotate_geometry_and_analysis(geometry, None, -1)
    cfg = replace(cfg, geometry=geometry)
    with TemporaryDirectory(prefix="proof-") as dest:
        out = replace(
            cfg.export,
            export_path=dest,
            output_mode=ExportPresetOutputMode.ABSOLUTE,
            export_resolution_mode=ExportResolutionMode.TARGET_PX if edge else ExportResolutionMode.ORIGINAL,
            export_target_long_edge_px=edge or 1600,
            jpeg_quality=96,
            filename_pattern="safelight",
        )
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
