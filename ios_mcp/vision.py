"""屏幕内容理解：OCR 文本定位、模板匹配与像素/逻辑坐标换算。

截图来自 ``ios_mcp.screen.capture_screenshot``，是物理像素（例如
1125x2436）；``ios_tap`` 等工具接收逻辑点（例如 375x812）。本模块负责
两者之间的换算，并给出可直接点击的坐标。
"""

from __future__ import annotations

import asyncio
import base64
import logging
import math
import threading
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional

import cv2
import numpy as np

from .device import IosMcpError
from .screen import capture_screenshot, screen_size

logger = logging.getLogger(__name__)

#: OCR 引擎是进程级单例，模型加载较慢，且不是线程安全的。
_ocr_engine: Any = None
_ocr_lock = threading.Lock()

#: 模板匹配默认阈值（归一化相关系数）。
DEFAULT_MATCH_THRESHOLD = 0.8
#: 提高检测输入的短边像素数，减少手机截图中小字号文本漏检。
OCR_DETECTION_LIMIT = 960


def _get_ocr_engine() -> Any:
    """惰性加载 RapidOCR（PP-OCR 的 onnxruntime 版本，离线、跨平台）。"""
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                try:
                    from rapidocr_onnxruntime import RapidOCR
                except Exception as exc:  # noqa: BLE001
                    raise IosMcpError(
                        "OCR 需要 rapidocr-onnxruntime。请运行："
                        "pip install rapidocr-onnxruntime"
                    ) from exc
                _ocr_engine = RapidOCR(det_limit_side_len=OCR_DETECTION_LIMIT)
    return _ocr_engine


def decode_image(data: bytes) -> np.ndarray:
    """把 PNG/JPEG 字节解码成 BGR ndarray。"""
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise IosMcpError("无法解码截图数据（不是有效的 PNG/JPEG）。")
    return image


def decode_base64_image(value: str) -> np.ndarray:
    """解码模板图片；允许带 ``data:image/png;base64,`` 前缀。"""
    text = value.strip()
    if "," in text and text.lower().startswith("data:"):
        text = text.split(",", 1)[1]
    try:
        raw = base64.b64decode(text, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise IosMcpError(f"模板图不是合法的 base64：{exc}") from exc
    return decode_image(raw)


@dataclass(frozen=True)
class TextHit:
    """一段 OCR 文本及其位置（物理像素）。"""

    text: str
    confidence: float
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.top + self.bottom) / 2)

    def to_payload(
        self, pixel_size: tuple[int, int], point_size: tuple[int, int]
    ) -> dict[str, Any]:
        """转成 MCP 返回用的字典，同时给出像素框和逻辑点。"""
        cx, cy = self.center
        px, py = scale_to_points(cx, cy, pixel_size, point_size)
        return {
            "text": self.text,
            "confidence": round(self.confidence, 4),
            "pixel_box": {
                "x": self.left,
                "y": self.top,
                "width": self.width,
                "height": self.height,
            },
            "point": {"x": px, "y": py},
        }


def scale_to_points(
    x: float, y: float, pixel_size: tuple[int, int], point_size: tuple[int, int]
) -> tuple[float, float]:
    """物理像素坐标 -> 逻辑点坐标，保留两位小数以避免重复量化误差。"""
    pw, ph = pixel_size
    lw, lh = point_size
    if pw <= 0 or ph <= 0 or lw <= 0 or lh <= 0:
        raise IosMcpError(f"无效的尺寸：像素 {pixel_size}，逻辑点 {point_size}")
    return round(x * lw / pw, 2), round(y * lh / ph, 2)


def normalize_text(value: str) -> str:
    """统一 Unicode 兼容形式、大小写和空白，供跨语言文本匹配。"""
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _validate_confidence(value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise IosMcpError("min_confidence 必须是 0–1 之间的有限数值。")
    return value


def _crop_to_region(
    image: np.ndarray,
    region: Optional[list[float]],
    point_size: tuple[int, int],
) -> tuple[np.ndarray, tuple[int, int]]:
    """把逻辑点区域裁剪为像素图，并返回原图中的像素偏移。"""
    height, width = image.shape[:2]
    if region is None:
        return image, (0, 0)
    if len(region) != 4:
        raise IosMcpError("region 必须是 [x, y, width, height]（逻辑点）。")
    try:
        x, y, region_width, region_height = (float(value) for value in region)
    except (TypeError, ValueError) as exc:
        raise IosMcpError("region 中的坐标必须是数值。") from exc
    if not all(math.isfinite(value) for value in (x, y, region_width, region_height)):
        raise IosMcpError("region 中的坐标必须是有限数值。")
    point_width, point_height = point_size
    if (
        x < 0
        or y < 0
        or region_width <= 0
        or region_height <= 0
        or x + region_width > point_width
        or y + region_height > point_height
    ):
        raise IosMcpError(
            f"region {region} 超出逻辑分辨率 {point_width}x{point_height}，"
            "且 width / height 必须大于 0。"
        )
    left = math.floor(x * width / point_width)
    top = math.floor(y * height / point_height)
    right = math.ceil((x + region_width) * width / point_width)
    bottom = math.ceil((y + region_height) * height / point_height)
    return image[top:bottom, left:right], (left, top)


def _ocr_sync(image: np.ndarray, min_confidence: float = 0.0) -> list[TextHit]:
    min_confidence = _validate_confidence(min_confidence)
    engine = _get_ocr_engine()
    with _ocr_lock:
        result, _ = engine(image)
    hits: list[TextHit] = []
    for item in result or []:
        box, text, score = item[0], item[1], item[2]
        if float(score) < min_confidence or not str(text).strip():
            continue
        xs = [point[0] for point in box]
        ys = [point[1] for point in box]
        hits.append(
            TextHit(
                text=str(text),
                confidence=float(score),
                left=int(min(xs)),
                top=int(min(ys)),
                right=int(max(xs)),
                bottom=int(max(ys)),
            )
        )
    return hits


async def ocr_bytes(
    png: bytes, min_confidence: float = 0.0
) -> tuple[list[TextHit], tuple[int, int]]:
    """对已有 PNG 截图做 OCR，避免描述屏幕时重复截图。"""
    image = decode_image(png)
    height, width = image.shape[:2]
    hits = await asyncio.to_thread(_ocr_sync, image, min_confidence)
    return hits, (width, height)


async def ocr_hits(
    udid: str = "",
    min_confidence: float = 0.0,
    region: Optional[list[float]] = None,
) -> tuple[list[TextHit], tuple[int, int], tuple[int, int]]:
    """截屏并做 OCR；region 使用 ``[x, y, width, height]`` 逻辑点。

    :returns: ``(命中列表, 像素尺寸, 逻辑点尺寸)``；命中坐标始终相对完整屏幕。
    """
    png = await capture_screenshot(udid)
    image = decode_image(png)
    height, width = image.shape[:2]
    logical = await screen_size(udid)
    cropped, (offset_x, offset_y) = _crop_to_region(image, region, logical)
    hits = await asyncio.to_thread(_ocr_sync, cropped, min_confidence)
    if offset_x or offset_y:
        hits = [
            TextHit(
                text=hit.text,
                confidence=hit.confidence,
                left=hit.left + offset_x,
                top=hit.top + offset_y,
                right=hit.right + offset_x,
                bottom=hit.bottom + offset_y,
            )
            for hit in hits
        ]
    return hits, (width, height), logical


def match_template_hits(
    screen: np.ndarray,
    template: np.ndarray,
    threshold: float = DEFAULT_MATCH_THRESHOLD,
    max_results: int = 10,
) -> list[tuple[int, int, int, int, float]]:
    """在截图里找模板，返回 ``(left, top, width, height, score)`` 列表。

    使用归一化相关系数；模板必须不大于截图，否则直接报错。
    """
    sh, sw = screen.shape[:2]
    th, tw = template.shape[:2]
    if th > sh or tw > sw:
        raise IosMcpError(
            f"模板尺寸 {tw}x{th} 大于截图 {sw}x{sh}。请换一张更小的模板图。"
        )
    if th < 4 or tw < 4:
        raise IosMcpError(f"模板太小（{tw}x{th}），至少需要 4x4 像素。")
    result = cv2.matchTemplate(screen, template, cv2.TM_CCOEFF_NORMED)
    matches: list[tuple[int, int, int, int, float]] = []
    work = result.copy()
    for _ in range(max(1, max_results)):
        _, score, _, location = cv2.minMaxLoc(work)
        if score < threshold:
            break
        x, y = int(location[0]), int(location[1])
        matches.append((x, y, tw, th, float(score)))
        # 抑制邻域，避免同一个图标被重复命中。
        x0 = max(0, x - tw // 2)
        y0 = max(0, y - th // 2)
        x1 = min(work.shape[1], x + tw // 2 + 1)
        y1 = min(work.shape[0], y + th // 2 + 1)
        work[y0:y1, x0:x1] = -1.0
    return matches


async def ocr_screen_payload(
    udid: str = "",
    min_confidence: float = 0.0,
    region: Optional[list[float]] = None,
) -> dict[str, Any]:
    """返回 OCR 结果（含可点击的逻辑点坐标）。"""
    hits, pixel_size, point_size = await ocr_hits(udid, min_confidence, region)
    items = [hit.to_payload(pixel_size, point_size) for hit in hits]
    return {
        "pixel_size": {"width": pixel_size[0], "height": pixel_size[1]},
        "point_size": {"width": point_size[0], "height": point_size[1]},
        "min_confidence": float(min_confidence),
        "region": region,
        "count": len(items),
        "texts": items,
    }


async def find_text_payload(
    text: str,
    udid: str = "",
    exact: bool = False,
    min_confidence: float = 0.0,
    region: Optional[list[float]] = None,
) -> dict[str, Any]:
    """在屏幕上按 Unicode 规范化文本查找，返回匹配项与可点击坐标。"""
    needle = normalize_text(text.strip())
    if not needle:
        raise IosMcpError("text 不能为空。")
    hits, pixel_size, point_size = await ocr_hits(udid, min_confidence, region)
    matched = [
        hit
        for hit in hits
        if (
            normalize_text(hit.text) == needle
            if exact
            else needle in normalize_text(hit.text)
        )
    ]
    items = [hit.to_payload(pixel_size, point_size) for hit in matched]
    return {
        "query": text.strip(),
        "exact": exact,
        "min_confidence": float(min_confidence),
        "region": region,
        "pixel_size": {"width": pixel_size[0], "height": pixel_size[1]},
        "point_size": {"width": point_size[0], "height": point_size[1]},
        "count": len(items),
        "matches": items,
    }


async def find_image_payload(
    template_base64: str,
    udid: str = "",
    threshold: float = DEFAULT_MATCH_THRESHOLD,
) -> dict[str, Any]:
    """模板匹配，返回匹配框与可点击坐标。"""
    png = await capture_screenshot(udid)
    screen = decode_image(png)
    template = decode_base64_image(template_base64)
    height, width = screen.shape[:2]
    logical = await screen_size(udid)
    raw = match_template_hits(screen, template, threshold=threshold)
    matches = []
    for left, top, tw, th, score in raw:
        cx, cy = left + tw / 2, top + th / 2
        px, py = scale_to_points(cx, cy, (width, height), logical)
        matches.append(
            {
                "score": round(score, 4),
                "pixel_box": {"x": left, "y": top, "width": tw, "height": th},
                "point": {"x": px, "y": py},
            }
        )
    return {
        "threshold": threshold,
        "template_size": {"width": template.shape[1], "height": template.shape[0]},
        "pixel_size": {"width": width, "height": height},
        "point_size": {"width": logical[0], "height": logical[1]},
        "count": len(matches),
        "matches": matches,
    }
