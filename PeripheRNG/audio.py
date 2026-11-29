# Handles full audio device initialization and byte "recording" for the TRNG
# by Alette Farzad, Sam Hoijtema and Lianne van den Bosch

import sys
import pyaudio
import threading

DEFAULT_AUDIO_FORMAT: int = pyaudio.paInt32

# list all input devices
# unlike camera devices, this is both fast and useful (people typically have more audio devices) so we just do all of them
def list_input_devices() -> list[tuple[int, str]]:
    audio: pyaudio.PyAudio = pyaudio.PyAudio()
    try:
        devices: list[tuple[int, str]] = []
        for index in range(audio.get_device_count()):
            info = audio.get_device_info_by_index(index)
            if info["maxInputChannels"] > 0:
                devices.append((index, info["name"]))
        return devices
    finally:
        audio.terminate()

# open audio stream
def open_input_stream(audio_format: int, sample_rate: int, frames_per_buffer: int,
                      device_index: int | None = None
                     ) -> tuple[pyaudio.PyAudio, pyaudio.Stream]:
    print(
        f"Opening audio input at {sample_rate} Hz...",
        file=sys.stderr,
        flush=True
    )
    audio: pyaudio.PyAudio = pyaudio.PyAudio()
    options: dict[str, int | bool] = {
        "format": audio_format,
        "channels": 1,
        "rate": sample_rate,
        "input": True,
        "output": False,
        "frames_per_buffer": frames_per_buffer,
    }
    if device_index is not None:
        options["input_device_index"] = device_index

    try:
        stream: pyaudio.Stream = audio.open(**options)
    except Exception:
        audio.terminate()
        raise

    print("Audio input ready.", file=sys.stderr, flush=True)
    return audio, stream

# Records raw bytes from audio stream, no actual audio data is processed!! 
# Consideration was made to put a filter or some other transformation on the data to guarantee user privacy
# But funny enough that is an attack target for the TRNG and as long as the code is open source it should in theory be 'private' enough
class AudioPoll:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.latest: bytes | None = None
        self.count: int = 0
        self._prev: bytes | None = None
        self._prev_count: int = 0

    def record(self, data: bytes) -> None:
        with self._lock:
            self.latest = data
            self.count += 1

    def reset(self) -> None:
        with self._lock:
            self.latest = self._prev = None
            self.count = self._prev_count = 0

    def changed(self) -> bool | None:
        """True if new bytes changed, False if stuck/no new data, None on first poll."""
        with self._lock:
            cur, cur_count = self.latest, self.count
            prev, prev_count = self._prev, self._prev_count
            self._prev, self._prev_count = cur, cur_count

        if cur is None or prev is None or prev_count == 0:
            return None
        return cur_count > prev_count and cur != prev