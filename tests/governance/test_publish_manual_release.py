from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("publish_manual_release", SCRIPTS / "publish_manual_release.py")
publisher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publisher)
ship = publisher.ship

SHA = "a" * 40


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    calls: list[tuple] = []
    notes = tmp_path / "notes.md"

    def material(repository, sha, version, run_url):
        notes.write_text("## Проверка\n\n- Полный CI (`release-full`) на точном коммите `x` прошёл: \n- Выкладка подтверждена.\n",
                         encoding="utf-8")
        calls.append(("material", sha, version, run_url))
        return notes, 2, "v2026.12.11.2"

    monkeypatch.setattr(
        publisher.subprocess, "run",
        lambda *a, **k: type("R", (), {"returncode": 0, "stdout": "Первое изменение (#1)\nВторое изменение (#2)\n"})(),
    )
    monkeypatch.setattr(publisher.proof, "repository_from_origin", lambda: "owner/repo")
    monkeypatch.setattr(ship, "next_version", lambda repository: "v2026.12.12.1")
    monkeypatch.setattr(ship, "require_version_free", lambda *a: calls.append(("free", *a)))
    monkeypatch.setattr(ship, "release_material", material)
    monkeypatch.setattr(ship, "publish", lambda repository, version, sha, path: calls.append(("publish", version, sha, path)))
    return calls, notes


def test_a_deployed_commit_gets_a_tag_and_a_release_with_a_true_verification_line(fakes, capsys):
    calls, notes = fakes

    assert publisher.main([SHA]) == 0

    assert [c[0] for c in calls] == ["free", "material", "publish"]
    assert calls[-1][1:3] == ("v2026.12.12.1", SHA)
    text = notes.read_text(encoding="utf-8")
    assert "Полный CI" not in text and publisher.MANUAL_LINE in text
    assert "publish_result=pass version=v2026.12.12.1" in capsys.readouterr().out


def test_the_verification_line_says_full_ci_was_green_only_when_both_workflows_succeeded(fakes, monkeypatch):
    _, notes = fakes
    monkeypatch.setattr(publisher, "full_ci_green", lambda repository, sha: True)

    assert publisher.main([SHA]) == 0

    text = notes.read_text(encoding="utf-8")
    assert publisher.GREEN_LINE in text and publisher.MANUAL_LINE not in text


def test_full_ci_is_green_only_for_an_exact_sha_with_success_in_both_workflows(monkeypatch):
    import json

    def runner(rows):
        def run(cmd, **kwargs):
            workflow = cmd[cmd.index("--workflow") + 1]
            return type("R", (), {"returncode": 0, "stdout": json.dumps(rows[workflow])})()
        return run

    ok = [{"headSha": SHA, "conclusion": "success"}]
    red = [{"headSha": SHA, "conclusion": "failure"}]
    other = [{"headSha": "b" * 40, "conclusion": "success"}]
    for rows, expected in (({"release-full": ok, "master-full": ok}, True),
                           ({"release-full": ok, "master-full": red}, False),
                           ({"release-full": other, "master-full": ok}, False)):
        monkeypatch.setattr(publisher.subprocess, "run", runner(rows))
        assert publisher.full_ci_green("owner/repo", SHA) is expected


def test_every_commit_since_the_previous_release_is_listed_even_without_a_fragment(fakes):
    _, notes = fakes

    assert publisher.main([SHA]) == 0

    text = notes.read_text(encoding="utf-8")
    assert "## Все изменения выпуска" in text
    assert "- Первое изменение (#1)" in text and "- Второе изменение (#2)" in text
    assert text.index("## Все изменения выпуска") < text.index("## Проверка")


@pytest.mark.parametrize("argument", ["abc", "g" * 40, "A" * 40])
def test_only_a_full_lowercase_sha_is_accepted(fakes, argument, capsys):
    calls, _ = fakes

    assert publisher.main([argument]) == 1
    assert calls == []
    assert "40 символов" in capsys.readouterr().err


def test_a_commit_that_master_does_not_contain_is_refused(fakes, monkeypatch, capsys):
    calls, _ = fakes
    monkeypatch.setattr(publisher.subprocess, "run", lambda cmd, **k: type("R", (), {"returncode": 1 if "merge-base" in cmd else 0})())

    assert publisher.main([SHA]) == 1
    assert calls == []
    assert "не входит в origin/master" in capsys.readouterr().err


def test_a_version_that_is_not_free_stops_before_anything_is_published(fakes, monkeypatch, capsys):
    calls, _ = fakes

    def busy(*args):
        raise ship.ShipError("версия занята")

    monkeypatch.setattr(ship, "require_version_free", busy)

    assert publisher.main([SHA]) == 1
    assert not [c for c in calls if c[0] == "publish"]
