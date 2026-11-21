import hashlib
import pyaudio
import cv2 as cv
import numpy as np
import threading
import time #sleep

class EvRNG:
    def __init__(self,
                    audio_format = pyaudio.paInt32,
                    audio_samplerate = 48000,
                    buffer_size = 1024,
                    camera_index = 1
        ):

        self.rngbuffer = np.zeros(buffer_size, dtype=np.int64)
        self.nstored = 0
        self.buffer_size = buffer_size

        self.running = False
        self.bgthread = threading.Thread(target=self.threadfunc)

        self.chunksize = 256
        self.pyaudio = pyaudio.PyAudio()
        self.audio_stream = self.pyaudio.open(format=audio_format, channels=1,
                                              rate=audio_samplerate, input=True,
                                              output=False, frames_per_buffer=self.chunksize
        )

        self.hashfunc = hashlib.blake2b()

        self.videostream = cv.VideoCapture(camera_index)


    def start(self, use_audio=True, use_video=True):
        self.running = True
        self.bgthread.start()

        # wait until a number is available
        while self.nstored == 0:
            pass

    def stop(self):
        self.running = False
        self.audio_stream.close()

        self.bgthread.join()

    def free(self):
        if self.running:
            self.stop()
        self.pyaudio.terminate()
        self.videostream.release()

    def getint64(self):
        if self.nstored <= 0:
            print("Warning: No random numbers available")
            return

        num = self.rngbuffer[self.nstored - 1]
        self.rngbuffer[self.nstored - 1] = 0

        self.nstored -= 1

        return num

    def addtobuf(self, num):
        if self.nstored < self.buffer_size:
            self.rngbuffer[self.nstored] = num
            self.nstored += 1
        else:
            self.rngbuffer[-1] = num

    def threadfunc(self):
        while self.running:
            audiodata = self.audio_stream.read(self.chunksize)
            self.hashfunc.update(audiodata)

            ret, frame = self.videostream.read()
            if ret:
                self.hashfunc.update(frame.tobytes())
            else:
                print("AAA")


            hashdata = np.frombuffer(self.hashfunc.digest(), dtype=np.int64)

            for i in hashdata:
                self.addtobuf(i)

            time.sleep(1/10)


rng = EvRNG(buffer_size=1024,
            audio_format=pyaudio.paInt16,
            audio_samplerate=48000,
            camera_index = 1)               # make rng instance
rng.start()                                 # start rng in a background thread

# get a random int every 0.1 seconds
for i in range(10):
    print(rng.getint64())
    time.sleep(1)

rng.stop()                                  # stop the rng background thread
rng.free()                                  # de-init the rng