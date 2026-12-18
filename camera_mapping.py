import cv2
import numpy as np

from app_config import X_MAX, Y_MAX


class WorkAreaCalibration:
    """Maps camera-image points to XY coordinates using four ordered corners."""

    def __init__(self, frame_size, corners, offset_x=0.0, offset_y=0.0):
        if len(corners) != 4:
            raise ValueError("Select exactly four work-area corners.")

        width, height = frame_size
        if width < 2 or height < 2:
            raise ValueError("The camera frame is too small to calibrate.")

        source = np.asarray(corners, dtype=np.float32)
        if not np.all(np.isfinite(source)):
            raise ValueError("Calibration corners must be valid image points.")

        contour = source.reshape((-1, 1, 2))
        if cv2.contourArea(contour) < 100 or not cv2.isContourConvex(contour):
            raise ValueError(
                "Corners must form a clear, convex work-area boundary."
            )

        target = np.asarray(
            [
                [0.0, Y_MAX],
                [X_MAX, Y_MAX],
                [X_MAX, 0.0],
                [0.0, 0.0],
            ],
            dtype=np.float32,
        )
    #     target = np.asarray(
    # [
    #     [X_MAX, Y_MAX],  # Point 1
    #     [0.0, Y_MAX],    # Point 2
    #     [0.0, 0.0],      # Point 3
    #     [X_MAX, 0.0],    # Point 4
    # ],
    # dtype=np.float32,
    #         )
        self._transform = cv2.getPerspectiveTransform(source, target)
        if abs(float(np.linalg.det(self._transform))) < 1e-12:
            raise ValueError("These corners cannot produce a stable mapping.")

        self._frame_size = (width, height)
        self._contour = contour
        self.corners = tuple((float(x), float(y)) for x, y in corners)
        self.set_offsets(offset_x, offset_y)

    @property
    def frame_size(self):
        return self._frame_size

    def set_offsets(self, offset_x, offset_y):
        offset_x = float(offset_x)
        offset_y = float(offset_y)
        if not np.isfinite(offset_x) or not np.isfinite(offset_y):
            raise ValueError("Calibration offsets must be finite numbers.")

        self.offset_x = offset_x
        self.offset_y = offset_y

    def map_to_machine(self, image_x, image_y, frame_size):
        if tuple(frame_size) != self._frame_size:
            raise ValueError(
                "Camera resolution changed; calibrate this camera again."
            )

        point = (float(image_x), float(image_y))
        if cv2.pointPolygonTest(self._contour, point, False) < 0:
            raise ValueError("Tap inside the calibrated work-area corners.")

        source_point = np.asarray([[[point[0], point[1]]]], dtype=np.float32)
        mapped = cv2.perspectiveTransform(
            source_point,
            self._transform,
        )[0, 0]
        x = min(X_MAX, max(0.0, float(mapped[0]) + self.offset_x))
        y = min(Y_MAX, max(0.0, float(mapped[1]) + self.offset_y))
        return x, y


def detect_red_marker(frame):
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError("A three-channel camera frame is required.")

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    lower_red = cv2.inRange(
        hsv,
        np.asarray([0, 100, 80], dtype=np.uint8),
        np.asarray([10, 255, 255], dtype=np.uint8),
    )
    upper_red = cv2.inRange(
        hsv,
        np.asarray([170, 100, 80], dtype=np.uint8),
        np.asarray([180, 255, 255], dtype=np.uint8),
    )
    mask = cv2.bitwise_or(lower_red, upper_red)
    mask = cv2.morphologyEx(
        mask,
        cv2.MORPH_OPEN,
        np.ones((3, 3), dtype=np.uint8),
    )

    contours, _ = cv2.findContours(
        mask,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    minimum_area = max(12.0, frame.shape[0] * frame.shape[1] * 0.00001)
    candidates = [
        contour
        for contour in contours
        if cv2.contourArea(contour) >= minimum_area
    ]
    if not candidates:
        return None

    moments = cv2.moments(max(candidates, key=cv2.contourArea))
    if moments["m00"] == 0:
        return None
    return (
        moments["m10"] / moments["m00"],
        moments["m01"] / moments["m00"],
    )


def bounded_alignment_correction(target, marker, max_step=2.0):
    return tuple(
        max(-max_step, min(max_step, target_axis - marker_axis))
        for target_axis, marker_axis in zip(target, marker)
    )
