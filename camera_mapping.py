import cv2
import numpy as np

from app_config import X_MAX, Y_MAX


class WorkAreaCalibration:
    """Maps camera-image points to XY coordinates using four ordered corners."""

    def __init__(self, frame_size, corners):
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
        x = min(X_MAX, max(0.0, float(mapped[0])))
        y = min(Y_MAX, max(0.0, float(mapped[1])))
        return x, y
