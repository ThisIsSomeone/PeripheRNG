import sys

import pyaudio


DEFAULT_AUDIO_FORMAT: int = pyaudio.paInt32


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
