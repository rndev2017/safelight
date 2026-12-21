import os
import json
import time
import sys
import traceback
from pathlib import Path
from io import BytesIO
import numpy as np
from PIL import Image
from tempfile import TemporaryDirectory
from hashlib import sha256

os.environ["QT_QPA_PLATFORM"] = "offscreen"


def fail(*exc):
    traceback.print_exception(*exc)
    os._exit(1)


sys.excepthook = fail
with TemporaryDirectory() as temp:
    os.environ["SAFELIGHT_HOME"] = temp
    from safelight_desktop import application, Window, RollDialog, develop, pdf, QMessageBox, QSlider, QPushButton
    from PyQt6.QtTest import QTest
    from PyQt6.QtCore import Qt, QTimer, QPoint
    from safelight_feedback import FeedbackDialog, FeedbackHistory

    app = application()
    QMessageBox.warning = lambda w, t, s: fail(RuntimeError, RuntimeError(s), None)
    folder = Path(temp) / "Gold 200 Leica M6"
    folder.mkdir()
    for i in [1, 10, 2]:
        x = np.linspace(0.05, 0.93, 720)
        a = np.broadcast_to(x, (480, 720))
        Image.fromarray((np.stack([a, 0.73 * a, 0.54 * a], 2) * (202 + i)).astype("uint8")).save(folder / f"{i}.tif")

    def digest():
        return [sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())]

    original = digest()
    w = Window()
    w.show()

    def wait():
        t = time.monotonic()
        while w.busy:
            app.processEvents()
            time.sleep(0.01)
            assert time.monotonic() - t < 100
        app.processEvents()

    def shot(s):
        if os.getenv("SHOTS"):
            w.grab().save("/tmp/" + s + ".png")

    index = Path(temp) / "feedback.json"
    from PyQt6.QtWidgets import QLabel

    def annotate():
        dialog = app.activeModalWidget()
        assert isinstance(dialog, FeedbackDialog)
        assert not dialog.save.isEnabled()
        canvas = dialog.canvas
        center = canvas.target().center().toPoint()
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=center)
        assert dialog.save.isEnabled()
        dialog.undo.click()
        assert not dialog.save.isEnabled()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=center - QPoint(30, 0))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=center + QPoint(30, 0))
        dialog.resize(720, 540)
        dialog.note.setPlainText("Café · K X Z")
        dialog.save.click()

    app.processEvents()
    QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
    w.feedback.click()
    assert not index.exists() and not (Path(temp) / "feedback").exists()
    assert not w.feedback.shortcut().isEmpty()
    w.activateWindow()
    app.processEvents()

    def when_open():
        if isinstance(app.activeModalWidget(), FeedbackDialog):
            timer.stop()
            annotate()

    timer = QTimer()
    timer.timeout.connect(when_open)
    timer.start(10)
    QTest.keySequence(w, w.feedback.shortcut())
    deadline = time.monotonic() + 5
    while not index.exists() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert index.exists(), "Feedback shortcut did not save a report"
    toast = w.findChild(QLabel, "feedbackToast")
    assert toast.isVisible() and toast.text() == "Saved feedback" and not w.message.isVisible()
    (first,) = json.loads(index.read_text())
    assert first["view"] == "Archive" and first["frame"] is None
    assert first["description"] == "Café · K X Z"
    with Image.open(Path(temp) / first["screenshot"]) as image:
        assert image.width == w.grab().width()
        assert image.convert("RGB").getpixel((image.width // 2, image.height // 2)) == (255, 89, 60)

    example = RollDialog(w, Path("20260803_PointLobos_Ektar100_LeicaM6"), {})
    data = example.values()
    assert (data["title"], data["date"], data["film"], data["camera"], data["lens"]) == (
        "Point Lobos",
        "2026-08-03",
        "Kodak Ektar 100",
        "Leica M6",
        "",
    )
    assert not example.process.is_choice_enabled(2)
    example.process.setCurrentIndex(1)
    assert example.fields["film"].findText("Ilford HP5 Plus") >= 0 and example.fields["film"].findText("Kodak Ektar 100") == -1
    example.process.setCurrentIndex(0)
    assert example.values() == data
    example.deleteLater()

    def configure_roll():
        dialog = app.activeModalWidget()
        assert isinstance(dialog, RollDialog)
        assert dialog.values()["film"] == "Kodak Gold 200" and dialog.values()["camera"] == "Leica M6"
        dialog.fields["title"].setText("The Badlands")
        dialog.fields["camera"].setEditText("Leica M6")
        dialog.fields["film"].setEditText("Kodak Gold 200")
        dialog.fields["lens"].setEditText("Custom lens")
        dialog.submit.click()

    QTimer.singleShot(0, configure_roll)
    progress = []
    original_progress = w.proof_progress

    def verify_progress(state):
        original_progress(state)
        progress.append(state.done)
        assert state.total == 3
        if state.done:
            assert not w.cover.pixmap().isNull() and w.meter.value() == state.done

    w.proof_progress = verify_progress
    w.metadata(folder)
    assert w.busy and w.phase.text() == "Checking scans" and not w.message.isVisible()
    wait()
    assert progress == [0, 1, 2, 3]
    assert w.r["lens"] == "Custom lens"
    shot("review")
    QTimer.singleShot(0, annotate)
    w.feedback.click()
    previous, second = json.loads(index.read_text())
    assert previous == first and second["frame"] == 1 and second["view"] == "Review" and second["screenshot"] != first["screenshot"]

    def check_history():
        dialog = app.activeModalWidget()
        assert isinstance(dialog, FeedbackHistory)
        assert dialog.entries.count() == 2 and dialog.reports[0] == second and not dialog.original.isNull()
        dialog.entries.setCurrentRow(1)
        assert dialog.note.toPlainText() == first["description"]
        dialog.accept()

    w.update_report_count()
    assert "(2)" in w.reports_action.text()
    QTimer.singleShot(0, check_history)
    w.reports_action.trigger()
    assert w.row["status"] == "" and len(w.row["history"]) == 1
    assert [v["asset"]["name"] for v in w.rows] == ["1.tif", "2.tif", "10.tif"]
    for key in [Qt.Key.Key_K, Qt.Key.Key_X, Qt.Key.Key_K]:
        QTest.keyClick(w, key)
        wait()
    assert [v["status"] for v in w.rows] == ["keep", "reject", "keep"]
    shot("sheet")
    w.filter_by("Keepers")
    assert w.visible == [0, 2]
    w.filter_by("Rejected")
    assert w.visible == [1]
    w.filter_by("All")
    w.toggle(1, True)
    wait()
    w.turn(1)
    wait()
    w.clear_selection()
    assert len(w.rows[1]["history"]) == 2
    assert pdf(w.r, [0, 1, 2], True).startswith(b"%PDF")
    assert pdf(w.r, [0, 2], False).startswith(b"%PDF")
    w.edit(0, [0, 2])
    wait()
    shot("editor")
    w.page.findChildren(QSlider)[0].setValue(32)
    wait()
    w.baseline()
    w.baseline()
    wait()
    w.turn(1)
    wait()
    img = Image.open(BytesIO(develop(w.row, w.settings, 0)))
    assert img.height > img.width
    assert len(w.row["history"]) == 3
    w.archive()
    wait()
    next(b for b in w.page.findChildren(QPushButton) if b.objectName() == "tile").click()
    wait()
    assert len(w.rows[0]["history"]) == 3
    key = w.r["key"]
    w.archive()
    wait()

    def roll_files():
        return {p: p.read_bytes() for p in (Path(temp) / "rolls").rglob("*") if p.is_file()}

    saved = roll_files()

    def confirm_unload():
        dialog = app.activeModalWidget()
        for b in dialog.buttons():
            if dialog.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole:
                b.click()
                return
        raise AssertionError("Missing Unload action")

    QTimer.singleShot(0, confirm_unload)
    next(b for b in w.page.findChildren(QPushButton) if b.text() == "Unload…").click()
    wait()
    assert not any(b.objectName() == "tile" for b in w.page.findChildren(QPushButton))
    assert json.loads((Path(temp) / "unloaded.json").read_text()) == [key]
    assert saved == roll_files() and original == digest()

    def restore():
        menu = app.activePopupWidget()
        assert menu.actions()[0].data() == key
        menu.setActiveAction(menu.actions()[0])
        QTest.keyClick(menu, Qt.Key.Key_Return)

    QTimer.singleShot(0, restore)
    next(b for b in w.page.findChildren(QPushButton) if b.text().startswith("Restore")).click()
    wait()
    assert saved == roll_files() and original == digest()
    next(b for b in w.page.findChildren(QPushButton) if b.objectName() == "tile").click()
    wait()
    assert w.r["key"] == key and len(w.rows[0]["history"]) == 3
    assert original == digest()
    print(
        "PASS · feedback history, markup, import progress, unload, restore, K/X, batch rotation, PDF, density, proof toggle, JPEG, archive reload, source preservation"
    )
