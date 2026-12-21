import json
from unittest.mock import patch

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def review(safelight_window, roll_file):
    safelight_window.open_roll(json.loads(roll_file.read_bytes()))
    return safelight_window


@pytest.mark.parametrize(("cursor", "expected"), [(6, 6), (2, 5), (4, 5), (7, 5)])
def test_open_resumes_at_the_next_pending_frame(safelight_window, make_roll, cursor, expected):
    roll_file = make_roll(cursor=cursor)
    safelight_window.open_roll(json.loads(roll_file.read_bytes()))
    assert (safelight_window.mode, safelight_window.i) == ("Review", expected)
    assert json.loads(roll_file.read_bytes())["cursor"] == expected


def test_guided_arrows_include_marked_frames_but_skip_seeks_pending_frames(review, roll_file):
    before = json.loads(roll_file.read_bytes())
    assert review.remaining() == [5, 6]
    for target in (6, 7, 0, 1, 3):
        review.browse(1)
        assert review.i == target
    for target in (5, 6, 5):
        review.skip()
        assert review.i == target
        assert json.loads(roll_file.read_bytes())["cursor"] == target
    assert not review.undo
    assert json.loads(roll_file.read_bytes()) == before


def test_skip_and_reject_the_last_pending_frame(review, roll_file):
    review.decide("keep")
    review.skip()
    assert review.mode == "Contact sheet"
    assert review.remaining() == [6]
    review.review()
    assert (review.mode, review.i) == ("Review", 6)
    review.decide("reject")
    assert (review.mode, review.recent) == ("Contact sheet", 6)
    assert not review.remaining()
    review.open_roll(json.loads(roll_file.read_bytes()))
    assert review.mode == "Contact sheet"
    assert review.rows[6]["status"] == "reject"


def press_note(window):
    assert window.handle_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_N, Qt.KeyboardModifier.NoModifier))


def test_reject_and_note_frame_06_then_reopen_on_07(review, roll_file, safelight, monkeypatch):
    expected = json.loads(roll_file.read_bytes())
    rejected, pending = expected["frames"][5:7]
    assert rejected["asset"]["hash"] == pending["asset"]["hash"]
    review.decide("reject")
    assert (review.i, review.recent) == (6, 5)
    rejected["status"] = "reject"
    expected["cursor"] = 6
    assert json.loads(roll_file.read_bytes()) == expected

    monkeypatch.setattr(safelight.review_ui, "rejection_note", lambda window, i: "Soft focus")
    press_note(review)
    rejected["note"] = "Soft focus"
    saved = json.loads(roll_file.read_bytes())
    assert saved == expected

    review.open_roll(saved)
    assert (review.mode, review.i) == ("Review", 6)
    assert review.rows[5]["note"] == "Soft focus"
    assert review.recent is None and not review.undo


def test_browsing_redirects_the_note_shortcut_to_the_current_rejection(review, roll_file, safelight, monkeypatch):
    review.decide("reject")
    review.browse(-1)
    review.browse(-1)
    assert review.i == 4 and review.recent is None
    monkeypatch.setattr(safelight.review_ui, "rejection_note", lambda window, i: "Light leak")
    press_note(review)
    rows = json.loads(roll_file.read_bytes())["frames"]
    assert rows[4]["note"] == "Light leak" and not rows[5]["note"]


@pytest.mark.parametrize(("answer", "expected"), [(None, "Motion blur"), ("", ""), ("Camera shake", "Camera shake")])
def test_tile_note_uses_the_explicit_frame_even_after_a_different_rejection(review, roll_file, safelight, monkeypatch, answer, expected):
    review.sheet()
    review.decide("reject", 5)
    assert review.recent == 5
    monkeypatch.setattr(safelight.review_ui, "rejection_note", lambda window, i: answer)
    review.note(1)
    rows = json.loads(roll_file.read_bytes())["frames"]
    assert (rows[1]["status"], rows[1]["note"]) == ("reject", expected)
    assert not rows[5]["note"]


def test_undo_restores_the_cursor_and_keeps_later_notes_and_edits(review, roll_file, safelight, monkeypatch):
    review.decide("reject")
    monkeypatch.setattr(safelight.review_ui, "rejection_note", lambda window, i: "Flare")
    review.note(5)
    review.turn(1)
    review.revert()
    assert (review.mode, review.i, review.recent) == ("Review", 5, None)
    assert not review.undo
    review.open_roll(json.loads(roll_file.read_bytes()))
    assert review.i == 5
    assert (review.row["status"], review.row["note"]) == ("", "Flare")
    history = review.rows[6]["history"]
    assert [v["settings"]["q"] for v in history] == [0, 1]


@pytest.mark.parametrize(("index", "mark"), [(5, "keep"), (5, "reject"), (0, "reject"), (0, ""), (1, "keep"), (1, "")])
def test_sheet_decision_and_undo_preserve_every_other_field(review, roll_file, index, mark):
    original = json.loads(roll_file.read_bytes())
    review.sheet()
    review.decide(mark, index)
    saved = json.loads(roll_file.read_bytes())
    assert saved["frames"][index]["status"] == mark
    saved["frames"][index]["status"] = original["frames"][index]["status"]
    assert saved == original
    review.revert()
    assert (review.mode, review.i) == ("Contact sheet", index)
    assert json.loads(roll_file.read_bytes()) == original


def test_filter_uses_original_indices_and_falls_back_to_last_remaining_frame(review):
    review.filter_by("Keepers")
    assert review.visible == [0, 3, 7]
    review.decide("reject", 3)
    assert (review.visible, review.i) == ([0, 7], 7)
    review.decide("", 7)
    assert (review.visible, review.i) == ([0], 0)
    review.revert()
    assert (review.visible, review.i) == ([0, 7], 7)
    review.revert()
    assert (review.visible, review.i) == ([0, 3, 7], 3)


def test_loupe_returns_to_sheet_when_only_a_failed_proof_matches(review):
    review.filter_by("Unreviewed")
    assert review.visible == [2, 5, 6]
    review.open_frame(2)
    assert review.mode == "Contact sheet"
    review.open_frame(5)
    assert review.sequence() == [5, 6]
    review.decide("keep")
    assert (review.mode, review.i) == ("Loupe", 6)
    review.decide("reject")
    assert (review.mode, review.visible) == ("Contact sheet", [2])
    assert not review.valid_visible()
    review.revert()
    assert (review.filter, review.visible, review.i) == ("Unreviewed", [2, 6], 6)


def test_repeated_marks_failed_proofs_and_selection_block_decisions(review, roll_file):
    original = json.loads(roll_file.read_bytes())
    review.sheet()
    with patch.object(review, "save", wraps=review.save) as save:
        review.decide("keep", 0)
        review.decide("reject", 2)
        review.select_all()
        assert review.selected == {0, 1, 3, 4, 5, 6, 7}
        review.deselect()
        assert review.selecting and not review.selected
        review.decide("keep", 5)
        review.clear_marks()
        assert not review.undo and review.r == original
        save.assert_not_called()


def test_zoom_filters_and_bounded_browsing_leave_the_saved_cursor_alone(review, roll_file):
    with patch.object(review, "save", wraps=review.save) as save:
        review.toggle_zoom()
        review.sheet()
        review.toggle_marks()
        review.filter_by("Rejected")
        review.browse(-1)
        assert review.i == 1
        review.open_frame(1)
        review.browse(1)
        review.browse(1)
        assert (review.mode, review.i) == ("Loupe", 4)
        assert json.loads(roll_file.read_bytes())["cursor"] == 5
        save.assert_not_called()


def test_clear_marks_only_changes_selected_marked_frames_as_one_group(review, roll_file):
    original = json.loads(roll_file.read_bytes())
    review.sheet()
    for index in (6, 3, 1):
        review.toggle(index, True)
    review.clear_marks()
    assert not review.selecting and not review.selected
    assert [row["status"] for row in review.rows] == ["keep", "", "", "", "reject", "", "", "keep"]
    assert review.rows[1]["note"] == "Motion blur"
    assert json.loads(roll_file.read_bytes()) == review.r
    review.revert()
    assert review.i == 1 and not review.undo
    assert json.loads(roll_file.read_bytes()) == original


def test_undo_from_loupe_restores_the_filter_and_keeps_an_intervening_rotation(review, roll_file):
    review.filter_by("Rejected")
    review.select_all()
    review.clear_marks()
    assert review.filter == "Rejected" and not review.visible
    review.filter_by("All")
    review.open_frame(1)
    review.turn(1)
    review.revert()
    assert (review.mode, review.filter, review.visible, review.i) == ("Loupe", "Rejected", [1, 4], 1)
    saved = json.loads(roll_file.read_bytes())
    assert [saved["frames"][i]["status"] for i in (1, 4)] == ["reject", "reject"]
    assert [v["settings"]["q"] for v in saved["frames"][1]["history"]] == [0, 3, 0]
