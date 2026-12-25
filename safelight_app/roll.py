"""The on-disk Safelight roll format. Frame indices always refer to the original scan order."""

from typing import Any, Literal, NotRequired, TypedDict, cast

from .print_settings import validate_settings

type Status = Literal["", "keep", "reject"]


class FrameData(TypedDict):
    asset: dict
    config: dict
    status: Status
    note: str
    history: list[dict]
    error: NotRequired[str]
    proof_sha256: NotRequired[str]
    preview_sha256: NotRequired[str]
    proof_failed: NotRequired[bool]


class RollData(TypedDict):
    key: str
    folder: str
    title: str
    film: str
    camera: str
    bw: bool
    date: NotRequired[str]
    lens: NotRequired[str]
    notes: NotRequired[str]
    crop: NotRequired[bool]
    cursor: int
    frames: list[FrameData]


def latest_settings(frame: FrameData) -> dict:
    return frame["history"][-1]["settings"]


def _check_version(version: dict) -> None:
    if not isinstance(version, dict) or not isinstance(version.get("name"), str):
        raise ValueError("Invalid print version")
    validate_settings(version.get("settings"))


def _check_frame(row: dict) -> None:
    if not isinstance(row, dict) or not isinstance(row.get("config"), dict):
        raise ValueError("Invalid frame configuration")
    asset = row.get("asset")
    if not isinstance(asset, dict) or not all(isinstance(asset.get(k), str) and asset[k] for k in ("path", "name", "hash")):
        raise ValueError("Invalid source scan")
    if row.get("status") not in ("", "keep", "reject") or not isinstance(row.get("note"), str):
        raise ValueError("Invalid review data")
    if not isinstance(row.get("error", ""), str) or not isinstance(row.get("proof_sha256", ""), str):
        raise ValueError("Invalid proof metadata")
    if "preview_sha256" in row:
        digest = row["preview_sha256"]
        if not isinstance(digest, str) or len(digest) != 64 or "proof_sha256" in row or "error" in row:
            raise ValueError("Invalid preview metadata")
    if "proof_failed" in row and ("preview_sha256" not in row or not isinstance(row["proof_failed"], bool)):
        raise ValueError("Invalid pending proof")
    history = row.get("history")
    if not isinstance(history, list) or not history:
        raise ValueError("Missing print history")
    for version in history:
        _check_version(version)


def validate_roll(data: Any, expected_key: str) -> RollData:
    """Check the fields Safelight reads without discarding unknown keys or decoding NegPy settings."""
    if not isinstance(data, dict) or data.get("key") != expected_key:
        raise ValueError("Roll key does not match its directory")
    if not all(isinstance(data.get(k), str) for k in ("title", "folder", "camera", "film")) or not isinstance(data.get("bw"), bool):
        raise ValueError("Invalid roll metadata")
    if not all(isinstance(data.get(k, ""), str) for k in ("date", "lens", "notes")):
        raise ValueError("Invalid roll details")
    frames = data.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("Missing frames")
    if type(data.get("cursor")) is not int or not 0 <= data["cursor"] < len(frames):
        raise ValueError("Invalid review position")
    for row in frames:
        _check_frame(row)
    return cast(RollData, data)


def with_frame_updates(roll: RollData, changes: dict[int, FrameData], *, cursor: int | None = None) -> RollData:
    """Replace complete rows. Unchanged history and configuration remain shared."""
    result = roll.copy()
    result["frames"] = roll["frames"].copy()
    for index, row in changes.items():
        if not 0 <= index < len(result["frames"]):
            raise IndexError(index)
        replacement = row.copy()
        replacement["history"] = row["history"].copy()
        result["frames"][index] = replacement
    if cursor is not None:
        result["cursor"] = cursor
    return result
