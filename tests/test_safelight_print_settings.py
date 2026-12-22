import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from negpy.desktop.workers.export import ExportWorker
from negpy.domain.models import ExportResolutionMode, WorkspaceConfig
from negpy.features.exposure.papers import profiles_for_mode
from negpy.features.process.models import ProcessMode
from safelight_app.roll import latest_settings

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.mark.parametrize(
    ("mode", "values", "yellow", "magenta", "saturation"),
    [
        (ProcessMode.C41, [50, -20, 40, -10, -25], 0.12, -0.03, 0.75),
        (ProcessMode.BW, [50, -20, 0, 0, 0], 0, 0, 1),
    ],
)
def test_legacy_preview_and_export_share_print_settings(safelight, store, roll_file, mode, values, yellow, magenta, saturation):
    roll = json.loads(roll_file.read_bytes())
    roll["bw"] = mode == ProcessMode.BW
    frame = roll["frames"][5]
    frame["config"].update(
        process_mode=mode,
        source_color=not roll["bw"],
        density=0.875,
        grade=125,
        preflash=0.2,
        wb_cyan=0.04,
        wb_yellow=0.05,
        wb_magenta=-0.06,
        saturation=0.8,
        crop_rect=[0.1, 0.2, 0.7, 0.6],
        local_masks={"masks": [{"vertices": [[0, 0], [0, 1], [1, 1]], "stops": 0.5}]},
    )
    paper, _ = profiles_for_mode(mode)[1]
    settings = dict(values=values, q=0, m=False, paper=paper, sharp=37.5, glow=15, vignette=-32, extra={"label": "First print"})
    frame["history"].append(dict(name="Print", time="2026-08-03T09:35:00", settings=settings))
    roll_file.write_text(json.dumps(roll), encoding="utf-8")
    proof = WorkspaceConfig.from_flat_dict(frame["config"].copy())
    expected = replace(
        proof,
        exposure=replace(proof.exposure, density=1.125, grade=134, paper_profile=paper, wb_yellow=yellow, wb_magenta=magenta),
        lab=replace(proof.lab, sharpen=0.375, glow_amount=0.15, saturation=saturation),
        finish=replace(proof.finish, vignette_stops=-0.32),
    )

    def write_output(tasks):
        (task,) = tasks
        (Path(task.params.export.export_path) / "print.jpg").write_bytes((roll_file.parent / "5.jpg").read_bytes())

    reopened = store.load(roll["key"])
    row = reopened["frames"][5]
    for edge, resolution in [(900, ExportResolutionMode.TARGET_PX), (0, ExportResolutionMode.ORIGINAL)]:
        with patch.object(ExportWorker, "run_batch", side_effect=write_output) as render:
            safelight.develop(row, latest_settings(row), edge)
        (task,) = render.call_args.args[0]
        assert task.file_info == frame["asset"]
        assert replace(task.params, export=proof.export) == expected
        assert task.params.export.export_resolution_mode == resolution
        if edge:
            assert task.params.export.export_target_long_edge_px == edge

    assert reopened == roll
    store.save(reopened)
    assert json.loads(roll_file.read_bytes()) == roll


def test_changed_scan_is_rejected_before_rendering(safelight, store, roll_file):
    roll = store.load(roll_file.parent.name)
    frame = roll["frames"][5]
    Path(frame["asset"]["path"]).write_bytes(Path(roll["frames"][0]["asset"]["path"]).read_bytes())
    with patch.object(ExportWorker, "run_batch") as render, pytest.raises(ValueError, match="source scan has changed"):
        safelight.develop(frame, latest_settings(frame), 0)
    render.assert_not_called()
