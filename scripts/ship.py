#!/usr/bin/env python3
"""Release the current master commit with one command (F304).

    scripts/ship.py            # check everything and do a dry run, change nothing
    scripts/ship.py --deploy   # the same, then deploy to production and publish

What it does, in order:

1. takes the current master commit and requires its full check, which
   `master-full` already ran under the key ``rc-sha-<commit>`` (it waits for a
   running one and starts a missing one, but never accepts a failed one);
2. works out the version and the release notes from the change fragments that
   appeared since the previous release - there is no release-preparation commit,
   so the deployed commit is exactly the one that was checked;
3. runs the existing guarded deploy (`cd-remote.sh`: dry run, then execute);
4. only after `deploy_result=pass` pushes the tag and publishes the release.

This is the server release.  A macOS app update is a separate, rarer step and
still goes through `scripts/release.sh` until it is moved here.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release_sha_proof as proof  # noqa: E402

CALVER = re.compile(r"v(\d{4})\.(\d{2})\.(\d{2})\.([1-9]\d*)")
FRAGMENT = re.compile(r"changes/unreleased/F\d+\.yaml")
POLL_SECONDS = 30
APPEAR_SECONDS = 240
STEPS: list[dict] = []


class ShipError(Exception):
    """The release stops here; the message tells the operator what to do."""


def out(args: list[str], **kwargs) -> str:
    return subprocess.check_output(args, text=True, cwd=ROOT, **kwargs).strip()


class step:
    """Time one named step and print it in the same style as the deploy log."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __enter__(self) -> None:
        self.started = time.time()
        print(f"\n==> {self.name}", flush=True)

    def __exit__(self, kind, *_rest) -> None:
        seconds = int(time.time() - self.started)
        STEPS.append(dict(name=self.name, duration_seconds=seconds, status="failed" if kind else "done"))
        print(f"ship_step={self.name} duration_seconds={seconds} status={'failed' if kind else 'done'}", flush=True)


def preflight() -> str:
    """Return the master commit to release; refuse anything that is not exactly master."""
    if out(["git", "status", "--porcelain", "--untracked-files=all"]):
        raise ShipError("рабочий каталог не чист: закоммитьте или уберите изменения")
    if out(["git", "branch", "--show-current"]) != "master":
        raise ShipError("выпуск идёт только из ветки master")
    subprocess.run(["git", "fetch", "--quiet", "--tags", "origin", "master"], check=True, cwd=ROOT)
    sha = out(["git", "rev-parse", "HEAD"])
    tip = out(["git", "rev-parse", "origin/master"])
    if sha != tip:
        raise ShipError(f"локальный master ({sha[:12]}) отличается от origin/master ({tip[:12]}): выполните git pull --ff-only")
    return sha


def ensure_proof(repository: str, sha: str, wait: bool) -> tuple[Path, dict]:
    """Return the evidence file of the passing full check of `sha`, waiting if asked."""
    dispatched = False
    appeared_deadline = time.time() + APPEAR_SECONDS
    last = ""
    while True:
        current = proof.state(repository, sha)
        if current["state"] == "passed":
            raw, current = proof.fetch(repository, sha)
            path = ROOT / ".dev" / "ci-evidence" / f"authoritative-{proof.key(sha)}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            print(f"full_check=passed run={current['run_id']} url={current['url']}")
            return path, current
        if current["state"] == "failed":
            raise ShipError(
                f"полный CI этого коммита упал: {current['url']}\n"
                "Это дефект master. Исправьте его обычным PR - новый коммит получит свой полный CI.\n"
                f"Если сбой случайный, перезапустите только упавшие задания: gh run rerun {current['run_id']} --failed"
            )
        if current["state"] == "absent":
            if not dispatched:
                # master-full normally starts it on push; cover a commit it skipped.
                subprocess.run(["gh", "workflow", "run", "release-full.yml", "--repo", repository, "--ref", "master",
                                "-f", f"candidate_id={proof.key(sha)}", "-f", f"requested_sha={sha}"],
                               check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
                dispatched = True
                print("full_check=started (для этого коммита запуска ещё не было)")
            elif time.time() > appeared_deadline:
                raise ShipError("полный CI был запущен, но не появился на GitHub за 4 минуты; проверьте вкладку Actions")
        if not wait:
            raise ShipError(f"полный CI ещё идёт: {current.get('url', 'запуск стартует')}\n"
                            "Повторите команду позже или уберите --no-wait, чтобы дождаться.")
        if current["state"] != last:
            print(f"full_check={current['state']} {current.get('url', '')}".rstrip(), flush=True)
            last = current["state"]
        time.sleep(POLL_SECONDS)


def published_tags(repository: str) -> list[dict]:
    rows = json.loads(out(["gh", "release", "list", "--repo", repository, "--limit", "100",
                           "--json", "tagName,isDraft,isPrerelease,publishedAt"]))
    return [row for row in rows if row.get("tagName")]


def previous_tag(repository: str) -> str:
    rows = [row for row in published_tags(repository)
            if not row["isDraft"] and not row["isPrerelease"] and row.get("publishedAt")]
    if not rows:
        raise ShipError("не найден предыдущий опубликованный выпуск")
    return max(rows, key=lambda row: row["publishedAt"])["tagName"]


def next_version(repository: str, today: dt.date | None = None) -> str:
    """Next free CalVer for today (UTC): tags and releases, drafts included, are all taken."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    prefix = f"v{today:%Y.%m.%d}."
    taken = {row["tagName"] for row in published_tags(repository)}
    taken |= {line.split("refs/tags/")[1].removesuffix("^{}")
              for line in out(["git", "ls-remote", "--tags", "origin"]).splitlines() if "refs/tags/" in line}
    numbers = [int(match.group(4)) for tag in taken if tag.startswith(prefix) and (match := CALVER.fullmatch(tag))]
    return f"{prefix}{max(numbers, default=0) + 1}"


def fragments(previous: str, sha: str) -> list[dict]:
    """Change fragments added or changed since the previous release, read at `sha`."""
    names = out(["git", "diff", "--name-only", "--diff-filter=AM", f"{previous}..{sha}", "--", "changes/unreleased/"])
    result = []
    for name in sorted(filter(FRAGMENT.fullmatch, names.splitlines())):
        value = yaml.safe_load(out(["git", "show", f"{sha}:{name}"]))
        if not isinstance(value, dict) or "feature_id" not in value:
            raise ShipError(f"фрагмент {name} не читается: исправьте его обычным PR")
        result.append(value)
    return result


def render_notes(version: str, sha: str, previous: str, items: list[dict], run_url: str, repository: str) -> str:
    lines = ["## Что изменилось", ""]
    if items:
        for item in items:
            feature = f"F{int(item['feature_id']):03d}"
            text = str(item.get("release_notes") or item.get("summary") or "").strip()
            lines.append(f"- **{feature}** ({item.get('category', 'Changed')}): {text}")
    else:
        lines.append("- Служебный выпуск: изменения без отдельного описания для пользователей.")
    lines += ["", "## Проверка", "",
              f"- Полный CI (`release-full`) на точном коммите `{sha}` прошёл: {run_url}",
              "- Выкладка подтверждена отчётом `deploy_result=pass`.",
              "", "## Совместимость", ""]
    compatibility = [f"- **F{int(item['feature_id']):03d}**: {str(item['compatibility']).strip()}"
                     for item in items if item.get("compatibility")]
    lines += compatibility or ["- Действий при обновлении не требуется."]
    limits = [f"- **F{int(item['feature_id']):03d}**: {str(limit).strip()}"
              for item in items for limit in (item.get("known_limitations") or [])]
    lines += ["", "## Известные ограничения", ""] + (limits or ["- Нет."])
    issues = sorted({int(item["issue"]) for item in items if str(item.get("issue", "")).isdigit()})
    lines += ["", "## Ссылки", "",
              f"- Изменения: https://github.com/{repository}/compare/{previous}...{version}"]
    lines += [f"- Задача: https://github.com/{repository}/issues/{number}" for number in issues]
    lines += ["", "Обновление приложения macOS в этот выпуск не входит: это выпуск сервера."]
    return "\n".join(lines) + "\n"


def write_decision(sha: str, version: str, evidence: Path) -> Path:
    """The go record the deploy gate reads; it binds commit, key and evidence bytes."""
    record = dict(schema_version=1, status="go", candidate_id=proof.key(sha), source_sha=sha, version=version,
                  full_evidence_digest="sha256:" + hashlib.sha256(evidence.read_bytes()).hexdigest(),
                  decided_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    path = ROOT / ".dev" / "release" / "decisions" / f"{proof.key(sha)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def deploy(mode: str, decision: Path, evidence: Path, expected: str) -> str:
    """Run the guarded deploy script in one mode and require its exact result line."""
    log = ROOT / ".dev" / "release" / f"ship-{mode}.log"
    command = ["infra/scripts/cd-remote.sh", f"--{mode}", "--branch", "master",
               "--sha-proof", str(decision), "--evidence", str(evidence)]
    with log.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(command, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        tail: list[str] = []
        for line in process.stdout:
            handle.write(line)
            tail = (tail + [line.rstrip("\n")])[-8:]
        code = process.wait()
    text = log.read_text(encoding="utf-8")
    print("\n".join(tail))
    if code != 0 or f"deploy_result={expected}" not in text.splitlines():
        raise ShipError(f"выкладка ({mode}) не дала deploy_result={expected}; журнал: {log.relative_to(ROOT)}")
    return text


def publish(repository: str, version: str, sha: str, notes: Path) -> None:
    """Tag the deployed commit and publish the release; safe to repeat after a failure."""
    remote = out(["git", "ls-remote", "--tags", "origin", f"refs/tags/{version}"])
    if not remote:
        subprocess.run(["git", "tag", "-a", version, sha, "-m", f"GRAF {version}"], check=True, cwd=ROOT)
        subprocess.run(["git", "push", "origin", f"refs/tags/{version}"], check=True, cwd=ROOT)
    elif out(["git", "rev-parse", f"{version}^{{commit}}"]) != sha:
        raise ShipError(f"тег {version} уже указывает на другой коммит")
    exists = subprocess.run(["gh", "release", "view", version, "--repo", repository],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not exists:
        subprocess.run(["gh", "release", "create", version, "--repo", repository, "--verify-tag",
                        "--title", version, "--notes-file", str(notes)], check=True, cwd=ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--deploy", action="store_true", help="после проверок выложить в production и опубликовать")
    parser.add_argument("--version", help="номер выпуска vГГГГ.ММ.ДД.N; по умолчанию следующий свободный за сегодня")
    parser.add_argument("--no-wait", action="store_true", help="не ждать идущий полный CI, а сразу сообщить об этом")
    args = parser.parse_args()
    started = time.time()
    version = "unknown"
    try:
        with step("preflight"):
            sha = preflight()
            repository = proof.repository_from_origin()
            print(f"source_sha={sha}")
        with step("full-check"):
            evidence, current = ensure_proof(repository, sha, wait=not args.no_wait)
        with step("version-and-notes"):
            version = args.version or next_version(repository)
            if not CALVER.fullmatch(version):
                raise ShipError("номер выпуска должен иметь вид vГГГГ.ММ.ДД.N")
            previous = previous_tag(repository)
            record = ROOT / ".dev" / "release" / f"ship-{sha}.json"
            if record.is_file():
                # This commit was already deployed by an earlier run: keep its version and only publish.
                version = json.loads(record.read_text(encoding="utf-8"))["version"]
            if out(["git", "rev-parse", f"{previous}^{{commit}}"]) == sha:
                raise ShipError(f"коммит {sha[:12]} уже выпущен как {previous}: новых изменений нет")
            items = fragments(previous, sha)
            notes = ROOT / ".dev" / "release" / f"ship-notes-{version}.md"
            notes.parent.mkdir(parents=True, exist_ok=True)
            notes.write_text(render_notes(version, sha, previous, items, current["url"], repository), encoding="utf-8")
            decision = write_decision(sha, version, evidence)
            print(f"version={version} previous={previous} fragments={len(items)} notes={notes.relative_to(ROOT)}")
        with step("deploy:dry-run"):
            deploy("dry-run", decision, evidence, "dry_run")
        if not args.deploy:
            print(f"\nship_result=ready version={version} source_sha={sha}\n"
                  "Проверки и пробный прогон чисты. Выкладка в production: scripts/ship.py --deploy")
            return 0
        if not record.is_file():
            with step("deploy:execute"):
                deploy("execute", decision, evidence, "pass")
                record.write_text(json.dumps(dict(version=version, source_sha=sha, deploy_result="pass"),
                                             sort_keys=True) + "\n", encoding="utf-8")
        with step("publish"):
            publish(repository, version, sha, notes)
    except (ShipError, proof.ProofError) as error:
        print(f"\nship_result=stopped version={version}\nship: {error}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"\nship_result=failed version={version}\nship: команда завершилась с ошибкой: {' '.join(map(str, error.cmd))[:200]}",
              file=sys.stderr)
        return 1
    finally:
        timing = ROOT / ".dev" / "release" / f"ship-timing-{version}.json"
        timing.parent.mkdir(parents=True, exist_ok=True)
        timing.write_text(json.dumps(dict(version=version, total_seconds=int(time.time() - started), steps=STEPS),
                                     indent=2) + "\n", encoding="utf-8")
    print(f"\nship_result=pass version={version} source_sha={sha} total_duration_seconds={int(time.time() - started)}")
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    raise SystemExit(main())
