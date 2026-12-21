import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PyQt6.QtWidgets import QPushButton

from safelight_archive import ProofProgress, set_unloaded

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def scans(tmp_path, safelight, monkeypatch):
    folder = tmp_path / "scans"
    folder.mkdir()
    for number in (10, 1, 2):
        Image.new("RGB", (96, 64), (number * 20, 70, 90)).save(folder / f"{number}.tif")

    def prepare(paths, bw, crop):
        return [
            safelight.SheetFrame(dict(path=str(p), name=p.name, hash=safelight.calculate_file_hash(str(p))), safelight.WorkspaceConfig())
            for p in paths
        ]

    monkeypatch.setattr(safelight, "prepare", prepare)
    return folder


def test_partial_import_and_retry_preserve_frame_numbers(safelight, safelight_window, scans, roll_metadata, monkeypatch):
    unreadable = {"1.tif"}

    def render(frame, *args):
        if frame.name in unreadable:
            raise ValueError("Unreadable scan")
        with Image.open(frame.asset["path"]) as image:
            data = BytesIO()
            image.save(data, "JPEG")
            return data.getvalue()

    monkeypatch.setattr(safelight, "render", render)
    progress = []
    roll = safelight.ingest(scans, roll_metadata, progress.append)
    directory = safelight.ROOT / "rolls" / roll["key"]
    manifest = directory / "roll.json"
    saved = json.loads(manifest.read_bytes())
    frames = saved["frames"]
    assert [row["asset"]["name"] for row in frames] == ["1.tif", "2.tif", "10.tif"]
    assert saved["cursor"] == 0
    assert all(row["status"] == row["note"] == "" and row["history"][0]["settings"] == safelight.BASE for row in frames)
    assert frames[0]["error"] == "Unreadable scan"
    assert not (directory / "0.jpg").exists()
    assert progress == [ProofProgress(0, 3), ProofProgress(1, 3, directory / "1.jpg"), ProofProgress(2, 3)]
    proofs = [directory / "1.jpg", directory / "2.jpg"]
    assert [row["proof_sha256"] for row in frames[1:]] == [sha256(p.read_bytes()).hexdigest() for p in proofs]

    window = safelight_window
    window.open_roll(json.loads(manifest.read_bytes()))
    assert window.i == 1
    window.sheet()
    unreadable.clear()
    monkeypatch.setattr(window, "work", lambda text, task, done: done(task(None)))
    window.retry(0)
    saved["cursor"] = 1
    del frames[0]["error"]
    frames[0]["proof_sha256"] = sha256((directory / "0.jpg").read_bytes()).hexdigest()
    assert json.loads(manifest.read_bytes()) == saved
    assert window.valid_visible() == [0, 1, 2]


def test_all_failed_proofs_publish_no_roll(safelight, scans, roll_metadata, monkeypatch):
    def fail(frame):
        raise ValueError("Unreadable scan")

    monkeypatch.setattr(safelight, "render", fail)
    progress = []
    with pytest.raises(RuntimeError, match="Unreadable scan"):
        safelight.ingest(scans, roll_metadata, progress.append)
    assert progress == [ProofProgress(0, 3)]
    assert not list((safelight.ROOT / "rolls").glob("*/roll.json"))


def test_archive_opens_only_the_loaded_roll_at_its_saved_cursor(safelight, safelight_window, make_roll):
    hidden = make_roll()
    loaded = make_roll(key="b" * 32, cursor=6)
    set_unloaded(safelight.ROOT, hidden.parent.name, True)
    safelight_window.archive()
    (tile,) = safelight_window.page.findChildren(QPushButton, "tile")
    tile.click()
    assert safelight_window.r == json.loads(loaded.read_bytes())
    assert safelight_window.i == 6


@pytest.mark.parametrize("operation", ["write_bytes", "replace"])
def test_failed_save_leaves_previous_manifest_intact(operation, safelight_window, roll_file, monkeypatch):
    before = roll_file.read_bytes()
    safelight_window.open_roll(json.loads(before))
    safelight_window.r["notes"] = "New notes"

    def fail(path, value):
        if operation == "write_bytes":
            with path.open("wb") as stream:
                stream.write(value[:10])
        raise OSError("No space")

    with monkeypatch.context() as patch:
        patch.setattr(Path, operation, fail)
        with pytest.raises(OSError, match="No space"):
            safelight_window.save()
    assert roll_file.read_bytes() == before
    safelight_window.save()
    assert json.loads(roll_file.read_bytes())["notes"] == "New notes"


def test_serialization_failure_leaves_previous_manifest_intact(safelight_window, roll_file):
    before = roll_file.read_bytes()
    safelight_window.open_roll(json.loads(before))
    safelight_window.r["extra"] = object()
    with pytest.raises(TypeError):
        safelight_window.save()
    assert roll_file.read_bytes() == before


def test_missing_proof_uses_a_placeholder_without_changing_review_state(safelight, roll_file):
    (roll_file.parent / "5.jpg").unlink()
    before = roll_file.read_bytes()
    roll = json.loads(before)
    image = safelight.proof(roll, 5, (120, 80))
    assert image.size == (120, 80)
    assert len(image.getcolors()) == 1
    assert roll == json.loads(before)
    assert roll_file.read_bytes() == before
