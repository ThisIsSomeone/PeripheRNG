import platform
import sys
import threading

import cv2 as cv


def _get_camera_backend():
    system = platform.system()
    if system == "Windows":
        return cv.CAP_DSHOW, "DirectShow"
    if system == "Linux":
        distribution = platform.freedesktop_os_release().get("ID", "").lower()
        if distribution == "ubuntu":
            return cv.CAP_V4L2, "Video4Linux"

    raise RuntimeError(
        f"Camera capture is not configured for this operating system: {system}"
    )


def detect_camera_indices(max_index=5, timeout=2):
    detected = []
    for index in range(max_index):
        _log(f"Checking camera index {index}")
        try:
            camera = _open_camera(index, timeout)
        except TimeoutError as error:
            _log(f"Camera index {index} probe timed out: {error}")
            continue

        if camera.isOpened():
            detected.append(index)
            _log(f"Detected camera index {index}")
        camera.release()

    return detected


def open_camera(camera_index, timeout=10):
    camera = _open_camera(camera_index, timeout)
    if not camera.isOpened():
        camera.release()
        raise RuntimeError(
            f"Could not open camera at index {camera_index}. "
            "Check camera permissions, close apps using the camera, "
            "or try another camera index."
        )

    _log(f"Camera index {camera_index} opened")
    return camera


def _open_camera(camera_index, timeout):
    backend, backend_name = _get_camera_backend()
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
    print(f"[camera] {message}", file=sys.stderr, flush=True)
