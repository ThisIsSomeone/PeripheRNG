import sys
import hashlib
import pyaudio
import numpy as np
import threading

from camera import open_camera


class EvRNG:
    def __init__(self,
                    audio_format = pyaudio.paInt32,
                    audio_samplerate = 48000,
                    buffer_size = 1024,
                    audio_device_index = None,
                    camera_index = 0
        ):

        self.rngbuffer = np.zeros(buffer_size, dtype=np.int64)
        self.nstored = 0
        self.buffer_size = buffer_size
        self.data_ready = threading.Event()
        self.thread_error = None

        self.running = False
        self.bgthread = threading.Thread(target=self.threadfunc)

        self.chunksize = audio_samplerate // 10
        self._log(
            f"Opening audio input ({audio_samplerate} Hz, "
            f"{self.chunksize} frames per read)"
        )
        self.pyaudio = pyaudio.PyAudio()
        audio_options = {
            "format": audio_format,
            "channels": 1,
            "rate": audio_samplerate,
            "input": True,
            "output": False,
            "frames_per_buffer": self.chunksize,
        }
        if audio_device_index is not None:
            audio_options["input_device_index"] = audio_device_index
        self.audio_stream = self.pyaudio.open(**audio_options)
        self._log("Audio input opened")

        self.hashfunc = hashlib.blake2b()

        try:
            self.videostream = open_camera(camera_index, timeout=10)
        except Exception:
            self.audio_stream.close()
            self.pyaudio.terminate()
            raise

    def start(self, use_audio=True, use_video=True):
        self.running = True
        self._log("Starting capture thread")
        self.bgthread.start()

        self._log("Waiting for the first audio/video sample")
        if not self.data_ready.wait(timeout=10):
            self._log("Timed out waiting for the first sample")
            raise TimeoutError(
                "No audio/video data received within 10 seconds; "
                "check that the microphone and camera are available."
            )
        self._raise_thread_error()
        self._log("First sample received")

    def stop(self):
        self.running = False
        self._log("Stopping audio capture")
        self.audio_stream.close()

        self.bgthread.join()
        self._log("Capture thread stopped")

    def free(self):
        if self.running:
            self.stop()
        self._log("Releasing audio and camera resources")
        self.pyaudio.terminate()
        self.videostream.release()
        self._log("Resources released")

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
            self._log("Capture worker started")
            while self.running:
                self._log(f"Waiting for {self.chunksize} audio frames")
                audiodata = self.audio_stream.read(
                    self.chunksize,
                    exception_on_overflow=False
                )
                self._log(f"Audio read complete ({len(audiodata)} bytes)")
                self.hashfunc.update(audiodata)

                self._log("Reading camera frame")
                ret, frame = self.videostream.read()
                if ret:
                    self.hashfunc.update(frame.tobytes())
                    self._log("Camera frame read complete")
                else:
                    self._log("Camera frame capture failed")

                hashdata = np.frombuffer(self.hashfunc.digest(), dtype=np.int64)

                for i in hashdata:
                    self.addtobuf(i)

                self._log(
                    f"Generated {len(hashdata)} values "
                    f"(buffer contains {self.nstored})"
                )
                self.data_ready.set()
        except Exception as error:
            self.thread_error = error
            self.running = False
            self.data_ready.set()
            self._log(
                f"Capture worker failed: {type(error).__name__}: {error}"
            )

    def _raise_thread_error(self):
        if self.thread_error is not None:
            raise RuntimeError("The audio/video capture thread failed") from self.thread_error

    @staticmethod
    def _log(message):
        print(f"[EvRNG] {message}", file=sys.stderr, flush=True)