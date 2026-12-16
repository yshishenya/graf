"""Collect the last executed Full components without merging retry archives."""

from datetime import datetime, timezone
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import zipfile
import zlib

import release_ci_retry as retry


PARTS = {
    "Ubuntu static and governance full": "server-static",
    "Ubuntu postgres strict and performance": "server-phases",
    **{f"{retry.SHARD} ({n})": f"server-shard-{n}" for n in range(8)},
    "macOS Swift full": "macos",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def timestamp(value):
    require(isinstance(value, str) and value.endswith("Z"), "timestamp missing")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def executions(history):
    """GitHub assigns new job IDs even to successes inherited by a rerun."""
    previous = {}
    selected = {}
    boundary = None
    reservation = None
    for attempt, jobs in enumerate(history, 1):
        by_name = {job["name"]: job for job in jobs}
        require(len(jobs) == len(by_name) and set(by_name) == set(PARTS) | {retry.RESERVE, retry.AGGREGATE},
                "unexpected Full job set")
        aggregate = by_name[retry.AGGREGATE]
        start = timestamp(aggregate["started_at"])
        current = attempt == len(history)
        if current:
            require(aggregate["status"] == "in_progress" and aggregate["conclusion"] is None
                    and aggregate["completed_at"] is None, "aggregate not running")
        else:
            require(aggregate["status"] == "completed" and aggregate["conclusion"] in ("failure", "cancelled")
                    and timestamp(aggregate["completed_at"]) >= start, "previous aggregate incomplete")
        reserve = by_name[retry.RESERVE]
        window = timestamp(reserve["started_at"]), timestamp(reserve["completed_at"])
        require(reserve["status"] == "completed" and reserve["conclusion"] == "success"
                and window[0] <= window[1] <= start, "reservation missing")
        require(reservation is None or reservation == window, "reservation changed")
        reservation = window
        if boundary is not None:
            require(start > boundary, "overlapping attempts")
        for name, part in PARTS.items():
            job = by_name[name]
            outcome = job["conclusion"]
            require(job["status"] == "completed" and outcome in ("success", "failure", "cancelled")
                    and (not current or outcome == "success"), "component incomplete")
            first, last = timestamp(job["started_at"]), timestamp(job["completed_at"])
            require(reservation[1] <= first <= last <= start, "inconsistent component times")
            execution = (first, last, outcome)
            if boundary is None or first > boundary:
                selected[part] = attempt
            else:
                require(outcome == "success" and previous[part] == execution, "ambiguous execution")
            previous[part] = execution
        if not current:
            boundary = timestamp(aggregate["completed_at"])
    return selected


def archive_name(candidate, run, part, attempt):
    key = candidate.replace(":", "-")
    platform, _, suffix = part.partition("-")
    return f"graf-full-component-{platform}-{key}-{run}{'-' + suffix if suffix else ''}-attempt-{attempt}"


def component(raw, part, attempt, candidate, run, sha):
    result = f"{part}-result.json"
    lists = []
    if part.startswith("server-shard-"):
        lists = [f"test-timings/{kind}-nodeids-{part[-1]}.txt" for kind in ("parallel-full", "shard")]
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        require(sorted(archive.namelist()) == sorted([result, *lists]), "unexpected component files")
        require(sum(info.file_size for info in archive.infolist()) <= 32 * 1024 * 1024, "oversized component")
        files = {path: archive.read(path) for path in archive.namelist()}
    value = retry.decode(files[result])
    expected = {
        "schema_version": 2, "part": part, "component": "macos_app" if part == "macos" else "server",
        "candidate_id": candidate, "run_id": str(run), "run_attempt": str(attempt),
        "requested_sha": sha, "observed_sha_start": sha, "observed_sha_end": sha,
        "status": "passed", "skipped_gates": [],
    }
    if lists:
        expected["coverage"] = {path: hashlib.sha256(files[path]).hexdigest() for path in lists}
    require(isinstance(value, dict) and all(value.get(k) == v for k, v in expected.items()),
            "component result mismatch")
    return files, [files[path].decode().splitlines() for path in lists]


def check_coverage(lists):
    require(len(lists) == 8, "shard coverage incomplete")
    expected = set(lists[0][0])
    union = []
    for full, shard in lists:
        require(full and shard and all(line.strip() for line in full + shard), "shard coverage empty")
        require(len(full) == len(expected) and set(full) == expected, "shards collected different test sets")
        union.extend(shard)
    require(len(union) == len(set(union)), "shard union repeats test cases")
    require(set(union) == expected, "shard union does not cover the full parallel test set")


def assemble(target, artifacts, download, attempts, candidate, run, sha):
    require(set(attempts) == set(PARTS.values()), "incomplete selection")
    files = {}
    lists = []
    seen = set()
    for part, attempt in attempts.items():
        name = archive_name(candidate, run, part, attempt)
        matches = [a for a in artifacts if a["name"] == name]
        require(len(matches) == 1, "missing or duplicate component")
        artifact = matches[0]
        ident = artifact["id"]
        owner = artifact["workflow_run"]
        require(retry.integer(ident) and ident not in seen and owner["id"] == run and owner["head_sha"] == sha
                and artifact["expired"] is False and timestamp(artifact["expires_at"]) > datetime.now(timezone.utc),
                "expired or foreign component")
        seen.add(ident)
        require(0 < artifact["size_in_bytes"] <= 32 * 1024 * 1024, "component size invalid")
        raw = download(ident)
        require(len(raw) == artifact["size_in_bytes"]
                and artifact["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest(), "archive digest mismatch")
        contents, pair = component(raw, part, attempt, candidate, run, sha)
        files.update(contents)
        if pair:
            lists.append(pair)
    check_coverage(lists)
    target.mkdir()
    (target / "test-timings").mkdir()
    for path, content in files.items():
        (target / path).write_bytes(content)


def collect(target, gh=retry.run_gh):
    candidate = os.environ["CANDIDATE_ID"]
    sha = os.environ["REQUESTED_SHA"].lower()
    run = int(os.environ["GITHUB_RUN_ID"])
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    require(re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", candidate)
            and os.environ["ARTIFACT_KEY"] == candidate.replace(":", "-")
            and re.fullmatch("[0-9a-f]{40}", sha) and run > 0 and attempt > 0, "invalid reservation")
    # On attempt one the workflow's dependency gate already established success.
    attempts = dict.fromkeys(PARTS.values(), 1)
    if attempt > 1:
        attempts = executions([retry.get_jobs(gh, run, n, sha) for n in range(1, attempt + 1)])
    api = f"{retry.REPO}/actions"
    pages = retry.get(gh, f"{api}/runs/{run}/artifacts?per_page=100", pages=True)
    artifacts = [item for page in pages for item in page["artifacts"]]
    require(all(page["total_count"] == len(artifacts) for page in pages), "partial artifact listing")

    def download(ident):
        return gh("api", f"{api}/artifacts/{ident}/zip", timeout=retry.READ_TIMEOUT)

    assemble(target, artifacts, download, attempts, candidate, run, sha)
    print("Full component attempts:", attempts)


if __name__ == "__main__":
    try:
        collect(Path(sys.argv[1]))
    except (retry.Unavailable, ValueError, TypeError, KeyError, OSError, RuntimeError, EOFError,
            zipfile.BadZipFile, zlib.error) as exc:
        sys.exit(f"Full component validation failed ({type(exc).__name__})")
