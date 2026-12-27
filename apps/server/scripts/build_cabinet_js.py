#!/usr/bin/env python3
"""Собирает static/cabinet/cabinet.js из частей в cabinet/js/.

Части лежат по порядку имён (00-, 10-, ... e0-) и склеиваются без изменений.
Каждая часть начинается на границе верхнего определения внутри общей функции
кабинета, поэтому отдельно как скрипт она не запускается.

  python3 apps/server/scripts/build_cabinet_js.py          # записать cabinet.js
  python3 apps/server/scripts/build_cabinet_js.py --check  # только проверить
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
PACKAGE = SRC_ROOT / "twobrain_rec_server" / "cabinet"
JS_CATALOG_PATH = SRC_ROOT / "twobrain_rec_server" / "i18n" / "js_catalog.py"
PARTS_DIR = PACKAGE / "js"
STATIC_DIR = PACKAGE / "static" / "cabinet"
TARGET = STATIC_DIR / "cabinet.js"


def build() -> str:
    parts = sorted(PARTS_DIR.glob("*.js"))
    if not parts:
        raise SystemExit(f"Нет частей в {PARTS_DIR}")
    return "".join(part.read_text(encoding="utf-8") for part in parts)


def build_i18n_bundles() -> dict[str, str]:
    spec = importlib.util.spec_from_file_location("_graf_js_catalog", JS_CATALOG_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit(f"Не удалось прочитать {JS_CATALOG_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    js_i18n = module.JS_I18N

    bundles: dict[str, str] = {}
    for lang in ("ru", "en"):
        payload = json.dumps(js_i18n[lang], ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        safe_payload = (
            payload.replace("<", "\\u003c")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )
        bundles[f"i18n-{lang}.js"] = f"window.__GRAF_I18N__={safe_payload};\n"
    return bundles


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="не писать файл, а сравнить")
    args = parser.parse_args()
    outputs: list[tuple[Path, str]] = [(TARGET, build())]
    for filename, content in build_i18n_bundles().items():
        outputs.append((STATIC_DIR / filename, content))

    mismatches: list[str] = []
    for path, built in outputs:
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current != built:
            if args.check:
                mismatches.append(path.name)
            else:
                path.write_text(built, encoding="utf-8")
    if mismatches:
        print(
            f"Файлы {', '.join(mismatches)} устарели. "
            "Запустите scripts/build_cabinet_js.py.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
