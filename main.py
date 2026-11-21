import sys
import time
import pyaudio
from camera import detect_camera_indices
from evrng import EvRNG


def list_audio_inputs():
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


def main():
    rng = None
    try:
        print("[main] Detecting audio input devices", file=sys.stderr, flush=True)
        audio_devices = list_audio_inputs()
        if not audio_devices:
            raise RuntimeError("No audio input devices were detected")
        audio_device_index = select_device("audio input", audio_devices)

        print(
            "[main] Scanning camera indexes 0-4 "
            "(DirectShow; up to 2 seconds per index)",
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

        print(
            f"[main] Selected audio index {audio_device_index} and "
            f"camera index {camera_index}",
            file=sys.stderr,
            flush=True
        )
        rng = EvRNG(buffer_size=1024,
                    audio_format=pyaudio.paInt16,
                    audio_samplerate=48000,
                    audio_device_index=audio_device_index,
                    camera_index=camera_index)

        print("[main] Starting capture", file=sys.stderr, flush=True)
        rng.start()

        print("[main] Capture started; generating 10 values", file=sys.stderr, flush=True)
        for i in range(10):
            print(f"[main] Value {i + 1}: {rng.getint64()}", flush=True)
            time.sleep(1)
    finally:
        if rng is not None:
            print("[main] Releasing devices", file=sys.stderr, flush=True)
            rng.free()


if __name__ == "__main__":
    main()