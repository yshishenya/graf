#!/usr/bin/env python3
"""Fail-closed contract check for the release-only GitHub Full CI workflow."""

from __future__ import annotations

import argparse
import re
import tempfile
from pathlib import Path

FORBIDDEN = (
    "cd-remote.sh",
    "gh release",
    "git push",
    "git reset --hard",
    "ci-local.sh --full",
    "continue-on-error: true",
)

SERVER_JOBS = ("server-static", "server-phases", "server-parallel")
SHARD_COUNT = 8
RESULT_FILES = (
    "server-static-result.json",
    "server-phases-result.json",
    "server-shard-0-result.json",
    "server-shard-1-result.json",
    "server-shard-2-result.json",
    "server-shard-3-result.json",
    "server-shard-4-result.json",
    "server-shard-5-result.json",
    "server-shard-6-result.json",
    "server-shard-7-result.json",
    "macos-result.json",
)
COMPONENTS = {
    "server-static": "server-static",
    "server-phases": "server-phases",
    "server-parallel": "server-shard-${{ matrix.shard }}",
    "macos-full": "macos",
}
COLLECT = 'python3 scripts/full_component_attempts.py "$component_dir"'


def job_block(text: str, job: str) -> str:
    """Return one top-level job without its successors."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.rstrip() == f"  {job}:"), None)
    if start is None:
        return ""
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if re.fullmatch(r"  [A-Za-z0-9_.-]+:", lines[index].rstrip()):
            end = index
            break
    return "\n".join(lines[start:end])


def validate(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return [f"cannot read workflow: {exc}"]
    errors: list[str] = []
    # A shell line continuation must not hide one command from the checks.
    commands = re.sub(r"\\[ \t]*\n[ \t]*", " ", text)
    required = {
        "workflow name": r"(?m)^name:\s*release-full\s*$",
        "manual trigger": r"(?m)^\s*workflow_dispatch:\s*$",
        "candidate input": r"(?ms)candidate_id:.*?required:\s*true",
        "SHA input": r"(?ms)requested_sha:.*?required:\s*true",
        "read-only contents": r"(?ms)^permissions:\s*\n\s*contents:\s*read\s*$",
        "read-only actions": r"(?ms)^permissions:\s*\n\s*contents:\s*read\s*\n\s*actions:\s*read\s*$",
        "candidate concurrency": r"(?ms)^concurrency:\s*.*?group:.*inputs\.candidate_id",
        "no cancellation": r"(?m)^\s*cancel-in-progress:\s*false\s*$",
        "reservation job": r"(?ms)^\s*reserve:\s*\n.*?actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
        "artifact lookup": r"actions/artifacts",
        "server static job": r"(?ms)^\s*server-static:\s*\n.*?runs-on:\s*ubuntu-latest",
        "shard matrix": r"(?ms)^\s*server-parallel:\s*\n.*?matrix:\s*\n\s*shard:\s*\[\s*0\s*,\s*1\s*,\s*2\s*,\s*3\s*,\s*4\s*,\s*5\s*,\s*6\s*,\s*7\s*\]",
        "macOS job": r"(?ms)^\s*macos-full:\s*\n.*?runs-on:\s*macos-15",
        "aggregate job": r"(?ms)^\s*aggregate:\s*\n.*?needs:\s*\[?reserve.*?server-static.*?server-phases.*?server-parallel.*?macos-full",
        "exact checkout": r"ref:\s*\$\{\{\s*inputs\.requested_sha\s*\}\}",
        "postgres serial phases": r"run_local_postgres_tests\.sh\s+--focused\s+--partitioned\s+--phases\s+strict,performance",
        # Derived from SHARD_COUNT so the command and the checked count cannot drift.
        "postgres parallel shard": rf"run_local_postgres_tests\.sh\s+--focused\s+--partitioned\s+--phases\s+parallel\s+--shard\s+\$\{{\{{\s*matrix\.shard\s*\}}\}}/{SHARD_COUNT}",
        "release performance gate": r"GRAF_PERFORMANCE_GATE=required",
        "release worker count": r"GRAF_TEST_WORKERS=\d+\s+bash\s+apps/server/scripts/run_local_postgres_tests\.sh",
        "shard coverage upload": r"parallel-full-nodeids-\$\{\{\s*matrix\.shard\s*\}\}\.txt",
        # The coverage files are uploaded from test-timings/, so the evidence
        # step must read them from there; a flat path fails after a full run.
        "shard coverage evidence path": r'--artifact "parallel-full-nodeids-0=\$component_dir/test-timings/parallel-full-nodeids-0\.txt"',
        "shard slice evidence path": r'--artifact "shard-nodeids-0=\$component_dir/test-timings/shard-nodeids-0\.txt"',
        "postgres phase verification": r"scripts/verify_rls_hardening\.py",
        "macOS tests": r"bash\s+apps/macos/Scripts/run-swift-tests\.sh",
        "macOS arm64 assertion": r"uname\s+-m.*arm64",
        "contract validation": r"swift\s+run\s+--package-path\s+apps/macos\s+ContractValidation",
        "evidence producer": r"scripts/emit-ci-evidence\.py",
        "evidence validator": r"scripts/validate-ci-evidence\.py",
        "authoritative flag": r"--authoritative-full",
        "zero skipped gates": r"--skipped-gate(?:\s+)?(?:none|\[\])|[\"']?skipped_gates[\"']?\s*[:=]\s*\[\]",
        "component SHAs": r"--component-sha",
        "aggregate dependency": r"needs:\s*\[?reserve.*server-static.*server-phases.*server-parallel.*macos-full",
        "candidate collision guard": r"candidate_already_reserved",
    }
    for label, pattern in required.items():
        if not re.search(pattern, text if label not in ("postgres serial phases", "postgres parallel shard", "release performance gate", "release worker count") else commands):
            errors.append(f"missing workflow invariant: {label}")
    if re.search(r"(?m)^\s*pull_request\s*:", text):
        errors.append("release-full must not run on pull_request")
    for forbidden in FORBIDDEN:
        if forbidden in text:
            errors.append(f"forbidden workflow content: {forbidden}")
    if re.search(r"(?m)^\s*(contents|actions|checks|pull-requests):\s*write\s*$", text):
        errors.append("release-full permissions must remain read-only")
    if len(re.findall(r"actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", text)) < 4:
        errors.append("reserve and every component job must checkout exact SHA")
    for action, expected in {
        "checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
        "upload-artifact": "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
        "download-artifact": "9000827ccba6bdab643e8b6fd33ac0654aef8333",
    }.items():
        for actual in re.findall(rf"uses:\s*actions/{action}@([^\s#]+)", text):
            if actual != expected:
                errors.append(f"actions/{action} must use its reviewed Node24 commit")
    if "GRAF_CI_CANDIDATE_FILE" in text:
        errors.append("workflow must not depend on a local ignored candidate file")
    if "authoritative_full=true" not in text and "--authoritative-full" not in text:
        errors.append("aggregate must explicitly produce authoritative_full=true")
    blocks = {job: job_block(text, job) for job in (*SERVER_JOBS, "aggregate", "reserve", "macos-full")}
    for job in ("server-phases", "server-parallel"):
        if not re.search(r"(?m)^    runs-on:[ \t]*ubuntu-24\.04[ \t]*$", blocks[job]):
            errors.append(f"{job} must use ubuntu-24.04 for CI APT preparation")
    # A job-level env cannot use the runner context; only a step can.  GitHub
    # rejects the whole workflow with "Unrecognized named-value: 'runner'", so
    # the release cannot even be dispatched.  YAML validity does not catch it,
    # and this file deliberately avoids a YAML dependency.
    for match in re.finditer(r"(?m)^ {6}([A-Za-z_][A-Za-z0-9_]*):[ \t]*(.*runner\..*)$", text):
        errors.append(
            f"job-level env {match.group(1)} uses the runner context; move it to a step"
        )
    for job, block in blocks.items():
        if not block:
            errors.append(f"missing job: {job}")
    if "run_local_postgres_tests.sh" in blocks["server-static"]:
        errors.append("static job must not run PostgreSQL tests; they belong to the phase jobs")
    if "run_local_postgres_tests.sh" not in blocks["server-phases"]:
        errors.append("server-phases must run the partitioned serial phases")
    if "run_local_postgres_tests.sh" not in blocks["server-parallel"]:
        errors.append("server-parallel must run one parallel shard")
    if "--shard" not in blocks["server-parallel"]:
        errors.append("server-parallel must declare its shard")
    if f"shard: [{', '.join(str(index) for index in range(SHARD_COUNT))}]" not in blocks["server-parallel"]:
        errors.append(f"server-parallel must run exactly {SHARD_COUNT} shards")
    for index in range(SHARD_COUNT):
        if f"server-shard-{index}-result.json" not in text:
            errors.append(f"aggregate must expect the result file of shard {index}")
    for result in RESULT_FILES:
        if result not in blocks["aggregate"]:
            errors.append(f"aggregate must validate {result}")
    for job, part in COMPONENTS.items():
        platform, _, suffix = part.partition("-")
        name = "graf-full-component-" + platform + "-${{ needs.reserve.outputs.artifact_key }}-${{ github.run_id }}"
        if suffix:
            name += "-" + suffix
        for marker in (
            "name: " + name + "-attempt-${{ github.run_attempt }}",
            '"run_attempt": os.environ["GITHUB_RUN_ATTEMPT"]',
            '"candidate_id": os.environ["CANDIDATE_ID"]',
            f'"part": "{part}"',
        ):
            if marker not in blocks[job]:
                errors.append(f"{job} must bind component execution: {marker}")
    if "name: Ubuntu postgres parallel shard (${{ matrix.shard }})" not in blocks["server-parallel"]:
        errors.append("missing explicit shard index")
    if 'value["coverage"][filename] = hashlib.sha256' not in blocks["server-parallel"]:
        errors.append("missing shard coverage binding")
    aggregate = blocks["aggregate"]
    if ("actions/download-artifact" in aggregate or "merge-multiple:" in aggregate
            or 'GH_TOKEN: ${{ github.token }}' not in aggregate
            or not re.search(r"(?m)^ +" + re.escape(COLLECT) + r" *$", aggregate)
            or aggregate.find(COLLECT) > aggregate.find("scripts/emit-ci-evidence.py")):
        errors.append("aggregate must verify component attempts before emitting evidence")
    for index in range(SHARD_COUNT):
        for kind in ("parallel-full", "shard"):
            if f"$component_dir/test-timings/{kind}-nodeids-{index}.txt" not in aggregate:
                errors.append(f"missing shard coverage evidence for {index}")
    for job, block in blocks.items():
        match = re.search(r"(?m)^\s+timeout-minutes:\s*(\d+)\s*$", block)
        maximum = 90 if job == "server-phases" else 60
        if match is None:
            errors.append(f"job must declare a bounded timeout: {job}")
        elif not 1 <= int(match.group(1)) <= maximum:
            errors.append(f"job timeout must stay within {maximum} minutes: {job}")
    first_test = re.search(r"pytest\s|run_local_postgres_tests\.sh", commands)
    for command in (
        "PYTHONPATH=src uv run --extra dev ruff check .",
        "python3 -m compileall -q apps/server/src apps/server/tests apps/server/scripts",
    ):
        if commands.count(command) != 1 or first_test is None or commands.find(command) > first_test.start():
            errors.append(f"static command must run once before tests: {command}")
    return errors


def self_test() -> int:
    good = (Path(__file__).resolve().parents[1] / ".github/workflows/release-full.yml").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="graf-full-workflow-") as directory:
        path = Path(directory) / "workflow.yml"
        path.write_text(good, encoding="utf-8")
        errors = validate(path)
        assert errors == [], errors
        for job in ("server-phases", "server-parallel"):
            block = job_block(good, job)
            path.write_text(
                good.replace(block, block.replace("runs-on: ubuntu-24.04", "runs-on: ubuntu-latest")),
                encoding="utf-8",
            )
            assert any(job in item and "ubuntu-24.04" in item for item in validate(path))
        phases = job_block(good, "server-phases")
        path.write_text(
            good.replace(phases, re.sub(r"timeout-minutes: [0-9]+", "timeout-minutes: 90", phases)),
            encoding="utf-8",
        )
        assert validate(path) == []
        path.write_text(
            good.replace(phases, re.sub(r"timeout-minutes: [0-9]+", "timeout-minutes: 91", phases)),
            encoding="utf-8",
        )
        assert any("timeout" in item and "server-phases" in item for item in validate(path))
        static = job_block(good, "server-static")
        path.write_text(
            good.replace(static, re.sub(r"timeout-minutes: [0-9]+", "timeout-minutes: 61", static)),
            encoding="utf-8",
        )
        assert any("timeout" in item and "server-static" in item for item in validate(path))
        path.write_text(good.replace("runs-on: macos-15", "runs-on: macos-14"), encoding="utf-8")
        assert any("macOS job" in item for item in validate(path))
        path.write_text(good.replace("cancel-in-progress: false", "cancel-in-progress: true"), encoding="utf-8")
        assert any("no cancellation" in item for item in validate(path))
        path.write_text(good.replace("bash apps/macos/Scripts/run-swift-tests.sh", "echo tests"), encoding="utf-8")
        assert any("macOS tests" in item for item in validate(path))
        for marker, message in (
            (COLLECT, "component attempts"),
            ("-attempt-${{ github.run_attempt }}", "bind component"),
            ('"run_attempt": os.environ["GITHUB_RUN_ATTEMPT"]', "bind component"),
            ("Ubuntu postgres parallel shard (${{ matrix.shard }})", "explicit shard"),
            ('$component_dir/test-timings/shard-nodeids-7.txt', "shard coverage"),
            ('value["coverage"][filename] = hashlib.sha256', "shard coverage"),
        ):
            path.write_text(good.replace(marker, "missing", 1), encoding="utf-8")
            assert any(message in item for item in validate(path)), marker
        path.write_text(
            good.replace(static, static + "\n          bash apps/server/scripts/run_local_postgres_tests.sh --full"),
            encoding="utf-8",
        )
        assert any("static job must not run PostgreSQL tests" in item for item in validate(path))
        path.write_text(
            good.replace(f"--shard ${{{{ matrix.shard }}}}/{SHARD_COUNT}", f"--shard ${{{{ matrix.shard }}}}/{SHARD_COUNT + 1}"),
            encoding="utf-8",
        )
        assert any("postgres parallel shard" in item for item in validate(path))
    print("full-ci-workflow self-test: OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workflow", type=Path, nargs="?", default=Path(".github/workflows/release-full.yml"))
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    errors = validate(args.workflow)
    if errors:
        for error in errors:
            print(f"full-ci-workflow: ERROR: {error}")
        return 1
    print("full-ci-workflow: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
