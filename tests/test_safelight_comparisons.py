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


@pytest.mark.parametrize("edit_roll", [ProcessMode.BW, ProcessMode.C41], indirect=True)
@pytest.mark.parametrize("pick", [0, 1, 2])
def test_pick_dialog_cancel_or_finish(editor, monkeypatch, save_roll, store, pick):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from safelight_app import pick_dialog

    frame = editor.session.frames[5]
    saved = latest_settings(frame)
    buf = BytesIO()
    Image.open(frame["asset"]["path"]).save(buf, "PNG")
    factors = ["contrast", "brightness"] if editor.session.roll["bw"] else ["contrast", "brightness", "warmth"]
    expected = PickBetter(frame, saved)

    def execute(dialog):
        assert [button.accessibleName() for button in dialog.buttons] == ["A", "Current", "B"]
        for i, factor in enumerate(factors * 2):
            last = i == expected.rounds - 1
            assert dialog.prompt.text() == ("Refine " if i >= len(factors) else "Compare ") + factor
            assert dialog.counter.text() == f"Round {i + 1} of {expected.rounds}"
            assert dialog.next_button.text() == ("Apply" if last else "Continue")
            assert not dialog.next_button.isEnabled()
            assert dialog.skip.isHidden() == last
            assert not any(button.isChecked() for button in dialog.buttons)
            assert dialog.hint.text() == ("Choose a print to finish." if last else "All three previews match. You can skip this round.")
            dialog.buttons[pick].click()
            assert dialog.buttons[pick].isChecked()
            assert dialog.next_button.isEnabled()
            assert dialog.picker.completed == i
            save_roll.assert_not_called()
            if pick == 2 and last:
                QTest.keyClick(dialog.buttons[pick], Qt.Key.Key_Escape)
                assert not dialog.result()
                break
            if i == 1:
                dialog.skip.click()
                expected.choose(1)
            else:
                if last:
                    assert dialog.hint.text() == (
                        "The print will stay unchanged." if pick == 1 else "Apply saves one version for this frame."
                    )
                dialog.next_button.click()
                expected.choose(pick)
            assert dialog.picker.current == expected.current
        return dialog.result()

    monkeypatch.setattr(pick_dialog.SafelightDialog, "exec", execute)
    monkeypatch.setattr(pick_dialog.PreviewQueue, "request", lambda self, channel, key, work, ready, failed: ready([buf.getvalue()] * 3))
    editor.edit(5)
    editor.editor.start("pick")
    reopened = store.load(editor.session.roll["key"])["frames"][5]
    if pick == 0:
        save_roll.assert_called_once()
        assert len(reopened["history"]) == 2
        assert reopened["history"][-1]["name"] == "Pick Better"
        assert latest_settings(reopened) == expected.current
    else:
        save_roll.assert_not_called()
        assert reopened == frame


def test_pick_focus_selection_and_retry(editor, monkeypatch, save_roll, qapp):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QImage
    from PyQt6.QtTest import QTest
    from safelight_app import pick_dialog

    pending = []
    monkeypatch.setattr(
        pick_dialog.PreviewQueue, "request", lambda self, channel, key, work, ready, failed: pending.append((key, ready, failed))
    )
    editor.edit(5)
    frame = editor.session.frames[5]
    image = QImage(frame["asset"]["path"])
    other = image.copy()
    other.invertPixels()

    def execute(dialog):
        dialog.show()
        qapp.processEvents()
        assert dialog.loading.isVisible()
        assert not dialog.next_button.isEnabled()
        assert not dialog.skip.isVisible()
        pending[-1][2]("failed")
        assert dialog.hint.text() == "Your starting print is unchanged."
        assert dialog.focusWidget() is dialog.next_button
        dialog.next_button.click()
        pending.pop(0)
        pending[-1][1]([image, image, other])
        assert dialog.hint.text() == "Print A looks the same as Current."
        a, center, b = dialog.buttons
        assert dialog.focusWidget() is center
        QTest.keyClick(center, Qt.Key.Key_Left)
        assert dialog.focusWidget() is a
        QTest.keyClick(a, Qt.Key.Key_Left)
        assert dialog.focusWidget() is b
        assert not dialog.next_button.isEnabled()
        QTest.keyClick(b, Qt.Key.Key_Return)
        assert b.isChecked()
        QTest.keyClick(b, Qt.Key.Key_Right)
        assert dialog.focusWidget() is a
        assert b.isChecked()
        QTest.keyClick(a, Qt.Key.Key_Space)
        assert a.isChecked() and not b.isChecked()
        QTest.keyClick(a, Qt.Key.Key_Tab)
        assert dialog.focusWidget().text() == "Cancel"
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
        assert dialog.focusWidget() is dialog.skip
        QTest.keyClick(dialog.skip, Qt.Key.Key_Tab)
        assert dialog.focusWidget() is dialog.next_button
        assert len(pending) == 1
        expected = dialog.choices[0]
        dialog.next_button.click()
        assert len(pending) == 2
        pending[-1][2]("failed")
        assert dialog.next_button.text() == "Retry"
        assert dialog.hint.text() == "Your earlier choices are safe."
        assert not dialog.skip.isVisible()
        dialog.next_button.click()
        assert not dialog.next_button.isEnabled()
        assert pending[-1][0] == pending[-2][0]
        pending[-1][1]([b"invalid"] * 3)
        assert dialog.next_button.text() == "Retry"
        dialog.next_button.click()
        pending[-1][1]([other, image, image])
        assert dialog.hint.text() == "Print B looks the same as Current."
        assert dialog.picker.completed == 1
        assert dialog.picker.current == expected
        assert not dialog.next_button.isEnabled()
        dialog.close()
        return dialog.result()

    monkeypatch.setattr(pick_dialog.SafelightDialog, "exec", execute)
    editor.editor.start("pick")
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
