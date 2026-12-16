"""Record typed release-driver events locally; never ingest command output."""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
import re
import secrets
import stat
import sys
import time


STEPS = {"prep", "train", "ci", "decide", "images", "app-attach", "ready", "deploy", "publish"}
COMPLETIONS = STEPS | {
    "prep:sync",
    "prep:merge",
    "images:prepare",
    "app-attach:draft",
    "ready:record",
    "deploy:ready",
    "deploy:dry-run",
    "deploy:execute",
    "publish:draft-check",
    "publish:app-attach",
    "publish:appcast",
}
ARITY = {
    "start": 0,
    "step-start": 1,
    "step-done": 1,
    "ci-start": 2,
    "ci-end": 1,
    "ci-job": 3,
    "ci-decision": 2,
    "deploy-source": 1,
    "deploy-step": 2,
    "finish": 2,
}
# Closed list of typed deployment substeps. The journal never stores raw
# deployment output, only these names and integer seconds.
DEPLOY_STEPS = {
    "release_images_prepare",
    "backup",
    "migration",
    "runtime_up",
    "production_smoke",
    "post_deploy_prepare",
    "public_health",
    "final_temporal_readiness",
    "post_deploy_verify",
    "deploy_total",
}
DEPLOY_MAX_SECONDS = 86400


def require(condition):
    if not condition:
        raise ValueError("invalid release timing event or history")


def uint(value, minimum=0, maximum=None):
    require(re.fullmatch(r"[0-9]+", value))
    n = int(value)
    require(n >= minimum and (maximum is None or n <= maximum))
    return n


def measurement(now):
    return {"started_at": now, "finished_at": None, "duration_seconds": None, "status": "running"}


def close(row, now, status):
    require(row["finished_at"] is None)
    row.update(finished_at=now, duration_seconds=max(0, now - row["started_at"]), status=status)


def step_line(step):
    return f"release_step={step['name']} duration_seconds={step['duration_seconds']} status={step['status']}"


def apply(data, key, event, args, now):
    invocations = data["invocations"]
    inv = next((row for row in invocations if row["id"] == key), None)
    if event == "start":
        require(inv is None)
        invocations.append(
            {
                "id": key,
                "started_at": now,
                "finished_at": None,
                "exit_code": None,
                "outcome": None,
                "steps": [],
                "ci": {"run_id": None, "attempts": 0, "reruns": 0, "attempt_timings": []},
            }
        )
        return [f"release_driver=start version={data['version']} started_at={now}"]

    require(inv is not None and inv["finished_at"] is None)
    steps = inv["steps"]
    ci = inv["ci"]
    timings = ci["attempt_timings"]
    attempt = timings[-1] if timings else None
    if event == "step-start":
        (name,) = args
        require(name in STEPS)
        steps.append({"name": name, **measurement(now)})
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        return [f"release_step={name} started_at={stamp}"]
    if event == "step-done":
        (name,) = args
        require(name in COMPLETIONS)
        # A publish parent and child start with the same name. The driver's
        # more specific completion name belongs to the last unclosed frame.
        step = next((row for row in reversed(steps) if row["finished_at"] is None), None)
        require(step is not None and step["name"] == name.partition(":")[0])
        step["name"] = name
        close(step, now, "done")
        return [step_line(step)]
    if event == "ci-start":
        run, number = (uint(arg, 1) for arg in args)
        require(number == ci["attempts"] + 1 and ci["run_id"] in (None, run))
        require(attempt is None or (attempt["decision"] and attempt["decision"]["action"] == "started"))
        timings.append(
            {"attempt": number, **measurement(now), "watch_exit": None, "jobs": [], "decision": None}
        )
        ci.update(run_id=run, attempts=number)
        return [f"release_ci_attempt={number} run_id={run} started_at={now}"]
    if event == "ci-end":
        code = uint(args[0], maximum=255)
        require(attempt is not None)
        close(attempt, now, "failed" if code else "done")
        attempt["watch_exit"] = code
        return [
            f"release_ci_attempt={attempt['attempt']} watch_exit={code} duration_seconds={attempt['duration_seconds']}"
        ]
    if event in ("ci-job", "ci-decision"):
        # The caller supplies classifier codes, never annotation text or job names.
        reason = args[-1]
        require(re.fullmatch(r"[a-z_]+", reason))
        require(attempt is not None and attempt["watch_exit"] and attempt["decision"] is None)
        if event == "ci-job":
            job_id, role = uint(args[0], 1), args[1]
            require(role in {"infrastructure", "derived", "unexplained"})
            attempt["jobs"].append({"job_id": job_id, "role": role, "reason": reason})
            return [f"release_ci_job={job_id} role={role} reason={reason}"]
        action = args[0]
        require(action in {"started", "declined"})
        attempt["decision"] = {"action": action, "reason": reason}
        if action == "started":
            ci["reruns"] += 1
            return [
                f"release_ci_rerun=started reason={reason} attempt={attempt['attempt'] + 1} reruns={ci['reruns']}/2"
            ]
        return [f"release_ci_rerun=declined reason={reason}"]

    if event in ("deploy-source", "deploy-step"):
        # Optional per-invocation collection; older journals simply lack it.
        deploy = inv.get("deploy")
        if deploy is None:
            deploy = {"source": None, "steps": []}
            inv["deploy"] = deploy
        if event == "deploy-source":
            (source,) = args
            require(source in {"build", "cache"} and deploy["source"] is None)
            deploy["source"] = source
            return [f"release_image_source={source}"]
        name, seconds = args
        require(name in DEPLOY_STEPS)
        require(not any(row["name"] == name for row in deploy["steps"]))
        seconds = uint(seconds, maximum=DEPLOY_MAX_SECONDS)
        deploy["steps"].append({"name": name, "seconds": seconds})
        return [f"release_deploy_step={name} duration_seconds={seconds}"]

    # finish: the driver's original exit code is authoritative. An interrupted
    # watch has no watch_exit; don't invent one or overwrite an earlier ci-end.
    code, outcome = uint(args[0], maximum=255), args[1]
    require(outcome in {"pass", "stopped", "failed"})
    outcome = "failed" if code else outcome
    status = "failed" if outcome == "failed" else "done"
    lines = []
    if attempt is not None and attempt["finished_at"] is None:
        close(attempt, now, "failed")
        lines.append(
            f"release_ci_attempt={attempt['attempt']} status=interrupted duration_seconds={attempt['duration_seconds']}"
        )
    for step in reversed(steps):
        if step["finished_at"] is None:
            close(step, now, status)
            lines.append(step_line(step))
    inv.update(finished_at=now, exit_code=code, outcome=outcome)
    after = " after=" + steps[-1]["name"].partition(":")[0] if outcome == "stopped" and steps else ""
    elapsed = max(0, now - inv["started_at"])
    lines.append(
        f"release_result={outcome}{after} version={data['version']} total_duration_seconds={elapsed} exit_code={code}"
    )
    return lines


@contextmanager
def directory(name, parent=None):
    try:
        os.mkdir(name, mode=0o700, dir_fd=parent)
    except FileExistsError:
        pass
    fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def open_in(folder, name, flags):
    # On macOS, concurrent openat(O_CREAT) of one new name can fail with a
    # spurious ENOENT while another writer is creating it. The directory is
    # already open, so retry a few times; a creating open that still fails is
    # a real error. Symlink and ownership checks stay unchanged.
    attempts = 16 if flags & os.O_CREAT else 1
    for attempt in range(1, attempts + 1):
        try:
            return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
        except FileNotFoundError:
            if attempt == attempts:
                raise


@contextmanager
def regular(folder, name, flags):
    fd = open_in(folder, name, flags)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.geteuid())
        yield fd
    finally:
        os.close(fd)


def unique_fields(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def natural(n):
    return isinstance(n, int) and not isinstance(n, bool) and n >= 0


def valid_measurement(row, inv):
    start, end = row["started_at"], row["finished_at"]
    require(natural(start))
    if end is None:
        require(inv["finished_at"] is None and row["duration_seconds"] is None and row["status"] == "running")
    else:
        require(natural(end) and row["status"] in {"done", "failed"})
        require(natural(row["duration_seconds"]) and row["duration_seconds"] == max(0, end - start))


def validate_history(data, version):
    # Do not normalize a damaged document or use unvalidated old fields to
    # produce new log messages. Unknown layouts belong to another writer.
    require(set(data) == {"version", "invocations"} and data["version"] == version)
    require(isinstance(data["invocations"], list))
    seen = set()
    base = {"id", "started_at", "finished_at", "outcome", "exit_code", "steps", "ci"}
    for inv in data["invocations"]:
        require(set(inv) in (base, base | {"deploy"}))
        require(re.fullmatch(r"[0-9]+-[0-9]+", inv["id"]) and inv["id"] not in seen)
        seen.add(inv["id"])
        require(natural(inv["started_at"]) and isinstance(inv["steps"], list))
        if inv["finished_at"] is None:
            require(inv["exit_code"] is None and inv["outcome"] is None)
        else:
            require(natural(inv["finished_at"]) and natural(inv["exit_code"]) and inv["exit_code"] <= 255)
            require(
                inv["outcome"] in {"pass", "stopped", "failed"}
                and (not inv["exit_code"] or inv["outcome"] == "failed")
            )
        if "deploy" in inv:
            deploy = inv["deploy"]
            require(set(deploy) == {"source", "steps"} and isinstance(deploy["steps"], list))
            require(deploy["source"] in {None, "build", "cache"})
            names = set()
            for row in deploy["steps"]:
                require(set(row) == {"name", "seconds"})
                require(
                    row["name"] in DEPLOY_STEPS
                    and row["name"] not in names
                    and natural(row["seconds"])
                    and row["seconds"] <= DEPLOY_MAX_SECONDS
                )
                names.add(row["name"])
        fields = {"started_at", "finished_at", "duration_seconds", "status"}
        for step in inv["steps"]:
            require(set(step) == fields | {"name"} and step["name"] in COMPLETIONS)
            valid_measurement(step, inv)
        ci = inv["ci"]
        require(set(ci) == {"run_id", "attempts", "reruns", "attempt_timings"})
        timings = ci["attempt_timings"]
        require(isinstance(timings, list) and natural(ci["attempts"]) and ci["attempts"] == len(timings))
        require((natural(ci["run_id"]) and ci["run_id"] > 0) if timings else ci["run_id"] is None)
        reruns = 0
        for n, row in enumerate(timings, 1):
            require(set(row) == fields | {"attempt", "jobs", "decision", "watch_exit"})
            require(natural(row["attempt"]) and row["attempt"] == n and isinstance(row["jobs"], list))
            valid_measurement(row, inv)
            code = row["watch_exit"]
            if code is None:
                require(row["status"] in {"running", "failed"})
            else:
                require(natural(code) and code <= 255 and row["status"] == ("failed" if code else "done"))
            for job in row["jobs"]:
                require(
                    code
                    and set(job) == {"job_id", "role", "reason"}
                    and natural(job["job_id"])
                    and job["job_id"] > 0
                )
                require(
                    job["role"] in {"infrastructure", "derived", "unexplained"}
                    and re.fullmatch(r"[a-z_]+", job["reason"])
                )
            decision = row["decision"]
            if decision is not None:
                require(
                    code
                    and set(decision) == {"action", "reason"}
                    and decision["action"] in {"started", "declined"}
                )
                require(re.fullmatch(r"[a-z_]+", decision["reason"]))
                reruns += decision["action"] == "started"
            require(n == len(timings) or (decision and decision["action"] == "started"))
        require(natural(ci["reruns"]) and ci["reruns"] == reruns)


def read_history(folder, name, version):
    try:
        with regular(folder, name, os.O_RDONLY) as fd, os.fdopen(
            fd, "r", encoding="utf-8", closefd=False
        ) as stream:
            data = json.load(stream, object_pairs_hook=unique_fields)
    except FileNotFoundError:
        return {"version": version, "invocations": []}
    validate_history(data, version)
    return data


def persist(folder, name, data):
    # All path operations, including the replacement, stay in the opened
    # directory even if a directory entry is swapped while we're recording.
    temp = ".timing-" + secrets.token_hex(16) + ".tmp"
    with regular(folder, temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL) as fd:
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", closefd=False) as stream:
                json.dump(data, stream, allow_nan=False, indent=2)
                stream.write("\n")
                stream.flush()
            os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
            # The caller flushes this descriptor after it has released the log lock.
            return os.dup(fd)
        finally:
            try:
                os.unlink(temp, dir_fd=folder)
            except FileNotFoundError:
                pass


def lock_log(fd):
    # A stalled recorder must not stall the release driver too.
    deadline = time.monotonic() + 2.0
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(0.05, remaining))


def main(argv):
    try:
        version, key, event, *args = argv
        require(re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+", version))
        require(re.fullmatch(r"[0-9]+-[0-9]+", key) and ARITY[event] == len(args))
        name = f"release-timing-{version}.json"
        pending = None
        try:
            with directory(".dev") as dev, directory("release", dev) as folder:
                # Lock the stable append-only log, NOT the JSON inode that is
                # replaced on each event. Keep both writes in one critical section.
                with regular(folder, f"driver-{version}.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT) as log:
                    lock_log(log)
                    os.fchmod(log, 0o600)
                    data = read_history(folder, name, version)
                    lines = apply(data, key, event, args, int(time.time()))
                    pending = persist(folder, name, data)
                    with os.fdopen(log, "a", encoding="ascii", closefd=False) as stream:
                        stream.writelines(f"{line} invocation={key}\n" for line in lines)
            # The flush to disk can take hundreds of milliseconds on a loaded runner. It runs
            # after the log lock is released, so one slow flush does not make the other
            # recorders wait out the 2 s lock limit; this call still returns only after it.
            os.fsync(pending)
        finally:
            if pending is not None:
                os.close(pending)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return 1  # No tracebacks or private data on stderr: the shell warns once.
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
