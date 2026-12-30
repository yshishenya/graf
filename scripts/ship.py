#!/usr/bin/env python3
"""Release the current master commit with one command (F304).

    scripts/ship.py                       # check everything and do a dry run; production is not touched
    scripts/ship.py --deploy              # deploy server to production and publish tag + GitHub Release
    scripts/ship.py --deploy --with-macos # the same, plus notarized macOS app, graf.pkg and Sparkle feed
    scripts/ship.py --deploy --with-minio-backup # include full MinIO copy in the deploy backup

What it does, in order:

1. takes the current master commit and requires its full check, which
   `master-full` already ran under the key ``rc-sha-<commit>`` (it waits for a
   running one and starts a missing one, but never accepts a failed one);
2. works out the version and the release notes from the change fragments that
   appeared since the previous release - there is no release-preparation commit,
   so the deployed commit is exactly the one that was checked;
3. runs the existing guarded deploy (`cd-remote.sh`: dry run, then execute);
4. only after `deploy_result=pass` pushes the tag and publishes the release;
   with `--with-macos` it also prepares/reuses the Developer ID notarized app
   and `.pkg`, signs Sparkle into the draft release, attaches `GRAF-<V>.pkg`,
   publishes the GitHub Release, atomically publishes `GRAF-<V>.zip` +
   `graf.pkg` + `graf-appcast.xml`, and verifies the live feed.

A full check that failed only because GitHub lost a job (no runner, runner shut
down or disconnected) is retried automatically, failed jobs only, at most twice.
A test failure is never retried.

CHANGELOG.md and the fragment archive are caught up afterwards by
`scripts/ship_changelog.py`; that never delays a release.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse
from xml.etree import ElementTree

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release_sha_proof as proof  # noqa: E402

CALVER = re.compile(r"v(\d{4})\.(\d{2})\.(\d{2})\.([1-9]\d*)")
FRAGMENT = re.compile(r"changes/unreleased/F\d+\.yaml")
# Lines of the deploy script worth showing while it runs: its phase and result markers.
PROGRESS = re.compile(r"(?:deploy|remote|release)_[a-z_]+=\S")
APP_UPDATE_SCRIPT = "apps/macos/Installer/Scripts/release-app-update.sh"
PUBLISH_APPCAST_SCRIPT = "infra/scripts/publish-appcast-remote.sh"
POLL_SECONDS = 30
APPEAR_SECONDS = 240
# master-full needs about a minute after a merge before its run is visible.
SETTLE_SECONDS = 180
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


def dispatch_allowed(repository: str, sha: str, now: float | None = None) -> bool:
    """True only when master-full clearly did not start the full check of `sha`.

    Right after a merge the check exists but is not visible yet; starting a
    second one would only produce a refused run and a false failure report.
    """
    now = now or time.time()
    value = json.loads(proof.gh(["api", f"repos/{repository}/actions/workflows/master-full.yml/runs?head_sha={sha}&per_page=5"]))
    runs = value.get("workflow_runs", []) if isinstance(value, dict) else []

    def age(stamp: str) -> float:
        return now - dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()

    if not runs:
        committed = int(out(["git", "show", "-s", "--format=%ct", sha]))
        return now - committed > SETTLE_SECONDS
    newest = runs[0]
    return newest.get("status") == "completed" and age(newest.get("updated_at", "")) > SETTLE_SECONDS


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
            retry = proof.retry_infrastructure(repository, sha)
            if retry.get("report"):
                print(retry["report"], flush=True)
            if retry["retried"]:
                # Only jobs that GitHub itself lost are started again; no test result is replaced.
                print("full_check=retry (сбой исполнителя GitHub, перезапущены только упавшие задания)", flush=True)
                last = ""
                time.sleep(POLL_SECONDS)
                continue
            raise ShipError(
                f"полный CI этого коммита упал: {current['url']}\n"
                "Это дефект master. Исправьте его обычным PR - новый коммит получит свой полный CI.\n"
                f"Если сбой случайный, перезапустите только упавшие задания: gh run rerun {current['run_id']} --failed"
            )
        if current["state"] == "absent":
            if not dispatched and not dispatch_allowed(repository, sha):
                current = dict(current, state="starting")
            elif not dispatched:
                # master-full normally starts it on push; cover a commit it skipped.
                subprocess.run(["gh", "workflow", "run", "release-full.yml", "--repo", repository, "--ref", "master",
                                "-f", f"candidate_id={proof.key(sha)}", "-f", f"requested_sha={sha}"],
                               check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
                dispatched = True
                print("full_check=started (для этого коммита запуска ещё не было)")
            elif time.time() > appeared_deadline:
                raise ShipError("полный CI был запущен, но не появился на GitHub за 4 минуты; проверьте вкладку Actions")
        if not wait:
            raise ShipError(f"полный CI ещё не закончен: {current.get('url', 'запуск стартует')}\n"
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
            if not row["isDraft"] and not row["isPrerelease"] and row.get("publishedAt")
            and CALVER.fullmatch(row["tagName"])]
    if not rows:
        raise ShipError("не найден предыдущий опубликованный выпуск")
    return max(rows, key=lambda row: row["publishedAt"])["tagName"]


def remote_tag_commit(version: str) -> str | None:
    """The commit a tag on origin points to, or None when origin has no such tag."""
    lines = out(["git", "ls-remote", "--tags", "origin", f"refs/tags/{version}", f"refs/tags/{version}^{{}}"]).splitlines()
    peeled = [line.split()[0] for line in lines if line.endswith("^{}")]
    plain = [line.split()[0] for line in lines if not line.endswith("^{}")]
    return (peeled or plain or [None])[0]


def next_version(repository: str, today: dt.date | None = None) -> str:
    """Next free CalVer: today's date in UTC, never below an existing one.

    UTC keeps the number the same on any release host.  Tags and releases,
    drafts included, all count as taken.
    """
    today = today or dt.datetime.now(dt.timezone.utc).date()
    taken = {row["tagName"] for row in published_tags(repository)}
    taken |= {line.split("refs/tags/")[1].removesuffix("^{}")
              for line in out(["git", "ls-remote", "--tags", "origin"]).splitlines() if "refs/tags/" in line}
    parsed = [tuple(map(int, match.groups())) for tag in taken if (match := CALVER.fullmatch(tag))]
    day = max([(today.year, today.month, today.day)] + [item[:3] for item in parsed])
    number = max([item[3] for item in parsed if item[:3] == day], default=0) + 1
    return f"v{day[0]:04d}.{day[1]:02d}.{day[2]:02d}.{number}"


def local_tag_commit(version: str) -> str | None:
    """The commit a tag in this checkout points to, or None when there is no such tag."""
    found = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{version}^{{commit}}"],
                           cwd=ROOT, text=True, capture_output=True)
    return found.stdout.strip() or None


def release_state(repository: str, version: str) -> str:
    """What GitHub has for `version`: "absent", "draft", "prerelease" or "published".

    Only GitHub's own "not found" answer means "absent".  A lookup that failed
    for any other reason says nothing, so it stops the release.
    """
    view = subprocess.run(["gh", "release", "view", version, "--repo", repository, "--json", "isDraft,isPrerelease"],
                          cwd=ROOT, text=True, capture_output=True)
    if view.returncode != 0:
        if "release not found" in (view.stderr or "").lower():
            return "absent"
        reason = ((view.stderr or "").strip().splitlines() or ["причина неизвестна"])[-1][:200]
        raise ShipError(f"не удалось проверить выпуск {version} на GitHub: {reason}")
    try:
        value = json.loads(view.stdout)
        draft, prerelease = value.get("isDraft"), value.get("isPrerelease")
    except (ValueError, AttributeError):
        draft = prerelease = None
    if not isinstance(draft, bool) or not isinstance(prerelease, bool):
        raise ShipError(f"не удалось прочитать состояние выпуска {version} на GitHub")
    return "draft" if draft else "prerelease" if prerelease else "published"


def require_version_free(repository: str, version: str, sha: str) -> None:
    """Refuse, before production is touched, a version that publishing could not finish.

    Everything `publish` would stumble over is checked here first, so a deploy
    never ends with a release that cannot be published.
    """
    local = local_tag_commit(version)
    if local not in (None, sha):
        raise ShipError(f"локальный тег {version} указывает на другой коммит ({local[:12]}); "
                        f"удалите его (git tag -d {version}) или выберите другой номер")
    commit = remote_tag_commit(version)
    if commit not in (None, sha):
        raise ShipError(f"тег {version} уже указывает на другой коммит ({commit[:12]}); выберите другой номер")
    state = release_state(repository, version)
    if state == "draft":
        raise ShipError(f"выпуск {version} уже существует на GitHub как черновик; "
                        "опубликуйте или удалите его либо выберите другой номер")
    if state == "prerelease":
        raise ShipError(f"выпуск {version} уже существует на GitHub как предварительный; "
                        "сделайте его обычным или удалите либо выберите другой номер")
    if state == "published" and commit is None:
        raise ShipError(f"выпуск {version} уже существует на GitHub без тега на этом коммите; выберите другой номер")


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


def merged_changes(previous: str, sha: str) -> list[str]:
    """Titles of every commit since the previous release, so changes without fragments are listed."""
    result = subprocess.run(
        ["git", "log", "--no-merges", "--pretty=%s", f"{previous}..{sha}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def render_notes(
    version: str,
    sha: str,
    previous: str,
    items: list[dict],
    run_url: str,
    repository: str,
    with_macos: bool = False,
    commits: tuple[str, ...] | list[str] = (),
) -> str:
    lines = ["## Что изменилось", ""]
    if items:
        for item in items:
            feature = f"F{int(item['feature_id']):03d}"
            text = str(item.get("release_notes") or item.get("summary") or "").strip()
            lines.append(f"- **{feature}** ({item.get('category', 'Changed')}): {text}")
        if commits:
            lines += ["", "## Все изменения выпуска", "", *(f"- {subject}" for subject in commits)]
    elif commits:
        lines += [f"- {subject}" for subject in commits]
    else:
        lines.append("- Служебный выпуск: изменения без отдельного описания для пользователей.")
    lines += ["", "## Проверка", "",
              f"- Полный CI (`release-full`) на точном коммите `{sha}` прошёл: {run_url}",
              "- Выкладка подтверждена отчётом `deploy_result=pass`."]
    if with_macos:
        lines.append(
            "- Сборка macOS подписана Developer ID, нотаризована Apple, проверена Gatekeeper и Sparkle; "
            "`graf.pkg` и `graf-appcast.xml` опубликованы атомарно."
        )
    lines += ["", "## Совместимость", ""]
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
    if with_macos:
        lines += ["", "В этот выпуск входит обновление приложения macOS (установщик `graf.pkg` и Sparkle)."]
    else:
        lines += ["", "Обновление приложения macOS в этот выпуск не входит: это выпуск сервера."]
    return "\n".join(lines) + "\n"


def write_decision(sha: str, version: str, evidence: Path) -> Path:
    """The go record the deploy gate reads; it binds commit, key and evidence bytes.

    It is written once: the server keeps its digest for the deploy attempt, so a
    later run for the same commit must present the same bytes.
    """
    digest = "sha256:" + hashlib.sha256(evidence.read_bytes()).hexdigest()
    path = ROOT / ".dev" / "release" / "decisions" / f"{proof.key(sha)}.json"
    if path.is_file():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if (existing.get("status"), existing.get("candidate_id"), existing.get("source_sha"),
                existing.get("full_evidence_digest")) == ("go", proof.key(sha), sha, digest):
            return path
        raise ShipError(f"запись решения {path.relative_to(ROOT)} относится к другому доказательству; уберите её и повторите")
    record = dict(schema_version=1, status="go", candidate_id=proof.key(sha), source_sha=sha, version=version,
                  full_evidence_digest=digest,
                  decided_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def deploy(
    mode: str,
    decision: Path,
    evidence: Path,
    expected: str,
    with_minio_backup: bool = False,
) -> str:
    """Run the guarded deploy script in one mode and require its exact result line."""
    log = ROOT / ".dev" / "release" / f"ship-{mode}.log"
    command = ["infra/scripts/cd-remote.sh", f"--{mode}", "--branch", "master",
               "--sha-proof", str(decision), "--evidence", str(evidence)]
    if with_minio_backup:
        command.append("--with-minio-backup")
    with log.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(command, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        tail: list[str] = []
        for line in process.stdout:
            handle.write(line)
            handle.flush()  # the log must be readable while a five-minute deploy is still running
            if PROGRESS.match(line):
                print(line.rstrip("\n"), flush=True)
            tail = (tail + [line.rstrip("\n")])[-8:]
        code = process.wait()
    text = log.read_text(encoding="utf-8")
    print("\n".join(tail))
    if code != 0 or f"deploy_result={expected}" not in text.splitlines():
        raise ShipError(f"выкладка ({mode}) не дала deploy_result={expected}; журнал: {log.relative_to(ROOT)}")
    return text


def ensure_tag(version: str, sha: str) -> None:
    """Create and push the release tag on `sha`; safe to repeat."""
    local = local_tag_commit(version)
    if local and local != sha:
        raise ShipError(f"локальный тег {version} указывает на другой коммит")
    if not local:
        subprocess.run(["git", "tag", "-a", version, sha, "-m", f"GRAF {version}"], check=True, cwd=ROOT)
    remote = remote_tag_commit(version)
    if remote is None:
        subprocess.run(["git", "push", "origin", f"refs/tags/{version}"], check=True, cwd=ROOT)
    elif remote != sha:
        raise ShipError(f"тег {version} на GitHub указывает на другой коммит")


def publish(repository: str, version: str, sha: str, notes: Path) -> None:
    """Tag the deployed commit and publish the release; every part is safe to repeat."""
    ensure_tag(version, sha)
    state = release_state(repository, version)
    if state == "draft":
        # A draft is not a published release; never report it as one.
        raise ShipError(f"выпуск {version} на GitHub остался черновиком: опубликуйте его "
                        f"(gh release edit {version} --draft=false) и повторите команду")
    if state == "prerelease":
        # Neither is a prerelease: the release must be the stable one.
        raise ShipError(f"выпуск {version} на GitHub помечен как предварительный: снимите пометку "
                        f"(gh release edit {version} --prerelease=false) и повторите команду")
    if state == "absent":
        subprocess.run(["gh", "release", "create", version, "--repo", repository, "--verify-tag",
                        "--title", version, "--notes-file", str(notes)], check=True, cwd=ROOT)


def macos_notary_dir(bare_version: str, sha: str) -> Path:
    """Locate the notarization output directory for `bare_version` and `sha`."""
    base = ROOT / "apps" / "macos" / ".build" / "notary" / f"{bare_version}-{sha}-app"
    if base.is_dir():
        return base
    legacy = ROOT / "apps" / "macos" / ".build" / "notary" / f"{bare_version}-{sha}"
    return legacy if legacy.is_dir() else base


def macos_prepare(bare_version: str, sha: str) -> tuple[Path, Path]:
    """Prepare (or reuse) notarized macOS candidate ZIP and stapled PKG."""
    handoff = ROOT / "apps" / "macos" / ".build" / "release-state" / f"{bare_version}.handoff"
    notary_dir = macos_notary_dir(bare_version, sha)
    candidate_zip = notary_dir / "final" / f"GRAF-{bare_version}-candidate.zip"
    final_pkg = notary_dir / "final" / f"GRAF-{bare_version}.pkg"
    reusable = (
        handoff.is_file()
        and not handoff.is_symlink()
        and f"source={sha}" in handoff.read_text(encoding="utf-8").splitlines()
        and candidate_zip.is_file()
        and not candidate_zip.is_symlink()
        and final_pkg.is_file()
        and not final_pkg.is_symlink()
    )
    if reusable:
        print(f"ship_macos_prepare=reused version={bare_version} source={sha}", flush=True)
    else:
        subprocess.run(
            ["sh", APP_UPDATE_SCRIPT, "--version", bare_version, "--phase", "prepare"],
            check=True,
            cwd=ROOT,
        )
        notary_dir = macos_notary_dir(bare_version, sha)
        candidate_zip = notary_dir / "final" / f"GRAF-{bare_version}-candidate.zip"
        final_pkg = notary_dir / "final" / f"GRAF-{bare_version}.pkg"
    for label, artifact in (("candidate ZIP", candidate_zip), ("installer PKG", final_pkg)):
        if not artifact.is_file() or artifact.is_symlink():
            raise ShipError(f"подготовка macOS не создала {label}: {artifact}")
    return candidate_zip, final_pkg


def upload_release_asset(repository: str, version: str, source_path: Path, asset_name: str) -> None:
    """Attach `source_path` under the exact asset name `asset_name`, failing closed on byte conflict."""
    if not source_path.is_file() or source_path.is_symlink():
        raise ShipError(f"не найден файл релиза: {source_path}")
    local_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    view = subprocess.run(
        ["gh", "release", "view", version, "--repo", repository, "--json", "assets"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    assets = json.loads(view.stdout).get("assets", []) if view.stdout.strip() else []
    existing = next((item for item in assets if item.get("name") == asset_name), None)
    if existing is not None:
        digest = str(existing.get("digest") or "")
        if digest.startswith("sha256:"):
            remote_sha = digest.removeprefix("sha256:").lower()
        else:
            api_url = existing.get("apiUrl") or existing.get("url")
            if not api_url:
                raise ShipError(f"не удалось проверить существующий файл {asset_name} в выпуске {version}")
            remote_bytes = subprocess.check_output(
                ["gh", "api", "--header", "Accept: application/octet-stream", str(api_url)],
                cwd=ROOT,
            )
            remote_sha = hashlib.sha256(remote_bytes).hexdigest()
        if remote_sha != local_sha:
            raise ShipError(
                f"файл {asset_name} в выпуске {version} отличается от подготовленных байтов"
            )
        print(f"release_asset=already_present asset={asset_name} sha256={local_sha}", flush=True)
        return
    with tempfile.TemporaryDirectory(prefix="graf-ship-asset-") as staging_dir:
        staged = Path(staging_dir) / asset_name
        shutil.copy2(source_path, staged)
        subprocess.run(
            ["gh", "release", "upload", version, "--repo", repository, str(staged)],
            check=True,
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
        )
    print(f"release_asset=uploaded asset={asset_name} sha256={local_sha}", flush=True)


def appcast_delta_paths(appcast_file: Path, bare_version: str, updates_dir: Path) -> list[Path]:
    """Return regular Sparkle delta files referenced by `bare_version` in `appcast_file`."""
    raw = appcast_file.read_bytes()
    upper = raw.upper()
    if b"\x00" in raw or b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ShipError(f"файл {appcast_file} содержит запрещённую конструкцию XML")
    root = ElementTree.fromstring(raw)

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    items = [
        node for node in root.iter()
        if local(node.tag) == "item"
        and next(((c.text or "").strip() for c in node if local(c.tag) == "version"), "") == bare_version
    ]
    if len(items) != 1:
        raise ShipError(f"в {appcast_file} должна быть ровно одна запись для версии {bare_version}")
    deltas_nodes = [c for c in items[0] if local(c.tag) == "deltas"]
    if len(deltas_nodes) > 1:
        raise ShipError(f"в {appcast_file} несколько блоков sparkle:deltas для версии {bare_version}")
    if not deltas_nodes:
        return []
    name_re = re.compile(rf"GRAF-?{re.escape(bare_version)}-[0-9]{{4}}\.[0-9]{{2}}\.[0-9]{{2}}\.[1-9][0-9]*\.delta")
    paths: list[Path] = []
    seen: set[str] = set()
    for enc in [c for c in deltas_nodes[0] if local(c.tag) == "enclosure"]:
        name = urlparse(enc.attrib.get("url", "")).path.rsplit("/", 1)[-1]
        if not name_re.fullmatch(name) or name in seen:
            raise ShipError(f"некорректное имя delta-файла в {appcast_file}: {name}")
        seen.add(name)
        candidate = updates_dir / name
        if not candidate.is_file() or candidate.is_symlink():
            raise ShipError(f"подпись Sparkle не создала delta-файл: {candidate}")
        paths.append(candidate)
    return sorted(paths)


def publish_macos(repository: str, version: str, sha: str, notes: Path) -> None:
    """Build/reuse notarized macOS app, sign Sparkle, publish GitHub Release, graf.pkg and appcast."""
    bare_version = version.removeprefix("v")
    with step("macos:prepare"):
        candidate_zip, final_pkg = macos_prepare(bare_version, sha)
    ensure_tag(version, sha)
    state = release_state(repository, version)
    if state == "prerelease":
        raise ShipError(f"выпуск {version} на GitHub помечен как предварительный: снимите пометку "
                        f"(gh release edit {version} --prerelease=false) и повторите команду")
    if state == "absent":
        subprocess.run(
            ["gh", "release", "create", version, "--repo", repository, "--draft", "--verify-tag",
             "--title", version, "--notes-file", str(notes)],
            check=True,
            cwd=ROOT,
        )
        state = "draft"
    if state == "draft":
        with step("macos:sparkle-sign"):
            upload_release_asset(repository, version, candidate_zip, f"GRAF-{bare_version}-candidate.zip")
            upload_release_asset(repository, version, notes, f"release-notes-v{bare_version}.md")
            subprocess.run(
                ["sh", APP_UPDATE_SCRIPT, "--version", bare_version, "--phase", "publish"],
                check=True,
                cwd=ROOT,
            )
            upload_release_asset(repository, version, final_pkg, f"GRAF-{bare_version}.pkg")
        subprocess.run(
            ["gh", "release", "edit", version, "--repo", repository, "--draft=false"],
            check=True,
            cwd=ROOT,
        )
    else:
        upload_release_asset(repository, version, final_pkg, f"GRAF-{bare_version}.pkg")

    updates_dir = ROOT / "apps" / "macos" / ".build" / "updates"
    app_archive = updates_dir / f"GRAF-{bare_version}.zip"
    appcast_file = updates_dir / "graf-appcast.xml"
    for label, artifact in (("signed Sparkle archive", app_archive), ("signed appcast", appcast_file)):
        if not artifact.is_file() or artifact.is_symlink():
            raise ShipError(f"подпись Sparkle не создала {label}: {artifact}")

    delta_paths = appcast_delta_paths(appcast_file, bare_version, updates_dir)
    publish_cmd = [
        "bash",
        PUBLISH_APPCAST_SCRIPT,
        "--version", bare_version,
        "--archive", str(app_archive),
        "--appcast", str(appcast_file),
        "--pkg", str(final_pkg),
        "--source-sha", sha,
    ]
    for delta_path in delta_paths:
        publish_cmd.extend(["--delta", str(delta_path)])

    with step("macos:publish-public"):
        subprocess.run(publish_cmd, check=True, cwd=ROOT)
        subprocess.run(
            [
                "sh",
                APP_UPDATE_SCRIPT,
                "--version", bare_version,
                "--verify-feed-only", bare_version,
            ],
            check=True,
            cwd=ROOT,
        )


def record_path(sha: str) -> Path:
    return ROOT / ".dev" / "release" / f"ship-{sha}.json"


def write_record(sha: str, version: str, published: bool, with_macos: bool = False) -> None:
    path = record_path(sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(version=version, source_sha=sha, deploy_result="pass", published=published)
    if with_macos:
        payload["with_macos"] = True
    path.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")


def unpublished() -> list[dict]:
    """Deploy records that do not say their release is published."""
    records = []
    for path in sorted((ROOT / ".dev" / "release").glob("ship-*.json")):
        if not re.fullmatch(r"ship-[0-9a-f]{40}\.json", path.name):
            continue
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("deploy_result") == "pass" and not value.get("published"):
            records.append(value)
    return records


def pending_releases(repository: str) -> list[dict]:
    """Commits that are in production but whose release GitHub does not have yet.

    A record alone does not prove a release is missing: records of the first
    `ship.py` had no `published` field, and a run can stop right after
    publishing.  GitHub decides for server-only releases; a macOS release also
    must finish `publish-appcast-remote.sh` and live-feed verification, so it
    stays pending until `ship.py` marks it published.
    """
    pending = []
    for value in unpublished():
        sha, version = value["source_sha"], value["version"]
        if (
            not value.get("with_macos")
            and remote_tag_commit(version) == sha
            and release_state(repository, version) == "published"
        ):
            write_record(sha, version, published=True)
            print(f"release_record=completed version={version} source_sha={sha} (выпуск уже опубликован)")
        else:
            pending.append(value)
    return pending


def release_material(
    repository: str,
    sha: str,
    version: str,
    run_url: str,
    with_macos: bool = False,
) -> tuple[Path, int, str]:
    """Write the notes of `version` for `sha`; return their path, the fragment count and the base tag."""
    previous = previous_tag(repository)
    if out(["git", "rev-parse", f"{previous}^{{commit}}"]) == sha:
        raise ShipError(f"коммит {sha[:12]} уже выпущен как {previous}: новых изменений нет")
    if subprocess.run(["git", "merge-base", "--is-ancestor", previous, sha], cwd=ROOT).returncode != 0:
        raise ShipError(f"предыдущий выпуск {previous} не является предком выпускаемого коммита")
    items = fragments(previous, sha)
    commits = merged_changes(previous, sha)
    notes = ROOT / ".dev" / "release" / f"ship-notes-{version}.md"
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text(
        render_notes(version, sha, previous, items, run_url, repository, with_macos, commits),
        encoding="utf-8",
    )
    return notes, len(items), previous


def finish_unpublished(repository: str, pending: list[dict], with_macos: bool = False) -> None:
    """Publish releases whose deploy already passed; works even when master has moved on."""
    for value in pending:
        sha, version = value["source_sha"], value["version"]
        macos_mode = bool(value.get("with_macos")) or with_macos
        print(f"release_resume version={version} source_sha={sha} (выкладка уже прошла, довожу публикацию)")
        commit = remote_tag_commit(version)
        if commit not in (None, sha):
            version = next_version(repository)
            write_record(sha, version, published=False, with_macos=macos_mode)
            print(f"release_resume_version={version} (прежний номер занят другим коммитом)")
        current = proof.state(repository, sha)
        notes, _count, _previous = release_material(repository, sha, version, current.get("url", ""), macos_mode)
        if macos_mode:
            publish_macos(repository, version, sha, notes)
        else:
            publish(repository, version, sha, notes)
        write_record(sha, version, published=True, with_macos=macos_mode)
        print(f"ship_result=published version={version} source_sha={sha}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--deploy", action="store_true", help="после проверок выложить в production и опубликовать")
    parser.add_argument("--version", help="номер выпуска vГГГГ.ММ.ДД.N; по умолчанию следующий свободный за сегодня")
    parser.add_argument("--no-wait", action="store_true", help="не ждать идущий полный CI, а сразу сообщить об этом")
    parser.add_argument(
        "--with-macos",
        action="store_true",
        help="включить сборку/нотаризацию macOS, Sparkle-подпись и единую публикацию graf.pkg + graf-appcast.xml",
    )
    parser.add_argument(
        "--with-minio-backup",
        action="store_true",
        help="сделать полную копию MinIO при выкладке (для редких миграций хранилища)",
    )
    args = parser.parse_args()
    started = time.time()
    version = "unknown"
    deployed = False
    resume_hint = "scripts/ship.py --deploy" + (" --with-macos" if args.with_macos else "")
    try:
        subprocess.run(["git", "fetch", "--quiet", "--tags", "origin", "master"], check=True, cwd=ROOT)
        repository = proof.repository_from_origin()
        pending = pending_releases(repository)
        if pending and not args.deploy:
            pending_macos = bool(pending[0].get("with_macos")) or args.with_macos
            pending_cmd = "scripts/ship.py --deploy" + (" --with-macos" if pending_macos else "")
            raise ShipError("в production уже выложен коммит " + pending[0]["source_sha"][:12]
                            + f", но выпуск {pending[0]['version']} не опубликован.\n"
                            f"Запустите {pending_cmd}: он только доведёт публикацию.")
        if pending:
            with step("publish:resume"):
                finish_unpublished(repository, pending, args.with_macos)
            if out(["git", "rev-parse", "origin/master"]) in {value["source_sha"] for value in pending}:
                print(f"\nship_result=pass total_duration_seconds={int(time.time() - started)}")
                return 0
            print("\nПрежний выпуск опубликован. На master есть более новый коммит: запустите команду ещё раз.")
            return 0
        with step("preflight"):
            sha = preflight()
            print(f"source_sha={sha}")
        with step("full-check"):
            evidence, current = ensure_proof(repository, sha, wait=not args.no_wait)
        with step("version-and-notes"):
            version = args.version or next_version(repository)
            if not CALVER.fullmatch(version):
                raise ShipError("номер выпуска должен иметь вид vГГГГ.ММ.ДД.N")
            require_version_free(repository, version, sha)
            notes, count, previous = release_material(repository, sha, version, current["url"], args.with_macos)
            decision = write_decision(sha, version, evidence)
            print(f"version={version} previous={previous} fragments={count} notes={notes.relative_to(ROOT)}")
        with step("deploy:dry-run"):
            deploy("dry-run", decision, evidence, "dry_run", args.with_minio_backup)
        if not args.deploy:
            if args.with_macos:
                with step("macos:dry-run"):
                    subprocess.run(
                        ["sh", APP_UPDATE_SCRIPT, "--version", version.removeprefix("v"), "--dry-run"],
                        check=True,
                        cwd=ROOT,
                    )
            next_cmd = resume_hint + (" --with-minio-backup" if args.with_minio_backup else "")
            print(f"\nship_result=ready version={version} source_sha={sha}\n"
                  f"Проверки и пробный прогон чисты. Выкладка в production: {next_cmd}")
            return 0
        with step("deploy:execute"):
            # Last look before production: the number must still be free.
            require_version_free(repository, version, sha)
            deploy("execute", decision, evidence, "pass", args.with_minio_backup)
            write_record(sha, version, published=False, with_macos=args.with_macos)
            deployed = True
        with step("publish"):
            if args.with_macos:
                publish_macos(repository, version, sha, notes)
            else:
                publish(repository, version, sha, notes)
            write_record(sha, version, published=True, with_macos=args.with_macos)
    except (ShipError, proof.ProofError, subprocess.CalledProcessError) as error:
        detail = (f"команда завершилась с ошибкой: {' '.join(map(str, error.cmd))[:200]}"
                  if isinstance(error, subprocess.CalledProcessError) else str(error))
        print(f"\nship_result=stopped version={version}\nship: {detail}", file=sys.stderr)
        if deployed:
            print("ship: production УЖЕ выложен, выпуск не опубликован. "
                  f"Повторите {resume_hint}: он доведёт только публикацию.", file=sys.stderr)
        return 1
    finally:
        timing = ROOT / ".dev" / "release" / f"ship-timing-{version}.json"
        timing.parent.mkdir(parents=True, exist_ok=True)
        timing.write_text(json.dumps(dict(version=version, total_seconds=int(time.time() - started), steps=STEPS),
                                     indent=2) + "\n", encoding="utf-8")
    print(f"\nship_result=pass version={version} source_sha={sha} total_duration_seconds={int(time.time() - started)}")
    if count:
        print("Журнал изменений в репозитории дополняется отдельно и выпуск не задерживает:\n"
              "  scripts/ship_changelog.py --apply  (затем обычный PR; можно разом за несколько выпусков)")
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    raise SystemExit(main())
