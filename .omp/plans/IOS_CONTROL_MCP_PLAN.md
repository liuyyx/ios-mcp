# iOS 操控型 MCP：操作后截图反馈 + OCR/模板定位

## Context

把现有 `ios-mcp`（MCP server，经 USB 控制 iOS 17+ iPhone）扩展成「AI 可看可点」的操控层：

1. 所有操作（点击、滑动、滚动、输入、按键）执行后**自动截一张图随结果返回**，同时返回成功/失败信息。
2. 提供 **OCR 文本定位** 与 **图像模板匹配定位**，让 AI 能说「点微信」「点这个图标」而不是猜坐标。
3. 保持现有设备发现、截图、HID 注入能力不变。

产出：同一仓库内新增 `vision.py`，改造 `server.py` 工具集与返回类型，更新依赖与 README。

## 现状（本会话已验证的事实）

- 现有工具：`ios_list_devices`、`ios_screenshot`（返回 base64 字符串）、`ios_tap`、`ios_swipe`、`ios_scroll`、`ios_input_text`、`ios_press_key`、`ios_screen_size`。全部在 `ios_mcp/server.py`。
- 截图链路：`ios_mcp.screen.capture_screenshot(udid) -> bytes(PNG)`、`screenshot_base64(udid) -> str`、`screen_size(udid) -> (logical_w, logical_h)`。实测截图 1125×2436 物理像素，逻辑点 375×812。
- HID：`ios_mcp.hid.hid` 单例，方法 `tap(x, y, udid)`、`swipe(x1, y1, x2, y2, duration_ms, udid)`、`scroll(direction, amount, udid)`、`input_text(text, udid)`、`press_key(key, udid)`，参数为**逻辑点**。
- FastMCP 1.26.0：工具函数返回注解为 `CallToolResult` 时走 `FuncMetadata(arg_model=...)` 分支（无 output schema），返回值原样作为 MCP content —— 这是返回图片最稳的路径。返回 `list[str | Image]` 会尝试构建 output schema，有序列化风险，不采用。
- 视觉依赖已安装进 `ios-mcp/.venv`：`rapidocr-onnxruntime==1.4.4`、`onnxruntime==1.32.0`、`opencv-python-headless==5.1.0.95`、`opencv-python==5.1.0.95`、`numpy==2.5.5`。
- 已实测 OCR：对 `pane-iphone-mirror-windows/docs/screenshot.png`（1278×613）识别出 24 条，中英混排、置信度 0.97–1.00。RapidOCR 返回 `(result, elapse)`，`result` 每项 `[box(4点), text, score]`。
- AX 路线已排除：`pymobiledevice3.services.accessibilityaudit.AccessibilityAudit` 只提供 focus 遍历、caption、spoken_description 与 `PlatformElementValue_v1`，**不返回元素矩形/坐标**，无法用于点击定位。WDA 需要设备端运行 WebDriverAgent，Windows 环境不成立。
- `ios_mcp/vision.py` 已在本次会话创建（OCR 引擎单例、模板匹配、坐标换算、payload 构造）。实施第 1 步是复核它，不是从零设计。

## 定位方案（已决策）

- **主路径：OCR 文本定位**。iOS 主屏图标下方有 app 名、按钮/开关通常带文字，`ios_find_text` 命中后取文本框中心（逻辑点）。点图标本体用 `offset_y`（默认 `-48` 逻辑点，文字上方）。
- **补充路径：模板匹配**。无文字的纯图形（自绘图标、图片按钮）由调用方提供小图 PNG(base64) 或文件，`ios_find_image` 用 `cv2.matchTemplate(TM_CCOEFF_NORMED)` 定位，NMS 抑制重复命中，默认阈值 0.8。
- 所有定位结果同时返回 `pixel_box`（物理像素）与 `point`（逻辑点），`point` 可直接喂给 `ios_tap` / `ios_tap_text`。

## Approach

### 步骤 1 — 复核 `ios_mcp/vision.py`（文件已存在）

按下述规格核对；缺失或签名不符则补齐：

- `decode_image(data: bytes) -> np.ndarray`（BGR）；`decode_base64_image(value: str) -> np.ndarray`（接受 `data:image/png;base64,` 前缀）。
- `@dataclass(frozen=True) TextHit(text, confidence, left, top, right, bottom)`，属性 `width/height/center`，方法 `to_payload(pixel_size, point_size) -> dict`，输出 `{"text", "confidence", "pixel_box": {x,y,width,height}, "point": {x,y}}`。
- `scale_to_points(x, y, pixel_size, point_size) -> tuple[int, int]`：`round(x * logical_w / pixel_w)`。
- `ocr_hits(udid="") -> (list[TextHit], (pw, ph), (lw, lh))`：内部 `capture_screenshot` + `decode_image` + `asyncio.to_thread(_ocr_sync, image)` + `screen_size`。
- `ocr_bytes(png: bytes) -> (list[TextHit], (pw, ph))`：供 `ios_describe` 复用同一张截图。
- `match_template_hits(screen, template, threshold=0.8, max_results=10) -> list[(left, top, w, h, score)]`，含邻域抑制；模板大于截图或 <4px 抛 `IosMcpError`。
- `ocr_screen_payload(udid) -> dict` → `{"pixel_size", "point_size", "count", "texts": [...]}`。
- `find_text_payload(text, udid, exact=False) -> dict` → `{"query", "exact", "pixel_size", "point_size", "count", "matches": [...]}`；大小写不敏感子串匹配。
- `find_image_payload(template_base64, udid, threshold) -> dict` → `{"threshold", "template_size", "pixel_size", "point_size", "count", "matches": [{score, pixel_box, point}]}`。
- OCR 引擎：模块级 `_ocr_engine` 惰性初始化 + `threading.Lock`；`_get_ocr_engine()` 在导入失败时抛 `IosMcpError("OCR 需要 rapidocr-onnxruntime…")`。

若 `numpy 2.5.5` 导致 `cv2` 或 `rapidocr` 导入异常，安装 `numpy<2.3` 并重跑步骤 4 的 OCR 检查；`pymobiledevice3` 的导入回归同样用这一步先暴露。

### 步骤 2 — 改造 `ios_mcp/server.py`：统一返回结构

新增导入：`asyncio`、`base64`、`io`、`PIL.Image`、`mcp.types.CallToolResult / ImageContent / TextContent`、`from .screen import capture_screenshot`、`from . import vision`。

新增两个内部函数（放在 `_fail` 之后）：

1. `_encode_image(png: bytes, image_format: str, quality: int) -> tuple[bytes, str]`
   - `image_format == "jpeg"` 且 PNG 魔数匹配：Pillow 打开 → `convert("RGB")` → `save(format="JPEG", quality=quality, optimize=True)`，返回 `(bytes, "image/jpeg")`。
   - 其它情况原样返回 `(png, "image/png")`。
   - 转换异常不抛出，回退 PNG。

2. `async def _action_result(message: str, udid: str, settle_ms: int, image_format: str = "jpeg", quality: int = 85) -> CallToolResult`
   - `settle_ms > 0` 时 `await asyncio.sleep(settle_ms / 1000)`。
   - 尝试 `capture_screenshot(udid)`；失败时返回**只含文本**的 `CallToolResult`，文本末尾追加 `\n（截图失败：<friendly_error 摘要>）`，不吞掉操作成功结果。
   - 成功时 `content = [TextContent(type="text", text=message), ImageContent(type="image", data=base64.b64encode(encoded).decode(), mimeType=mime)]`。

### 步骤 3 — 改造 5 个操作工具，返回 `CallToolResult`

签名与返回注解改为 `-> CallToolResult`，行为不变，成功后走 `_action_result`：

| 工具 | 新签名 | 成功消息（保持现有文案） |
|---|---|---|
| `ios_tap` | `(x: int, y: int, udid: str = "", settle_ms: int = 600) -> CallToolResult` | `✅ 点击成功：({x}, {y})` |
| `ios_swipe` | `(x1, y1, x2, y2, duration_ms: int = 300, udid: str = "", settle_ms: int = 600)` | `✅ 滑动成功：({x1}, {y1}) → ({x2}, {y2})，{duration_ms}ms` |
| `ios_scroll` | `(direction: str, amount: int = 1, udid: str = "", settle_ms: int = 600)` | `✅ 滚动成功：{direction} × {amount}` |
| `ios_input_text` | `(text: str, udid: str = "", settle_ms: int = 600)` | `✅ 已输入 {len(text)} 个字符` |
| `ios_press_key` | `(key: str, udid: str = "", settle_ms: int = 600)` | `✅ 已按下按键：{key}` |

每个工具仍用 `try/except` + `_fail(exc)` 包住 HID 调用；`settle_ms` 文档写明「操作后等待 UI 动画再截图，0 表示立即截图」。

### 步骤 4 — 截图工具拆分

- `ios_screenshot(udid: str = "", image_format: str = "png") -> CallToolResult`：返回 `ImageContent`，文本说明物理像素尺寸。
  - **破坏性变更**：旧版返回 base64 字符串。
- 新增 `ios_screenshot_base64(udid: str = "") -> str`：保留旧行为（纯 base64 PNG，不带 `data:` 前缀），文档标注「需要原始数据时使用」。
- `ios_screen_size`、`ios_list_devices` 不变。

### 步骤 5 — 新增视觉工具（6 个）

全部 `try/except` + `_fail(exc)`：

1. `ios_ocr(udid: str = "") -> dict[str, Any]` → `vision.ocr_screen_payload(udid)`。
2. `ios_find_text(text: str, udid: str = "", exact: bool = False) -> dict[str, Any]` → `vision.find_text_payload(...)`。
3. `ios_tap_text(text: str, udid: str = "", exact: bool = False, index: int = 0, offset_y: int = 0, settle_ms: int = 600) -> CallToolResult`
   - 调 `find_text_payload`；`count == 0` 时抛 `IosMcpError(f"未找到文本 {text!r}；当前界面识别到：{前 5 条文本}")`。
   - `index` 越界抛 `IosMcpError` 并给出 `count`。
   - `point = matches[index]["point"]`，`hid.tap(point["x"], point["y"] + offset_y, udid)`。
   - 消息：`✅ 已点击文本「{text}」：({x}, {y})`。
   - 文档写明主屏图标用 `offset_y=-48`。
4. `ios_find_image(template_base64: str, udid: str = "", threshold: float = 0.8) -> dict[str, Any]` → `vision.find_image_payload(...)`。
5. `ios_tap_image(template_base64: str, udid: str = "", threshold: float = 0.8, index: int = 0, settle_ms: int = 600) -> CallToolResult`
   - 同上：无匹配抛错；取 `matches[index]["point"]`；`hid.tap`。
6. `ios_describe(udid: str = "", max_texts: int = 80) -> CallToolResult`
   - 只截一次图：`png = await capture_screenshot(udid)` → `vision.ocr_bytes(png)` → `TextHit.to_payload(...)`（逻辑尺寸用 `screen_size(udid)`）。
   - 返回 `[TextContent(JSON), ImageContent(同一次截图)]`；`max_texts` 截断并在 JSON 中加 `"truncated": true`。

### 步骤 6 — 更新 `INSTRUCTIONS` 常量

替换为：

- 坐标：工具参数用逻辑点（`ios_screen_size` 可查），截图是物理像素；OCR/模板工具返回的 `point` 已换算成逻辑点。
- 操作类工具（tap/swipe/scroll/input_text/press_key）**返回值里附带操作后的截图**，可直接确认结果。
- 定位顺序：先 `ios_describe` 或 `ios_find_text`；主屏图标用 `ios_tap_text(label, offset_y=-48)`；无文字图标先 `ios_find_image` 再 `ios_tap_image`。
- 锁屏时截图/操作失败，需先解锁。

### 步骤 7 — 依赖与文档

- `requirements.txt` 增加（版本与已装一致，带注释）：
  ```
  rapidocr-onnxruntime==1.4.4
  ```
  `opencv-python-headless` 由 rapidocr 的依赖链带入 `opencv-python`；不要重复写两个 opencv 包。
- `pyproject.toml` 的 `[project].dependencies` 同样追加 `"rapidocr-onnxruntime==1.4.4"`。
- `README.md` 的工具表替换为新 15 个工具，并加一节「视觉定位」：OCR 文本定位用法、模板匹配用法、`offset_y` 说明、JPEG 反馈图的 `image_format` 参数。
- `README.md` 的「已知限制」补两条：OCR 对极小字号/低对比度文字可能漏检；模板匹配对缩放与旋转敏感。

## Critical files & anchors

- `ios_mcp/server.py` — 全部工具定义；`INSTRUCTIONS` 常量；`_fail` 之后插入新辅助函数。
- `ios_mcp/vision.py` — 已存在，按步骤 1 复核。
- `ios_mcp/hid.py` — 只读调用 `hid.tap/swipe/scroll/input_text/press_key`，不改。
- `ios_mcp/screen.py` — 只读调用 `capture_screenshot/screen_size/screenshot_base64`，不改。
- `requirements.txt`、`pyproject.toml`、`README.md` — 依赖与工具表。

## Verification

工作目录 `C:\Users\liuyyx\Desktop\ios-mcp`，Python 用 `.venv/Scripts/python.exe`。

1. **导入与工具注册**
   ```powershell
   .venv/Scripts/python.exe -c "import ios_mcp.server as s; print(len(s.mcp._tool_manager._tools))"
   ```
   预期输出 `15`，无异常。
   （若 FastMCP 内部属性名不同，改用下面的 MCP 客户端检查。）

2. **MCP 协议层**
   用官方 client 走 stdio：
   ```powershell
   .venv/Scripts/python.exe - <<'EOF'
   import asyncio
   from mcp import ClientSession, StdioServerParameters
   from mcp.client.stdio import stdio_client
   async def main():
       params = StdioServerParameters(command=r".venv\Scripts\python.exe", args=["-m", "ios_mcp.server"])
       async with stdio_client(params) as (r, w):
           async with ClientSession(r, w) as s:
               await s.initialize()
               tools = await s.list_tools()
               print(len(tools.tools), [t.name for t in tools.tools])
   asyncio.run(main())
   EOF
   ```
   预期 15 个工具名，包含 `ios_ocr`、`ios_find_text`、`ios_tap_text`、`ios_find_image`、`ios_tap_image`、`ios_describe`、`ios_screenshot_base64`。

3. **OCR 离线回归**（不依赖设备）
   ```powershell
   .venv/Scripts/python.exe - <<'EOF'
   from pathlib import Path
   from ios_mcp.vision import decode_image, _ocr_sync
   img = decode_image(Path(r"C:\Users\liuyyx\Desktop\pane-iphone-mirror-windows\docs\screenshot.png").read_bytes())
   hits = _ocr_sync(img)
   print(len(hits), hits[0].text)
   assert len(hits) >= 20
   EOF
   ```
   预期 ≥20 条，首条含 ASCII 文本。

4. **模板匹配离线回归**
   从 `docs/screenshot.png` 裁 60×40 区域存为模板 → `match_template_hits` 在同一图上应命中，`score > 0.95` 且坐标等于裁剪原点。

5. **真机端到端**（设备已连接、解锁、亮屏）
   - `ios_describe()`：返回含 `ImageContent`，文本 JSON 的 `count > 0`。
   - `ios_find_text("设置")`：返回 `matches[0].point` 在 `0..375 / 0..812` 范围内。
   - `ios_tap_text("设置", offset_y=-48)`：返回 2 个 content（文本 + 图片）；截图实际显示主屏状态变化或设置已打开。
   - `ios_press_key("home")`：返回文本 + 图片，图片为操作后的主屏。
   - 锁屏场景：锁屏后调用 `ios_tap`，应返回文本成功 + 「截图失败」提示，而不是抛异常中断。

6. **体积检查**
   - `ios_tap` 返回的 JPEG 约 200–600 KB（对比 PNG 3–6 MB），确认客户端可正常渲染。

## Assumptions

- 反馈截图默认 JPEG q=85；需要无损时传 `image_format="png"`。
- 操作后默认等待 600 ms 再截图；调用方可传 `settle_ms=0` 立即截。
- OCR 引擎首次加载 2–5 秒，之后常驻进程。
- 不实现长按、双指缩放、多点触控：未在需求内，且 HID 现有接口只覆盖单指。
- 目标环境为 Windows；代码保持跨平台（vision 只用 opencv/numpy，不依赖系统 OCR）。
