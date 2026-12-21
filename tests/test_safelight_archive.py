import json
from pathlib import Path

import pytest

from safelight_archive import set_unloaded, unloaded_keys


def test_unload_and_restore_change_only_the_index(tmp_path):
    scans = tmp_path / "scans"
    scans.mkdir()
    (scans / "01.tif").write_bytes(b"source")
    for key in ("a", "b"):
        roll = tmp_path / "rolls" / key
        roll.mkdir(parents=True)
        (roll / "roll.json").write_text(json.dumps({"key": key, "folder": str(scans), "cursor": 2, "history": ["edit"]}))
        (roll / "0.jpg").write_bytes(b"proof")

    def snapshot():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file() and p != tmp_path / "unloaded.json"}

    before = snapshot()
    assert not unloaded_keys(tmp_path)
    for key in ("a", "a", "b"):
        set_unloaded(tmp_path, key, True)
        assert snapshot() == before
    assert unloaded_keys(tmp_path) == {"a", "b"}
    set_unloaded(tmp_path, "a", False)
    assert unloaded_keys(tmp_path) == {"b"}
    assert snapshot() == before
    set_unloaded(tmp_path, "b", False)
    assert not unloaded_keys(tmp_path)
    assert snapshot() == before


@pytest.mark.parametrize("broken", [b"{", b"null", b"{}", b"[1]"])
def test_unload_keeps_unreadable_index(tmp_path, broken):
    index = tmp_path / "unloaded.json"
    index.write_bytes(broken)
    with pytest.raises(ValueError):
        set_unloaded(tmp_path, "a", True)
    assert index.read_bytes() == broken


def test_failed_restore_keeps_previous_index(tmp_path, monkeypatch):
    set_unloaded(tmp_path, "a", True)

    def fail(self, target):
        raise OSError("No space")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError):
        set_unloaded(tmp_path, "a", False)
    assert unloaded_keys(tmp_path) == {"a"}
    assert list(tmp_path.iterdir()) == [tmp_path / "unloaded.json"]


def test_choose_roll_folders_skips_exports_and_nested_results(tmp_path):
    from safelight_archive import files_at, scan_subfolders

    for relative in (
        "cover.tif",
        "A/2.tif",
        "A/10.tif",
        "A/2_IR.tif",
        "A/.hidden.tif",
        "A/results/out.jpg",
        "B/roll/2.dng",
        "C/note.txt",
        ".hidden/1.tif",
        "Exports/1.jpg",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert scan_subfolders(tmp_path) == {tmp_path / "A": 2, tmp_path / "B" / "roll": 1}
    assert [p.name for p in files_at(tmp_path / "A")] == ["2.tif", "10.tif"]
    assert [p.name for p in files_at(tmp_path)] == ["cover.tif"]
