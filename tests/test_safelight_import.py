from pathlib import Path

import pytest
from PyQt6.QtCore import QDate, Qt
from PyQt6.QtTest import QTest

from negpy.desktop.view.shortcut_registry import REGISTRY, SAFELIGHT_ACTIONS
from safelight_import import RollDialog


@pytest.fixture
def dialog(qapp, monkeypatch):
    for key, entry in SAFELIGHT_ACTIONS.items():
        monkeypatch.setitem(REGISTRY, key, entry)
    d = RollDialog(None, Path("20260803_PointLobos_Ektar100_LeicaM6"), {})
    d.show()
    qapp.processEvents()
    yield d
    d.close()
    d.deleteLater()


def test_roll_metadata_and_custom_lens(dialog):
    result = dialog.values()
    assert (result["camera"], result["film"], result["lens"]) == ("Leica M6", "Kodak Ektar 100", "")
    assert (result["title"], result["date"]) == ("Point Lobos", "2026-08-03")
    lens = dialog.fields["lens"]
    assert lens.findText("Leica Summicron 50mm f/2.0") >= 0
    lens.completer().setCompletionPrefix("summicron")
    assert lens.completer().completionCount() >= 2
    lens.setEditText("Custom")
    assert dialog.values()["lens"] == "Custom"


def test_date_formats_while_typing_and_round_trips_in_roll_information(dialog):
    field = dialog.fields["date"]
    field.selectAll()
    for digit, display in zip("12142026", ["1", "12", "12/1", "12/14", "12/14/2", "12/14/20", "12/14/202", "12/14/2026"], strict=True):
        QTest.keyClicks(field, digit)
        assert field.text() == display
    assert dialog.values()["date"] == "2026-12-14"
    assert not field.calendar.isVisible()
    info = RollDialog(None, None, dialog.values())
    try:
        date = info.fields["date"]
        assert date.text() == "12/14/2026"
        date.setSelection(3, 2)
        QTest.keyClicks(date, "21")
        assert info.values()["date"] == "2026-12-21"
        date.selectAll()
        date.insert("2024-02-29")
        assert date.text() == "02/29/2024"
        assert info.values()["date"] == "2024-02-29"
        for _ in range(8):
            QTest.keyClick(date, Qt.Key.Key_Backspace)
        assert not info.values()["date"]
        QTest.keyClicks(date, "3/")
        assert date.text() == "03/"
        QTest.keyClicks(date, "5/1998")
        assert date.text() == "03/05/1998"
        assert info.values()["date"] == "1998-03-05"
    finally:
        info.close()
        info.deleteLater()


def test_calendar_browses_years_and_months_and_selects_a_day(dialog, qapp):
    field = dialog.fields["date"]
    field.trigger.trigger()
    qapp.processEvents()
    calendar = field.calendar
    assert calendar.isVisible() and calendar.active.isChecked()
    assert calendar.cursor_date == QDate(2026, 8, 3)
    image = calendar.grab().toImage()
    assert image.pixelColor(image.rect().center()).alpha() == 255
    calendar.heading.click()
    calendar.heading.click()
    calendar.cells[calendar.values.index(QDate(2024, 8, 1))].click()
    calendar.cells[1].click()
    assert dialog.values()["date"] == "2026-08-03"
    calendar.cells[calendar.values.index(QDate(2024, 2, 29))].click()
    assert not calendar.isVisible()
    assert dialog.values()["date"] == "2024-02-29"
    field.trigger.trigger()
    calendar.clear.click()
    assert not field.text() and not dialog.values()["date"]
    field.trigger.trigger()
    calendar.today.click()
    assert dialog.values()["date"] == QDate.currentDate().toString(Qt.DateFormat.ISODate)


def test_calendar_keyboard_cancel_and_select(dialog):
    field = dialog.fields["date"]
    calendar = field.calendar
    field.selectAll()
    QTest.keyClicks(field, "123")
    QTest.keyClick(field, Qt.Key.Key_Down)
    QTest.keyClick(calendar.active, Qt.Key.Key_Escape)
    assert field.text() == "12/3" and not calendar.isVisible()
    field.selectAll()
    QTest.keyClicks(field, "01312024")
    QTest.keyClick(field, Qt.Key.Key_Down)
    QTest.keyClick(calendar.active, Qt.Key.Key_PageDown)
    assert calendar.cursor_date == QDate(2024, 2, 29)
    QTest.keyClick(calendar.active, Qt.Key.Key_Right)
    QTest.keyClick(calendar.active, Qt.Key.Key_Return)
    assert not calendar.isVisible() and dialog.isVisible()
    assert dialog.values()["date"] == "2024-03-01"


def test_calendar_reserves_the_dot_for_today_without_an_outline(dialog, qapp):
    field = dialog.fields["date"]
    calendar = field.calendar
    today = QDate.currentDate()
    field.clear()
    field.trigger.trigger()
    qapp.processEvents()
    assert calendar.dot.isVisible()
    assert calendar.dot.geometry().bottom() == calendar.active.geometry().bottom()
    assert calendar.dot.geometry().center().x() == calendar.active.geometry().center().x()
    calendar.heading.click()
    assert calendar.dot.isHidden()
    calendar.heading.click()
    assert calendar.dot.isHidden()
    calendar.today.click()
    field.trigger.trigger()
    assert calendar.active.isChecked() and calendar.dot.isHidden()
    calendar.heading.click()
    assert calendar.active.isChecked() and calendar.dot.isHidden()
    calendar.heading.click()
    assert calendar.active.isChecked() and calendar.dot.isHidden()
    calendar.clear.click()

    other = today.addDays(1 if today.day() == 1 else -1)
    field.set_date(other.toString(Qt.DateFormat.ISODate))
    QTest.keyClick(field, Qt.Key.Key_Down)
    assert calendar.dot.isVisible()
    QTest.keyClick(calendar.active, Qt.Key.Key_Right if other < today else Qt.Key.Key_Left)
    assert calendar.cursor_date == today and calendar.dot.isHidden()
    QTest.keyClick(calendar.active, Qt.Key.Key_Tab)
    assert calendar.dot.isVisible()
    QTest.keyClick(calendar.active, Qt.Key.Key_Escape)
    assert dialog.values()["date"] == other.toString(Qt.DateFormat.ISODate)


def test_film_choices_filter_and_preserve_separate_values(dialog):
    choice = dialog.process
    stock = dialog.fields["film"]
    assert choice.count() == 2
    QTest.mouseClick(choice, Qt.MouseButton.LeftButton, pos=choice._segments()[1].center().toPoint())
    assert dialog.values()["bw"] and stock.findText("Kodak Ektar 100") < 0
    stock.setCurrentText("Ilford HP5 Plus")
    QTest.keyClick(choice, Qt.Key.Key_Right)
    assert choice.currentIndex() == 1
    QTest.keyClick(choice, Qt.Key.Key_Left)
    assert stock.currentText() == "Kodak Ektar 100"
    QTest.keyClick(choice, Qt.Key.Key_Right)
    assert stock.currentText() == "Ilford HP5 Plus"
    stock.setEditText("Fujifilm Provia 100F")
    assert not dialog.submit.isEnabled()


def test_edge_switch_keyboard_and_pointer(dialog):
    assert dialog.values()["crop"]
    QTest.keyClick(dialog.crop, Qt.Key.Key_Space)
    assert not dialog.values()["crop"]
    QTest.mouseClick(dialog.crop, Qt.MouseButton.LeftButton)
    assert dialog.values()["crop"]


@pytest.mark.parametrize(("name", "query"), [("film", "tm"), ("camera", "Leica"), ("lens", "Summicron")])
def test_typed_suggestions_match_dropdown_spacing(dialog, name, query):
    dialog.process.setCurrentIndex(1)
    field = dialog.fields[name]
    completer = field.completer()
    completer.setCompletionPrefix(query)
    assert completer.completionCount() > 0
    assert completer.popup().sizeHintForRow(0) == field.view().sizeHintForRow(0) == 34


def test_batch_keeps_each_roll_separate_and_removes_only_the_selection(dialog, tmp_path):
    paths = [tmp_path / name for name in ("Carmel_IlfordHP5Plus", "Lobos_Ektar100", "BigSur")]
    for path in paths:
        path.mkdir()
        (path / "scan.tif").write_bytes(b"scan")
    batch = RollDialog(None, paths[0], {}, batch=dict.fromkeys(paths, 1))
    try:
        assert batch.rolls.count() == 3
        batch.process.setCurrentIndex(1)
        batch.fields["title"].setText("First")
        batch.fields["film"].setEditText("Ilford HP5 Plus")
        batch.fields["notes"].setText("Test shot")
        QTest.keyClicks(batch.fields["date"], "12142026")
        batch.crop.setChecked(False)
        batch.rolls.setCurrentRow(1)
        assert not batch.fields["date"].text()
        batch.fields["date"].insert("2024-02-29")
        assert not batch.values()["bw"] and batch.values()["film"] == "Kodak Ektar 100"
        assert batch.values()["crop"] and not batch.values()["notes"]
        batch.fields["lens"].setEditText("Custom")
        batch.rolls.setCurrentRow(2)
        batch.remove.click()
        assert batch.rolls.count() == 2
        a, b = batch.pending_rolls()
        assert (a.metadata["date"], b.metadata["date"]) == ("2026-12-14", "2024-02-29")
        assert a.metadata["title"] == "First" and a.metadata["film"] == "Ilford HP5 Plus"
        assert a.metadata["notes"] == "Test shot" and not a.metadata["crop"] and a.metadata["bw"]
        assert b.metadata["lens"] == "Custom" and not b.metadata["bw"]
        batch.remove.click()
        assert batch.sidebar.isHidden()
        assert batch.pending_rolls() == [b]
        assert all((path / "scan.tif").read_bytes() == b"scan" for path in paths)
    finally:
        batch.close()
        batch.deleteLater()
