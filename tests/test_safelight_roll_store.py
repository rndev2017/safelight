import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest
from PyQt6.QtWidgets import QPushButton

from safelight_app.roll import with_frame_updates
from safelight_app.storage import RollStoreError

pytest_plugins = ("tests.safelight_fixtures",)


def test_storage_runs_without_the_desktop_or_engine(tmp_path, roll_file):
    script = """
from pathlib import Path
import sys
from safelight_app.storage import RollStore
store = RollStore(Path(sys.argv[1]))
roll = store.load(sys.argv[2])
store.save(roll)
assert not {'PyQt6', 'negpy', 'safelight_desktop'} & sys.modules.keys()
"""
    before = json.loads(roll_file.read_bytes())
    subprocess.run([sys.executable, "-c", script, str(tmp_path), roll_file.parent.name], check=True)
    assert json.loads(roll_file.read_bytes()) == before


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("key", "different"),
        ("cursor", -1),
        ("cursor", 8),
        ("cursor", True),
        ("frames", []),
        ("frames", [None]),
        ("frames.0.asset", {}),
        ("frames.1.history", []),
        ("frames.1.history.0.settings.q", "0"),
        ("frames.2.note", None),
        ("frames.3.status", "unknown"),
    ],
)
def test_invalid_manifest_is_reported_without_rewriting_it(store, roll_file, field, value):
    data = json.loads(roll_file.read_bytes())
    parent = data
    *parts, key = field.split(".")
    for part in parts:
        parent = parent[int(part) if part.isdigit() else part]
    parent[key] = value
    broken = json.dumps(data).encode()
    roll_file.write_bytes(broken)
    with pytest.raises(RollStoreError) as error:
        store.load(roll_file.parent.name)
    assert error.value.operation == "load"
    assert error.value.key == roll_file.parent.name
    assert isinstance(error.value.__cause__, ValueError)
    assert roll_file.read_bytes() == broken


def test_grouped_update_preserves_previous_snapshot_and_extra_fields(store, roll_file):
    original = store.load(roll_file.parent.name)
    changes = {i: original["frames"][i].copy() for i in (1, 5)}
    for row in changes.values():
        row["status"] = "keep"
    candidate = with_frame_updates(original, changes, cursor=6)
    assert candidate["frames"][1]["history"] is not original["frames"][1]["history"]
    assert original == json.loads(roll_file.read_bytes())
    expected = json.loads(roll_file.read_bytes())
    expected["cursor"] = 6
    for i in changes:
        expected["frames"][i]["status"] = "keep"
    store.save(candidate)
    assert store.load(original["key"]) == expected


def test_archive_separates_hidden_and_broken_rolls_and_orders_by_manifest_time(store, make_roll):
    first, hidden, last, broken = [make_roll(key=c * 32) for c in "abcd"]
    os.utime(first, (20, 20))
    os.utime(last, (10, 10))
    broken.write_bytes(b"{")
    store.set_unloaded(hidden.parent.name, True)
    store.create()
    archive = store.list_rolls()
    assert [r["key"] for r in archive.loaded] == [first.parent.name, last.parent.name]
    assert [r["key"] for r in archive.unloaded] == [hidden.parent.name]
    assert [e.key for e in archive.failures] == [broken.parent.name]
    assert broken.read_bytes() == b"{"


@pytest.mark.parametrize("operation", ["stat", "read_bytes"])
def test_disappearing_manifest_does_not_hide_other_rolls(store, make_roll, monkeypatch, operation):
    good = make_roll()
    missing = make_roll(key="b" * 32)
    original = getattr(Path, operation)

    def disappear(path, *args, **kwargs):
        if path == missing:
            raise FileNotFoundError(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, operation, disappear)
    archive = store.list_rolls()
    assert [r["key"] for r in archive.loaded] == [good.parent.name]
    assert [e.key for e in archive.failures] == [missing.parent.name]


def test_invalid_index_blocks_visibility_changes_and_deletion(store, roll_file):
    index = store.root / "unloaded.json"
    index.write_bytes(b"{")
    archive = store.list_rolls()
    assert archive.index_error and not archive.unloaded
    (roll,) = archive.loaded
    with pytest.raises(RollStoreError):
        store.set_unloaded(roll["key"], True)
    with pytest.raises(RollStoreError):
        store.delete_unloaded(roll)
    assert roll_file.exists() and index.read_bytes() == b"{"


def test_bad_index_disables_unload_and_keeps_the_roll_openable(safelight_window, safelight, roll_file):
    (safelight.ROOT / "unloaded.json").write_bytes(b"{")
    with patch.object(safelight.QMessageBox, "warning") as warning:
        safelight_window.archive()
    assert "unloaded.json" in warning.call_args.args[2]
    buttons = safelight_window.page.findChildren(QPushButton)
    unload = next(b for b in buttons if b.objectName() == "unload")
    assert not unload.isEnabled()
    assert not any(b.objectName() == "unloaded" for b in buttons)
    next(b for b in buttons if b.objectName() == "tile").click()
    assert safelight_window.session.roll["key"] == roll_file.parent.name


def test_unloaded_dialog_can_restore_a_good_roll_beside_a_broken_one(safelight_window, safelight, make_roll):
    good, broken = make_roll(), make_roll(key="b" * 32)
    broken.write_bytes(b"null")
    for path in (broken, good):
        safelight.STORE.set_unloaded(path.parent.name, True)
    with patch.object(safelight.QMessageBox, "warning"), patch.object(safelight.review_ui, "unloaded_rolls", return_value=(0, False)):
        safelight_window.archive()
        safelight_window.page.findChild(QPushButton, "unloaded").click()
    archive = safelight.STORE.list_rolls()
    assert [r["key"] for r in archive.loaded] == [good.parent.name]
    assert json.loads((safelight.ROOT / "unloaded.json").read_bytes()) == [broken.parent.name]
    assert broken.read_bytes() == b"null"


def test_invalid_save_and_partial_write_leave_only_the_original_files(store, roll_file):
    original = roll_file.read_bytes()
    before = set(roll_file.parent.iterdir())
    roll = store.load(roll_file.parent.name)
    roll["cursor"] = -1
    with pytest.raises(RollStoreError):
        store.save(roll)
    roll["cursor"] = 6

    def partial_write(path, data):
        with path.open("wb") as stream:
            stream.write(data[:10])
        raise OSError("Disk full")

    with patch.object(Path, "write_bytes", partial_write), pytest.raises(RollStoreError, match="Disk full"):
        store.save(roll)
    assert roll_file.read_bytes() == original
    assert set(roll_file.parent.iterdir()) == before


@pytest.mark.parametrize("target", ["roll.json", "5.jpg"])
def test_failed_replacement_cleans_up_the_temporary_file(store, roll_file, target):
    roll = store.load(roll_file.parent.name)
    before = {p: p.read_bytes() for p in roll_file.parent.iterdir()}
    with patch.object(Path, "replace", side_effect=OSError("No space")), pytest.raises(RollStoreError, match="No space"):
        if target == "roll.json":
            roll["cursor"] = 6
            store.save(roll)
        else:
            store.write_proof(roll["key"], 5, b"replacement")
    assert {p: p.read_bytes() for p in roll_file.parent.iterdir()} == before


def test_archive_warning_leaves_a_readable_roll_available(safelight_window, safelight, make_roll):
    good = make_roll()
    broken = make_roll(key="b" * 32)
    broken.write_bytes(b"{")
    with patch.object(safelight.QMessageBox, "warning") as warning:
        safelight_window.archive()
    warning.assert_called_once()
    (tile,) = safelight_window.page.findChildren(QPushButton, "tile")
    tile.click()
    assert safelight_window.session.roll["key"] == good.parent.name
    assert broken.read_bytes() == b"{"


def test_retry_keeps_the_error_until_both_files_are_saved(safelight_window, safelight, roll_file, monkeypatch):
    window = safelight_window
    before = roll_file.read_bytes()
    window.open_roll(json.loads(before))
    window.sheet()
    data = (roll_file.parent / "0.jpg").read_bytes()
    monkeypatch.setattr(safelight, "develop", lambda *args: data)
    replace = Path.replace

    def fail_manifest(path, target):
        if target == roll_file:
            raise OSError("No space")
        return replace(path, target)

    with patch.object(Path, "replace", fail_manifest), patch.object(safelight.QMessageBox, "warning") as warning:
        window.retry(2)
        assert window.retry_worker.wait(10000)
        safelight.QApplication.processEvents()
    warning.assert_not_called()
    assert "03.tif" in window.sheet_area.tiles[2].data.retry_error
    assert (roll_file.parent / "2.jpg").read_bytes() == data
    assert window.session.roll == json.loads(before) and roll_file.read_bytes() == before
    assert 2 not in window.session.selectable()
    window.retry(2)
    assert window.retry_worker.wait(10000)
    safelight.QApplication.processEvents()
    assert window.session.roll == json.loads(roll_file.read_bytes())
    assert "error" not in window.session.frames[2] and 2 in window.session.selectable()
