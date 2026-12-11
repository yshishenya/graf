"""Track confirmed flaky tests without ever unblocking them.

A record moves open -> fixing -> verifying -> observed. A failure always resets
the consecutive-success counter; closing requires a recorded cause and at least
fifty consecutive passes. The register never changes test selection or gate
state; it is operator evidence, not an exemption.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
import re
import secrets
import sys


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
        return {"schema_version": 1, "tests": {}}
    except (OSError, ValueError) as exc:
        raise Refused("register_unreadable") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "tests"}:
        raise Refused("register_invalid")
    if data["schema_version"] != 1 or not isinstance(data["tests"], dict):
        raise Refused("register_invalid")
    return data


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


def safe_test(value):
    if not isinstance(value, str) or not TEST_ID.fullmatch(value):
        raise Refused("test_id_invalid")
    return value


def record(data, test, owner, due, cause):
    safe_test(test)
    if not isinstance(owner, str) or not OWNER.fullmatch(owner):
        raise Refused("owner_invalid")
    try:
        datetime.date.fromisoformat(due)
    except (TypeError, ValueError) as exc:
        raise Refused("due_invalid") from exc
    if not isinstance(cause, str) or not cause.strip():
        raise Refused("cause_invalid")
    entry = data["tests"].get(test)
    if entry is None:
        entry = {"state": "open", "consecutive_successes": 0, "failures": 0}
        data["tests"][test] = entry
    entry.update(owner=owner, due=due, cause=cause.strip())
    return entry


def succeed(data, test):
    entry = data["tests"].get(safe_test(test))
    if entry is None:
        raise Refused("test_unknown")
    if entry["state"] == "open":
        entry["state"] = "fixing"
    entry["consecutive_successes"] += 1
    if entry["consecutive_successes"] >= REQUIRED_SUCCESSES and entry["state"] == "fixing":
        entry["state"] = "verifying"
    return entry


def fail(data, test):
    entry = data["tests"].get(safe_test(test))
    if entry is None:
        raise Refused("test_unknown")
    entry["consecutive_successes"] = 0
    entry["failures"] += 1
    entry["state"] = "fixing"
    return entry


def observe(data, test):
    entry = data["tests"].get(safe_test(test))
    if entry is None:
        raise Refused("test_unknown")
    if entry["state"] != "verifying" or entry["consecutive_successes"] < REQUIRED_SUCCESSES:
        raise Refused("evidence_insufficient")
    if not entry.get("cause"):
        raise Refused("cause_missing")
    entry["state"] = "observed"
    return entry


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--register", type=Path, default=Path(".dev/release/flaky-tests.json"))
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add")
    add.add_argument("--test", required=True)
    add.add_argument("--owner", required=True)
    add.add_argument("--due", required=True)
    add.add_argument("--cause", required=True)
    for name in ("success", "failure", "observe"):
        step = sub.add_parser(name)
        step.add_argument("--test", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = load(args.register)
        if args.command == "add":
            entry = record(data, args.test, args.owner, args.due, args.cause)
        elif args.command == "success":
            entry = succeed(data, args.test)
        elif args.command == "failure":
            entry = fail(data, args.test)
        elif args.command == "observe":
            entry = observe(data, args.test)
        else:
            rows = data["tests"]
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, sort_keys=True))
            else:
                for test in sorted(rows):
                    row = rows[test]
                    print(f"flaky_test={test} state={row['state']}"
                          f" successes={row['consecutive_successes']} due={row.get('due')}")
            return 0
        persist(args.register, data)
        print(f"flaky_test={safe_test(args.test)} state={entry['state']}"
              f" successes={entry['consecutive_successes']}")
        return 0
    except Refused as exc:
        print(f"flaky_register: refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
