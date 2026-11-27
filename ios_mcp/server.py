"""MCP server entry point for iPhone control over USB.

Run with::

    python -m ios_mcp.server                     # stdio for local MCP clients
    python -m ios_mcp.server --transport sse     # HTTP/SSE on 127.0.0.1:8000

After installation, the equivalent command is ``ios-mcp``.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import io
import json
import logging
import os
import sys
from collections.abc import AsyncIterator, Sequence
from typing import Any, NoReturn, Optional

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings as _FastMCPSettings
from mcp.types import CallToolResult, ImageContent, TextContent
from PIL import Image

from . import __version__, magnify as magnify_mod, vision
from .device import IosMcpError, friendly_error, list_ios_devices, manager
from .hid import hid
from .screen import capture_screenshot, screenshot_base64, screen_size

# mcp 1.26.0 的 Settings.lifespan 含未解析的前向引用，传入 lifespan 时会触发
# pydantic-settings 的 IncompleteFieldDefinitionWarning。提前重建模型消除噪音。
_FastMCPSettings.model_rebuild()

logger = logging.getLogger(__name__)

INSTRUCTIONS = """\
Control one paired, unlocked iPhone (iOS 17+) over USB.

- Tool coordinates use logical points; call ios_screen_size to query them.
  Screenshots use physical pixels. The point returned by OCR and template
  matching is already converted to logical points and can be tapped directly.
- Tap, swipe, scroll, text input, and key tools automatically return a
  post-action screenshot so you can verify the UI change.
- Prefer ios_describe or ios_find_text for localization. For home-screen icons,
  ios_tap_text(label, offset_y=-48) taps above the label. For unlabeled icons,
  confirm the location with ios_find_image before calling ios_tap_image.
- Guessing coordinates from a downscaled screenshot is unreliable. When you must
  tap by hand, call ios_zoom first: it returns the full screen with a red ROI box
  plus a magnified crop labelled in absolute logical points. Call it again with a
  smaller radius for a second-level zoom, then tap the coordinate you read.
- After a manual tap that may be off target, use ios_precise_tap: it taps and
  returns the same region enlarged before and after, so the landing point is
  visible and can be corrected immediately.
- Touch and keyboard injection require Developer Mode. The first call opens a
  media stream for HID authentication and may take 1-3 seconds longer.
- Unlock the device first: screenshots and touches fail on the lock screen.
"""


@contextlib.asynccontextmanager
async def _lifespan(_server: FastMCP) -> AsyncIterator[None]:
    """进程退出时关闭 HID 媒体流和 RSD tunnel。"""
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            await hid.close()
        with contextlib.suppress(Exception):
            await manager.close()


mcp = FastMCP("ios-control", instructions=INSTRUCTIONS, lifespan=_lifespan)


def _fail(exc: BaseException) -> NoReturn:
    """把底层异常转换成带操作建议的 MCP 工具错误。"""
    error = friendly_error(exc)
    raise error from exc


def _encode_image(png: bytes, image_format: str, quality: int) -> tuple[bytes, str]:
    """按需把 PNG 截图编码为 JPEG；转换失败时保留原 PNG。"""
    if image_format == "jpeg" and png.startswith(b"\x89PNG\r\n\x1a\n"):
        try:
            with Image.open(io.BytesIO(png)) as image:
                output = io.BytesIO()
                image.convert("RGB").save(
                    output, format="JPEG", quality=quality, optimize=True
                )
                return output.getvalue(), "image/jpeg"
        except Exception:  # noqa: BLE001
            logger.debug("JPEG 转换失败，改为返回 PNG", exc_info=True)
    return png, "image/png"


async def _action_result(
    message: str,
    udid: str,
    settle_ms: int,
    image_format: str = "jpeg",
    quality: int = 85,
) -> CallToolResult:
    """等待界面稳定后，把操作成功消息和反馈截图一起返回。"""
    if settle_ms > 0:
        await asyncio.sleep(settle_ms / 1000)
    try:
        png = await capture_screenshot(udid)
    except Exception as exc:  # noqa: BLE001 - 截图失败不能抹掉已成功的操作
        summary = str(friendly_error(exc)).strip().splitlines()[0]
        return CallToolResult(
            content=[
                TextContent(type="text", text=f"{message}\n（截图失败：{summary}）")
            ]
        )

    encoded, mime_type = _encode_image(png, image_format, quality)
    return CallToolResult(
        content=[
            TextContent(type="text", text=message),
            ImageContent(
                type="image",
                data=base64.b64encode(encoded).decode("ascii"),
                mimeType=mime_type,
            ),
        ]
    )


@mcp.tool()
async def ios_list_devices() -> list[dict[str, Any]]:
    """List iPhones connected over USB.

    Return a JSON array. Each item contains:
    - udid: unique device identifier
    - name: device name (may be a placeholder while locked or untrusted)
    - ios_version: iOS version, for example "18.2"
    - connected: whether the device is currently connected
    """
    try:
        return await list_ios_devices()
    except Exception as exc:  # noqa: BLE001
        _fail(exc)


@mcp.tool()
async def ios_screenshot(udid: str = "", image_format: str = "png") -> CallToolResult:
    """Capture the current iPhone screen and return an image and pixel size.

    :param udid: target device UDID; empty selects the first USB device.
    :param image_format: png (lossless, default) or jpeg (smaller).
    """
    try:
        png = await capture_screenshot(udid)
        with Image.open(io.BytesIO(png)) as image:
            width, height = image.size
        encoded, mime_type = _encode_image(png, image_format, 85)
        return CallToolResult(
            content=[
                TextContent(
                    type="text", text=f"✅ 截图成功：{width} × {height} 物理像素"
                ),
                ImageContent(
                    type="image",
                    data=base64.b64encode(encoded).decode("ascii"),
                    mimeType=mime_type,
                ),
            ]
        )
    except Exception as exc:  # noqa: BLE001
        _fail(exc)


@mcp.tool()
async def ios_screenshot_base64(udid: str = "") -> str:
    """Return a screenshot as raw base64 PNG without a data: prefix.

    :param udid: target device UDID; empty selects the first USB device.
    """
    try:
        return await screenshot_base64(udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)


@mcp.tool()
async def ios_tap(
    x: float, y: float, udid: str = "", settle_ms: int = 600
) -> CallToolResult:
    """Tap logical point (x, y) once and return a post-action screenshot.

    Fractional coordinates are preserved; no intermediate integer rounding is
    applied before conversion to HID coordinates.

    :param x: logical X coordinate, from 0 to the screen width.
    :param y: logical Y coordinate, from 0 to the screen height.
    :param udid: target device UDID; empty selects the first USB device.
    :param settle_ms: UI settle delay before the screenshot; 0 captures now.
    """
    try:
        await hid.tap(x, y, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return await _action_result(f"✅ 点击成功：({x}, {y})", udid, settle_ms)


def _image_block(png: bytes, mime_type: str = "image/png") -> ImageContent:
    """把 PNG 字节包成 MCP 图像内容。"""
    return ImageContent(
        type="image",
        data=base64.b64encode(png).decode("ascii"),
        mimeType=mime_type,
    )


def _png_bytes(image: Image.Image) -> bytes:
    """把 PIL 图像编码为 PNG。"""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


async def _grab(udid: str) -> tuple[Image.Image, tuple[int, int]]:
    """截一张图并返回 (图像, 物理像素尺寸)。"""
    png = await capture_screenshot(udid)
    with Image.open(io.BytesIO(png)) as image:
        photo = image.convert("RGB")
    return photo, photo.size


def _zoom_summary(title: str, zoom: magnify_mod.Zoom, note: str = "") -> str:
    """放大结果的可读说明，包含坐标换算公式。"""
    roi = zoom.roi
    lines = [
        title,
        f"ROI（逻辑点）：x {roi.left_pt:.1f}–{roi.right_pt:.1f}，"
        f"y {roi.top_pt:.1f}–{roi.bottom_pt:.1f}",
        f"放大 {zoom.scale:.2f}x；1 逻辑点 = {zoom.px_per_pt:.2f} 放大图像素"
        f"（放大图 {zoom.image.width}×{zoom.image.height}）",
        f"换算：逻辑点 X = {roi.left_pt:.1f} + 放大图像素 X / "
        f"{zoom.px_per_pt:.2f}；逻辑点 Y = {roi.top_pt:.1f} + "
        f"放大图像素 Y / {zoom.px_per_pt:.2f}",
    ]
    if note:
        lines.append(note)
    return "\n".join(lines)


@mcp.tool()
async def ios_zoom(
    x: float,
    y: float,
    radius: float = 24.0,
    scale: float = 6.0,
    grid_pt: float = 5.0,
    udid: str = "",
) -> CallToolResult:
    """Zoom into one screen region: full screenshot with ROI box + magnified crop.

    The magnified crop is drawn in logical points: every grid cell is ``grid_pt``
    points, the labels are absolute logical coordinates, and a blue crosshair
    marks (x, y). Read the exact coordinate off the labels, then call ios_tap.

    For a second-level zoom, call again with a smaller ``radius`` (for example 8)
    around the point you just read.

    :param x: center X in logical points.
    :param y: center Y in logical points.
    :param radius: half width of the region in logical points (2-400).
    :param scale: requested magnification; width stays within 720-1400 pixels.
    :param grid_pt: grid spacing in logical points.
    :param udid: target device UDID; empty selects the first USB device.
    """
    try:
        photo, pixel_size = await _grab(udid)
        point_size = await screen_size(udid)
        roi = magnify_mod.compute_roi(x, y, radius, pixel_size, point_size)
        zoom = magnify_mod.magnify(
            photo, roi, scale=scale, grid_pt=grid_pt, marker_pt=(x, y)
        )
        thumb = magnify_mod.thumbnail_with_roi(photo, roi)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)

    summary = _zoom_summary(
        f"✅ 放大预览：中心 ({x}, {y})，半径 {radius} 逻辑点",
        zoom,
        note="再调用一次 ios_zoom 并调小 radius，即可二级放大。",
    )
    return CallToolResult(
        content=[
            TextContent(type="text", text=summary),
            _image_block(_png_bytes(thumb)),
            _image_block(_png_bytes(zoom.image)),
        ]
    )


@mcp.tool()
async def ios_precise_tap(
    x: float,
    y: float,
    radius: float = 16.0,
    scale: float = 8.0,
    grid_pt: float = 2.0,
    udid: str = "",
    settle_ms: int = 600,
) -> CallToolResult:
    """Tap (x, y) and show the same region enlarged before and after the tap.

    The result contains the full screenshot with the ROI box plus two magnified
    crops of the same region (left: before, right: after). Use it when a plain
    ios_tap misses: the landing point and the UI response are directly visible,
    and the grid labels let you correct the coordinate and tap again.

    :param x: logical X of the tap point.
    :param y: logical Y of the tap point.
    :param radius: half width of the enlarged region in logical points.
    :param scale: requested magnification; width stays within 720-1400 pixels.
    :param grid_pt: grid spacing in logical points.
    :param udid: target device UDID; empty selects the first USB device.
    :param settle_ms: UI settle delay before the after screenshot.
    """
    try:
        before, pixel_size = await _grab(udid)
        point_size = await screen_size(udid)
        roi = magnify_mod.compute_roi(x, y, radius, pixel_size, point_size)
        before_zoom = magnify_mod.magnify(
            before, roi, scale=scale, grid_pt=grid_pt, marker_pt=(x, y)
        )
    except Exception as exc:  # noqa: BLE001
        _fail(exc)

    try:
        await hid.tap(x, y, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)

    if settle_ms > 0:
        await asyncio.sleep(settle_ms / 1000)

    try:
        after, after_size = await _grab(udid)
        if after_size != pixel_size:
            roi = magnify_mod.compute_roi(
                x, y, radius, after_size, point_size
            )
        after_zoom = magnify_mod.magnify(
            after, roi, scale=scale, grid_pt=grid_pt, marker_pt=(x, y)
        )
        comparison = magnify_mod.side_by_side(before_zoom.image, after_zoom.image)
        thumb = magnify_mod.thumbnail_with_roi(after, roi)
    except Exception as exc:  # noqa: BLE001 - 点击已生效，不因对比图失败而报错
        summary = str(friendly_error(exc)).strip().splitlines()[0]
        return CallToolResult(
            content=[
                TextContent(
                    type="text",
                    text=f"✅ 点击成功：({x}, {y})\n（对比图生成失败：{summary}）",
                )
            ]
        )

    summary = _zoom_summary(
        f"✅ 精确点击：({x}, {y})；对比图左 = 点击前，右 = 点击后",
        before_zoom,
        note="若右图落点仍偏，按标签读到正确坐标后用同一工具再点一次。",
    )
    return CallToolResult(
        content=[
            TextContent(type="text", text=summary),
            _image_block(_png_bytes(thumb)),
            _image_block(_png_bytes(comparison)),
        ]
    )


@mcp.tool()
async def ios_swipe(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    duration_ms: int = 300,
    udid: str = "",
    settle_ms: int = 600,
) -> CallToolResult:
    """Swipe from (x1, y1) to (x2, y2), then return a screenshot.

    :param x1: start logical X coordinate.
    :param y1: start logical Y coordinate.
    :param x2: end logical X coordinate.
    :param y2: end logical Y coordinate.
    :param duration_ms: gesture duration in milliseconds, clamped to 50-10000.
    :param udid: target device UDID; empty selects the first USB device.
    :param settle_ms: UI settle delay before the screenshot; 0 captures now.
    """
    try:
        await hid.swipe(x1, y1, x2, y2, duration_ms, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return await _action_result(
        f"✅ 滑动成功：({x1}, {y1}) → ({x2}, {y2})，{duration_ms}ms",
        udid,
        settle_ms,
    )


@mcp.tool()
async def ios_scroll(
    direction: str, amount: int = 1, udid: str = "", settle_ms: int = 600
) -> CallToolResult:
    """Swipe from the screen center to scroll content, then return a screenshot.

    :param direction: up / down / left / right (Chinese directions also work).
    :param amount: number of consecutive swipes, from 1 to 10.
    :param udid: target device UDID; empty selects the first USB device.
    :param settle_ms: UI settle delay before the screenshot; 0 captures now.
    """
    try:
        await hid.scroll(direction, amount, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return await _action_result(f"✅ 滚动成功：{direction} × {amount}", udid, settle_ms)


@mcp.tool()
async def ios_input_text(
    text: str, udid: str = "", settle_ms: int = 600
) -> CallToolResult:
    """Type into the current focus and return a post-action screenshot.

    ASCII uses a virtual keyboard. Text containing non-ASCII characters is
    written to the iPhone clipboard and pasted with Cmd+V, overwriting the
    previous clipboard contents.

    :param text: text to enter; newline and tab are supported for ASCII input.
    :param udid: target device UDID; empty selects the first USB device.
    :param settle_ms: UI settle delay before the screenshot; 0 captures now.
    """
    try:
        await hid.input_text(text, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return await _action_result(f"✅ 已输入 {len(text)} 个字符", udid, settle_ms)


@mcp.tool()
async def ios_press_key(
    key: str, udid: str = "", settle_ms: int = 600
) -> CallToolResult:
    """Press and release an iPhone hardware key, then return a screenshot.

    :param key: home / volume_up / volume_down / lock / siri.
    :param udid: target device UDID; empty selects the first USB device.
    :param settle_ms: UI settle delay before the screenshot; 0 captures now.
    """
    try:
        await hid.press_key(key, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return await _action_result(f"✅ 已按下按键：{key}", udid, settle_ms)


@mcp.tool()
async def ios_ocr(
    udid: str = "",
    min_confidence: float = 0.0,
    region: Optional[list[float]] = None,
) -> dict[str, Any]:
    """Recognize screen text and return pixel boxes and tappable logical points.

    :param udid: target device UDID; empty selects the first USB device.
    :param min_confidence: minimum OCR confidence from 0 to 1; 0 keeps all.
    :param region: optional [x, y, width, height] crop in logical points.
    """
    try:
        return await vision.ocr_screen_payload(udid, min_confidence, region)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)


@mcp.tool()
async def ios_find_text(
    text: str,
    udid: str = "",
    exact: bool = False,
    min_confidence: float = 0.0,
    region: Optional[list[float]] = None,
) -> dict[str, Any]:
    """Find text on the current screen and return matching locations.

    Matching normalizes Unicode width, case, and whitespace.

    :param text: text to find.
    :param udid: target device UDID; empty selects the first USB device.
    :param exact: True requires a full normalized match; False allows substrings.
    :param min_confidence: minimum OCR confidence from 0 to 1.
    :param region: optional [x, y, width, height] crop in logical points.
    """
    try:
        return await vision.find_text_payload(
            text, udid, exact, min_confidence, region
        )
    except Exception as exc:  # noqa: BLE001
        _fail(exc)


@mcp.tool()
async def ios_tap_text(
    text: str,
    udid: str = "",
    exact: bool = False,
    index: int = 0,
    offset_y: float = 0,
    settle_ms: int = 600,
    min_confidence: float = 0.0,
    region: Optional[list[float]] = None,
    offset_x: float = 0,
) -> CallToolResult:
    """Find screen text, tap its center with optional offsets, and return a screenshot.

    For home-screen icons, offset_y=-48 usually taps the icon above its label.
    Inspect multiple matches first; use index or region to disambiguate them.

    :param text: text to find and tap.
    :param udid: target device UDID; empty selects the first USB device.
    :param exact: True requires a full match; False allows substrings.
    :param index: zero-based match index.
    :param offset_y: vertical logical-point offset from the text center.
    :param settle_ms: UI settle delay before the screenshot; 0 captures now.
    :param min_confidence: minimum OCR confidence from 0 to 1.
    :param region: optional [x, y, width, height] crop in logical points.
    :param offset_x: horizontal logical-point offset from the text center.
    """
    try:
        payload = await vision.find_text_payload(
            text, udid, exact, min_confidence, region
        )
        count = payload["count"]
        if count == 0:
            screen = await vision.ocr_screen_payload(udid, min_confidence, region)
            recognized = "、".join(
                item["text"] for item in screen["texts"][:5]
            ) or "无"
            raise IosMcpError(
                f"未找到文本 {text!r}；当前界面识别到：{recognized}"
            )
        if not 0 <= index < count:
            raise IosMcpError(
                f"文本 {text!r} 共有 {count} 个匹配项，index={index} 越界。"
            )
        point = payload["matches"][index]["point"]
        tap_x, tap_y = point["x"] + offset_x, point["y"] + offset_y
        await hid.tap(tap_x, tap_y, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return await _action_result(
        f"✅ 已点击文本「{text}」：({tap_x}, {tap_y})", udid, settle_ms
    )


@mcp.tool()
async def ios_find_image(
    template_base64: str, udid: str = "", threshold: float = 0.8
) -> dict[str, Any]:
    """Match a template image on the current screen and return locations.

    :param template_base64: base64 PNG/JPEG template, with optional data: prefix.
    :param udid: target device UDID; empty selects the first USB device.
    :param threshold: normalized correlation threshold from 0 to 1.
    """
    try:
        return await vision.find_image_payload(template_base64, udid, threshold)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)


@mcp.tool()
async def ios_tap_image(
    template_base64: str,
    udid: str = "",
    threshold: float = 0.8,
    index: int = 0,
    settle_ms: int = 600,
) -> CallToolResult:
    """Tap the center of a template match and return a post-action screenshot.

    :param template_base64: base64 PNG/JPEG template, with optional data: prefix.
    :param udid: target device UDID; empty selects the first USB device.
    :param threshold: normalized correlation threshold from 0 to 1.
    :param index: zero-based match index.
    :param settle_ms: UI settle delay before the screenshot; 0 captures now.
    """
    try:
        payload = await vision.find_image_payload(template_base64, udid, threshold)
        count = payload["count"]
        if count == 0:
            raise IosMcpError(f"未找到模板图像（threshold={threshold}）。")
        if not 0 <= index < count:
            raise IosMcpError(
                f"模板图像共有 {count} 个匹配项，index={index} 越界。"
            )
        point = payload["matches"][index]["point"]
        tap_x, tap_y = point["x"], point["y"]
        await hid.tap(tap_x, tap_y, udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return await _action_result(
        f"✅ 已点击模板图像：({tap_x}, {tap_y})", udid, settle_ms
    )


@mcp.tool()
async def ios_describe(
    udid: str = "", max_texts: int = 80, min_confidence: float = 0.0
) -> CallToolResult:
    """Return one screenshot and OCR results derived from that same image.

    :param udid: target device UDID; empty selects the first USB device.
    :param max_texts: maximum text entries; 0 returns only the image.
    :param min_confidence: minimum OCR confidence from 0 to 1.
    """
    try:
        png = await capture_screenshot(udid)
        hits, pixel_size = await vision.ocr_bytes(png, min_confidence)
        point_size = await screen_size(udid)
        items = [hit.to_payload(pixel_size, point_size) for hit in hits]
        limit = max(0, max_texts)
        payload = {
            "pixel_size": {"width": pixel_size[0], "height": pixel_size[1]},
            "point_size": {"width": point_size[0], "height": point_size[1]},
            "count": len(items),
            "texts": items[:limit],
            "truncated": len(items) > limit,
        }
        return CallToolResult(
            content=[
                TextContent(
                    type="text", text=json.dumps(payload, ensure_ascii=False)
                ),
                ImageContent(
                    type="image",
                    data=base64.b64encode(png).decode("ascii"),
                    mimeType="image/png",
                ),
            ]
        )
    except Exception as exc:  # noqa: BLE001
        _fail(exc)


@mcp.tool()
async def ios_screen_size(udid: str = "") -> dict[str, int]:
    """Return the iPhone logical screen size in points for tool coordinates.

    :param udid: target device UDID; empty selects the first USB device.
    :returns: a dictionary such as ``{"width": 393, "height": 852}``.
    """
    try:
        width, height = await screen_size(udid)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return {"width": width, "height": height}


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="ios-mcp",
        description="Control an iPhone (iOS 17+, USB) through pymobiledevice3 over MCP.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "sse", "streamable-http"),
        default=os.getenv("IOS_MCP_TRANSPORT", "stdio"),
        help="MCP transport; stdio is the default for local clients.",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("IOS_MCP_HOST", "127.0.0.1"),
        help="SSE/HTTP listen address (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("IOS_MCP_PORT", "8000")),
        help="SSE/HTTP listen port (default: 8000).",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("IOS_MCP_LOG_LEVEL", "INFO"),
        choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
        help="Log level for stderr (default: INFO).",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> None:
    """解析参数并启动 MCP server。"""
    args = build_parser().parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("pymobiledevice3").setLevel(logging.WARNING)

    mcp.settings.host = args.host
    mcp.settings.port = args.port

    if args.transport == "stdio":
        logger.info("ios-mcp %s 已启动（stdio）", __version__)
    else:
        logger.info(
            "ios-mcp %s 已启动（%s，http://%s:%s）",
            __version__,
            args.transport,
            args.host,
            args.port,
        )
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
