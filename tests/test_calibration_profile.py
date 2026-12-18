import tempfile
import unittest
from pathlib import Path

from calibration_profile import load_profile, save_profile, validate_profile


class CalibrationProfileTests(unittest.TestCase):
    def setUp(self):
        self.profile = {
            "version": 2,
            "camera_index": 2,
            "frame_size": [640, 480],
            "corners": [[100, 100], [500, 120], [520, 400], [80, 420]],
            "offset_x": 0.4,
            "offset_y": -0.2,
            "mapping_points": [
                {"image": [120, 120], "machine": [3, 3]},
                {"image": [300, 120], "machine": [17, 3]},
                {"image": [480, 120], "machine": [31, 3]},
                {"image": [120, 240], "machine": [3, 17]},
                {"image": [300, 240], "machine": [17, 17]},
                {"image": [480, 240], "machine": [31, 17]},
                {"image": [120, 360], "machine": [3, 31]},
                {"image": [300, 360], "machine": [17, 31]},
                {"image": [480, 360], "machine": [31, 31]},
            ],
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

    def test_accepts_legacy_profile_without_learned_points(self):
        profile = dict(self.profile, version=1)
        profile.pop("mapping_points")

        validated = validate_profile(profile)

        self.assertEqual(validated["version"], 1)
        self.assertEqual(validated["mapping_points"], [])

    def test_rejects_non_finite_coordinates(self):
        profile = dict(self.profile)
        profile["corners"] = [[float("nan"), 100]] + self.profile["corners"][1:]

        with self.assertRaisesRegex(ValueError, "finite"):
            validate_profile(profile)

    def test_rejects_non_finite_learned_points(self):
        profile = dict(self.profile)
        profile["mapping_points"] = [
            {"image": [float("nan"), 120], "machine": [3, 3]}
        ] * 4

        with self.assertRaisesRegex(ValueError, "finite"):
            validate_profile(profile)


if __name__ == "__main__":
    unittest.main()
