import cv2
import numpy as np

from app_config import X_MAX, Y_MAX


class WorkAreaCalibration:
    """Maps camera points to XY using corners or a learned grid transform."""

    def __init__(
        self,
        frame_size,
        corners,
        offset_x=0.0,
        offset_y=0.0,
        mapping_points=None,
    ):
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
        self._learned_transform = None
        self.mapping_points = ()
        self.mapping_error = None
        self.set_offsets(offset_x, offset_y)
        if mapping_points:
            self.set_mapping_points(mapping_points)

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

    def set_mapping_points(self, mapping_points):
        if len(mapping_points) < 4:
            raise ValueError("A learned mapping needs at least four grid points.")

        validated_points = []
        for point in mapping_points:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise ValueError("Each mapping point needs image and machine XY.")
            image_point, machine_point = point
            if (
                not isinstance(image_point, (list, tuple))
                or not isinstance(machine_point, (list, tuple))
                or len(image_point) != 2
                or len(machine_point) != 2
            ):
                raise ValueError("Image and machine points must each contain XY.")
            values = tuple(
                float(value) for value in (*image_point, *machine_point)
            )
            if not np.all(np.isfinite(values)):
                raise ValueError("Mapping point coordinates must be finite.")
            image_x, image_y, machine_x, machine_y = values
            if not (
                0 <= image_x < self._frame_size[0]
                and 0 <= image_y < self._frame_size[1]
            ):
                raise ValueError("A detected marker is outside the camera frame.")
            if not (0 <= machine_x <= X_MAX and 0 <= machine_y <= Y_MAX):
                raise ValueError("A grid position is outside the work area.")
            validated_points.append(
                ((image_x, image_y), (machine_x, machine_y))
            )

        image_points = np.asarray(
            [point[0] for point in validated_points],
            dtype=np.float32,
        )
        machine_points = np.asarray(
            [point[1] for point in validated_points],
            dtype=np.float32,
        )
        if len(np.unique(image_points, axis=0)) < 4:
            raise ValueError("The red mark did not produce enough distinct points.")
        if len(np.unique(machine_points, axis=0)) < 4:
            raise ValueError("The grid does not contain enough distinct positions.")
        image_contour = image_points.reshape((-1, 1, 2))
        if cv2.contourArea(cv2.convexHull(image_contour)) < 100:
            raise ValueError("Grid points do not cover enough of the camera view.")
        machine_contour = machine_points.reshape((-1, 1, 2))
        if cv2.contourArea(cv2.convexHull(machine_contour)) < 100:
            raise ValueError("Grid positions do not cover enough of the work area.")

        try:
            transform, _ = cv2.findHomography(
                image_points,
                machine_points,
                method=0,
            )
        except cv2.error as error:
            raise ValueError(
                "Grid points cannot produce a stable mapping."
            ) from error
        if (
            transform is None
            or not np.all(np.isfinite(transform))
            or abs(float(np.linalg.det(transform))) < 1e-12
        ):
            raise ValueError("Grid points cannot produce a stable mapping.")

        mapped = cv2.perspectiveTransform(
            image_points.reshape((-1, 1, 2)),
            transform,
        ).reshape((-1, 2))
        errors = np.linalg.norm(mapped - machine_points, axis=1)
        mapping_error = float(np.sqrt(np.mean(np.square(errors))))
        if not np.isfinite(mapping_error) or mapping_error > 2.0:
            raise ValueError(
                f"Grid calibration fit error is too high ({mapping_error:.2f} mm)."
            )

        self._learned_transform = transform
        self.mapping_points = tuple(validated_points)
        self.mapping_error = mapping_error

    def map_to_machine(self, image_x, image_y, frame_size):
        if tuple(frame_size) != self._frame_size:
            raise ValueError(
                "Camera resolution changed; calibrate this camera again."
            )

        point = (float(image_x), float(image_y))
        if cv2.pointPolygonTest(self._contour, point, False) < 0:
            raise ValueError("Tap inside the calibrated work-area corners.")

        source_point = np.asarray([[[point[0], point[1]]]], dtype=np.float32)
        transform = (
            self._learned_transform
            if self._learned_transform is not None
            else self._transform
        )
        mapped = cv2.perspectiveTransform(
            source_point,
            transform,
        )[0, 0]
        x = min(X_MAX, max(0.0, float(mapped[0]) + self.offset_x))
        y = min(Y_MAX, max(0.0, float(mapped[1]) + self.offset_y))
        return x, y

    def map_machine_to_image(self, machine_x, machine_y):
        point = (float(machine_x), float(machine_y))
        if not (0 <= point[0] <= X_MAX and 0 <= point[1] <= Y_MAX):
            raise ValueError("Grid position is outside the configured work area.")
        target_point = np.asarray([[[point[0], point[1]]]], dtype=np.float32)
        mapped = cv2.perspectiveTransform(
            target_point,
            np.linalg.inv(self._transform),
        )[0, 0]
        return float(mapped[0]), float(mapped[1])


def generate_calibration_grid(rows=3, columns=3, margin=3.0):
    if (
        isinstance(rows, bool)
        or isinstance(columns, bool)
        or not isinstance(rows, int)
        or not isinstance(columns, int)
        or rows < 2
        or columns < 2
    ):
        raise ValueError("Calibration grid needs at least two rows and columns.")

    margin = float(margin)
    if not np.isfinite(margin) or margin < 0:
        raise ValueError("Calibration grid margin must be a finite nonnegative number.")
    if 2 * margin >= min(X_MAX, Y_MAX):
        raise ValueError("Calibration grid margin leaves no usable work area.")

    x_positions = np.linspace(margin, X_MAX - margin, rows)
    y_positions = np.linspace(margin, Y_MAX - margin, columns)
    points = []
    for row, x in enumerate(x_positions):
        row_y_positions = y_positions if row % 2 == 0 else y_positions[::-1]
        points.extend((float(x), float(y)) for y in row_y_positions)
    return tuple(points)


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
