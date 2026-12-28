#!/usr/bin/env python3
"""Package GRAF Meeting Bridge for Chromium stores (Chrome/Edge/Yandex/Brave/Opera/Vivaldi) and Firefox AMO."""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHROMIUM_FILES = (
    "manifest.json",
    "background.js",
    "classifier.js",
    "meeting-probe.js",
    "icons/icon-16.png",
    "icons/icon-32.png",
    "icons/icon-48.png",
    "icons/icon-128.png",
)
FIREFOX_FILES = (
    ("manifest.firefox.json", "manifest.json"),
    ("background-firefox.js", "background-firefox.js"),
    ("classifier-classic.js", "classifier-classic.js"),
    ("meeting-probe.js", "meeting-probe.js"),
    ("icons/icon-16.png", "icons/icon-16.png"),
    ("icons/icon-32.png", "icons/icon-32.png"),
    ("icons/icon-48.png", "icons/icon-48.png"),
    ("icons/icon-128.png", "icons/icon-128.png"),
)
DETERMINISTIC_TIME = (2026, 1, 1, 0, 0, 0)


def validate_manifest(path: Path, expected_mv: int) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("manifest_version") != expected_mv:
        raise ValueError(f"{path.name}: expected manifest_version={expected_mv}, got {data.get('manifest_version')}")
    icons = data.get("icons") or {}
    for size in ("16", "32", "48", "128"):
        icon_rel = icons.get(size)
        if not icon_rel or not (ROOT / icon_rel).is_file():
            raise ValueError(f"{path.name}: missing icon {size}: {icon_rel}")
    bg = data.get("background") or {}
    if isinstance(bg.get("service_worker"), str) and not (ROOT / bg["service_worker"]).is_file():
        raise ValueError(f"{path.name}: missing background service_worker: {bg['service_worker']}")
    for script in bg.get("scripts") or []:
        if not (ROOT / script).is_file():
            raise ValueError(f"{path.name}: missing background script: {script}")
    for cs in data.get("content_scripts") or []:
        for js in cs.get("js") or []:
            if not (ROOT / js).is_file():
                raise ValueError(f"{path.name}: missing content script: {js}")
    return data


def build_zip(out_path: Path, entries: list[tuple[Path, str]]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for src, arcname in entries:
            if not src.is_file():
                raise FileNotFoundError(f"missing required file: {src}")
            info = zipfile.ZipInfo(filename=arcname, date_time=DETERMINISTIC_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, src.read_bytes())


def verify_zip(zip_path: Path, expected_names: set[str], expected_mv: int) -> None:
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if names != expected_names:
            raise ValueError(f"{zip_path.name}: unexpected contents: {sorted(names)} != {sorted(expected_names)}")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if manifest.get("manifest_version") != expected_mv:
            raise ValueError(f"{zip_path.name}: manifest_version mismatch")
        if zf.testzip() is not None:
            raise ValueError(f"{zip_path.name}: zip integrity check failed")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    chromium_manifest = validate_manifest(ROOT / "manifest.json", 3)
    firefox_manifest = validate_manifest(ROOT / "manifest.firefox.json", 2)
    version = chromium_manifest["version"]
    if firefox_manifest["version"] != version:
        raise ValueError(f"version mismatch: chromium={version} firefox={firefox_manifest['version']}")

    gecko_id = ((firefox_manifest.get("browser_specific_settings") or {}).get("gecko") or {}).get("id")
    dist_cfg = json.loads((ROOT / "distribution.json").read_text(encoding="utf-8"))
    if gecko_id != dist_cfg.get("firefoxExtensionId"):
        raise ValueError(f"firefoxExtensionId mismatch: manifest={gecko_id} distribution.json={dist_cfg.get('firefoxExtensionId')}")

    chromium_zip = args.out_dir / f"graf-meeting-bridge-chromium-{version}.zip"
    firefox_zip = args.out_dir / f"graf-meeting-bridge-firefox-{version}.zip"

    if not args.verify_only:
        build_zip(chromium_zip, [(ROOT / rel, rel) for rel in CHROMIUM_FILES])
        build_zip(firefox_zip, [(ROOT / src, dst) for src, dst in FIREFOX_FILES])

    verify_zip(chromium_zip, set(CHROMIUM_FILES), 3)
    verify_zip(firefox_zip, {dst for _, dst in FIREFOX_FILES}, 2)
    print(f"chromium_zip={chromium_zip} bytes={chromium_zip.stat().st_size}")
    print(f"firefox_zip={firefox_zip} bytes={firefox_zip.stat().st_size}")
    print("extension_package=pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
