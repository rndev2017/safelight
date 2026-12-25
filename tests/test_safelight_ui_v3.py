"""Archive, review recovery and darkroom inspection."""

from threading import Event

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton

from negpy.features.process.models import ProcessMode
from safelight_app.profiles import Profile

pytest_plugins = ("tests.safelight_fixtures",)


def test_warning_opens_failed_sheet(safelight_window, safelight, make_roll, qapp):
    w = safelight_window
    make_roll()
    make_roll(key="b" * 32)
    w.resize(1240, 840)
    w.archive()
    w.show()
    qapp.processEvents()
    grid = w.page.findChild(safelight.ArchiveGrid)
    assert grid.columns == 2
    first, second = grid.cards
    assert first.width() == 360
    assert second.x() - first.x() == 384
    first.findChild(QPushButton, "failed_scans").click()
    assert w.session.state.filter == "Failed"
    assert w.session.visible() == [2]
    assert w.session.roll["cursor"] == 5
    assert w.session.pending() == [5, 6]
    assert w.session.count("Unreviewed") == 2


@pytest.mark.parametrize("switch", [True, False])
def test_retry_preserves_review(safelight_window, safelight, store, roll_file, make_roll, monkeypatch, qapp, switch):
    w = safelight_window
    gate = Event()
    key = roll_file.parent.name
    proof = (roll_file.parent / "0.jpg").read_bytes()

    def render(*args):
        assert gate.wait(10)
        return proof

    monkeypatch.setattr(safelight, "develop", render)
    w.open_roll(store.load(key), failed_only=True)
    w.sheet_area.tiles[2].retry_button.click()
    worker = w.retry_worker
    try:
        w.retry(2)
        assert w.retry_worker is worker and len(w.retries) == 1
        assert w.sheet_area.tiles[2].retry_button.isHidden()
        if switch:
            w.filter_by("All")
            assert w.session.decide("keep", 5)
            w.open_roll(store.load(make_roll(key="b" * 32).parent.name))
    finally:
        gate.set()
        assert worker.wait(10000)
        qapp.processEvents()
    assert not w.retries and not w.retry_errors
    saved = store.load(key)["frames"]
    assert "error" not in saved[2]
    if switch:
        assert saved[5]["status"] == "keep"
        assert "error" in w.session.frames[2]
    else:
        assert w.session.state.filter == "All"
        assert w.session.pending() == [2, 5, 6]


def test_darkroom_inspection(editor, safelight, monkeypatch, save_roll):
    editor.edit(1)
    save_roll.reset_mock()
    dialogs = []
    monkeypatch.setattr(safelight.SafelightDialog, "exec", lambda dialog: dialogs.append(dialog))
    editor.editor.shortcuts()
    keys = dialogs.pop()
    keys.query.setText("Space")
    assert keys.empty.isHidden()
    keys.select("Orientation")
    assert not keys.empty.isHidden()
    keys.query.setText("flip")
    assert keys.empty.isHidden()
    keys.clear_search()
    assert keys.category is None

    frame = editor.editor.row
    history = frame["history"]
    mono = Profile(ProcessMode.BW).settings(frame, history[-1]["settings"])
    history.append(dict(history[-1], settings=mono))
    editor.editor.details()
    details = dialogs.pop()
    assert details.versions.currentIndex() == 2
    assert details.color.isHidden()
    details.versions.setCurrentIndex(0)
    assert not details.color.isHidden()
    assert "V0" in details.filename.text()
    assert details.values
    save_roll.assert_not_called()


def test_failed_retry_keeps_reason_until_recovery(safelight_window, safelight, store, roll_file, monkeypatch, qapp):
    w = safelight_window
    w.open_roll(store.load(roll_file.parent.name), failed_only=True)
    w.show()
    qapp.processEvents()

    def unreadable(*args):
        raise OSError

    monkeypatch.setattr(safelight, "develop", unreadable)
    tile = w.sheet_area.tiles[2]
    tile.retry_button.setFocus()
    QTest.keyClick(tile.retry_button, Qt.Key.Key_Space)
    assert w.retry_worker.wait(10000)
    qapp.processEvents()
    assert tile.retry_button.isVisible()
    assert "03.tif" in tile.data.retry_error
    assert tile.failure_text.width() >= tile.failure_text.fontMetrics().horizontalAdvance(tile.failure_text.text())
    monkeypatch.setattr(safelight, "develop", lambda *args: (roll_file.parent / "0.jpg").read_bytes())
    tile.retry_button.setFocus()
    QTest.keyClick(tile.retry_button, Qt.Key.Key_Return)
    assert w.retry_worker.wait(10000)
    qapp.processEvents()
    assert not w.retry_errors
    assert w.session.count("Failed") == 0
