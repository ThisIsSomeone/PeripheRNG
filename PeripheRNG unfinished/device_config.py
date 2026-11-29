import json
import sys
from pathlib import Path

from audio import list_input_devices
from camera import detect_camera_indices
from evrng import validate_capture_sources


def select_device(label, devices):
    print(f"\nAvailable {label} devices:")
    for index, name in devices:
        print(f"  [{index}] {name}")

    valid_indexes = {index for index, _ in devices}
    default_index = devices[0][0]
    while True:
        selection = input(
            f"Select {label} index [{default_index}]: "
        ).strip()
        if not selection:
            return default_index

        try:
            index = int(selection)
        except ValueError:
            print("Enter one of the listed numeric indexes.")
            continue

        if index in valid_indexes:
            return index
        print("That index is not in the detected device list.")


def select_device_options(use_audio=True, use_video=True, existing_options=None):
    validate_capture_sources(use_audio, use_video)

    existing_options = existing_options or {}
    audio_device_index = None
    camera_index = None

    if use_audio:
        audio_device_index = existing_options.get("audio_device_index")
        if audio_device_index is None:
            print("Detecting audio input devices...", file=sys.stderr, flush=True)
            audio_devices = list_input_devices()
            if not audio_devices:
                raise RuntimeError("No audio input devices were detected")
            audio_device_index = select_device("audio input", audio_devices)

    if use_video:
        camera_index = existing_options.get("camera_index")
        if camera_index is None:
            print(
                "Scanning camera indexes 0-4 "
                "(up to 2 seconds per index)",
                file=sys.stderr,
                flush=True
            )
            camera_indexes = detect_camera_indices()
            if not camera_indexes:
                raise RuntimeError(
                    "No cameras were detected at indexes 0-4. "
                    "Check camera permissions, or increase the scan range in "
                    "camera.detect_camera_indices."
                )
            camera_devices = [
                (index, f"Camera index {index}")
                for index in camera_indexes
            ]
            camera_index = select_device("camera", camera_devices)

    return {
        "audio_device_index": audio_device_index,
        "camera_index": camera_index,
    }


def validate_device_options(options):
    if not isinstance(options, dict):
        raise ValueError("Config must contain a JSON object")

    validated = {}
    for key in ("audio_device_index", "camera_index"):
        value = options.get(key)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(
                f"Config field '{key}' must be null or a non-negative integer"
            )
        validated[key] = value
    if all(value is None for value in validated.values()):
        raise ValueError("Config must include at least one device")
    return validated


def config_path(config_directory, name):
    name = name.strip()
    if name.lower().endswith(".json"):
        name = name[:-5]
    if (
        not name
        or name in {".", ".."}
        or any(character in name for character in '<>:"/\\|?*')
    ):
        raise ValueError("Enter a valid config name without a path")
    return config_directory / f"{name}.json"


def save_config(config_directory, options):
    name = input("Config file name (without .json): ")
    path = config_path(config_directory, name)
    if path.exists():
        overwrite = input(
            f"{path.name} already exists. Overwrite? [y/N]: "
        ).strip().lower()
        if overwrite != "y":
            print("Config save cancelled.")
            return

    config_directory.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(options, indent=2) + "\n", encoding="utf-8")
    print(f"Saved device config to {path}")


def load_config(config_directory, name):
    path = config_path(config_directory, name)
    with path.open(encoding="utf-8") as config_file:
        return validate_device_options(json.load(config_file))
