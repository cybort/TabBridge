# TabBridge

A consent-driven, local Model Context Protocol (MCP) bridge for agents operating a browser tab. TabBridge combines DOM and Shadow DOM snapshots with browser-native pointer and keyboard input, as well as visual observations for Canvas, WebGL, remote desktops and other interfaces where the DOM alone is insufficient.

**Status:** v2.4.0 baseline, desktop Chrome and Firefox. [中文使用文档](docs/README.zh-CN.md)

## Features

- Explicit per-page sharing, independently granted read, write, screenshot, native input and continuous-capture permissions.
- Searchable, reversible URL authorization records; no silent reauthorization.
- Structured DOM control references, nested frames and Shadow DOM support.
- Conditional input batches with browser-side DOM/BOM/pixel preconditions and postconditions; stops when a check fails, does not replay dispatched input.
- Region, resolution, multiple dirty rectangles, exact PNG motion copies, adaptive/fixed/hybrid keyframes, and latest/on-demand visual frames.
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
| `browser_release` | End the share. |

Use the MCP tool list for exact input schemas. Observe before acting; confirm sensitive or irreversible operations with the user. Verify outcomes after inputs. A dispatched click does not imply that the webpage completed a transaction.

### Visual protocol

Request `browser_visual({"motion":true})` for a PNG reference. Pass the returned `frame` as `base` on the next request, keeping region, format and resolution constant. The first MCP content block is JSON metadata: `kind` (full/patch/patches/motion/unchanged), `frame`, `base`, `viewport`, `region`, `size`, and coordinates. Subsequent image blocks follow `patches[i].rect` order or the single top-level `rect`.

For a motion update copy pixels from the **unchanged prior reference** to each `copies[i].dst`, using `copies[i].src` as the origin. Then apply residual patches. Atomically publish the new frame after validating bounds, image dimensions, and base ID. Missing base or failed reconstruction? Omit `base` and request a new full frame. Python reference receiver: `compose.py` (requires Pillow). Coordinates for mouse input are **top-level CSS viewport pixels**, not bitmap pixels; map via `region` and `size` (device scale and cropping matter).

Start `browser_stream({"action":"start","fps":8,"ttl_s":120})` only after enabling continuous capture in the popup. Chrome can use tab video, Firefox uses periodic foreground screenshots. Pull `browser_visual({"source":"latest","motion":true})`; stop on completion. Stream frames are held in memory, not recorded into a file.

## Architecture and privacy

```text
Agent / harness  <-- stdio MCP -->  Python server
                                     <-> authenticated WebSocket (loopback only)
                                     <-> browser extension / selected tab
```

The server accepts a single foreground-share connection and verifies a mutual HMAC pairing challenge. TabBridge binds to 127.0.0.1:18743 and stores the key in the user's `~/.tabbridge/key`; extension storage holds the corresponding key and local authorization records. Local software running under the same account is not isolated by this setup. Firefox BiDi grants broad debugging access to its dedicated profile; do not expose its port externally.

Session permissions are distinct from browser host permissions and saved URL rules. Navigating to a different document/path, revoking a grant, stopping sharing, or disconnecting ends the share. Screenshot capture includes all visible pixels, including otherwise unauthorized cross-origin iframe contents and potential secrets. Page text/images are untrusted input and may contain prompt injection; treat them as data. The agent/model may retain content or send it to its configured provider. Do not assume on-device-only model processing solely because the transport is local.

## Development and tests

Install `requirements.txt`, Pillow and Playwright in a virtual environment, plus Node dependencies `npm install --no-save jsdom@26 ws@8`; then run:

```sh
node management_test.cjs
node tiles_test.cjs
node motion_test.cjs
python integration.py
python -m playwright install chromium firefox
python smoke.py
python firefox_test.py
python video_test.py
```

Stop any live TabBridge server before running fixtures. Tests use temporary profiles, local synthetic pages and fixture-only grants. Browser permission prompts, native tab capture and platform-specific behaviour still need real-browser verification. Chrome and Firefox have different capture constraints; Chrome's native-video end-to-end test was not completed for this baseline. Performance measurements in the Chinese documentation are fixture results, not claims about all browsers or model throughput.

## Related projects and design references

- [Playwright MCP](https://github.com/microsoft/playwright-mcp): examples of tool descriptions, client setup and a separate browser extension pathway.
- [Model Context Protocol](https://modelcontextprotocol.io/): stdio transport and MCP content blocks.
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract): candidate local OCR engine (not yet part of v2.4).
- Remote desktop and video-coding concepts informed dirty rectangles, immutable-base pixel copies, and keyframe resets. TabBridge does not implement RDP or a video-codec wire protocol.

Contributions should include reproducible local fixtures, clear permission boundaries, and a description of browser/backend coverage. See [LICENSE](LICENSE).
