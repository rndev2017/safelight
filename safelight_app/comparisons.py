"""NegPy comparison choices in source order, before the frame orientation."""

from dataclasses import replace
from typing import Literal

from negpy.features.exposure import analysis
from negpy.features.pickbetter import logic
from negpy.features.process.models import ProcessMode
from safelight_engine import print_base, snapshot

from .roll import FrameData

type Tool = Literal["tone", "color"]


def _overrides(tool: Tool) -> list[dict]:
    if tool == "tone":
        return analysis.strip_overrides()
    if tool == "color":
        return analysis.ring_overrides()
    raise ValueError(tool)


def grid(row: FrameData, saved: dict, tool: Tool) -> list[dict]:
    cfg = print_base(row, saved)
    native = snapshot(saved, cfg)
    choices = []
    for patch in _overrides(tool):
        if replace(cfg.exposure, **patch) == cfg.exposure:
            choices.append(saved)
        else:
            choices.append(dict(native, negpy_v1=native["negpy_v1"] | patch))
    return choices


def cell_index(row: FrameData, saved: dict, tool: Tool) -> int | None:
    exposure = print_base(row, saved).exposure
    return next((i for i, patch in enumerate(_overrides(tool)) if all(getattr(exposure, k) == v for k, v in patch.items())), None)


def nearest_cell(row: FrameData, saved: dict, tool: Tool) -> int:
    exposure = print_base(row, saved).exposure
    if tool == "tone":
        r, c = analysis.strip_nearest_cell(exposure.density, exposure.grade)
        return r * analysis.STRIP_GRID[1] + c
    if tool == "color":
        r, c = analysis.ring_nearest_cell(exposure.wb_magenta, exposure.wb_yellow)
        return r * analysis.RING_GRID[1] + c
    raise ValueError(tool)


class PickBetter:
    def __init__(self, row: FrameData, saved: dict):
        self.saved = saved
        self.original = self.config = print_base(row, saved)
        self.progress = logic.start_pick_better(self.config)
        self.rounds = 4 if self.config.process.process_mode == ProcessMode.BW else 6
        self.completed = 0

    @property
    def current(self) -> dict:
        return self.saved if self.config == self.original else snapshot(self.saved, self.config)

    def choices(self) -> list[dict]:
        left, right = logic.current_pair(self.config, self.progress)
        return [snapshot(self.saved, left), self.current, snapshot(self.saved, right)]

    def choose(self, index: int) -> None:
        if self.completed >= self.rounds or index not in range(3):
            raise ValueError(index)
        if index == 1:
            self.config, self.progress = logic.reject_and_advance(self.config, self.progress)
        else:
            self.config, self.progress = logic.apply_pick(self.config, self.progress, index // 2)
        self.completed += 1
        # Visit grade, density and (for color film) temperature in each NegPy phase.
        while self.progress.param_index >= self.rounds // 2:
            self.config, self.progress = logic.reject_and_advance(self.config, self.progress)
