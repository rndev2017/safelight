import json
import subprocess
import sys
from copy import deepcopy
from unittest.mock import Mock, patch

import pytest

from safelight_app.review import ReviewSession

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def save():
    return Mock()


@pytest.fixture
def session(roll_file, save):
    return ReviewSession(json.loads(roll_file.read_bytes()), save)


def test_review_and_storage_run_without_qt_or_negpy(roll_file):
    script = """
import sys
from pathlib import Path
from safelight_app.review import ReviewSession
from safelight_app.storage import RollStore
path = Path(sys.argv[1])
store = RollStore(path.parents[2])
session = ReviewSession(store.load(path.parent.name), store.save)
assert session.decide("reject")
assert session.note_target() == 5
assert not {"PyQt6", "negpy", "safelight_desktop", "safelight_review"} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-c", script, str(roll_file)], check=True)
    saved = json.loads(roll_file.read_bytes())
    assert saved["cursor"] == 6 and saved["frames"][5]["status"] == "reject"


@pytest.mark.parametrize("flag", ["keep", "reject"])
def test_guided_mark_and_advance_share_one_save(session, flag, save):
    previous = session.roll
    expected = deepcopy(previous)
    expected["frames"][5]["status"] = flag
    expected["cursor"] = 6
    assert session.decide(flag)
    save.assert_called_once_with(expected)
    assert session.roll == expected and session.state.index == 6
    assert previous["frames"][5]["status"] == "" and previous["cursor"] == 5
    save.reset_mock()
    assert session.undo()
    save.assert_called_once_with(previous)
    assert session.state.index == 5 and not session.state.undo


def test_session_saves_before_publishing_the_decision(session, save):
    old_state, old_roll = session.state, session.roll

    def inspect(candidate):
        assert session.state is old_state and session.roll is old_roll
        assert not session.state.undo
        assert candidate["cursor"] == 6 and session.roll["cursor"] == 5

    save.side_effect = inspect
    assert session.decide("reject")
    assert session.state.recent == 5 and session.state.index == 6


@pytest.mark.parametrize("action", ["reject", "skip", "browse", "clear", "undo", "note", "last", "loupe", "group_undo"])
def test_failed_save_retains_both_snapshots_and_retry_saves_once(session, save, action):
    if action in ("clear", "group_undo"):
        session.filter_by("Rejected")
        session.select_all()
        if action == "group_undo":
            session.clear_marks()
    elif action in ("undo", "note", "last"):
        session.decide("reject")
    elif action == "loupe":
        session.filter_by("Unreviewed")
        session.open_loupe(5)
    command = {
        "reject": lambda: session.decide("reject"),
        "last": lambda: session.decide("keep"),
        "loupe": lambda: session.decide("keep"),
        "skip": session.skip,
        "browse": lambda: session.browse(-1),
        "clear": session.clear_marks,
        "undo": session.undo,
        "group_undo": session.undo,
        "note": lambda: session.set_note(5, "Flare"),
    }[action]
    state, roll = session.state, session.roll
    before = deepcopy(roll)
    save.reset_mock()
    save.side_effect = OSError("No space")
    with pytest.raises(OSError, match="No space"):
        command()
    save.assert_called_once()
    candidate = save.call_args.args[0]
    assert session.state is state and session.roll is roll
    assert roll == before
    save.reset_mock(side_effect=True)
    assert command()
    save.assert_called_once_with(candidate)
    assert session.roll == candidate and session.roll != before
    assert roll == before


def test_no_writes_for_view_changes_ignored_decisions_or_unchanged_notes(session, save):
    session.show_sheet()
    session.filter_by("Rejected")
    session.decide("reject", 1)
    session.set_note(1, "Motion blur")
    session.select_all()
    session.decide("keep", 1)
    session.clear_selection()
    session.open_loupe(1)
    session.browse(1)
    session.show_sheet()
    session.filter_by("Unreviewed")
    session.decide("keep", 2)
    assert session.count("Unreviewed") == 2 and session.count("Failed") == 1 and session.pending() == [5, 6]
    assert session.keepers() == [0, 3, 7]
    assert not session.state.undo
    save.assert_not_called()


def test_programmatic_focus_keeps_the_note_target_and_new_focus_clears_it(session):
    session.show_sheet()
    session.decide("reject", 5)
    assert session.state.index == 6
    session.focus_frame(6)
    assert session.note_target() == 5
    session.focus_frame(1)
    assert session.state.recent is None and session.note_target() == 1


def test_cannot_replace_the_roll_or_reorder_duplicate_scans(session, save):
    other = deepcopy(session.roll)
    other["key"] = "different"
    with pytest.raises(ValueError):
        session.replace_roll(other)
    shuffled = deepcopy(session.roll)
    rows = shuffled["frames"]
    rows[5], rows[6] = rows[6], rows[5]
    with pytest.raises(ValueError):
        session.replace_roll(shuffled)
    save.assert_not_called()


def test_failed_serialization_keeps_metadata_and_review_state(session, save):
    original = session.roll
    state = session.state
    assert not session.replace_roll(deepcopy(original))
    save.assert_not_called()
    candidate = original.copy()
    candidate["title"] = "New title"
    save.side_effect = TypeError("Could not serialize")
    with pytest.raises(OSError):
        session.replace_roll(candidate)
    assert session.roll is original and session.state is state
    save.reset_mock(side_effect=True)
    assert session.replace_roll(candidate)
    save.assert_called_once_with(candidate)
    assert session.state is state


def test_guided_undo_restores_sheet_filter_without_restricting_guided_arrows(session, save):
    session.filter_by("Rejected")
    session.select_all()
    session.clear_marks()
    session.resume()
    save.reset_mock()
    assert session.undo()
    save.assert_called_once()
    assert session.state.surface == "Review" and session.state.index == 1
    assert session.sequence() == [0, 1, 3, 4, 5, 6, 7]
    session.show_sheet()
    assert session.state.filter == "Rejected" and session.visible() == [1, 4]


def test_failed_roll_switch_retains_the_previous_session(safelight, safelight_window, make_roll):
    first = make_roll()
    second = make_roll(cursor=2, key="b" * 32)
    window = safelight_window
    window.open_roll(json.loads(first.read_bytes()))
    window.decide("reject")
    session, page = window.session, window.page
    before = second.read_bytes()
    with patch.object(safelight.STORE, "save", side_effect=OSError("No space")), patch.object(safelight.QMessageBox, "warning") as warning:
        window.open_roll(json.loads(before))
    warning.assert_called_once()
    assert window.session is session and window.page is page
    assert window.session.state.recent == 5 and len(window.session.state.undo) == 1
    assert second.read_bytes() == before
    window.open_roll(json.loads(before))
    assert window.session is not session and not window.session.state.undo and window.session.state.recent is None
    assert json.loads(second.read_bytes())["cursor"] == window.session.state.index == 5


@pytest.mark.parametrize("action", ["reject", "undo", "clear", "rotate", "note"])
def test_window_keeps_focus_selection_and_history_on_failed_save(safelight, safelight_window, roll_file, action, save_roll):
    window = safelight_window
    window.open_roll(json.loads(roll_file.read_bytes()))
    if action in ("undo", "note"):
        window.decide("reject")
    elif action in ("clear", "rotate"):
        window.filter_by("Rejected")
        window.select_all()
    command = {
        "reject": lambda: window.decide("reject"),
        "undo": window.revert,
        "clear": window.clear_marks,
        "rotate": lambda: window.turn(1),
        "note": lambda: window.note(5),
    }[action]
    before = roll_file.read_bytes()
    page, state, notice = window.page, window.session.state, window.notice
    save_roll.reset_mock()
    save_roll.side_effect = OSError("No space")
    with (
        patch.object(safelight.review_ui, "rejection_note", return_value="Flare"),
        patch.object(safelight.QMessageBox, "warning") as warning,
        patch.object(safelight, "show_toast") as toast,
    ):
        command()
        warning.assert_called_once()
        toast.assert_not_called()
        save_roll.assert_called_once()
        assert window.page is page and window.notice is notice
        assert window.session.state is state
        assert window.session.roll == json.loads(before) and roll_file.read_bytes() == before
    save_roll.reset_mock(side_effect=True)
    with patch.object(safelight.review_ui, "rejection_note", return_value="Flare"):
        command()
    save_roll.assert_called_once()
    assert window.session.roll == json.loads(roll_file.read_bytes())
    assert window.session.roll != json.loads(before)
