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
    assert ("Import failed" if failed else "Retry") in popup.detail.text()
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
