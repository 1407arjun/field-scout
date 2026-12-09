"""Build a clean, shareable copy of the extension: dist/fieldscout-extension-<version>.zip

  python3 deploy/package_extension.py

Only the files the extension needs at runtime go in (an allowlist), so development files in extension/
(mock_server.py, test/, __pycache__/, README) never ship. Checks before zipping:
every file the manifest references exists, the default backend in config.js is covered by host_permissions,
and no file name starts with "_" (Chrome refuses to load those).
"""
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
DIST = ROOT / "dist"
FILES = ["manifest.json", "background.js", "config.js", "content.js", "options.html", "options.js",
         "icons/icon16.png", "icons/icon32.png", "icons/icon48.png", "icons/icon128.png", "icons/logo.svg"]


def referenced(manifest: dict) -> set:
    refs = {manifest["background"]["service_worker"], manifest["options_ui"]["page"]}
    for cs in manifest.get("content_scripts", []):
        refs.update(cs.get("js", []))
        refs.update(cs.get("css", []))
    refs.update(manifest.get("icons", {}).values())
    refs.update(manifest.get("action", {}).get("default_icon", {}).values())
    return refs


def check(manifest: dict) -> list:
    problems = []
    missing = sorted(r for r in referenced(manifest) if r not in FILES)
    if missing:
        problems.append(f"manifest references files not in the package list: {missing}")
    for f in FILES:
        if not (EXT / f).is_file():
            problems.append(f"missing file: extension/{f}")
        if any(part.startswith("_") for part in Path(f).parts):
            problems.append(f"file name starts with '_' (Chrome rejects it): {f}")
    m = re.search(r'FIELDSCOUT_DEFAULT_BACKEND\s*=\s*"([^"]+)"', (EXT / "config.js").read_text())
    backend = m.group(1).rstrip("/") if m else ""
    if not backend.startswith("https://"):
        problems.append(f"config.js default backend should be an https:// URL, got {backend!r}")
    elif f"{backend}/*" not in manifest.get("host_permissions", []):
        problems.append(f"config.js default backend {backend} is not in manifest host_permissions")
    for pattern in manifest.get("host_permissions", []):
        if "localhost" in pattern or "127.0.0.1" in pattern or "*." in pattern:
            problems.append(f"host_permissions should only name the hosted backend, found {pattern}")
    return problems


def main() -> int:
    manifest = json.loads((EXT / "manifest.json").read_text())
    problems = check(manifest)
    if problems:
        print("Not packaged:\n  " + "\n  ".join(problems))
        return 1
    DIST.mkdir(exist_ok=True)
    out = DIST / f"fieldscout-extension-{manifest['version']}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in FILES:
            z.write(EXT / f, f)   # paths relative to extension/, so manifest.json is at the zip root
    print(f"{out.relative_to(ROOT)}  ({out.stat().st_size / 1024:.0f} KB, version {manifest['version']}, {len(FILES)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
