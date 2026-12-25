"""Print history follows the edited frame and stays separate from review undo."""

from unittest.mock import patch

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QComboBox, QPushButton, QSlider

pytest_plugins = ("tests.safelight_fixtures",)


def sharpen_control(editor):
    # Sharpen is the only nonzero slider on these proofs.
    (slider,) = (s for s in editor.page.findChildren(QSlider) if s.value())
    return slider


def test_drag_and_paper_each_append_one_version_and_ignore_unchanged_values(editor, save_roll, store):
    key = editor.session.roll["key"]
    before = store.load(key)["frames"][1]["history"]
    editor.edit(1)
    slider = sharpen_control(editor)
    slider.setSliderDown(True)
    slider.setValue(30)
    slider.setValue(41)
    save_roll.assert_not_called()
    slider.setSliderDown(False)
    save_roll.assert_called_once()
    save_roll.reset_mock()

    slider.setSliderDown(True)
    slider.setValue(12)
    slider.setValue(41)
    slider.setSliderDown(False)
    darkroom = editor.editor
    darkroom.desk.profile.click()
    panel = darkroom.profiles
    panel.select(panel.saved)
    assert not darkroom.apply.isEnabled()
    save_roll.assert_not_called()

    choice = list(panel.tiles)[1]
    panel.tiles[choice].click()
    save_roll.assert_not_called()
    expected = choice.settings(darkroom.row, darkroom.saved)
    darkroom.apply.click()
    save_roll.assert_called_once()
    editor.open_roll(store.load(key))
    *prior, sharpen, print_on_paper = editor.session.frames[1]["history"]
    assert prior == before
    assert sharpen["settings"] == dict(before[-1]["settings"], sharp=41)
    assert print_on_paper["settings"] == expected


def test_restoring_v0_appends_its_original_orientation_and_preserves_later_versions(editor, save_roll, safelight, store, monkeypatch):
    key = editor.session.roll["key"]
    editor.edit(1)
    sharpen_control(editor).setValue(50)
    before = store.load(key)["frames"][1]
    save_roll.reset_mock()

    def restore_original(dialog):
        for box in dialog.findChildren(QComboBox):
            box.setCurrentIndex(0)
        dialog.findChild(QPushButton, "historyChoice").click()
        dialog.findChild(QPushButton, "restoreVersion").click()

    from safelight_app.darkroom import editor as darkroom

    monkeypatch.setattr(safelight, "PreviewQueue", darkroom.PreviewQueue)
    monkeypatch.setattr(safelight.SafelightDialog, "exec", restore_original)
    editor.history()
    save_roll.assert_called_once()
    editor.open_roll(store.load(key))
    row = editor.session.frames[1]
    assert row["history"][:-1] == before["history"]
    assert row["history"][-1]["settings"] == before["history"][0]["settings"]
    assert (row["status"], row["note"]) == ("reject", "Motion blur")


def test_failed_edit_resets_the_slider_and_retry_survives_review_undo(editor, save_roll, safelight, store):
    editor.decide("reject")
    editor.session.set_note(5, "Flare")
    editor.edit(5)
    state = editor.session.state
    key = editor.session.roll["key"]
    before = store.load(key)
    save_roll.reset_mock()
    save_roll.side_effect = OSError("No space")
    with patch.object(safelight.QMessageBox, "warning") as warning:
        sharpen_control(editor).setValue(60)
    warning.assert_called_once()
    save_roll.assert_called_once()
    assert editor.session.state == state
    assert editor.session.roll == store.load(key) == before
    assert sharpen_control(editor).value() == 25

    save_roll.reset_mock(side_effect=True)
    sharpen_control(editor).setValue(60)
    save_roll.assert_called_once()
    assert editor.session.state == state
    editor.sheet()
    editor.revert()
    editor.open_roll(store.load(key))
    edited, duplicate = editor.session.frames[5:7]
    assert (edited["status"], edited["note"]) == ("", "Flare")
    assert [v["settings"]["sharp"] for v in edited["history"]] == [25, 60]
    assert duplicate == before["frames"][6]


def test_group_turn_saves_both_frames_or_neither(editor, save_roll, safelight, store):
    editor.filter_by("Rejected")
    editor.select_all()
    key = editor.session.roll["key"]
    before = store.load(key)
    save_roll.side_effect = OSError("No space")
    with patch.object(safelight.QMessageBox, "warning") as warning:
        editor.turn(1)
    warning.assert_called_once()
    save_roll.assert_called_once()
    assert editor.session.roll == store.load(key) == before
    assert editor.session.state.selected == {1, 4}

    save_roll.reset_mock(side_effect=True)
    editor.turn(1)
    save_roll.assert_called_once()
    saved = store.load(key)
    assert editor.session.roll == saved
    for i, turns in ((1, 0), (4, 1)):
        last = saved["frames"][i]["history"].pop()
        assert last["settings"] == dict(before["frames"][i]["history"][-1]["settings"], q=turns)
    assert saved == before


def test_compare_return_cancels_until_a_print_and_restore_are_chosen(editor, safelight, monkeypatch, save_roll, qapp):
    from safelight_app.darkroom import editor as darkroom

    monkeypatch.setattr(safelight, "PreviewQueue", darkroom.PreviewQueue)
    editor.edit(1)
    sharpen_control(editor).setValue(50)
    save_roll.reset_mock()

    def inspect(dialog):
        dialog.show()
        qapp.processEvents()
        restore = dialog.findChild(QPushButton, "restoreVersion")
        assert not restore.isEnabled()
        assert dialog.focusWidget().isDefault()
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Return)
        assert not dialog.isVisible()
        save_roll.assert_not_called()
        dialog.show()
        qapp.processEvents()
        left, right = dialog.findChildren(QPushButton, "historyChoice")
        left.setFocus()
        QTest.keyClick(left, Qt.Key.Key_Return)
        assert restore.isEnabled() and left.isChecked()
        right.click()
        assert right.isChecked() and not left.isChecked()
        dialog.findChildren(QComboBox)[1].setCurrentIndex(0)
        assert not restore.isEnabled()
        left.click()
        restore.setFocus()
        QTest.keyClick(restore, Qt.Key.Key_Return)
        assert not dialog.isVisible()

    monkeypatch.setattr(safelight.SafelightDialog, "exec", inspect)
    editor.history()
    save_roll.assert_called_once()


def test_version_steps_show_dates_and_current_print(editor, safelight, monkeypatch, qapp):
    from PyQt6.QtWidgets import QLabel
    from negpy.desktop.view.widgets.step_combo import StepCombo
    from safelight_app.darkroom import editor as darkroom

    editor.edit(1)
    monkeypatch.setattr(safelight, "PreviewQueue", darkroom.PreviewQueue)

    def inspect(dialog):
        dialog.show()
        qapp.processEvents()
        left, right = dialog.findChildren(StepCombo)
        assert left.currentIndex() == 0 and right.currentIndex() == 1
        assert "2026" in left.accessibleName() and "Current" not in left.accessibleName()
        assert "Current" in right.accessibleName()
        assert any(x.text().endswith("Coast · Frame 02") for x in dialog.findChildren(QLabel))
        dialog.findChild(QPushButton, "historyChoice").click()
        restore = dialog.findChild(QPushButton, "restoreVersion")
        assert restore.isEnabled()
        QTest.mouseClick(left, Qt.MouseButton.LeftButton, pos=left.rect().topRight() + QPoint(-8, 12))
        assert left.currentIndex() == 1 and not restore.isEnabled()
        assert left.accessibleName() == right.accessibleName()
        QTest.mouseClick(left, Qt.MouseButton.LeftButton, pos=left.rect().topRight() + QPoint(-8, 12))
        assert left.currentIndex() == 1
        dialog.reject()

    monkeypatch.setattr(safelight.SafelightDialog, "exec", inspect)
    editor.history()
    assert safelight.edit_time({}, False) == ""
    assert safelight.edit_time({"time": "bad date"}, True) == "Current"
