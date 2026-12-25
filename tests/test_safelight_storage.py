import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PyQt6.QtWidgets import QPushButton

import safelight_engine
from negpy.domain.models import WorkspaceConfig
from negpy.kernel.image.logic import calculate_file_hash
from negpy.services.export.contact_sheet_roll import SheetFrame
from safelight_archive import ProofProgress, set_unloaded

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def scans(tmp_path, safelight, monkeypatch):
    folder = tmp_path / "scans"
    folder.mkdir()
    for number in (10, 1, 2):
        Image.new("RGB", (96, 64), (number * 20, 70, 90)).save(folder / f"{number}.tif")

    def prepare(paths, bw, crop):
        return [SheetFrame(dict(path=str(p), name=p.name, hash=calculate_file_hash(str(p))), WorkspaceConfig()) for p in paths]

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

    monkeypatch.setattr(safelight_engine, "_render", render)
    monkeypatch.setattr(safelight, "render_proofs", lambda frames, publish: None)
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
    assert progress == [
        ProofProgress(0, 3),
        ProofProgress(1, 3, failed=1),
        ProofProgress(2, 3, directory / "1.jpg", failed=1),
        ProofProgress(3, 3, failed=1),
    ]
    proofs = [directory / "1.jpg", directory / "2.jpg"]
    assert [row["proof_sha256"] for row in frames[1:]] == [sha256(p.read_bytes()).hexdigest() for p in proofs]

    window = safelight_window
    window.open_roll(json.loads(manifest.read_bytes()))
    assert window.session.state.index == 1
    window.sheet()
    unreadable.clear()
    window.retry(0)
    assert window.retry_worker.wait(10000)
    safelight.QApplication.processEvents()
    saved["cursor"] = 1
    del frames[0]["error"]
    frames[0]["proof_sha256"] = sha256((directory / "0.jpg").read_bytes()).hexdigest()
    assert json.loads(manifest.read_bytes()) == saved
    assert window.session.selectable() == [0, 1, 2]


def test_all_failed_proofs_publish_no_roll(safelight, scans, roll_metadata, monkeypatch):
    def fail(frame):
        raise ValueError("Unreadable scan")

    monkeypatch.setattr(safelight, "render", fail)
    monkeypatch.setattr(safelight, "render_proofs", lambda frames, publish: None)
    progress = []
    with pytest.raises(RuntimeError, match="Unreadable scan"):
        safelight.ingest(scans, roll_metadata, progress.append)
    assert progress == [ProofProgress(n, 3, failed=n) for n in range(4)]
    assert not list((safelight.ROOT / "rolls").glob("*/roll.json"))


def test_archive_opens_only_the_loaded_roll_at_its_saved_cursor(safelight, safelight_window, make_roll):
    hidden = make_roll()
    loaded = make_roll(key="b" * 32, cursor=6)
    set_unloaded(safelight.ROOT, hidden.parent.name, True)
    safelight_window.archive()
    (tile,) = safelight_window.page.findChildren(QPushButton, "tile")
    tile.click()
    assert safelight_window.session.roll == json.loads(loaded.read_bytes())
    assert safelight_window.session.state.index == 6


@pytest.mark.parametrize("operation", ["write_bytes", "replace"])
def test_failed_save_leaves_previous_manifest_intact(operation, store, roll_file, monkeypatch):
    before = roll_file.read_bytes()
    candidate = json.loads(before)
    candidate["notes"] = "New notes"

    def fail(path, value):
        if operation == "write_bytes":
            with path.open("wb") as stream:
                stream.write(value[:10])
        raise OSError("No space")

    with monkeypatch.context() as patch:
        patch.setattr(Path, operation, fail)
        with pytest.raises(OSError, match="No space"):
            store.save(candidate)
    assert roll_file.read_bytes() == before
    store.save(candidate)
    assert json.loads(roll_file.read_bytes())["notes"] == "New notes"


def test_serialization_failure_leaves_previous_manifest_intact(store, roll_file):
    before = roll_file.read_bytes()
    candidate = json.loads(before)
    candidate["extra"] = object()
    with pytest.raises(TypeError):
        store.save(candidate)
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


def test_failed_roll_does_not_block_the_next_import(safelight, safelight_window, store, scans, tmp_path, roll_metadata, monkeypatch, qapp):
    from safelight_archive import PendingRoll

    bad = tmp_path / "Damaged"
    bad.mkdir()
    (bad / "damaged.tif").write_bytes(b"bad scan")
    attempts = []
    notices = []

    def render(frame):
        attempts.append(frame.name)
        with Image.open(frame.asset["path"]) as image:
            data = BytesIO()
            image.save(data, "JPEG")
            return data.getvalue()

    monkeypatch.setattr(safelight, "render", render)
    monkeypatch.setattr(safelight, "render_proofs", lambda frames, publish: None)
    monkeypatch.setattr(safelight, "show_toast", lambda window, message: notices.append(message))
    window = safelight_window
    window.enqueue(
        [
            PendingRoll(bad, 1, dict(roll_metadata, title="Damaged")),
            PendingRoll(scans, 3, dict(roll_metadata, title="Coast")),
        ]
    )
    for _ in range(2):
        assert window.import_worker.wait(10000)
        qapp.processEvents()
    assert attempts == ["damaged.tif", "1.tif", "2.tif", "10.tif"]
    assert not window.busy and not window.imports.pending and window.mode == "Archive"
    assert len(notices) == 1 and "Damaged" in notices[0]
    (roll,) = store.list_rolls().loaded
    assert roll["title"] == "Coast"
    assert [frame["asset"]["name"] for frame in roll["frames"]] == attempts[1:]
    assert all(store.proof_path(roll["key"], i).is_file() for i in range(3))


def test_batch_proofs_keep_order_and_retry_only_missing_frames(safelight, scans, roll_metadata, monkeypatch):
    def batch(frames, publish):
        publish(2, b"last")
        publish(0, b"first")

    retries = []

    def render(frame):
        retries.append(frame.name)
        return b"retry"

    monkeypatch.setattr(safelight, "render_proofs", batch)
    monkeypatch.setattr(safelight, "render", render)
    progress = []
    roll = safelight.ingest(scans, roll_metadata, progress.append)
    directory = safelight.ROOT / "rolls" / roll["key"]
    assert retries == ["2.tif"]
    assert [(directory / f"{i}.jpg").read_bytes() for i in range(3)] == [b"first", b"retry", b"last"]
    assert progress == [ProofProgress(0, 3), ProofProgress(1, 3, directory / "2.jpg"), ProofProgress(2, 3), ProofProgress(3, 3)]


def test_import_worker_is_scoped_to_the_batch(safelight, scans, roll_metadata, monkeypatch):
    from negpy.kernel.system.config import APP_CONFIG
    from negpy.services.rendering.image_processor import ImageProcessor

    previous = APP_CONFIG.low_vram_export_tiling
    workers = []

    def render(self, *args, **kwargs):
        workers.append(self)
        assert kwargs["prefer_gpu"]
        return None, "GPU unavailable"

    monkeypatch.setattr(ImageProcessor, "render_export", render)
    monkeypatch.setattr(safelight, "render", lambda frame: b"cpu")
    roll = safelight.ingest(scans, roll_metadata, lambda _: None)
    assert len(workers) == 3 and len(set(workers)) == 1
    assert workers[0].memory_bounded_export
    assert APP_CONFIG.low_vram_export_tiling == previous
    assert all(f["proof_sha256"] == sha256(b"cpu").hexdigest() for f in roll["frames"])
