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
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "twobrain_rec_server" / "cabinet"
PARTS_DIR = PACKAGE / "js"
TARGET = PACKAGE / "static" / "cabinet" / "cabinet.js"


def build() -> str:
    parts = sorted(PARTS_DIR.glob("*.js"))
    if not parts:
        raise SystemExit(f"Нет частей в {PARTS_DIR}")
    return "".join(part.read_text(encoding="utf-8") for part in parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="не писать файл, а сравнить")
    args = parser.parse_args()
    built = build()
    current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else None
    if args.check:
        if current != built:
            print(
                "cabinet.js не совпадает с частями из cabinet/js/. "
                "Запустите scripts/build_cabinet_js.py.",
                file=sys.stderr,
            )
            return 1
        return 0
    if current != built:
        TARGET.write_text(built, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
