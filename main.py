import csv
import json
import os
import platform
import sys
import time
from datetime import datetime
from pathlib import Path

from audio import AUDIO_FORMAT_INT16, list_input_devices
from camera import detect_camera_indices
from evrng import EvRNG

CONFIG_DIRECTORY = Path(__file__).resolve().parent / "configs"
LOG_DIRECTORY = Path(__file__).resolve().parent / "logs"
LOG_FIELDS = (
    "timestamp",
    "event",
    "source",
    "sequence",
    "value",
    "value_hex",
    "bit_width",
    "ones_count",
    "process_cpu_percent_of_one_core",
    "logical_cpu_count",
    "audio_device_index",
    "camera_index",
    "audio_format",
    "audio_samplerate",
    "buffer_size",
    "platform",
    "python_version",
)
SYSTEM_PLATFORM = platform.platform()
LOGICAL_CPU_COUNT = os.cpu_count()
PYTHON_VERSION = platform.python_version()

initialised = False
running = False
rng = None
current_device_options = None
output_log_file = None
output_log_writer = None
output_log_path = None
output_log_sequence = 0
last_cpu_sample = None

def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")

def log_rng_value(value, source):
    global output_log_sequence, last_cpu_sample

    if output_log_writer is None:
        return
    if current_device_options is None:
        raise RuntimeError("Device options are unavailable for RNG output metadata")

    wall_time = time.perf_counter()
    process_time = time.process_time()
    cpu_percent = ""
    if last_cpu_sample is not None:
        previous_wall_time, previous_process_time = last_cpu_sample
        elapsed = wall_time - previous_wall_time
        if elapsed > 0:
            cpu_percent = round(
                (process_time - previous_process_time) / elapsed * 100,
                2
            )
    last_cpu_sample = (wall_time, process_time)

    value = int(value)
    unsigned_value = value & ((1 << 64) - 1)
    output_log_sequence += 1
    output_log_writer.writerow({
        "timestamp": timestamp(),
        "event": "rng_value",
        "source": source,
        "sequence": output_log_sequence,
        "value": value,
        "value_hex": f"0x{unsigned_value:016x}",
        "bit_width": 64,
        "ones_count": bin(unsigned_value).count("1"),
        "process_cpu_percent_of_one_core": cpu_percent,
        "logical_cpu_count": LOGICAL_CPU_COUNT,
        "audio_device_index": current_device_options["audio_device_index"],
        "camera_index": current_device_options["camera_index"],
        "audio_format": "paInt16",
        "audio_samplerate": 48000,
        "buffer_size": 1024,
        "platform": SYSTEM_PLATFORM,
        "python_version": PYTHON_VERSION,
    })
    output_log_file.flush()

def log_capture_event(event):
    global last_cpu_sample

    if output_log_writer is None:
        return
    if current_device_options is None:
        raise RuntimeError("Device options are unavailable for capture metadata")

    output_log_writer.writerow({
        "timestamp": timestamp(),
        "event": event,
        "source": "capture",
        "logical_cpu_count": LOGICAL_CPU_COUNT,
        "audio_device_index": current_device_options["audio_device_index"],
        "camera_index": current_device_options["camera_index"],
        "audio_format": "paInt16",
        "audio_samplerate": 48000,
        "buffer_size": 1024,
        "platform": SYSTEM_PLATFORM,
        "python_version": PYTHON_VERSION,
    })
    output_log_file.flush()

    if event in ("capture_started", "capture_active"):
        last_cpu_sample = (time.perf_counter(), time.process_time())
    elif event == "capture_stopped":
        last_cpu_sample = None

def close_output_log():
    global output_log_file, output_log_writer, output_log_path, last_cpu_sample

    if output_log_file is None:
        return
    try:
        output_log_file.flush()
    finally:
        try:
            output_log_file.close()
        finally:
            output_log_file = None
            output_log_writer = None
            output_log_path = None
            last_cpu_sample = None

def toggle_output_log():
    global output_log_file, output_log_writer, output_log_path
    global output_log_sequence, last_cpu_sample

    if output_log_file is not None:
        path = output_log_path
        close_output_log()
        print(f"Stopped RNG output log: {path}")
        return

    LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    filename = f"rng_output_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.csv"
    path = LOG_DIRECTORY / filename
    log_file = path.open("x", newline="", encoding="utf-8")
    writer = csv.DictWriter(log_file, fieldnames=LOG_FIELDS)
    try:
        writer.writeheader()
        log_file.flush()
    except Exception:
        log_file.close()
        raise

    output_log_file = log_file
    output_log_writer = writer
    output_log_path = path
    output_log_sequence = 0
    last_cpu_sample = None
    if running:
        log_capture_event("capture_active")
    print(f"RNG output log: {path}")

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
    except Exception:
        running = False
        raise
    running = True
    globals()["rng"] = rng
    log_capture_event("capture_started")
    return rng

def stop(rng):
    global running

    if not running:
        print("Capture not running. Nothing to stop.", file=sys.stderr, flush=True)
        return
    print("Stopping capture...", file=sys.stderr, flush=True)
    rng.stop()
    running = False
    log_capture_event("capture_stopped")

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
            if running:
                running = False
                log_capture_event("capture_stopped")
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
        log_rng_value(value, "request")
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
        value = get_next_value(rng)
        print(f"Value {i + 1}: {value}", flush=True)
        log_rng_value(value, "test")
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
        "9": ("Toggle RNG output logging", lambda: toggle_output_log()),
    }

    try:
        while True:
            print("\nPeripheRNG menu:")
            for key, (label, _) in menu.items():
                if key == "9":
                    label = (
                        "Stop RNG output logging"
                        if output_log_file is not None
                        else "Start RNG output logging"
                    )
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
        try:
            if initialised:
                free(rng)
        finally:
            close_output_log()

if __name__ == "__main__":
    main()