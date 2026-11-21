import pyaudio
import numpy as np
import cv2 as cv
import time
from evrng import EvRNG

def main():
    rng = EvRNG(buffer_size=1024,
                audio_format=pyaudio.paInt16,
                audio_samplerate=48000,
                camera_index=0)                 # make rng instance

    try:
        rng.start()                             # start rng in a background thread

        # get a random int every 0.1 seconds
        for i in range(10):
            print(rng.getint64(), flush=True)
            time.sleep(1)
    finally:
        rng.free()                              # de-init the rng


if __name__ == "__main__":
    main()