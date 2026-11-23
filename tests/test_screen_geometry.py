import unittest

from ios_mcp.hid import HidController
from ios_mcp.screen import _display_geometry


class ScreenGeometryTests(unittest.TestCase):
    def test_ipad_display_zoom_and_all_four_touch_directions(self):
        display = {
            "nativeOrientation": "rot270",
            "nativeSize": [2388, 1668],
            "pointScale": 2,
            "currentMode": {"size": [2778, 1940]},
        }
        for orientation, expected_size, expected_touch in (
            ("rot0", (1389, 970), (16384, 13107)),
            ("rot90", (970, 1389), (13107, 49151)),
            ("rot180", (1389, 970), (49151, 52428)),
            ("rot270", (970, 1389), (52428, 16384)),
        ):
            with self.subTest(orientation=orientation):
                size, rotation = _display_geometry(
                    {**display, "currentOrientation": orientation}, "iPad14,4"
                )
                self.assertEqual(size, expected_size)
                width, height = size
                self.assertEqual(
                    HidController._normalise(width / 5, height * 3 / 4, width, height, rotation),
                    expected_touch,
                )

    def test_rotated_iphone_keeps_reported_point_scale(self):
        size, rotation = _display_geometry(
            {"currentOrientation": "rot90", "currentMode": {"size": [884, 1920], "preferredUIScale": 2}},
            "iPhone17,1",
        )
        self.assertEqual((size, rotation), ((960, 442), 90))
