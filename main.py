import json
import sys
import time
from pathlib import Path

from audio import AUDIO_FORMAT_INT16, list_input_devices
from camera import detect_camera_indices
from evrng import EvRNG

CONFIG_DIRECTORY = Path(__file__).resolve().parent / "configs"

initialised = False
running = False
rng = None
current_device_options = None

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

def start(rng):
    global running

    if running:
        print("Capture already running.", file=sys.stderr, flush=True)
        return rng

    if not initialised:
        print("Devices not initialised. Initialising...", file=sys.stderr, flush=True)
        rng = init(rng)

    print("Starting capture...", file=sys.stderr, flush=True)
    try:
        rng.start()
        running = True
        globals()["rng"] = rng
        return rng
    except Exception:
        running = False
        raise

def stop(rng):
    global running

    if not running:
        print("Capture not running. Nothing to stop.", file=sys.stderr, flush=True)
        return
    print("Stopping capture...", file=sys.stderr, flush=True)
    rng.stop()
    running = False

def select_device_options():
    print("Detecting audio input devices...", file=sys.stderr, flush=True)
    audio_devices = list_input_devices()
    if not audio_devices:
        raise RuntimeError("No audio input devices were detected")
    audio_device_index = select_device("audio input", audio_devices)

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
        if type(value) is not int or value < 0:
            raise ValueError(f"Config field '{key}' must be a non-negative integer")
        validated[key] = value
    return validated

def config_path(name):
    name = name.strip()
    if name.lower().endswith(".json"):
        name = name[:-5]
    if (
        not name
        or name in {".", ".."}
        or any(character in name for character in '<>:"/\\|?*')
    ):
        raise ValueError("Enter a valid config name without a path")
    return CONFIG_DIRECTORY / f"{name}.json"

def save_config():
    options = current_device_options
    if options is None:
        options = select_device_options()

    name = input("Config file name (without .json): ")
    path = config_path(name)
    if path.exists():
        overwrite = input(
            f"{path.name} already exists. Overwrite? [y/N]: "
        ).strip().lower()
        if overwrite != "y":
            print("Config save cancelled.")
            return

    CONFIG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(options, indent=2) + "\n", encoding="utf-8")
    print(f"Saved device config to {path}")

def load_config(name):
    path = config_path(name)
    with path.open(encoding="utf-8") as config_file:
        return validate_device_options(json.load(config_file))

def init_from_file(rng):
    name = input("Config name (without .json): ")
    return init(rng, load_config(name))

def init(rng, device_options=None):
    global initialised, running, current_device_options

    if device_options is not None:
        device_options = validate_device_options(device_options)

    if running:
        print("Capture already running. Stopping...", file=sys.stderr, flush=True)
        stop(rng)
    if initialised:
        print("Devices already initialised. Re-initialising...", file=sys.stderr, flush=True)
        free(rng)

    new_rng = None
    try:
        if device_options is None:
            device_options = select_device_options()

        print(
            f"Selected audio index {device_options['audio_device_index']} and "
            f"camera index {device_options['camera_index']}",
            file=sys.stderr,
            flush=True
        )
        new_rng = EvRNG(buffer_size=1024,
                        audio_format=AUDIO_FORMAT_INT16,
                        audio_samplerate=48000,
                        audio_device_index=device_options["audio_device_index"],
                        camera_index=device_options["camera_index"])
        initialised = True
        current_device_options = device_options
        globals()["rng"] = new_rng
        return new_rng
    except Exception:
        if new_rng is not None:
            new_rng.free()
        initialised = False
        running = False
        globals()["rng"] = None
        raise

def free(rng):
    global initialised, running

    if not initialised:
        print("Devices not initialised. Nothing to free.", file=sys.stderr, flush=True)
        return
    try:
        if running:
            print("Capture running. Stopping...", file=sys.stderr, flush=True)
        print("Releasing devices...", file=sys.stderr, flush=True)
    finally:
        try:
            rng.free()
        finally:
            initialised = False
            running = False
            globals()["rng"] = None

def get_next_value(rng):
    while rng.nstored == 0:
        if not rng.running:
            rng.getint64()
            raise RuntimeError("Capture stopped before a random value was available")
        time.sleep(0.01)
    return rng.getint64()

def request_values(rng, count):
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        raise ValueError("count must be a positive integer")

    if not running:
        print("Capture not running. Starting...", file=sys.stderr, flush=True)
        rng = start(rng)

    print(f"Requesting {count} random values...", file=sys.stderr, flush=True)
    values = []
    for index in range(count):
        value = get_next_value(rng)
        values.append(value)
        print(f"Value {index + 1}: {value}", flush=True)
    print(
        f"Received {len(values)} requested values.",
        file=sys.stderr,
        flush=True
    )
    return values

def test(rng):
    if not running:
        print("Capture not running. Starting...", file=sys.stderr, flush=True)
        rng = start(rng)
    for i in range(10):
        print(f"Value {i + 1}: {get_next_value(rng)}", flush=True)
        time.sleep(1)


def main():
    global rng

    menu = {
        "1": ("Initialize devices", lambda: init(rng)),
        "2": ("Start capture", lambda: start(rng)),
        "3": ("Stop capture", lambda: stop(rng)),
        "4": ("Free devices", lambda: free(rng)),
        "5": ("Request random values", None),
        "6": ("Run 10-value test", lambda: test(rng)),
        "7": ("Save device config", lambda: save_config()),
        "8": ("Initialize from config file", lambda: init_from_file(rng)),
    }

    try:
        while True:
            print("\nPeripheRNG menu:")
            for key, (label, _) in menu.items():
                print(f"  [{key}] {label}")
            print("  [q] Quit")

            try:
                choice = input("Choose: ").strip().lower()
                if choice == "q":
                    print("\nExiting.")
                    return
                if choice not in menu:
                    print("Unknown menu choice.")
                    continue

                if choice == "5":
                    while True:
                        try:
                            count = int(input("Number of values: ").strip())
                            if count <= 0:
                                raise ValueError
                            break
                        except ValueError:
                            print("Enter a positive integer.")
                    request_values(rng, count)
                else:
                    rng = menu[choice][1]() or rng
            except (KeyboardInterrupt, EOFError):
                print("\nExiting.")
                return
            except Exception as error:
                print(f"Error: {error}", file=sys.stderr, flush=True)
    finally:
        if initialised:
            free(rng)

if __name__ == "__main__":
    main()