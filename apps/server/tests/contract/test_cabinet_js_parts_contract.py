"""Собранный cabinet.js должен точно совпадать с частями из cabinet/js/."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

SERVER_ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = SERVER_ROOT / "scripts" / "build_cabinet_js.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_cabinet_js", BUILD_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cabinet_js_matches_its_parts() -> None:
    builder = _load_builder()
    assert builder.TARGET.read_text(encoding="utf-8") == builder.build(), (
        "cabinet.js не совпадает с частями. "
        "Запустите python3 apps/server/scripts/build_cabinet_js.py"
    )


def test_cabinet_js_parts_are_ordered_and_not_empty() -> None:
    builder = _load_builder()
    parts = sorted(builder.PARTS_DIR.glob("*.js"))
    assert len(parts) >= 2
    assert all(part.read_text(encoding="utf-8").strip() for part in parts)


@pytest.mark.skipif(shutil.which("node") is None, reason="node не установлен")
def test_built_cabinet_js_is_valid_javascript() -> None:
    builder = _load_builder()
    result = subprocess.run(
        ["node", "--check", str(builder.TARGET)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
