"""Full CI partial-rerun regression cases. No Actions dispatch or real test data."""

import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import full_component_attempts as full  # noqa: E402


SHA = "60a88394fba42e77d5b502e32e1f66647d73af6c"
RUN = 49492736681
CANDIDATE = "rc-20261215T075742Z-a37e111c3e7d"


def history(*reruns):
    rows = []
    for attempt, rerun in enumerate((set(full.PARTS.values()), *reruns), start=1):
        jobs = []
        for i, (name, part) in enumerate(full.PARTS.items()):
            if part not in rerun:
                job = dict(rows[-1][i])
            else:
                job = dict(name=name, started_at=f"2026-12-15T0{attempt}:01:00Z",
                           completed_at=f"2026-12-15T0{attempt}:10:00Z", status="completed",
                           conclusion="failure" if attempt <= len(reruns) and part in reruns[attempt-1] else "success")
            jobs.append(job)
        jobs.append(dict(name="reserve candidate", started_at="2026-12-15T01:00:00Z",
                         completed_at="2026-12-15T01:00:30Z", status="completed", conclusion="success"))
        current = attempt == len(reruns) + 1
        jobs.append(dict(name="aggregate authoritative Full CI", started_at=f"2026-12-15T0{attempt}:11:00Z",
                         completed_at=None if current else f"2026-12-15T0{attempt}:12:00Z",
                         status="in_progress" if current else "completed", conclusion=None if current else "failure"))
        for i, job in enumerate(jobs):
            job.update(id=100 * attempt + i, run_id=RUN, run_attempt=attempt, head_sha=SHA)
        rows.append(jobs)
    return rows


def archive(part, attempt, *, result=None, files=None, candidate=CANDIDATE, run=RUN, sha=SHA, ident=1):
    contents = {}
    if part.startswith("server-shard-"):
        index = part[-1]
        contents[f"test-timings/parallel-full-nodeids-{index}.txt"] = b"0\n1\n2\n3\n4\n5\n6\n7\n"
        contents[f"test-timings/shard-nodeids-{index}.txt"] = index.encode()
    data = dict(schema_version=2, part=part, component="macos_app" if part == "macos" else "server",
                run_id=str(run), run_attempt=str(attempt), candidate_id=candidate, status="passed",
                requested_sha=sha, observed_sha_start=sha, observed_sha_end=sha, skipped_gates=[])
    if contents:
        data["coverage"] = {key: hashlib.sha256(value).hexdigest() for key, value in contents.items()}
    data.update(result or {})
    contents[f"{part}-result.json"] = json.dumps(data).encode()
    contents.update(files or {})
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as output:
        for key, value in contents.items():
            if value is not None:
                output.writestr(key, value)
    raw = body.getvalue()
    meta = dict(id=ident, name=full.archive_name(candidate, run, part, attempt), expired=False,
                workflow_run=dict(id=run, head_sha=sha), expires_at="2099-12-31T00:00:00Z",
                size_in_bytes=len(raw), digest="sha256:" + hashlib.sha256(raw).hexdigest())
    return meta, raw


@pytest.mark.parametrize("run,sha,rerun,old,new", [
    (49134900118, "5d788588d776ca8a7aef3a7178464e240a2088f8", {"server-phases", "server-shard-1"},
     16686105034, 16685933176),
    (RUN, SHA, {"server-shard-0"}, 16859390439, 16857999148),
])
@pytest.mark.parametrize("reverse", [True, False])
def test_replay_same_run_never_overwrites_latest_success(tmp_path, run, sha, rerun, old, new, reverse):
    jobs = history(rerun)
    candidate = CANDIDATE if run == RUN else "rc-sha-" + sha
    for attempt in jobs:
        for job in attempt:
            job.update(run_id=run, head_sha=sha)
    attempts = full.executions(jobs)
    assert attempts == {part: 2 if part in rerun else 1 for part in full.PARTS.values()}
    assert jobs[0][-1]["conclusion"] == "failure"
    repeated = sorted(rerun)[0]
    entries = [archive(repeated, 1, ident=old, candidate=candidate, run=run, sha=sha, result={"status": "failed"})]
    for i, (part, attempt) in enumerate(attempts.items()):
        entries.append(archive(part, attempt, candidate=candidate, run=run, sha=sha,
                               ident=new if part == repeated else i + 1))
    if reverse:
        entries.reverse()
    buffers = {meta["id"]: raw for meta, raw in entries}
    del buffers[old]
    full.assemble(tmp_path / "selected", [x[0] for x in entries], buffers.__getitem__, attempts, candidate, run, sha)
    results = list((tmp_path / "selected").glob("*-result.json"))
    assert len(results) == 11
    assert len(list((tmp_path / "selected/test-timings").glob("*.txt"))) == 16
    for path in results:
        value = json.loads(path.read_bytes())
        assert int(value["run_attempt"]) == attempts[value["part"]]


def test_third_attempt_and_aggregate_only_retry():
    jobs = history({"macos"}, {"macos"})
    for attempt in jobs[:2]:
        mac = next(j for j in attempt if j["name"] == "macOS Swift full")
        mac.update(conclusion="cancelled", steps=[], runner_name=None)
    assert full.executions(jobs) == {part: 3 if part == "macos" else 1 for part in full.PARTS.values()}
    assert set(full.executions(history(set(), set())).values()) == {1}
    assert set(full.executions(history()).values()) == {1}


@pytest.mark.parametrize("attempt", [1, 2, 3])
def test_collect_follows_all_pages_and_only_downloads_selected_archives(tmp_path, monkeypatch, attempt):
    for key, value in dict(CANDIDATE_ID=CANDIDATE, ARTIFACT_KEY=CANDIDATE, REQUESTED_SHA=SHA,
                           GITHUB_RUN_ID=str(RUN), GITHUB_RUN_ATTEMPT=str(attempt)).items():
        monkeypatch.setenv(key, value)
    jobs = history(*([{"server-shard-0"}] * (attempt - 1)))
    for rows in jobs[:-1]:
        next(job for job in rows if job["name"].endswith("(0)")).update(conclusion="cancelled", steps=[])
    entries = [archive(part, attempt if part == "server-shard-0" else 1, ident=i)
               for i, part in enumerate(full.PARTS.values(), 1)]
    buffers = {meta["id"]: raw for meta, raw in entries}
    artifacts = [m for m, _ in entries]
    reads = []

    def gh(command, *args, timeout):
        assert command == "api" and timeout > 0
        url = args[-1]
        if url.endswith("/zip"):
            return buffers.pop(int(url.split("/")[-2]))
        assert args[:-1] == ("--paginate", "--slurp")
        assert f"/runs/{RUN}/" in url
        if "/attempts/" in url:
            number = int(url.split("/")[-2])
            reads.append(number)
            key, rows = "jobs", jobs[number - 1]
        else:
            key, rows = "artifacts", artifacts
        return json.dumps([{"total_count": len(rows), key: chunk} for chunk in (rows[:5], rows[5:])]).encode()

    full.collect(tmp_path / "results", gh)
    assert not buffers
    assert reads == ([] if attempt == 1 else list(range(1, attempt + 1)))


@pytest.mark.parametrize("bad", [
    "missing", "duplicate", "failed", "unknown", "overlap", "incomplete", "same_time",
    "before_reservation", "new_reservation",
])
def test_bad_history_blocks_receipt(bad):
    jobs = history({"server-shard-2"})
    new = next(job for job in jobs[1] if job["name"].endswith("(2)"))
    old = next(job for job in jobs[0] if job["name"].endswith("(2)"))
    if bad == "missing":
        jobs[0].remove(old)
    elif bad == "duplicate":
        jobs[1].append(new)
    elif bad == "failed":
        new["conclusion"] = "failure"
    elif bad == "unknown":
        old.update(name="Ubuntu postgres parallel shard", steps=[])
    elif bad == "overlap":
        new["started_at"] = jobs[0][-1]["completed_at"]
    elif bad == "incomplete":
        old["completed_at"] = None
    elif bad == "before_reservation":
        old["started_at"] = jobs[0][-2]["started_at"]
    elif bad == "new_reservation":
        jobs[1][-2]["completed_at"] = "2026-12-15T01:00:31Z"
    else:
        new.update(started_at=old["started_at"], completed_at=old["completed_at"])
    with pytest.raises(ValueError):
        full.executions(jobs)


@pytest.mark.parametrize("change", [
    {"schema_version": 1}, {"run_attempt": None}, {"run_attempt": "1"}, {"run_attempt": "3"},
    {"candidate_id": "rc-other"}, {"run_id": "99"}, {"part": "server-shard-1"}, {"component": "macos_app"},
    {"skipped_gates": ["tests"]}, {"status": "failed"}, {"requested_sha": "b" * 40},
    {"observed_sha_start": "b" * 40}, {"observed_sha_end": "b" * 40}, {"coverage": {}},
])
def test_wrong_component_identity_is_refused(change):
    part = "server-shard-0"
    _, raw = archive(part, 2, result=change)
    with pytest.raises(ValueError):
        full.component(raw, part, 2, CANDIDATE, RUN, SHA)


@pytest.mark.parametrize("file,content", [
    ("test-timings/shard-nodeids-0.txt", None), ("test-timings/parallel-full-nodeids-0.txt", b"other"),
    ("test-timings/shard-nodeids-0.txt", b"7"), ("other/shard-nodeids-0.txt", b"0"), ("../unexpected", b"0"),
])
def test_coverage_must_come_from_same_archive_and_match_digest(file, content):
    part = "server-shard-0"
    _, raw = archive(part, 2, files={file: content})
    with pytest.raises(ValueError):
        full.component(raw, part, 2, CANDIDATE, RUN, SHA)


def test_duplicate_zip_member_blocks_receipt():
    _, raw = archive("server-static", 1)
    buffer = io.BytesIO(raw)
    with zipfile.ZipFile(buffer, "a") as output, pytest.warns(UserWarning, match="Duplicate name"):
        output.writestr("server-static-result.json", output.read("server-static-result.json"))
    with pytest.raises(ValueError, match="unexpected component files"):
        full.component(buffer.getvalue(), "server-static", 1, CANDIDATE, RUN, SHA)


@pytest.mark.parametrize("bad", ["lost", "duplicate", "expired", "foreign", "corrupt"])
def test_old_success_cannot_replace_new_execution(tmp_path, bad):
    attempts = dict.fromkeys(full.PARTS.values(), 1)
    attempts["macos"] = 2
    entries = [archive(part, 1, ident=i) for i, part in enumerate(attempts, 1)]
    meta, raw = archive("macos", 2, ident=99)
    if bad != "lost":
        entries.append((meta, raw))
    if bad == "duplicate":
        entries.append((dict(meta, id=98), raw))
    if bad == "expired":
        meta["expired"] = True
    if bad == "foreign":
        meta["workflow_run"]["id"] += 1
    if bad == "corrupt":
        meta["digest"] = "sha256:" + "0" * 64
    buffers = {m["id"]: b for m, b in entries}
    with pytest.raises(ValueError):
        full.assemble(tmp_path / "selected", [x[0] for x in entries], buffers.__getitem__, attempts, CANDIDATE, RUN, SHA)
    assert not (tmp_path / "selected").exists()


@pytest.mark.parametrize("bad", ["missing", "repeat", "different", "empty"])
def test_each_test_exactly_once(bad):
    lists = [([str(n) for n in range(8)], [str(i)]) for i in range(8)]
    if bad == "missing":
        lists[0][0].append("omitted")
        lists = [(lists[0][0], shard) for _, shard in lists]
    elif bad == "repeat":
        lists[0][1][0] = "1"
    elif bad == "different":
        lists[-1][0].append("extra")
    else:
        lists[-1][1].clear()
    with pytest.raises(ValueError):
        full.check_coverage(lists)
