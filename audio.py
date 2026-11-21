import sys

import pyaudio


DEFAULT_AUDIO_FORMAT = pyaudio.paInt32
AUDIO_FORMAT_INT16 = pyaudio.paInt16


def list_input_devices():
    audio = pyaudio.PyAudio()
    try:
        devices = []
        for index in range(audio.get_device_count()):
            info = audio.get_device_info_by_index(index)
            if info["maxInputChannels"] > 0:
                devices.append((index, info["name"]))
        return devices
    finally:
        audio.terminate()


def open_input_stream(audio_format, sample_rate, frames_per_buffer,
                      device_index=None):
    print(
        f"[audio] Opening input at {sample_rate} Hz "
        f"({frames_per_buffer} frames per read)",
        file=sys.stderr,
        flush=True
    )
    audio = pyaudio.PyAudio()
    options = {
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
        stream = audio.open(**options)
    except Exception:
        audio.terminate()
        raise

    print("[audio] Input opened", file=sys.stderr, flush=True)
    return audio, stream
