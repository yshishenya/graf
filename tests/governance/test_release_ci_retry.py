"""F299: a complete failed attempt, no GitHub credentials, calls or real waits."""

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/release_ci_retry.py"
SPEC = importlib.util.spec_from_file_location("release_ci_retry", SCRIPT)
retry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retry)

RUN = 47867139717
SHA = "1" * 40
CANDIDATE = "rc:one"
PREFIX = "repos/{owner}/{repo}"
MAC = "macOS Swift full"
AGG = "aggregate authoritative Full CI"
GATE = "Require all component jobs to pass"
EXIT = "Process completed with exit code 1."
CANCEL = "The operation was canceled."
ACQUIRE = "The job was not acquired by Runner of type hosted even after multiple attempts"
SHUTDOWN = (
    "The runner has received a shutdown signal. This can happen when the runner service "
    "is stopped, or a manually started runner is canceled."
)
DISCONNECT = (
    "The hosted runner: GitHub Actions 42 lost communication with the server. "
    "Verify the machine is running and has a healthy network connection. Anything in "
    "your workflow that terminates the runner process, starves it for CPU/Memory, or "
    "blocks its network access can cause this error."
)


def note(message, level="failure"):
    return {"annotation_level": level, "message": message, "path": ".github"}


def step(name, conclusion):
    return {"name": name, "status": "completed", "conclusion": conclusion}


class Github:
    """Simulates only the read endpoints and the single permitted mutation."""

    def __init__(self, attempt=1, run_id=RUN):
        self.id = run_id
        self.run_path = f"{PREFIX}/actions/runs/{self.id}"
        self.run = {
            "id": self.id,
            "head_sha": SHA,
            "event": "workflow_dispatch",
            "path": ".github/workflows/release-full.yml",
            "run_attempt": attempt,
            "status": "completed",
            "conclusion": "failure",
        }
        self.new_run = dict(self.run, run_attempt=attempt + 1, status="queued", conclusion=None)
        self.reads = [self.run, self.run, self.new_run]
        names = [
            "reserve candidate",
            "Ubuntu static and governance full",
            "Ubuntu postgres strict",
            "Ubuntu postgres performance",
            *(f"Ubuntu postgres parallel shard ({i})" for i in range(14)),
            MAC,
            AGG,
        ]
        self.jobs = [
            {
                "id": i,
                "run_id": self.id,
                "run_attempt": attempt,
                "head_sha": SHA,
                "name": name,
                "status": "completed",
                "conclusion": "success",
                "steps": [step("Complete job", "success")],
            }
            for i, name in enumerate(names, 1)
        ]
        self.mac, self.agg = self.jobs[-2:]
        self.mac.update(conclusion="cancelled", steps=[])
        self.agg.update(
            conclusion="failure",
            steps=[step("Set up job", "success"), step(GATE, "failure"), step("Upload evidence", "skipped")],
        )
        self.notes = {
            self.mac["id"]: [note(ACQUIRE), note("macOS capacity", "notice")],
            self.agg["id"]: [note(EXIT)],
        }
        self.reservation = {
            "status": "reserved",
            "candidate_id": CANDIDATE,
            "run_id": str(self.id),
            "requested_sha": SHA,
        }
        self.calls = []
        self.downloads = []
        self.mutations = []
        self.mutation_error = False
        self.pages = None
        self.annotation_pages = {}
        self.counts = {}
        self.check_overrides = {}
        self.failed_path = None
        self.written = "valid"
        self.clock = 0
        self.read_cost = 0

    def sleep(self, seconds):
        self.clock += seconds

    def gh(self, *args, timeout):
        assert 0 < timeout <= 120
        self.calls.append(args)
        if args[0] == "api":
            path = args[-1]
            if path == self.failed_path:
                raise retry.Unavailable()
            if path == self.run_path:
                assert args == ("api", path)
                self.clock += self.read_cost
                data = self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]
            elif path == f"{self.run_path}/attempts/{self.run['run_attempt']}/jobs?per_page=100":
                assert args[1:3] == ("--paginate", "--slurp")
                data = (
                    self.pages
                    if self.pages is not None
                    else [{"total_count": len(self.jobs), "jobs": self.jobs}]
                )
            elif path.startswith(f"{PREFIX}/check-runs/"):
                ident = int(path.split("/")[4])
                annotations = self.notes.get(ident, [])
                if path.endswith("/annotations?per_page=100"):
                    assert args[1:3] == ("--paginate", "--slurp")
                    data = self.annotation_pages.get(ident, [annotations])
                else:
                    assert args == ("api", f"{PREFIX}/check-runs/{ident}")
                    data = dict(
                        {
                            "id": ident,
                            "head_sha": SHA,
                            "output": {"annotations_count": self.counts.get(ident, len(annotations))},
                        },
                        **self.check_overrides.get(ident, {}),
                    )
            else:
                pytest.fail(f"unexpected GET: {args}")
            return json.dumps(data).encode()
        if args[:2] == ("run", "download"):
            assert args[:-1] == ("run", "download", str(self.id), "--name", "graf-full-lock-rc-one", "--dir")
            root = Path(args[-1])
            assert root.is_dir() and not list(root.iterdir())
            self.downloads.append(root)
            file = root / "graf-candidate-reservation.json"
            if self.written == "valid":
                file.write_text(json.dumps(self.reservation))
            elif self.written == "garbage":
                file.write_bytes(b"PRIVATE invalid JSON")
            elif self.written == "extra":
                file.write_text(json.dumps(self.reservation))
                (root / "json.py").touch()
            elif self.written == "link":
                file.symlink_to(ROOT / "AGENTS.md")
            elif self.written == "missing":
                pass
            elif self.written == "error":
                raise retry.Unavailable()
            else:
                pytest.fail(self.written)
            return b""
        assert args == ("run", "rerun", str(self.id), "--failed")
        self.mutations.append(args)
        if self.mutation_error:
            raise retry.Unavailable()
        return b""

    def invoke(self, capsys, used=None, explain=False):
        if used is None:
            used = self.run["run_attempt"] - 1
        args = ["--explain-only"] if explain else []
        result = retry.main(
            args + [str(self.id), CANDIDATE, SHA, str(used)],
            gh=self.gh,
            clock=lambda: self.clock,
            sleep=self.sleep,
        )
        out, err = capsys.readouterr()
        assert err == ""
        *lines, final = out.splitlines()
        assert all(
            re.fullmatch(
                r"release_ci_job=[1-9][0-9]* role=(infrastructure|derived|unexplained) reason=[a-z_]+", s
            )
            for s in lines
        )
        assert re.fullmatch(r"release_ci_rerun=(started|declined) reason=[a-z_]+", final)
        assert (result == 0) == ("rerun=started" in final)
        assert all(not p.exists() for p in self.downloads)
        return lines, final.split("reason=")[1]


@pytest.mark.parametrize("attempt", [1, 2])
@pytest.mark.parametrize(
    ("message", "reason"),
    [(ACQUIRE, "runner_not_acquired"), (SHUTDOWN, "runner_shutdown"), (DISCONNECT, "runner_disconnected")],
)
def test_full_attempt_retry(capsys, attempt, message, reason):
    g = Github(attempt)
    if message != ACQUIRE:
        g.mac["steps"] = [step("Run macOS full component", "cancelled")]
        g.notes[g.mac["id"]] = [note(CANCEL), note(message), note(EXIT, "warning")]
    lines, end = g.invoke(capsys)
    assert lines == [
        f"release_ci_job={g.mac['id']} role=infrastructure reason={reason}",
        f"release_ci_job={g.agg['id']} role=derived reason=component_gate",
    ]
    assert end == reason and len(g.mutations) == len(g.downloads) == 1


@pytest.mark.parametrize(
    "message",
    [
        "The hosted runner lost communication with the server.",
        "The self-hosted runner: executor-1 lost communication with the server.",
        DISCONNECT,
    ],
)
def test_aggregate_can_lose_its_own_runner(capsys, message):
    g = Github()
    g.mac.update(conclusion="success", steps=[step("Complete job", "success")])
    g.agg.update(conclusion="cancelled", steps=[])
    g.notes[g.agg["id"]] = [dict(note(message), path=".github")]
    lines, end = g.invoke(capsys)
    assert end == "runner_disconnected" and lines == [
        f"release_ci_job={g.agg['id']} role=infrastructure reason=runner_disconnected"
    ]
    assert len(g.mutations) == 1


def test_historical_mixed_run(capsys):
    g = Github(run_id=43215250845)
    shards = [j for j in g.jobs if j["name"].startswith("Ubuntu postgres parallel shard")]
    for shard in shards[:2]:
        shard.update(
            conclusion="failure", steps=[step("Run Ubuntu postgres parallel shard component", "failure")]
        )
        g.notes[shard["id"]] = [note(EXIT)]
    shards[2].update(conclusion="cancelled", steps=[])
    g.notes[shards[2]["id"]] = [
        note("The run was canceled by @private"),
        note("No files were found with the provided path /private"),
        note(CANCEL),
    ]
    lines, _ = g.invoke(capsys)
    assert not g.mutations and len(lines) == 5
    assert sum("role=unexplained" in line for line in lines) == 3


@pytest.mark.parametrize(
    ("notes", "why"),
    [
        ([note(EXIT)], "unknown_annotation"),
        ([note(SHUTDOWN), note(EXIT)], "unknown_annotation"),
        (
            [note("The job has exceeded the maximum execution time of 30m0s"), note(CANCEL)],
            "unknown_annotation",
        ),
        ([note("The run was canceled by @private"), note(CANCEL)], "unknown_annotation"),
        ([note(CANCEL)], "no_infrastructure"),
        ([], "no_infrastructure"),
        ([note(ACQUIRE, "warning"), note(ACQUIRE, "notice")], "no_infrastructure"),
        ([note(ACQUIRE, "fatal")], "unknown_level"),
        ([note(ACQUIRE), {}], "data_unavailable"),
        ([dict(note(DISCONNECT), path="tests/private.py")], "unknown_annotation"),
        ([dict(annotation_level="failure", message=ACQUIRE)], "data_unavailable"),
        ([note(SHUTDOWN), dict(annotation_level="failure", message=CANCEL)], "data_unavailable"),
        ([note(f"{ACQUIRE}. {EXIT}")], "unknown_annotation"),
        ([note(f"{ACQUIRE}\n{EXIT}")], "unknown_annotation"),
        ([note("A test reported that it lost communication with the server")], "unknown_annotation"),
    ],
)
def test_unknown_or_unavailable_is_not_infrastructure(capsys, notes, why):
    g = Github()
    g.notes[g.mac["id"]] = notes
    lines, _ = g.invoke(capsys)
    assert not g.mutations and f"release_ci_job={g.mac['id']} role=unexplained reason={why}" in lines


@pytest.mark.parametrize(
    "new",
    [
        dict(steps=[step("Run macOS full component", "failure")]),
        dict(conclusion="success", steps=[step("Run macOS full component", "failure")]),
        dict(steps=[dict(step("Run tests", "success"), status="in_progress")]),
        dict(status="in_progress"),
        dict(conclusion="timed_out"),
        dict(conclusion="unexpected"),
        dict(conclusion="skipped"),
        dict(steps=None),
    ],
)
def test_job_metadata_cannot_hide_a_failed_test_or_incomplete_step(capsys, new):
    g = Github()
    g.mac.update(new)
    g.notes[g.mac["id"]] = [note(SHUTDOWN)]
    lines, _ = g.invoke(capsys)
    assert not g.mutations and any(f"{g.mac['id']} role=unexplained" in line for line in lines)


@pytest.mark.parametrize(
    "case",
    [
        "failed_reserve",
        "skipped_shard",
        "failed_evidence",
        "extra_failed_step",
        "extra_failure_note",
        "missing_aggregate_origin",
        "duplicate_aggregate_annotation",
        "cancelled_gate",
        "no_primary",
        "absent_aggregate",
        "partial_matrix",
        "duplicate_shard",
        "too_many",
    ],
)
def test_workflow_gates(capsys, case):
    g = Github()
    if case == "failed_reserve":
        g.jobs[0]["conclusion"] = "failure"
        g.notes[1] = [note(SHUTDOWN)]
    if case == "skipped_shard":
        g.jobs[4]["conclusion"] = "skipped"
    if case == "failed_evidence":
        g.agg["steps"][1]["name"] = "Validate component results and emit authoritative evidence"
    if case == "extra_failed_step":
        g.agg["steps"].append(step("private", "failure"))
    if case == "extra_failure_note":
        g.notes[g.agg["id"]].append(note(SHUTDOWN))
    if case == "missing_aggregate_origin":
        del g.notes[g.agg["id"]][0]["path"]
    if case == "duplicate_aggregate_annotation":
        g.notes[g.agg["id"]] *= 2
    if case == "cancelled_gate":
        g.agg["steps"][1]["conclusion"] = "cancelled"
    if case == "no_primary":
        g.mac.update(conclusion="success", steps=[step("done", "success")])
    if case == "absent_aggregate":
        g.jobs.remove(g.agg)
    if case == "partial_matrix":
        del g.jobs[5]
    if case == "duplicate_shard":
        g.jobs[5]["name"] = g.jobs[4]["name"]
    if case == "too_many":
        g.jobs.extend(dict(g.mac, id=i) for i in range(100, 121))
    g.invoke(capsys)
    assert not g.mutations


def test_workflow_names_and_matrix(capsys):
    g = Github()
    wf = (ROOT / ".github/workflows/release-full.yml").read_text()
    for j in g.jobs[4:18]:
        j["name"] = "Ubuntu postgres parallel shard"
    for name in {j["name"] for j in g.jobs} | {GATE}:
        assert f"name: {name}\n" in wf
    assert "shard: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]" in wf
    assert g.invoke(capsys)[1] == "runner_not_acquired"
    del g.jobs[4]
    g.reads = [g.run]
    g.mutations.clear()
    g.invoke(capsys)
    assert not g.mutations


@pytest.mark.parametrize(
    "field,value",
    [
        ("run_attempt", 2),
        ("head_sha", "2" * 40),
        ("id", RUN + 1),
        ("event", "push"),
        ("path", ".github/workflows/other.yml"),
        ("status", "in_progress"),
        ("conclusion", "cancelled"),
        ("conclusion", "unknown"),
        ("conclusion", "success"),
    ],
)
def test_unrelated_or_changed_run_never_mutated(capsys, field, value):
    for position in (0, 1):
        g = Github()
        g.reads[position] = dict(g.run, **{field: value})
        g.invoke(capsys, used=0)
        assert not g.mutations


@pytest.mark.parametrize(
    "change",
    [
        dict(run_id=RUN + 1),
        dict(head_sha="2" * 40),
        dict(run_attempt=2),
        dict(id=True),
        dict(id=1),
        dict(id="PRIVATE\nvalue"),
    ],
)
def test_untrusted_job_identity(capsys, change):
    g = Github()
    g.mac.update(change)
    g.invoke(capsys)
    assert not g.mutations


@pytest.mark.parametrize(
    "case,reason",
    [
        ("garbage", "reservation_invalid"),
        ("link", "reservation_invalid"),
        ("extra", "reservation_invalid"),
        ("missing", "reservation_missing"),
        ("error", "reservation_unavailable"),
        ("candidate_id", "reservation_mismatch"),
        ("status", "reservation_mismatch"),
        ("run_id", "reservation_mismatch"),
        ("requested_sha", "reservation_mismatch"),
    ],
)
def test_reservation_is_bound_to_candidate_run_and_sha(capsys, case, reason):
    g = Github()
    if case in g.reservation:
        g.reservation[case] = "another"
    else:
        g.written = case
    assert g.invoke(capsys)[1] == reason and not g.mutations


def test_all_pages_read(capsys):
    g = Github()
    notes = [note("private", "notice")] * 100 + [note(ACQUIRE)]
    g.notes[g.mac["id"]] = notes
    g.annotation_pages[g.mac["id"]] = [notes[:100], notes[100:]]
    g.pages = [{"total_count": len(g.jobs), "jobs": part} for part in (g.jobs[:7], g.jobs[7:])]
    assert g.invoke(capsys)[1] == "runner_not_acquired"
    g = Github()
    notes[-1] = note(EXIT)
    notes[0] = note(ACQUIRE)
    g.notes[g.mac["id"]] = notes
    g.annotation_pages[g.mac["id"]] = [notes[:100], notes[100:]]
    g.invoke(capsys)
    assert not g.mutations


@pytest.mark.parametrize(
    "case",
    [
        "lost_jobs",
        "empty_page_list",
        "differing_totals",
        "lost_annotations",
        "bad_annotation_count",
        "error_reading_annotations",
        "error_reading_count",
        "check_sha",
        "check_id",
        "missing_jobs",
        "bad_page",
    ],
)
def test_incomplete_or_unavailable_pages(capsys, case):
    g = Github()
    mac_id = g.mac["id"]
    agg_id = g.agg["id"]
    if case == "lost_jobs":
        g.pages = [{"total_count": len(g.jobs) + 1, "jobs": g.jobs}]
    if case == "empty_page_list":
        g.annotation_pages[mac_id] = []
    if case == "differing_totals":
        g.pages = [{"total_count": len(g.jobs) - 1, "jobs": g.jobs[:1]}, {"total_count": len(g.jobs), "jobs": g.jobs[1:]}]
    if case == "lost_annotations":
        g.counts[mac_id] = 3
    if case == "bad_annotation_count":
        g.counts[mac_id] = "2"
    if case == "error_reading_annotations":
        g.failed_path = f"{PREFIX}/check-runs/{mac_id}/annotations?per_page=100"
    if case == "error_reading_count":
        g.failed_path = f"{PREFIX}/check-runs/{mac_id}"
    if case == "check_sha":
        g.check_overrides[mac_id] = {"head_sha": "2" * 40}
    if case == "check_id":
        g.check_overrides[mac_id] = {"id": agg_id}
    if case == "missing_jobs":
        g.pages = [{"total_count": len(g.jobs)}]
    if case == "bad_page":
        g.annotation_pages[mac_id] = {"pages": g.notes[mac_id]}
    lines, reason = g.invoke(capsys)
    assert not g.mutations
    assert "data_unavailable" in reason or any("reason=data_unavailable" in line for line in lines)


@pytest.mark.parametrize("error", [False, True])
def test_single_mutation_reconciled_only_by_observed_next_attempt(capsys, error):
    g = Github()
    g.mutation_error = error
    if not error:
        g.reads.insert(2, g.run)
    assert g.invoke(capsys)[1] == "runner_not_acquired" and len(g.mutations) == 1
    assert all(call == ("api", g.run_path) for call in g.calls[g.calls.index(g.mutations[0]) + 1 :])


@pytest.mark.parametrize(
    "new",
    [
        dict(id=RUN + 1),
        dict(head_sha="wrong"),
        dict(run_attempt=3),
        dict(run_attempt=True),
        dict(status="unexpected"),
    ],
)
def test_different_or_ambiguous_next_attempt_never_acknowledged(capsys, new):
    g = Github()
    g.new_run.update(new)
    assert g.invoke(capsys)[1] != "runner_not_acquired" and len(g.mutations) == 1


@pytest.mark.parametrize("error", [False, True])
def test_old_attempt_not_confirmed_and_polling_is_bounded(capsys, error):
    g = Github()
    g.mutation_error = error
    g.reads = [g.run]
    g.read_cost = 3
    assert g.invoke(capsys)[1] != "runner_not_acquired" and len(g.mutations) == 1
    assert g.clock <= 126  # two initial GETs + 120 seconds for confirmation, including GET latency


@pytest.mark.parametrize("attempt,reason", [(1, "explain_only"), (3, "rerun_limit")])
def test_explain_mode_has_no_mutation_or_download(capsys, attempt, reason):
    g = Github(attempt)
    lines, code = g.invoke(capsys, explain=True)
    assert lines and code == reason and not g.mutations and not g.downloads
    assert all(call[0] == "api" for call in g.calls)


def test_exhausted_explain_mode_keeps_static_reason_if_observation_failed(capsys):
    g = Github(3)
    g.failed_path = g.run_path
    assert g.invoke(capsys, explain=True) == ([], "rerun_limit")
    assert not g.mutations and not g.downloads


def test_cli_hides_subprocess_output(tmp_path):
    fake = tmp_path / "gh"
    fake.write_text('#!/bin/sh\nprintf "PRIVATE API output"\nprintf "PRIVATE gh error" >&2\nexit 7\n')
    fake.chmod(0o700)
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT), str(RUN), CANDIDATE, SHA, "0"],
        env={"PATH": str(tmp_path)},
        text=True,
        capture_output=True,
        timeout=5,
    )
    assert result.returncode != 0 and not result.stderr
    assert result.stdout == "release_ci_rerun=declined reason=data_unavailable\n"


def test_rerun_limit(capsys):
    assert retry.MAX_RERUNS == 2
    g = Github(3)
    assert g.invoke(capsys)[1] == "rerun_limit" and not g.mutations


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["1", CANDIDATE, SHA],
        ["-1", CANDIDATE, SHA, "0"],
        ["1\nPRIVATE", CANDIDATE, SHA, "0"],
        ["1", "../bad", SHA, "0"],
        ["1", CANDIDATE, "bad", "0"],
        ["1", CANDIDATE, SHA, "-1"],
    ],
)
def test_untrusted_cli_args_never_reach_gh(capsys, args):
    gh = Mock()
    assert retry.main(args, gh=gh) != 0
    gh.assert_not_called()
    assert capsys.readouterr().out == "release_ci_rerun=declined reason=invalid_input\n"
