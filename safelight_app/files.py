"""File revisions for local render inputs."""

from pathlib import Path
from typing import NamedTuple


class FileRevision(NamedTuple):
    device: int
    inode: int
    size: int
    modified_ns: int
    changed_ns: int


def file_revision(path: str | Path) -> FileRevision | None:
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return FileRevision(stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
