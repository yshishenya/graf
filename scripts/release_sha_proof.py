#!/usr/bin/env python3
"""Find, fetch and verify the full-check proof that belongs to one master commit.

`master-full` starts `release-full` for every master commit under the key
``rc-sha-<commit>``.  A release therefore never starts its own full check: it
asks here whether the commit already has a passing one.  Everything is read
from GitHub each time; a local file is trusted only when its bytes equal the
artifact of that exact successful run.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = ".github/workflows/release-full.yml"
SHA = re.compile(r"[0-9a-f]{40}")
GH_ATTEMPTS = 3
GH_RETRY_SECONDS = 2
MAX_RUN_ATTEMPTS = 3


class ProofError(Exception):
    """The commit has no usable proof; the message says why."""


def key(sha: str) -> str:
    return f"rc-sha-{sha}"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ProofError(message)


def gh(args: list[str]) -> bytes:
    """Run one read-only `gh` call; retry transport failures, never the answer."""
    for attempt in range(1, GH_ATTEMPTS + 1):
        try:
            return subprocess.check_output(["gh", *args], stderr=subprocess.DEVNULL)
        except subprocess.CalledProcessError:
            if attempt == GH_ATTEMPTS:
                raise ProofError(f"GitHub did not answer: gh {' '.join(args[:3])}") from None
            time.sleep(GH_RETRY_SECONDS * attempt)
    raise AssertionError("unreachable")


def _artifacts(repository: str, name: str) -> list[dict]:
    value = json.loads(gh(["api", f"repos/{repository}/actions/artifacts?name={name}&per_page=100"]))
    rows = value.get("artifacts", []) if isinstance(value, dict) else []
    return [row for row in rows if isinstance(row, dict) and row.get("name") == name and row.get("expired") is False]


def _run(repository: str, run_id: int, sha: str) -> dict:
    run = json.loads(gh(["api", f"repos/{repository}/actions/runs/{run_id}"]))
    require(run.get("name") == "release-full" and run.get("path") == WORKFLOW_PATH
            and run.get("event") == "workflow_dispatch"
            and str(run.get("head_sha", "")).lower() == sha,
            "the run found for this commit is not an exact-SHA release-full run")
    return run


def state(repository: str, sha: str) -> dict:
    """Return where the full check of `sha` stands: absent, running, failed or passed."""
    require(bool(SHA.fullmatch(sha)), "a full 40-character lowercase commit SHA is required")
    proofs = _artifacts(repository, f"graf-full-ci-{key(sha)}")
    locks = _artifacts(repository, f"graf-full-lock-{key(sha)}")
    require(len(proofs) <= 1 and len(locks) <= 1, "more than one full check claims this commit")
    source = proofs or locks
    if not source:
        return dict(state="absent", sha=sha, key=key(sha))
    run_id = source[0].get("workflow_run", {}).get("id")
    require(isinstance(run_id, int), "the full-check artifact names no run")
    run = _run(repository, run_id, sha)
    result = dict(sha=sha, key=key(sha), run_id=run_id, url=run.get("html_url", ""),
                  attempt=run.get("run_attempt"))
    if run.get("status") != "completed":
        return dict(result, state="running")
    if run.get("conclusion") == "success" and proofs:
        return dict(result, state="passed", artifact_id=proofs[0]["id"])
    return dict(result, state="failed", conclusion=run.get("conclusion"))


def retry_infrastructure(repository: str, sha: str) -> dict:
    """Start again the jobs of the failed full check of `sha` that GitHub itself lost.

    The decision belongs to `release_ci_retry.py`, the same helper the older
    release path uses: it allows a retry only when every failed job has a known
    GitHub runner fault (no runner was given, the runner was shut down or lost
    its connection), at most twice per run, and only for failed jobs.  A test
    failure, a cancelled run or an unclear cause is never retried.  Returns the
    state after the decision, with `retried` and the helper's report.
    """
    current = state(repository, sha)
    attempt = current.get("attempt")
    if current["state"] != "failed" or not isinstance(attempt, int) or not 1 <= attempt < MAX_RUN_ATTEMPTS:
        return dict(current, retried=False, report="")
    helper = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "release_ci_retry.py"), str(current["run_id"]), key(sha), sha,
         str(attempt - 1)],
        cwd=ROOT, env=dict(os.environ, GH_REPO=repository), text=True, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL)
    report = "\n".join(line for line in helper.stdout.splitlines() if line.startswith("release_ci_"))
    if helper.returncode != 0:
        # Someone else may have started the same retry a moment earlier.
        current = state(repository, sha)
        return dict(current, retried=current["state"] == "running", report=report)
    return dict(current, state="running", retried=True, report=report)


def watch(repository: str, sha: str, *, appear_seconds: int = 600, poll_seconds: int = 60,
          sleep=time.sleep, clock=time.monotonic) -> dict:
    """Follow the full check of `sha` to its end and return the final state.

    Jobs that GitHub lost are started again on the way; everything else that
    fails ends the watch as failed.
    """
    started = clock()
    while True:
        current = state(repository, sha)
        if current["state"] == "passed":
            return current
        if current["state"] == "failed":
            retry = retry_infrastructure(repository, sha)
            if retry.get("report"):
                print(retry["report"], flush=True)
            if not retry["retried"]:
                return current
        elif current["state"] == "absent" and clock() - started > appear_seconds:
            return current
        sleep(poll_seconds)


def validate_evidence(evidence: object, sha: str) -> None:
    require(isinstance(evidence, dict), "the full-check evidence is not a JSON object")
    spec = importlib.util.spec_from_file_location("ci_evidence", ROOT / "scripts" / "validate-ci-evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    errors = module.validate(evidence)
    require(not errors, "the full-check evidence is invalid: " + "; ".join(errors))
    require(evidence.get("candidate_id") == key(sha), "the evidence belongs to another key")
    require(evidence.get("requested_sha") == sha, "the evidence belongs to another commit")
    require(evidence.get("lane") == "full" and evidence.get("authoritative_full") is True,
            "the evidence is not an authoritative full check")
    require(evidence.get("run_id", "").startswith("github-full-"), "the evidence names no GitHub run")


def fetch(repository: str, sha: str) -> tuple[bytes, dict]:
    """Download the evidence of the passing full check of `sha`; refuse anything else."""
    current = state(repository, sha)
    require(current["state"] == "passed", f"the full check of {sha[:12]} is {current['state']}, not passed")
    with tempfile.TemporaryDirectory(prefix="graf-sha-proof-") as work:
        try:
            subprocess.run(["gh", "run", "download", str(current["run_id"]), "--repo", repository,
                            "--name", f"graf-full-ci-{key(sha)}", "--dir", work],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.CalledProcessError:
            raise ProofError("the full-check evidence could not be downloaded") from None
        files = list(Path(work).rglob(f"authoritative-{key(sha)}.json"))
        require(len(files) == 1, "the full-check artifact does not hold exactly one evidence file")
        raw = files[0].read_bytes()
    require(len(raw) <= 1024 ** 2, "the full-check evidence is too large")
    evidence = json.loads(raw)
    validate_evidence(evidence, sha)
    require(evidence["run_id"] == f"github-full-{current['run_id']}", "the evidence names another run")
    return raw, current


def verify(repository: str, sha: str, evidence_path: Path) -> dict:
    """Confirm that a local evidence file is byte-for-byte the proof GitHub holds."""
    raw, current = fetch(repository, sha)
    require(evidence_path.is_file() and evidence_path.read_bytes() == raw,
            "the local evidence differs from the GitHub full-check artifact")
    return dict(current, digest="sha256:" + hashlib.sha256(raw).hexdigest())


def repository_from_origin() -> str:
    url = subprocess.check_output(["git", "remote", "get-url", "origin"], text=True).strip()
    match = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", url)
    require(match is not None, "origin is not a GitHub repository")
    return f"{match.group(1)}/{match.group(2)}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "fetch", "verify", "retry", "watch"))
    parser.add_argument("--sha", required=True)
    parser.add_argument("--repository")
    parser.add_argument("--output", type=Path, help="fetch: where to write the evidence")
    parser.add_argument("--evidence", type=Path, help="verify: the local evidence file")
    args = parser.parse_args()
    try:
        repository = args.repository or repository_from_origin()
        sha = args.sha.lower()
        if args.action == "status":
            print(json.dumps(state(repository, sha), sort_keys=True))
        elif args.action == "retry":
            print(json.dumps(retry_infrastructure(repository, sha), sort_keys=True))
        elif args.action == "watch":
            final = watch(repository, sha)
            print(json.dumps(final, sort_keys=True))
            if final["state"] != "passed":
                print(f"sha-proof: the full check of {sha[:12]} is {final['state']}: {final.get('url', 'no run')}",
                      file=sys.stderr)
                return 1
        elif args.action == "fetch":
            require(args.output is not None, "--output is required")
            raw, current = fetch(repository, sha)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes(raw)
            print(json.dumps(dict(current, output=str(args.output),
                                  digest="sha256:" + hashlib.sha256(raw).hexdigest()), sort_keys=True))
        else:
            require(args.evidence is not None, "--evidence is required")
            print(json.dumps(verify(repository, sha, args.evidence), sort_keys=True))
    except (ProofError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"sha-proof: ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
