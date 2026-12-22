"""Crop Frame keeps print history and the imported roll measurements independent."""

from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import pytest

from negpy.desktop.workers.render import BatchAutoCropResult
from negpy.features.geometry.logic import compute_geometry_crop_rect, mirror_normalized_rect, rotate_normalized_rect
from negpy.features.geometry.models import with_auto_crop
from negpy.features.process.models import ProcessMode
from negpy.services.export.contact_sheet_roll import straight_proof_config
from negpy.services.rendering.image_processor import _resolve_armed_autocrop
from safelight_app import crop, live_render
from safelight_app.comparisons import grid
from safelight_app.orientation import Orientation
from safelight_app.print_settings import validate_settings
from safelight_app.roll import latest_settings
import safelight_engine as engine

pytest_plugins = ("tests.safelight_fixtures",)

BOX = (0.07, 0.24, 0.84, 0.78)


@pytest.fixture
def frame(edit_roll):
    row = edit_roll["frames"][5]
    original = engine._read_config(row["config"])
    geometry = replace(original.geometry, crop_rect=(0.0, 0.04, 1.0, 0.98), fine_rotation=1.5)
    proof = straight_proof_config(replace(original, geometry=geometry), (-1.4, -1.3, -1.8), (0.1, 0.2, 0.4))
    row["config"] = proof.to_dict()
    return row


@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("mirror", (False, True))
def test_crop_round_trips_display_coordinates_and_preserves_the_print(frame, turns, mirror):
    saved = dict(latest_settings(frame), q=turns, m=mirror, extra="keep")
    saved = engine.adjust(frame, saved, density=20, contrast=18, warmth=-8, glow=10, vignette=12)
    original = deepcopy((frame, saved))
    proposed = crop.crop_settings(frame, saved, BOX)
    validate_settings(proposed)
    assert proposed["extra"] == "keep"
    assert (proposed["q"], proposed["m"]) == (turns, mirror)
    assert crop.frame_box(frame, proposed) == pytest.approx(BOX)
    assert engine.controls(frame, saved) == engine.controls(frame, proposed)
    before = engine.print_base(frame, saved)
    after = engine.print_base(frame, proposed)
    assert after == replace(before, geometry=replace(before.geometry, crop_rect=after.geometry.crop_rect))
    assert crop.crop_settings(frame, proposed, BOX) == proposed
    assert (frame, saved) == original


def test_uncropped_preview_disables_all_crop_modes_but_keeps_orientation_and_edits(frame):
    frame["config"].update(crop_from_auto=True, crop_detect_key="key", crop_to_valid=True, autocrop_offset=10)
    saved = grid(frame, dict(latest_settings(frame), q=3, m=True), "color")[19]
    full = crop.uncropped(frame, saved)
    before, after = engine._oriented(frame, saved), engine._oriented(frame, full)
    expected = replace(before.geometry, crop_rect=None, crop_from_auto=False, crop_detect_key="", crop_to_valid=False, autocrop_offset=0)
    assert after == replace(before, geometry=expected)
    assert crop.frame_box(frame, full) == crop.FULL
    assert crop.frame_box(frame, saved) != crop.FULL


@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("mirror", (False, True))
def test_turn_and_level_use_the_open_print_and_its_prior_correction(frame, turns, mirror):
    saved = grid(frame, dict(latest_settings(frame), q=turns, m=mirror), "color")[19]
    original = deepcopy((frame, saved))
    before = engine._oriented(frame, saved)
    for q in range(4):
        for m in (False, True):
            delta = Orientation(q, m)
            turned = crop.rotated(frame, saved, delta, 0.0)
            expected = delta.apply_to_geometry(before.geometry)
            actual = engine._oriented(frame, turned).geometry
            assert turned["negpy_v1"] == saved["negpy_v1"]
            assert expected.crop_rect is not None
            assert actual.crop_rect == pytest.approx(expected.crop_rect)
            assert actual == replace(expected, crop_rect=actual.crop_rect)
            assert crop.crop_settings(frame, turned, expected.crop_rect) == turned
            tilted = crop.rotated(frame, saved, delta, 3.25)
            full = engine._oriented(frame, crop.uncropped(frame, tilted))
            assert full == replace(
                before, geometry=replace(expected, fine_rotation=expected.fine_rotation - 3.25, crop_rect=None, crop_to_valid=True)
            )
            assert (tilted["q"], tilted["m"]) == (turned["q"], turned["m"])
    assert (frame, saved) == original


@pytest.mark.parametrize("turns,mirror", [(0, False), (1, True), (2, True), (3, False)])
def test_crop_on_the_leveled_scan_stays_inside_negpy_valid_edges(frame, turns, mirror):
    saved = latest_settings(frame)
    working = crop.rotated(frame, saved, Orientation(turns, mirror), 18.0)
    assert crop.frame_box(frame, working) == crop.FULL
    assert crop.crop_settings(frame, working, crop.FULL) == working
    candidate = crop.crop_settings(frame, working, BOX)
    validate_settings(candidate)
    assert crop.frame_box(frame, candidate) == pytest.approx(BOX)
    assert crop.crop_settings(frame, candidate, BOX) == candidate
    assert crop.uncropped(frame, candidate) == crop.uncropped(frame, working)
    base = engine.print_base(frame, candidate)
    valid = compute_geometry_crop_rect(base.geometry.fine_rotation, 0, 0, 96, 64)
    x0, y0, x1, y1 = valid
    box = rotate_normalized_rect(BOX, turns)
    if mirror:
        box = mirror_normalized_rect(box, True)
    assert base.geometry.crop_rect == pytest.approx(
        (x0 + box[0] * (x1 - x0), y0 + box[1] * (y1 - y0), x0 + box[2] * (x1 - x0), y0 + box[3] * (y1 - y0))
    )
    flipped = crop.rotated(frame, candidate, Orientation(0, True), 0)
    reversed_order = crop.rotated(frame, saved, Orientation((-turns) % 4, not mirror), -18.0)
    other_box = mirror_normalized_rect(BOX, True)
    assert crop.frame_box(frame, flipped) == pytest.approx(other_box)
    assert engine.print_base(frame, flipped).geometry.crop_rect == pytest.approx(
        engine.print_base(frame, crop.crop_settings(frame, reversed_order, other_box)).geometry.crop_rect
    )


def test_level_alone_updates_the_proof_and_undo_restores_the_imported_angle(frame):
    saved = dict(latest_settings(frame), q=1, m=True)
    edited = engine.adjust(frame, saved, shadow_density=12)
    box = crop.frame_box(frame, saved)
    tilted = crop.crop_settings(frame, crop.rotated(frame, edited, Orientation(), 4.15), box)
    tilted["crop_proof_sha256"] = "a" * 64
    proof = crop.proof_settings(frame, tilted)
    config = engine.print_base(frame, proof)
    assert config.geometry == engine.print_base(frame, tilted).geometry
    assert config.geometry.fine_rotation == pytest.approx(1.5 + 4.15)
    assert config == replace(engine._read_config(frame["config"]), geometry=config.geometry)
    assert (proof["q"], proof["m"], proof["crop_proof_sha256"]) == (1, True, "a" * 64)
    with patch.object(crop, "develop", wraps=engine.develop) as render:
        with Image.open(BytesIO(crop.render_proof(frame, tilted))) as image:
            assert image.width > image.height
    render.assert_called_once_with(frame, dict(proof, q=0, m=False), 1600)
    restored = crop.crop_settings(frame, crop.rotated(frame, tilted, Orientation(), -4.15), box)
    assert "crop_proof_sha256" not in restored
    assert crop.proof_settings(frame, restored) == saved
    assert engine.print_base(frame, restored) == engine.print_base(frame, edited)


def test_tilt_with_a_full_frame_keeps_the_empty_corners_out_of_the_proof(frame):
    frame["config"].update(crop_rect=None)
    saved = latest_settings(frame)
    working = crop.rotated(frame, saved, Orientation(), -45.0)
    candidate = crop.crop_settings(frame, working, crop.FULL)
    geometry = engine.print_base(frame, crop.proof_settings(frame, candidate)).geometry
    assert geometry.crop_rect is None and geometry.crop_to_valid
    assert geometry.fine_rotation == 46.5
    candidate["crop_proof_sha256"] = "a" * 64
    undone = crop.crop_settings(frame, crop.rotated(frame, candidate, Orientation(), 45.0), crop.FULL)
    assert crop.proof_settings(frame, undone) == saved
    assert "crop_proof_sha256" not in undone
    for angle in (45.01, -46, float("nan")):
        with pytest.raises(ValueError, match="Invalid fine rotation"):
            crop.rotated(frame, saved, Orientation(), angle)


def test_level_and_detect_reuse_the_linear_preview_and_map_the_result_once(frame, monkeypatch):
    monkeypatch.setattr(crop.APP_CONFIG, "use_gpu", False)
    renderer = live_render.LiveRenderer()
    saved = latest_settings(frame)
    working = crop.rotated(frame, saved, Orientation(1, True), 9.0)
    expected = crop.detect(frame, working)
    try:
        with patch.object(live_render, "_decode_asset_preview_with_meta", wraps=live_render._decode_asset_preview_with_meta) as decode:
            renderer.prepare(frame, saved)
            image = renderer.render(frame, crop.uncropped(frame, working))
            assert crop.detect_from_live(frame, working, renderer) == expected
            with patch.object(crop, "resolve_autocrop_rect", return_value=BOX):
                box = crop.detect_from_live(frame, working, renderer)
                assert box and box != BOX
                candidate = crop.crop_settings(frame, working, box)
                assert crop.frame_box(frame, candidate) == pytest.approx(box)
                visible = engine._oriented(frame, candidate).geometry.crop_rect
                assert visible is not None
                assert visible[0] >= BOX[0] and visible[1] >= BOX[1]
                assert visible[2] <= BOX[2] and visible[3] <= BOX[3]
            assert image == renderer.render(frame, crop.uncropped(frame, candidate))
            decode.assert_called_once()
            Path(frame["asset"]["path"]).write_bytes(b"another scan")
            with pytest.raises(ValueError, match="source scan has changed"):
                crop.detect_from_live(frame, working, renderer)
    finally:
        renderer.close()


@pytest.mark.parametrize("edit_roll", (ProcessMode.C41, ProcessMode.BW), indirect=True)
def test_reproof_uses_the_roll_measurements_and_leaves_the_native_edit_and_original_alone(frame, edit_roll):
    original = deepcopy(edit_roll)
    v0 = dict(latest_settings(frame), q=1, m=True)
    saved = grid(frame, v0, "tone")[23]
    assert crop.proof_settings(frame, saved) == v0
    settings = crop.crop_settings(frame, saved, BOX)
    settings["crop_proof_sha256"] = "1" * 64
    edited = engine.adjust(frame, settings, shadow_density=15)
    assert edited["crop_proof_sha256"] == "1" * 64
    assert crop.frame_box(frame, edited) == pytest.approx(BOX)
    proof = crop.proof_settings(frame, edited)
    validate_settings(proof)
    assert proof["crop_proof_sha256"] == "1" * 64
    assert crop.frame_box(frame, proof) == pytest.approx(BOX)
    baseline = engine._read_config(frame["config"])
    print_config = engine.print_base(frame, edited)
    config = engine.print_base(frame, proof)
    assert config == replace(baseline, geometry=print_config.geometry)
    assert not config.exposure.auto_exposure
    assert not config.exposure.auto_normalize_contrast
    assert config.exposure != print_config.exposure
    reframed = crop.crop_settings(frame, edited, crop.FULL)
    assert reframed["crop_proof_sha256"] == "1" * 64
    assert engine.print_base(frame, reframed).geometry.crop_rect is None
    restored = crop.crop_settings(frame, edited, crop.frame_box(frame, v0))
    assert "crop_proof_sha256" not in restored
    assert crop.proof_settings(frame, restored) == v0
    assert engine.controls(frame, restored) == engine.controls(frame, edited)
    assert edit_roll == original


def test_proof_is_rendered_at_the_storage_orientation(frame):
    saved = dict(latest_settings(frame), q=3, m=True)
    choice = crop.crop_settings(frame, saved, (0.2, 0.1, 0.65, 0.94))
    with patch.object(crop, "develop", wraps=engine.develop) as render:
        proof = crop.render_proof(frame, choice)
    render.assert_called_once_with(frame, dict(crop.proof_settings(frame, choice), q=0, m=False), 1600)
    with Image.open(BytesIO(proof)) as image:
        assert image.width > image.height
        assert image.info["icc_profile"]


def test_detection_uses_the_negpy_frame_detector_in_display_space(frame):
    saved = dict(latest_settings(frame), q=1, m=True)
    config = engine._oriented(frame, saved)
    raw, _ = crop._decode_asset_preview_with_meta(engine.PreviewManager(), frame["asset"], config, engine.WORKING_COLOR_SPACE)
    _, resolved = _resolve_armed_autocrop(raw, with_auto_crop(config, True))
    assert resolved and resolved.rect
    assert crop.detect(frame, saved) == resolved.rect
    with patch.object(crop, "resolve_autocrop_rect", return_value=None) as detector:
        frame["config"]["autocrop_square"] = True
        assert crop.detect(frame, saved) is None
        geometry = detector.call_args.args[1]
        assert geometry.crop_rect is None
        assert geometry.fine_rotation == config.geometry.fine_rotation
        assert geometry.rotation == config.geometry.rotation
    Path(frame["asset"]["path"]).write_bytes(b"another scan")
    with pytest.raises(ValueError, match="source scan has changed"):
        crop.detect(frame, saved)


@pytest.mark.parametrize("box", [(0, 0, 0, 1), (0, 0, 1.1, 1), (0, -0.1, 1, 1), (0, 0, 1, float("nan"))])
def test_invalid_rectangle_cannot_reach_a_saved_print(frame, box):
    with pytest.raises(ValueError, match="Invalid crop"):
        crop.crop_settings(frame, latest_settings(frame), box)


def test_import_retries_only_missing_edges_before_the_roll_measurement(edit_roll, monkeypatch):
    paths = [Path(row["asset"]["path"]) for row in edit_roll["frames"][:3]]
    complete = (0.05, 0.05, 0.95, 0.95)
    partial = (1 / crop.APP_CONFIG.preview_render_size, 0.04, 1.0, 0.98)
    observed = []

    def detect_batch(worker, task):
        worker.finished.emit(
            [
                BatchAutoCropResult(frame.file_info, (), box, angle, 0.9, True)
                for frame, box, angle in zip(task.frames, [complete, partial], [0.5, 1.0])
            ]
        )

    def normalize(worker, task):
        observed.extend(frame.config.geometry for frame in task.frames)
        worker.finished.emit((-1.1, -1.2, -1.3), (0.1, 0.2, 0.3), [], None)

    monkeypatch.setattr(engine.BatchAutoCropWorker, "process", detect_batch)
    monkeypatch.setattr(engine.NormalizationWorker, "process", normalize)
    with patch.object(crop, "_find", side_effect=[BOX, None]) as fallback:
        frames = engine.prepare(paths)
    assert [Path(call.args[1]["path"]) for call in fallback.call_args_list] == paths[1:]
    assert [g.crop_rect for g in observed] == [complete, BOX, None]
    assert [g.fine_rotation for g in observed] == [0.5, 1.0, 0.0]
    assert [f.config.geometry for f in frames] == observed
    assert all(f.config.process.locked_floors == (-1.1, -1.2, -1.3) for f in frames)
    observed.clear()
    with patch.object(crop, "_find") as fallback:
        engine.prepare(paths, crop=False)
    fallback.assert_not_called()
    assert all(g.crop_rect is None and g.fine_rotation == 0 for g in observed)


def test_missing_batch_result_uses_each_frame_detector_and_tolerates_an_unreadable_scan(edit_roll, monkeypatch):
    paths = [Path(row["asset"]["path"]) for row in edit_roll["frames"][:2]]

    def fail_batch(worker, task):
        worker.error.emit("batch error")

    def normalize(worker, task):
        worker.finished.emit((-1.1, -1.2, -1.3), (0.1, 0.2, 0.3), [], None)

    monkeypatch.setattr(engine.BatchAutoCropWorker, "process", fail_batch)
    monkeypatch.setattr(engine.NormalizationWorker, "process", normalize)
    with patch.object(crop, "_find", side_effect=[OSError("unreadable"), BOX]):
        frames = engine.prepare(paths)
    assert [frame.config.geometry.crop_rect for frame in frames] == [None, BOX]


def test_reproof_does_not_invent_roll_bounds_for_an_unmetered_scan(edit_roll):
    row = edit_roll["frames"][5]
    settings = crop.crop_settings(row, latest_settings(row), BOX)
    proof = engine.print_base(row, crop.proof_settings(row, settings))
    assert proof.process == engine._read_config(row["config"]).process
    assert not proof.exposure.auto_exposure
    assert not proof.exposure.auto_normalize_contrast


def test_replacing_a_scan_during_proof_render_prevents_publication(frame):
    settings = crop.crop_settings(frame, latest_settings(frame), BOX)

    def replace_source(*args):
        Path(frame["asset"]["path"]).write_bytes(b"another scan")
        return b"old image"

    with patch.object(crop, "develop", side_effect=replace_source), pytest.raises(ValueError, match="source scan has changed"):
        crop.render_proof(frame, settings)
