from threading import Event

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton

from safelight_archive import PendingRoll, ProofProgress

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.mark.parametrize("failed", [False, True])
def test_background_completion_preserves_review_and_foreground_worker(
    safelight, safelight_window, roll_file, roll_metadata, tmp_path, monkeypatch, qapp, failed
):
    window = safelight_window
    release = Event()
    saved = []

    def ingest(folder, metadata, progress):
        assert release.wait(5)
        progress(ProofProgress(1, 2))
        if failed:
            raise OSError("Missing scan")
        progress(ProofProgress(2, 2, failed=1))
        return {"key": "b" * 32}

    monkeypatch.setattr(safelight, "ingest", ingest)
    window.show()
    window.enqueue([PendingRoll(tmp_path, 2, dict(roll_metadata, title="Waterfront"))])
    worker = window.import_worker
    try:
        assert not window.busy and not window.close()
        tile = window.page.findChild(QPushButton, "tile")
        assert tile.isEnabled()
        tile.click()
        window.review()
        index = window.session.state.index
        QTest.keyClick(window, Qt.Key.Key_K)
        assert window.session.frames[index]["status"] == "keep"
        page, state = window.page, window.session.state
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        window.work("Saving", lambda _: "saved", saved.append)
        foreground = window.worker
        assert foreground is not worker
    finally:
        release.set()
        assert worker.wait(10000)
    assert foreground.wait(10000)
    qapp.processEvents()
    assert saved == ["saved"] and not window.busy
    assert not window.imports.pending and window.import_worker is None
    assert window.page is page and window.page.isEnabled()
    assert window.session.state == state and window.session.roll["key"] == roll_file.parent.name
    popup = window.import_status
    popup.button.click()
    assert popup.isVisible()
    assert popup.open_button.isVisible() != failed
    assert ("Import failed" if failed else "1 proof ready · 1 failed scan") in popup.detail.text()
    QTest.keyClick(popup, Qt.Key.Key_Escape)
    assert not popup.isVisible() and window.session.state == state


def test_import_panel_tracks_card_and_opens_only_on_request(safelight_window, roll_file, roll_metadata, tmp_path, qapp):
    w = safelight_window
    w.resize(900, 650)
    w.show()
    w.imports.enqueue([PendingRoll(tmp_path, 12, dict(roll_metadata, title="Long title " * 30))])
    w.imports.begin()
    w.archive()
    w.proof_progress(ProofProgress(6, 12))
    popup = w.import_status
    qapp.processEvents()
    popup.button.setFocus()
    QTest.keyClick(popup.button, Qt.Key.Key_Return)
    qapp.processEvents()
    assert popup.isVisible() and popup.width() == 340
    assert popup.meter.value() == w.meter.value() == 6
    assert not popup.hint.isVisible() and not popup.open_button.isVisible()
    w.proof_progress(ProofProgress(12, 12))
    w.imports.finish(roll_file.parent.name)
    w.refresh_import()
    qapp.processEvents()
    assert w.mode == "Archive" and w.import_status.open_button.isVisible()
    w.import_status.open_button.click()
    assert w.session.roll["key"] == roll_file.parent.name and not w.import_status


def test_failed_import_survives_restart_and_queues_one_retry(safelight, safelight_window, tmp_path, roll_metadata, monkeypatch, qapp):
    from PyQt6.QtWidgets import QLabel

    source = tmp_path / "Disconnected"
    item = PendingRoll(source, 3, dict(roll_metadata, title="Big Sur", crop=True))
    other = PendingRoll(tmp_path, 1, roll_metadata)
    attempts = []

    def ingest(folder, metadata, progress):
        attempts.append((folder, metadata))
        if not folder.is_dir():
            raise FileNotFoundError(folder)
        progress(ProofProgress(1, 1))
        return {"key": "c" * 32}

    def finish(window):
        assert window.import_worker.wait(5000)
        qapp.processEvents()

    monkeypatch.setattr(safelight, "ingest", ingest)
    safelight_window.enqueue([item])
    finish(safelight_window)
    assert safelight_window.failure_file.exists()
    safelight_window.close()
    w = safelight.Window()
    w.show()
    qapp.processEvents()
    try:
        assert w.imports.failures == {source: (item, "folder")}
        button = w.page.findChild(QPushButton, "retry_import")
        button.setFocus()
        QTest.keyClick(button, Qt.Key.Key_Return)
        finish(w)
        assert w.imports.failures == {source: (item, "folder")}
        source.mkdir()
        w.enqueue([other])
        w.page.findChild(QPushButton, "retry_import").click()
        w.retry_import(item)
        assert w.imports.pending == [other, item]
        assert any(label.text() == "Queued for retry" for label in w.page.findChildren(QLabel))
        finish(w)
        finish(w)
        assert not w.imports.failures and not w.failure_file.exists()
        assert w.page.findChild(QPushButton, "retry_import") is None
        assert attempts == [(i.folder, i.metadata) for i in (item, item, other, item)]
    finally:
        w.close()
        w.deleteLater()
        qapp.sendPostedEvents(w, QEvent.Type.DeferredDelete)


def test_card_and_panel_count_completed_scans_separately_from_failures(safelight_window, tmp_path, roll_metadata, qapp):
    w = safelight_window
    w.imports.enqueue([PendingRoll(tmp_path, 12, roll_metadata)])
    w.imports.begin()
    w.archive()
    w.show()
    qapp.processEvents()
    w.proof_progress(ProofProgress(6, 12))
    assert w.phase.text() == "Making proofs"
    assert w.count.text() == "6 of 12" and w.failed_scans.isHidden()
    assert w.import_status.detail.text() == "Making proofs · 6 of 12"
    w.proof_progress(ProofProgress(7, 12, failed=1))
    assert w.failed_scans.text() == "1 failed scan" and w.failed_scans.isVisible()
    assert w.import_status.detail.text() == "Making proofs · 7 of 12 · 1 failed scan"
    w.proof_progress(ProofProgress(12, 12, failed=2))
    w.imports.finish("a" * 32)
    w.refresh_import()
    assert w.import_status.detail.text() == "10 proofs ready · 2 failed scans"
    assert w.import_status.button.accessibleName() == "2 failed scans"


def test_missing_folder_watch_follows_reconnect_and_stops_with_the_card(tmp_path, qapp):
    from PyQt6 import sip
    from PyQt6.QtCore import QFileSystemWatcher

    from safelight_app.import_status import failure_hint

    folder = tmp_path / "drive" / "roll"
    hint = failure_hint(folder, "folder")

    def watch(directory):
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        (watcher,) = hint.findChildren(QFileSystemWatcher)
        assert watcher.directories() == [str(directory)]
        return watcher

    parent = watch(tmp_path)
    parent.directoryChanged.emit(str(tmp_path))
    assert watch(tmp_path) is parent
    folder.parent.mkdir()
    parent.directoryChanged.emit(str(tmp_path))
    drive = watch(folder.parent)
    assert "unavailable" in hint.text()
    folder.mkdir()
    drive.directoryChanged.emit(str(folder.parent))
    assert watch(folder.parent) is drive
    assert "is available" in hint.text()
    folder.rmdir()
    drive.directoryChanged.emit(str(folder.parent))
    disconnected = watch(folder.parent)
    assert "unavailable" in hint.text()
    hint.deleteLater()
    qapp.sendPostedEvents(hint, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert sip.isdeleted(disconnected)
