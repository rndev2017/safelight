from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton

from safelight_app.controls import RollTitle, roll_switch
from safelight_print_ui import PrintDialog

pytest_plugins = ("tests.safelight_fixtures",)


def test_archive_cover_names_the_roll_and_opens_on_return(safelight_window, edit_roll, qapp):
    w = safelight_window
    w.archive()
    w.show()
    qapp.processEvents()
    cover = w.page.findChild(QPushButton, "tile")
    assert cover.accessibleName() == edit_roll["title"]
    assert edit_roll["title"] in cover.toolTip()
    cover.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(cover, Qt.Key.Key_Return)
    assert w.mode != "Archive"


def test_long_roll_title_expands_without_opening_loupe(safelight_window, edit_roll, qapp):
    w = safelight_window
    name = "Point Lobos, Big Sur and Monterey, California, on Kodak Portra 400, December 2026"
    w.open_roll(dict(edit_roll, title=name))
    w.resize(900, 650)
    w.show()
    for mode in ("Review", "Contact sheet"):
        qapp.processEvents()
        title = w.page.findChild(RollTitle)
        assert title.text() == name and title.is_elided()
        initial = title.parentWidget().height()
        title.setFocus()
        QTest.keyClick(title, Qt.Key.Key_Return)
        qapp.processEvents()
        assert title.expanded and title.parentWidget().height() > initial
        QTest.keyClick(title, Qt.Key.Key_Space)
        assert not title.expanded and w.mode == mode
        QTest.mouseClick(title, Qt.MouseButton.LeftButton)
        assert title.expanded
        w.resize(2400, 750)
        qapp.processEvents()
        assert not title.is_elided() and not title.expanded
        w.resize(900, 650)
        w.sheet()


def test_print_switch_uses_import_geometry_and_space(safelight_window, edit_roll, qapp, monkeypatch):
    monkeypatch.setattr(PrintDialog, "_render", lambda *args: None)
    dialog = PrintDialog(safelight_window, dict(edit_roll, title="Point Lobos " * 15), None)
    dialog.resize(900, 650)
    dialog.show()
    qapp.processEvents()
    title = dialog.findChild(RollTitle)
    title.setFocus()
    QTest.keyClick(title, Qt.Key.Key_Return)
    assert title.expanded
    switch = dialog.marks
    example = roll_switch("Detect edges", True, "")
    assert switch.iconSize() == example.iconSize() and switch.height() == example.height()
    switch.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(switch, Qt.Key.Key_Space)
    assert switch.isChecked() and dialog.job.marks
    QTest.mouseClick(switch, Qt.MouseButton.LeftButton)
    assert not switch.isChecked() and not dialog.job.marks
    dialog.reject()
