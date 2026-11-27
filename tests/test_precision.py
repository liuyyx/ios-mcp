from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import cv2
import numpy as np

from ios_mcp.device import IosMcpError
from ios_mcp.hid import HidController
from ios_mcp.vision import (
    TextHit,
    _crop_to_region,
    _ocr_sync,
    find_text_payload,
    normalize_text,
    ocr_hits,
    scale_to_points,
)


class CoordinatePrecisionTests(unittest.TestCase):
    def test_scale_to_points_preserves_fractional_points(self) -> None:
        self.assertEqual(scale_to_points(1, 1, (1125, 2436), (375, 812)), (0.33, 0.33))
        hit = TextHit("Settings", 0.99, 10, 20, 21, 40)
        payload = hit.to_payload((1125, 2436), (375, 812))
        self.assertEqual(payload["point"], {"x": 5.17, "y": 10.0})

    def test_hid_normalises_fractional_points_without_intermediate_rounding(self) -> None:
        self.assertEqual(HidController._normalise(33.333, 66.666, 100, 200), (21845, 21845))

    def test_hid_rejects_non_finite_coordinates(self) -> None:
        with self.assertRaises(IosMcpError):
            HidController._normalise(float("nan"), 10, 375, 812)
        with self.assertRaises(IosMcpError):
            HidController._normalise(10, float("inf"), 375, 812)


class OcrPrecisionTests(unittest.TestCase):
    def test_unicode_matching_ignores_width_case_and_whitespace(self) -> None:
        self.assertEqual(normalize_text("  Ａｐｐ　Store "), "appstore")

    def test_region_crop_uses_logical_points(self) -> None:
        image = np.zeros((2436, 1125, 3), dtype=np.uint8)
        cropped, offset = _crop_to_region(image, [37.5, 81.2, 37.5, 81.2], (375, 812))
        self.assertEqual(offset, (112, 243))
        self.assertEqual(cropped.shape[:2], (245, 113))

    def test_invalid_region_is_rejected(self) -> None:
        image = np.zeros((2436, 1125, 3), dtype=np.uint8)
        with self.assertRaises(IosMcpError):
            _crop_to_region(image, [350, 0, 50, 20], (375, 812))

    def test_ocr_filters_low_confidence_and_blank_results(self) -> None:
        result = [
            ([[0, 0], [10, 0], [10, 10], [0, 10]], "visible", 0.9),
            ([[0, 0], [10, 0], [10, 10], [0, 10]], "noisy", 0.4),
            ([[0, 0], [10, 0], [10, 10], [0, 10]], " ", 0.99),
        ]
        engine = MagicMock(return_value=(result, None))
        with patch("ios_mcp.vision._get_ocr_engine", return_value=engine):
            hits = _ocr_sync(np.zeros((20, 20, 3), dtype=np.uint8), 0.5)
        self.assertEqual([hit.text for hit in hits], ["visible"])


class OcrAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_region_hits_are_translated_back_to_full_screen(self) -> None:
        image = np.zeros((2436, 1125, 3), dtype=np.uint8)
        encoded = cv2.imencode(".png", image)[1].tobytes()
        regional_hit = TextHit("Settings", 0.99, 1, 2, 11, 22)
        with (
            patch("ios_mcp.vision.capture_screenshot", new=AsyncMock(return_value=encoded)),
            patch("ios_mcp.vision.screen_size", new=AsyncMock(return_value=(375, 812))),
            patch("ios_mcp.vision._ocr_sync", return_value=[regional_hit]) as ocr,
        ):
            hits, pixel_size, point_size = await ocr_hits(
                region=[37.5, 81.2, 37.5, 81.2]
            )
        self.assertEqual((pixel_size, point_size), ((1125, 2436), (375, 812)))
        self.assertEqual((hits[0].left, hits[0].top), (113, 245))
        self.assertEqual(ocr.call_args.args[1], 0.0)

    async def test_find_text_uses_normalized_exact_matching(self) -> None:
        hit = TextHit("Ａｐｐ Store", 0.95, 30, 40, 130, 80)
        with patch(
            "ios_mcp.vision.ocr_hits",
            new=AsyncMock(return_value=([hit], (1125, 2436), (375, 812))),
        ):
            payload = await find_text_payload("appstore", exact=True, min_confidence=0.9)
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["matches"][0]["point"], {"x": 26.67, "y": 20.0})


if __name__ == "__main__":
    unittest.main()
