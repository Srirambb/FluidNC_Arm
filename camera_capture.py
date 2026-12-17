import queue
import sys
import threading

import cv2


def _open_camera(camera_index):
    backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
    return cv2.VideoCapture(camera_index, backend)


class CameraCapture:
    def __init__(self):
        self._stop_event = threading.Event()
        self._frames = queue.Queue(maxsize=1)
        self._events = queue.Queue()
        self._thread = None

    def start(self, camera_index):
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("The camera is already running.")

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._capture_frames,
            args=(camera_index,),
            daemon=True,
        )
        self._thread.start()

    def stop(self):
        if self._thread is None:
            return

        self._stop_event.set()
        self._thread.join(timeout=3)
        if self._thread.is_alive():
            raise TimeoutError("The camera did not stop within 3 seconds.")

        self._thread = None

    def latest_frame(self):
        frame = None
        while True:
            try:
                frame = self._frames.get_nowait()
            except queue.Empty:
                return frame

    def next_event(self):
        try:
            return self._events.get_nowait()
        except queue.Empty:
            return None

    def _capture_frames(self, camera_index):
        capture = None
        try:
            capture = _open_camera(camera_index)
            if not capture.isOpened():
                self._events.put(
                    ("error", f"Could not open camera {camera_index}.")
                )
                return

            capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            self._events.put(("started", f"Camera {camera_index} is live."))

            while not self._stop_event.is_set():
                success, frame = capture.read()
                if not success:
                    if not self._stop_event.is_set():
                        self._events.put(
                            ("error", "The camera stopped returning frames.")
                        )
                    return

                if self._frames.full():
                    try:
                        self._frames.get_nowait()
                    except queue.Empty:
                        pass
                self._frames.put_nowait(frame)
        except Exception as error:
            self._events.put(("error", f"Camera error: {error}"))
        finally:
            if capture is not None:
                capture.release()
            self._events.put(("stopped", None))


def discover_cameras(max_camera_index=5):
    available = []
    for camera_index in range(max_camera_index + 1):
        capture = _open_camera(camera_index)
        try:
            if capture.isOpened():
                available.append(camera_index)
        finally:
            capture.release()
    return available
