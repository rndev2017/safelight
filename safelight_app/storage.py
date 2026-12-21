"""Safelight roll files, numbered JPEG proofs and archive visibility."""

import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import safelight_archive

from .roll import RollData, validate_roll, with_frame_updates


class RollStoreError(OSError):
    def __init__(self, operation: str, key: str, cause: Exception):
        self.operation = operation
        self.key = key
        self.cause = cause
        super().__init__(f"{operation} {key}: {cause}")


@dataclass
class Archive:
    loaded: list[RollData] = field(default_factory=list)
    unloaded: list[RollData] = field(default_factory=list)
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

    def list_rolls(self) -> Archive:
        archive = Archive()
        try:
            hidden = safelight_archive.unloaded_keys(self.root)
        except (ValueError, OSError, RecursionError) as exc:
            archive.index_error = RollStoreError("read", "unloaded.json", exc)
            hidden = set()

        ordered = []
        for path in self.directory.glob("*/roll.json"):
            key = path.parent.name
            try:
                ordered.append((path.stat().st_mtime_ns, key))
            except OSError as exc:
                archive.failures.append(RollStoreError("inspect", key, exc))
        for _, key in sorted(ordered, reverse=True):
            try:
                roll = self.load(key)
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

    def write_proof(self, key: str, index: int, data: bytes) -> str:
        """Return the checksum of the bytes published for this frame."""
        try:
            atomic(self.proof_path(key, index), data)
        except (OSError, ValueError) as exc:
            raise RollStoreError("write proof", key, exc) from exc
        return hashlib.sha256(data).hexdigest()

    def prepare_retry(self, roll: Mapping[str, Any], index: int, data: bytes) -> RollData:
        roll = validate_roll(roll, roll.get("key", ""))
        frame = roll["frames"][index].copy()
        if "error" not in frame:
            raise ValueError("Frame already has a proof")
        frame["proof_sha256"] = self.write_proof(roll["key"], index, data)
        del frame["error"]
        return with_frame_updates(roll, {index: frame})

    def set_unloaded(self, key: str, hidden: bool) -> None:
        try:
            safelight_archive.set_unloaded(self.root, key, hidden)
        except (OSError, ValueError, RecursionError) as exc:
            raise RollStoreError("set visibility", key, exc) from exc

    def delete_unloaded(self, roll: RollData) -> None:
        key = roll["key"]
        try:
            safelight_archive.delete_unloaded(self.root, key, dict(roll))
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            raise RollStoreError("delete", key, exc) from exc
