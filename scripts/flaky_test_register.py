"""Track confirmed flaky tests without ever unblocking them.

A record moves open -> fixing -> verifying -> observed. A failure always resets
the consecutive-success counter; closing requires a recorded cause and at least
fifty consecutive passes. The register never changes test selection or gate
state; it is operator evidence, not an exemption.

Bind add to --sha (the fix) and --environment/--inputs (SHA-256).
Use the original node ID for --test and its safe form from list in receipts.
Submit results in execution order via success --evidence <json>. Each receipt
identifies test, sha, environment, inputs, and execution_id (SHA-256 of a
stable runner execution identity). Only result=passed, executed=true,
retries=0 and assertions_preserved=true advance the series.
"""

from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import sys


sys.path.insert(0, str(Path(__file__).resolve().parent))
import full_failure_report as report  # noqa: E402
from release_ci_retry import integer  # noqa: E402


PROFILE = ("sha", "environment", "inputs")
STATES = {"open", "fixing", "verifying", "observed"}
TEST_ID = re.compile(r"[A-Za-z0-9_.:\[\] /=+@-]{1,300}")
OWNER = re.compile(r"[^\s][^\n]{0,80}")
REQUIRED_SUCCESSES = 50


class Refused(Exception):
    """A closed reason; the register never prints the record's contents."""


def load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": 2, "tests": {}}
    except (OSError, ValueError) as exc:
        raise Refused("register_unreadable") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "tests"}:
        raise Refused("register_invalid")
    version = data["schema_version"]
    if not integer(version) or version not in (1, 2) or not isinstance(data["tests"], dict):
        raise Refused("register_invalid")
    tests = {}
    for test, entry in data["tests"].items():
        key = safe_test(test, stored=version == 2)
        if key in tests or not isinstance(entry, dict):
            raise Refused("register_invalid")
        if version == 1:
            # Legacy counts are unbound. Retain ownership and failure history only.
            entry = {field: entry.get(field) for field in ("owner", "due", "cause", "failures")}
            entry.update(state="open", consecutive_successes=0, execution_ids=[], series_start=0)
        validate_entry(entry)
        tests[key] = entry
    return {"schema_version": 2, "tests": tests}


def persist(path, data):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name("." + target.name + "." + secrets.token_hex(8) + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(temp, target)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def safe_test(value, *, stored=False):
    if stored:
        if isinstance(value, str) and len(value) <= 375 and report.safe_test(value, stored=True) == value:
            return value
        raise Refused("test_id_invalid")
    if not isinstance(value, str) or not TEST_ID.fullmatch(value):
        raise Refused("test_id_invalid")
    return report.safe_test(value)


def validate_metadata(owner, due, cause):
    if not isinstance(owner, str) or not OWNER.fullmatch(owner):
        raise Refused("owner_invalid")
    try:
        datetime.date.fromisoformat(due)
    except (TypeError, ValueError) as exc:
        raise Refused("due_invalid") from exc
    if not isinstance(cause, str) or not cause.strip():
        raise Refused("cause_invalid")


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def validate_profile(sha, environment, inputs):
    if not (isinstance(sha, str) and re.fullmatch("[0-9a-f]{40}", sha)
            and digest(environment) and digest(inputs)):
        raise Refused("profile_invalid")


def validate_entry(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get("state"), str) or entry["state"] not in STATES:
        raise Refused("register_invalid")
    validate_metadata(entry.get("owner"), entry.get("due"), entry.get("cause"))
    count = entry.get("consecutive_successes")
    failures = entry.get("failures")
    if not integer(count, 0) or not integer(failures, 0):
        raise Refused("register_invalid")
    ids = entry.get("execution_ids")
    start = entry.get("series_start")
    if (not isinstance(ids, list) or not all(digest(item) for item in ids)
            or len(set(ids)) != len(ids) or not integer(start, 0) or count != len(ids) - start):
        raise Refused("register_invalid")
    if count or any(entry.get(key) is not None for key in PROFILE):
        validate_profile(*(entry.get(key) for key in PROFILE))
    if (entry["state"] in ("verifying", "observed")) != (count >= REQUIRED_SUCCESSES):
        raise Refused("register_invalid")


def record(data, test, owner, due, cause, *, sha=None, environment=None, inputs=None):
    test = safe_test(test)
    validate_metadata(owner, due, cause)
    if any(value is not None for value in (sha, environment, inputs)):
        validate_profile(sha, environment, inputs)
    entry = data["tests"].setdefault(test, {"failures": 0, "execution_ids": []})
    binding = dict(sha=sha, environment=environment, inputs=inputs, cause=cause.strip())
    if any(entry.get(key) != value for key, value in binding.items()):
        # Keep prior IDs so a reset cannot turn old executions into new evidence.
        entry.update(binding, state="open", consecutive_successes=0, series_start=len(entry["execution_ids"]))
    entry.update(owner=owner, due=due)
    return entry


def lookup(data, test):
    entry = data["tests"].get(safe_test(test))
    if entry is None:
        raise Refused("test_unknown")
    return entry


def succeed(data, test, evidence):
    entry = lookup(data, test)
    if not entry.get("sha") or not isinstance(evidence, dict):
        raise Refused("evidence_insufficient")
    if evidence.get("test") != safe_test(test) or any(
        evidence.get(key) != entry[key] for key in PROFILE
    ):
        raise Refused("execution_mismatch")
    execution_id = evidence.get("execution_id")
    if not digest(execution_id) or execution_id in entry["execution_ids"]:
        raise Refused("execution_invalid_or_duplicate")
    entry["execution_ids"].append(execution_id)
    retries = evidence.get("retries")
    if (evidence.get("result") != "passed" or evidence.get("executed") is not True
            or not integer(retries, 0) or retries != 0 or evidence.get("assertions_preserved") is not True):
        return fail(data, test)
    entry["consecutive_successes"] += 1
    if entry["state"] != "observed":
        entry["state"] = "verifying" if entry["consecutive_successes"] >= REQUIRED_SUCCESSES else "fixing"
    return entry


def fail(data, test):
    entry = lookup(data, test)
    entry.update(consecutive_successes=0, series_start=len(entry["execution_ids"]),
                 failures=entry["failures"] + 1, state="fixing")
    return entry


def observe(data, test):
    entry = lookup(data, test)
    validate_entry(entry)
    if entry["state"] != "verifying":
        raise Refused("evidence_insufficient")
    entry["state"] = "observed"
    return entry


def update(args):
    data = load(args.register)
    if args.command == "add":
        entry = record(data, args.test, args.owner, args.due, args.cause,
                       sha=args.sha, environment=args.environment, inputs=args.inputs)
    elif args.command == "success":
        if args.evidence is None:
            raise Refused("evidence_required")
        try:
            evidence = json.loads(args.evidence.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise Refused("evidence_unreadable") from exc
        entry = succeed(data, args.test, evidence)
    elif args.command == "failure":
        entry = fail(data, args.test)
    else:
        entry = observe(data, args.test)
    persist(args.register, data)
    if args.command == "success" and not entry["consecutive_successes"]:
        raise Refused("series_interrupted")
    return entry


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", type=Path, default=Path(".dev/release/flaky-tests.json"))
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add")
    add.add_argument("--test", required=True)
    add.add_argument("--owner", required=True)
    add.add_argument("--due", required=True)
    add.add_argument("--cause", required=True)
    for field in PROFILE:
        add.add_argument("--" + field)
    for name in ("success", "failure", "observe"):
        step = sub.add_parser(name)
        step.add_argument("--test", required=True)
        if name == "success":
            step.add_argument("--evidence", type=Path, help="JSON receipt for one execution")
    listing = sub.add_parser("list")
    listing.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            rows = load(args.register)["tests"]
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, sort_keys=True))
            else:
                for test in sorted(rows):
                    row = rows[test]
                    print(f"flaky_test={test} state={row['state']}"
                          f" successes={row['consecutive_successes']} due={row.get('due')}")
            return 0
        args.register.parent.mkdir(parents=True, exist_ok=True)
        # The data file is atomically replaced, so lock a stable sibling.
        with args.register.with_name(args.register.name + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            entry = update(args)
        print(f"flaky_test={safe_test(args.test)} state={entry['state']}"
              f" successes={entry['consecutive_successes']}")
        return 0
    except OSError:
        print("flaky_register: refused: register_unavailable", file=sys.stderr)
        return 1
    except Refused as exc:
        print(f"flaky_register: refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
