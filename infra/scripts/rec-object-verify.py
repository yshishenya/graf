#!/usr/bin/env python3
"""Private backup snapshot and full readback of a disposable MinIO bucket."""

import array
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import time
import unicodedata


def require(condition):
    if not condition:
        raise ValueError("object_restore_contract_mismatch")


def remaining(deadline):
    if time.monotonic() >= deadline:
        raise TimeoutError("object_restore_timeout")


def object_key(key):
    require(isinstance(key, str) and 0 < len(key.encode("utf-8")) <= 1024
            and "\0" not in key and unicodedata.normalize("NFC", key) == key
            and all(part not in {"", ".", ".."} for part in key.split("/")))
    return key


def identity(info):
    return [info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def private(info, directory):
    require(info.st_uid == os.geteuid()
            and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            and stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600)
            and (directory or info.st_nlink == 1))


def file_manifest(root, *, deadline):
    root = Path(root)
    require(root.is_absolute() and root.resolve(strict=True) == root)

    def visit(fd, prefix, *, read):
        remaining(deadline)
        before = os.fstat(fd)
        private(before, True)
        tree, files = {prefix: identity(before)}, []
        for name in sorted(os.listdir(fd)):
            key = object_key(prefix + name)
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            directory = stat.S_ISDIR(info.st_mode)
            private(info, directory)
            child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                            | (os.O_DIRECTORY if directory else 0), dir_fd=fd)
            try:
                require(identity(os.fstat(child)) == identity(info))
                if directory:
                    children, entries = visit(child, key + "/", read=read)
                    tree.update(children)
                    files.extend(entries)
                else:
                    tree[key] = identity(info)
                    if read:
                        digest, size = hashlib.sha256(), 0
                        while chunk := os.read(child, 1024 * 1024):
                            remaining(deadline)
                            size += len(chunk)
                            require(size <= info.st_size)
                            digest.update(chunk)
                        require(size == info.st_size)
                        files.append([key, size, digest.hexdigest()])
                require(identity(os.fstat(child)) == identity(info)
                        and identity(os.stat(name, dir_fd=fd, follow_symlinks=False)) == identity(info))
            finally:
                os.close(child)
        require(identity(os.fstat(fd)) == identity(before))
        return tree, files

    # Open each component relative to a held parent without following links.
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in root.parts[1:]:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        tree, files = visit(fd, "", read=True)
        current, _ = visit(fd, "", read=False)
        require(tree == current and identity(root.lstat()) == tree[""]
                and root.resolve(strict=True) == root)
        remaining(deadline)
        return {"version": 1, "files": sorted(files), "tree": tree}
    finally:
        os.close(fd)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def read_manifest(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        private(before, False)
        with os.fdopen(fd, "r", closefd=False) as stream:
            result = json.load(stream, object_pairs_hook=unique_object)
        require(identity(os.fstat(fd)) == identity(before))
    finally:
        os.close(fd)
    require(isinstance(result, dict) and set(result) == {"version", "files", "tree"}
            and type(result["version"]) is int and result["version"] == 1
            and isinstance(result["files"], list) and isinstance(result["tree"], dict))
    keys = []
    for row in result["files"]:
        require(isinstance(row, list) and len(row) == 3)
        key, size, digest = row
        object_key(key)
        require(type(size) is int and size >= 0 and isinstance(digest, str)
                and re.fullmatch(r"[0-9a-f]{64}", digest))
        keys.append(key)
    require(keys == sorted(set(keys)))
    return result


def verify(root, expected, client, bucket, *, deadline):
    from minio.error import S3Error

    source = file_manifest(root, deadline=deadline)
    # Bind mounts may report different device IDs; the host checks its own full identity.
    require(source["files"] == expected["files"])

    def configuration():
        remaining(deadline)
        require(client.get_bucket_versioning(bucket).status is None)
        try:
            require(client.get_bucket_lifecycle(bucket) is None)
        except S3Error as error:
            require(error.code == "NoSuchLifecycleConfiguration")
        try:
            client.get_object_lock_config(bucket)
        except S3Error as error:
            require(error.code == "ObjectLockConfigurationNotFoundError")
        else:
            require(False)
        remaining(deadline)

    def metadata(obj):
        remaining(deadline)
        key = object_key(obj.object_name)
        require(type(obj.size) is int and obj.size >= 0
                and isinstance(obj.etag, str) and bool(obj.etag)
                and obj.last_modified is not None and obj.last_modified.utcoffset() is not None
                and getattr(obj, "version_id", None) is None and not getattr(obj, "is_dir", False))
        return key, obj.size, obj.etag, obj.last_modified

    def listing():
        rows = sorted(metadata(obj) for obj in client.list_objects(bucket, recursive=True))
        require(len(rows) == len({row[0] for row in rows}))
        remaining(deadline)
        return rows

    configuration()
    before = listing()
    require([(key, size) for key, size, _, _ in before]
            == [(key, size) for key, size, _ in expected["files"]])
    rows = []
    for entry in before:
        key, expected_size, _, _ = entry
        initial = metadata(client.stat_object(bucket, key))
        # List timestamps have milliseconds; HEAD uses HTTP whole seconds.
        require(initial[:3] == entry[:3])
        response = client.get_object(bucket, key)
        try:
            digest, size = hashlib.sha256(), 0
            for chunk in response.stream(1024 * 1024, decode_content=False):
                remaining(deadline)
                require(isinstance(chunk, bytes))
                size += len(chunk)
                require(size <= expected_size)
                digest.update(chunk)
            require(size == expected_size)
            rows.append([key, size, digest.hexdigest()])
        finally:
            try:
                response.close()
            finally:
                response.release_conn()
        require(metadata(client.stat_object(bucket, key)) == initial)
    require(rows == expected["files"] and listing() == before)
    configuration()
    require(file_manifest(root, deadline=deadline) == source)
    remaining(deadline)
    return rows


def interrupted(number, frame):
    # selectors used by subprocess/HTTP may swallow InterruptedError as a syscall retry.
    raise RuntimeError("object_restore_interrupted")


def cleanup_deadline(*, join):
    cutoff = time.monotonic() + 60
    request = b"J" if join else b"A" + str(cutoff).encode("ascii")
    fd = int(os.environ["GRAF_RESTORE_CLEANUP_FD"])
    require(fd >= 3)
    with socket.socket(fileno=os.dup(fd)) as control:
        require(control.family == socket.AF_UNIX and control.type == socket.SOCK_DGRAM)
        control.setblocking(False)
        require(control.send(request) == len(request))
        remaining(cutoff)
        control.settimeout(cutoff - time.monotonic())
        response = control.recv(65)
        require(1 < len(response) <= 64 and response[:1] == request[:1])
        acknowledged = float(response[1:])
        require(math.isfinite(acknowledged) and acknowledged <= cutoff and (join or acknowledged == cutoff))
        remaining(acknowledged)
        if not join and os.environ.get("GRAF_RESTORE_READER_READY") == "1":
            control.setblocking(False)
            require(control.send(b"C") == 1)
    return acknowledged


def request_container(arguments):
    require(len(arguments) == 6)
    control_fd = int(os.environ["GRAF_RESTORE_CLEANUP_FD"])
    with socket.socket(fileno=os.dup(control_fd)) as control:
        config, peer = socket.socketpair()
        with config, peer:
            launched = False
            stop_requested = False

            def request_stop(number, frame):
                nonlocal stop_requested
                stop_requested = True
                if launched:
                    control.send(b"T")

            for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                signal.signal(number, request_stop)
            descriptors = array.array("i", [peer.fileno(), 9])
            if stop_requested:
                return 1
            require(control.sendmsg([b"L"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, descriptors)]) == 1)
            launched = True
            if stop_requested:
                control.send(b"T")
            config.settimeout(5)
            config.sendall(json.dumps([arguments, dict(os.environ)]).encode("utf-8") + b"\n")
        select.select([control], [], [])
        reply = control.recv(3)
        require(reply in (b"D\x00", b"D\x01"))
        return int(stop_requested or reply != b"D\x00")


def exec_container(configuration_fd):
    with socket.socket(fileno=configuration_fd) as config, config.makefile("rb") as stream:
        arguments, env = json.loads(stream.readline(1024 * 1024))
    require(isinstance(arguments, list) and len(arguments) == 6
            and all(isinstance(value, str) for value in arguments) and isinstance(env, dict))
    for name in ("GRAF_RESTORE_LOCK_FD", "GRAF_RESTORE_CLEANUP_FD"):
        env[name] = os.environ[name]
        os.set_inheritable(int(env[name]), True)
    env["GRAF_RESTORE_READER_READY"] = "1"
    os.execve(sys.executable, [sys.executable, __file__, "container", *arguments], env)


def container_readback(root, manifest, bucket, image, user, password, *, deadline, lock_fd):
    """Own one read-only SDK container; publish cleanup proof only after removal."""
    require(re.fullmatch(r"twobrain-rec-restore-rehearsal-[0-9a-f]{32}", bucket)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", image))
    manifest = Path(manifest)
    private(manifest.parent.stat(), True)
    require(manifest.is_absolute() and manifest.resolve(strict=True) == manifest)
    marker = Path(str(manifest) + ".cleanup")
    require(not marker.exists() and not marker.is_symlink())
    manifest_identity = identity(manifest.lstat())
    parent_identity = identity(manifest.parent.lstat())[:5]
    expected = read_manifest(manifest)
    name = "graf-rec-readback-" + bucket.rsplit("-", 1)[1]
    label = "org.2brain.graf.restore-readback"
    attempted = cli_unknown = stopped = False

    def command(args, until):
        nonlocal cli_unknown
        remaining(until)
        # Keep the deployment lock while this CLI can still change the restore targets.
        child = subprocess.Popen(
            ["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            pass_fds=(lock_fd,),
        )
        try:
            output, _ = child.communicate(timeout=max(0.001, until - time.monotonic()))
        except BaseException:
            cli_unknown = True
            try:
                child.kill()
            except ProcessLookupError:
                pass
            try:
                child.communicate(timeout=max(0.001, min(3, until - time.monotonic())))
                cli_unknown = False
            except subprocess.TimeoutExpired:
                pass
            raise
        require(child.returncode == 0)
        remaining(until)
        return output.decode("utf-8").strip()

    def owned(until):
        rows = json.loads(command(["container", "inspect", name], until))
        require(isinstance(rows, list) and len(rows) == 1)
        row = rows[0]
        require(row["Name"] == "/" + name and row["Image"] == image
                and row["Config"]["Labels"].get(label) == bucket
                and re.fullmatch(r"[0-9a-f]{64}", row["Id"]))
        return row

    try:
        require(file_manifest(root, deadline=deadline) == expected)
        mounts = []
        for source, target in ((root, "/source"), (manifest, "/manifest"),
                               (Path(__file__).resolve(), "/checker.py"),
                               (user, "/run/secrets/user"), (password, "/run/secrets/password")):
            source = Path(source)
            require(source.is_absolute() and source.resolve(strict=True) == source and "," not in str(source))
            if target.startswith("/run/secrets/"):
                fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    info = os.fstat(fd)
                    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0)
                finally:
                    os.close(fd)
            mounts.extend(["--mount", f"type=bind,source={source},destination={target},readonly"])
        attempted = True
        created = command(["create", "--pull", "never", "--name", name, "--label", f"{label}={bucket}",
                           "--network", "twobrain-rec-private", "--user", f"{os.geteuid()}:{os.getegid()}",
                           "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                           *mounts, "--entrypoint", "python", image,
                           "/checker.py", "verify", "/source", "/manifest", bucket], deadline)
        row = owned(deadline)
        require(created == row["Id"] and not row["State"]["Running"])
        output = command(["start", "--attach", row["Id"]], deadline)
        final = owned(deadline)
        require(final["Id"] == row["Id"] and final["State"]["Running"] is False
                and final["State"]["Status"] == "exited" and final["State"]["ExitCode"] == 0
                and output == "object_restore_result=pass")
        require(read_manifest(manifest) == expected)
    finally:
        # Finish our cleanup despite repeated stop signals, then reject the operation.
        signal.alarm(0)
        def remember_stop(number, frame):
            nonlocal stopped
            stopped = True
        for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            signal.signal(number, remember_stop)
        until = cleanup_deadline(join=False)
        signal.setitimer(signal.ITIMER_REAL, max(0.001, until - time.monotonic()))
        try:
            require(identity(manifest.parent.lstat())[:5] == parent_identity)
            require(not cli_unknown)
            if attempted:
                target = owned(until)
                command(["rm", "--force", target["Id"]], until)
                require(command(["container", "ls", "--all", "--quiet", "--no-trunc",
                                 "--filter", f"name=^/{name}$"], until) == "")
            require(identity(manifest.lstat()) == manifest_identity
                    and manifest.resolve(strict=True) == manifest)
            parent_fd = os.open(manifest.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                require(identity(os.fstat(parent_fd))[:5] == parent_identity)
                fd = os.open(marker.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=parent_fd)
                with os.fdopen(fd, "w") as stream:
                    stream.write("container_cleanup=pass\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                require(identity(manifest.parent.lstat())[:5] == parent_identity)
            finally:
                os.close(parent_fd)
            remaining(until)
        finally:
            signal.alarm(0)
            for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                signal.signal(number, interrupted)
    require(not stopped)
    require(file_manifest(root, deadline=deadline) == expected
            and read_manifest(manifest) == expected
            and identity(manifest.lstat()) == manifest_identity
            and identity(manifest.parent.lstat())[:5] == parent_identity
            and manifest.resolve(strict=True) == manifest)


def main(argv):
    if argv[:1] in (["request-container"], ["exec-container"]):
        try:
            if argv[0] == "request-container":
                return request_container(argv[1:])
            require(len(argv) == 2)
            exec_container(int(argv[1]))
        except (OSError, ValueError, TypeError, KeyError):
            return 1
    if argv[:1] == ["cleanup-deadline"]:
        try:
            require(len(argv) == 1)
            until = cleanup_deadline(join=True)
            sys.stdout.buffer.write((str(until) + "\n").encode("ascii"))
        except (OSError, ValueError, KeyError):
            return 1
        return 0
    deadline = time.monotonic() + 600
    pool = None
    for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(number, interrupted)
    signal.signal(signal.SIGALRM, interrupted)
    signal.alarm(600)
    try:
        require(len(argv) >= 3)
        action, root, manifest = argv[:3]
        if action == "snapshot":
            require(len(argv) == 3)
            value = file_manifest(root, deadline=deadline)
            fd = os.open(manifest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as stream:
                json.dump(value, stream, ensure_ascii=True, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            require(read_manifest(manifest) == value)
        elif action == "source":
            require(len(argv) == 3)
            require(file_manifest(root, deadline=deadline) == read_manifest(manifest))
        elif action == "container":
            # The rehearsal launcher has already verified the deployment lock inode.
            require(len(argv) == 7)
            lock_fd = int(os.environ["GRAF_RESTORE_LOCK_FD"])
            require(lock_fd >= 3 and stat.S_ISREG(os.fstat(lock_fd).st_mode))
            if os.environ.get("GRAF_RESTORE_READER_READY") == "1":
                with socket.socket(fileno=os.dup(int(os.environ["GRAF_RESTORE_CLEANUP_FD"]))) as control:
                    control.settimeout(5)
                    require(control.send(b"R") == 1)
                    require(control.recv(2) == b"P")
            container_readback(root, manifest, *argv[3:], deadline=deadline, lock_fd=lock_fd)
        else:
            require(action == "verify" and len(argv) == 4
                    and re.fullmatch(r"twobrain-rec-restore-rehearsal-[0-9a-f]{32}", argv[3]))
            import minio
            import urllib3

            require(minio.__version__ == "7.2.20" and urllib3.__version__ == "2.7.0")
            pool = urllib3.PoolManager(timeout=urllib3.Timeout(connect=5, read=15), retries=False)
            # Pin the local MinIO region: SDK region-cache HEAD redirects must not retry.
            client = minio.Minio("rec-minio:9000", secure=False, region="us-east-1",
                           access_key=Path("/run/secrets/user").read_text().strip(),
                           secret_key=Path("/run/secrets/password").read_text().strip(), http_client=pool)
            value = read_manifest(manifest)
            verify(root, value, client, argv[3], deadline=deadline)
            require(read_manifest(manifest) == value)
        if pool is not None:
            pool.clear()
            pool = None
        remaining(deadline)
        print("object_restore_result=pass")
        return 0
    except Exception:
        # SDK exceptions can include private keys; only the fixed reason leaves this process.
        print("object_restore_result=failed\nreason=object_restore_unverified")
        return 1
    finally:
        signal.alarm(0)
        if pool is not None:
            try:
                pool.clear()
            except Exception:
                pass  # The failure path already rejects this process; never expose SDK text.


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
