import csv
import json
import os
import platform
import sys
import time
import psutil
import threading
import queue
from datetime import datetime
from pathlib import Path

import cProfile
from audio import list_input_devices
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
    "value_bytes_hex",
    "bit_width",
    "ones_count",
    "process_cpu_percent_of_one_core",
    "process_memory_rss_bytes",
    "logical_cpu_count",
    "audio_used",
    "video_used",
    "audio_format",
    "audio_samplerate",
    "buffer_size",
    "platform",
    "python_version",
)
SYSTEM_PLATFORM = platform.platform()
LOGICAL_CPU_COUNT = os.cpu_count()
PYTHON_VERSION = platform.python_version()



LOG_SENTINEL = object()
LOG_BATCH_SIZE = 1000
LOG_FLUSH_INTERVAL_SEC = 0.5
log_queue: queue.Queue = queue.Queue()
log_writer_thread: threading.Thread | None = None

initialised = False
running = False
rng = None
current_device_options = None
active_capture_sources = None
output_log_file = None
output_log_writer = None
output_log_path = None
output_log_sequence = 0
last_cpu_sample = None
output_log_sequence = 0
last_cpu_sample = None
CPU_SAMPLE_INTERVAL_SEC = 0.25
last_cpu_percent = ""
process = psutil.Process(os.getpid())
STALL_THRESHOLD = 3
POLL_INTERVAL = 1.0

class SourceHealthWatcher:
    def __init__(self, threshold: int = STALL_THRESHOLD) -> None:
        self.threshold = threshold
        self._lock = threading.Lock()
        self.streaks = {"audio": 0, "video": 0}
        self.reported = {"audio": False, "video": False}

    def reset(self) -> None:
        with self._lock:
            self.streaks = {"audio": 0, "video": 0}
            self.reported = {"audio": False, "video": False}

    def _update_source(self, source: str, state: bool | None) -> None:
        # state is True (ok), False (unchanged/no new sample), or None (baseline set)
        if state is None:
            return
        if state:
            if self.reported[source]:
                print(
                    f"[INFO] {source.capitalize()} raw bytes changing again (recovered).",
                    file=sys.stderr,
                    flush=True,
                )
            self.streaks[source] = 0
            self.reported[source] = False
            return

        self.streaks[source] += 1
        if self.streaks[source] >= self.threshold and not self.reported[source]:
            self.reported[source] = True
            print(
                f"[ALERT] Observe-only: {source} raw bytes unchanged/stalled for "
                f"{self.streaks[source]} consecutive polls.",
                file=sys.stderr,
                flush=True,
            )

    def check(self, rng_obj, use_audio: bool, use_video: bool) -> None:
        if rng_obj is None or not getattr(rng_obj, "running", False):
            return
        with self._lock:
            if use_audio and getattr(rng_obj, "audio_poll", None) is not None:
                self._update_source("audio", rng_obj.audio_poll.changed())
            if use_video and getattr(rng_obj, "videostream", None) is not None:
                self._update_source("video", rng_obj.videostream.raw_frame_changed())

health_watcher = SourceHealthWatcher()
_monitor_stop = threading.Event()

POLL_INTERVAL = 1.0
_last_poll_time = 0.0
_poll_lock = threading.Lock()


def poll_health_if_due() -> None:
    global _last_poll_time
    if not running or rng is None or active_capture_sources is None:
        return
    now = time.monotonic()
    with _poll_lock:
        if now - _last_poll_time < POLL_INTERVAL:
            return
        _last_poll_time = now
    health_watcher.check(
        rng,
        active_capture_sources["audio"],
        active_capture_sources["video"],
    )


def _monitor_loop() -> None:
    while not _monitor_stop.wait(POLL_INTERVAL):
        poll_health_if_due()

def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")

def capture_log_fields():
    if active_capture_sources is None:
        raise RuntimeError("Capture source metadata is unavailable")

    use_audio = active_capture_sources["audio"]
    use_video = active_capture_sources["video"]
    return {
        "logical_cpu_count": LOGICAL_CPU_COUNT,
        "audio_used": str(use_audio).lower(),
        "video_used": str(use_video).lower(),
        "audio_format": "paInt16" if use_audio else "",
        "audio_samplerate": 48000 if use_audio else "",
        "buffer_size": 1024,
        "platform": SYSTEM_PLATFORM,
        "python_version": PYTHON_VERSION,
    }

def rng_value_bytes(value):
    unsigned_value = int(value) & ((1 << 64) - 1)
    return unsigned_value.to_bytes(8, byteorder="big", signed=False)


def _build_log_row(item, snap_fields, cpu_state):
    kind = item[0]
    last_cpu_sample, last_cpu_percent, last_rss_sample, last_rss_bytes = cpu_state

    if kind == "rng_value":
        _, ts, source, value, _, _ = item
        wall_time = time.perf_counter()
        process_time = time.process_time()

        if last_cpu_sample is None:
            last_cpu_sample = (wall_time, process_time)
            cpu_percent = ""
        else:
            prev_wall, prev_proc = last_cpu_sample
            elapsed = wall_time - prev_wall
            if elapsed >= CPU_SAMPLE_INTERVAL_SEC:
                cpu_percent = round((process_time - prev_proc) / elapsed * 100, 2)
                last_cpu_sample = (wall_time, process_time)
                last_cpu_percent = cpu_percent
            else:
                cpu_percent = last_cpu_percent

        if wall_time - last_rss_sample >= CPU_SAMPLE_INTERVAL_SEC:
            last_rss_bytes = process.memory_info().rss
            last_rss_sample = wall_time

        value = int(value)
        value_bytes = rng_value_bytes(value)
        unsigned_value = int.from_bytes(value_bytes, byteorder="big")

        cpu_state[:] = [last_cpu_sample, last_cpu_percent, last_rss_sample, last_rss_bytes]
        return {
            "timestamp": ts,
            "event": "rng_value",
            "source": source,
            "sequence": item[4],
            "value": value,
            "value_hex": f"0x{unsigned_value:016x}",
            "value_bytes_hex": value_bytes.hex(),
            "bit_width": 64,
            "ones_count": bin(unsigned_value).count("1"),
            "process_cpu_percent_of_one_core": cpu_percent,
            "process_memory_rss_bytes": last_rss_bytes,
            **snap_fields,
        }

    # kind == "capture_event"
    _, ts, event, snap_fields, reset_mode = item
    if reset_mode == "start":
        last_cpu_sample = (time.perf_counter(), time.process_time())
        last_cpu_percent = ""
    elif reset_mode == "stop":
        last_cpu_sample = None
        last_cpu_percent = ""
    if last_rss_bytes == "":
        last_rss_bytes = process.memory_info().rss
        last_rss_sample = time.perf_counter()

    cpu_state[:] = [last_cpu_sample, last_cpu_percent, last_rss_sample, last_rss_bytes]
    return {
        "timestamp": ts,
        "event": event,
        "source": "capture",
        "process_memory_rss_bytes": last_rss_bytes,
        **snap_fields,
    }


def _log_writer_loop(q, log_file, writer, initial_fields) -> None:
    snap_fields = initial_fields
    cpu_state = [None, "", 0.0, ""]
    pending = 0
    last_flush = time.monotonic()

    while True:
        timeout = max(0.05, LOG_FLUSH_INTERVAL_SEC - (time.monotonic() - last_flush))
        try:
            item = q.get(timeout=timeout)
        except queue.Empty:
            if pending > 0:
                log_file.flush()
                pending = 0
            last_flush = time.monotonic()
            continue

        if item is LOG_SENTINEL:
            q.task_done()
            while True:
                try:
                    rem = q.get_nowait()
                except queue.Empty:
                    break
                if rem is not LOG_SENTINEL:
                    if rem[0] == "capture_event" and rem[3] is not None:
                        snap_fields = rem[3]
                    elif rem[0] == "rng_value" and rem[5] is not None:
                        snap_fields = rem[5]
                    writer.writerow(_build_log_row(rem, snap_fields, cpu_state))
                q.task_done()
            break

        if item[0] == "capture_event" and item[3] is not None:
            snap_fields = item[3]
        elif item[0] == "rng_value" and item[5] is not None:
            snap_fields = item[5]

        row = _build_log_row(item, snap_fields, cpu_state)
        writer.writerow(row)
        pending += 1

        now = time.monotonic()
        if pending >= LOG_BATCH_SIZE or (now - last_flush) >= LOG_FLUSH_INTERVAL_SEC:
            log_file.flush()
            pending = 0
            last_flush = now

        q.task_done()

    try:
        log_file.flush()
    finally:
        log_file.close()


def log_rng_value(value, source):
    global output_log_sequence

    if output_log_writer is None or log_writer_thread is None:
        return

    output_log_sequence += 1
    fields = capture_log_fields() if active_capture_sources is not None else None
    log_queue.put((
        "rng_value",
        timestamp(),
        source,
        int(value),
        output_log_sequence,
        fields,
    ))


def log_capture_event(event):
    if output_log_writer is None or log_writer_thread is None:
        return

    reset_mode = None
    if event in ("capture_started", "capture_active"):
        reset_mode = "start"
    elif event == "capture_stopped":
        reset_mode = "stop"

    fields = capture_log_fields() if active_capture_sources is not None else None
    log_queue.put((
        "capture_event",
        timestamp(),
        event,
        fields,
        reset_mode,
    ))

def close_output_log():
    global output_log_file, output_log_writer, output_log_path, log_writer_thread
    global last_cpu_sample, last_cpu_percent

    thread = log_writer_thread
    f = output_log_file

    output_log_file = None
    output_log_writer = None
    output_log_path = None
    log_writer_thread = None
    last_cpu_sample = None
    last_cpu_percent = ""

    if thread is not None and thread.is_alive():
        log_queue.put(LOG_SENTINEL)
        thread.join(timeout=5.0)
    elif f is not None:
        try:
            f.flush()
        finally:
            f.close()


def toggle_output_log():
    global output_log_file, output_log_writer, output_log_path, log_writer_thread
    global output_log_sequence, last_cpu_sample, last_cpu_percent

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

    initial_fields = capture_log_fields() if active_capture_sources is not None else {
        "logical_cpu_count": LOGICAL_CPU_COUNT,
        "audio_used": "false",
        "video_used": "false",
        "audio_format": "",
        "audio_samplerate": "",
        "buffer_size": 1024,
        "platform": SYSTEM_PLATFORM,
        "python_version": PYTHON_VERSION,
    }

    worker = threading.Thread(
        target=_log_writer_loop,
        args=(log_queue, log_file, writer, initial_fields),
        daemon=True,
    )
    worker.start()

    output_log_file = log_file
    output_log_writer = writer
    output_log_path = path
    log_writer_thread = worker
    output_log_sequence = 0
    last_cpu_sample = None
    last_cpu_percent = ""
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

def start(rng, use_audio=True, use_video=True):
    global running, active_capture_sources, _last_poll_time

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
        raise
    running = True
    active_capture_sources = requested_sources
    health_watcher.reset()
    with _poll_lock:
        _last_poll_time = 0.0
    globals()["rng"] = rng
    log_capture_event("capture_started")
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
        log_capture_event("capture_stopped")
    finally:
        active_capture_sources = None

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
    global initialised, running, active_capture_sources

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
            active_capture_sources = None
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
        log_rng_value(value, "request")
        if active_capture_sources is not None:
            poll_health_if_due()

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
                log_rng_value(unsigned_n, "nist")

                if active_capture_sources is not None:
                    poll_health_if_due()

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
                        log_rng_value(unsigned_n, "nist")

                    if active_capture_sources is not None:
                        poll_health_if_due()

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
        log_rng_value(value, "test")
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
        "11": ("Toggle RNG output logging", lambda: toggle_output_log()),
        "12": ("Create a NIST-compatible file", lambda: write_nist_compatible(rng)),
        "13": ("Create a NIST-compatible file", lambda: write_10_nist_compatible(rng))
    }

    try:
        _monitor_stop.clear()
        threading.Thread(target=_monitor_loop, daemon=True).start()

        while True:
            print("\nPeripheRNG menu:")
            for key, (label, _) in menu.items():
                if key == "11":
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
            close_output_log()
            _monitor_stop.set()

if __name__ == "__main__":
    main()
    # cProfile.run("main()")