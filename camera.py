import platform
import sys
import threading

import cv2 as cv
import numpy as np

class CameraInterface:
    def __init__(self, camera_index: int):
        # _open_camera() has to return the VideoCapture object instead of assigning it to self.camera itself. for... some reason but it only works this way
        self.camera: cv.VideoCapture = self._open_camera(camera_index)

        self.chunk_buffer: np.ndarray = np.zeros((1, 4))
        self.orig_frame_size: tuple[int, int] = (0, 0) # only used for get_frame()
        self.nchunks_stored: int = 0
        self.frame_mean: int = 0

        self._raw_lock = threading.Lock()
        self._latest_frame: bytes | None = None
        self._frame_count: int = 0
        self._prev_frame: bytes | None = None
        self._prev_frame_count: int = 0

    def _open_camera(self, camera_index: int, timeout: int=10) -> cv.VideoCapture:
        backend, backend_name = self._get_camera_backend()
        try:
            camera: cv.VideoCapture = cv.VideoCapture(camera_index, backend)
            self._log(f"Opened camera on index {camera_index} with backend {backend_name}")
            return camera
        except:
            raise RuntimeError(
                f"Could not open camera at index {camera_index}. "
                "Check camera permissions, close apps using the camera, "
                "or try another camera index."
            )

    def _get_camera_backend(self) -> tuple[int, str]:
        system: str = platform.system()
        if system == "Windows":
            return cv.CAP_DSHOW, "DirectShow"
        if system == "Linux":
            return cv.CAP_V4L2, "Video4Linux"

        raise RuntimeError(
            f"Camera capture is not configured for this operating system: {system}"
        )

    def release(self):
        if self.camera is not None:
            self.camera.release()

    def read(self) -> tuple[bool, np.ndarray]:
        if self.nchunks_stored <= 0:
            frame: np.ndarray
            ret: int
            ret, frame = self.camera.read()

            if ret:
                self.orig_frame_size = frame.shape
                with self._raw_lock:
                    self._latest_frame = frame.tobytes()
                    self._frame_count += 1

                self.chunk_buffer = frame.reshape((-1, 4))
                self.nchunks_stored = np.shape(self.chunk_buffer)[0]
                self.frame_mean = np.mean(frame.flatten())
            else:
                return False, np.zeros(4)

        self.nchunks_stored -= 1
        chunk = self.chunk_buffer[self.nchunks_stored]
        chunk = chunk - self.frame_mean

        return True, chunk

    def get_frame(self) -> np.ndarray:
        return self.chunk_buffer.reshape(self.orig_frame_size)

    def _log(self, message: str):
        print(message, file=sys.stderr, flush=True)

    def raw_frame_changed(self) -> bool | None:
        """True if a new frame arrived and differs, False if stuck/no new frame, None on first poll."""
        with self._raw_lock:
            cur, cur_count = self._latest_frame, self._frame_count
            prev, prev_count = self._prev_frame, self._prev_frame_count
            self._prev_frame, self._prev_frame_count = cur, cur_count

        if cur is None or prev is None or prev_count == 0:
            return None
        return cur_count > prev_count and cur != prev


"""
vvv OLD FUNCTIONS BELOW, PROBABLY USEFUL FOR LATER BUT CURRENTLY UNUSED vvv
"""

class CameraInterface_old:
    def __init__(self, camera_index, framebuffer_size:int = 128, timeout = 0):
        # _open_camera() has to return the VideoCapture object instead of assigning it to self.camera itself. for... some reason but it only works this way
        self.camera: cv.VideoCapture = self._open_camera(camera_index)

        self.chunk_buffer: np.ndarray = np.zeros(framebuffer_size * 4, dtype=np.int64)
        self.max_chunks_stored: int = framebuffer_size
        self.nchunks_stored: int = 0

        self.thread_running: threading.Event = threading.Event()
        self.thread_stopped_successfully: threading.Event = threading.Event()
        self.thread_stopped_successfully.clear()
        self.thread_running.set()

        self.thread:threading.Thread = threading.Thread(target=self._capture_thread_func)
        self.thread.start()

    def _capture_thread_func(self) -> None:
        ret: bool = False
        frame: np.ndarray | None = None

        while self.thread_running.is_set():
            space_left: int = self.max_chunks_stored - self.nchunks_stored
            if space_left <= 0 or not self.camera.isOpened():
                continue

            ret, frame = self.camera.read()
            if not ret:
                self._log("Failed to capture frame")
                continue

            framebytes: np.ndarray = frame.flatten().astype(dtype=np.int64)
            nnew_chunks: int = np.size(framebytes)
            # np.random.shuffle(framebytes)

            if space_left - nnew_chunks > 0:
                np.insert(self.chunk_buffer, self.nchunks_stored*4, framebytes)
                self.nchunks_stored += nnew_chunks
            else: # some space left, but not enough to fit a full frame worth of chunks
                np.insert(self.chunk_buffer, self.nchunks_stored*4, framebytes[:(space_left*4) + 1])
                self.nchunks_stored = self.max_chunks_stored

        self.thread_stopped_successfully.set()


    def _open_camera(self, camera_index: int, timeout: int=10) -> cv.VideoCapture:
        backend, backend_name = self._get_camera_backend()
        try:
            camera: cv.VideoCapture = cv.VideoCapture(camera_index, backend)
            self._log(f"Opened camera on index {camera_index} with backend {backend_name}")
            return camera
        except:
            raise RuntimeError(
                f"Could not open camera at index {camera_index}. "
                "Check camera permissions, close apps using the camera, "
                "or try another camera index."
            )

    def _get_camera_backend(self) -> tuple[int, str]:
        system: str = platform.system()
        if system == "Windows":
            return cv.CAP_DSHOW, "DirectShow"
        if system == "Linux":
            return cv.CAP_V4L2, "Video4Linux"

        raise RuntimeError(
            f"Camera capture is not configured for this operating system: {system}"
        )

    def release(self):
        self.thread_running.clear()
        self.thread_stopped_successfully.wait()

        if self.camera is not None:
            self.camera.release()

    def read(self) -> tuple[bool, np.ndarray]:
        if self.nchunks_stored > 3:
            return True, self.chunk_buffer[self.nchunks_stored:
                                           self.nchunks_stored+4]
        else:
            return False, np.array([0, 0, 0, 0])

    def _log(self, message: str):
        print(message, file=sys.stderr, flush=True)


def _get_camera_backend():
    system = platform.system()
    if system == "Windows":
        return cv.CAP_DSHOW, "DirectShow"
    if system == "Linux":
        return cv.CAP_V4L2, "Video4Linux"

    raise RuntimeError(
        f"Camera capture is not configured for this operating system: {system}"
    )


def detect_camera_indices(max_index=5, timeout=2):
    detected = []
    for index in range(max_index):
        try:
            camera = _open_camera(index, timeout)
        except TimeoutError as error:
            _log(f"Camera index {index} probe timed out: {error}")
            continue

        if camera.isOpened():
            detected.append(index)
        camera.release()

    return detected


def open_camera(camera_index, timeout=10):
    camera = _open_camera(camera_index, timeout, log_open=True)
    if not camera.isOpened():
        camera.release()
        raise RuntimeError(
            f"Could not open camera at index {camera_index}. "
            "Check camera permissions, close apps using the camera, "
            "or try another camera index."
        )

    return camera


def _open_camera(camera_index, timeout, log_open=False):
    backend, backend_name = _get_camera_backend()
    if log_open:
        _log(f"Opening camera index {camera_index} with {backend_name}")
    camera_result = {}
    camera_opened = threading.Event()
    cancel_camera_open = threading.Event()
    camera_result_lock = threading.Lock()

    def open_camera_thread():
        try:
            camera = cv.VideoCapture(camera_index, backend)
            with camera_result_lock:
                cancel = cancel_camera_open.is_set()
                if not cancel:
                    camera_result["capture"] = camera
            if cancel:
                camera.release()
        except Exception as error:
            with camera_result_lock:
                if not cancel_camera_open.is_set():
                    camera_result["error"] = error
        finally:
            camera_opened.set()

    camera_thread = threading.Thread(target=open_camera_thread, daemon=True)
    camera_thread.start()
    if not camera_opened.wait(timeout=timeout):
        with camera_result_lock:
            cancel_camera_open.set()
            late_camera = camera_result.pop("capture", None)
        if late_camera is not None:
            late_camera.release()
        raise TimeoutError(
            f"Timed out opening camera index {camera_index} with {backend_name}"
        )
    if "error" in camera_result:
        raise RuntimeError(
            f"Failed to open camera index {camera_index} with {backend_name}"
        ) from camera_result["error"]

    return camera_result["capture"]


def _log(message):
    print(message, file=sys.stderr, flush=True)
