import unittest

from app_config import X_MAX, Y_MAX
from main_window import canvas_point_to_machine


class XYCanvasMappingTests(unittest.TestCase):
    def test_horizontal_canvas_position_maps_to_y(self):
        bounds = (10, 20, 110, 220)

        self.assertEqual(
            canvas_point_to_machine(110, 120, bounds),
            (X_MAX / 2, Y_MAX),
        )

    def test_vertical_canvas_position_maps_to_x(self):
        bounds = (10, 20, 110, 220)

        self.assertEqual(
            canvas_point_to_machine(60, 20, bounds),
            (X_MAX, Y_MAX / 2),
        )


if __name__ == "__main__":
    unittest.main()
