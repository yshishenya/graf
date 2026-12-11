#!/usr/bin/env python3
"""Bring CHANGELOG.md and the fragment archive up to date after `ship.py` releases (F304).

    scripts/ship_changelog.py           # show what would change
    scripts/ship_changelog.py --apply   # change the working tree; commit it as a normal PR

`ship.py` releases the exact commit that was checked, so it adds no release
commit: the notes go to the GitHub Release and the fragments stay where they
were.  This command catches the repository up afterwards.  It never blocks a
release and can cover several releases at once.  For every released version
that CHANGELOG.md does not list yet it

- adds the section of that version, built from the fragments that changed
  between the previous tag and the tag of the version;
- stores those fragments, exactly as they were released, in
  `changes/releases/<version>/`;
- removes a fragment from `changes/unreleased/` when the same text is already
  archived, so it is not listed again by a later release.
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
import re
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
CALVER = re.compile(r"v(\d{4})\.(\d{2})\.(\d{2})\.([1-9]\d*)")
HEADING = re.compile(r"^## \[(\d{4}\.\d{2}\.\d{2}\.[1-9]\d*)\]", re.MULTILINE)
FRAGMENT = re.compile(r"changes/unreleased/(F\d+\.yaml)")
EMPTY = "- _Пока нет записей._"
TITLES = {"Added": "Добавлено", "Changed": "Изменено", "Fixed": "Исправлено", "Security": "Безопасность",
          "Docs": "Документы", "Ops": "Операции"}
SECTIONS = ("Добавлено", "Изменено", "Исправлено", "Важно", "Безопасность", "Документы", "Операции")


class ChangelogError(Exception):
    """Nothing was changed; the message says what to fix."""


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def blob(revision: str, path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=ROOT)


def number(version: str) -> tuple[int, ...]:
    return tuple(map(int, CALVER.fullmatch(version).groups()))


def released() -> list[str]:
    """Release tags that are part of the current history, oldest first."""
    tags = [tag for tag in git("tag", "--merged", "HEAD").splitlines() if CALVER.fullmatch(tag)]
    return sorted(tags, key=number)


def missing(changelog: str, tags: list[str]) -> list[tuple[str, str]]:
    """(previous tag, tag) for every release newer than the newest one CHANGELOG.md lists."""
    listed = [f"v{item}" for item in HEADING.findall(changelog)]
    if not listed:
        raise ChangelogError("в CHANGELOG.md нет ни одного раздела выпуска")
    newest = max(number(item) for item in listed)
    return [(tags[index - 1], tag) for index, tag in enumerate(tags) if index and number(tag) > newest]


def fragments(previous: str, tag: str) -> list[tuple[str, bytes, dict]]:
    """Fragments added or changed between two releases, exactly as released at `tag`."""
    names = git("diff", "--name-only", "--diff-filter=AM", f"{previous}..{tag}", "--", "changes/unreleased/")
    result = []
    for name in sorted(names.splitlines()):
        match = FRAGMENT.fullmatch(name)
        if not match:
            continue
        raw = blob(tag, name)
        value = yaml.safe_load(raw)
        if (not isinstance(value, dict) or value.get("category") not in TITLES or not value.get("summary")
                or match.group(1) != f"F{value.get('feature_id')}.yaml"):
            raise ChangelogError(f"фрагмент {name} в выпуске {tag} не читается")
        result.append((match.group(1), raw, value))
    return result


def flat(value: object) -> str:
    if isinstance(value, list):
        return "; ".join(filter(None, map(flat, value)))
    return " ".join(str(value if value is not None else "").split())


def entry(item: dict) -> str:
    """One changelog line, in the form the earlier releases use."""
    refs = [f"Фича {item['feature_id']}"]
    if item.get("issue"):
        refs.append(f"issue #{str(item['issue']).lstrip('#')}")
    if item.get("tasks"):
        refs.append("tasks [" + ", ".join(map(str, item["tasks"])) + "]" if isinstance(item["tasks"], list)
                    else f"tasks {item['tasks']}")
    line = f"- {flat(item['summary'])} ({', '.join(refs)})"
    for label, field in (("совместимость", "compatibility"), ("release notes", "release_notes"),
                         ("ограничения", "known_limitations")):
        if flat(item.get(field)):
            line += f"; {label}: {flat(item[field])}"
    return line


def section(tag: str, items: list[dict]) -> str:
    groups: dict[str, list[str]] = {title: [] for title in SECTIONS}
    for item in items:
        groups[TITLES[item["category"]]].append(entry(item))
    # The tag's own clock carries the offset of the host that made it, so its short date
    # would depend on the release host; the version number counts days in UTC.
    created = int(git("for-each-ref", "--format=%(creatordate:unix)", f"refs/tags/{tag}"))
    date = dt.datetime.fromtimestamp(created, dt.timezone.utc).date().isoformat()
    features = " ".join(f"F{item['feature_id']}" for item in items)
    lines = [f"## [{tag[1:]}] - {date}", "", f"<!-- Release features: {features} -->", ""]
    for title in SECTIONS:
        lines += [f"### {title}", *(groups[title] or [EMPTY]), ""]
    return "\n".join(lines) + "\n"


def plan(changelog: str) -> tuple[str, dict[str, bytes], list[str]]:
    """Return the new CHANGELOG.md, the archive files to write and the versions added."""
    files: dict[str, bytes] = {}
    sections: list[str] = []
    versions: list[str] = []
    for previous, tag in missing(changelog, released()):
        found = fragments(previous, tag)
        if not found:
            continue  # a release without fragments has nothing to list
        for name, raw, _value in found:
            files[f"changes/releases/{tag}/{name}"] = raw
        sections.insert(0, section(tag, [value for _name, _raw, value in found]))
        versions.append(tag)
    if not versions:
        return changelog, {}, []
    first = HEADING.search(changelog)
    return changelog[:first.start()] + "".join(sections) + changelog[first.start():], files, versions


def already_archived(files: dict[str, bytes]) -> list[Path]:
    """Unreleased fragments whose exact text is in the archive: they were released in full."""
    done = []
    for path in sorted((ROOT / "changes" / "unreleased").glob("F*.yaml")):
        raw = path.read_bytes()
        planned = any(name.endswith(f"/{path.name}") and data == raw for name, data in files.items())
        stored = any(other.read_bytes() == raw for other in (ROOT / "changes" / "releases").glob(f"v*/{path.name}"))
        if planned or stored:
            done.append(path)
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="изменить рабочий каталог (без коммита)")
    args = parser.parse_args()
    try:
        path = ROOT / "CHANGELOG.md"
        text, files, versions = plan(path.read_text(encoding="utf-8"))
        done = already_archived(files)
    except (ChangelogError, subprocess.CalledProcessError, OSError, yaml.YAMLError) as error:
        print(f"ship-changelog: ERROR: {error}", file=sys.stderr)
        return 1
    if not versions and not done:
        print("changelog=up_to_date")
        return 0
    print(f"changelog_versions={','.join(versions) or 'none'}")
    for name in sorted(files):
        print(f"archive={name}")
    for item in done:
        print(f"released_in_full={item.relative_to(ROOT)}")
    if not args.apply:
        print("changelog=pending (запустите с --apply, затем оформите обычный PR)")
        return 0
    path.write_text(text, encoding="utf-8")
    for name, raw in files.items():
        target = ROOT / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    for item in done:
        item.unlink()
    print("changelog=applied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
