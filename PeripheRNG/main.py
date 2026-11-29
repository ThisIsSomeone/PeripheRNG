import json
import sys
import time
import threading
from pathlib import Path

from audio import list_input_devices
from camera import detect_camera_indices
from evrng import EvRNG
from logging import RngOutputLogger

CONFIG_DIRECTORY = Path(__file__).resolve().parent / "configs"
LOG_DIRECTORY = Path(__file__).resolve().parent / "logs"
initialised = False
running = False
rng = None
current_device_options = None
active_capture_sources = None
rng_logger = RngOutputLogger(LOG_DIRECTORY)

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

def start(rng, use_audio=True, use_video=True):
    global running, active_capture_sources

    if not isinstance(use_audio, bool) or not isinstance(use_video, bool):
        raise ValueError("Capture source selections must be booleans")
    if not use_audio and not use_video:
        raise ValueError("At least one capture source must be enabled")

    requested_sources = {"audio": use_audio, "video": use_video}
    if running:
        if active_capture_sources == requested_sources:
            print("Capture already running.", file=sys.stderr, flush=True)
            return rng
        stop(rng)

    available_sources = {
        "audio": (
            current_device_options is not None
            and current_device_options["audio_device_index"] is not None
        ),
        "video": (
            current_device_options is not None
            and current_device_options["camera_index"] is not None
        ),
    }
    missing_requested_source = (
        (use_audio and not available_sources["audio"])
        or (use_video and not available_sources["video"])
    )
    if not initialised or missing_requested_source:
        rng = init(
            rng,
            current_device_options,
            use_audio=use_audio,
            use_video=use_video
        )

    print("Starting capture...", file=sys.stderr, flush=True)
    try:
        rng.start(use_audio=use_audio, use_video=use_video)
    except Exception:
        running = False
        active_capture_sources = None
        rng_logger.set_capture_state(rng, running, active_capture_sources)
        raise
    running = True
    active_capture_sources = requested_sources
    rng_logger.set_capture_state(rng, running, active_capture_sources)
    rng_logger.reset_health_watcher()
    globals()["rng"] = rng
    rng_logger.log_capture_event("capture_started")
    return rng

def stop(rng):
    global running, active_capture_sources

    if not running:
        print("Capture not running. Nothing to stop.", file=sys.stderr, flush=True)
        return
    print("Stopping capture...", file=sys.stderr, flush=True)
    rng.stop()
    running = False
    try:
        rng_logger.set_capture_state(rng, running, active_capture_sources)
        rng_logger.log_capture_event("capture_stopped")
    finally:
        active_capture_sources = None
        rng_logger.set_capture_state(rng, running, active_capture_sources)

def select_device_options(use_audio=True, use_video=True, existing_options=None):
    if not use_audio and not use_video:
        raise ValueError("At least one capture source must be enabled")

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
    device_options = load_config(name)
    return init(
        rng,
        device_options,
        use_audio=device_options["audio_device_index"] is not None,
        use_video=device_options["camera_index"] is not None
    )

def init(rng, device_options=None, use_audio=True, use_video=True):
    global initialised, running, current_device_options

    if not isinstance(use_audio, bool) or not isinstance(use_video, bool):
        raise ValueError("Capture source selections must be booleans")
    if not use_audio and not use_video:
        raise ValueError("At least one capture source must be enabled")
    if device_options is not None:
        device_options = validate_device_options(device_options)

    if running:
        stop(rng)
    if initialised:
        free(rng)
    print("Initializing selected capture sources...", file=sys.stderr, flush=True)

    new_rng = None
    try:
        device_options = select_device_options(
            use_audio,
            use_video,
            device_options
        )
        selected_devices = []
        if use_audio:
            selected_devices.append(
                f"audio index {device_options['audio_device_index']}"
            )
        if use_video:
            selected_devices.append(f"camera index {device_options['camera_index']}")
        print(
            f"Selected {' and '.join(selected_devices)}",
            file=sys.stderr,
            flush=True
        )
        new_rng = EvRNG(buffer_size=1024,
                        # audio_format=AUDIO_FORMAT_INT16,
                        audio_samplerate=48000,
                        audio_device_index=device_options["audio_device_index"],
                        camera_index=device_options["camera_index"],
                        use_audio=use_audio,
                        use_video=use_video)
        initialised = True
        current_device_options = device_options
        rng_logger.set_capture_state(new_rng, running, active_capture_sources)
        globals()["rng"] = new_rng
        return new_rng
    except Exception:
        if new_rng is not None:
            new_rng.free()
        initialised = False
        running = False
        rng_logger.set_capture_state(None, running, active_capture_sources)
        globals()["rng"] = None
        raise

def free(rng):
    global initialised, running, active_capture_sources

    if not initialised:
        print("Devices not initialised. Nothing to free.", file=sys.stderr, flush=True)
        rng_logger.set_capture_state(rng, running, active_capture_sources)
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
                rng_logger.set_capture_state(rng, running, active_capture_sources)
                rng_logger.log_capture_event("capture_stopped")
        finally:
            initialised = False
            running = False
            active_capture_sources = None
            rng_logger.set_capture_state(rng, running, active_capture_sources)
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
        rng = start(rng)

    print(f"Requesting {count} random values...", file=sys.stderr, flush=True)

    for index in range(count):
        value = get_next_value(rng)

        print(f"Value {index + 1}: {value}", flush=True)
        rng_logger.log_rng_value(value, "request")
        if active_capture_sources is not None:
            rng_logger.poll_health_if_due()

    print(
        f"Received {count} requested values.",
        file=sys.stderr,
        flush=True
    )


def write_nist_compatible(rng):
    if not running:
        rng = start(rng)

    count = 1_000_000
    filename = "nistfile.bin"

    # Get number of values
    while True:
        try:
            in_count = input(
                f"Number of values (default {count}): "
            ).strip()

            if in_count:
                count = int(in_count)

            if count <= 0:
                raise ValueError

            break
        except ValueError:
            print("Enter a positive integer.")

    # Get output filename
    while True:
        inputstr = input(
            f"File to write to (default {filename}): "
        ).strip()

        if not inputstr:
            break

        if Path(inputstr).name in ("", ".", ".."):
            print("Invalid file name.")
            continue

        filename = inputstr
        break

    # Ensure capture is running
    if not running:
        rng = start(rng)

    # Create output file
    try:
        with open(filename, "wb") as outfile:
            start_time = time.time()

            i = 0
            while i < count:
                n = rng.getint64(verbose=False)

                if n is None:
                    if not rng.running:
                        raise RuntimeError("Capture stopped before all requested values were generated")
                    time.sleep(0.005)
                    continue

                unsigned_n = int(n) & ((1 << 64) - 1)

                # Write one unsigned 64-bit integer (8 bytes)
                outfile.write(
                    unsigned_n.to_bytes(8, byteorder="big", signed=False)
                )

                # Log the same value to the CSV output log
                rng_logger.log_rng_value(unsigned_n, "nist")

                if active_capture_sources is not None:
                    rng_logger.poll_health_if_due()

                i += 1

    except (OSError, OverflowError, ValueError, RuntimeError) as error:
        print(f"Error writing output file: {error}")
        return

    elapsed = time.time() - start_time

    print(
        f"Generated and wrote {count} 64-bit values "
        f"({count * 8:,} bytes) in {elapsed:.2f} seconds."
    )

# Like write_nist_compatible, but 10 times (only calling the logger the first time)
def write_10_nist_compatible(rng):
    if not running:
        rng = start(rng)

    count = 1_000_000
    filename = "nistfile.bin"

    # Get number of values
    while True:
        try:
            in_count = input(
                f"Number of values per nistfile (default {count}): "
            ).strip()

            if in_count:
                count = int(in_count)

            if count <= 0:
                raise ValueError

            break
        except ValueError:
            print("Enter a positive integer.")

    # Get output filename
    while True:
        inputstr = input(
            f"File to write to (default {filename}): "
        ).strip()

        if not inputstr:
            break

        if Path(inputstr).name in ("", ".", ".."):
            print("Invalid file name.")
            continue

        filename = inputstr
        break

    # Ensure capture is running
    if not running:
        rng = start(rng)

    start_time = time.time()

    # Create output files
    for file_i in range(10):
        try:
            filename_parts = filename.split('.')
            current_filename = filename
            if len(filename_parts) > 1:
                current_filename = '.'.join(filename_parts[:-1]) + "_" + str(file_i) + "." + filename_parts[-1]

            with open(current_filename, "wb") as outfile:

                i = 0
                while i < count:
                    n = rng.getint64(verbose=False)

                    if n is None:
                        if not rng.running:
                            raise RuntimeError("Capture stopped before all requested values were generated")
                        time.sleep(0.005)
                        continue

                    unsigned_n = int(n) & ((1 << 64) - 1)

                    # Write one unsigned 64-bit integer (8 bytes)
                    outfile.write(
                        unsigned_n.to_bytes(8, byteorder="big", signed=False)
                    )

                    # Log the same value to the CSV output log
                    if file_i == 0:
                        rng_logger.log_rng_value(unsigned_n, "nist")

                    if active_capture_sources is not None:
                        rng_logger.poll_health_if_due()

                    i += 1

        except (OSError, OverflowError, ValueError, RuntimeError) as error:
            print(f"Error writing output file: {error}")
            return

    elapsed = time.time() - start_time

    print(
        f"Generated and wrote 10x{count} 64-bit values "
        f"({10 * count * 8:,} bytes) in {elapsed:.2f} seconds."
    )

def test(rng):
    if not running:
        rng = start(rng)
    for i in range(10):
        value = get_next_value(rng)
        print(f"Value {i + 1}: {value}", flush=True)
        rng_logger.log_rng_value(value, "test")
        time.sleep(1)


def main():
    global rng

    menu = {
        "1": ("Initialize devices", lambda: init(rng)),
        "2": ("Start capture (audio + video)", lambda: start(rng)),
        "3": ("Start capture (audio only)", lambda: start(rng, True, False)),
        "4": ("Start capture (video only)", lambda: start(rng, False, True)),
        "5": ("Stop capture", lambda: stop(rng)),
        "6": ("Free devices", lambda: free(rng)),
        "7": ("Request random values", None),
        "8": ("Run 10-value test", lambda: test(rng)),
        "9": ("Save device config", lambda: save_config()),
        "10": ("Initialize from config file", lambda: init_from_file(rng)),
        "11": ("Toggle RNG output logging", lambda: rng_logger.toggle_output_log()),
        "12": ("Create a NIST-compatible file", lambda: write_nist_compatible(rng)),
        "13": ("Create a NIST-compatible file", lambda: write_10_nist_compatible(rng))
    }

    try:
        rng_logger.set_capture_state(rng, running, active_capture_sources)
        rng_logger.start_monitoring()

        while True:
            print("\nPeripheRNG menu:")
            for key, (label, _) in menu.items():
                if key == "11":
                    label = (
                        "Stop RNG output logging"
                        if rng_logger.output_log_file is not None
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

                if choice == "7":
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
            rng_logger.close_output_log()
            rng_logger.stop_monitoring()

if __name__ == "__main__":
    main()