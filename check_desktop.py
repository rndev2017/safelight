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
    from safelight_app.roll import latest_settings
    from safelight_app.comparisons import cell_index
    from safelight_engine import print_base
    from safelight_desktop import application, Window, RollDialog, develop, pdf, QMessageBox, QPushButton
    from PyQt6.QtWidgets import QToolButton, QWidget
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
    assert not w.imports.pending and w.discovery is None

    def wait():
        t = time.monotonic()
        while w.busy or w.imports.pending or (w.editor and (w.editor.loading or (w.editor.table and not w.editor.table.images))):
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
    assert w.import_worker and not w.busy and w.phase.text() == "Checking scans" and not w.message.isVisible()
    wait()
    assert progress == [0, 1, 2, 3]
    assert w.mode == "Archive"
    w.import_status.button.click()
    w.import_status.open_button.click()
    assert w.session.roll["lens"] == "Custom lens"
    w.sheet()
    w.page.findChild(QPushButton, "guided").click()
    assert w.mode == "Review" and w.session.state.index == 0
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
    assert w.mode == "Review" and w.session.state.index == 0 and len(w.session.current_frame["history"]) == 1
    for modifiers in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
        QTest.keyClick(w.page, Qt.Key.Key_Right, modifiers)
        assert w.session.state.index == 1
        QTest.keyClick(w.page, Qt.Key.Key_Left, modifiers)
        assert w.session.state.index == 0
    QTest.keyClick(w.page, Qt.Key.Key_Left, Qt.KeyboardModifier.KeypadModifier)
    assert w.session.state.index == 2
    for key, turns, mirror in (
        (Qt.Key.Key_BracketLeft, 3, False),
        (Qt.Key.Key_BracketRight, 0, False),
        (Qt.Key.Key_H, 0, True),
        (Qt.Key.Key_V, 2, False),
        (Qt.Key.Key_V, 0, True),
        (Qt.Key.Key_H, 0, False),
    ):
        QTest.keyClick(w.page, key)
        settings = latest_settings(w.session.current_frame)
        assert (w.session.state.index, settings["q"], settings["m"]) == (2, turns, mirror)
    assert not any(f["status"] for f in w.session.frames)
    QTest.keyClick(w.page, Qt.Key.Key_Right, Qt.KeyboardModifier.KeypadModifier)
    assert w.session.state.index == 0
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
    assert w.session.current_frame["status"] == "" and len(w.session.current_frame["history"]) == 1
    assert [v["asset"]["name"] for v in w.session.frames] == ["1.tif", "2.tif", "10.tif"]
    for key in [Qt.Key.Key_K, Qt.Key.Key_X, Qt.Key.Key_K]:
        QTest.keyClick(w, key)
        wait()
    assert [v["status"] for v in w.session.frames] == ["keep", "reject", "keep"]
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
    before = len(w.session.state.undo)
    w.decide("reject")
    assert len(w.session.state.undo) == before
    w.decide("")
    w.decide("reject")
    assert w.mode == "Loupe" and w.session.state.index == 2 and w.session.state.recent == 1
    w.sheet()
    w.decide("", 1)
    w.page.findChild(QPushButton, "resume").click()
    assert w.mode == "Review" and w.session.state.index == 1
    assert [f["status"] for f in w.session.frames] == ["keep", "", "keep"]
    w.sheet()
    w.filter_by("Unreviewed")
    assert not w.page.findChild(QPushButton, "marks")
    w.open_frame(1)
    w.decide("reject")
    assert not w.session.visible() and w.mode == "Contact sheet" and w.session.state.recent == 1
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
    assert [f["note"] for f in w.session.frames] == ["", "X K Z H V [] blurred", ""]
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert w.session.visible() == [1] and not w.session.frames[1]["status"]
    w.decide("reject", 1)
    w.filter_by("All")

    w.filter_by("Keepers")
    assert w.session.visible() == [0, 2]
    w.filter_by("Rejected")
    assert w.session.visible() == [1]
    w.filter_by("All")
    w.begin_selection()
    w.open_frame(1)
    wait()
    w.turn(1)
    wait()
    w.clear_selection()
    assert len(w.session.frames[1]["history"]) == 2
    assert not w.page.findChild(QPushButton, "undo")
    original_rows = deepcopy(w.session.frames)
    w.begin_selection()
    w.select_all()
    w.sheet_controls.findChild(QPushButton, "reset").click()
    assert not w.session.state.selected and w.session.frames == original_rows
    w.open_frame(0)
    w.open_frame(1)
    w.sheet_controls.findChild(QPushButton, "clear_marks").click()
    assert not w.session.state.selecting and not w.session.state.selected
    assert [f["status"] for f in w.session.frames] == ["", "", "keep"]
    saved = Path(temp) / "rolls" / w.session.roll["key"] / "roll.json"
    assert json.loads(saved.read_text())["frames"] == json.loads(json.dumps(w.session.frames))
    assert w.session.frames[1]["history"] == original_rows[1]["history"]
    assert w.session.frames[1]["note"] == original_rows[1]["note"]
    w.begin_selection()
    w.open_frame(0)
    assert not w.sheet_controls.findChild(QPushButton, "clear_marks")
    w.open_frame(2)
    w.sheet_controls.findChild(QPushButton, "clear").click()
    assert not any(f["status"] for f in w.session.frames)
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert [f["status"] for f in w.session.frames] == ["", "", "keep"]
    w.review()
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert w.session.frames == original_rows
    w.sheet()
    w.filter_by("Keepers")
    w.select_all()
    w.sheet_controls.findChild(QPushButton, "clear_marks").click()
    assert not w.session.visible() and w.session.state.filter == "Keepers" and not w.session.state.selecting
    assert w.session.frames[1] == original_rows[1]
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert w.session.frames == original_rows and w.session.visible() == [0, 2]
    w.filter_by("All")
    assert pdf(w.session.roll, [0, 1, 2], True).startswith(b"%PDF")
    assert pdf(w.session.roll, [0, 2], False).startswith(b"%PDF")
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
    review_state = w.session.state
    resume_at = w.session.roll["cursor"]
    w.edit(0, [0, 2])
    wait()
    w.step(1)
    wait()
    assert w.edit_index == 2 and w.session.state == review_state
    w.step(-1)
    wait()
    assert w.edit_index == 0
    shot("editor")
    w.picture.open_group("print")
    w.picture.dials["density"].setValue(32)
    wait()
    w.baseline()
    w.baseline()
    wait()
    w.turn(1)
    wait()
    edited = w.session.frames[w.edit_index]
    img = Image.open(BytesIO(develop(edited, latest_settings(edited), 0)))
    assert img.height > img.width
    assert len(edited["history"]) == 3
    assert latest_settings(edited)["values"][0] == 32
    assert w.session.state == review_state and w.session.roll["cursor"] == resume_at
    w.picture.close_group()
    w.page.findChild(QToolButton, "strip").click()
    wait()
    table = w.editor.table
    assert table and len(table.images) == 25 and table.current.height() > table.current.width()
    table.grade.chosen.emit(2)
    table.repaint()
    QTest.mouseClick(table, Qt.MouseButton.LeftButton, pos=table.cells[13].center().toPoint())
    table.loupe.click()
    table.color_button.click()
    wait()
    table.repaint()
    assert len(table.cells) == 25
    QTest.mouseClick(table, Qt.MouseButton.LeftButton, pos=table.cells[19].center().toPoint())
    pending = w.editor.draft.settings
    assert cell_index(edited, pending, "tone") == 13 and cell_index(edited, pending, "color") == 19
    w.editor.compare.click()
    assert table.review and table.detail
    assert len(w.session.frames[0]["history"]) == 3
    w.editor.apply.click()
    wait()
    assert not w.editor.table
    assert w.session.state == review_state and original == digest()
    w.archive()
    wait()
    next(b for b in w.page.findChildren(QPushButton) if b.objectName() == "tile").click()
    wait()
    reopened = w.session.frames[0]
    assert len(reopened["history"]) == 4
    assert print_base(reopened, latest_settings(reopened)) == print_base(edited, pending)
    with Image.open(BytesIO(develop(reopened, latest_settings(reopened), 0))) as actual:
        with Image.open(BytesIO(develop(edited, pending, 0))) as expected:
            assert np.array_equal(np.asarray(actual), np.asarray(expected))
            assert actual.info["icc_profile"] == expected.info["icc_profile"]
    assert w.session.roll["cursor"] == resume_at and not w.session.state.undo
    key = w.session.roll["key"]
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
    next(b for b in w.page.findChildren(QPushButton) if b.objectName() == "unload").click()
    assert w.page.findChild(QPushButton, "tile") and saved == roll_files()
    QTimer.singleShot(0, confirm_unload)
    next(b for b in w.page.findChildren(QPushButton) if b.objectName() == "unload").click()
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
    assert w.session.roll["key"] == key and len(w.session.frames[0]["history"]) == 4
    assert w.session.frames[1]["note"] == "X K Z H V [] blurred"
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
    assert w.import_worker and not w.busy
    buttons = [b for b in w.page.findChildren(QPushButton) if b.text().strip() in ("Import Subfolders…", "Import Roll…")]
    assert len(buttons) == 2 and all(b.isEnabled() for b in buttons)
    w.enqueue(items[2:])
    assert len(w.imports.pending) == 3
    tile = w.page.findChild(QPushButton, "tile")
    assert tile.isEnabled()
    tile.click()
    w.edit(0, [0, 2])
    current_editor = w.editor
    w.import_status.button.click()
    assert w.import_status.isVisible()
    shot("background-import")
    QTest.keyClick(w.import_status, Qt.Key.Key_Escape)
    assert not w.import_status.isVisible()
    wait()
    assert w.mode == "Darkroom" and w.editor is current_editor and w.edit_index == 0
    assert not w.imports.pending and w.session.roll["key"] == key
    assert w.import_status.open_button.isEnabled()
    w.archive()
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
