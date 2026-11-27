# ios-mcp

[简体中文](README.md)

An [MCP](https://modelcontextprotocol.io/) server for controlling a paired,
unlocked iPhone over USB, built on
[pymobiledevice3](https://github.com/doronz88/pymobiledevice3). It targets
**iOS 17+** and works with Claude Desktop, Cursor, and other MCP clients.

The server exposes 15 tools for screenshots, taps, swipes, scrolling, text input,
hardware buttons, OCR, and image-template matching. For the Chinese operations
reference, see [MCP_OPERATIONS.md](MCP_OPERATIONS.md).

## Tools

All `udid` arguments are optional. Leave `udid` empty to use the first USB device,
or set `IOS_MCP_UDID` to choose a default device.

| MCP tool | Parameters | Result |
|---|---|---|
| `ios_list_devices` | — | JSON array containing `udid`, `name`, `ios_version`, and `connected`. |
| `ios_screenshot` | `udid: str = ""`, `image_format: str = "png"` | Physical-pixel dimensions plus a PNG or JPEG image. |
| `ios_screenshot_base64` | `udid: str = ""` | Raw base64-encoded PNG data, without a `data:` prefix. |
| `ios_tap` | `x: float`, `y: float`, `udid: str = ""`, `settle_ms: int = 600` | Success or failure; successful actions include a JPEG feedback screenshot. |
| `ios_swipe` | `x1: float`, `y1: float`, `x2: float`, `y2: float`, `duration_ms: int = 300`, `udid: str = ""`, `settle_ms: int = 600` | Success or failure; successful actions include a JPEG feedback screenshot. |
| `ios_scroll` | `direction: str`, `amount: int = 1`, `udid: str = ""`, `settle_ms: int = 600` | Success or failure; successful actions include a JPEG feedback screenshot. |
| `ios_input_text` | `text: str`, `udid: str = ""`, `settle_ms: int = 600` | Success or failure; successful actions include a JPEG feedback screenshot. |
| `ios_press_key` | `key: str`, `udid: str = ""`, `settle_ms: int = 600` | Success or failure; successful actions include a JPEG feedback screenshot. Supported keys: `home`, `volume_up`, `volume_down`, `lock`, `siri`. |
| `ios_ocr` | `udid: str = ""`, `min_confidence: float = 0.0`, `region: list[float] \| None = None` | OCR text with physical-pixel boxes and logical-point coordinates. |
| `ios_find_text` | `text: str`, `udid: str = ""`, `exact: bool = false`, `min_confidence: float = 0.0`, `region: list[float] \| None = None` | Matching text, physical-pixel boxes, and logical-point coordinates. |
| `ios_tap_text` | `text: str`, `udid: str = ""`, `exact: bool = false`, `index: int = 0`, `offset_y: float = 0`, `settle_ms: int = 600`, `min_confidence: float = 0.0`, `region: list[float] \| None = None`, `offset_x: float = 0` | Taps a text match and returns a success message and JPEG screenshot. |
| `ios_find_image` | `template_base64: str`, `udid: str = ""`, `threshold: float = 0.8` | Template matches with scores, physical-pixel boxes, and logical-point coordinates. |
| `ios_tap_image` | `template_base64: str`, `udid: str = ""`, `threshold: float = 0.8`, `index: int = 0`, `settle_ms: int = 600` | Taps a template match and returns a success message and JPEG screenshot. |
| `ios_describe` | `udid: str = ""`, `max_texts: int = 80`, `min_confidence: float = 0.0` | One PNG screenshot and OCR JSON derived from that same image. |
| `ios_screen_size` | `udid: str = ""` | Logical screen dimensions, for example `{"width": 393, "height": 852}`. |

In actual tool calls, boolean values are JSON booleans (`true` and `false`).
Coordinates, offsets, and regions accept fractional logical points where their
type is `float`.

## Installation

Requirements:

- **Python 3.11 or newer**
- A USB data cable and a supported iPhone running iOS 17 or newer
- The Apple USB/device services described in [Prerequisites](#prerequisites)

From the repository root, create a virtual environment and install the pinned
dependencies:

```bash
python -m venv .venv
```

Activate the environment on macOS or Linux:

```bash
source .venv/bin/activate
```

Or on Windows (Command Prompt):

```bat
.venv\Scripts\activate.bat
```

Then install:

```bash
python -m pip install -r requirements.txt
```

To install the `ios-mcp` command as an editable package, also run:

```bash
python -m pip install -e .
```

The dependency versions in `requirements.txt` are pinned. The CoreDevice HID
implementation used here requires **pymobiledevice3 11.57.0**; do not downgrade
it to the 4.x series. The project also pins **MCP SDK 1.26.0**.

You can check that the package imports and that the CLI is available with:

```bash
python -c "import ios_mcp"
python -m ios_mcp.server --help
```

## Prerequisites

1. **Use a USB data cable.** A charge-only cable cannot communicate with the
   device.
2. **Unlock the iPhone.** Screenshots, touch injection, and tunnel startup can
   fail while the device is locked.
3. **Trust the computer.** On the first connection, tap **Trust** on the iPhone
   and enter its passcode.
4. **Enable Developer Mode.** On the iPhone, open **Settings > Privacy &
   Security > Developer Mode**, enable it, restart the phone, and confirm the
   setting again.
5. **Prepare the Developer Disk Image (DDI).**
   - Xcode on macOS normally prepares the required developer services.
   - To mount the image manually, run:

     ```bash
     pymobiledevice3 mounter auto-mount
     ```

   - If screenshots or HID calls report `InvalidServiceError`, check Developer
     Mode and DDI mounting first.
6. **Install usbmuxd support.**
   - **macOS:** install Xcode.
   - **Windows:** install Apple Devices or iTunes and keep its usbmuxd service
     running.
   - **Linux:** install `usbmuxd` / `libimobiledevice` using your distribution's
     packages.
7. **Avoid competing device connections.** Keeping only one iOS 17+ tunnel active
   at a time is more reliable. Xcode Device Hub, QuickTime screen mirroring, and
   similar programs can hold the screen media stream and interfere with HID
   authorization; close them before using touch input.

The first touch or keyboard call may take an additional 1–3 seconds while the
server establishes the media stream required for HID authorization.

## Starting the server

### stdio

Use stdio for Claude Desktop, Cursor, and other local MCP clients:

```bash
python -m ios_mcp.server
```

If you installed the editable package, you can instead run:

```bash
ios-mcp
```

### SSE

```bash
python -m ios_mcp.server --transport sse --host 127.0.0.1 --port 8000
```

### Streamable HTTP

```bash
python -m ios_mcp.server --transport streamable-http --host 127.0.0.1 --port 8000
```

Keep HTTP transports bound to `127.0.0.1`; see [Security](#security).

### Command-line options

| Option | Default | Description |
|---|---|---|
| `--transport` | `stdio` | `stdio`, `sse`, or `streamable-http`. |
| `--host` | `127.0.0.1` | Listen address for SSE or streamable HTTP. |
| `--port` | `8000` | Listen port for SSE or streamable HTTP. |
| `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`; logs go to stderr. |
| `--version` | — | Print the package version. |

### Environment variables

| Variable | Description |
|---|---|
| `IOS_MCP_UDID` | Default device UDID when a tool's `udid` argument is empty. |
| `IOS_MCP_TUNNEL` | `userspace` (default, no root required) or `tunneld`. |
| `IOS_MCP_TUNNELD` | tunneld address; defaults to `127.0.0.1:49151`. |
| `IOS_MCP_RSD` | Connect directly to an existing RSD endpoint in `host:port` form. |
| `IOS_MCP_HID_IDLE_SECONDS` | Idle timeout for closing the HID media stream; defaults to `120` seconds. Set to `0` to disable automatic closing. |
| `IOS_MCP_TRANSPORT`, `IOS_MCP_HOST`, `IOS_MCP_PORT`, `IOS_MCP_LOG_LEVEL` | Defaults for the corresponding command-line options. |

## Claude Desktop configuration

Edit the Claude Desktop configuration file:

- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`
- **Linux:** `~/.config/Claude/claude_desktop_config.json`

The following uses **example absolute paths**. Replace every
`/absolute/path/to/ios-mcp` with the actual absolute path to your repository:

```json
{
  "mcpServers": {
    "ios-control": {
      "command": "/absolute/path/to/ios-mcp/.venv/bin/python",
      "args": ["-m", "ios_mcp.server"],
      "env": {
        "PYTHONPATH": "/absolute/path/to/ios-mcp",
        "IOS_MCP_LOG_LEVEL": "INFO"
      }
    }
  }
}
```

On Windows, an example Python command is
`C:\\absolute\\path\\to\\ios-mcp\\.venv\\Scripts\\python.exe`; use the actual
path on your machine and escape backslashes in JSON.

GUI applications often do not inherit your shell's `PATH`, so an absolute path
to the virtual environment's Python executable is recommended instead of just
`python`. If you ran `python -m pip install -e .`, you can instead set `command`
to the absolute path of `.venv/bin/ios-mcp` (or `.venv\Scripts\ios-mcp.exe` on
Windows) and omit `args`.

Fully quit and reopen Claude Desktop after changing the configuration.

## Cursor configuration

Edit `~/.cursor/mcp.json` for global configuration, or `.cursor/mcp.json` inside
a project. Again, the absolute paths below are **examples** and must be replaced:

```json
{
  "mcpServers": {
    "ios-control": {
      "command": "/absolute/path/to/ios-mcp/.venv/bin/python",
      "args": ["-m", "ios_mcp.server"],
      "env": {
        "PYTHONPATH": "/absolute/path/to/ios-mcp"
      }
    }
  }
}
```

Open Cursor's MCP settings and confirm that `ios-control` is connected and that
the 15 `ios_*` tools are listed.

## Other MCP clients

Replace the Python path in these commands with the absolute path to your virtual
environment:

```bash
# Claude Code
claude mcp add --transport stdio ios-control -- /absolute/path/to/.venv/bin/python -m ios_mcp.server

# OpenAI Codex
codex mcp add ios-control -- /absolute/path/to/.venv/bin/python -m ios_mcp.server
```

For VS Code / Copilot, use `.mcp.json` at the workspace root (or the Copilot user
`mcp-config.json`):

```json
{
  "mcpServers": {
    "ios-control": {
      "type": "stdio",
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "ios_mcp.server"],
      "cwd": "/absolute/path/to/ios-mcp",
      "tools": ["*"]
    }
  }
}
```

Gemini CLI uses a top-level `mcpServers` object in `~/.gemini/settings.json`; its
stdio entry has the same `command`, `args`, and `env` fields as the Cursor example
above. Windsurf, Cline, and other clients using `mcpServers` can reuse that entry.

Clients with remote MCP support can connect to `http://127.0.0.1:8000/mcp`
(Streamable HTTP, recommended) or `http://127.0.0.1:8000/sse` (legacy clients).
Protocol compatibility does not change each client's own approval, image
rendering, or tool naming policies.

## Coordinates and scrolling

- Screenshots use **physical pixels**. For example, an iPhone 15 Pro screenshot
  is `1179 × 2556` pixels.
- `ios_tap`, `ios_swipe`, `ios_scroll`, OCR regions, and tap offsets use
  **logical points**. Call `ios_screen_size` when you need the current logical
  dimensions, such as `393 × 852`.
- Tap and swipe coordinates accept fractional values. HID internally normalizes
  them to `0..65535` using `norm_x = x / width` and the equivalent Y calculation.
- Out-of-range coordinates return an explicit error rather than being silently
  clamped to an edge.
- Coordinate conversion currently assumes the portrait logical size. After
  rotating the device, recheck the interface and screen dimensions before using
  precise coordinates.

`ios_scroll` directions describe the movement of the content:

- `up`: swipe upward from below, moving content up to reveal later content.
- `down`: swipe downward from above.
- `left` and `right`: follow the same content-movement convention.

`amount` is the number of consecutive swipes, from 1 to 10. `ios_swipe` accepts a
`duration_ms` from 50 to 10000 milliseconds.

## OCR and visual targeting

OCR and template matches include both `pixel_box` (physical pixels) and `point`
(the center in logical points). Pass `point` coordinates directly to tap tools;
do not apply the screenshot's pixel-to-point scale yourself.

### OCR text

- Use `ios_describe()` to capture one image and receive both that image and its
  OCR JSON. This is useful when first understanding a screen. `max_texts` limits
  the returned entries; `max_texts=0` returns only the image.
- Use `ios_ocr()` for all recognized text and positions without an attached
  image.
- Use `ios_find_text("Settings")` to find matching text. By default, matching is
  a normalized, case-insensitive substring match; set `exact=true` to require a
  complete match. Unicode, case, and whitespace are normalized for matching.
- Use `ios_tap_text("Settings")` to tap the center of the first match. If there
  are multiple matches, select one with the zero-based `index` argument.
- Home-screen app names appear below their icons. For example,
  `ios_tap_text("Settings", offset_y=-48)` taps above the label, on the icon.
  Adjust this logical-point offset for the device and layout. `offset_x` provides
  the corresponding horizontal adjustment.

`ios_ocr`, `ios_find_text`, and `ios_tap_text` accept `min_confidence` from 0 to
1; the default `0.0` keeps all OCR results. They also accept an optional `region`
in the form `[x, y, width, height]`, measured in logical points, to restrict OCR
to part of the screen. `ios_describe` supports `min_confidence` as well.

### Image templates

For icons or image buttons without text, supply a small PNG or JPEG template as
base64. A `data:` prefix is accepted.

1. Call `ios_find_image(template_base64, threshold=0.8)` and inspect the match
   scores and positions.
2. Call `ios_tap_image(template_base64, threshold=0.8, index=0)` to tap the
   center of the selected match. `index` is zero-based.

Use templates captured on the same device at the same resolution and display
zoom. Scaling, rotation, and theme changes can reduce match scores. The matching
threshold is normally in the 0–1 range.

### Screenshots and action feedback

- `ios_screenshot(image_format="png")` returns a lossless PNG. Use
  `image_format="jpeg"` for a smaller payload.
- `ios_screenshot_base64()` provides raw base64 PNG data for callers that want to
  save or process the image themselves.
- After a successful tap, swipe, scroll, text input, or key press, the server
  waits 600 ms by default and returns a JPEG quality-85 feedback screenshot.
  Set `settle_ms=0` to capture immediately.
- If the action succeeds but the feedback screenshot fails, the result still
  reports the successful action and includes the screenshot error.

## Tap Lab: phone tap-precision test

`tap_test/` is a bilingual, static nine-target test page. It runs in Safari on
the phone and records tap positions in the browser; it does not require a build
step.

1. Connect the computer and iPhone to the same trusted LAN.
2. From the repository root on the computer, start the static server:

   ```bash
   python -m http.server 8765 --bind 0.0.0.0 --directory tap_test
   ```

3. Find the computer's LAN IPv4 address, then open this URL in Safari on the
   iPhone, replacing the placeholder with that address:

   ```text
   http://<PC-LAN-IP>:8765
   ```

   If the page does not load, check that both devices are on the same network,
   the computer firewall allows inbound TCP port 8765, and the address is the
   computer's LAN address rather than its loopback address.
4. Keep Safari at **100% zoom**. At default zoom, CSS pixels correspond to iOS
   logical points.
5. Tap the crosshair. Each tap moves it to the next of nine positions. When using
   an MCP client, target the crosshair with `ios_tap` in logical points and use
   the returned screenshots to follow the sequence.
6. Review the last error, mean error, P95 error, hit rate, and X/Y bias. Adjust
   **Hit tolerance** as needed. Use **Export JSON** to save the samples or
   **Reset** to start over.

Measurements stay in the browser until you export them. The command above makes
the static site reachable on the LAN, so use it only on a trusted network and
stop the HTTP server when finished. This LAN exception applies only to Tap Lab,
not to the MCP server.

## Implementation notes

### Device discovery and tunnels

- USB devices are enumerated with `pymobiledevice3.usbmux.list_devices()`.
- `create_using_usbmux()` reads the device name and product version.
- Developer services on iOS 17+ require an RSD tunnel:
  - The default **userspace tunnel** (`UserspaceRsdTunnel`) does not require
    root.
  - Alternatively, run `pymobiledevice3 tunneld` with the privileges required by
    your platform, then set `IOS_MCP_TUNNEL=tunneld` and, if needed,
    `IOS_MCP_TUNNELD=127.0.0.1:49151`.
  - iOS 17.0–17.3 does not provide CoreDeviceProxy. If a userspace tunnel is
    unavailable on those versions, use tunneld.
- Tunnels are cached by UDID. Switching devices closes the old tunnel before
  opening the new one.

### Screenshots

The screenshot implementation tries these services in order:

1. CoreDevice `com.apple.coredevice.screencaptureservice`
2. DVT `com.apple.instruments.server.services.screenshot`
3. lockdown `com.apple.mobile.screenshotr` (requires the developer image)

Pillow validates the image and converts it to PNG before it is returned.

### HID and text input

Touch and keyboard input use
`com.apple.coredevice.hid.universalhidservice`; hardware buttons use
`com.apple.coredevice.hid.indigo`.

Touch and keyboard injection require an active media stream so that `backboardd`
marks the HID surface as authorized. The server keeps that stream open, discards
its video data, and closes it after 120 seconds of idle time by default.

For iOS versions below 27, the implementation temporarily bypasses a
pymobiledevice3 media-stream version check solely to establish HID
authorization; it does not rely on receiving video frames. iOS 27+ uses the
native path. This compatibility path is **not represented as certified or
validated by real-device CI**. If a device refuses to start the stream, the
server returns an explicit error.

Text input behaves differently by character set:

- **ASCII:** characters are entered through the virtual keyboard, including
  Shift, Return, and Tab handling.
- **Text containing non-ASCII characters:** the server writes the text to the
  iPhone clipboard and simulates `Cmd+V`. **This overwrites the iPhone's
  existing clipboard contents.** Focus the destination field first; some apps
  may not support this paste shortcut.

Hardware key mappings:

| Key | HID usage |
|---|---|
| `home` | Consumer `0x40` (Menu) |
| `volume_up` | Consumer `0xE9` |
| `volume_down` | Consumer `0xEA` |
| `lock` | Consumer `0x30` (Power) |
| `siri` | Consumer `0xCF` (Voice Command) |

## Troubleshooting

| Symptom | What to check |
|---|---|
| Cannot connect to usbmuxd | Install Apple Devices or usbmuxd, reconnect the data cable, and run `pymobiledevice3 doctor`. |
| The iPhone has not trusted this computer | Unlock the phone, tap **Trust**, and enter the device passcode. |
| No iPhone detected | Try a data-capable cable, unlock the phone, and confirm it appears in `pymobiledevice3 usbmux list`. |
| Developer service refused / `InvalidServiceError` | Enable Developer Mode and restart, run `pymobiledevice3 mounter auto-mount`, and close Xcode Device Hub or QuickTime mirroring. |
| Screenshot is black or fails | Unlock and wake the phone, wait for the lock screen to disappear completely, and retry. |
| HID authorization fails | Close other screen-mirroring programs, reconnect the device, restart the MCP server, and restart the iPhone if necessary. |
| Non-ASCII text is not entered | Focus the input field first. Some apps do not support `Cmd+V`; remember that this input method replaces the clipboard. |
| Actions target the wrong device | Pass an explicit `udid` or set `IOS_MCP_UDID`. |
| OCR misses text | Increase image contrast or font size where possible, avoid occluded or stylized text, and try a smaller `region`. Check `min_confidence` is not filtering out useful results. |
| Template matching is unstable | Capture a new template at the current resolution, display zoom, orientation, and theme, then inspect scores with `ios_find_image`. |
| Tap Lab is unreachable from the phone | Verify the LAN address, same-network connectivity, and the computer firewall rule for TCP port 8765. |

Useful diagnostic commands:

```bash
pymobiledevice3 doctor
pymobiledevice3 usbmux list
```

## Limitations

- Only USB-connected iPhones are supported by default device discovery; network
  paired devices are not included.
- One process maintains one userspace tunnel at a time. Multiple devices require
  switching or tunneld.
- Screenshots and taps do not work while the phone is locked because of iOS
  security restrictions.
- Coordinate conversion does not dynamically adapt to screen rotation.
- Non-ASCII text input depends on the clipboard and `Cmd+V`, and overwrites the
  existing clipboard contents.
- The HID media-stream authorization compatibility path still requires
  real-device validation on the specific device and iOS version; failures are
  returned explicitly rather than treated as successful input.
- OCR can miss or misread very small, low-contrast, stylized, or obscured text.
- Template matching is sensitive to scale and rotation. Recapture templates when
  resolution, display zoom, orientation, or theme changes.

## Security

This server gives an MCP client the ability to observe the iPhone screen, enter
text, tap and swipe, press hardware buttons, and—in the non-ASCII input path—
replace the device clipboard. Use it only with clients and prompts you trust,
and inspect proposed actions before allowing consequential operations.

Run the MCP server locally through **stdio**, or bind SSE/streamable HTTP only to
**`127.0.0.1`**. Do not expose the MCP port to a LAN or the public internet. The
separate Tap Lab command binds to `0.0.0.0` only so a phone on the same trusted
LAN can open its static test page; stop that server after testing.
