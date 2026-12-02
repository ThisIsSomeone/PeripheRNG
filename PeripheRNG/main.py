# Testing environment for the PeripheRNG
# an attempted TRNG that works with audio and video peripherals as its source of entropy
# Due to a mix of a smart use of buffers, chaotic randomization and hashing we attempted to make a TRNG that is
# quite light to the system, relatively effective for low risk security applications
# by Alette Farzad, Sam Hoijtema and Lianne van den Bosch

import sys
import time
from pathlib import Path

# own libraries / helpers
from device_config import (
    load_config as load_config_file,
    save_config as save_config_file,
    select_device_options,
    validate_device_options,
)
from evrng import EvRNG, validate_capture_sources
from logging import RngOutputLogger
from nist_output import numbered_filename, prompt_count, prompt_filename, write_values

CONFIG_DIRECTORY = Path(__file__).resolve().parent / "configs"
LOG_DIRECTORY = Path(__file__).resolve().parent / "logs"

# state variables to ensure we dont run an uninitalised rng
initialised = False
running = False

rng = None
current_device_options = None
active_capture_sources = None
rng_logger = RngOutputLogger(LOG_DIRECTORY)

def sync_rng_logger_state(rng_obj=None):
    rng_logger.set_capture_state(rng_obj, running, active_capture_sources)

def start(rng, use_audio=True, use_video=True):
    global running, active_capture_sources

    validate_capture_sources(use_audio, use_video)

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

    try:
        rng.start(use_audio=use_audio, use_video=use_video)
    except Exception:
        running = False
        active_capture_sources = None
        sync_rng_logger_state(rng)
        raise
    running = True
    active_capture_sources = requested_sources
    sync_rng_logger_state(rng)
    rng_logger.reset_health_watcher()
    globals()["rng"] = rng
    rng_logger.log_capture_event("capture_started")
    return rng

def stop(rng):
    global running, active_capture_sources

    if not running:
        print("Capture not running. Nothing to stop.", file=sys.stderr, flush=True)
        return
    rng.stop()
    running = False
    try:
        sync_rng_logger_state(rng)
        rng_logger.log_capture_event("capture_stopped")
    finally:
        active_capture_sources = None
        sync_rng_logger_state(rng)

def save_config():
    options = current_device_options
    if options is None:
        options = select_device_options()
    save_config_file(CONFIG_DIRECTORY, options)

def init_from_file(rng):
    name = input("Config name (without .json): ")
    device_options = load_config_file(CONFIG_DIRECTORY, name)
    return init(
        rng,
        device_options,
        use_audio=device_options["audio_device_index"] is not None,
        use_video=device_options["camera_index"] is not None
    )

def init(rng, device_options=None, use_audio=True, use_video=True):
    global initialised, running, current_device_options

    validate_capture_sources(use_audio, use_video)
    if device_options is not None:
        device_options = validate_device_options(device_options)

    if running:
        stop(rng)
    if initialised:
        free(rng)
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
                        audio_samplerate=48000, # In theory could samplerate be a mode of attack?
                        audio_device_index=device_options["audio_device_index"],
                        camera_index=device_options["camera_index"],
                        use_audio=use_audio,
                        use_video=use_video)
        initialised = True
        current_device_options = device_options
        sync_rng_logger_state(new_rng)
        globals()["rng"] = new_rng
        return new_rng
    except Exception:
        if new_rng is not None:
            new_rng.free()
        initialised = False
        running = False
        sync_rng_logger_state(None)
        globals()["rng"] = None
        raise

def free(rng):
    global initialised, running, active_capture_sources

    if not initialised:
        print("Devices not initialised. Nothing to free.", file=sys.stderr, flush=True)
        sync_rng_logger_state(rng)
        return
    try:
        rng.free()
        if running:
            running = False
            sync_rng_logger_state(rng)
            rng_logger.log_capture_event("capture_stopped")
    finally:
        initialised = False
        running = False
        active_capture_sources = None
        sync_rng_logger_state(rng)
        globals()["rng"] = None

def get_next_value(rng):
    while rng.nstored == 0:
        if not rng.running:
            rng.getint64()
            raise RuntimeError("Capture stopped before a random value was available")
        time.sleep(0.01)
    return rng.getint64()

# Request as many random values as we want. First 1024 are taken out of buffer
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

    count = prompt_count(1_000_000, "Number of values")
    filename = prompt_filename("nistfile.bin")

    # Ensure capture is running
    if not running:
        rng = start(rng)

    # Create output file
    try:
        with open(filename, "wb") as outfile:
            start_time = time.time()
            write_values(
                rng,
                outfile,
                count,
                lambda unsigned_n: rng_logger.log_rng_value(unsigned_n, "nist"),
                lambda: (
                    rng_logger.poll_health_if_due()
                    if active_capture_sources is not None
                    else None
                ),
            )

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

    count = prompt_count(1_000_000, "Number of values per nistfile")
    filename = prompt_filename("nistfile.bin")

    # Ensure capture is running
    if not running:
        rng = start(rng)

    start_time = time.time()

    # Create output files
    for file_i in range(10):
        try:
            current_filename = numbered_filename(filename, file_i)
            with open(current_filename, "wb") as outfile:
                write_values(
                    rng,
                    outfile,
                    count,
                    (
                        lambda unsigned_n: rng_logger.log_rng_value(unsigned_n, "nist")
                        if file_i == 0
                        else None
                    ),
                    lambda: (
                        rng_logger.poll_health_if_due()
                        if active_capture_sources is not None
                        else None
                    ),
                )

        except (OSError, OverflowError, ValueError, RuntimeError) as error:
            print(f"Error writing output file: {error}")
            return

    elapsed = time.time() - start_time

    print(
        f"Generated and wrote 10x{count} 64-bit values "
        f"({10 * count * 8:,} bytes) in {elapsed:.2f} seconds."
    )

# basic debugger test, kind of outdated but kept for archival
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
        "13": ("Create 10 NIST-compatible files", lambda: write_10_nist_compatible(rng))
    }

    try:
        sync_rng_logger_state(rng)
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