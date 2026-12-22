"""A cropped Straight Proof belongs to one frame and all versions with that crop."""

from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from safelight_app.comparisons import PickBetter, grid
from safelight_app.crop import crop_settings
from safelight_app.edits import EditDraft, prepare_edits
from safelight_app.files import file_revision
from safelight_app.roll import latest_settings
from safelight_app.storage import RollStoreError
from safelight_engine import adjust

pytest_plugins = ("tests.safelight_fixtures",)


def _commit(store, roll, settings):
    change = EditDraft.start(roll, 0).propose(settings)
    candidate = prepare_edits(roll, "Crop frame", [change])
    store.save(candidate)
    return store.load(roll["key"])


def _cropped(roll, digest):
    frame = roll["frames"][0]
    settings = crop_settings(frame, latest_settings(frame), (0.1, 0.2, 0.88, 0.9))
    return dict(settings, crop_proof_sha256=digest)


def test_publish_once_and_restore_any_proof(store, edit_roll):
    key = edit_roll["key"]
    original = latest_settings(edit_roll["frames"][0])
    path = store.proof_path(key, 0)
    before = file_revision(path)
    data = store.proof_path(key, 1).read_bytes()
    with store.stage_crop_proof(key, 0, data) as digest:
        assert digest == sha256(data).hexdigest()
        cropped = _cropped(edit_roll, digest)
        saved = _commit(store, edit_roll, cropped)
    crop = store.frame_proof_path(key, 0, cropped)
    assert crop != path and crop.read_bytes() == data
    assert store.frame_proof_path(key, 1, cropped) != crop
    revision = file_revision(crop)
    assert store.write_crop_proof(key, 0, data) == digest
    assert file_revision(crop) == revision

    frame = saved["frames"][0]
    turned = dict(cropped, q=1, m=True)
    adjusted = adjust(frame, turned, density=15)
    assert adjusted["crop_proof_sha256"] == digest
    assert all(store.frame_proof_path(key, 0, choice) == crop for tool in ("tone", "color") for choice in grid(frame, adjusted, tool))
    assert all(store.frame_proof_path(key, 0, choice) == crop for choice in PickBetter(frame, adjusted).choices())
    rotated = _commit(store, saved, adjusted)
    (summary,) = store.summaries().loaded
    assert store.frame_proof_path(key, 0, summary.cover_settings) == crop
    assert summary.orientation.quarter_turns == 1 and summary.orientation.mirror
    restored = _commit(store, rotated, original)
    assert store.frame_proof_path(key, 0, store.summaries().loaded[0].cover_settings) == path
    again = _commit(store, restored, cropped)
    assert store.frame_proof_path(key, 0, latest_settings(again["frames"][0])) == crop
    assert file_revision(crop) == revision and file_revision(path) == before
    assert again["frames"][1:] == edit_roll["frames"][1:]


@pytest.mark.parametrize("existing", [True, False])
def test_failed_save_only_removes_the_new_proof(store, edit_roll, existing):
    key = edit_roll["key"]
    data = store.proof_path(key, 1).read_bytes()
    if existing:
        store.write_crop_proof(key, 0, data)
    folder = store.proof_path(key, 0).parent
    before = {p: file_revision(p) for p in folder.iterdir()}
    with pytest.raises(RollStoreError, match="No space"), store.stage_crop_proof(key, 0, data) as digest:
        with patch.object(Path, "replace", side_effect=OSError("No space")):
            _commit(store, edit_roll, _cropped(edit_roll, digest))
    assert {p: file_revision(p) for p in folder.iterdir()} == before
    assert store.load(key) == edit_roll


def test_cancel_stale_or_failed_publication_keeps_unrelated_files(store, edit_roll):
    key = edit_roll["key"]
    data = store.proof_path(key, 1).read_bytes()
    folder = store.proof_path(key, 0).parent
    before = set(folder.iterdir())
    with patch.object(Path, "hardlink_to", side_effect=OSError("No space")), pytest.raises(RollStoreError):
        store.write_crop_proof(key, 0, data)
    assert set(folder.iterdir()) == before
    with store.stage_crop_proof(key, 0, data) as digest:
        path = store.frame_proof_path(key, 0, _cropped(edit_roll, digest))
        assert path.read_bytes() == data
    assert set(folder.iterdir()) == before
    with store.stage_crop_proof(key, 0, data):
        path.write_bytes(b"unrelated replacement")
    assert path.read_bytes() == b"unrelated replacement"


@pytest.mark.parametrize("invalid", ["../0.jpg", "0" * 63, "1" * 65, "F" * 64, "g" * 64, "c" * 64 + "\n", None, 3, []])
def test_only_lowercase_sha256_can_identify_a_proof(store, edit_roll, invalid):
    settings = _cropped(edit_roll, invalid)
    with pytest.raises(ValueError):
        store.frame_proof_path(edit_roll["key"], 0, settings)
    with pytest.raises(RollStoreError):
        _commit(store, edit_roll, settings)
    assert store.load(edit_roll["key"]) == edit_roll


def test_crop_requires_a_native_snapshot_and_never_falls_back_to_original(store, edit_roll):
    key = edit_roll["key"]
    original = latest_settings(edit_roll["frames"][0])
    with pytest.raises(RollStoreError):
        _commit(store, edit_roll, dict(original, crop_proof_sha256="a" * 64))
    reference = _cropped(edit_roll, "a" * 64)
    assert not store.frame_proof_path(key, 0, reference).exists()
    assert store.frame_proof_path(key, 0, original).exists()
    for invalid in (-1, True):
        with pytest.raises(ValueError):
            store.frame_proof_path(key, invalid, reference)


def test_delete_uses_all_versions_once_and_preserves_unknown_files(store, edit_roll):
    key = edit_roll["key"]
    data = store.proof_path(key, 1).read_bytes()
    cropped = _cropped(edit_roll, store.write_crop_proof(key, 0, data))
    path = store.frame_proof_path(key, 0, cropped)
    saved = _commit(store, edit_roll, cropped)
    saved = _commit(store, saved, dict(cropped, q=2))
    saved = _commit(store, saved, latest_settings(edit_roll["frames"][0]))
    unknown = path.with_name("0.crop-" + "b" * 64 + ".jpg")
    unknown.write_bytes(data)
    store.set_unloaded(key, True)
    store.delete_unloaded(saved)
    assert not path.exists() and not store.proof_path(key, 0).exists()
    assert list(unknown.parent.iterdir()) == [unknown] and unknown.read_bytes() == data


@pytest.mark.parametrize("conflict", ["symlink", "hardlink", "modified", "shared"])
def test_crop_conflict_protects_the_whole_project(store, edit_roll, make_roll, conflict):
    key = edit_roll["key"]
    data = store.proof_path(key, 1).read_bytes()
    cropped = _cropped(edit_roll, store.write_crop_proof(key, 0, data))
    saved = _commit(store, edit_roll, cropped)
    path = store.frame_proof_path(key, 0, cropped)
    if conflict == "symlink":
        path.unlink()
        path.symlink_to(store.proof_path(key, 1))
    elif conflict == "hardlink":
        (store.root / "outside.jpg").hardlink_to(path)
    elif conflict == "modified":
        path.write_bytes(data[:-1] + b"x")
    else:
        other = store.load(make_roll(key="b" * 32).parent.name)
        other["frames"][1]["asset"]["path"] = str(path)
        store.save(other)
    store.set_unloaded(key, True)
    before = {p: file_revision(p) for p in path.parent.iterdir()}
    if conflict != "shared":
        with pytest.raises(RollStoreError):
            store.write_crop_proof(key, 0, data)
    with pytest.raises(RollStoreError):
        store.delete_unloaded(saved)
    assert {p: file_revision(p) for p in path.parent.iterdir()} == before
    assert store.load(key) == saved
