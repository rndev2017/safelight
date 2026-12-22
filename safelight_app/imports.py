"""Per-folder choices and the ordered Safelight import queue."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from safelight_archive import PendingRoll, ProofProgress


@dataclass
class FolderDraft:
    metadata: dict
    stocks: list[str]

    @classmethod
    def start(cls, data: dict):
        stocks = ["", ""]
        stocks[int(data["bw"])] = data["film"]
        return cls(dict(data, crop=True), stocks)


class ImportDrafts:
    def __init__(self, sources: dict[Path, int], describe: Callable[[Path], dict]):
        self.sources = dict(sources)
        self.folders = {path: FolderDraft.start(describe(path)) for path in sources}

    def remember(self, folder: Path, data: dict, stocks: list[str]):
        if folder in self.sources:
            self.folders[folder] = FolderDraft(data.copy(), stocks.copy())

    def remove(self, folder: Path):
        if len(self.sources) > 1:
            del self.sources[folder]
            del self.folders[folder]

    def pending(self) -> list[PendingRoll]:
        return [PendingRoll(path, count, self.folders[path].metadata.copy()) for path, count in self.sources.items()]


@dataclass
class ImportQueue:
    pending: list[PendingRoll] = field(default_factory=list)
    progress: ProofProgress = ProofProgress(0, 0)
    last_title: str = ""
    last_key: str | None = None
    search_folder: Path | None = None

    @property
    def has_status(self) -> bool:
        return bool(self.pending or self.last_title)

    def available(self, sources: dict[Path, int]) -> dict[Path, int]:
        queued = {item.folder.resolve() for item in self.pending}
        return {folder: count for folder, count in sources.items() if folder.resolve() not in queued}

    def enqueue(self, items: list[PendingRoll]) -> bool:
        start = not self.pending and bool(items)
        self.pending.extend(items)
        return start

    def begin(self) -> PendingRoll:
        self.last_key = None
        item = self.pending[0]
        self.progress = ProofProgress(0, item.count)
        return item

    def record(self, state: ProofProgress):
        self.progress = replace(state, cover=state.cover or self.progress.cover)

    def finish(self, key: str | None):
        self.last_title = self.pending.pop(0).metadata["title"]
        self.last_key = key

    def dismiss(self, key: str):
        if key == self.last_key:
            self.last_title = ""
            self.last_key = None
