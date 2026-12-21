"""Exercise the same review commands through Qt buttons and shortcuts."""

import json
from unittest.mock import patch

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def window(safelight_window, roll_file, qapp):
    safelight_window.open_roll(json.loads(roll_file.read_bytes()))
    safelight_window.show()
    qapp.processEvents()
    return safelight_window


def click(parent, action):
    QApplication.processEvents()
    button = parent.findChild(QPushButton, action)
    assert button.isVisible() and button.isEnabled()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


@pytest.mark.parametrize("surface", ["Review", "Contact sheet", "Loupe"])
@pytest.mark.parametrize("keyboard", [False, True])
def test_reject_retry_note_and_undo(window, safelight, roll_file, qapp, surface, keyboard):
    if surface != "Review":
        click(window.page, "sheet")
        window.filter_by("Unreviewed")
        qapp.processEvents()
    if surface == "Loupe":
        if keyboard:
            window.sheet_area.tiles[5].photo.setFocus()
            QTest.keyClick(window.sheet_area.tiles[5].photo, Qt.Key.Key_Space)
        else:
            QTest.mouseClick(window.sheet_area.tiles[5].photo, Qt.MouseButton.LeftButton)
    qapp.processEvents()
    assert window.mode == window.session.state.surface == surface

    def reject():
        if keyboard:
            QTest.keyClick(window.page, Qt.Key.Key_X)
        elif surface == "Contact sheet":
            tile = window.sheet_area.tiles[5]
            tile.photo.setFocus()
            click(tile, "reject")
        else:
            click(window.page, "reject")

    page, state = window.page, window.session.state
    before = roll_file.read_bytes()
    with (
        patch.object(safelight.STORE, "save", side_effect=OSError("No space")) as save,
        patch.object(safelight.QMessageBox, "warning") as warning,
    ):
        reject()
    warning.assert_called_once()
    save.assert_called_once()
    assert window.page is page and window.session.state is state and window.notice is None
    assert roll_file.read_bytes() == before
    with patch.object(safelight.STORE, "save", wraps=safelight.STORE.save) as retry:
        reject()
        qapp.processEvents()
    retry.assert_called_once()
    assert window.mode == window.session.state.surface == surface
    assert window.session.state.index == 6 and window.session.note_target() == 5
    assert window.notice.isVisible()
    assert json.loads(roll_file.read_bytes())["cursor"] == (6 if surface == "Review" else 5)
    with patch.object(safelight.review_ui, "rejection_note", return_value="Flare") as note:
        QTest.keyClick(window.page, Qt.Key.Key_N)
    note.assert_called_once_with(window, 5)
    if surface == "Review" and not keyboard:
        click(window.page, "undo")
    else:
        QTest.keyClick(window.page, Qt.Key.Key_Z)
    assert window.session.state.index == 5 and not window.session.state.undo
    assert window.session.roll == json.loads(roll_file.read_bytes())
    assert window.row["note"] == "Flare" and not window.row["status"]


def test_empty_sheet_still_accepts_undo_after_loupe_decision(window, safelight, roll_file):
    window.filter_by("Rejected")
    window.open_frame(1)
    click(window.page, "keep")
    assert window.session.state.index == 4
    QTest.keyClick(window.page, Qt.Key.Key_K)
    assert window.mode == "Contact sheet" and window.sheet_area is None
    before = roll_file.read_bytes()
    with (
        patch.object(safelight.STORE, "save", side_effect=OSError("No space")),
        patch.object(safelight.QMessageBox, "warning") as warning,
    ):
        QTest.keyClick(window.page, Qt.Key.Key_Z)
    warning.assert_called_once()
    assert window.sheet_area is None and roll_file.read_bytes() == before
    QTest.keyClick(window.page, Qt.Key.Key_Z)
    assert list(window.sheet_area.tiles) == window.session.visible() == [4]
    assert window.session.state.filter == "Rejected" and window.session.state.index == 4


def test_roll_info_only_returns_to_sheet_after_save(window, safelight, roll_file):
    before = roll_file.read_bytes()
    with patch.object(safelight, "RollDialog") as dialog:
        dialog.return_value.values.return_value = {"title": "New title"}
        with (
            patch.object(safelight.STORE, "save", side_effect=OSError("No space")),
            patch.object(safelight.QMessageBox, "warning") as warning,
        ):
            window.metadata(None)
        warning.assert_called_once()
        assert window.mode == "Review" and window.session.roll == json.loads(before)
        assert roll_file.read_bytes() == before
        with patch.object(safelight.STORE, "save", wraps=safelight.STORE.save) as retry:
            window.metadata(None)
    retry.assert_called_once()
    assert window.mode == window.session.state.surface == "Contact sheet"
    assert window.session.roll["title"] == json.loads(roll_file.read_bytes())["title"] == "New title"


def test_sheet_selection_routes_space_and_click_to_the_same_rotation(window, safelight, qapp, roll_file):
    window.filter_by("Unreviewed")
    click(window.page, "select")
    qapp.processEvents()
    with patch.object(safelight.STORE, "save", wraps=safelight.STORE.save) as save:
        QTest.mouseClick(window.sheet_area.tiles[5].photo, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        for i in (2, 6):
            photo = window.sheet_area.tiles[i].photo
            photo.setFocus()
            QTest.keyClick(photo, Qt.Key.Key_Space)
            qapp.processEvents()
        assert window.session.state.selected == {5, 6}
        assert window.mode == "Contact sheet"
        save.assert_not_called()
        click(window.page, "right")
        save.assert_called_once()
    saved = json.loads(roll_file.read_bytes())
    assert saved == window.session.roll
    assert [len(row["history"]) for row in saved["frames"]] == [1, 2, 1, 1, 1, 2, 2, 1]
    assert saved["cursor"] == 5 and window.session.state.selected == {5, 6}
