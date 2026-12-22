"""Compatibility of saved Safelight settings with the NegPy render inputs."""

from dataclasses import replace
from unittest.mock import patch

import pytest

import safelight_engine
from negpy.domain.models import WorkspaceConfig
from negpy.services.export.contact_sheet_roll import SheetFrame
from safelight_app.orientation import Orientation
from safelight_app.print_settings import PrintSettings, validate_settings
from safelight_app.roll import latest_settings

pytest_plugins = ("tests.safelight_fixtures",)


def test_original_proof_has_the_existing_defaults_and_an_independent_value_list():
    first = PrintSettings().to_dict()
    first["values"][0] = 40
    assert PrintSettings().to_dict() == dict(values=[0, 0, 0, 0, 0], q=0, m=False, paper="neutral", sharp=25, vignette=0, glow=0)


def test_named_controls_round_trip_fractional_values_and_unknown_fields():
    saved = dict(values=[12.5, -26, 8.75, -4, 11], q=3, m=True, paper="pakon", sharp=37.5, glow=6, vignette=-9, extra={"id": 5})
    settings = PrintSettings.from_dict(saved)
    assert settings == PrintSettings(
        density=12.5,
        contrast=-26,
        warmth=8.75,
        tint=-4,
        color_intensity=11,
        orientation=Orientation(quarter_turns=3, mirror=True),
        paper="pakon",
        sharpen=37.5,
        glow=6,
        vignette=-9,
    )
    assert settings.to_dict(saved) == saved
    edited = replace(settings, contrast=21).to_dict(saved)
    assert edited == dict(saved, values=[12.5, 21, 8.75, -4, 11])
    assert settings.contrast == -26
    assert saved["values"] == [12.5, -26, 8.75, -4, 11]


@pytest.mark.parametrize("invalid", [dict(values=[0] * 4), dict(values=[True, 0, 0, 0, 0]), dict(m=0), dict(q=True), dict(sharp=None)])
def test_incompatible_settings_still_fail_validation(invalid):
    with pytest.raises(ValueError):
        validate_settings(PrintSettings().to_dict() | invalid)


def test_turn_retains_unrecognized_settings_after_reopen(editor, store):
    editor.edit(3)
    saved = dict(latest_settings(editor.session.frames[3]), values=[5, 1, 8, -2, 4], extra={"tags": ["Dusk"]})
    editor.change("Print", saved)
    editor.turn(1)
    reopened = store.load(editor.session.roll["key"])
    _, first, turned = reopened["frames"][3]["history"]
    assert first["settings"] == saved
    assert turned["settings"] == dict(saved, q=1)


def test_browser_render_inherits_proof_paper_and_finish_while_saved_edits_apply_their_own():
    config = WorkspaceConfig()
    proof = replace(
        config,
        exposure=replace(config.exposure, paper_profile="pakon"),
        lab=replace(config.lab, sharpen=0.7, glow_amount=0.2),
        finish=replace(config.finish, vignette_stops=-0.5),
    )
    with patch.object(safelight_engine, "_render") as render:
        safelight_engine.render(SheetFrame({}, proof), [10, -20, 5, 0, 15], 520)
    frame, edge = render.call_args.args
    assert edge == 520
    expected = replace(
        proof,
        exposure=replace(proof.exposure, density=proof.exposure.density + 0.05, grade=proof.exposure.grade + 9, wb_yellow=0.015),
        lab=replace(proof.lab, saturation=1.15),
    )
    assert frame.config == expected
    edited = safelight_engine.print_config(proof, PrintSettings())
    assert edited.exposure.paper_profile == "neutral"
    assert (edited.lab.sharpen, edited.lab.glow_amount, edited.finish.vignette_stops) == (0.25, 0, 0)


@pytest.mark.parametrize(
    ("density", "grade", "density_range", "contrast_range"),
    [(1, 110, (-200, 200), (-156, 134)), (0.875, 125, (-175, 225), (-123, 167)), (1.6, 115, (-320, 80), (-145, 145))],
)
def test_proof_relative_scale_limits_reach_negpy_endpoints(density, grade, density_range, contrast_range):
    row = {"config": WorkspaceConfig().to_dict() | dict(density=density, grade=grade)}
    bounds = safelight_engine.control_ranges(row)
    assert bounds["density"] == density_range
    assert bounds["contrast"] == contrast_range
    original = PrintSettings().to_dict() | {"extra": "test"}
    for end in (0, 1):
        changes = {key: limits[end] for key, limits in bounds.items()}
        saved = safelight_engine.adjust(row, original, **changes)
        validate_settings(saved)
        cfg = safelight_engine.print_base(row, saved)
        exp = cfg.exposure
        assert exp.density == (0, 2)[end]
        assert exp.grade == (180, 50)[end]
        assert exp.shadow_density == exp.highlight_density == (-1, 1)[end]
        assert exp.shadow_grade == exp.highlight_grade == (50, -50)[end]
        assert exp.wb_cyan == exp.wb_magenta == exp.wb_yellow == (-1, 1)[end]
        assert cfg.lab.saturation == (0, 2)[end]
        assert cfg.finish.vignette_stops == (-2, 2)[end]
        assert cfg.lab.sharpen == cfg.lab.glow_amount == end
        assert saved["extra"] == "test" and "negpy_v1" not in original
        positions = safelight_engine.controls(row, saved)
        assert all(getattr(positions, key) == value for key, value in changes.items())
        assert safelight_engine.adjust(row, saved, **changes) == saved


def test_native_scales_preserve_the_proof_and_unrelated_precision():
    config = WorkspaceConfig().to_dict() | dict(density=0.875, grade=121.125, wb_cyan=0.04)
    row = {"config": config}
    original = PrintSettings(orientation=Orientation(quarter_turns=2, mirror=True)).to_dict()
    proof = safelight_engine.print_base(row, original)
    assert safelight_engine.controls(row, original).cyan == pytest.approx(0.04 / 0.003)
    saved = safelight_engine.adjust(row, original, highlight_contrast=9)
    assert (saved["q"], saved["m"]) == (2, True)
    assert safelight_engine.print_base(row, saved) == replace(proof, exposure=replace(proof.exposure, highlight_grade=-9))
    assert safelight_engine.print_base(row, original) == proof
    assert safelight_engine.print_base(row, safelight_engine.adjust(row, saved, highlight_contrast=0)) == proof


def test_extended_scale_output_matches_negpy_pixels_and_color_profile(edit_roll):
    from io import BytesIO

    from PIL import Image

    row = edit_roll["frames"][0]
    original = latest_settings(row)
    proof = safelight_engine.print_base(row, original)
    manual = replace(
        proof,
        exposure=replace(
            proof.exposure,
            density=1.25,
            grade=50,
            shadow_grade=9,
            highlight_grade=-28,
            shadow_density=-0.12,
            highlight_density=0.25,
            wb_yellow=0.54,
            wb_magenta=-0.36,
            wb_cyan=0.096,
        ),
        finish=replace(proof.finish, vignette_stops=-1.5),
    )
    saved = safelight_engine.adjust(
        row,
        original,
        density=200,
        contrast=145,
        shadow_contrast=-9,
        highlight_contrast=28,
        shadow_density=-12,
        highlight_density=25,
        warmth=180,
        tint=-120,
        cyan=32,
        vignette=-150,
    )
    assert safelight_engine.print_base(row, saved) == manual
    for edge in (64, 0):
        actual = Image.open(BytesIO(safelight_engine.develop(row, saved, edge)))
        expected = Image.open(BytesIO(safelight_engine._render(SheetFrame(row["asset"], manual), edge)))
        assert actual.size == expected.size
        assert actual.tobytes() == expected.tobytes()
        assert actual.info["icc_profile"] == expected.info["icc_profile"]
