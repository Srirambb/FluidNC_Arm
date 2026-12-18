import unittest

import cv2
import numpy as np

from app_config import X_MAX, Y_MAX
from camera_mapping import (
    WorkAreaCalibration,
    detect_red_marker,
    generate_calibration_grid,
)


class WorkAreaCalibrationTests(unittest.TestCase):
    def setUp(self):
        self.corners = [
            (100, 100),
            (500, 120),
            (520, 400),
            (80, 420),
        ]
        self.calibration = WorkAreaCalibration((640, 480), self.corners)

    def test_maps_four_corners_to_xy_work_area(self):
        expected = [
            (self.corners[0], (0.0, 34.0)),
            (self.corners[1], (34.0, 34.0)),
            (self.corners[2], (34.0, 0.0)),
            (self.corners[3], (0.0, 0.0)),
        ]

        for image_point, machine_point in expected:
            with self.subTest(image_point=image_point):
                mapped = self.calibration.map_to_machine(
                    *image_point,
                    (640, 480),
                )
                self.assertAlmostEqual(mapped[0], machine_point[0], places=3)
                self.assertAlmostEqual(mapped[1], machine_point[1], places=3)

    def test_maps_work_area_center(self):
        machine_corners = np.asarray(
            [
                [0.0, Y_MAX],
                [X_MAX, Y_MAX],
                [X_MAX, 0.0],
                [0.0, 0.0],
            ],
            dtype=np.float32,
        )
        image_center = cv2.perspectiveTransform(
            np.asarray([[[17.0, 17.0]]], dtype=np.float32),
            np.linalg.inv(
                cv2.getPerspectiveTransform(
                    np.asarray(self.corners, dtype=np.float32),
                    machine_corners,
                )
            ),
        )[0, 0]
        x, y = self.calibration.map_to_machine(
            image_center[0],
            image_center[1],
            (640, 480),
        )

        self.assertAlmostEqual(x, 17.0, delta=0.2)
        self.assertAlmostEqual(y, 17.0, delta=0.2)

    def test_maps_machine_grid_point_back_to_camera_image(self):
        image_point = self.calibration.map_machine_to_image(17.0, 17.0)
        machine_point = self.calibration.map_to_machine(
            *image_point,
            (640, 480),
        )

        self.assertAlmostEqual(machine_point[0], 17.0, delta=0.1)
        self.assertAlmostEqual(machine_point[1], 17.0, delta=0.1)

    def test_applies_offsets_and_clamps_to_work_area(self):
        calibration = WorkAreaCalibration(
            (640, 480),
            self.corners,
            offset_x=1.5,
            offset_y=-2.0,
        )

        mapped = calibration.map_to_machine(*self.corners[0], (640, 480))
        self.assertAlmostEqual(mapped[0], 1.5, places=3)
        self.assertAlmostEqual(mapped[1], 32.0, places=3)

        mapped = calibration.map_to_machine(*self.corners[1], (640, 480))
        self.assertAlmostEqual(mapped[0], X_MAX, places=3)
        self.assertAlmostEqual(mapped[1], Y_MAX - 2.0, places=3)

    def test_rejects_non_finite_offsets(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            WorkAreaCalibration(
                (640, 480),
                self.corners,
                offset_x=float("nan"),
            )

    def test_rejects_taps_outside_calibrated_area(self):
        with self.assertRaisesRegex(ValueError, "Tap inside"):
            self.calibration.map_to_machine(20, 20, (640, 480))

    def test_rejects_changed_camera_resolution(self):
        with self.assertRaisesRegex(ValueError, "resolution changed"):
            self.calibration.map_to_machine(300, 260, (1280, 720))

    def test_rejects_invalid_corner_order(self):
        with self.assertRaisesRegex(ValueError, "convex"):
            WorkAreaCalibration(
                (640, 480),
                [
                    (100, 100),
                    (500, 400),
                    (520, 120),
                    (80, 420),
                ],
            )

    def test_detects_the_center_of_a_red_marker(self):
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        cv2.circle(frame, (63, 42), 8, (0, 0, 255), -1)

        marker = detect_red_marker(frame)

        self.assertIsNotNone(marker)
        self.assertAlmostEqual(marker[0], 63.0, delta=0.5)
        self.assertAlmostEqual(marker[1], 42.0, delta=0.5)

    def test_returns_no_marker_when_red_is_absent(self):
        frame = np.zeros((100, 120, 3), dtype=np.uint8)

        self.assertIsNone(detect_red_marker(frame))

    def test_generates_nine_grid_points_inside_the_requested_margin(self):
        points = generate_calibration_grid(3, 3, 3.0)

        self.assertEqual(len(points), 9)
        self.assertEqual(points[0], (3.0, 3.0))
        self.assertEqual(points[2], (3.0, 31.0))
        self.assertEqual(points[-1], (31.0, 31.0))
        self.assertTrue(
            all(
                3.0 <= x <= X_MAX - 3.0 and 3.0 <= y <= Y_MAX - 3.0
                for x, y in points
            )
        )

    def test_uses_learned_grid_mapping_for_camera_points(self):
        source_corners = np.asarray(self.corners, dtype=np.float32)
        machine_corners = np.asarray(
            [
                [0.0, Y_MAX],
                [X_MAX, Y_MAX],
                [X_MAX, 0.0],
                [0.0, 0.0],
            ],
            dtype=np.float32,
        )
        grid = generate_calibration_grid(3, 3, 4.0)
        inverse_transform = cv2.getPerspectiveTransform(
            machine_corners,
            source_corners,
        )
        image_points = cv2.perspectiveTransform(
            np.asarray([grid], dtype=np.float32),
            inverse_transform,
        )[0]
        mapping_points = [
            (
                tuple(image_point),
                (machine_point[0] + 1.0, machine_point[1] - 0.5),
            )
            for image_point, machine_point in zip(image_points, grid)
        ]
        calibration = WorkAreaCalibration(
            (640, 480),
            self.corners,
            mapping_points=mapping_points,
        )
        image_center = cv2.perspectiveTransform(
            np.asarray([[[17.0, 17.0]]], dtype=np.float32),
            inverse_transform,
        )[0, 0]

        mapped = calibration.map_to_machine(
            image_center[0],
            image_center[1],
            (640, 480),
        )

        self.assertAlmostEqual(mapped[0], 18.0, delta=0.1)
        self.assertAlmostEqual(mapped[1], 16.5, delta=0.1)


if __name__ == "__main__":
    unittest.main()
