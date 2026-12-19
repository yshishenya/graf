"""Offline fake for the release-driver integration test; never calls GitHub."""

import json
import os
import re
import sys
import time
from pathlib import Path

args = sys.argv[1:]
work = Path(os.environ["FIXTURE"])
sha = os.environ["FIXTURE_SHA"]
scenario = os.environ["SCENARIO"]
run, candidate = 12345, "rc-fixture"
with (work / "calls").open("a") as log:
    print(json.dumps(args), file=log)
state = work / "attempt"
attempt = int(state.read_text()) if state.exists() else 1


def unsupported():
    raise SystemExit(f"unexpected fixture request: {args}")


def output(value):
    print(json.dumps(value))


def option(*names):
    return next(args[args.index(s) + 1] for s in names if s in args)


names = [
    "reserve candidate",
    "Ubuntu static and governance full",
    "Ubuntu postgres strict",
    "Ubuntu postgres performance",
    *(f"Ubuntu postgres parallel shard ({i})" for i in range(12)),
    "macOS Swift full",
    "aggregate authoritative Full CI",
]


def jobs():
    result = []
    for i, name in enumerate(names):
        conclusion, steps = "success", []
        if name == "macOS Swift full":
            conclusion = "failure" if scenario == "product" else "cancelled"
        if name == "Ubuntu postgres parallel shard (3)" and scenario == "mixed":
            conclusion = "failure"
        if name == "aggregate authoritative Full CI":
            conclusion = "failure"
            steps = [
                {"name": n, "status": "completed", "number": j, "conclusion": c}
                for j, (n, c) in enumerate(
                    [
                        ("Set up job", "success"),
                        ("Require all component jobs to pass", "failure"),
                        ("Checkout exact candidate SHA", "skipped"),
                        ("Download component results", "skipped"),
                        (
                            "Validate component results and emit authoritative evidence",
                            "skipped",
                        ),
                        ("Upload one authoritative evidence artifact", "skipped"),
                        ("Complete job", "success"),
                    ],
                    1,
                )
            ]
        result.append(
            {
                "id": 100 * attempt + i,
                "head_sha": sha,
                "run_id": run,
                "run_attempt": attempt,
                "name": name,
                "status": "completed",
                "conclusion": conclusion,
                "steps": steps,
            }
        )
    return result


def annotations(job_id):
    row = next(j for j in jobs() if j["id"] == job_id)
    msg = (
        "The job was not acquired by Runner of type hosted even after multiple attempts"
        if row["name"] == "macOS Swift full" and scenario != "product"
        else "Process completed with exit code 1."
    )
    return [{"annotation_level": "failure", "message": msg, "path": ".github", "title": ""}]


if args[:2] == ["release", "list"]:
    print("v2099.01.01.1")
elif args[:2] == ["release", "view"]:
    output({"isDraft": True, "targetCommitish": sha})
elif args == [
    "workflow",
    "run",
    "release-full.yml",
    "--ref",
    "master",
    "-f",
    f"candidate_id={candidate}",
    "-f",
    f"requested_sha={sha}",
]:
    state.write_text("1")
elif args[:2] == ["run", "list"]:
    print(run)
elif args == ["run", "watch", str(run), "--exit-status", "--interval", "60"]:
    print("FIXTURE_PRIVATE_OUTPUT", file=sys.stderr)
    if scenario == "interrupt":
        (work / "watching").touch()
        time.sleep(60)
    sys.exit(0 if scenario == "success" or (scenario == "infra_twice" and attempt == 3) else 17)
elif args == ["run", "rerun", str(run), "--failed"]:
    state.write_text(str(attempt + 1))
elif args[:3] == ["run", "download", str(run)]:
    directory = Path(option("-D", "--dir"))
    directory.mkdir(exist_ok=True)
    name = option("-n", "--name")
    if name == f"graf-full-ci-{candidate}":
        (directory / f"authoritative-{candidate}.json").write_text(json.dumps({"fixture": "authoritative"}))
    elif name == f"graf-full-lock-{candidate}":
        (directory / "graf-candidate-reservation.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "run_id": str(run),
                    "candidate_id": ("rc-other" if scenario == "wrong_candidate" else candidate),
                    "requested_sha": sha,
                    "status": "reserved",
                }
            )
        )
    else:
        unsupported()
elif args[:1] == ["api"]:
    endpoint = next(a for a in args[1:] if a.startswith("repos/")).split("?")[0]
    prefix = "repos/{owner}/{repo}"
    if endpoint == f"{prefix}/actions/runs/{run}":
        status = "in_progress" if scenario == "in_progress" else "completed"
        output(
            {
                "id": run,
                "head_sha": sha,
                "run_attempt": attempt,
                "path": ".github/workflows/release-full.yml",
                "event": "workflow_dispatch",
                "status": status,
                "conclusion": "failure" if status == "completed" else None,
            }
        )
    elif endpoint == f"{prefix}/actions/runs/{run}/attempts/{attempt}/jobs":
        output([{"total_count": len(names), "jobs": jobs()}])
    elif match := re.fullmatch(re.escape(prefix) + r"/check-runs/(\d+)(/annotations)?", endpoint):
        j = int(match[1])
        ann = annotations(j)
        if match[2]:
            if scenario == "unreadable":
                sys.exit(1)
            output([ann])
        else:
            output({"id": j, "head_sha": sha, "output": {"annotations_count": len(ann)}})
    else:
        unsupported()
else:
    unsupported()
