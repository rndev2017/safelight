"""Darkroom preview fidelity and the lifetime of one decoded frame."""

from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pytest
from PyQt6.QtGui import QColorSpace, QImage

from negpy.desktop.converters import ImageConverter
from negpy.desktop.workers.render import RenderTask, RenderWorker
from negpy.features.process.models import DemosaicMode, ProcessMode
from negpy.features.retouch.logic import downsample_ir
from negpy.infrastructure.gpu.resources import GPUTexture
from negpy.kernel.system.config import APP_CONFIG
from safelight_app import live_render as live
from safelight_app.comparisons import grid
from safelight_app.roll import latest_settings
from safelight_engine import _oriented, adjust, develop

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def renderer(monkeypatch):
    monkeypatch.setattr(APP_CONFIG, "use_gpu", False)
    renderer = live.LiveRenderer()
    yield renderer
    renderer.close()


@pytest.mark.parametrize("edit_roll", [ProcessMode.C41, ProcessMode.BW], indirect=True)
def test_live_print_matches_negpy_desktop_after_rotation_and_a_native_adjustment(renderer, edit_roll):
    row = edit_roll["frames"][5]
    saved = dict(adjust(row, latest_settings(row), shadow_density=-20, glow=4), q=1, m=True)
    original = deepcopy(row)
    asset = row["asset"]
    config = _oriented(row, saved)
    result = renderer.render(row, saved)
    raw, meta = live._decode_asset_preview_with_meta(live.PreviewManager(), asset, config, live.WORKING_COLOR_SPACE)
    worker = RenderWorker()
    reference = []
    worker.finished.connect(lambda pixels, _: reference.append(ImageConverter.to_qimage(pixels)))
    worker.process(
        RenderTask(
            raw,
            config,
            asset["hash"],
            float(APP_CONFIG.preview_render_size),
            gpu_enabled=False,
            interactive=True,
            cam_xyz=meta.get("cam_xyz"),
            camera_wb=meta.get("camera_wb"),
            ir_buffer=meta.get("ir_preview"),
            detect_buffer=meta.get("detect_preview"),
            source_orientation=meta.get("orientation", 1),
        )
    )
    worker.cleanup()
    reference[0].setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    assert result == reference[0]
    assert result.height() > result.width()
    assert result.colorSpace() == QColorSpace(QColorSpace.NamedColorSpace.SRgb)
    assert row == original


def test_drag_and_comparison_choices_share_a_decode_and_return_independent_images(renderer, edit_roll):
    row = edit_roll["frames"][5]
    saved = latest_settings(row)
    with (
        patch.object(live, "_decode_asset_preview_with_meta", wraps=live._decode_asset_preview_with_meta) as decode,
        patch.object(live, "_verified_asset", wraps=live._verified_asset) as verify,
        patch.object(live, "_downsample_to_long_edge", wraps=live._downsample_to_long_edge) as resize,
    ):
        renderer.prepare(row, saved)
        first = renderer.render(row, saved, 72)
        untouched = first.copy()
        full = renderer.render(row, adjust(row, saved, density=20))
        assert first.width() == 72 < full.width()
        for tool in ("tone", "color"):
            for choice in grid(row, saved, tool)[::6]:
                assert renderer.render(row, choice, 72).width() == first.width()
        assert first == untouched
        decode.assert_called_once()
        verify.assert_called_once()
        resize.assert_called_once()
        row["config"]["demosaic_preview"] = DemosaicMode.LINEAR
        renderer.prepare(row, saved)
        assert decode.call_count == 2
        renderer.prepare(edit_roll["frames"][6], saved)
        assert decode.call_count == 3
        renderer.close()
        renderer.prepare(row, saved)
        assert decode.call_count == 4


@pytest.mark.parametrize("replace_at", ["before", "decode", "render", "export"])
def test_replacing_the_source_invalidates_even_an_in_flight_preview(renderer, edit_roll, monkeypatch, replace_at):
    row = edit_roll["frames"][5]
    saved = latest_settings(row)
    path = Path(row["asset"]["path"])
    if replace_at == "before":
        renderer.prepare(row, saved)
        path.write_bytes(b"another scan")
    else:
        if replace_at == "export":
            row["config"]["export_color_space"] = "Adobe RGB"
        target, method = {
            "decode": (live, "_decode_asset_preview_with_meta"),
            "render": (live.ImageProcessor, "run_pipeline"),
            "export": (live, "develop"),
        }[replace_at]
        original = getattr(target, method)

        def replace_source(*args, **kwargs):
            value = original(*args, **kwargs)
            path.write_bytes(b"another scan")
            return value

        monkeypatch.setattr(target, method, replace_source)
    with pytest.raises(ValueError, match="source scan has changed"):
        renderer.render(row, saved)


def test_proxy_uses_negpy_ir_and_dust_planes_at_the_render_size(renderer, edit_roll):
    row = edit_roll["frames"][5]
    raw = np.ones((64, 96, 3), dtype=np.float32)
    raw[22, 22] = 0
    meta = dict(ir_preview=raw[:, :, 0], detect_preview=raw, orientation=6)
    with (
        patch.object(live, "_decode_asset_preview_with_meta", return_value=(raw, meta)),
        patch.object(live.ImageProcessor, "run_pipeline", return_value=(raw, {})) as run,
    ):
        renderer.render(row, latest_settings(row), 48)
        args, kwargs = run.call_args
        assert args[0].shape == (32, 48, 3)
        assert kwargs["source_orientation"] == 6
        np.testing.assert_array_equal(kwargs["ir_buffer"], downsample_ir(raw[:, :, 0], 48))
        np.testing.assert_array_equal(kwargs["detect_buffer"], downsample_ir(raw, 48))
        renderer.render(row, latest_settings(row))
        assert run.call_args.kwargs["ir_buffer"] is meta["ir_preview"]
        assert run.call_args.kwargs["detect_buffer"] is meta["detect_preview"]


def test_custom_profile_uses_the_matching_export_color_space(renderer, edit_roll):
    row = edit_roll["frames"][5]
    row["config"]["icc_output_path"] = str(Path(__file__).resolve().parents[1] / "icc" / "DisplayP3-v4.icc")
    saved = latest_settings(row)
    with patch.object(live, "_decode_asset_preview_with_meta") as decode:
        renderer.prepare(row, saved)
        preview = renderer.render(row, saved, 96)
        decode.assert_not_called()
    reference = QImage.fromData(develop(row, saved, 96))
    assert not preview.isNull() and preview == reference
    assert preview.colorSpace() == reference.colorSpace()


def test_readback_failure_switches_to_cpu_and_preserves_full_size_for_settled_prints(renderer, edit_roll):
    row = edit_roll["frames"][5]
    saved = latest_settings(row)
    texture = Mock(spec=GPUTexture)
    texture.readback.side_effect = RuntimeError("device lost")
    with patch.object(live, "ImageProcessor") as factory:
        processor = factory.return_value
        processor.run_pipeline.side_effect = lambda raw, *args, prefer_gpu, **kwargs: (texture if prefer_gpu else raw, {})
        raw = np.zeros((600, 1200, 3), dtype=np.float32)
        with patch.object(live, "_decode_asset_preview_with_meta", return_value=(raw, {})):
            assert renderer.render(row, saved, live.DRAG_EDGE).width() == live.DRAG_EDGE
            assert renderer.render(row, saved, live.DRAG_EDGE).width() < live.DRAG_EDGE
            assert renderer.render(row, saved).width() == 1200
        assert [call.kwargs["prefer_gpu"] for call in processor.run_pipeline.call_args_list] == [True, False, False, False]
        texture.readback.assert_called_once()
        renderer.close()
        assert processor.cleanup.call_count == 2


def test_gpu_display_reads_owned_srgb_pixels_at_multiple_sizes():
    from negpy.desktop.gpu_preview import PreviewReadback
    from negpy.infrastructure.gpu.device import GPUDevice

    if not GPUDevice.get().is_available:
        pytest.skip("No GPU")
    display = PreviewReadback()
    rng = np.random.default_rng(42)
    results = []
    try:
        for w, h in ((137, 93), (137, 93), (93, 137)):
            pixels = rng.random((h, w, 3), dtype=np.float32)
            tex = GPUTexture(w, h)
            try:
                tex.upload(pixels)
                image = display.read(tex)
                results.append((image, ImageConverter.to_qimage(pixels)))
            finally:
                tex.destroy()
    finally:
        display.close()
    for image, reference in results:
        expected = reference.convertToFormat(QImage.Format.Format_RGBA8888)
        assert image.size() == expected.size()
        actual = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), dtype=np.uint8)
        values = np.frombuffer(expected.constBits().asstring(expected.sizeInBytes()), dtype=np.uint8)
        assert np.max(np.abs(actual.astype(np.int16) - values)) <= 1


def test_display_failure_keeps_gpu_pipeline_and_uses_original_color_transform(renderer, edit_roll):
    row = edit_roll["frames"][5]
    saved = latest_settings(row)
    pixels = np.full((16, 31, 4), 0.45, dtype=np.float32)
    texture = Mock(spec=GPUTexture)
    texture.readback.return_value = pixels
    with patch.object(live, "PreviewReadback") as display, patch.object(live, "ImageProcessor") as factory:
        display.return_value.read.side_effect = RuntimeError("Display unavailable")
        factory.return_value.run_pipeline.return_value = texture, {}
        expected = ImageConverter.to_qimage(pixels[:, :, :3])
        expected.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
        for _ in range(2):
            assert renderer.render(row, saved) == expected
        display.return_value.read.assert_called_once()
        display.return_value.close.assert_called_once()
        assert texture.readback.call_count == 2
        assert all(call.kwargs["prefer_gpu"] for call in factory.return_value.run_pipeline.call_args_list)
