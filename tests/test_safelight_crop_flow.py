"""Crop drafts, the Straight Proof and the saved print share one frame."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import Mock, patch

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from safelight_app import crop, live_preview
from safelight_app.darkroom import crop_flow
from safelight_app.previews import PreviewQueue
from safelight_app.roll import latest_settings
from safelight_engine import adjust, controls, print_base

pytest_plugins = ("tests.safelight_fixtures",)
BOX = (0.04, 0.08, 0.92, 0.95)


@pytest.fixture
def screen(editor, qapp, monkeypatch):
    monkeypatch.setattr(crop_flow, "PreviewQueue", live_preview.PreviewQueue)
    monkeypatch.setattr(crop, "detect_from_live", lambda *_: BOX)
    editor.edit(0, [0, 1])
    editor.show()
    editor.activateWindow()
    qapp.processEvents()
    return editor.editor


def test_crop_turn_and_tilt_rebuild_only_this_proof_in_one_version(screen, editor, store, save_roll):
    editor.change("Print", adjust(screen.row, screen.saved, density=-18))
    before = deepcopy(editor.session.roll)
    key = before["key"]
    path = store.proof_path(key, 0)
    original = path.read_bytes()
    save_roll.reset_mock()
    screen.desk.crop.click()
    view = screen.crop_flow.view
    assert not screen.apply.isEnabled()
    view.auto.click()
    assert view.box == BOX
    view.rotate.click()
    screen.handle("right")
    view.rotate_step(2.75)
    box = view.box
    screen.compare.click()
    assert view.preview and screen.apply.isEnabled()
    save_roll.assert_not_called()
    screen.apply.click()
    save_roll.assert_called_once()
    assert screen.crop_flow is None and screen.desk.isEnabled()
    after = store.load(key)
    assert after["frames"][1:] == before["frames"][1:]
    row = after["frames"][0]
    assert row["history"][:-1] == before["frames"][0]["history"]
    saved = latest_settings(row)
    assert saved["q"] == 1 and not saved["m"]
    assert controls(row, saved).density == -18
    assert print_base(row, saved).geometry.fine_rotation == pytest.approx(-2.75)
    assert crop.frame_box(row, saved) == pytest.approx(box)
    assert screen.baseline_settings == crop.proof_settings(row, saved)
    assert print_base(row, screen.baseline_settings).exposure != print_base(row, saved).exposure
    assert store.frame_proof_path(key, 0, saved).read_bytes().startswith(b"\xff\xd8")
    assert path.read_bytes() == original
    screen.toggle_proof()
    assert screen.desk.original.toImage() == screen.proof.toImage()
    editor.sheet()
    editor.edit(0)
    editor.editor.desk.crop.click()
    assert editor.editor.crop_flow.view.box == pytest.approx(box)
    assert not editor.editor.apply.isEnabled()


def test_return_on_cancel_discards_the_crop(screen, save_roll):
    screen.desk.crop.click()
    screen.crop_flow.view.auto.click()
    assert screen.apply.isEnabled()
    screen.cancel.setFocus(Qt.FocusReason.TabFocusReason)
    assert screen.cancel.hasFocus()
    QTest.keyClick(screen.cancel, Qt.Key.Key_Return)
    assert screen.crop_flow is None
    save_roll.assert_not_called()


def test_apply_accepts_the_angle_field_without_enter(screen, save_roll):
    screen.handle("crop")
    view = screen.crop_flow.view
    view.rotate.click()
    entry = view.rotation.entry
    entry.setFocus()
    QTest.keyClicks(entry, "1.37")
    assert view.has_pending_angle() and screen.apply.isEnabled()
    screen.apply.click()
    assert screen.crop_flow is None
    assert print_base(screen.row, screen.saved).geometry.fine_rotation == pytest.approx(-1.37)
    save_roll.assert_called_once()


def test_crop_shortcuts_and_cancel_leave_the_print_alone(screen, editor, save_roll):
    original = deepcopy(editor.session.roll)
    screen.handle("crop")
    view = screen.crop_flow.view
    screen.handle("crop_auto")
    screen.handle("crop_rotate")
    screen.handle("next")
    screen.large_step("next")
    assert view.angle_degrees == pytest.approx(0.11) and editor.edit_index == 0
    screen.handle("flip")
    assert view.angle_degrees == pytest.approx(-0.11)
    screen.handle("crop_level")
    assert view.leveling
    screen.handle("escape")
    assert view.rotating and not view.leveling
    screen.handle("escape")
    assert not view.rotating
    QTest.keyClick(view, Qt.Key.Key_Space)
    assert view.preview
    screen.handle("escape")
    assert not view.preview
    screen.cancel.click()
    assert screen.crop_flow is None and screen.desk.isEnabled()
    assert editor.session.roll == original
    save_roll.assert_not_called()
    screen.start("tone")
    assert screen.compare.text() == "Compare"


def test_escape_during_reproof_keeps_the_box_and_ignores_a_late_result(screen, qapp, save_roll):
    screen.desk.crop.click()
    flow = screen.crop_flow
    view = flow.view
    view.auto.click()
    view.rotate.click()
    view.set_angle(1.2)
    pool = Mock()
    jobs = []
    pool.start.side_effect = jobs.append
    flow.queue = PreviewQueue(screen, pool=pool, budget=0)
    screen.apply.click()
    assert view.busy and len(jobs) == 1
    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(jobs.pop().run).result()
    screen.handle("escape")
    qapp.processEvents()
    assert screen.crop_flow is flow and view.rotating and not view.busy
    assert view.box == BOX and view.angle_degrees == 1.2
    assert screen.apply.isEnabled()
    screen.cancel.click()
    flow.failed("Late rotation")
    save_roll.assert_not_called()


def test_failed_save_keeps_the_draft_and_removes_the_new_proof(screen, editor, store, save_roll, safelight):
    original = deepcopy(editor.session.roll)
    folder = store.proof_path(original["key"], 0).parent
    files = set(folder.iterdir())
    screen.desk.crop.click()
    view = screen.crop_flow.view
    view.auto.click()
    save_roll.side_effect = OSError("disk full")
    with patch.object(safelight.QMessageBox, "warning"):
        screen.apply.click()
    assert editor.session.roll == original and set(folder.iterdir()) == files
    assert not view.busy and view.box == BOX and not view.notice.isHidden()
    save_roll.side_effect = None
    view.retry_button.click()
    assert screen.crop_flow is None
    assert len(screen.row["history"]) == 2


def test_apply_waits_for_the_last_rotation_crop_and_accepts_cancel(screen, monkeypatch, save_roll):
    screen.desk.crop.click()
    flow = screen.crop_flow
    view = flow.view
    view.aspect.setCurrentIndex(1)
    view.rotate.click()
    render = Mock()
    monkeypatch.setattr(screen.live, "request", render)
    view.set_angle(3)
    screen.apply.click()
    assert view.busy
    save_roll.assert_not_called()
    screen.handle("escape")
    render.call_args.args[3](view.image.toImage(), True)
    assert not view.busy
    save_roll.assert_not_called()
    view.set_angle(4)
    screen.apply.click()
    render.call_args.args[3](view.image.toImage(), True)
    save_roll.assert_called_once()
    assert screen.crop_flow is None
