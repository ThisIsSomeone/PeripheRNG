import sys
import time
import pyaudio
from evrng import EvRNG

def main():
    rng = None
    try:
        print("[main] Creating RNG and opening devices", file=sys.stderr, flush=True)
        rng = EvRNG(buffer_size=1024,
                    audio_format=pyaudio.paInt16,
                    audio_samplerate=48000,
                    camera_index=0)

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