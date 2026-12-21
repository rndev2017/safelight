import os
import json
import time
import sys
import traceback
from copy import deepcopy
from pathlib import Path
from io import BytesIO
import numpy as np
from PIL import Image
from tempfile import TemporaryDirectory
from unittest.mock import patch
from hashlib import sha256

os.environ["QT_QPA_PLATFORM"] = "offscreen"


def fail(*exc):
    traceback.print_exception(*exc)
    os._exit(1)


sys.excepthook = fail
with TemporaryDirectory() as temp:
    os.environ["SAFELIGHT_HOME"] = temp
    from safelight_desktop import application, Window, RollDialog, develop, pdf, QMessageBox, QSlider, QPushButton
    from PyQt6.QtWidgets import QWidget
    from safelight_view import EmptyArchive, SafelightAlert, SafelightDialog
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
    app.processEvents()
    empty = w.page.findChild(EmptyArchive)
    assert empty is not None
    assert w.archive_header.itemAtPosition(0, 2) is None
    assert empty.single.geometry().right() < empty.subfolders.geometry().left()
    assert abs(empty.single.geometry().center().y() - empty.subfolders.geometry().center().y()) <= 1
    with patch("safelight_desktop.QFileDialog.getExistingDirectory", return_value="") as picker:
        empty.single.click()
        picker.assert_called_once_with(w, "Import Roll")
        picker.reset_mock()
        empty.subfolders.click()
        picker.assert_called_once_with(w, "Import Subfolders as Rolls")
    assert not w.imports and w.discovery is None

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
    from PyQt6.QtWidgets import QLabel, QLineEdit, QPlainTextEdit

    def check_window(dialog):
        assert isinstance(dialog, SafelightDialog)
        assert dialog.windowFlags() & Qt.WindowType.WindowCloseButtonHint
        assert not dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert dialog.windowTitle() and not any(label.text() == dialog.windowTitle() for label in dialog.findChildren(QLabel))

    def inspect_warning():
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert dialog.height() <= dialog.screen().availableGeometry().height()
        assert dialog.scroller.verticalScrollBar().maximum() > 0
        close = dialog.findChild(QPushButton, "done")
        assert close.isVisible() and not dialog.scroller.isAncestorOf(close)
        dialog.windowHandle().close()

    warning = SafelightAlert(w, "Warning")
    warning.paragraph("Check the file. " * 1000)
    QTimer.singleShot(0, inspect_warning)
    assert not warning.run()

    def annotate():
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert isinstance(dialog, FeedbackDialog)
        assert not dialog.save.isEnabled()
        assert dialog.save.mapTo(dialog, QPoint()).y() - dialog.note.geometry().bottom() - 1 >= 22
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
    assert len(example.process._segments()) == 2
    example.process.setCurrentIndex(1)
    assert example.fields["film"].findText("Ilford HP5 Plus") >= 0 and example.fields["film"].findText("Kodak Ektar 100") == -1
    example.process.setCurrentIndex(0)
    assert example.values() == data
    example.deleteLater()

    def configure_roll():
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert isinstance(dialog, RollDialog)
        assert dialog.windowTitle() == "Import Roll" and dialog.width() == 590
        assert not dialog.scroller.isAncestorOf(dialog.submit)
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
    assert w.page.findChild(EmptyArchive) is None
    actions = w.archive_header.itemAtPosition(0, 2).layout()
    assert [actions.itemAt(i).widget().text().strip() for i in range(actions.count())] == ["Import Subfolders…", "Import Roll…"]
    assert w.busy and w.phase.text() == "Checking scans" and not w.message.isVisible()
    wait()
    assert progress == [0, 1, 2, 3]
    assert w.r["lens"] == "Custom lens"
    w.sheet()
    w.page.findChild(QPushButton, "guided").click()
    assert w.mode == "Review" and w.i == 0
    shot("review")

    def search_shortcuts():
        dialog = app.activeModalWidget()
        check_window(dialog)
        query = dialog.findChild(QLineEdit, "query")
        for char in "flip":
            QTest.keyClick(query, char)
        app.processEvents()
        commands = [row for row in dialog.findChildren(QWidget, "command") if row.isVisible()]
        assert len(commands) == 2
        QTest.keyClick(query, Qt.Key.Key_Escape)
        assert dialog.isVisible() and not query.text()
        for char in "xkhv":
            QTest.keyClick(query, char)
        assert not any(row.isVisible() for row in dialog.findChildren(QWidget, "command"))
        QTest.keyClick(query, Qt.Key.Key_Escape)
        QTest.keyClick(query, Qt.Key.Key_Escape)
        assert not dialog.isVisible()

    QTimer.singleShot(30, search_shortcuts)
    QTest.keyClick(w.page, Qt.Key.Key_Question)
    assert w.mode == "Review" and w.i == 0 and len(w.row["history"]) == 1
    for modifiers in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
        QTest.keyClick(w.page, Qt.Key.Key_Right, modifiers)
        assert w.i == 1
        QTest.keyClick(w.page, Qt.Key.Key_Left, modifiers)
        assert w.i == 0
    QTest.keyClick(w.page, Qt.Key.Key_Left, Qt.KeyboardModifier.KeypadModifier)
    assert w.i == 2
    for key, turns, mirror in (
        (Qt.Key.Key_BracketLeft, 3, False),
        (Qt.Key.Key_BracketRight, 0, False),
        (Qt.Key.Key_H, 0, True),
        (Qt.Key.Key_V, 2, False),
        (Qt.Key.Key_V, 0, True),
        (Qt.Key.Key_H, 0, False),
    ):
        QTest.keyClick(w.page, key)
        assert (w.i, w.settings["q"], w.settings["m"]) == (2, turns, mirror)
    assert not any(f["status"] for f in w.rows)
    QTest.keyClick(w.page, Qt.Key.Key_Right, Qt.KeyboardModifier.KeypadModifier)
    assert w.i == 0
    QTimer.singleShot(0, annotate)
    w.feedback.click()
    previous, second = json.loads(index.read_text())
    assert previous == first and second["frame"] == 1 and second["view"] == "Review" and second["screenshot"] != first["screenshot"]

    def check_history():
        dialog = app.activeModalWidget()
        check_window(dialog)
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

    def inspect_menu():
        menu = app.activePopupWidget()
        first, second, keys = menu.actions()
        assert keys.data() and menu.actionGeometry(first).height() == 36
        assert menu.grab().toImage().pixelColor(0, 0).alpha() == 0
        menu.setActiveAction(first)
        QTest.keyClick(menu, Qt.Key.Key_Down)
        assert menu.activeAction() == second
        QTest.keyClick(menu, Qt.Key.Key_End)
        assert menu.activeAction() == keys
        QTest.keyClick(menu, Qt.Key.Key_Tab)
        assert menu.activeAction() == first
        QTest.keyClick(menu, Qt.Key.Key_Escape)

    QTimer.singleShot(0, inspect_menu)
    w.page.findChild(QPushButton, "more").click()
    assert app.activePopupWidget() is None
    assert not w.page.findChild(QPushButton, "resume")
    assert not w.page.findChild(QPushButton, "guided")
    for i, expected in enumerate(("reject", "keep")):
        tile = w.sheet_area.tiles[i]
        assert tile.photo.width() > 150
        assert [b.objectName() for b in tile.actions][-3:] == [expected, "clear", "edit"]
    w.open_frame(1)
    wait()
    actions = w.page.findChild(QWidget, "markActions")
    assert actions.findChild(QPushButton, "note").text() == "Add Note…"
    assert actions.findChild(QPushButton, "clear")
    assert actions.geometry().bottom() < w.picture.geometry().top()
    before = len(w.undo)
    w.decide("reject")
    assert len(w.undo) == before
    w.decide("")
    w.decide("reject")
    assert w.mode == "Loupe" and w.i == 2 and w.recent == 1
    w.sheet()
    w.decide("", 1)
    w.page.findChild(QPushButton, "resume").click()
    assert w.mode == "Review" and w.i == 1
    assert [f["status"] for f in w.rows] == ["keep", "", "keep"]
    w.sheet()
    w.filter_by("Unreviewed")
    assert not w.page.findChild(QPushButton, "marks")
    w.open_frame(1)
    w.decide("reject")
    assert not w.visible and w.mode == "Contact sheet" and w.recent == 1
    assert all(b.text() != "Undo" for b in w.notice.findChildren(QPushButton))
    assert not w.page.findChild(QPushButton, "marks")

    def write_note():
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert dialog.findChild(QPlainTextEdit).placeholderText() == "Why did you reject this frame?"
        for char in "X K Z H V [] blurred":
            QTest.keyClick(dialog.findChild(QPlainTextEdit), char)
        dialog.accept()

    QTimer.singleShot(0, write_note)
    QTest.keyClick(w, Qt.Key.Key_N)
    assert [f["note"] for f in w.rows] == ["", "X K Z H V [] blurred", ""]
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert w.visible == [1] and not w.rows[1]["status"]
    w.decide("reject", 1)
    w.filter_by("All")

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
    assert not w.page.findChild(QPushButton, "undo")
    original_rows = deepcopy(w.rows)
    w.begin_selection()
    w.select_all()
    w.page.findChild(QPushButton, "reset").click()
    assert not w.selected and w.rows == original_rows
    w.toggle(0, True)
    w.toggle(1, True)
    w.page.findChild(QPushButton, "clear_marks").click()
    assert not w.selecting and not w.selected
    assert [f["status"] for f in w.rows] == ["", "", "keep"]
    saved = Path(temp) / "rolls" / w.r["key"] / "roll.json"
    assert json.loads(saved.read_text())["frames"] == json.loads(json.dumps(w.rows))
    assert w.rows[1]["history"] == original_rows[1]["history"]
    assert w.rows[1]["note"] == original_rows[1]["note"]
    w.toggle(0, True)
    assert not w.page.findChild(QPushButton, "clear_marks")
    w.toggle(2, True)
    w.page.findChild(QPushButton, "clear").click()
    assert not any(f["status"] for f in w.rows)
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert [f["status"] for f in w.rows] == ["", "", "keep"]
    w.review()
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert w.rows == original_rows
    w.sheet()
    w.filter_by("Keepers")
    w.select_all()
    w.page.findChild(QPushButton, "clear_marks").click()
    assert not w.visible and w.filter == "Keepers" and not w.selecting
    assert w.rows[1] == original_rows[1]
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert w.rows == original_rows and w.visible == [0, 2]
    w.filter_by("All")
    assert pdf(w.r, [0, 1, 2], True).startswith(b"%PDF")
    assert pdf(w.r, [0, 2], False).startswith(b"%PDF")
    from safelight_print_ui import PrintDialog

    def inspect_print():
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert isinstance(dialog, PrintDialog)
        dialog.marks.click()
        assert dialog.job.marks and dialog.job.count == 3
        dialog.frames.setCurrentIndex(1)
        assert dialog.marks.isHidden() and not dialog.job.marks
        assert dialog.job.indices == [0, 2]
        dialog.sizes.setCurrentIndex(dialog.sizes.findData("letter"))
        dialog.frames.setCurrentIndex(0)
        assert dialog.job.marks and dialog.job.paper.width == 215.9
        dialog.reject()

    QTimer.singleShot(0, inspect_print)
    w.export()
    wait()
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
        check_window(dialog)
        assert dialog.windowTitle() == "Unload this roll?"
        dialog.findChild(QPushButton, "done").click()

    QTimer.singleShot(0, lambda: QTest.keyClick(app.activeModalWidget(), Qt.Key.Key_Return))
    next(b for b in w.page.findChildren(QPushButton) if b.text() == "Unload…").click()
    assert w.page.findChild(QPushButton, "tile") and saved == roll_files()
    QTimer.singleShot(0, confirm_unload)
    next(b for b in w.page.findChildren(QPushButton) if b.text() == "Unload…").click()
    wait()
    assert not any(b.objectName() == "tile" for b in w.page.findChildren(QPushButton))
    assert json.loads((Path(temp) / "unloaded.json").read_text()) == [key]
    assert saved == roll_files() and original == digest()

    def restore():
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert dialog.windowTitle() == "Unloaded Rolls"
        dialog.findChild(QPushButton, "restore").click()

    QTimer.singleShot(0, restore)
    w.page.findChild(QPushButton, "unloaded").click()
    wait()
    assert saved == roll_files() and original == digest()
    next(b for b in w.page.findChildren(QPushButton) if b.objectName() == "tile").click()
    wait()
    assert w.r["key"] == key and len(w.rows[0]["history"]) == 3
    assert w.rows[1]["note"] == "X K Z H V [] blurred"
    assert original == digest()
    from safelight_archive import scan_subfolders

    w.archive()
    w.proof_progress = original_progress
    batch = Path(temp) / "batch"
    for name in ("first", "second", "third"):
        target = batch / name
        target.mkdir(parents=True)
        (target / "1.tif").write_bytes((folder / "1.tif").read_bytes())
    folders = scan_subfolders(batch)
    assert len(folders) == 3
    dialog = RollDialog(w, next(iter(folders)), {}, batch=folders)
    check_window(dialog)
    assert dialog.windowTitle() == "Import Rolls" and dialog.width() == 854
    items = dialog.pending_rolls()
    dialog.deleteLater()
    w.enqueue(items[:2])
    assert w.busy
    buttons = [b for b in w.page.findChildren(QPushButton) if "Import" in b.text()]
    assert len(buttons) == 2 and all(b.isEnabled() for b in buttons)
    w.enqueue(items[2:])
    assert len(w.imports) == 3
    wait()
    assert w.mode == "Archive" and not w.imports
    assert len(list((Path(temp) / "rolls").glob("*/roll.json"))) == 4
    assert original == digest()
    exports = Path(temp) / "exports"
    exports.mkdir()
    (exports / "0.jpg").write_bytes((Path(temp) / "rolls" / key / "0.jpg").read_bytes())
    (exports / "print.pdf").write_bytes(b"sample export")
    export_files = {path: path.read_bytes() for path in exports.iterdir()}
    others = {p: data for p, data in roll_files().items() if p.parent.name != key}
    w.set_visibility(key, True)

    def delete_choice(next_step):
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert dialog.windowTitle() == "Unloaded Rolls"
        dialog.findChild(QPushButton, "delete_roll").click()
        QTimer.singleShot(0, next_step)

    def cancel_delete():
        dialog = app.activeModalWidget()
        check_window(dialog)
        assert dialog.windowTitle() == "Delete Roll" and dialog.width() == 480
        delete = dialog.findChild(QPushButton, "delete_roll")
        assert not delete.isDefault() and not delete.autoDefault()
        delete.setFocus()
        QTimer.singleShot(0, retry_delete)
        QTest.keyClick(delete, Qt.Key.Key_Return)

    def retry_delete():
        assert roll_files() == {**saved, **others}
        delete_choice(lambda: app.activeModalWidget().findChild(QPushButton, "delete_roll").click())

    QTimer.singleShot(0, lambda: delete_choice(cancel_delete))
    w.page.findChild(QPushButton, "unloaded").click()
    wait()
    assert not w.page.findChild(QPushButton, "unloaded")
    assert roll_files() == others and not (Path(temp) / "rolls" / key).exists()
    assert original == digest() and all(p.read_bytes() == data for p, data in export_files.items())
    print(
        "PASS · feedback, queued imports, unload, restore and delete, review marks, notes, print preview, PDFs, JPEG and source preservation"
    )
