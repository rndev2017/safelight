"""Review commands use original frame indices, including on a filtered sheet."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Literal

from .roll import FrameData, RollData, Status, with_frame_updates

FILTERS = {"All": None, "Unreviewed": "", "Keepers": "keep", "Rejected": "reject", "Failed": None}
DECISIONS = {"": ("reject", "keep"), "keep": ("reject", ""), "reject": ("keep", "")}


@dataclass(frozen=True)
class UndoGroup:
    changes: tuple[tuple[int, Status], ...]
    filter: str


@dataclass(frozen=True)
class ReviewState:
    index: int
    surface: Literal["Review", "Contact sheet", "Loupe"] = "Contact sheet"
    filter: str = "All"
    recent: int | None = None
    selecting: bool = False
    selected: frozenset[int] = frozenset()
    undo: tuple[UndoGroup, ...] = ()


def _indices(roll: RollData, title: str, *, readable: bool = False) -> list[int]:
    if title == "Failed":
        return [] if readable else [i for i, row in enumerate(roll["frames"]) if "error" in row]
    status = FILTERS[title]
    return [
        i
        for i, row in enumerate(roll["frames"])
        if (status is None or row["status"] == status) and ("error" not in row or (title == "All" and not readable))
    ]


def _sheet(roll: RollData, state: ReviewState) -> ReviewState:
    visible = _indices(roll, state.filter)
    available = [i for i in visible if "error" not in roll["frames"][i]]
    return replace(
        state,
        surface="Contact sheet",
        index=visible[0] if visible and state.index not in visible else state.index,
        selected=state.selected.intersection(available),
        selecting=state.selecting and bool(available),
    )


def _guided(roll: RollData, state: ReviewState) -> ReviewState:
    state = replace(state, surface="Review", filter="All", selected=frozenset(), selecting=False)
    pending = _indices(roll, "Unreviewed", readable=True)
    if not pending:
        return _sheet(roll, state)
    return replace(state, index=next((i for i in pending if i >= state.index), pending[0]))


class ReviewSession:
    """Publish the roll and review state together after a successful save."""

    def __init__(self, roll: RollData, save_roll: Callable[[RollData], None], *, failed_only=False):
        self._save = save_roll
        self.roll = roll
        self.state = ReviewState(roll["cursor"])
        if failed_only and self.count("Failed"):
            self.filter_by("Failed")
        else:
            self.resume()

    def _commit(self, state: ReviewState, candidate: RollData | None = None) -> bool:
        roll = self.roll if candidate is None else candidate
        if state.surface == "Review" and roll["cursor"] != state.index:
            roll = roll.copy()
            roll["cursor"] = state.index
        if roll is not self.roll:
            try:
                self._save(roll)
            except (TypeError, ValueError) as error:
                raise OSError("Cannot serialize the roll") from error
        elif state == self.state:
            return False
        self.roll, self.state = roll, state
        return True

    def replace_roll(self, candidate: RollData) -> bool:
        source = self.frames
        frames = candidate["frames"]
        if (
            candidate["key"] != self.roll["key"]
            or len(frames) != len(source)
            or any(new["asset"] != old["asset"] for new, old in zip(frames, source, strict=True))
        ):
            raise ValueError("Cannot change rolls or reorder frames during review")
        if candidate == self.roll:
            return False
        state = self.state
        if state.surface == "Contact sheet" and state.filter == "Failed":
            if not _indices(candidate, "Failed"):
                state = replace(state, filter="All")
            state = _sheet(candidate, state)
        return self._commit(state, candidate)

    @property
    def frames(self) -> list[FrameData]:
        return self.roll["frames"]

    @property
    def current_frame(self) -> FrameData:
        return self.frames[self.state.index]

    def visible(self) -> list[int]:
        return _indices(self.roll, self.state.filter)

    def selectable(self) -> list[int]:
        title = "All" if self.state.surface == "Review" else self.state.filter
        return _indices(self.roll, title, readable=True)

    def pending(self) -> list[int]:
        return _indices(self.roll, "Unreviewed", readable=True)

    def keepers(self) -> list[int]:
        return _indices(self.roll, "Keepers", readable=True)

    def count(self, title: str) -> int:
        return len(_indices(self.roll, title))

    def has_marks(self, indices: Iterable[int] | None = None) -> bool:
        rows = self.frames
        if indices is None:
            return any(row["status"] for row in rows)
        return any(rows[i]["status"] for i in indices)

    def orientation_targets(self) -> list[int]:
        if self.state.selecting:
            return sorted(self.state.selected)
        i = self.state.index
        return [i] if i in self.selectable() else []

    def marked_selection(self) -> list[int]:
        return [i for i in self.selectable() if i in self.state.selected and self.frames[i]["status"]]

    def note_target(self, index: int | None = None) -> int | None:
        if index is None:
            index = self.state.recent if self.state.recent is not None else self.state.index
        frames = self.frames
        if self.state.selecting or not 0 <= index < len(frames) or frames[index]["status"] != "reject":
            return None
        return index

    def resume(self) -> bool:
        return self._commit(_guided(self.roll, self.state))

    def show_sheet(self, index: int | None = None) -> bool:
        state = self.state if index is None else replace(self.state, index=index, recent=None)
        return self._commit(_sheet(self.roll, state))

    def filter_by(self, title: str) -> bool:
        state = replace(self.state, filter=title, selecting=False, selected=frozenset(), recent=None)
        return self._commit(_sheet(self.roll, state))

    def open_loupe(self, index: int) -> bool:
        if self.state.selecting or index not in self.selectable():
            return False
        return self._commit(replace(self.state, surface="Loupe", index=index, recent=None))

    def activate_frame(self, index: int, *, extend_selection: bool = False) -> bool:
        if self.state.surface != "Contact sheet":
            return False
        if self.state.selecting or extend_selection:
            return self.toggle(index, index not in self.state.selected)
        return self.open_loupe(index)

    def focus_frame(self, index: int) -> bool:
        if self.state.surface != "Contact sheet" or index == self.state.index or index not in self.visible():
            return False
        return self._commit(replace(self.state, index=index, recent=None))

    def sequence(self) -> list[int]:
        if self.state.surface == "Contact sheet":
            return self.visible()
        return self.selectable()

    def _destination(self, step: int) -> int | None:
        seq = self.sequence()
        if len(seq) < 2 or self.state.index not in seq:
            return None
        pos = seq.index(self.state.index) + step
        if self.state.surface != "Review" and not 0 <= pos < len(seq):
            return None
        return seq[pos % len(seq)]

    def can_browse(self, step: int) -> bool:
        return self._destination(step) is not None

    def browse(self, step: int) -> bool:
        index = self._destination(step)
        return index is not None and self._commit(replace(self.state, index=index, recent=None))

    def skip(self) -> bool:
        pending = [i for i in self.pending() if i != self.state.index]
        if not pending:
            return self.show_sheet()
        index = next((i for i in pending if i > self.state.index), pending[0])
        return self._commit(replace(self.state, index=index, recent=None))

    def select_all(self) -> bool:
        available = frozenset(self.selectable())
        return bool(available) and self._commit(replace(self.state, selecting=True, selected=available))

    def begin_selection(self) -> bool:
        return bool(self.selectable()) and self._commit(replace(self.state, selecting=True))

    def deselect(self) -> bool:
        return self._commit(replace(self.state, selected=frozenset()))

    def clear_selection(self) -> bool:
        return self._commit(replace(self.state, selecting=False, selected=frozenset()))

    def toggle(self, index: int, on: bool) -> bool:
        if index not in self.selectable():
            return False
        selected = self.state.selected
        recent = self.state.recent if index == self.state.index else None
        updated = selected | {index} if on else selected - {index}
        return self._commit(replace(self.state, index=index, selecting=True, selected=updated, recent=recent))

    def _mark(self, indices: list[int], status: Status) -> tuple[RollData, ReviewState]:
        rows = self.frames
        group = UndoGroup(tuple((i, rows[i]["status"]) for i in indices), self.state.filter)
        roll = self._statuses(tuple((i, status) for i in indices))
        state = replace(self.state, index=indices[0], recent=indices[0] if status == "reject" else None, undo=(*self.state.undo, group))
        return roll, state

    def _statuses(self, changes: tuple[tuple[int, Status], ...]) -> RollData:
        rows = self.frames
        candidate = with_frame_updates(self.roll, {i: rows[i] for i, _ in changes})
        for i, flag in changes:
            candidate["frames"][i]["status"] = flag
        return candidate

    def clear_marks(self) -> bool:
        marked = self.marked_selection()
        if not self.state.selecting or not marked:
            return False
        roll, state = self._mark(marked, "")
        state = replace(state, selected=frozenset(), selecting=False)
        return self._commit(_sheet(roll, state), roll)

    def decide(self, flag: Status, index: int | None = None) -> bool:
        i = self.state.index if index is None else index
        if self.state.selecting or i not in self.selectable():
            return False
        previous = self.frames[i]["status"]
        if flag not in DECISIONS[previous]:
            return False
        roll, state = self._mark([i], flag)
        if state.surface == "Review":
            return self._commit(_guided(roll, state) if flag else state, roll)
        after = _indices(roll, state.filter, readable=state.surface == "Loupe")
        if after and (i not in after or not previous):
            state = replace(state, index=next((j for j in after if j > i), after[-1]))
        if state.surface == "Contact sheet" or not after:
            state = _sheet(roll, state)
        return self._commit(state, roll)

    def undo(self) -> bool:
        if not self.state.undo or self.state.selecting:
            return False
        group = self.state.undo[-1]
        roll = self._statuses(group.changes)
        state = replace(self.state, index=group.changes[0][0], filter=group.filter, recent=None, undo=self.state.undo[:-1])
        if state.surface == "Contact sheet":
            state = _sheet(roll, state)
        return self._commit(state, roll)

    def set_note(self, index: int, value: str) -> bool:
        if self.note_target(index) is None:
            return False
        frame = self.frames[index]
        if frame["note"] == value:
            return False
        candidate = with_frame_updates(self.roll, {index: frame})
        candidate["frames"][index]["note"] = value
        return self._commit(self.state, candidate)
