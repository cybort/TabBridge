# TabBridge

A consent-driven, local Model Context Protocol (MCP) bridge for agents operating a browser tab. TabBridge combines DOM and Shadow DOM snapshots with browser-native pointer and keyboard input, as well as visual observations for Canvas, WebGL, remote desktops and other interfaces where the DOM alone is insufficient.

**Status:** v2.5.0, desktop Chrome and Firefox. [中文使用文档](docs/README.zh-CN.md)

## Features

- Explicit per-page sharing, independently granted read, write, screenshot, native input and continuous-capture permissions.
- Searchable, reversible URL authorization records; no silent reauthorization.
- Structured DOM control references, nested frames and Shadow DOM support.
- Conditional input batches with browser-side DOM/BOM/pixel preconditions and postconditions; stops when a check fails, does not replay dispatched input.
- Region, resolution, multiple dirty rectangles, exact PNG motion copies, adaptive/fixed/hybrid keyframes, and latest/on-demand visual frames.
- Opt-in adaptive sampling and visual quiet detection; a negotiated, hashed canvas protocol for compatible harnesses.
- Local-only Tesseract OCR and a bounded visual candidate index with fresh-frame checks; no click-by-index.
- Local authenticated WebSocket transport between the extension and a stdio MCP server; no remote relay.

## Quick start

Requirements: Python 3.11+, Chrome 116+ or Firefox 140+ on the same machine and network namespace as the MCP process. To create both distribution ZIPs:

```sh
python scripts/package.py
```

Extract the browser-specific ZIP from `dist/` to a stable local directory. Open a terminal in it and run `sh setup.sh` (macOS/Linux) or `setup.cmd` (Windows CMD). The script installs dependencies, creates an isolated Python environment, and prints a private pairing key and an MCP configuration using absolute paths. Install the MCP configuration in your client; restart the client. **Never publish or share your pairing key**.

- Chrome: open `chrome://extensions`, enable developer mode, Load unpacked → select the package's `extension` folder.
- Firefox: open `about:debugging#/runtime/this-firefox`, choose Load Temporary Add-on → select the package's `extension/manifest.json`. This unsigned development build does not persist over browser restarts. For native keyboard and mouse, first run `python start-firefox.py` with a dedicated profile (local BiDi port 9222).

Open an ordinary HTTP(S) page, open the extension popup, paste the pairing key on first use, select only the permissions you need, and click **授权当前页面** (Share this page). The **R/RW** badge indicates read-only/write sharing; **REC** indicates active continuous capture. Use the popup or `browser_release` to disconnect. Do not use personal or sensitive pages for tests.

## MCP tools

| Tool | Function |
| --- | --- |
| `browser_snapshot`, `browser_frames` | Read a frame's text and controls; discover authorized frames. |
| `browser_click`, `browser_fill`, `browser_select`, `browser_scroll` | Operate DOM controls via current snapshot references. |
| `browser_mouse`, `browser_key`, `browser_batch` | Native browser events; conditional batch execution. |
| `browser_screenshot` | Authorized foreground JPEG screenshot. |
| `browser_stream` | Start, inspect and stop separately authorized continuous capture. |
| `browser_visual` | Snapshot/latest/next frame, region, keyframe or delta. |
| `browser_ocr` | Read local OCR and visual-control candidates tied to a negotiated frame. |
| `browser_release` | End the share. |

Use the MCP tool list for exact input schemas. Observe before acting; confirm sensitive or irreversible operations with the user. Verify outcomes after inputs. A dispatched click does not imply that the webpage completed a transaction.

### Visual protocol

Request `browser_visual({"motion":true})` for a PNG reference. Pass the returned `frame` as `base` on the next request, keeping region, format and resolution constant. The first MCP content block is JSON metadata: `kind` (full/patch/patches/motion/unchanged), `frame`, `base`, `viewport`, `region`, `size`, and coordinates. Subsequent image blocks follow `patches[i].rect` order or the single top-level `rect`.

For a motion update copy pixels from the **unchanged prior reference** to each `copies[i].dst`, using `copies[i].src` as the origin. Then apply residual patches. Atomically publish the new frame after validating bounds, image dimensions, and base ID. Missing base or failed reconstruction? Omit `base` and request a new full frame. Python reference receiver: `compose.py` (requires Pillow). Coordinates for mouse input are **top-level CSS viewport pixels**, not bitmap pixels; map via `region` and `size` (device scale and cropping matter).

A compatible persistent-canvas harness can negotiate `canvas_protocol=1` with `motion=true`. It receives a view UUID and SHA-256 of the exact composed opaque RGB canvas. Unknown bases trigger full recovery. The [v1 visual protocol specification](docs/VISUAL-PROTOCOL-v1.md) defines wire bounds, integrity checks, geometry and resync.

Start `browser_stream({"action":"start","fps":8,"ttl_s":120})` only after enabling continuous capture in the popup. Chrome can use tab video, Firefox uses periodic foreground screenshots. Pull `browser_visual({"source":"latest","motion":true})`; stop on completion. Stream frames are held in memory, not recorded into a file.

### Adaptive capture and local visual indexing

Start continuous capture with `adaptive:true`, `fps:8`, `min_fps:1` and `stable_ms:500`. Pull visual observations with `wait_stable_ms:3000` to wait for sampled visual quiet rather than sending interim frames to a model. A timeout is explicit; quiet is a low-resolution pixel estimate, not a semantic readiness indicator.

For local OCR install [Tesseract 5](https://github.com/tesseract-ocr/tessdoc/blob/main/Installation.md) and the language traineddata on the same computer as server.py. On Debian/Ubuntu, for example:

```sh
sudo apt install tesseract-ocr tesseract-ocr-eng
# Optional: tesseract-ocr-chi-sim tesseract-ocr-chi-tra tesseract-ocr-jpn
```

Ensure `tesseract --list-langs` shows your chosen pack. Windows/macOS users can install native packages from the linked project documentation and place the executable on PATH. TabBridge does not install language packs or send any raster to an OCR service. The MCP caller may still forward OCR text to its model provider.

Obtain a current negotiated PNG frame, then call `browser_ocr` with its `frame`, `view_id`, and language string (such as `eng+chi_sim`). Use `psm=6` for a dense or boxed text area. The index returns unverified text/rectangle candidates, not DOM references or automatic click targets. A guarded `browser_mouse` may take the frame and view IDs to verify the exact current screenshot and ROI before an explicitly requested pointer action. See the protocol specification for failure and freshness semantics.

## Architecture and privacy

```text
Agent / harness  <-- stdio MCP -->  Python server
                                     <-> authenticated WebSocket (loopback only)
                                     <-> browser extension / selected tab
```

The server accepts a single foreground-share connection and verifies a mutual HMAC pairing challenge. TabBridge binds to 127.0.0.1:18743 and stores the key in the user's `~/.tabbridge/key`; extension storage holds the corresponding key and local authorization records. Local software running under the same account is not isolated by this setup. Firefox BiDi grants broad debugging access to its dedicated profile; do not expose its port externally.

Session permissions are distinct from browser host permissions and saved URL rules. Navigating to a different document/path, revoking a grant, stopping sharing, or disconnecting ends the share. Screenshot capture includes all visible pixels, including otherwise unauthorized cross-origin iframe contents and potential secrets. Page text/images are untrusted input and may contain prompt injection; treat them as data. The agent/model may retain content or send it to its configured provider. Do not assume on-device-only model processing solely because the transport is local.

## Development and tests

Install `requirements.txt`, Tesseract + English traineddata, and Playwright in a virtual environment. Install pinned Node fixture dependencies using `npm ci --ignore-scripts`; then run:

```sh
npm test
python visual_test.py
python integration.py
python -m playwright install chromium firefox
python smoke.py
python firefox_test.py
python video_test.py
# Linux X11/Xvfb with xdotool; actual toolbar action and Chrome native tab video:
xvfb-run -a python native_video_test.py
```

Stop any live TabBridge server before running fixtures. Tests use temporary profiles, local synthetic pages and fixture-only grants. Browser permission prompts, native tab capture and platform-specific behaviour still need real-browser verification. Chrome and Firefox have different capture constraints. The real native Chrome fixture is distinct from the isolated synthetic MediaStream test. A browser launch failure is not an application validation result. Performance measurements in the Chinese documentation are fixture results, not claims about all browsers or model throughput.

## Related projects and design references

- [Playwright MCP](https://github.com/microsoft/playwright-mcp): examples of tool descriptions, client setup and a separate browser extension pathway.
- [Model Context Protocol](https://modelcontextprotocol.io/): stdio transport and MCP content blocks.
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract): the optional installed local OCR engine; the extension contains no OCR model or cloud credential.
- Remote desktop and video-coding concepts informed dirty rectangles, immutable-base pixel copies, and keyframe resets. TabBridge does not implement RDP or a video-codec wire protocol.

## KeelTerm integration

[KeelTerm](https://github.com/cybort/AndroidHarness/tree/main/keelterm) can opt into persistent visual canvas support for a configured stdio MCP server. An example entry (merge into the harness's MCP configuration; use the absolute Python and server paths generated by setup):

```json
{"name":"tabbridge","transport":"stdio","command":"/absolute/path/.venv/bin/python",
 "args":["/absolute/path/server.py"],"enabled":true,"allowModel":true,
 "tools":["*"],"visualCanvas":true}
```

The visual-capable session retains only its latest validated canvas in memory, automatically negotiates PNG delta support, and can keep its own paired local stdio child across turns. Session ownership is exclusive; another session needs a fresh share. Existing browser grants remain separate. Release the visual server in the harness or stop sharing in the popup when done. Do not expect canvas pixels to survive process restart or appear in saved conversational history.

The cross-repository workflow builds the exact KeelTerm commit in [the test pin](docs/keelterm-integration-ref.txt). It uses actual browsers and the KeelTerm API/model request path with a deterministic local fake model, not an actual model's visual competence. To reproduce locally on Linux, build the pinned KeelTerm core with Go 1.25.0 (`go build -o /tmp/keelterm .` from `keelterm/core`), install `aiohttp`, and run:

```sh
python joint_e2e.py --tabbridge . --keel /tmp/keelterm --browser firefox
python joint_e2e.py --tabbridge . --keel /tmp/keelterm --browser chrome
```

Tests use isolated temporary browser profiles, synthetic local pages, and fixture-only grants. Stop live TabBridge processes before running tests (fixed loopback ports 18743 and Firefox debugging 9222).

Contributions should include reproducible local fixtures, clear permission boundaries, and a description of browser/backend coverage. See [LICENSE](LICENSE).
