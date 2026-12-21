from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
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
        batch.crop.setChecked(False)
        batch.rolls.setCurrentRow(1)
        assert not batch.values()["bw"] and batch.values()["film"] == "Kodak Ektar 100"
        assert batch.values()["crop"] and not batch.values()["notes"]
        batch.fields["lens"].setEditText("Custom")
        batch.rolls.setCurrentRow(2)
        batch.remove.click()
        assert batch.rolls.count() == 2
        a, b = batch.pending_rolls()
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
