"""放大屏幕局部区域，用于目视读出精确坐标。

坐标约定
--------

* 输入输出都是**逻辑点**（与 ``ios_tap`` 一致）；
* 截图是**物理像素**，换算系数 ``px_per_pt = 截图宽 / 逻辑宽``；
* 放大图左上角严格对应 ROI 左上角，图上每逻辑点占
  ``px_per_pt * effective_scale`` 像素；
* 网格与刻度标签都按逻辑点绘制，所以可以直接从放大图读出点击坐标。

一次调用给出"完整缩略图（带 ROI 红框）+ 放大图"；把 ``radius`` 调小再调一
次，就是二级放大。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

#: 放大图最小/最大宽度（像素），避免过小看不清或过大难读。
_MIN_ZOOM_WIDTH = 720
_MAX_ZOOM_WIDTH = 1400
#: 缩略图宽度（像素）。
_THUMBNAIL_WIDTH = 420


@dataclass(frozen=True)
class Roi:
    """裁剪区域：像素边界与实际对应的逻辑点边界。"""

    left_px: int
    top_px: int
    right_px: int
    bottom_px: int
    left_pt: float
    top_pt: float
    right_pt: float
    bottom_pt: float
    px_per_pt: float

    @property
    def width_px(self) -> int:
        return self.right_px - self.left_px

    @property
    def height_px(self) -> int:
        return self.bottom_px - self.top_px

    @property
    def width_pt(self) -> float:
        return self.right_pt - self.left_pt

    @property
    def height_pt(self) -> float:
        return self.bottom_pt - self.top_pt


@dataclass(frozen=True)
class Zoom:
    """放大结果及其换算参数。"""

    image: Image.Image
    roi: Roi
    scale: float

    @property
    def px_per_pt(self) -> float:
        """放大图上一个逻辑点占多少像素。"""
        return self.roi.px_per_pt * self.scale


def _font(size: int) -> ImageFont.ImageFont:
    """取一个默认字体；旧版 Pillow 没有 size 参数时退回默认字号。"""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - Pillow < 10.1
        return ImageFont.load_default()


def compute_roi(
    x_pt: float,
    y_pt: float,
    radius_pt: float,
    pixel_size: tuple[int, int],
    point_size: tuple[int, int],
) -> Roi:
    """把「中心逻辑点 + 半径」换算成像素裁剪框。

    :param x_pt: 中心 X（逻辑点）。
    :param y_pt: 中心 Y（逻辑点）。
    :param radius_pt: 半宽（逻辑点），结果会被裁剪到屏幕内。
    :param pixel_size: 截图尺寸（物理像素）。
    :param point_size: 逻辑分辨率（点）。
    """
    img_w, img_h = pixel_size
    pt_w, pt_h = point_size
    if img_w <= 0 or img_h <= 0 or pt_w <= 0 or pt_h <= 0:
        raise ValueError(f"无效的尺寸：pixel={pixel_size}, point={point_size}")
    if not math.isfinite(x_pt) or not math.isfinite(y_pt):
        raise ValueError("中心坐标必须是有限数值。")

    px_per_pt = img_w / float(pt_w)
    radius = min(max(float(radius_pt), 2.0), 400.0)

    left_px = max(0, int(math.floor((x_pt - radius) * px_per_pt)))
    right_px = min(img_w, int(math.ceil((x_pt + radius) * px_per_pt)))
    top_px = max(0, int(math.floor((y_pt - radius) * px_per_pt)))
    bottom_px = min(img_h, int(math.ceil((y_pt + radius) * px_per_pt)))

    if right_px - left_px < 8 or bottom_px - top_px < 8:
        raise ValueError(
            f"放大区域太小或超出屏幕：({x_pt}, {y_pt}) 半径 {radius_pt} 点"
        )

    return Roi(
        left_px=left_px,
        top_px=top_px,
        right_px=right_px,
        bottom_px=bottom_px,
        left_pt=left_px / px_per_pt,
        top_pt=top_px / px_per_pt,
        right_pt=right_px / px_per_pt,
        bottom_pt=bottom_px / px_per_pt,
        px_per_pt=px_per_pt,
    )


def _label_step(grid_pt: float) -> float:
    """刻度标签间隔：保证至少每 10 逻辑点有一个数字。"""
    if grid_pt <= 0:
        return 10.0
    step = grid_pt * max(1, round(10.0 / grid_pt))
    return step if step >= 1.0 else 1.0


def _fmt(value: float) -> str:
    """坐标标签：整数就不带小数。"""
    return f"{value:.0f}" if abs(value - round(value)) < 1e-6 else f"{value:.1f}"


def magnify(
    image: Image.Image,
    roi: Roi,
    scale: float = 6.0,
    grid_pt: float = 5.0,
    marker_pt: Optional[tuple[float, float]] = None,
) -> Zoom:
    """裁剪 ROI 并最近邻放大，叠加逻辑点网格、刻度标签与中心十字。

    :param image: 原始截图（PIL，物理像素）。
    :param roi: :func:`compute_roi` 的结果。
    :param scale: 期望放大倍数；实际倍数会保证输出宽度落在 720–1400 像素。
    :param grid_pt: 网格间隔（逻辑点）。
    :param marker_pt: 需要标记的逻辑点（画十字与圆环）。
    """
    crop = image.crop(
        (roi.left_px, roi.top_px, roi.right_px, roi.bottom_px)
    ).convert("RGB")
    crop_w, crop_h = crop.size

    effective = max(float(scale), 1.0)
    if crop_w * effective < _MIN_ZOOM_WIDTH:
        effective = _MIN_ZOOM_WIDTH / crop_w
    if crop_w * effective > _MAX_ZOOM_WIDTH:
        effective = _MAX_ZOOM_WIDTH / crop_w

    out_w = max(1, round(crop_w * effective))
    out_h = max(1, round(crop_h * effective))
    zoom = crop.resize((out_w, out_h), Image.NEAREST)

    px_per_pt = roi.px_per_pt * effective
    overlay = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    step = max(0.5, float(grid_pt))
    label_step = _label_step(step)
    font = _font(13)

    def to_x(value: float) -> float:
        return (value - roi.left_pt) * px_per_pt

    def to_y(value: float) -> float:
        return (value - roi.top_pt) * px_per_pt

    # 竖向网格
    x = math.ceil(roi.left_pt / step) * step
    while x <= roi.right_pt + 1e-9:
        px = to_x(x)
        major = abs(x / label_step - round(x / label_step)) < 1e-6
        draw.line(
            [(px, 0), (px, out_h)],
            fill=(0, 0, 0, 130 if major else 55),
            width=1,
        )
        if major:
            draw.text(
                (px + 3, 2),
                _fmt(x),
                font=font,
                fill=(20, 20, 20, 255),
                stroke_width=2,
                stroke_fill=(255, 255, 255, 235),
            )
        x += step

    # 横向网格
    y = math.ceil(roi.top_pt / step) * step
    while y <= roi.bottom_pt + 1e-9:
        py = to_y(y)
        major = abs(y / label_step - round(y / label_step)) < 1e-6
        draw.line(
            [(0, py), (out_w, py)],
            fill=(0, 0, 0, 130 if major else 55),
            width=1,
        )
        if major:
            draw.text(
                (2, py + 1),
                _fmt(y),
                font=font,
                fill=(20, 20, 20, 255),
                stroke_width=2,
                stroke_fill=(255, 255, 255, 235),
            )
        y += step

    # 目标点十字 + 圆环
    if marker_pt is not None:
        mx = to_x(marker_pt[0])
        my = to_y(marker_pt[1])
        arm = 46
        for offset_x, offset_y in ((1, 0), (0, 1)):
            draw.line(
                [
                    (mx - arm * offset_x, my - arm * offset_y),
                    (mx + arm * offset_x, my + arm * offset_y),
                ],
                fill=(0, 110, 255, 255),
                width=2,
            )
        ring = 14
        draw.ellipse(
            [mx - ring, my - ring, mx + ring, my + ring],
            outline=(0, 110, 255, 255),
            width=2,
        )

    composed = Image.alpha_composite(zoom.convert("RGBA"), overlay).convert("RGB")
    return Zoom(image=composed, roi=roi, scale=effective)


def thumbnail_with_roi(
    image: Image.Image, roi: Roi, width: int = _THUMBNAIL_WIDTH
) -> Image.Image:
    """整屏缩略图，并用红框标出 ROI 位置。"""
    source = image.convert("RGB")
    ratio = width / float(source.width)
    thumb = source.resize(
        (width, max(1, round(source.height * ratio))), Image.LANCZOS
    )
    draw = ImageDraw.Draw(thumb)
    draw.rectangle(
        [
            roi.left_px * ratio,
            roi.top_px * ratio,
            roi.right_px * ratio,
            roi.bottom_px * ratio,
        ],
        outline=(230, 20, 20),
        width=3,
    )
    return thumb


def side_by_side(
    left: Image.Image, right: Image.Image, gap: int = 12
) -> Image.Image:
    """把两幅等宽图并排放置（高度取最大值，缺口留白）。"""
    height = max(left.height, right.height)
    canvas = Image.new(
        "RGB", (left.width + gap + right.width, height), (245, 245, 245)
    )
    canvas.paste(left, (0, 0))
    canvas.paste(right, (left.width + gap, 0))
    return canvas
