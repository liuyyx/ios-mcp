"""放大工具（ios_zoom / ios_precise_tap）的几何测试。"""

from __future__ import annotations

import unittest

from PIL import Image

from ios_mcp import magnify


def _screen(width_pt: int = 375, height_pt: int = 812, factor: int = 3):
    pixel = (width_pt * factor, height_pt * factor)
    return Image.new("RGB", pixel, (250, 250, 245)), pixel, (width_pt, height_pt)


class RoiTests(unittest.TestCase):
    def test_roi_matches_center_and_point_size(self) -> None:
        _, pixel, point = _screen()
        roi = magnify.compute_roi(187.5, 400.0, 24, pixel, point)

        self.assertAlmostEqual(roi.px_per_pt, 3.0)
        self.assertAlmostEqual(roi.left_pt, 163.3, delta=0.4)
        self.assertAlmostEqual(roi.right_pt, 211.7, delta=0.4)
        self.assertAlmostEqual(roi.top_pt, 376.0, delta=0.4)
        self.assertAlmostEqual(roi.bottom_pt, 424.0, delta=0.4)
        self.assertAlmostEqual(roi.width_px, 144, delta=1)

    def test_roi_clamps_to_screen_edges(self) -> None:
        _, pixel, point = _screen()
        roi = magnify.compute_roi(3, 2, 40, pixel, point)

        self.assertEqual(roi.left_px, 0)
        self.assertEqual(roi.top_px, 0)
        self.assertEqual(roi.left_pt, 0)
        self.assertEqual(roi.top_pt, 0)

    def test_roi_rejects_region_smaller_than_eight_pixels(self) -> None:
        with self.assertRaises(ValueError):
            magnify.compute_roi(10, 10, 2, (6, 6), (375, 812))


class MagnifyTests(unittest.TestCase):
    def test_output_width_stays_readable(self) -> None:
        photo, pixel, point = _screen()

        small = magnify.compute_roi(187.5, 400.0, 4, pixel, point)
        zoom_small = magnify.magnify(photo, small, scale=2.0, grid_pt=1.0)
        self.assertGreaterEqual(zoom_small.image.width, magnify._MIN_ZOOM_WIDTH - 1)
        self.assertLessEqual(zoom_small.image.width, magnify._MAX_ZOOM_WIDTH + 1)

        large = magnify.compute_roi(187.5, 400.0, 400, pixel, point)
        zoom_large = magnify.magnify(photo, large, scale=30.0, grid_pt=20.0)
        self.assertLessEqual(zoom_large.image.width, magnify._MAX_ZOOM_WIDTH + 1)

    def test_point_mapping_matches_effective_scale(self) -> None:
        photo, pixel, point = _screen()
        roi = magnify.compute_roi(187.5, 400.0, 20, pixel, point)
        zoom = magnify.magnify(
            photo, roi, scale=6.0, grid_pt=5.0, marker_pt=(187.5, 400)
        )

        self.assertEqual(zoom.image.width, round(roi.width_px * zoom.scale))
        self.assertAlmostEqual(zoom.px_per_pt, roi.px_per_pt * zoom.scale)

    def test_thumbnail_and_comparison_sizes(self) -> None:
        photo, pixel, point = _screen()
        roi = magnify.compute_roi(187.5, 400.0, 16, pixel, point)

        thumb = magnify.thumbnail_with_roi(photo, roi, width=420)
        self.assertEqual(thumb.width, 420)
        self.assertEqual(thumb.height, round(photo.height * 420 / photo.width))

        zoom = magnify.magnify(photo, roi, scale=6.0, grid_pt=2.0)
        pair = magnify.side_by_side(zoom.image, zoom.image)
        self.assertEqual(pair.width, zoom.image.width * 2 + 12)
        self.assertEqual(pair.height, zoom.image.height)


if __name__ == "__main__":
    unittest.main()
