"""Straight Proof is independent of the review preview and the current edit."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image
import pytest

from negpy.kernel.system.config import APP_CONFIG
from negpy.services.export.contact_sheet_roll import read_frame_facts
from negpy.services.rendering.preview_cache import PreviewBufferCache, PreviewCacheKey
from safelight_app.roll import with_frame_updates
from safelight_engine import prepare

pytest_plugins = ("tests.safelight_fixtures",)


def test_scan_facts_borrow_open_raw_without_reopening_or_closing():
    raw = SimpleNamespace(
        sizes=SimpleNamespace(width=6800, height=4500, flip=6),
        other=SimpleNamespace(shutter_speed=0.25, iso_speed=64.0, aperture=4.0),
    )
    with patch("rawpy.imread") as load:
        facts = read_frame_facts({"path": "test.CR3"}, opened_raw=raw)
        load.assert_not_called()
    assert facts.scan_size == (4500, 6800)
    assert facts.scan_ev == 0.0


def test_roll_cache_keeps_first_decodes_within_budget():
    a = np.zeros((4, 4, 3), dtype=np.float32)
    cache = PreviewBufferCache(replace(APP_CONFIG, preview_cache_max_entries=4, preview_cache_max_bytes=2 * a.nbytes), retain_first=True)
    keys = [PreviewCacheKey(str(i), False, "Adobe RGB", False) for i in range(4)]
    for key in keys:
        cache.put(key, a.copy(), (4, 4), {})
    assert [cache.contains(key) for key in keys] == [True, True, False, False]
    assert cache.usage().bytes_remaining == 0


@pytest.mark.parametrize("bw", [True, False])
def test_roll_preview_keeps_negpy_straight_proof_and_single_decode(safelight, store, roll_metadata, tmp_path, monkeypatch, bw):
    monkeypatch.setattr(APP_CONFIG, "preview_render_size", 256)
    monkeypatch.setattr(APP_CONFIG, "use_gpu", False)
    folder = tmp_path / "scans"
    folder.mkdir()
    for i in range(3):
        pixels = np.linspace(45, 180 + i * 10, 384, dtype=np.uint8)
        Image.fromarray(np.broadcast_to(pixels[None, :, None], (256, 384, 3))).save(folder / f"{i}.tif")
    reference = prepare(sorted(folder.glob("*.tif")), bw, False)
    events = []
    original = safelight.ProofPreviews._load_from_open_raw
    with patch.object(safelight.ProofPreviews, "_load_from_open_raw", autospec=True, side_effect=original) as decode:
        roll = safelight.ingest(folder, dict(roll_metadata, bw=bw), events.append)
    assert decode.call_count == 3
    assert events[-1].previews and events[-1].failed == 0 and events[-1].done == 3
    assert [f["config"] for f in roll["frames"]] == [f.config.to_dict() for f in reference]
    for i, frame in enumerate(roll["frames"]):
        assert "preview_sha256" in frame and "proof_sha256" not in frame
        assert frame["history"][0]["settings"] == safelight.BASE
        assert not store.proof_path(roll["key"], i).exists()
        with Image.open(store.preview_path(roll["key"], i)) as preview:
            assert max(preview.size) <= 256 and preview.info["icc_profile"]
    with pytest.raises(ValueError, match="original proofs"):
        safelight.pdf(roll, [0], False)
    assert safelight.background_retry(roll["frames"][0], None) == safelight.render(reference[0])


def pending(store, path: Path, i=5):
    roll = store.load(path.parent.name)
    row = roll["frames"][i]
    data = store.proof_path(roll["key"], i).read_bytes()
    row["preview_sha256"] = store.write_proof(roll["key"], i, data, preview=True)
    store.proof_path(roll["key"], i).unlink()
    row.pop("proof_sha256", None)
    store.save(roll)
    return roll, data


def finish(w, qapp):
    assert w.retry_worker.wait(10000)
    qapp.processEvents()


def test_background_original_keeps_active_frame_marks_and_history(safelight, safelight_window, store, roll_file, monkeypatch, qapp):
    roll, data = pending(store, roll_file)
    w = safelight_window
    monkeypatch.setattr(safelight, "background_retry", lambda *_: data)
    w.open_roll(roll)
    w.decide("keep")
    state = w.session.state
    photo = w.picture
    frame = w.session.frames[5].copy()
    frame["note"] = "Retain"
    frame["history"] = [*frame["history"], dict(frame["history"][0], name="Second print")]
    w.session.replace_roll(with_frame_updates(w.session.roll, {5: frame}))
    finish(w, qapp)
    assert w.session.state == state and photo is w.picture
    saved = store.load(roll["key"])["frames"][5]
    assert saved["status"] == "keep" and saved["note"] == "Retain"
    assert saved["history"] == frame["history"]
    assert "proof_sha256" in saved and "preview_sha256" not in saved
    assert not store.preview_path(roll["key"], 5).exists()
    assert w.proof_status.caption.text() == "Proofs ready"


def test_failed_original_keeps_preview_and_retries_after_reopening(safelight, safelight_window, store, roll_file, monkeypatch, qapp):
    roll, data = pending(store, roll_file)

    def fail(*_):
        raise OSError("drive offline")

    monkeypatch.setattr(safelight, "background_retry", fail)
    w = safelight_window
    w.open_roll(roll)
    finish(w, qapp)
    assert w.session.frames[5]["proof_failed"] and 5 in w.session.selectable()
    assert store.preview_path(roll["key"], 5).read_bytes() == data
    w.open_saved_roll(roll["key"])
    assert w.retry_worker is None and not w.proof_status.retry.isHidden()
    before = w.picture
    monkeypatch.setattr(safelight, "background_retry", lambda *_: data)
    w.proof_status.retry.click()
    finish(w, qapp)
    assert w.picture is before and w.proof_status.retry.isHidden()
    assert store.proof_path(roll["key"], 5).read_bytes() == data
    assert "proof_failed" not in w.session.frames[5]


def test_background_completion_after_roll_switch(safelight, safelight_window, store, roll_file, make_roll, monkeypatch, qapp):
    roll, data = pending(store, roll_file)
    other = make_roll(key="c" * 32)
    roll["frames"][5]["config"]["locked_floors"] = (1.0, 2.0, 3.0)
    store.save(roll)
    w = safelight_window
    monkeypatch.setattr(safelight, "background_retry", lambda *_: data)
    w.open_roll(roll)
    w.open_saved_roll(other.parent.name)
    before = w.picture
    finish(w, qapp)
    assert w.session.roll["key"] == other.parent.name and before is w.picture
    assert "proof_sha256" in store.load(roll["key"])["frames"][5]


def test_history_waits_for_the_saved_original(editor, safelight, store, roll_file, monkeypatch, qapp):
    from PyQt6.QtWidgets import QPushButton
    from safelight_app.darkroom import editor as darkroom

    roll, data = pending(store, roll_file)
    monkeypatch.setattr(safelight, "background_retry", lambda *_: data)
    monkeypatch.setattr(safelight, "PreviewQueue", darkroom.PreviewQueue)
    editor.open_roll(roll)
    editor.edit(5)
    renderer = editor.editor.live.renderer

    def inspect(dialog):
        choices = dialog.findChildren(QPushButton, "historyChoice")
        assert len(choices) == 2 and not any(c.isEnabled() for c in choices)
        finish(editor, qapp)
        assert all(c.isEnabled() for c in choices)
        renderer.render.assert_not_called()
        dialog.reject()

    monkeypatch.setattr(safelight.SafelightDialog, "exec", inspect)
    editor.history()


def test_close_after_current_proof_resumes_the_rest_on_startup(safelight, safelight_window, store, roll_file, monkeypatch, qapp):
    pending(store, roll_file, 5)
    roll, data = pending(store, roll_file, 6)
    monkeypatch.setattr(safelight, "background_retry", lambda *_: data)
    w = safelight_window
    w.open_roll(roll)
    assert not w.close()
    finish(w, qapp)
    saved = store.load(roll["key"])
    assert "proof_sha256" in saved["frames"][5] and "preview_sha256" in saved["frames"][6]
    assert not w.retries
    reopened = safelight.Window()
    try:
        finish(reopened, qapp)
        assert store.summaries().loaded[0].pending == 0
        assert "proof_sha256" in store.load(roll["key"])["frames"][6]
    finally:
        reopened.close()
        reopened.deleteLater()


def test_failed_manifest_save_allows_retry_without_losing_the_preview(
    safelight, safelight_window, store, roll_file, monkeypatch, qapp, save_roll
):
    roll, data = pending(store, roll_file)
    monkeypatch.setattr(safelight, "background_retry", lambda *_: data)
    w = safelight_window
    w.open_roll(roll)
    save_roll.side_effect = OSError("full disk")
    finish(w, qapp)
    assert not w.proof_status.retry.isHidden()
    assert "preview_sha256" in store.load(roll["key"])["frames"][5]
    assert store.preview_path(roll["key"], 5).read_bytes() == data
    save_roll.side_effect = None
    w.proof_status.retry.click()
    finish(w, qapp)
    assert w.proof_status.retry.isHidden()
    assert "proof_sha256" in store.load(roll["key"])["frames"][5]


@pytest.mark.parametrize("gpu", [False, True])
def test_replacing_the_scan_during_render_does_not_publish_an_original(store, roll_file, monkeypatch, gpu):
    from safelight_engine import original_proof

    roll, _ = pending(store, roll_file)
    row = roll["frames"][5]

    def replace_scan(frame):
        Path(frame.asset["path"]).write_bytes(b"replacement")
        return b"wrong proof"

    def batch(frames, publish):
        publish(0, replace_scan(frames[0]))

    monkeypatch.setattr(APP_CONFIG, "use_gpu", gpu)
    if gpu:
        monkeypatch.setattr("safelight_engine.render_proofs", batch)
    else:
        monkeypatch.setattr("safelight_engine.render", replace_scan)
    with pytest.raises(ValueError, match="source scan has changed"):
        original_proof(row)


def test_finishing_another_roll_updates_the_import_panel_only(safelight, safelight_window, store, roll_file, make_roll, monkeypatch, qapp):
    from safelight_archive import ProofProgress

    w = safelight_window
    roll, data = pending(store, roll_file)
    monkeypatch.setattr(safelight, "background_retry", lambda *_: data)
    w.imports.last_title = roll["title"]
    w.imports.last_key = roll["key"]
    w.imports.record(ProofProgress(8, 8, previews=True))
    w.open_saved_roll(make_roll(key="b" * 32).parent.name)
    assert "Previews ready" in w.import_status.button.text()
    page = w.page
    w._queue_originals(roll)
    finish(w, qapp)
    assert "Import complete" in w.import_status.button.text() and page is w.page


@pytest.mark.parametrize("success", [True, False])
def test_original_uses_gpu_and_retries_missing_proofs_on_cpu(store, roll_file, monkeypatch, success):
    from safelight_engine import original_proof

    roll, _ = pending(store, roll_file)
    row = roll["frames"][5]
    monkeypatch.setattr(APP_CONFIG, "use_gpu", True)

    def batch(frames, publish):
        assert len(frames) == 1
        assert frames[0].asset["path"] == row["asset"]["path"]
        if success:
            publish(0, b"gpu")

    with patch("safelight_engine.render_proofs", side_effect=batch) as worker, patch("safelight_engine.render", return_value=b"cpu") as cpu:
        assert original_proof(row) == (b"gpu" if success else b"cpu")
        worker.assert_called_once()
        assert cpu.call_count == int(not success)
