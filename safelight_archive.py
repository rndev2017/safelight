"""Archive visibility is independent of roll data and source files."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile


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


@dataclass(frozen=True)
class ProofProgress:
    done: int
    total: int
    cover: Path | None = None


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
