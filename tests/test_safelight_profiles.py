"""One print profile per frame, independent of the imported film."""

from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import pytest
from PyQt6.QtWidgets import QToolButton

from negpy.features.exposure.models import BwFilter
from negpy.features.exposure.papers import profiles_for_mode
from negpy.features.process.models import ProcessMode, with_process_mode
from safelight_app.comparisons import PickBetter, grid
from safelight_app.profiles import Profile, profile_groups
from safelight_app.roll import latest_settings
from safelight_engine import adjust, develop, print_base
from safelight_review import TileData

pytest_plugins = ("tests.safelight_fixtures",)

BW = Profile(ProcessMode.BW)
RED = Profile(ProcessMode.BW, filter=BwFilter.RED_25)
FRONTIER = Profile(ProcessMode.C41, "frontier")


def test_profile_choices_cover_the_engine_without_changing_film():
    color = {p for group in profile_groups(True).values() for p in group}
    mono = {p for group in profile_groups(False).values() for p in group}
    for mode in (ProcessMode.BW, ProcessMode.C41):
        assert {p.paper for p in color if p.mode == mode} == {key for key, _ in profiles_for_mode(mode)}
    assert {p.filter for p in color if p.mono} == set(BwFilter)
    assert mono == {Profile(ProcessMode.BW, k) for k, _ in profiles_for_mode(ProcessMode.BW)}


@pytest.mark.parametrize("intensity", [-100, 26])
def test_filter_and_print_round_trip_match_negpy(edit_roll, intensity):
    frame = edit_roll["frames"][5]
    frame["config"].update(crop_rect=[0.1, 0.1, 0.6, 0.8], wb_cyan=0.1)
    saved = dict(latest_settings(frame), q=2, m=True, values=[10, 11, 12, 13, intensity], extra=42, crop_proof_sha256="a" * 64)
    before = deepcopy(frame)
    original = print_base(frame, saved)
    mono = RED.settings(frame, saved)
    expected = with_process_mode(original, ProcessMode.BW)
    expected = replace(expected, exposure=replace(expected.exposure, bw_filter=BwFilter.RED_25))
    assert print_base(frame, mono) == expected
    assert expected.process.source_color
    assert Profile.read(frame, mono) == RED
    assert RED.settings(frame, mono) is mono
    assert PickBetter(frame, mono).rounds == 4
    assert all(Profile.read(frame, x) == RED for x in grid(frame, mono, "tone"))
    for field in ("q", "m", "extra", "crop_proof_sha256"):
        assert mono[field] == saved[field]
    updated = adjust(frame, mono, glow=27)
    color = FRONTIER.settings(frame, updated)
    assert print_base(frame, color) == replace(
        original, exposure=replace(original.exposure, paper_profile="frontier"), lab=replace(original.lab, glow_amount=0.27)
    )
    assert frame == before
    with patch("safelight_engine._render") as render:
        develop(frame, mono, 0)
    assert render.call_args.args[0].config.exposure == expected.exposure
    assert render.call_args.args[0].config.process.process_mode == ProcessMode.BW


def test_apply_to_one_frame_then_return_to_color(editor, store, save_roll):
    editor.edit(0, [0, 1])
    ui = editor.editor
    before = deepcopy(editor.session.frames)
    ui.desk.profile.click()
    panel = ui.profiles
    assert not ui.apply.isEnabled()
    panel.tiles[BW].click()
    assert ui.apply.isEnabled() and ui.compare.isChecked()
    ui.compare.click()
    assert panel.current.isHidden()
    ui.cancel.click()
    save_roll.assert_not_called()
    assert editor.session.frames == before
    ui.desk.profile.click()
    panel = ui.profiles
    panel.show_group(panel.group_for(RED))
    panel.tiles[RED].click()
    ui.commit()
    save_roll.assert_called_once()
    roll = store.load(editor.session.roll["key"])
    assert not roll["bw"]
    assert roll["frames"][1:] == before[1:]
    row = roll["frames"][0]
    assert row["config"] == before[0]["config"]
    assert row["history"][:-1] == before[0]["history"]
    assert Profile.read(row, latest_settings(row)) == RED
    assert ui.bw and ui.desk.findChild(QToolButton, "wheel").isHidden()
    assert TileData.read(editor, 0).profile == RED.title
    ui.handle("compare")
    assert ui.desk.group is None
    ui.start("tone")
    assert ui.table.color_button.isHidden()
    ui.discard()
    editor.open_roll(roll)
    editor.edit(0, [0, 1])
    ui = editor.editor
    assert ui.bw
    ui.start("profile")
    ui.profiles.reset.click()
    ui.commit()
    assert not ui.bw
    assert not ui.desk.findChild(QToolButton, "wheel").isHidden()
    assert ui.desk.profile_title == Profile(ProcessMode.C41).title


def test_pending_preview_cannot_save_the_previous_choice(editor, save_roll, monkeypatch):
    editor.edit(0)
    ui = editor.editor
    ui.start("profile")
    panel = ui.profiles
    panel.select(BW)
    assert ui.apply.isEnabled()
    monkeypatch.setattr(panel.large, "request", lambda channel, key, work, ready, failed: failed("failure"))
    panel.select(FRONTIER)
    assert not ui.apply.isEnabled()
    ui.commit()
    ui.discard()
    save_roll.assert_not_called()


@pytest.mark.parametrize("choice", [FRONTIER, RED, Profile(ProcessMode.BW, "ilford_fb_classic")])
def test_saved_jpeg_matches_negpy_profile_and_icc(edit_roll, choice):
    from io import BytesIO

    from PIL import Image

    from negpy.services.export.contact_sheet_roll import SheetFrame
    from safelight_engine import _render

    row = edit_roll["frames"][5]
    saved = latest_settings(row)
    cfg = with_process_mode(print_base(row, saved), choice.mode)
    direct = replace(cfg, exposure=replace(cfg.exposure, paper_profile=choice.paper, bw_filter=choice.filter))
    expected = Image.open(BytesIO(_render(SheetFrame(row["asset"], direct), 0)))
    actual = Image.open(BytesIO(develop(row, choice.settings(row, saved), 0)))
    assert actual.size == expected.size
    assert actual.tobytes() == expected.tobytes()
    assert actual.info["icc_profile"] == expected.info["icc_profile"]
