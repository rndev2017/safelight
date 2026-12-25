"""The sheet and archive keep unchanged work and refresh external changes."""

from unittest.mock import patch
import json
import pytest

from PyQt6.QtWidgets import QPushButton
from PyQt6.QtTest import QTest
from PyQt6.QtCore import Qt
from PIL import Image


pytest_plugins = ("tests.safelight_fixtures",)


def test_selection_reuses_tiles_and_preserves_focus(safelight_window, store, roll_file, qapp):
    window = safelight_window
    window.open_roll(store.load(roll_file.parent.name))
    window.sheet()
    window.show()
    qapp.processEvents()
    original = window.sheet_area
    tiles = original.tiles.copy()
    window.begin_selection()
    qapp.processEvents()
    tile = window.sheet_area.tiles[5]
    tile.photo.setFocus()
    with patch.object(window, "thumbnail", wraps=window.thumbnail) as thumbnail:
        QTest.mouseClick(tile.photo, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert window.session.state.selected == {5}
        assert window.sheet_area is original
        assert window.sheet_area.tiles == tiles
        assert window.focusWidget() is tile.photo
        window.select_all()
        window.clear_selection()
        qapp.processEvents()
        assert window.sheet_area.tiles == tiles
        thumbnail.assert_not_called()
    window.decide("keep", 5)
    assert window.sheet_area is original
    assert window.sheet_area.tiles[3] is tiles[3]
    assert window.sheet_area.tiles[5].photo.accessibleName().endswith("Kept")
    window.filter_by("Keepers")
    assert set(window.sheet_area.tiles) == {0, 3, 5, 7}


def test_archive_reuses_covers_and_opens_the_latest_manifest(safelight_window, make_roll, store):
    window = safelight_window
    path = make_roll()
    with patch.object(store, "load", wraps=store.load) as load, patch.object(Image, "open", wraps=Image.open) as read:
        window.archive()
        load.reset_mock()
        read.reset_mock()
        window.archive()
        load.assert_not_called()
        read.assert_not_called()
        Image.new("RGB", (90, 60), "orange").save(path.parent / "0.jpg")
        window.archive()
        read.assert_called_once()
    saved = json.loads(path.read_bytes())
    saved["frames"][5]["note"] = "New note"
    path.write_text(json.dumps(saved))
    window.page.findChild(QPushButton, "tile").click()
    assert window.session.frames[5]["note"] == "New note"


def test_summary_tracks_saved_changes_visibility_and_external_replacement(store, roll_file):
    from safelight_app.storage import RollStoreError

    (first,) = store.summaries().loaded
    assert first.total == 8 and first.kept == 3 and first.unreviewed == 2 and first.failed == 1
    assert first.cover == 0 and first.orientation.quarter_turns == 0
    roll = store.load(first.key)
    roll["frames"][0]["history"][-1]["settings"]["q"] = 1
    roll["frames"][0]["status"] = ""
    store.save(roll)
    store.set_unloaded(first.key, True)
    (current,) = store.summaries().unloaded
    assert current.kept == 2 and current.unreviewed == 3 and current.failed == 1
    assert current.orientation.quarter_turns == 1
    assert not hasattr(current, "frames")
    roll_file.write_text(json.dumps(dict(roll, title="Renamed")))
    with pytest.raises(RollStoreError):
        store.delete_summary(current)
    (updated,) = store.summaries().unloaded
    assert updated.title == "Renamed"
    roll_file.write_text("{")
    damaged = store.summaries()
    assert not damaged.unloaded and damaged.failures[0].key == first.key


def test_retry_changes_the_first_available_cover(store, roll_file):
    roll = store.load(roll_file.parent.name)
    roll["frames"][0]["error"] = "Could not render"
    store.save(roll)
    assert store.summaries().loaded[0].cover == 1
    store.save(store.prepare_retry(roll, 0, (roll_file.parent / "1.jpg").read_bytes()))
    assert store.summaries().loaded[0].cover == 0


def test_cache_hit_does_not_bypass_manifest_symlink_check(store, roll_file, tmp_path):
    assert store.summaries().loaded
    moved = tmp_path / "outside.json"
    roll_file.rename(moved)
    roll_file.symlink_to(moved)
    result = store.summaries()
    assert not result.loaded and len(result.failures) == 1
    assert moved.exists()


def test_sheet_keeps_scroll_position_and_only_redraws_rotated_proofs(safelight_window, store, roll_file, qapp):
    window = safelight_window
    roll = store.load(roll_file.parent.name)
    window.open_roll(roll)
    window.resize(900, 650)
    window.sheet()
    window.show()
    window.begin_selection()
    qapp.processEvents()
    bar = window.sheet_area.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    offset = bar.value()
    window.open_frame(6)
    with patch.object(window, "thumbnail", wraps=window.thumbnail) as thumbnail:
        window.turn(1)
        qapp.processEvents()
        thumbnail.assert_called_once_with(6)
    assert window.sheet_area.verticalScrollBar().value() == offset
    assert window.content.count() == 2
    assert window.content.itemAt(0).widget() is window.sheet_controls
    assert window.content.itemAt(1).widget() is window.sheet_area
