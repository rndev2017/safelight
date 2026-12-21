"""The on-disk Safelight roll format. Frame indices always refer to the original scan order."""

from typing import Any, Literal, NotRequired, TypedDict, cast

type Status = Literal["", "keep", "reject"]


class FrameData(TypedDict):
    asset: dict
    config: dict
    status: Status
    note: str
    history: list[dict]
    error: NotRequired[str]
    proof_sha256: NotRequired[str]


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
    settings = version.get("settings")
    if not isinstance(settings, dict) or type(settings.get("q")) is not int or settings["q"] not in range(4):
        raise ValueError("Invalid proof rotation")
    if not isinstance(settings.get("m"), bool) or not isinstance(settings.get("paper"), str):
        raise ValueError("Invalid proof settings")
    values = settings.get("values")
    if not isinstance(values, list) or len(values) != 5:
        raise ValueError("Invalid print values")
    if not all(type(v) in (int, float) for v in [*values, settings.get("sharp"), settings.get("vignette"), settings.get("glow")]):
        raise ValueError("Invalid print adjustment")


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
