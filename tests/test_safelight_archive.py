import hashlib
import json
from pathlib import Path

import pytest

from safelight_archive import delete_unloaded, set_unloaded, unloaded_keys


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


@pytest.fixture
def project(tmp_path):
    key = "a" * 32
    directory = tmp_path / "rolls" / key
    directory.mkdir(parents=True)
    scans = tmp_path / "scans"
    scans.mkdir()
    original = scans / "0.jpg"
    original.write_bytes(b"original")
    (scans / "export.jpg").write_bytes(b"export")
    image = b"\xff\xd8\xffproof"
    (directory / "0.jpg").write_bytes(image)
    asset = {"path": str(original)}
    roll = {
        "key": key,
        "folder": str(scans),
        "frames": [{"asset": asset, "proof_sha256": hashlib.sha256(image).hexdigest()}, {"asset": asset, "error": "missing"}],
    }
    (directory / "roll.json").write_text(json.dumps(roll))
    set_unloaded(tmp_path, key, True)
    return directory, roll


def snapshot(root):
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("legacy", [True, False])
def test_delete_only_removes_project_and_successful_proofs(tmp_path, project, legacy):
    directory, roll = project
    if legacy:
        del roll["frames"][0]["proof_sha256"]
        (directory / "roll.json").write_text(json.dumps(roll))
    (directory / "1.jpg").write_bytes(b"export in a failed frame slot")
    (directory / "contact.pdf").write_bytes(b"saved print")
    (directory / "scans").symlink_to(tmp_path / "scans")
    other = tmp_path / "rolls" / ("b" * 32)
    other.mkdir()
    (other / "roll.json").write_text(json.dumps(dict(roll, key=other.name)))
    set_unloaded(tmp_path, other.name, True)
    before = snapshot(tmp_path)
    delete_unloaded(tmp_path, directory.name, roll)
    after = snapshot(tmp_path)
    assert unloaded_keys(tmp_path) == {other.name}
    assert before.keys() - after.keys() == {directory / "0.jpg", directory / "roll.json"}
    assert all(before[p] == value for p, value in after.items() if p.name != "unloaded.json")
    assert (directory / "scans").is_symlink()


@pytest.mark.parametrize(
    "case", ["loaded", "traversal", "stale", "mismatch", "symlink", "directory", "parent", "hardlink", "replacement", "shared"]
)
def test_delete_refuses_unsafe_targets(tmp_path, project, case):
    directory, roll = project
    key = directory.name
    proof = directory / "0.jpg"
    scan = tmp_path / "scans" / "0.jpg"
    if case == "loaded":
        set_unloaded(tmp_path, key, False)
    elif case == "traversal":
        key = roll["key"] = "../scans"
        set_unloaded(tmp_path, key, True)
    elif case == "stale":
        roll["title"] = "changed"
    elif case == "mismatch":
        roll["key"] = "b" * 32
        (directory / "roll.json").write_text(json.dumps(roll))
    elif case == "symlink":
        proof.unlink()
        proof.symlink_to(scan)
    elif case in ("directory", "parent"):
        link = directory if case == "directory" else directory.parent
        link.rename(tmp_path / "elsewhere")
        link.symlink_to(tmp_path / "elsewhere")
    elif case == "hardlink":
        (tmp_path / "export.jpg").hardlink_to(proof)
    elif case == "replacement":
        proof.write_bytes(b"\xff\xd8\xffanother jpeg")
    elif case == "shared":
        other = directory.parent / ("b" * 32)
        other.mkdir()
        (other / "roll.json").write_text(json.dumps({"frames": [{"asset": {"path": str(proof)}}]}))
    before = snapshot(tmp_path)
    with pytest.raises((OSError, ValueError)):
        delete_unloaded(tmp_path, key, roll)
    assert snapshot(tmp_path) == before


def test_delete_rolls_back_when_index_cannot_be_saved(tmp_path, project, monkeypatch):
    directory, roll = project
    before = snapshot(tmp_path)

    def fail(self, target):
        raise OSError("No space")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError):
        delete_unloaded(tmp_path, directory.name, roll)
    assert snapshot(tmp_path) == before
    assert not list(tmp_path.glob(".deleting-*"))
