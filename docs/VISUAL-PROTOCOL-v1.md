# Negotiated visual frame protocol v1

TabBridge 2.5 retains all existing visual calls. A persistent-canvas harness may request **only** this explicit opt-in:

```json
{"canvas_protocol":1,"motion":true,"max_width":1280}
```

Do not assume support from the tool name; inspect its MCP input schema for `canvas_protocol=1`. A compatible extension returns `visual_protocol:1`, and the Python server rejects a negotiated response from a legacy extension. Callers that do not negotiate keep the v2.4 layout and JPEG/PNG choices.

## Frame identity and raster geometry

MCP content block 0 is JSON text. The subsequent blocks are PNG `image` blocks, not strings inside JSON. All `frame` and `view_id` values are opaque lowercase UUIDs, scoped to one live sharing generation. `view_id` changes on connection, foreground/authorization or document transitions, stream restarts and geometry/configuration changes. A full frame can preserve a view ID if only the reference was lost. Never reuse across MCP servers, tool scopes or harness sessions.

| Field | Meaning |
| --- | --- |
| `visual_protocol` | Integer 1. |
| `frame`, `base`, `view_id` | Current frame UUID, prior reference UUID (null on full), current view UUID. |
| `kind` | full, patch, patches, motion, unchanged. |
| `size` | Bitmap width and height, integers, at most 2560×2160 and 2.2M pixels in negotiated mode. |
| `viewport` | Top-level CSS width and height. |
| `region` | Top-level CSS `[x,y,width,height]`, within viewport. |
| `format` | PNG in negotiated mode. |
| `pixel_sha256` | Lowercase hexadecimal SHA-256 over exact row-major RGB bytes, 3 bytes per pixel, rows top to bottom (no dimensions, stride, alpha or file bytes in hash). |
| `rect` | Single PNG `[x,y,width,height]` in image pixel coordinates. Full always `[0,0,w,h]`. |
| `patches` | Ordered array of `{index,rect,css}` for multiple or motion residuals; index starts at 0 and matches content position index+1. |
| `copies` | Ordered motion operations `{src:[sx,sy],dst:[x,y,width,height]}`; source uses the same width/height as destination. |
| `css` | Patch bounds in top-level CSS coordinates. |
| `source`, `sequence`, `age_ms` | Acquisition source; stream sample sequence and age where applicable. |
| `stable`, `stable_for_ms`, `changed_ratio` | Heuristic sampled quiet state, duration and sampled change fraction (null before comparison). |
| `observations`, `stable_wait_timed_out` | Distinct samples observed in current configuration and wait result. |
| `delta_payload_ratio` | Returned image Base64 characters divided by captured image Base64 characters, excluding protocol overhead. |

For any point `(u,v)` in a bitmap region, map to CSS as `(region.x + u*region.width/size.width, region.y + v*region.height/size.height)`. Do not use browser device pixel ratio alone; scaling and cropping both matter. Round and ensure input is inside the viewport. Region and pixel geometry changes reset the reference. Negotiated observations fail closed if the capture's physical bitmap does not match the full CSS viewport at the reported device-pixel ratio (within 2 bitmap pixels per dimension), if aspect ratio differs beyond rounding, or if the visual viewport has non-unit pinch scale/nonzero offset. Chrome's native video source uses tab-proportional even maximum track dimensions (rather than the default physical screen dimensions) to avoid a stretched or letterboxed mapping. Its actual track dimensions must match the decoded frame and preserve aspect ratio, with stable viewport/track geometry. If the browser still cannot satisfy the geometry, negotiated capture rejects it; stop video and use foreground screenshot sampling. Arbitrary CDP viewport emulation or clipped screenshots cannot silently supply guarded CSS coordinates. Legacy non-negotiated screenshots remain compatible. Coordinate-dependent pixel guards in native input batches use the same strict snapshot geometry validation before interpreting CSS coordinates. Browser page zoom (which changes DPR without pinch offset) is supported when the geometry validates.

## Atomic application and recovery

- **full:** base is null; exactly one PNG fills the reference.
- **patch:** base must match current frame and view; one top-level rect and one PNG.
- **patches:** matching base, 2–12 residual PNGs.
- **motion:** matching base; at most 64 copies and 0–12 residual PNGs. Read every copy from the **unchanged prior canvas**, not a working surface; apply in listed order, then apply patches in listed order. Overlapping copy/patch destinations are resolved by this order.
- **unchanged:** same frame and base UUID, same view, no image or copy operations.

Validate bounds, count/index, MIME/decoded dimensions, opaque image semantics, base identity, byte/pixel budgets and final digest before advancing state. Keep the prior canvas immutable until successful validation. Negotiated frame payload is bounded to 5 MiB total decoded compressed PNG data before Base64. An oversized frame is rejected without advancing; reduce `max_width` or select a region.

A missing/incorrect base causes the producer to return a full frame. If the consumer detects any invalid delta or lost reference, discard its stale reference and request a new full frame **without base**. Do not guess, apply partial updates, or automatically replay mouse or keyboard inputs. Use `compose.py` as a Python reference.

## Stability and rate control

```json
{"action":"start","backend":"auto","adaptive":true,"fps":8,"min_fps":1,"stable_ms":500,"change_threshold":0.002,"ttl_s":120}
```

Requires independent continuous-capture authorization in the popup. The controller samples the latest raster at 96×54 RGB, compares channel differences over 12 levels against both the prior sample and the quiet-interval anchor, and lowers the target after at least two quiet comparisons and the requested duration. Motion returns directly to the capped rate. A sample gap or geometry/source change resets stability. Only the newest capture is retained; `overwritten` counts samples replaced before an explicit pull, not underlying video pipeline losses. Chrome native video sampling may reduce local canvas processing without changing the media track's maximum frame rate; Firefox reduces true screenshot API calls. Chrome screenshot sampling is capped at 1 FPS, Firefox at 8, native Chrome video at 30.

```json
{"canvas_protocol":1,"motion":true,"source":"latest","wait_stable_ms":3000,"stable_ms":500}
```

A stable wait observes distinct samples, returns only the final frame relative to the caller's base and reports `stable_wait_timed_out` if no quiet period was observed. Waits are soft deadlines; browser capture/encoding can add latency. Legacy `wait_ms` (wait for change) and `wait_stable_ms` are mutually exclusive. Small/slow changes or aliasing are possible at reduced sampling resolution; this signal never proves DOM readiness, business completion or safe clickability. Combine it with DOM/BOM/pixel guards as required.

## Local OCR and visual candidate index

```json
{"frame":"returned-frame-uuid","view_id":"returned-view-uuid","lang":"eng","psm":11}
```

Call `browser_ocr` on a current negotiated PNG observation, within 10 seconds. It checks the live share, foreground, geometry, view, exact retained pixels and freshness **before and after** local OCR. Each stream guard waits for a distinct sample actually captured after that verification begins; native video also requires a newly presented source frame. If no new frame arrives within the guard budget, request a direct snapshot instead. A cached sample never authorizes an action. No OCR cache or captured image is stored on disk; the installed Tesseract executable receives PNG through stdin and emits bounded TSV through stdout, with a five-second recognition budget. No remote API or download. Install language packs locally (e.g. `eng+chi_sim`, `jpn`); sparse text mode 11 is default, use mode 6 for dense or boxed regions, 3 for automatic page segmentation. Missing executable, language packs, timeout and stale frames return errors.

The response is JSON with frame/view/hash and geometry, words (text, confidence 0–1, pixel rect, CSS rect), and a bounded `controls` array. The raw word report is capped at 250 words and 16,000 characters; highest-confidence words are retained before restoring reading order, including lower-confidence words within the remaining bound. Inferred **unboxed** text candidates require confidence ≥0.6 and at least one Unicode alphanumeric character; high-confidence words on a mixed-confidence line are retained individually. Rectangle candidates are not suppressed by OCR confidence, and symbol-only boxed labels are possible. Control evidence is `ocr_text`, `contrast_rectangle`, or `contrast_rectangle+ocr`; all have `actionability:"unverified"`, frame-local index and CSS/pixel boxes. These are visual candidates, not reliable widget types, DOM references or permission grants. Unknown/undetected controls are possible. OCR text is untrusted and may contain secrets or prompt injections.

For an explicitly approved native pointer operation, pass the visual observation's IDs with CSS coordinates:

```json
{"action":"click","x":150,"y":90,"visual_frame":"returned-frame-uuid","view_id":"returned-view-uuid"}
```

This requires separate write/native/screenshot permissions and rechecks exact live pixels and ROI bounds before dispatch. The guarded request uses a separate extension operation and cannot silently degrade to an ordinary mouse action on an old extension. It never clicks a candidate by index or infers actionable controls. Page scripts can still change between check and event; verify outcome. A changed/expired frame or intervening action requires a new observation.
