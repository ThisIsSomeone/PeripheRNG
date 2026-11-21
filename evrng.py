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
                    camera_index = 0
        ):

        self.rngbuffer = np.zeros(buffer_size, dtype=np.int64)
        self.nstored = 0
        self.buffer_size = buffer_size
        self.data_ready = threading.Event()
        self.thread_error = None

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
        if not self.videostream.isOpened():
            self.pyaudio.terminate()
            self.videostream.release()
            raise RuntimeError(
                f"Could not open camera at index {camera_index}. "
                "Try another camera index or verify that the camera is available."
            )


    def start(self, use_audio=True, use_video=True):
        self.running = True
        self.bgthread.start()

        if not self.data_ready.wait(timeout=10):
            raise TimeoutError(
                "No audio/video data received within 10 seconds; "
                "check that the microphone and camera are available."
            )
        self._raise_thread_error()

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
        self._raise_thread_error()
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
        try:
            while self.running:
                audiodata = self.audio_stream.read(
                    self.chunksize,
                    exception_on_overflow=False
                )
                self.hashfunc.update(audiodata)

                ret, frame = self.videostream.read()
                if ret:
                    self.hashfunc.update(frame.tobytes())
                else:
                    print("Camera frame capture failed")

                hashdata = np.frombuffer(self.hashfunc.digest(), dtype=np.int64)

                for i in hashdata:
                    self.addtobuf(i)

                self.data_ready.set()
                time.sleep(1/10)
        except Exception as error:
            self.thread_error = error
            self.running = False
            self.data_ready.set()

    def _raise_thread_error(self):
        if self.thread_error is not None:
            raise RuntimeError("The audio/video capture thread failed") from self.thread_error