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
    QTest.mouseClick(choice, Qt.MouseButton.LeftButton, pos=choice.rect().center())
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
    assert completer.popup().sizeHintForRow(0) == field.view().sizeHintForRow(0)
