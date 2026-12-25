"""Archive visibility is independent of roll data and source files."""

import hashlib
import json
import os
import re
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp

from safelight_app.print_settings import crop_proof_digest, validate_settings


def unloaded_keys(root: Path) -> set[str]:
    index = root / "unloaded.json"
    if not index.exists():
        return set()
    keys = json.loads(index.read_text(encoding="utf-8"))
    if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
        raise ValueError(index)
    return {str(key) for key in keys}


def set_unloaded(root: Path, key: str, unloaded: bool) -> None:
    keys = unloaded_keys(root)
    if unloaded:
        keys.add(key)
    else:
        keys.discard(key)
    with NamedTemporaryFile(dir=root, delete=False) as temp:
        path = Path(temp.name)
        try:
            temp.write(json.dumps(sorted(keys)).encode())
            temp.close()
            path.replace(root / "unloaded.json")
        finally:
            path.unlink(missing_ok=True)


def _private_file(directory: int, name: str):
    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(name)
    return os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory), "rb")


def crop_proof_name(index: int, digest: str) -> str:
    return f"{index}.crop-{digest}.jpg"


def _proofs(index: int, frame: dict) -> dict[str, str | None]:
    if "preview_sha256" in frame:
        proofs = {f"{index}.preview.jpg": frame["preview_sha256"]}
    else:
        proofs = {f"{index}.jpg": frame.get("proof_sha256")}
    for version in frame.get("history", ()):
        settings = version["settings"]
        digest = crop_proof_digest(settings)
        if digest is not None:
            validate_settings(settings)
            proofs[crop_proof_name(index, digest)] = digest
    return proofs


def _project_files(directory: int, roll: dict) -> list[str]:
    """Only the manifest and the proofs in the frame history belong to Safelight."""
    with _private_file(directory, "roll.json") as manifest:
        if json.load(manifest) != roll:
            raise ValueError("Roll changed")
        saved = os.fstat(manifest.fileno()).st_mtime_ns
    frames = roll.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("Missing frames")
    files = []
    for i, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise ValueError("Invalid frame")
        if "error" in frame:
            continue
        for name, digest in _proofs(i, frame).items():
            try:
                proof = _private_file(directory, name)
            except FileNotFoundError:
                continue
            with proof:
                if digest is not None or "proof_sha256" in frame:
                    if hashlib.file_digest(proof, "sha256").hexdigest() != digest:
                        raise ValueError(name)
                else:
                    # Legacy rolls record no checksum. Proofs precede the saved manifest.
                    if os.fstat(proof.fileno()).st_mtime_ns > saved or proof.read(3) != b"\xff\xd8\xff":
                        raise ValueError(name)
            files.append(name)
    return [*files, "roll.json"]


def delete_unloaded(root: Path, key: str, roll: dict) -> None:
    """Remove one confirmed, unloaded project. Never traverse the source or export folders."""
    if not re.fullmatch(r"[0-9a-f]{32}", key) or roll.get("key") != key or key not in unloaded_keys(root):
        raise ValueError(key)
    if root.is_symlink() or (root / "unloaded.json").is_symlink():
        raise ValueError(root)
    archive = root / "rolls"
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        parent = os.open(archive, flags)
        stack.callback(os.close, parent)
        directory = os.open(key, flags, dir_fd=parent)
        stack.callback(os.close, directory)
        files = _project_files(directory, roll)
        # Another import can use a proof as its source scan.
        targets = {str((archive / key / name).resolve()).casefold() for name in files}
        for manifest in archive.glob("*/roll.json"):
            data = json.loads(manifest.read_bytes())
            for frame in data["frames"]:
                if str(Path(frame["asset"]["path"]).resolve()).casefold() in targets:
                    raise ValueError("A scan uses this file")
        staging = Path(mkdtemp(dir=root, prefix=".deleting-"))
        moved = []
        try:
            for name in files:
                os.rename(name, staging / name, src_dir_fd=directory)
                moved.append(name)
            set_unloaded(root, key, False)
        except Exception:
            for name in reversed(moved):
                os.rename(staging / name, name, dst_dir_fd=directory)
            staging.rmdir()
            raise
        for name in moved:
            (staging / name).unlink()
        staging.rmdir()
        if not os.listdir(directory):
            os.rmdir(key, dir_fd=parent)


@dataclass(frozen=True)
class ProofProgress:
    done: int
    total: int
    cover: Path | None = None
    failed: int = 0
    previews: bool = False

    @property
    def proofs(self) -> int:
        return self.done - self.failed


@dataclass(frozen=True)
class PendingRoll:
    folder: Path
    count: int
    metadata: dict


def files_at(folder: Path) -> list[Path]:
    from negpy.services.assets.library import folder_image_paths

    return sorted(
        (Path(name) for name in folder_image_paths(str(folder)) if Path(name).is_file()),
        key=lambda p: [(1, int(s)) if s.isdigit() else (0, s.casefold()) for s in re.split(r"(\d+)", p.name)],
    )


def scan_subfolders(parent: Path) -> dict[Path, int]:
    """Start below the chosen folder. NegPy stops at each roll and skips export folders."""
    from negpy.services.assets.rolls import DEFAULT_DISCOVERY_FILTERS, discover_roll_folders, matches_discovery_filter

    result = {}
    for child in sorted(parent.iterdir()):
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        if matches_discovery_filter(child.name, DEFAULT_DISCOVERY_FILTERS):
            continue
        for path in discover_roll_folders(str(child), DEFAULT_DISCOVERY_FILTERS):
            folder = Path(path)
            if count := len(files_at(folder)):
                result[folder] = count
    return result
