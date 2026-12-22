"""Check both axes and the full print against NegPy, including edits between tools."""

from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import pytest

from negpy.features.exposure import analysis
from negpy.features.pickbetter import logic
from negpy.features.process.models import ProcessMode
from safelight_app.comparisons import PickBetter, cell_index, grid, nearest_cell
from safelight_app.edits import EditDraft, prepare_edits
from safelight_app.print_settings import saved_orientation
from safelight_app.roll import latest_settings
from safelight_engine import ImageProcessor, adjust, controls, develop, print_base, render_comparisons

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def print_row(edit_roll):
    row = edit_roll["frames"][5]
    row["config"].update(
        density=0.875,
        grade=125,
        wb_cyan=0.04,
        preflash=0.2,
        crop_rect=[0.1, 0.2, 0.7, 0.6],
        local_masks={"masks": [{"vertices": [[0, 0], [0, 1], [1, 1]], "stops": 0.5}]},
    )
    latest_settings(row).update(values=[25, 12, 30, -8, 22], m=True, q=1, sharp=32, glow=15, vignette=-25, paper="pakon", extra=13)
    return row


@pytest.mark.parametrize(("tool", "overrides"), [("tone", analysis.strip_overrides), ("color", analysis.ring_overrides)])
def test_all_cells_survive_serialization_and_an_unrelated_edit(print_row, tool, overrides):
    row = print_row
    before = deepcopy(row)
    saved = latest_settings(row)
    cfg = print_base(row, saved)
    assert cell_index(row, saved, tool) is None
    choices = grid(row, saved, tool)
    assert len(choices) == 25
    for i, (choice, patch_values) in enumerate(zip(choices, overrides(), strict=True)):
        restored = json.loads(json.dumps(choice))
        expected = replace(cfg, exposure=replace(cfg.exposure, **patch_values))
        assert print_base(row, restored) == expected
        assert cell_index(row, restored, tool) == nearest_cell(row, restored, tool) == i
        assert restored["extra"] == 13
        assert saved_orientation(restored) == saved_orientation(saved)
        assert adjust(row, restored, sharpen=controls(row, restored).sharpen) == restored
        edited = adjust(row, restored, sharpen=43)
        assert print_base(row, edited) == replace(expected, lab=replace(expected.lab, sharpen=0.43))
        assert grid(row, restored, tool)[i] == restored
    assert row == before


def test_two_grids_share_the_draft_and_keep_the_original_orientation(print_row):
    row = print_row
    original = latest_settings(row)
    tone = grid(row, original, "tone")[24]
    chosen = grid(row, tone, "color")[2]
    assert grid(row, grid(row, original, "color")[2], "tone")[24] == chosen
    assert cell_index(row, chosen, "tone") == 24
    assert cell_index(row, chosen, "color") == 2
    assert controls(row, chosen).density > 100
    assert grid(row, original, "color")[12] != original
    cfg = print_base(row, chosen)
    with patch("safelight_engine._render") as render:
        develop(row, chosen, 0)
    assert render.call_args.args[0].config == replace(cfg, geometry=saved_orientation(original).apply_to_geometry(cfg.geometry))


@pytest.mark.parametrize("edit_roll", [ProcessMode.BW, ProcessMode.C41], indirect=True)
def test_pick_better_uses_both_negpy_phases_and_keeps_skips_local(edit_roll):
    row = edit_roll["frames"][5]
    saved = latest_settings(row)
    picker = PickBetter(row, saved)
    cfg = print_base(row, saved)
    assert picker.rounds == (4 if edit_roll["bw"] else 6)
    for i in range(picker.rounds):
        left, current, right = picker.choices()
        assert print_base(row, current) == cfg
        pair = logic.current_pair(cfg, picker.progress)
        assert (print_base(row, left), print_base(row, right)) == pair
        expected = ("grade", "density", "temperature")[i % (picker.rounds // 2)]
        assert logic.PICK_PARAMS[logic.effective_order(picker.progress)[picker.progress.param_index]].field == expected
        if i == 1:
            picker.choose(1)
        else:
            picker.choose(i % 2 * 2)
            cfg = pair[i % 2]
        assert print_base(row, picker.current) == cfg
    assert len(row["history"]) == 1


def test_one_decode_per_batch_matches_export_and_rejects_a_changed_scan(edit_roll):
    row = edit_roll["frames"][5]
    choices = grid(row, latest_settings(row), "color")[::12]
    with patch.object(ImageProcessor, "_decode_oriented_f32", autospec=True, side_effect=ImageProcessor._decode_oriented_f32) as decode:
        previews = render_comparisons(row, choices, 96)
    decode.assert_called_once()
    for data, choice in zip(previews, choices, strict=True):
        actual = Image.open(BytesIO(data))
        reference = Image.open(BytesIO(develop(row, choice, 96)))
        assert actual.size == reference.size
        assert actual.tobytes() == reference.tobytes()
        assert actual.info["icc_profile"] == reference.info["icc_profile"]
    Path(row["asset"]["path"]).write_bytes(b"changed")
    with patch("safelight_engine.ImageProcessor") as create, pytest.raises(ValueError, match="source scan has changed"):
        render_comparisons(row, choices)
    create.assert_not_called()


def test_batch_failure_releases_its_source(print_row):
    with patch("safelight_engine.ImageProcessor") as create:
        processor = create.return_value
        processor.process_export.side_effect = [(b"ok", ""), (None, "bad scan")]
        with pytest.raises(RuntimeError, match="bad scan"):
            render_comparisons(print_row, [latest_settings(print_row)] * 3)
        processor.cleanup.assert_called_once()


@pytest.mark.parametrize(("pick", "accept"), [(0, True), (1, False), (2, False)])
def test_pick_dialog_cancel_or_finish(editor, monkeypatch, save_roll, pick, accept):
    from PyQt6.QtWidgets import QPushButton
    from safelight_app import pick_dialog

    row = editor.session.frames[5]
    saved = latest_settings(row)
    raw = Path(row["asset"]["path"]).read_bytes()
    buf = BytesIO()
    Image.open(BytesIO(raw)).save(buf, "PNG")

    def execute(dialog):
        buttons = [b for b in dialog.findChildren(QPushButton) if b.accessibleName() in ("A", "B", "Current")]
        assert len(buttons) == 3
        for _ in range(6 if pick != 2 else 2):
            buttons[pick].click()
        if pick == 2:
            dialog.reject()
        return dialog.result()

    monkeypatch.setattr(pick_dialog.SafelightDialog, "exec", execute)
    monkeypatch.setattr(pick_dialog.PreviewQueue, "request", lambda self, channel, key, work, ready, failed: ready([buf.getvalue()] * 3))
    editor.edit(5)
    result = pick_dialog.pick_better(editor, row, saved, editor.editor.live)
    assert (result is not None) is accept
    save_roll.assert_not_called()


def test_lossless_comparison_save_reopens_with_exact_values(editor, store, save_roll):
    row = editor.session.frames[5]
    draft = EditDraft.start(editor.session.roll, 5)
    choice = grid(row, draft.settings, "color")[19]
    expected = print_base(row, choice)
    assert editor._commit_edits("Color Wheel", [draft.propose(choice)])
    save_roll.assert_called_once()
    reopened = store.load(editor.session.roll["key"])
    row = reopened["frames"][5]
    assert print_base(row, latest_settings(row)) == expected
    newer = EditDraft.start(reopened, 5)
    assert prepare_edits(reopened, "Print", [newer]) is reopened
    with patch("safelight_engine._render") as render:
        develop(row, latest_settings(row), 0)
    assert render.call_args.args[0].config == expected


def test_choices_outside_legacy_precision_save_the_native_print(editor, save_roll, store):
    row = editor.session.frames[5]
    row["config"]["density"] = 0.875
    draft = EditDraft.start(editor.session.roll, 5)
    choice = grid(row, draft.settings, "tone")[0]
    assert editor._commit_edits("Test Strip", [draft.propose(choice)])
    save_roll.assert_called_once()
    saved = latest_settings(store.load(editor.session.roll["key"])["frames"][5])
    assert "values" not in saved
    assert saved["negpy_v1"]["density"] == 0.4
    assert saved == choice


def test_batch_drops_all_choices_if_scan_changes_mid_render(edit_roll):
    row = edit_roll["frames"][5]
    choices = grid(row, latest_settings(row), "tone")

    def replace_scan(*args, **kwargs):
        Path(row["asset"]["path"]).write_bytes(b"another scan")
        return b"preview", ""

    with patch("safelight_engine.ImageProcessor") as create:
        processor = create.return_value
        processor.process_export.side_effect = replace_scan
        with pytest.raises(ValueError, match="source scan has changed"):
            render_comparisons(row, choices)
        processor.process_export.assert_called_once()
        processor.cleanup.assert_called_once()


def test_replaced_output_profile_reaches_previews_and_finished_jpegs(edit_roll, tmp_path):
    row = edit_roll["frames"][5]
    profile = tmp_path / "paper.icc"
    row["config"]["icc_output_path"] = str(profile)
    choice = grid(row, latest_settings(row), "color")[8]
    profiles = Path(__file__).resolve().parents[1] / "icc"
    for name in ("sRGB-v4.icc", "DisplayP3-v4.icc"):
        expected = (profiles / name).read_bytes()
        replacement = tmp_path / name
        replacement.write_bytes(expected)
        replacement.replace(profile)
        (preview,) = render_comparisons(row, [choice], 96)
        for data in (preview, develop(row, choice, 96)):
            assert Image.open(BytesIO(data)).info["icc_profile"] == expected


def test_exact_choice_save_failure_retry_reopen_adjust_and_restore(editor, save_roll, store, safelight):
    roll = editor.session.roll
    row = roll["frames"][5]
    draft = EditDraft.start(roll, 5)
    chosen = grid(row, grid(row, draft.settings, "tone")[24], "color")[18]
    expected = print_base(row, chosen)
    original = deepcopy(row)
    assert editor.session.decide("reject", 5)
    assert editor.session.set_note(5, "Flare")
    save_roll.reset_mock()
    save_roll.side_effect = OSError("No space")
    with patch.object(safelight.QMessageBox, "warning"):
        assert not editor._commit_edits("Compare", [draft.propose(chosen)])
    assert store.load(roll["key"])["frames"][5]["history"] == original["history"]
    save_roll.reset_mock(side_effect=True)
    assert editor._commit_edits("Compare", [draft.propose(chosen)])
    assert not editor._commit_edits("Compare", [draft.propose(chosen)])
    save_roll.assert_called_once()
    reopened = store.load(roll["key"])
    frame = reopened["frames"][5]
    assert frame["note"] == "Flare"
    assert frame["config"] == original["config"]
    assert frame["history"][:-1] == original["history"]
    assert latest_settings(frame) == chosen
    changed = adjust(frame, latest_settings(frame), paper="pakon", orientation=saved_orientation(dict(q=1, m=True)))
    store.save(prepare_edits(reopened, "Paper", [EditDraft.start(reopened, 5).propose(changed)]))
    saved = store.load(roll["key"])
    rotated = saved["frames"][5]
    assert print_base(rotated, latest_settings(rotated)) == replace(expected, exposure=replace(expected.exposure, paper_profile="pakon"))
    restored = EditDraft.start(saved, 5).propose(rotated["history"][1]["settings"])
    store.save(prepare_edits(saved, "Restored V1", [restored], restore=True))
    final = store.load(roll["key"])["frames"][5]
    with patch("safelight_engine._render") as render:
        develop(final, latest_settings(final), 0)
    assert render.call_args.args[0].config == expected
    assert len(final["history"]) == len(original["history"]) + 3


@pytest.mark.parametrize("patch_values", [{"negpy_v1": {}}, {"negpy_v1": None}, {"negpy_v2": {}}, {"negpy_v1": {"density": 1.25}}])
def test_invalid_or_unsupported_snapshot_fails_closed(print_row, patch_values):
    from safelight_app.print_settings import validate_settings

    with pytest.raises(ValueError):
        validate_settings(dict(q=1, m=False, **patch_values))
