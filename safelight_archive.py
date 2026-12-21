"""Archive visibility is independent of roll data and source files."""

import json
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
