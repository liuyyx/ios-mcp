from __future__ import annotations

import unittest
from unittest.mock import patch

import ios_mcp.hid as hid_module
from ios_mcp.hid import ASCII_TO_HID, KEY_LEFT_SHIFT, HidController


class _KeyboardService:
    def __init__(self) -> None:
        self.reports: list[tuple[int, ...]] = []

    async def send_keyboard(self, _keyboard_id: int, keys) -> None:
        self.reports.append(tuple(keys))


class KeyboardInputTests(unittest.IsolatedAsyncioTestCase):
    async def test_shift_is_established_before_shifted_character(self) -> None:
        service = _KeyboardService()
        rsd = object()
        controller = HidController()
        controller._service = service
        controller._rsd = rsd
        controller._keyboard_id = 1

        async def fake_get_rsd(_udid: str):
            return rsd

        with patch.object(hid_module, "get_rsd", fake_get_rsd):
            await controller.input_text(":")

        usage, shift = ASCII_TO_HID[":"]
        self.assertTrue(shift)
        self.assertEqual(service.reports, [
            (KEY_LEFT_SHIFT,),
            (KEY_LEFT_SHIFT, usage),
            (),
        ])


if __name__ == "__main__":
    unittest.main()
