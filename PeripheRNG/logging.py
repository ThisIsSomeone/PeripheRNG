# This file is responsible for both logging the RNG for testing and for attack detection
# It uses a bg thread for the logger and a seperate thread for the attack detection to minimize impact on TRNG perfromance
# but it does bloat the file so we seperated it
# by Alette Farzad, Sam Hoijtema and Lianne van den Bosch

import csv
import os
import platform
import psutil
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

# CSV Log Fields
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

LOG_SENTINEL = object() # ensures the bg thread to quit when log is closed
LOG_BATCH_SIZE = 1000 # by batching writes we reduce flushes and therefore greatly improve performance instead of logging each value
LOG_FLUSH_INTERVAL_SEC = 0.5 # we maximally wait this long before flushing even if batch size not reached
CPU_SAMPLE_INTERVAL_SEC = 0.25
STALL_THRESHOLD = 3 # how many unchanged bytes until we decide that an "attack" is happening
POLL_INTERVAL = 1.0 # how often we poll for an attack

# System Stats
SYSTEM_PLATFORM = platform.platform()
LOGICAL_CPU_COUNT = os.cpu_count()
PYTHON_VERSION = platform.python_version()

# Attack Detector
# Note this is very naive and only triggers on repeated polls of the same bytes
# It does not detect repeated 'strings' of varying bytes / periodic stuff or physical attacks like putting a cloth on the camera
# This was a consideration but fell out of scope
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

    # update state
    # note that when an attack is reported it just stays like that until it recovers or reset by re-initialization
    def _update_source(self, source: str, state: bool | None) -> None:
        # state is True (ok), False (unchanged/no new sample), or None (baseline set)
        if state is None:
            return
        if state:
            if self.reported[source]:
                print(
                    f"{source.capitalize()} raw bytes changing again.",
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
                f"{source} raw bytes unchanged/stalled for "
                f"{self.streaks[source]} consecutive polls. Attack suspected.", # can in theory be an attack, a stalled device or a device that isn't connected
                file=sys.stderr,
                flush=True,
            )

    # checks the states of devices
    def check(self, rng_obj, use_audio: bool, use_video: bool) -> None:
        if rng_obj is None or not getattr(rng_obj, "running", False):
            return
        with self._lock:
            if use_audio and getattr(rng_obj, "audio_poll", None) is not None:
                self._update_source("audio", rng_obj.audio_poll.changed())
            if use_video and getattr(rng_obj, "videostream", None) is not None:
                self._update_source("video", rng_obj.videostream.raw_frame_changed())

# Log system for extra system stats like mem usage and cpu usage for testing
# excuse the amount of threading mess
class RngOutputLogger:
    def __init__(self, log_directory: Path) -> None:
        self.log_directory = log_directory
        self.log_queue: queue.Queue = queue.Queue()
        self.log_writer_thread: threading.Thread | None = None
        self.output_log_file = None
        self.output_log_writer = None
        self.output_log_path = None
        self.output_log_sequence = 0
        self.process = psutil.Process(os.getpid())
        self.health_watcher = SourceHealthWatcher()
        self._monitor_stop = threading.Event()
        self._poll_lock = threading.Lock()
        self._last_poll_time = 0.0
        self.running = False
        self.rng = None
        self.active_capture_sources = None

    def set_capture_state(self, rng, running: bool, active_capture_sources) -> None:
        self.rng = rng
        self.running = running
        self.active_capture_sources = active_capture_sources

    def reset_health_watcher(self) -> None:
        self.health_watcher.reset()
        with self._poll_lock:
            self._last_poll_time = 0.0

    def start_monitoring(self) -> None:
        self._monitor_stop.clear()
        threading.Thread(target=self._monitor_loop, daemon=True).start()

    def stop_monitoring(self) -> None:
        self._monitor_stop.set()

    def poll_health_if_due(self) -> None:
        if not self.running or self.rng is None or self.active_capture_sources is None:
            return
        now = time.monotonic()
        with self._poll_lock:
            if now - self._last_poll_time < POLL_INTERVAL:
                return
            self._last_poll_time = now
        self.health_watcher.check(self.rng, self.active_capture_sources["audio"], self.active_capture_sources["video"])

    def _monitor_loop(self) -> None:
        while not self._monitor_stop.wait(POLL_INTERVAL):
            self.poll_health_if_due()

    def timestamp(self):
        return datetime.now().astimezone().isoformat(timespec="milliseconds")

    def capture_log_fields(self):
        if self.active_capture_sources is None:
            raise RuntimeError("Capture source metadata is unavailable")

        use_audio = self.active_capture_sources["audio"]
        use_video = self.active_capture_sources["video"]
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

    def rng_value_bytes(self, value):
        unsigned_value = int(value) & ((1 << 64) - 1)
        return unsigned_value.to_bytes(8, byteorder="big", signed=False)

    # builds a full row in the log and also is reponsible for logging cpu and rss stats
    def _build_log_row(self, item, snap_fields, cpu_state):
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
                last_rss_bytes = self.process.memory_info().rss
                last_rss_sample = wall_time

            value = int(value)
            value_bytes = self.rng_value_bytes(value)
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
            last_rss_bytes = self.process.memory_info().rss
            last_rss_sample = time.perf_counter()

        cpu_state[:] = [last_cpu_sample, last_cpu_percent, last_rss_sample, last_rss_bytes]
        return {
            "timestamp": ts,
            "event": event,
            "source": "capture",
            "process_memory_rss_bytes": last_rss_bytes,
            **snap_fields,
        }

    # the main loop that is responsible for writing the logs away, happens on a seperate thread to not affect the TRNG performance as much when testing
    def _log_writer_loop(self, log_file, writer, initial_fields) -> None:
        snap_fields = initial_fields
        cpu_state = [None, "", 0.0, ""]
        pending = 0
        last_flush = time.monotonic()

        while True:
            timeout = max(0.05, LOG_FLUSH_INTERVAL_SEC - (time.monotonic() - last_flush))
            try:
                item = self.log_queue.get(timeout=timeout)
            except queue.Empty:
                if pending > 0:
                    log_file.flush()
                    pending = 0
                last_flush = time.monotonic()
                continue

            if item is LOG_SENTINEL:
                self.log_queue.task_done()
                while True:
                    try:
                        rem = self.log_queue.get_nowait()
                    except queue.Empty:
                        break
                    if rem is not LOG_SENTINEL:
                        if rem[0] == "capture_event" and rem[3] is not None:
                            snap_fields = rem[3]
                        elif rem[0] == "rng_value" and rem[5] is not None:
                            snap_fields = rem[5]
                        writer.writerow(
                            self._build_log_row(rem, snap_fields, cpu_state)
                        )
                    self.log_queue.task_done()
                break

            if item[0] == "capture_event" and item[3] is not None:
                snap_fields = item[3]
            elif item[0] == "rng_value" and item[5] is not None:
                snap_fields = item[5]

            row = self._build_log_row(item, snap_fields, cpu_state)
            writer.writerow(row)
            pending += 1

            now = time.monotonic()
            if pending >= LOG_BATCH_SIZE or (now - last_flush) >= LOG_FLUSH_INTERVAL_SEC:
                log_file.flush()
                pending = 0
                last_flush = now

            self.log_queue.task_done()

        try:
            log_file.flush()
        finally:
            log_file.close()

    def log_rng_value(self, value, source):
        if self.output_log_writer is None or self.log_writer_thread is None:
            return

        self.output_log_sequence += 1
        fields = self.capture_log_fields() if self.active_capture_sources is not None else None
        self.log_queue.put((
            "rng_value",
            self.timestamp(),
            source,
            int(value),
            self.output_log_sequence,
            fields,
        ))

    # logs when the TRNG is set on or off so multiple runs can be included in the same file
    def log_capture_event(self, event):
        if self.output_log_writer is None or self.log_writer_thread is None:
            return

        reset_mode = None
        if event in ("capture_started", "capture_active"):
            reset_mode = "start"
        elif event == "capture_stopped":
            reset_mode = "stop"

        fields = self.capture_log_fields() if self.active_capture_sources is not None else None
        self.log_queue.put((
            "capture_event",
            self.timestamp(),
            event,
            fields,
            reset_mode,
        ))

    def close_output_log(self):
        thread = self.log_writer_thread
        f = self.output_log_file

        self.output_log_file = None
        self.output_log_writer = None
        self.output_log_path = None
        self.log_writer_thread = None

        if thread is not None and thread.is_alive():
            self.log_queue.put(LOG_SENTINEL)
            thread.join(timeout=5.0)
        elif f is not None:
            try:
                f.flush()
            finally:
                f.close()

    def toggle_output_log(self):
        if self.output_log_file is not None:
            path = self.output_log_path
            self.close_output_log()
            print(f"Stopped RNG output log: {path}")
            return

        self.log_directory.mkdir(parents=True, exist_ok=True)
        filename = f"rng_output_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.csv"
        path = self.log_directory / filename
        log_file = path.open("x", newline="", encoding="utf-8")
        writer = csv.DictWriter(log_file, fieldnames=LOG_FIELDS)
        try:
            writer.writeheader()
            log_file.flush()
        except Exception:
            log_file.close()
            raise

        initial_fields = self.capture_log_fields() if self.active_capture_sources is not None else {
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
            target=self._log_writer_loop,
            args=(log_file, writer, initial_fields),
            daemon=True,
        )
        worker.start()

        self.output_log_file = log_file
        self.output_log_writer = writer
        self.output_log_path = path
        self.log_writer_thread = worker
        self.output_log_sequence = 0
        if self.running:
            self.log_capture_event("capture_active") # so we dont miss the capture log if the RNG is already running
        print(f"RNG output log: {path}")
