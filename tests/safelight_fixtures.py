"""Temporary Safelight libraries for storage, review and editing tests."""

import json
import sys
from functools import partial
from io import BytesIO
from unittest.mock import Mock

import pytest
from PIL import Image
from PyQt6.QtCore import QEvent
from PyQt6.QtGui import QImage

from safelight_app.storage import RollStore


@pytest.fixture
def store(tmp_path):
    return RollStore(tmp_path)


@pytest.fixture
def save_roll(safelight, monkeypatch):
    save = Mock(wraps=safelight.STORE.save)
    monkeypatch.setattr(safelight.STORE, "save", save)
    return save


@pytest.fixture
def safelight(tmp_path, monkeypatch, store):
    # The desktop entry point creates its library and sets the engine path at import.
    monkeypatch.setenv("SAFELIGHT_HOME", str(tmp_path))
    monkeypatch.setenv("NEGPY_USER_DIR", str(tmp_path / "engine"))
    loaded = "safelight_desktop" in sys.modules
    import safelight_desktop

    monkeypatch.setattr(safelight_desktop, "ROOT", tmp_path)
    monkeypatch.setattr(safelight_desktop, "STORE", store)
    yield safelight_desktop
    if not loaded:
        sys.modules.pop("safelight_desktop")


@pytest.fixture
def safelight_window(safelight, qapp, monkeypatch):
    for key, entry in safelight.SAFELIGHT_ACTIONS.items():
        monkeypatch.setitem(safelight.REGISTRY, key, entry)
    window = safelight.Window()
    yield window
    qapp.processEvents()
    window.close()
    window.deleteLater()
    qapp.sendPostedEvents(window, QEvent.Type.DeferredDelete)


@pytest.fixture
def roll_metadata():
    return dict(title="Coast", camera="Leica M6", film="Kodak Gold 200", date="2026-08-03", lens="", notes="", crop=False, bw=False)


def write_roll(root, metadata, *, cursor=5, key="a" * 32):
    """Write a roll from before proof checksums. Frames 06 and 07 share a scan hash."""
    from negpy.kernel.image.logic import calculate_file_hash

    folder = root / "scans"
    folder.mkdir(exist_ok=True)
    directory = root / "rolls" / key
    directory.mkdir(parents=True)
    settings = dict(values=[0] * 5, q=0, m=False, paper="neutral", sharp=25, vignette=0, glow=0)
    original = dict(name="Original proof", time="2026-08-03T09:00:00", settings=settings)
    frames = []
    for i, status in enumerate(("keep", "reject", "", "keep", "reject", "", "", "keep")):
        path = folder / f"{i + 1:02}.tif"
        source = 5 if i == 6 else i
        image = Image.new("RGB", (96, 64), (20 * source, 70, 90))
        if not path.exists():
            image.save(path)
        asset = dict(name=path.name, path=str(path), hash=calculate_file_hash(str(path)))
        frame = dict(asset=asset, config={"density": 0.25}, status=status, note="", history=[original])
        if i == 2:
            frame["error"] = "Could not render proof"
        else:
            image.save(directory / f"{i}.jpg")
        frames.append(frame)
    frames[1]["note"] = "Motion blur"
    frames[1]["history"].append(dict(name="Rotate left", time="2026-08-03T09:30:00", settings=dict(settings, q=3)))
    frames[5]["extra"] = {"tags": ["Café"]}
    roll = dict(metadata, key=key, folder=str(folder), cursor=cursor, frames=frames, extra={"rating": 4})
    path = directory / "roll.json"
    path.write_text(json.dumps(roll), encoding="utf-8")
    return path


@pytest.fixture
def make_roll(tmp_path, roll_metadata):
    return partial(write_roll, tmp_path, roll_metadata)


@pytest.fixture
def roll_file(make_roll):
    return make_roll()


@pytest.fixture
def edit_roll(roll_file, store, request):
    from negpy.features.process.models import ProcessMode

    mode = getattr(request, "param", ProcessMode.C41)
    roll = store.load(roll_file.parent.name)
    roll["bw"] = mode == ProcessMode.BW
    for frame in roll["frames"]:
        frame["config"].update(process_mode=mode, source_color=not roll["bw"])
    roll_file.write_text(json.dumps(roll), encoding="utf-8")
    return store.load(roll["key"])


@pytest.fixture
def editor(safelight_window, safelight, edit_roll, save_roll, monkeypatch):
    """Run editor callbacks synchronously with a print distinct from the cached proof."""
    image = BytesIO()
    Image.new("RGB", (48, 32), "orange").save(image, "PNG")
    monkeypatch.setattr(safelight, "develop", Mock(return_value=image.getvalue()))
    monkeypatch.setattr(safelight_window, "work", lambda text, fn, done: done(fn(lambda _: None)))
    from safelight_app import live_preview
    from safelight_app.darkroom import editor as darkroom
    from safelight_app.previews import PreviewQueue

    class DirectQueue(PreviewQueue):
        def request(self, channel, key, work, ready, failed):
            ready(work())

    monkeypatch.setattr(darkroom, "PreviewQueue", DirectQueue)
    monkeypatch.setattr(live_preview, "PreviewQueue", DirectQueue)
    renderer = Mock()
    renderer.render.return_value = QImage.fromData(image.getvalue())
    monkeypatch.setattr(live_preview, "LiveRenderer", Mock(return_value=renderer))
    safelight_window.open_roll(edit_roll)
    return safelight_window
