"""Per-folder choices and the ordered Safelight import queue."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from safelight_archive import PendingRoll, ProofProgress

from .storage import atomic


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
    failures: dict[Path, tuple[PendingRoll, str]] = field(default_factory=dict)

    def load_failures(self, path: Path):
        try:
            rows = json.loads(path.read_bytes())
        except FileNotFoundError:
            return
        if not isinstance(rows, list):
            raise ValueError("Invalid import list")
        for row in rows:
            if not isinstance(row, dict):
                continue
            meta, folder, count, reason = (row.get(k) for k in ("metadata", "folder", "count", "reason"))
            if not isinstance(folder, str) or "\0" in folder or not Path(folder).is_absolute():
                continue
            if not isinstance(count, int) or not 0 < count <= 2**31 - 1 or reason not in ("storage", "folder", "scans"):
                continue
            if not isinstance(meta, dict) or not all(isinstance(meta.get(k), str) for k in ("title", "camera", "film")):
                continue
            if not all(isinstance(meta.get(k), bool) for k in ("bw", "crop")):
                continue
            item = PendingRoll(Path(folder), count, meta)
            self.failures[item.folder] = item, reason

    def save_failures(self, path: Path):
        rows = [
            dict(folder=str(item.folder), count=item.count, metadata=item.metadata, reason=reason)
            for item, reason in self.failures.values()
        ]
        if rows:
            atomic(path, json.dumps(rows).encode())
        else:
            path.unlink(missing_ok=True)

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

    def finish(self, key: str | None, reason: str = "scans") -> bool:
        """Return whether the saved list of failed folders needs an update."""
        item = self.pending.pop(0)
        self.last_title = item.metadata["title"]
        self.last_key = key
        if key:
            return self.failures.pop(item.folder, None) is not None
        self.failures[item.folder] = item, reason
        return True

    def dismiss(self, key: str):
        if key == self.last_key:
            self.last_title = ""
            self.last_key = None

    def proofs_ready(self, key: str):
        if key == self.last_key:
            self.progress = replace(self.progress, previews=False, cover=None)
