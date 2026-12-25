"""Safelight roll files, numbered JPEG proofs and archive visibility."""

import hashlib
import json
import os
import stat
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Self

import safelight_archive

from .files import FileRevision, file_revision
from .orientation import Orientation
from .print_settings import crop_proof_digest, saved_orientation
from .roll import RollData, latest_settings, validate_roll, with_frame_updates


class RollStoreError(OSError):
    def __init__(self, operation: str, key: str, cause: Exception):
        self.operation = operation
        self.key = key
        self.cause = cause
        super().__init__(f"{operation} {key}: {cause}")


@dataclass(frozen=True)
class RollSummary:
    key: str
    title: str
    camera: str
    film: str
    date: str
    total: int
    kept: int
    unreviewed: int
    cover: int | None
    orientation: Orientation
    revision: FileRevision
    cover_digest: str | None = None
    failed: int = 0
    cover_preview: bool = False
    pending: int = 0
    proof_failures: int = 0

    @property
    def cover_settings(self) -> dict:
        return {"crop_proof_sha256": self.cover_digest} if self.cover_digest else {}

    @classmethod
    def read(cls, roll: RollData, revision: FileRevision) -> Self:
        frames = roll["frames"]
        cover = next((i for i, frame in enumerate(frames) if "error" not in frame), None)
        settings = latest_settings(frames[cover]) if cover is not None else None
        return cls(
            roll["key"],
            roll["title"],
            roll["camera"],
            roll["film"],
            roll.get("date", ""),
            len(frames),
            sum(f["status"] == "keep" and "error" not in f for f in frames),
            sum(not f["status"] and "error" not in f for f in frames),
            cover,
            saved_orientation(settings) if settings is not None else Orientation(),
            revision,
            crop_proof_digest(settings) if settings is not None else None,
            failed=sum("error" in f for f in frames),
            cover_preview=cover is not None and "preview_sha256" in frames[cover],
            pending=sum("preview_sha256" in f for f in frames),
            proof_failures=sum(bool(f.get("proof_failed")) for f in frames),
        )


@dataclass
class Archive[T]:
    loaded: list[T] = field(default_factory=list)
    unloaded: list[T] = field(default_factory=list)
    failures: list[RollStoreError] = field(default_factory=list)
    index_error: RollStoreError | None = None


def atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class RollStore:
    def __init__(self, root: Path):
        self.root = root
        self.directory = root / "rolls"
        self._summaries: dict[str, RollSummary] = {}

    def _folder(self, key: str) -> Path:
        if not isinstance(key, str) or not key or Path(key).name != key or key == "..":
            raise ValueError("Invalid roll key")
        folder = self.directory / key
        if self.directory.is_symlink() or folder.is_symlink():
            raise ValueError("Invalid roll directory")
        return folder

    def create(self) -> str:
        key = uuid.uuid4().hex
        try:
            self._folder(key).mkdir(parents=True)
        except (OSError, ValueError) as exc:
            raise RollStoreError("create", key, exc) from exc
        return key

    def load(self, key: str) -> RollData:
        try:
            path = self._folder(key) / "roll.json"
            if path.is_symlink():
                raise ValueError("Invalid manifest path")
            return validate_roll(json.loads(path.read_bytes()), key)
        except (OSError, ValueError, RecursionError) as exc:
            raise RollStoreError("load", key, exc) from exc

    def list_rolls(self) -> Archive[RollData]:
        return self._list(lambda key, revision: self.load(key))

    def summaries(self) -> Archive[RollSummary]:
        def read(key: str, revision: FileRevision) -> RollSummary:
            cached = self._summaries.get(key)
            if cached and cached.revision == revision:
                return cached
            return RollSummary.read(self.load(key), revision)

        archive = self._list(read)
        self._summaries = {item.key: item for item in (*archive.loaded, *archive.unloaded)}
        return archive

    def _list[T](self, read: Callable[[str, FileRevision], T]) -> Archive[T]:
        archive: Archive[T] = Archive()
        try:
            hidden = safelight_archive.unloaded_keys(self.root)
        except (ValueError, OSError, RecursionError) as exc:
            archive.index_error = RollStoreError("read", "unloaded.json", exc)
            hidden = set()

        ordered = []
        for path in self.directory.glob("*/roll.json"):
            key = path.parent.name
            try:
                manifest = self._folder(key) / "roll.json"
                revision = file_revision(manifest)
                if revision is None or manifest.is_symlink():
                    raise ValueError("Invalid manifest path")
                ordered.append((revision.modified_ns, key, revision))
            except (OSError, ValueError) as exc:
                archive.failures.append(RollStoreError("inspect", key, exc))
        for _, key, revision in sorted(ordered, reverse=True):
            try:
                roll = read(key, revision)
            except RollStoreError as exc:
                archive.failures.append(exc)
                continue
            group = archive.unloaded if key in hidden else archive.loaded
            group.append(roll)
        return archive

    def save(self, roll: Mapping[str, Any]) -> None:
        key = roll.get("key", "")
        try:
            path = self._folder(key) / "roll.json"
            validate_roll(roll, key)
            atomic(path, json.dumps(roll).encode())
        except (OSError, ValueError) as exc:
            raise RollStoreError("save", key, exc) from exc

    def proof_path(self, key: str, index: int) -> Path:
        if type(index) is not int or index < 0:
            raise ValueError("Invalid frame index")
        return self._folder(key) / f"{index}.jpg"

    def preview_path(self, key: str, index: int) -> Path:
        return self.proof_path(key, index).with_suffix(".preview.jpg")

    def frame_proof_path(self, key: str, index: int, settings: Mapping, *, preview: bool = False) -> Path:
        original = self.proof_path(key, index)
        digest = crop_proof_digest(settings)
        if digest is None:
            return self.preview_path(key, index) if preview else original
        path = original.with_name(safelight_archive.crop_proof_name(index, digest))
        try:
            info = path.lstat()
        except FileNotFoundError:
            return path
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RollStoreError("read proof", key, ValueError("Invalid crop proof"))
        return path

    def _publish_crop(self, key: str, index: int, data: bytes) -> tuple[str, FileRevision | None]:
        digest = hashlib.sha256(data).hexdigest()
        try:
            path = self.frame_proof_path(key, index, {"crop_proof_sha256": digest})
            if not path.exists():
                try:
                    # Link the complete proof into place without replacing an existing file.
                    with NamedTemporaryFile(dir=path.parent) as temp:
                        temp.write(data)
                        temp.flush()
                        path.hardlink_to(temp.name)
                except FileExistsError:
                    pass
                else:
                    return digest, file_revision(path)
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as proof:
                info = os.fstat(proof.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(data) or proof.read() != data:
                    raise ValueError("Crop proof does not match its checksum")
            return digest, None
        except (OSError, ValueError) as exc:
            raise RollStoreError("write proof", key, exc) from exc

    def write_crop_proof(self, key: str, index: int, data: bytes) -> str:
        digest, _ = self._publish_crop(key, index, data)
        return digest

    @contextmanager
    def stage_crop_proof(self, key: str, index: int, data: bytes) -> Iterator[str]:
        """Remove a new proof if the edit does not reach the manifest."""
        digest, created = self._publish_crop(key, index, data)
        try:
            yield digest
        finally:
            if created is not None:
                try:
                    history = self.load(key)["frames"][index]["history"]
                    if not any(crop_proof_digest(v["settings"]) == digest for v in history):
                        path = self.frame_proof_path(key, index, {"crop_proof_sha256": digest})
                        if file_revision(path) == created:
                            path.unlink()
                except (OSError, ValueError, IndexError):
                    # Keep the file if ownership or the saved history is uncertain.
                    pass

    def write_proof(self, key: str, index: int, data: bytes, *, preview: bool = False) -> str:
        """Return the checksum of the bytes published for this frame."""
        try:
            atomic(self.preview_path(key, index) if preview else self.proof_path(key, index), data)
        except (OSError, ValueError) as exc:
            raise RollStoreError("write proof", key, exc) from exc
        return hashlib.sha256(data).hexdigest()

    def discard_preview(self, key: str, index: int, digest: str) -> None:
        """Only retire the preview after the saved manifest points to the original proof."""
        try:
            path = self.preview_path(key, index)
            if not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
                path.unlink()
        except OSError:
            pass

    def prepare_retry(self, roll: Mapping[str, Any], index: int, data: bytes) -> RollData:
        roll = validate_roll(roll, roll.get("key", ""))
        frame = roll["frames"][index].copy()
        if "error" not in frame and "preview_sha256" not in frame:
            raise ValueError("Frame already has a proof")
        frame["proof_sha256"] = self.write_proof(roll["key"], index, data)
        frame.pop("error", None)
        frame.pop("preview_sha256", None)
        frame.pop("proof_failed", None)
        return with_frame_updates(roll, {index: frame})

    def set_unloaded(self, key: str, hidden: bool) -> None:
        try:
            safelight_archive.set_unloaded(self.root, key, hidden)
        except (OSError, ValueError, RecursionError) as exc:
            raise RollStoreError("set visibility", key, exc) from exc

    def delete_summary(self, item: RollSummary) -> None:
        roll = self.load(item.key)
        if file_revision(self.directory / item.key / "roll.json") != item.revision:
            raise RollStoreError("delete", item.key, ValueError("Roll changed after confirmation"))
        self.delete_unloaded(roll)

    def delete_unloaded(self, roll: RollData) -> None:
        key = roll["key"]
        try:
            safelight_archive.delete_unloaded(self.root, key, dict(roll))
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            raise RollStoreError("delete", key, exc) from exc
