import tempfile
import unittest
from pathlib import Path

from calibration_profile import load_profile, save_profile, validate_profile


class CalibrationProfileTests(unittest.TestCase):
    def setUp(self):
        self.profile = {
            "version": 1,
            "camera_index": 2,
            "frame_size": [640, 480],
            "corners": [[100, 100], [500, 120], [520, 400], [80, 420]],
            "offset_x": 0.4,
            "offset_y": -0.2,
        }

    def test_round_trips_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "calibration.json"
            save_profile(self.profile, path)

            self.assertEqual(load_profile(path), validate_profile(self.profile))

    def test_rejects_unknown_version(self):
        profile = dict(self.profile, version=99)

        with self.assertRaisesRegex(ValueError, "version"):
            validate_profile(profile)

    def test_rejects_non_finite_coordinates(self):
        profile = dict(self.profile)
        profile["corners"] = [[float("nan"), 100]] + self.profile["corners"][1:]

        with self.assertRaisesRegex(ValueError, "finite"):
            validate_profile(profile)


if __name__ == "__main__":
    unittest.main()
