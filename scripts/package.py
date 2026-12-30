#!/usr/bin/env python3
"""Build browser-specific source distributions without browser profiles or keys."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
COMMON = (
    "server.py", "native.py", "compose.py", "ocr.py", "setup.sh", "setup.cmd",
    "requirements.txt", "README.md", "LICENSE", "docs/README.zh-CN.md",
    "management_test.cjs", "motion_test.cjs", "tiles_test.cjs", "cadence_test.cjs", "visual_test.py",
    "package.json", "package-lock.json", "docs/VISUAL-PROTOCOL-v1.md", "docs/keelterm-integration-ref.txt", "joint_e2e.py",
)
EXTRA = {
    "Chrome": ("mock.cjs", "integration.py", "smoke.py", "video_test.py", "native_video_test.py"),
    "Firefox": ("firefox_test.py", "start-firefox.py"),
}

def package(browser, destination):
    manifest = ROOT / ("extension/manifest.json" if browser == "Chrome" else "variants/firefox/manifest.json")
    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    name = f"TabBridge-{browser}-{version}"
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / f"{name}.zip"
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for item in (*COMMON, *EXTRA[browser]):
            archive.write(ROOT / item, f"{name}/{item}")
        for file in sorted((ROOT / "extension").iterdir()):
            if not file.is_file() or file.name == "manifest.json":
                continue
            if browser == "Firefox" and file.name in {"video.html", "video.js"}:
                continue
            archive.write(file, f"{name}/extension/{file.name}")
        archive.write(manifest, f"{name}/extension/manifest.json")
    print(output)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    for browser in EXTRA:
        package(browser, args.output)
