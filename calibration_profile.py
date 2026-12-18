import json
import math
import os
from pathlib import Path


PROFILE_VERSION = 1
PROFILE_DIRECTORY = Path(
    os.environ.get("APPDATA") or Path.home()
) / "IphoneAutomation"
LAST_PROFILE_PATH = PROFILE_DIRECTORY / "last_camera_calibration.json"


def _finite_number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number.")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be finite.") from error
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite.")
    return number


def validate_profile(profile):
    if not isinstance(profile, dict):
        raise ValueError("Calibration profile must be a JSON object.")
    version = profile.get("version")
    if isinstance(version, bool) or version != PROFILE_VERSION:
        raise ValueError("This calibration profile version is not supported.")

    camera_index = profile.get("camera_index")
    if isinstance(camera_index, bool) or not isinstance(camera_index, int):
        raise ValueError("Profile camera index must be an integer.")
    if camera_index < 0:
        raise ValueError("Profile camera index cannot be negative.")

    frame_size = profile.get("frame_size")
    if (
        not isinstance(frame_size, list)
        or len(frame_size) != 2
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value < 2
            for value in frame_size
        )
    ):
        raise ValueError("Profile frame size must contain two valid dimensions.")

    corners = profile.get("corners")
    if not isinstance(corners, list) or len(corners) != 4:
        raise ValueError("Profile must contain exactly four calibration corners.")
    validated_corners = []
    for corner in corners:
        if not isinstance(corner, list) or len(corner) != 2:
            raise ValueError("Each calibration corner must contain two values.")
        validated_corners.append(
            [
                _finite_number(corner[0], "Corner coordinate"),
                _finite_number(corner[1], "Corner coordinate"),
            ]
        )

    return {
        "version": PROFILE_VERSION,
        "camera_index": camera_index,
        "frame_size": frame_size,
        "corners": validated_corners,
        "offset_x": _finite_number(profile.get("offset_x", 0.0), "X offset"),
        "offset_y": _finite_number(profile.get("offset_y", 0.0), "Y offset"),
    }


def save_profile(profile, path):
    validated = validate_profile(profile)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as profile_file:
            json.dump(validated, profile_file, indent=2)
            profile_file.write("\n")
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()
    return target


def load_profile(path):
    with Path(path).open("r", encoding="utf-8") as profile_file:
        return validate_profile(json.load(profile_file))


def save_last_profile(profile):
    return save_profile(profile, LAST_PROFILE_PATH)


def load_last_profile():
    try:
        return load_profile(LAST_PROFILE_PATH)
    except FileNotFoundError:
        return None
