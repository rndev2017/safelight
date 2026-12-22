"""Pending prints and atomic changes to frame history."""

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Self

from .roll import RollData, latest_settings, with_frame_updates


class StaleEdit(ValueError):
    """The target scan or its saved print has changed."""


@dataclass(frozen=True)
class EditDraft:
    key: str
    index: int
    asset: dict
    revision: int
    original: dict
    settings: dict

    @classmethod
    def start(cls, roll: RollData, index: int) -> Self:
        if not 0 <= index < len(roll["frames"]):
            raise IndexError(index)
        row = roll["frames"][index]
        return cls(
            roll["key"], index, deepcopy(row["asset"]), len(row["history"]), deepcopy(row["history"][-1]), deepcopy(latest_settings(row))
        )

    def propose(self, settings: dict) -> Self:
        return replace(self, settings=deepcopy(settings))

    def matches(self, roll: RollData) -> bool:
        if self.key != roll["key"] or not 0 <= self.index < len(roll["frames"]):
            return False
        frame = roll["frames"][self.index]
        history = frame["history"]
        return frame["asset"] == self.asset and len(history) == self.revision and history[-1] == self.original


def version(name: str, settings: dict) -> dict:
    return dict(name=name, time=datetime.now().isoformat(timespec="seconds"), settings=deepcopy(settings))


def prepare_edits(roll: RollData, name: str, drafts: Iterable[EditDraft], *, restore: bool = False) -> RollData:
    targets = {}
    for draft in drafts:
        if draft.index in targets or not draft.matches(roll):
            raise StaleEdit(draft.index)
        targets[draft.index] = draft
    changes = {i: roll["frames"][i] for i, draft in targets.items() if restore or draft.settings != latest_settings(roll["frames"][i])}
    if not changes:
        return roll
    candidate = with_frame_updates(roll, changes)
    for i in changes:
        candidate["frames"][i]["history"].append(version(name, targets[i].settings))
    return candidate
