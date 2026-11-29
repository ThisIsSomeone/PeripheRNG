# A RNG that relies on audio/video as entropy sources
# by Alette Farzad, Sam Hoijtema and Lianne van den Bosch

import hashlib
import numpy as np
import threading

from audio import DEFAULT_AUDIO_FORMAT, open_input_stream, AudioPoll
from camera import CameraInterface

BLAKE2_BLOCK_SIZE = 256 # buffer size

# double check to ensure the entropy sources are valid before we start the rng
def validate_capture_sources(use_audio, use_video):
    if not isinstance(use_audio, bool) or not isinstance(use_video, bool):
        raise ValueError("Capture source selections must be booleans")
    if not use_audio and not use_video:
        raise ValueError("At least one capture source must be enabled")

class EvRNG:
    def __init__(self,
                    audio_format: int = DEFAULT_AUDIO_FORMAT,
                    audio_samplerate: int = 48000,
                    buffer_size: int = 1024,
                    audio_device_index: int | None = None,
                    camera_index: int = 0,
                    use_audio: bool = True,
                    use_video: bool = True
        ):
        validate_capture_sources(use_audio, use_video)

        # The choice was made to use a buffer to store numbers to ensure we can both output a lot of numbers, not block audio/video, etc.
        # A lot less relevant than it was at the start of development but still useful to keep in account quick bursts of requests
        self.rngbuffer: np.ndarray = np.zeros(buffer_size, dtype=np.int64)
        self.nstored: int = 0
        self.buffer_size: int = buffer_size
        self.data_ready: threading.Event = threading.Event()
        self.thread_error = None
        self.buffer_lock: threading.Lock = threading.Lock()

        self.running: bool = False
        self.bgthread: threading.Thread | None = None
        self.audio_enabled: bool = use_audio
        self.video_enabled: bool = use_video
        self.use_audio: bool = use_audio
        self.use_video: bool = use_video

        self.audio_chunksize: int = BLAKE2_BLOCK_SIZE//32 # 32b being the audio format
        self.audio_interface = None
        self.audio_stream = None
        self.videostream: CameraInterface | None = None

        self.audio_poll = AudioPoll()

        try:
            if use_audio:
                self.audio_interface, self.audio_stream = open_input_stream(
                    audio_format=audio_format,
                    sample_rate=audio_samplerate,
                    frames_per_buffer=self.audio_chunksize,
                    device_index=audio_device_index
                )
            if use_video:
                self.videostream = CameraInterface(camera_index)
        except Exception:
            self._release_resources()
            raise

    # Has functionality for audio-only or video-only mode for testing, ideal use is with both but testing data will prove this
    def start(self, use_audio=None, use_video=None) -> None:
        if self.running:
            raise RuntimeError("Capture is already running")
        if self.bgthread is not None and self.bgthread.is_alive():
            raise RuntimeError("The previous capture worker is still running")

        if use_audio is None:
            use_audio = self.audio_enabled
        if use_video is None:
            use_video = self.video_enabled
        validate_capture_sources(use_audio, use_video)
        if use_audio and not self.audio_enabled:
            raise RuntimeError("Audio was not initialized for this capture")
        if use_video and not self.video_enabled:
            raise RuntimeError("Video was not initialized for this capture")

        self.data_ready.clear()
        self.thread_error = None
        self.use_audio = use_audio
        self.use_video = use_video
        self.running = True

        self.audio_poll.reset()

        if self.use_video and self.videostream is not None:
            self.videostream.reset_frame_poll()

        self.bgthread = threading.Thread(target=self.threadfunc)
        self.bgthread.start()

        if not self.data_ready.wait(timeout=10):
            sources: str
            if use_audio and use_video:
                sources = "audio and video"
            elif use_audio:
                sources = "audio"
            else:
                sources = "video"
            raise TimeoutError(
                f"No {sources} data received within 10 seconds; "
                "check that the selected capture device is available."
            )
        self._raise_thread_error()

    def stop(self) -> None:
        self.running = False
        if self.bgthread is not None and self.bgthread.ident is not None:
            self.bgthread.join()

    def free(self) -> None:
        try:
            self.stop()
        finally:
            self._release_resources()

    def _release_resources(self) -> None:
        try:
            if self.audio_stream is not None:
                self.audio_stream.close()
        finally:
            try:
                if self.audio_interface is not None:
                    self.audio_interface.terminate()
            finally:
                if self.videostream is not None:
                    self.videostream.release()

    # Return a stored random number from the buffer if possible
    def getint64(self, verbose: bool=True) -> np.int64 | None:
        self._raise_thread_error()
        with self.buffer_lock:
            if self.nstored <= 0:
                if verbose:
                    print("Warning: No random numbers available")
                return None

            num: np.int64 = self.rngbuffer[self.nstored - 1]
            self.rngbuffer[self.nstored - 1] = 0

            self.nstored -= 1

            return num

    
    def addtobuf(self, num: np.int64 ) -> None:
        with self.buffer_lock:
            if self.nstored < self.buffer_size:
                self.rngbuffer[self.nstored] = num
                self.nstored += 1
            else:
                self.rngbuffer[-1] = num

    # Worker that is responsible for maintaining the RNG. basically, the "RNG" if you will.
    def threadfunc(self) -> None:
        try:
            camera_capture_warning_shown: bool = False
            hashfunc = hashlib.blake2b() #TODO: Short explanation on why 2b was chosen?
            while self.running:
                source_updated: bool = False

                # read a chunk of audio, record those for the attack detection, and update the running hash 
                if self.use_audio and self.audio_stream is not None:
                    audiodata: np.ndarray = np.frombuffer(self.audio_stream.read(
                        self.audio_chunksize,
                        exception_on_overflow=False
                    ), np.int64)

                    self.audio_poll.record(audiodata.tobytes())

                    data: np.ndarray = audiodata - np.mean(audiodata)

                    hashfunc.update(data.tobytes())
                    source_updated = True

                # read one camera chunk, and update the hash by just plugging those bytes in
                if self.use_video and self.videostream is not None:
                    ret: bool
                    chunk: np.ndarray
                    ret, chunk = self.videostream.read()
                    if ret:
                        hashfunc.update(chunk.tobytes())
                        source_updated = True
                    elif not camera_capture_warning_shown:
                        message: str = (
                            "Camera frame capture failed; continuing with audio."
                            if self.use_audio
                            else "Camera frame capture failed in video-only mode."
                        )
                        print(message, file=sys.stderr, flush=True)
                        camera_capture_warning_shown = True
                    if not ret and not self.use_audio:
                        raise RuntimeError(
                            "Camera frame capture failed in video-only mode"
                        )

                if not source_updated:
                    continue

                hashdata: np.ndarray = np.frombuffer(hashfunc.digest(), dtype=np.int64)

                for i in hashdata:
                    self.addtobuf(i)

                self.data_ready.set()
        except Exception as error:
            self.thread_error = error
            self.running = False
            self.data_ready.set()
            print(
                f"Capture worker failed: {type(error).__name__}: {error}",
                file=sys.stderr,
                flush=True
            )

    def _raise_thread_error(self) -> None:
        if self.thread_error is not None:
            raise RuntimeError("The audio/video capture thread failed") from self.thread_error
