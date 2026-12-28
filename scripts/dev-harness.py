#!/usr/bin/env python3
"""Single-target GRAF Dev harness with a metadata-only default.

Without ``--live`` this module deliberately does not build containers, mutate
application data, or call services.  The explicit live flag enables only the
loopback GRAF adapter below, which reuses the repository's existing scripts.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import datetime as dt
import hashlib
import json
import math
import os
import plistlib
from pathlib import Path
import re
import signal
import stat
import tarfile
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import types
from typing import Any, Dict, Iterator, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - Windows consumers use process mutexes.
    fcntl = None


SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
MANIFEST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
APP_BUNDLE_ID = "pro.2brain.graf.dev"
APP_CHANNEL = "dev"
PRODUCTION_APP_PATH = Path("/Applications/GRAF.app")
DEV_APP_PATH = Path("/Applications/GRAF Dev.app")
SCHEMA_VERSION = "dev-manifest.v1"
POINTER_VERSION = "dev-active-pointer.v1"
_HELD_OPERATION_LOCK = contextvars.ContextVar("graf_dev_operation_lock", default=None)
PROCESS_STOP_TIMEOUT_SECONDS = 10
APP_STOP_TIMEOUT_SECONDS = 30
RUNTIME_CLEANUP_TIMEOUT_SECONDS = 60
# Cold startup includes storage setup, migration preflight, migration, identity
# seed and worker health probes. Ninety seconds can expire after successful
# initialization but before the last probe on a busy development Mac.
RUNTIME_STARTUP_TIMEOUT_SECONDS = 180
PROBE_RETRY_DELAY_SECONDS = 0.2
RUNTIME_READY_SERVICES = (
    "api",
    "rec-processing-worker",
    "rec-maintenance",
    "rec-media-worker",
    "rec-temporal",
    "rec-postgres",
    "rec-minio",
)
COMPOSE_IMAGE_COMPONENTS = {
    "api": ("backend", "GRAF_DEV_API_IMAGE", "graf-dev-api:latest", True),
    "rec-processing-worker": (
        "processing_worker",
        "GRAF_DEV_PROCESSING_WORKER_IMAGE",
        "graf-dev-rec-processing-worker:latest",
        True,
    ),
    "rec-maintenance": (
        "maintenance",
        "GRAF_DEV_MAINTENANCE_IMAGE",
        "graf-dev-rec-maintenance:latest",
        True,
    ),
    "rec-media-worker": (
        "media_worker",
        "GRAF_DEV_MEDIA_WORKER_IMAGE",
        "graf-dev-rec-media-worker:latest",
        True,
    ),
    "rec-migrate": ("migration", "GRAF_DEV_MIGRATION_IMAGE", "graf-dev-rec-migrate:latest", True),
    "rec-temporal": (
        "temporal",
        "GRAF_DEV_TEMPORAL_IMAGE",
        "temporalio/auto-setup:1.28.0",
        False,
    ),
    "rec-postgres": (
        "database",
        "GRAF_DEV_DATABASE_IMAGE",
        "postgres:17-alpine@sha256:b0f9560a2de083e2cc7382e75f808c7381a32852a7ec49117deedb300e552b24",
        False,
    ),
    "rec-minio": (
        "storage",
        "GRAF_DEV_STORAGE_IMAGE",
        "minio/minio:RELEASE.2025-05-24T17-08-30Z",
        False,
    ),
    "rec-minio-init": (
        "storage_init",
        "GRAF_DEV_STORAGE_INIT_IMAGE",
        "minio/mc:RELEASE.2025-05-21T01-59-54Z",
        False,
    ),
}
RUNTIME_DEFINITION_PATHS = (
    "scripts/dev-harness.py",
    "infra/docker-compose.dev.yml",
    "infra/scripts/start-dev-runtime.sh",
    "apps/macos/Scripts/install-dev-app.sh",
    "apps/macos/Scripts/dev-app-lifecycle.swift",
)
# GRAF's current frontend is server-rendered by the backend.  Keep a separate
# manifest field for a future split frontend, but do not invent a second local
# server in the adapter.
DEFAULT_BACKEND_ORIGIN = "http://127.0.0.1:8081"
DEFAULT_FRONTEND_ORIGIN = DEFAULT_BACKEND_ORIGIN


class HarnessError(RuntimeError):
    """An expected, safe-to-report harness failure."""


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _canonical_repository(value: str) -> str:
    """Accept only unambiguous, credential-free GitHub repository URLs."""
    error = "unsupported or ambiguous GitHub origin"
    if (not isinstance(value, str) or any(ord(c) < 33 or ord(c) == 127 for c in value)
            or any(c in value for c in "?#%\\")):
        raise HarnessError(error)
    scp = re.fullmatch(r"git@github\.com:(.+)", value, re.IGNORECASE)
    if scp:
        path = scp[1]
    else:
        try:
            url = urlsplit(value)
        except ValueError:
            raise HarnessError(error) from None
        authority = {"https": "github.com", "ssh": "git@github.com"}.get(url.scheme)
        if authority is None or url.netloc.lower() != authority or url.query or url.fragment:
            raise HarnessError(error)
        if not url.path.startswith("/"):
            raise HarnessError(error)
        path = url.path[1:]
    if path.endswith("/"):
        path = path[:-1]
    if path.lower().endswith(".git"):
        path = path[:-4]
    parts = path.split("/")
    if len(parts) != 2:
        raise HarnessError(error)
    owner, repo = parts
    if (not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", owner)
            or "--" in owner or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", repo)
            or repo in {".", ".."}):
        raise HarnessError(error)
    return f"github.com/{owner.lower()}/{repo.lower()}"


def _repo_identity(root: Optional[Path] = None) -> str:
    """Compare configured and effective origin; never fall back to a basename."""
    try:
        options = {"cwd": root or _repo_root(), "text": True, "stderr": subprocess.DEVNULL, "timeout": 10}
        raw = subprocess.check_output(["git", "config", "--null", "--get-all", "remote.origin.url"], **options)
        urls = raw.split("\0")
        if len(urls) != 2 or urls[-1] != "":
            raise HarnessError("origin must have exactly one repository URL")
        identity = _canonical_repository(urls[0])
        effective = subprocess.check_output(["git", "remote", "get-url", "--all", "origin"], **options)
        if not effective.endswith("\n") or _canonical_repository(effective[:-1]) != identity:
            raise HarnessError("effective origin differs from the configured repository")
        return identity
    except (OSError, subprocess.SubprocessError):
        # Git diagnostics can contain credential-bearing URLs.
        raise HarnessError("cannot establish repository identity from Git") from None


def _machine_state_base() -> Path:
    return Path.home() / ("Library/Application Support" if sys.platform == "darwin" else ".cache") / "GRAF Dev"


def _checked_state_path(path: Path, *, file: bool = False) -> Path:
    """Check original components before resolving; missing tails are allowed."""
    path = path.expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise HarnessError("Dev state requires an absolute unambiguous path")
    for component in [*reversed(path.parents), path]:
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise HarnessError("symlinked Dev state path is forbidden")
        if component != path and not stat.S_ISDIR(info.st_mode):
            raise HarnessError("Dev state ancestor must be a directory")
        if info.st_uid not in {0, os.getuid()}:
            raise HarnessError("Dev state path has a foreign owner")
        if component == path:
            expected = stat.S_ISREG if file else stat.S_ISDIR
            if not expected(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise HarnessError("Dev state has an unsafe type, owner or access mode")
    lowered = str(path).lower()
    if (path in {Path('/'), Path.home(), DEV_APP_PATH, PRODUCTION_APP_PATH}
            or DEV_APP_PATH in path.parents or PRODUCTION_APP_PATH in path.parents
            or any(token in lowered for token in ("production", "prod-data", "prod_data"))):
        raise HarnessError("unsafe or production-looking Dev state path")
    return path


def _read_repository_binding() -> Optional[Dict[str, Any]]:
    base = _checked_state_path(_machine_state_base())
    path = _checked_state_path(base / "repository-state.json", file=True)
    if not path.exists():
        return None
    try:
        binding = _read_json(path)
        if set(binding) != {"schema_version", "repository", "state_root", "adopted_active_sha", "adopted_at"}:
            raise ValueError()
        if binding["schema_version"] != "graf-dev-repository-state.v1":
            raise ValueError()
        if _canonical_repository("https://" + binding["repository"]) != binding["repository"]:
            raise ValueError()
        root = _adoption_root(Path(binding["state_root"]))
        if str(root) != binding["state_root"] or not root.is_dir():
            raise ValueError()
        sha = binding["adopted_active_sha"]
        if sha is not None and (not isinstance(sha, str) or not SHA_RE.fullmatch(sha)):
            raise ValueError()
        stamp = binding["adopted_at"]
        if not isinstance(stamp, str) or not stamp.endswith("Z"):
            raise ValueError()
        dt.datetime.fromisoformat(stamp[:-1] + "+00:00")
    except (HarnessError, ValueError, TypeError, KeyError, OSError):
        raise HarnessError("invalid repository binding; explicit recovery is required") from None
    return binding


def _adoption_root(root: Path) -> Path:
    root = _checked_state_path(root)
    _checked_state_path(root.parent)
    base = _checked_state_path(_machine_state_base())
    if root.name != "harness" or root.parent.parent != base or not MANIFEST_RE.fullmatch(root.parent.name):
        raise HarnessError("adopted state must be <GRAF Dev>/<storage-name>/harness")
    return root


def _state_ownership(root: Path, *, live: bool = False, repository_root: Optional[Path] = None) -> bool:
    """Return shared ownership, or allow only disjoint explicit file fixtures."""
    root = _checked_state_path(root)
    binding = _read_repository_binding()
    if binding:
        if _repo_identity(repository_root) != binding["repository"]:
            raise HarnessError("Dev state belongs to another repository")
        shared = Path(binding["state_root"])
        if root == shared:
            return True
        if root in shared.parents or shared in root.parents:
            raise HarnessError("fixture state must not overlap the shared state")
    if live:
        raise HarnessError("live Dev operations require the adopted repository-global state directory")
    base = _machine_state_base()
    if root == base or base in root.parents or root in base.parents:
        raise HarnessError("unadopted machine state is not an isolated fixture")
    return False


def global_state_dir() -> Path:
    binding = _read_repository_binding()
    if not binding:
        raise HarnessError("Dev repository-global state is unbound; explicit adopt-state is required")
    root = Path(binding["state_root"])
    _state_ownership(root, live=True)
    return root


def state_dir(*, live: bool = False) -> Path:
    raw = os.environ.get("GRAF_DEV_STATE_DIR")
    root = Path(raw).expanduser() if raw else global_state_dir()
    _state_ownership(root, live=live)
    return root


@contextlib.contextmanager
def _state_file_lock(path: Path, *, create: bool = True) -> Iterator[int]:
    _checked_state_path(path, file=True)
    if fcntl is None:
        raise HarnessError("Dev state locking is unavailable")
    try:
        fd = os.open(path, os.O_RDWR | (os.O_CREAT if create else 0) | os.O_NOFOLLOW, 0o600)
    except OSError:
        if create:
            raise
        raise HarnessError("Dev state requires its existing safe lock") from None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o022 or info.st_nlink != 1):
            raise HarnessError("unsafe Dev state lock")
        fcntl.flock(fd, fcntl.LOCK_EX)
        _checked_state_path(path, file=True)
        current = path.lstat()
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            raise HarnessError("Dev state lock was replaced while waiting")
        yield fd
    finally:
        os.close(fd)


def _assert_empty_dev_machine() -> None:
    if sys.platform != "darwin" or DEV_APP_PATH.exists() or DEV_APP_PATH.is_symlink():
        raise HarnessError("cannot prove the absence of the installed Dev app")
    try:
        process = subprocess.run(["pgrep", "-f", r"GRAF Dev.app/Contents/MacOS/"],
                                 capture_output=True, timeout=10)
        if process.returncode != 1:
            raise HarnessError("Dev app process is present or its absence is unknown")
        runtime = subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=graf-dev"],
            text=True, stderr=subprocess.DEVNULL, timeout=10)
        if runtime.strip():
            raise HarnessError("graf-dev runtime is present")
        volumes = subprocess.check_output(
            ["docker", "volume", "ls", "--format", "{{.Name}}"],
            text=True, stderr=subprocess.DEVNULL, timeout=10)
        if {"graf-dev-postgres-data", "graf-dev-minio-data", "graf-dev-media-work"} & set(volumes.splitlines()):
            raise HarnessError("graf-dev data volumes are present; explicit recovery is required")
    except (OSError, subprocess.SubprocessError):
        raise HarnessError("cannot prove an empty Dev machine") from None


def _classification_build_archives(root: Path, values: list) -> set[Path]:
    if not isinstance(values, list):
        raise HarnessError("invalid classified build archives")
    builds = set()
    for value in values:
        if not isinstance(value, str):
            raise HarnessError("invalid classified build archive path")
        relative = Path(value)
        if (len(relative.parts) != 3 or relative.parts[0] != "artifacts"
                or relative.parts[2] != "build" or not MANIFEST_RE.fullmatch(relative.parts[1])
                or relative.parts[1] in {".", ".."} or relative.as_posix() != value):
            raise HarnessError("invalid classified build archive path")
        build = _checked_state_path(root / relative)
        app = _checked_state_path(build.parent / "GRAF Dev.app")
        if build in builds or not build.is_dir() or not app.is_dir():
            raise HarnessError("missing or duplicate classified build archive or sibling app")
        builds.add(build)
    return builds


def _classification_tree_digest(root: Path, build_archives: Optional[list] = None) -> str:
    """Snapshot exactly the canonical POSIX rows in the F224 input contract."""
    builds = _classification_build_archives(root, [] if build_archives is None else build_archives)
    rows = []
    pending = [root]
    try:
        while pending:
            path = pending.pop()
            info = path.lstat()
            row = {"path": path.relative_to(root).as_posix(), "device": info.st_dev,
                   "inode": info.st_ino, "uid": info.st_uid, "gid": info.st_gid,
                   "mode": info.st_mode, "size": info.st_size,
                   "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns}
            if info.st_uid != os.getuid() or (not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o022):
                raise HarnessError("unsafe classified tree owner or access mode")
            if stat.S_ISDIR(info.st_mode):
                row["type"] = "directory"
                pending.extend(path.iterdir())
            elif stat.S_ISREG(info.st_mode):
                row["type"] = "file"
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as stream:
                    if os.fstat(stream.fileno()) != info:
                        raise HarnessError("classified file changed while opening")
                    digest = hashlib.sha256()
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                    after = os.fstat(stream.fileno())
                # Reading may update atime, which is intentionally not bound.
                if any(getattr(after, field) != getattr(info, field) for field in
                       ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns", "st_mode", "st_uid", "st_gid")):
                    raise HarnessError("classified file changed while reading")
                row["sha256"] = digest.hexdigest()
            elif stat.S_ISLNK(info.st_mode):
                row["type"] = "symlink"
                row["target"] = os.readlink(path)
                boundary = next((build for build in builds if build in path.parents), None)
                if boundary is None:
                    boundary = next((parent for parent in path.parents if parent.name == "GRAF Dev.app"), None)
                if (boundary is None or root not in boundary.parents or os.path.isabs(row["target"])
                        or (path.resolve(strict=True) != boundary and boundary not in path.resolve(strict=True).parents)):
                    raise HarnessError("classified symlink leaves its archived app or build")
                # Every link is also visited: indirect chains cannot hide an
                # external step. Do not collapse '..' across directory links.
                prefix = path.parent
                for component in Path(row["target"]).parts:
                    prefix = prefix / component
                    resolved = prefix.resolve(strict=True)
                    if resolved != boundary and boundary not in resolved.parents:
                        raise HarnessError("classified symlink leaves its archived app or build")
            else:
                raise HarnessError("unsupported classified tree object")
            rows.append(row)
        encoded = json.dumps(sorted(rows, key=lambda row: row["path"]), sort_keys=True,
                             separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
    except (OSError, ValueError, RuntimeError) as exc:
        if isinstance(exc, HarnessError):
            raise
        raise HarnessError("cannot snapshot classified Dev tree") from None


def _classification_input(path: Path) -> tuple[dict, bytes, tuple]:
    path = _checked_state_path(path, file=True)
    if _machine_state_base() in path.parents:
        raise HarnessError("classification plan must be outside machine state")
    try:
        before = path.lstat()
        fields = ("st_dev", "st_ino", "st_mode", "st_uid", "st_gid", "st_size", "st_mtime_ns", "st_ctime_ns")
        identity = tuple(getattr(before, field) for field in fields)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_uid != os.getuid()
                    or opened.st_mode & 0o022 or identity != tuple(getattr(opened, field) for field in fields)):
                raise ValueError()
            raw = stream.read()
            if identity != tuple(getattr(os.fstat(stream.fileno()), field) for field in fields):
                raise ValueError()
        if identity != tuple(getattr(path.lstat(), field) for field in fields):
            raise ValueError()
        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError()
                value[key] = item
            return value
        value = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(value, dict):
            raise ValueError()
        return value, raw, identity
    except (OSError, ValueError, TypeError):
        raise HarnessError("invalid or changed classification plan") from None


def _classification_roots(base: Path) -> set[Path]:
    roots = set()
    for child in base.iterdir():
        if child.is_symlink():
            raise HarnessError("symlinked machine state is forbidden")
        if child.is_dir():
            candidate = _adoption_root(child / "harness")
            if candidate.is_dir() and any(candidate.iterdir()):
                roots.add(candidate)
    return roots


def _classification_recheck(path: Path, original: tuple, root: Path, repository: str) -> list[dict]:
    try:
        current = _classification_input(path)
        if current != original:
            raise HarnessError("classification plan changed")
        plan = current[0]
        if (set(plan) != {"schema_version", "repository", "selected_root", "roots"}
                or plan["schema_version"] != "graf-dev-state-classification.v1"
                or plan["repository"] != repository or plan["selected_root"] != str(root)
                or not isinstance(plan["roots"], list) or not plan["roots"]):
            raise HarnessError("classification identity or format differs")
        entries = plan["roots"]
        found = set()
        selected = 0
        for entry in entries:
            if (not isinstance(entry, dict) or set(entry) != {
                    "path", "device", "inode", "kind", "tree_sha256", "artifacts", "build_archives", "evidence"}
                    or not isinstance(entry["path"], str) or not isinstance(entry["evidence"], str)
                    or not entry["evidence"].strip() or not isinstance(entry["artifacts"], list)
                    or not isinstance(entry["build_archives"], list)
                    or not isinstance(entry["tree_sha256"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", entry["tree_sha256"])
                    or entry["kind"] not in ("selected", "preserved-state", "artifact-only")
                    or any(type(entry[field]) is not int or entry[field] < 0 for field in ("device", "inode"))):
                raise HarnessError("invalid classified root record")
            candidate = _adoption_root(Path(entry["path"]))
            if str(candidate) != entry["path"] or candidate in found:
                raise HarnessError("duplicate or ambiguous classified root")
            found.add(candidate)
            info = candidate.lstat()
            if (info.st_dev, info.st_ino) != (entry["device"], entry["inode"]):
                raise HarnessError("classified root identity changed")
            if entry["kind"] == "selected":
                selected += 1
                if candidate != root:
                    raise HarnessError("classification selects another root")
            if entry["kind"] != "artifact-only" and entry["artifacts"]:
                raise HarnessError("operational state cannot use artifact-only evidence")
            if _classification_tree_digest(candidate, entry["build_archives"]) != entry["tree_sha256"]:
                raise HarnessError("classified tree changed")
        if selected != 1 or found != _classification_roots(_machine_state_base()):
            raise HarnessError("classification must cover every nonempty Dev state root")
        return sorted(entries, key=lambda entry: entry["path"])
    except (OSError, ValueError, TypeError, KeyError):
        raise HarnessError("invalid or changed classified Dev state") from None


def _classification_artifacts(entry: dict) -> None:
    root = Path(entry["path"])
    builds = _classification_build_archives(root, entry["build_archives"])
    apps = set()
    adapter = GrafLocalAdapter(_repo_root(), root)
    for item in entry["artifacts"]:
        if (not isinstance(item, dict) or set(item) != {
                "path", "source_sha", "signing_identity", "designated_requirement", "entitlements_digest"}
                or any(not isinstance(value, str) or not value.strip() for value in item.values())
                or not SHA_RE.fullmatch(item["source_sha"])
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", item["entitlements_digest"])):
            raise HarnessError("invalid archived app evidence")
        relative = Path(item["path"])
        if (relative.is_absolute() or ".." in relative.parts or str(relative) != item["path"]
                or len(relative.parts) < 3 or relative.parts[0] != "artifacts" or relative.name != "GRAF Dev.app"):
            raise HarnessError("invalid archived app path")
        app = _checked_state_path(root / relative)
        if not app.is_dir() or app in apps:
            raise HarnessError("missing or duplicate archived app")
        apps.add(app)
        try:
            info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        except (OSError, ValueError, plistlib.InvalidFileException):
            raise HarnessError("unreadable archived app identity") from None
        if (not isinstance(info, dict) or info.get("CFBundleIdentifier") != APP_BUNDLE_ID
                or info.get("GRAFSourceSHA") != item["source_sha"]):
            raise HarnessError("archived app bundle or source differs from historical evidence")
        _run_command(["git", "cat-file", "-e", item["source_sha"] + "^{commit}"], cwd=_repo_root())
        _run_command(["codesign", "--verify", "--deep", "--strict", str(app)], cwd=_repo_root())
        observed = adapter._measure_signed_app_identity(app)
        if observed != tuple(item[key] for key in ("signing_identity", "designated_requirement", "entitlements_digest")):
            raise HarnessError("archived app signature differs from historical evidence")
    if not apps:
        raise HarnessError("artifact-only state needs verified archived apps")
    for path in root.rglob("*"):
        if path in apps or any(app in path.parents for app in apps):
            continue
        if path in builds or any(build in path.parents for build in builds):
            continue
        if not path.is_dir() or not any(path in app.parents for app in apps):
            raise HarnessError("artifact-only state contains operational or unknown objects")


def _read_preserved_json(path: Path) -> Dict[str, Any]:
    def object_pairs(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate keys")
        return value

    def reject_constant(value):
        raise ValueError("nonfinite number")

    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("nonfinite number")
        return number

    try:
        value = json.loads(_checked_state_path(path, file=True).read_text(encoding="utf-8"),
                           object_pairs_hook=object_pairs, parse_constant=reject_constant,
                           parse_float=finite_float)
        if not isinstance(value, dict):
            raise ValueError("not an object")
        return value
    except (OSError, ValueError, HarnessError):
        raise HarnessError("invalid preserved Dev description") from None


def _classification_preserved_state(root: Path) -> None:
    _assert_no_schema_transition(root)
    if any((root / marker).exists() for marker in ("rollback-required.json", "app-launch-validation-recovery.json")):
        raise HarnessError("recover preserved Dev state before adoption")
    pointer_path = root / "active-manifest.json"
    if pointer_path.exists():
        pointer = _read_preserved_json(pointer_path)
        if (pointer.get("runtime_mode") == "metadata-only"
                and not any((root / name).exists() for name in ("runtime.json", "schema-transition.json"))):
            try:
                manifest_id = pointer.get("manifest_id")
                if (pointer.get("schema_version") != POINTER_VERSION
                        or not isinstance(manifest_id, str) or not MANIFEST_RE.fullmatch(manifest_id)
                        or "status" in pointer):
                    raise ValueError("invalid pointer")
                manifest = _read_preserved_json(_manifest_path(root, manifest_id))
                for value in (pointer, manifest):
                    if any(key in value for key in ("recovery_required", "rollback_required")):
                        raise ValueError("recovery marker")
                if (manifest.get("manifest_id") != manifest_id
                        or not isinstance(manifest.get("feature_id"), str)
                        or not isinstance(manifest.get("source_sha"), str)
                        or ("source_sha" in pointer and pointer["source_sha"] != manifest["source_sha"])
                        or ("status" in manifest and (not isinstance(manifest["status"], str)
                                                     or manifest["status"] not in ("ready", "active")))):
                    raise ValueError("inconsistent manifest")
                _validate_manifest_base(manifest)
                components = manifest["components"]
                if not isinstance(components, dict) or not {"backend", "frontend", "worker", "macos_app"} <= components.keys():
                    raise ValueError("missing historical components")
                for component in components.values():
                    if (not isinstance(component, dict) or component.get("source_sha") != manifest["source_sha"]
                            or not isinstance(component.get("version"), str) or not component["version"].strip()
                            or not isinstance(component.get("digest"), str)
                            or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", component["digest"])):
                        raise ValueError("invalid historical component")
            except (HarnessError, ValueError, TypeError, KeyError):
                raise HarnessError("invalid preserved Dev description") from None
            return
    active = _load_active(root)
    if active and _read_json(root / "active-manifest.json")["manifest_id"] != active["manifest_id"]:
        raise HarnessError("preserved active manifest identity is inconsistent")
    runtime_path = root / "runtime.json"
    if runtime_path.exists():
        runtime = _read_json(runtime_path)
        if not active or runtime.get("source_sha") != active["source_sha"]:
            raise HarnessError("preserved runtime and active manifest differ")
        if "manifest_id" in runtime and runtime["manifest_id"] != active["manifest_id"]:
            raise HarnessError("preserved runtime and active identity differ")
        images = runtime.get("images", {})
        if not isinstance(images, dict):
            raise HarnessError("invalid preserved runtime images")
        for service, image in images.items():
            component = COMPOSE_IMAGE_COMPONENTS.get(service)
            if component is None or active["components"].get(component[0], {}).get("digest") != image:
                raise HarnessError("preserved runtime images differ")
        if GrafLocalAdapter(_repo_root(), root)._pid_owned(runtime):
            raise HarnessError("preserved Dev runtime is still active")
    elif active and _read_json(root / "active-manifest.json")["runtime_mode"] == "live":
        raise HarnessError("preserved live runtime record is missing")


def operation_adopt_state(args: argparse.Namespace) -> Dict[str, Any]:
    _assert_dev_environment()
    if _dev_app_destination() != DEV_APP_PATH:
        raise HarnessError("adoption requires the standard Dev app path")
    if os.environ.get("GRAF_DEV_STATE_DIR") or not args.confirm_repository_ownership:
        raise HarnessError("adoption requires explicit ownership confirmation and no state override")
    repository = _repo_identity()
    if (args.expected_repository != repository
            or _canonical_repository("https://" + args.expected_repository) != repository):
        raise HarnessError("adoption repository does not match the expected canonical identity")
    if bool(args.expected_active_sha) == bool(args.expect_empty):
        raise HarnessError("adoption requires exactly one expected active SHA or --expect-empty")
    expected_sha = _sha(args.expected_active_sha) if args.expected_active_sha else None
    root = _adoption_root(Path(args.state_root))
    _checked_state_path(root / "promote.lock", file=True)
    if expected_sha and not root.is_dir():
        raise HarnessError("expected existing Dev state is missing")
    base = _checked_state_path(_machine_state_base())
    _read_repository_binding()  # Damaged binding must fail before lock side effects.
    classification = getattr(args, "classification", None)
    classification = Path(classification) if classification is not None else None
    original = _classification_input(classification) if classification is not None else None
    base.mkdir(parents=True, exist_ok=True)
    with _state_file_lock(base / "repository-registration.lock"):
        binding = _read_repository_binding()
        if binding:
            if binding["repository"] != repository or binding["state_root"] != str(root):
                raise HarnessError("Dev repository binding is immutable")
            return {"operation": "adopt-state", "idempotent": True, **binding}
        with contextlib.ExitStack() as locks:
            if classification is not None:
                entries = _classification_recheck(classification, original, root, repository)
                for entry in entries:
                    candidate = Path(entry["path"])
                    if entry["kind"] != "artifact-only":
                        locks.enter_context(_state_file_lock(candidate / "promote.lock", create=False))
                        _classification_recheck(classification, original, root, repository)
                for entry in entries:
                    if entry["kind"] == "artifact-only":
                        _classification_artifacts(entry)
                    elif entry["kind"] == "preserved-state":
                        _classification_preserved_state(Path(entry["path"]))
            else:
                for child in base.iterdir():
                    candidate = child / "harness"
                    if candidate == root or not child.is_dir():
                        continue
                    _checked_state_path(candidate)
                    if candidate.is_dir() and any(candidate.iterdir()):
                        raise HarnessError("multiple nonempty Dev state roots require explicit classification")
            if args.expect_empty:
                _assert_empty_dev_machine()
            root.mkdir(parents=True, exist_ok=True)
            if classification is None:
                locks.enter_context(_state_file_lock(root / "promote.lock"))
            _adoption_root(root)
            for relative in ("active-manifest.json", "runtime.json", "schema-transition.json",
                             "rollback-required.json", "app-launch-validation-recovery.json"):
                _checked_state_path(root / relative, file=True)
            _assert_no_schema_transition(root)
            if any((root / marker).exists() for marker in (
                    "rollback-required.json", "app-launch-validation-recovery.json")):
                raise HarnessError("recover Dev state before adoption")
            pointer_path = root / "active-manifest.json"
            if pointer_path.exists():
                pointer = _read_json(pointer_path)
                _checked_state_path(_manifest_path(root, str(pointer.get("manifest_id", ""))), file=True)
            active = _load_active(root)
            if expected_sha is None:
                if active or any(x.name not in {"promote.lock", ".dev-boundary"} for x in root.iterdir()):
                    raise HarnessError("expected an empty Dev state")
                _assert_empty_dev_machine()  # Recheck after waiting for the old lock.
            else:
                if not active or active["source_sha"] != expected_sha:
                    raise HarnessError("active Dev SHA changed or differs from the expected version")
                if active["manifest_id"] != pointer["manifest_id"]:
                    raise HarnessError("active Dev manifest identity is inconsistent")
                runtime_path = root / "runtime.json"
                runtime = _read_json(runtime_path) if runtime_path.exists() else None
                if pointer.get("runtime_mode") == "live" and runtime is None:
                    raise HarnessError("live Dev runtime record is missing")
                if runtime is not None:
                    if (runtime.get("source_sha") != expected_sha or ("manifest_id" in runtime
                            and runtime["manifest_id"] != active["manifest_id"])):
                        raise HarnessError("Dev runtime and active manifest are inconsistent")
                    # Existing runtime records do not require a manifest_id.
                    # Validate their recorded images without inventing a new format.
                    images = runtime.get("images", {})
                    if not isinstance(images, dict):
                        raise HarnessError("invalid Dev runtime image record")
                    for service, image in images.items():
                        component = COMPOSE_IMAGE_COMPONENTS.get(service)
                        if component is None or active["components"].get(component[0], {}).get("digest") != image:
                            raise HarnessError("Dev runtime images differ from the active manifest")
            if classification is not None:
                _classification_recheck(classification, original, root, repository)
            binding = {"schema_version": "graf-dev-repository-state.v1", "repository": repository,
                       "state_root": str(root), "adopted_active_sha": expected_sha, "adopted_at": now()}
            _write_json(base / "repository-state.json", binding)
            if _read_repository_binding() != binding:
                raise HarnessError("Dev repository binding publication could not be verified")
    return {"operation": "adopt-state", "idempotent": False, **binding}


def _active_feature_id() -> str:
    """Resolve the feature identity from the explicit per-worktree pointer."""
    pointer = _repo_root() / ".specify" / "feature.json"
    if not pointer.exists():
        raise HarnessError(
            "feature id is required: pass --feature-id or GRAF_FEATURE_ID; "
            "no .specify/feature.json active pointer exists"
        )
    try:
        payload = json.loads(pointer.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"cannot read active feature pointer {pointer}: {exc}") from exc
    if not isinstance(payload, dict):
        raise HarnessError("active feature pointer must be a JSON object")
    feature_id = str(payload.get("feature_id", "")).strip()
    if not re.fullmatch(r"\d{3,}", feature_id) or int(feature_id) == 0:
        raise HarnessError("active feature pointer has no valid non-zero feature_id")
    return feature_id


def _dev_app_destination() -> Path:
    """Resolve the installed Dev app path.

    The destination is fixed at /Applications/GRAF Dev.app; tests and operators
    can still inject an explicit path through GRAF_DEV_INSTALL_PATH. Empty
    overrides are treated as unset so ``Path("")`` can never silently resolve
    status to the current working directory.
    """
    configured = os.environ.get("GRAF_DEV_INSTALL_PATH")
    if configured is None or not configured.strip():
        return DEV_APP_PATH
    return Path(configured)


def _validate_dev_app_destination(destination: Path) -> None:
    """Reject invalid or production app destinations before reading or mutating."""
    canonical = Path(os.path.realpath(destination))
    production = Path(os.path.realpath(PRODUCTION_APP_PATH))
    if not destination.is_absolute():
        raise HarnessError("Dev destination must be absolute")
    if destination.name != "GRAF Dev.app":
        raise HarnessError("Dev destination must end in GRAF Dev.app")
    if canonical == production or production in canonical.parents:
        raise HarnessError("Dev destination cannot be the production GRAF.app or a child path")


def _installed_app_state() -> Dict[str, Any]:
    """Report whether the installed Dev app is present, without launching it.

    The process check in dev-app-lifecycle.swift matches a running process by
    its bundle path, so it still answers ``running`` after the bundle is gone.
    Presence on disk is therefore the only signal that notices a lost install.
    """
    destination = _dev_app_destination()
    _validate_dev_app_destination(destination)
    return {"path": str(destination), "installed": destination.is_dir()}


def _status_app_fields(*, recovery_hint: str) -> Dict[str, Any]:
    """Return app presence fields shared by every status outcome."""
    app_state = _installed_app_state()
    fields: Dict[str, Any] = {"app": app_state}
    if not app_state["installed"]:
        fields["warnings"] = [
            f"installed Dev app is missing at {app_state['path']}; {recovery_hint}"
        ]
    return fields


def _assert_dev_environment() -> None:
    values = [
        os.environ.get(k, "").strip().lower()
        for k in ("GRAF_ENV", "APP_ENV", "ENVIRONMENT", "TWOBRAIN_ENV")
    ]
    if any(value in {"production", "prod", "staging"} for value in values):
        raise HarnessError("Dev harness refuses production or staging environment variables")
    for key in ("GRAF_BACKEND_ORIGIN", "GRAF_FRONTEND_ORIGIN"):
        value = os.environ.get(key, "")
        if value and not _is_loopback_origin(value):
            raise HarnessError(f"{key} must be a loopback origin, got {value!r}")


def _is_loopback_origin(value: str) -> bool:
    return bool(re.match(r"^http://(localhost|127\.0\.0\.1)(?::[0-9]{1,5})?$", value))


def _safe_id(value: str, label: str = "identifier") -> str:
    if not MANIFEST_RE.fullmatch(value):
        raise HarnessError(f"Invalid {label}: {value!r}")
    return value


def _sha(value: str) -> str:
    if not SHA_RE.fullmatch(value):
        raise HarnessError("source SHA must be exactly 40 hexadecimal characters")
    return value.lower()


def _digest(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _configured_signing_identity() -> str:
    """Resolve the one signing identity accepted by the Dev build contract."""
    primary = os.environ.get("GRAF_DEV_SIGNING_IDENTITY", "").strip()
    legacy = os.environ.get("GRAF_DEV_SIGN_IDENTITY", "").strip()
    if primary and legacy and primary != legacy:
        raise HarnessError(
            "GRAF_DEV_SIGNING_IDENTITY and GRAF_DEV_SIGN_IDENTITY disagree; "
            "use one signing identity"
        )
    return primary or legacy or "GRAF Local Code Signing"


def _tree_digest(path: Path) -> str:
    """Return a deterministic digest for a built artifact without its contents in evidence."""
    if not path.exists():
        raise HarnessError(f"artifact does not exist: {path}")
    digest = hashlib.sha256()
    if path.is_file():
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    else:
        for child in sorted(path.rglob("*")):
            relative = child.relative_to(path).as_posix()
            digest.update(relative.encode("utf-8"))
            digest.update(b"\0")
            if child.is_symlink():
                digest.update(os.readlink(child).encode("utf-8"))
            elif child.is_file():
                digest.update(child.read_bytes())
            digest.update(b"\0")
    return "sha256:" + digest.hexdigest()


PRUNE_RECEIPT_SCHEMA_VERSION = "dev-prune-receipt.v1"
PRUNE_HISTORY_FILE = "prune-history.jsonl"


def _path_bytes(path: Path) -> int:
    """Bounded size accounting for a file or a directory tree."""
    try:
        if path.is_file() and not path.is_symlink():
            return path.stat().st_size
        total = 0
        for child in path.rglob("*"):
            if child.is_file() and not child.is_symlink():
                total += child.stat().st_size
        return total
    except OSError:
        return 0


def _remove_within_state(
    path: Path,
    state_root: Path,
    kind: str,
    removed: list,
    *,
    dry_run: bool = False,
) -> None:
    """Remove one artifact only inside the Dev state root and record its size."""
    resolved_root = state_root.resolve()
    resolved = path.resolve() if not path.is_symlink() else Path(os.path.realpath(path))
    if resolved == resolved_root or resolved_root not in resolved.parents:
        raise HarnessError(f"refusing to remove a path outside the Dev state: {path}")
    if not path.exists() and not path.is_symlink():
        return
    size = _path_bytes(path)
    if not dry_run:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    removed.append({"path": str(path), "bytes": size, "kind": kind})


def _retention_keep(
    active_id: Optional[str],
    target_id: Optional[str],
    keep_extra: tuple = (),
) -> Dict[str, set]:
    """Return the artifact kinds retained for every manifest under the policy."""
    keep: Dict[str, set] = {}
    if active_id:
        keep.setdefault(active_id, set()).add("app_bundle")
    if target_id:
        keep.setdefault(target_id, set()).update({"archive", "app_bundle"})
    for extra in keep_extra:
        if extra:
            keep.setdefault(str(extra), set()).add("app_bundle")
    return keep


def _retention_kept_paths(state: Path, keep: Dict[str, set]) -> list:
    kept = []
    for manifest_id in sorted(keep):
        paths = []
        for kind, name in (("archive", "runtime-images.tar"), ("app_bundle", "GRAF Dev.app")):
            if kind in keep[manifest_id]:
                candidate = state / "artifacts" / manifest_id / name
                if candidate.exists():
                    paths.append(str(candidate))
        kept.append({"manifest_id": manifest_id, "paths": paths})
    return kept


def _retained_tag_backlog(state: Path) -> list:
    """Return image tags a previous prune could not remove.

    Retention deletes artifact directories and their immutable tags together.
    When Docker is unavailable the directories are gone while the tags remain,
    so every later prune would skip them and report success; the recorded
    receipt is the durable list of what still has to be removed.
    """
    history = state / PRUNE_HISTORY_FILE
    if not history.is_file() or history.is_symlink():
        return []
    try:
        lines = [line for line in history.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return []
    if not lines:
        return []
    try:
        receipt = json.loads(lines[-1])
    except json.JSONDecodeError:
        return []
    if not isinstance(receipt, dict):
        return []
    prefix = "image tag retained: "
    return sorted(
        {
            reason[len(prefix):]
            for reason in receipt.get("partial_reasons") or []
            if isinstance(reason, str) and reason.startswith(prefix)
        }
    )


def _prune_receipt(
    *,
    operation: str,
    dry_run: bool,
    removed: list,
    kept: list,
    status: str,
    partial_reasons: list,
    started_at: str,
    finished_at: str,
) -> Dict[str, Any]:
    return {
        "schema_version": PRUNE_RECEIPT_SCHEMA_VERSION,
        "operation": operation,
        "dry_run": dry_run,
        "removed": removed,
        "kept": kept,
        "bytes_freed": sum(int(item.get("bytes", 0)) for item in removed),
        "status": status,
        "partial_reasons": partial_reasons,
        "started_at": started_at,
        "finished_at": finished_at,
    }


def _command_lock_fds() -> tuple:
    held = _HELD_OPERATION_LOCK.get()
    if held is None:
        return ()
    if held[0] != os.getpid():
        raise HarnessError("operation lock belongs to another controller")
    return (held[2],)


def _run_command(command: list[str], *, cwd: Path, env: Optional[Dict[str, str]] = None) -> str:
    """Run one adapter command and expose only a bounded, safe failure message."""
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            env=env,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            pass_fds=_command_lock_fds(),
        )
    except OSError as exc:
        raise HarnessError(f"adapter command unavailable ({command[0]}): {exc}") from exc
    if completed.returncode:
        detail = ""
        installer = cwd / "apps/macos/Scripts/install-dev-app.sh"
        if command[:2] == ["sh", str(installer)] and installer.is_file():
            # Only exact fixed diagnostics from trusted source; never arbitrary
            # stderr, interpolated paths, URLs or credential-bearing tool output.
            safe = {"GRAF Dev install: " + value for value in re.findall(r'\bfail "([^"$`]+)"', installer.read_text())}
            detail = next((line for line in completed.stderr.splitlines() if line in safe), "")
        raise HarnessError(
            f"adapter command failed ({command[0]}), exit={completed.returncode}"
            + (": " + detail if detail else "")
        )
    return completed.stdout.strip()


def _resolve_migration_head(root: Path) -> str:
    """Resolve the current Alembic graph head for a real GRAF checkout.

    Metadata-only fixture roots intentionally have no server migration config
    and retain ``unknown`` until an adapter supplies a value.  A real checkout
    must never make the operator copy a guessed revision into the manifest.
    """
    configured = os.environ.get("GRAF_DEV_MIGRATION_HEAD", "").strip()
    if configured and configured.lower() != "unknown":
        return configured
    server_root = root / "apps" / "server"
    if not (server_root / "alembic.ini").is_file():
        return "unknown"
    try:
        output = _run_command(["uv", "run", "alembic", "heads"], cwd=server_root)
    except HarnessError as exc:
        raise HarnessError(f"cannot resolve Dev migration head: {exc}") from exc
    heads = sorted(
        {
            match.group(1)
            for match in re.finditer(r"^\s*([A-Za-z0-9_-]+)\s+\(head\)\s*$", output, re.MULTILINE)
        }
    )
    if not heads:
        raise HarnessError("cannot resolve Dev migration head: Alembic returned no heads")
    return ",".join(heads)


def _run_command_combined(command: list[str], *, cwd: Path, env: Optional[Dict[str, str]] = None) -> str:
    """Run a command whose diagnostic contract is emitted on stderr."""
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            env=env,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            pass_fds=_command_lock_fds(),
        )
    except OSError as exc:
        raise HarnessError(f"adapter command unavailable ({command[0]}): {exc}") from exc
    if completed.returncode:
        raise HarnessError(
            f"adapter command failed ({command[0]}), exit={completed.returncode}"
        )
    return completed.stdout.strip()


def _origin_parts(origin: str) -> tuple[str, int]:
    parsed = urlsplit(origin)
    if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise HarnessError(f"origin is not loopback: {origin}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise HarnessError(f"origin has invalid port: {origin}") from exc
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return parsed.hostname, port


# Runs inside the pinned migration image. Stdlib only; never exports filenames.
SCHEMA_VOLUME_TOOL = r'''
import hashlib, json, os, pathlib, shutil, sys, tarfile
mode, name, expected_json = sys.argv[1:]
root, backup = pathlib.Path('/volume'), pathlib.Path('/backup')
archive = backup / (name + '.tar')
expected = json.loads(expected_json)
def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()
def inventory():
    h = hashlib.sha256()
    size = 0
    for p in [root, *sorted(root.rglob('*'))]:
        st = p.lstat()
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise ValueError('unsupported volume entry')
        kind = 'd' if p.is_dir() else 'f'
        size += st.st_size if kind == 'f' else 0
        value = [str(p.relative_to(root)), kind, st.st_uid, st.st_gid, st.st_mode & 0o7777, digest(p) if kind == 'f' else '']
        h.update(json.dumps(value, separators=(',', ':')).encode() + b'\n')
    return {'tree_sha256': h.hexdigest(), 'bytes': size}
def validate(t):
    members = t.getmembers()
    seen = {}
    for m in members:
        p = pathlib.PurePosixPath(m.name)
        if p.is_absolute() or '..' in p.parts or str(p) != m.name or m.name in seen or not (m.isfile() or m.isdir()) or m.uid < 0 or m.gid < 0 or m.mode & ~0o7777:
            raise ValueError('unsafe archive member')
        if m.name != '.' and not seen.get(str(p.parent)):
            raise ValueError('archive parent absent')
        seen[m.name] = m.isdir()
    if not members or members[0].name != '.' or not members[0].isdir():
        raise ValueError('archive root absent')
    h = hashlib.sha256()
    size = 0
    for m in members:
        kind = 'd' if m.isdir() else 'f'
        content = ''
        if kind == 'f':
            with t.extractfile(m) as f: content = hashlib.file_digest(f, 'sha256').hexdigest()
            size += m.size
        h.update(json.dumps([m.name, kind, m.uid, m.gid, m.mode, content], separators=(',', ':')).encode() + b'\n')
    if h.hexdigest() != expected['tree_sha256'] or size != expected['bytes']:
        raise ValueError('archive content differs from cold volume')
    return members
if mode == 'snapshot':
    before = inventory()
    if shutil.disk_usage(backup).free < before['bytes'] * 2 + 64 * 1024 * 1024:
        raise ValueError('insufficient snapshot space')
    with archive.open('xb') as f:
        os.chmod(archive, 0o600)
        with tarfile.open(fileobj=f, mode='w', dereference=True) as t:
            for p in [root, *sorted(root.rglob('*'))]:
                t.add(p, arcname=str(p.relative_to(root)), recursive=False)
        f.flush(); os.fsync(f.fileno())
    fd = os.open(backup, os.O_RDONLY); os.fsync(fd); os.close(fd)
    if inventory() != before:
        raise ValueError('volume changed during snapshot')
    expected = dict(before, sha256=digest(archive))
if not expected or archive.is_symlink() or digest(archive) != expected['sha256']:
    raise ValueError('snapshot integrity mismatch')
with archive.open('rb') as f:
    with tarfile.open(fileobj=f, mode='r:') as t:
        members = validate(t)
        if mode == 'restore':
            for p in root.iterdir():
                if p.is_dir() and not p.is_symlink(): shutil.rmtree(p)
                else: p.unlink()
            t.extractall(root, members=members, numeric_owner=True, filter='fully_trusted')
            os.sync()
            if inventory() != {k: expected[k] for k in ('tree_sha256', 'bytes')}:
                raise ValueError('restored volume differs from snapshot')
print(json.dumps(expected))
'''


def _schema_upgrade_path(graph, current, target):
    parents = graph.get("parents", {})
    if graph.get("heads") != [target] or current == target or current not in parents or target not in parents:
        raise HarnessError("schema transition requires a known ancestor and one target head")
    def ancestors(revision, visiting=None):
        visiting = set() if visiting is None else visiting
        if revision in visiting or revision not in parents:
            raise HarnessError("migration graph is cyclic or incomplete")
        result = {revision}
        for parent in parents[revision]:
            result |= ancestors(parent, visiting | {revision})
        return result
    target_set, current_set = ancestors(target), ancestors(current)
    if current not in target_set or set(parents) != target_set:
        raise HarnessError("migration graph is divergent")
    return sorted(target_set - current_set)


def _read_schema_transition(root):
    path = root / "schema-transition.json"
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise HarnessError("schema transition journal must be private and real")
    journal = _read_json(path)
    phases = {"prepared", "snapshots_complete", "migrating", "migrated", "restoring", "restored", "previous_writers_may_have_started", "writers_may_have_started", "verified", "complete", "recovered"}
    if journal.get("schema_version") != "dev-schema-transition.v1" or journal.get("phase") not in phases or not re.fullmatch(r"upgrade-[0-9]+", str(journal.get("operation_id", ""))):
        raise HarnessError("invalid schema transition journal; recovery required")
    for key in ("previous", "target"):
        if not isinstance(journal.get(key), dict):
            raise HarnessError("schema journal manifest is missing")
        _validate_manifest(journal[key])
    superseded = journal.get("superseded_targets")
    if superseded is not None:
        if not isinstance(superseded, list) or not all(isinstance(item, dict) for item in superseded):
            raise HarnessError("invalid superseded schema target list")
        seen_ids = {journal["previous"]["manifest_id"], journal["target"]["manifest_id"]}
        for item in superseded:
            _validate_manifest(item)
            if item["manifest_id"] in seen_ids:
                raise HarnessError("duplicate or active entry in superseded schema targets")
            seen_ids.add(item["manifest_id"])
            if item["migration_head"] != journal["target"]["migration_head"]:
                raise HarnessError("superseded schema target migration_head mismatch")
            for component in ("database", "storage", "temporal"):
                if item["components"][component]["digest"] != journal["target"]["components"][component]["digest"]:
                    raise HarnessError(f"superseded schema target stateful image mismatch: {component}")
    if set(journal.get("volumes", {})) != {"graf-dev-postgres-data", "graf-dev-minio-data"}:
        raise HarnessError("invalid schema transition volume pair")
    return journal


def _assert_schema_recovery_target(root: Path, journal: Optional[Dict[str, Any]], candidate: Dict[str, Any], *, require_stateful_digests: bool = True, require_distinct_manifest: bool = False) -> None:
    if not journal or journal["phase"] != "writers_may_have_started":
        raise HarnessError("schema recovery target replacement requires phase writers_may_have_started")
    previous = journal["previous"]
    target = journal["target"]
    expected_manifest_id = f"dev-{candidate['source_sha'][:12]}"
    if candidate["manifest_id"] != expected_manifest_id:
        raise HarnessError("replacement target manifest_id does not match its source_sha")
    if require_distinct_manifest:
        if candidate["manifest_id"] == target["manifest_id"] or candidate["source_sha"] == target["source_sha"]:
            raise HarnessError("replacement target manifest must differ from the current transition target")
        superseded_ids = {item["manifest_id"] for item in journal.get("superseded_targets", [])}
        if candidate["manifest_id"] == previous["manifest_id"] or candidate["manifest_id"] in superseded_ids:
            raise HarnessError("replacement target manifest cannot reuse previous or superseded targets")
    if candidate.get("parent_manifest_id") != previous["manifest_id"]:
        raise HarnessError("replacement target parent_manifest_id must match the transition previous manifest")
    if candidate["migration_head"] != target["migration_head"]:
        raise HarnessError("replacement target manifest must keep the exact same migration_head")
    if require_stateful_digests:
        for component in ("database", "storage", "temporal"):
            if candidate["components"][component]["digest"] != target["components"][component]["digest"]:
                raise HarnessError(f"replacement target cannot change stateful image: {component}")
    receipt_path = root / "rollback-required.json"
    if receipt_path.exists() or receipt_path.is_symlink():
        _checked_state_path(receipt_path, file=True)
        receipt = _read_json(receipt_path)
        if "operation" in receipt:
            raise HarnessError("unfinished ordinary operation blocks schema recovery target replacement")
        if receipt.get("schema_version") != "dev-rollback-required.v1" or receipt.get("status") != "rollback_required":
            raise HarnessError("rollback-required receipt is invalid")
        allowed_targets = (target, *journal.get("superseded_targets", []))
        if not any(
            receipt.get("manifest_id") == item["manifest_id"] and receipt.get("source_sha") == item["source_sha"]
            for item in allowed_targets
        ):
            raise HarnessError("rollback-required receipt does not match the active schema transition target")


def _assert_no_schema_transition(root):
    journal = _read_schema_transition(root)
    if journal and journal["phase"] not in {"complete", "recovered"}:
        raise HarnessError("unfinished schema transition; use recover-schema from its target checkout")


def _same_pinned_manifest(left, right):
    mutable = {"status", "health", "promoted_at"}
    return ({key: value for key, value in left.items() if key not in mutable}
            == {key: value for key, value in right.items() if key not in mutable})


def _assert_no_ordinary_operation(root):
    path = root / "rollback-required.json"
    if path.exists() or path.is_symlink():
        raise HarnessError("unfinished Dev operation; repeat its exact live promote/rollback")


def _read_ordinary_operation(root):
    path = root / "rollback-required.json"
    if not path.exists() and not path.is_symlink():
        return None
    _checked_state_path(path, file=True)
    receipt = _read_json(path)
    operation = receipt.get("operation")
    if (receipt.get("schema_version") != "dev-rollback-required.v1"
            or receipt.get("status") != "rollback_required" or not isinstance(operation, dict)):
        raise HarnessError("rollback receipt has no verified ordinary operation; explicit recovery required")
    required = {"id", "kind", "previous", "target", "previous_runtime", "previous_was_live",
                "app_was_running", "backup", "backup_digest", "controller_manifest",
                "controller_pid", "controller_start", "checkouts", "target_record"}
    if (not required.issubset(operation) or operation["kind"] not in {"promote", "rollback"}
            or not re.fullmatch(r"ordinary-[0-9]+-[0-9]+", str(operation["id"]))
            or type(operation["controller_pid"]) is not int or operation["controller_pid"] <= 0
            or not isinstance(operation["controller_start"], str) or not operation["controller_start"]):
        raise HarnessError("ordinary operation identity is invalid")
    for key in ("previous_was_live", "app_was_running"):
        if type(operation[key]) is not bool:
            raise HarnessError("ordinary operation launch state is invalid")
    for key in ("target", "controller_manifest", "previous"):
        value = operation[key]
        if key == "previous" and value is None:
            continue
        if not isinstance(value, dict):
            raise HarnessError("ordinary operation manifest is invalid")
        _validate_manifest(value)
    target = operation["target"]
    if operation["target_record"] is not None:
        if not isinstance(operation["target_record"], dict):
            raise HarnessError("ordinary target record is invalid")
        _validate_manifest(operation["target_record"])
        if not _same_pinned_manifest(operation["target_record"], target):
            raise HarnessError("ordinary target record differs from its pinned target")
    if receipt.get("manifest_id") != target["manifest_id"] or receipt.get("source_sha") != target["source_sha"]:
        raise HarnessError("ordinary receipt differs from its pinned target")
    previous = operation["previous"]
    controller_source = operation.get("controller_source_sha")
    if "controller_source_sha" in operation:
        if (set(operation) != required | {"controller_source_sha"}
                or not isinstance(controller_source, str) or not SHA_RE.fullmatch(controller_source)
                or controller_source == target["source_sha"] or operation["kind"] != "promote"
                or previous is None or not _same_pinned_manifest(previous, target)
                or operation["previous_was_live"] or operation["app_was_running"]
                or not isinstance(operation["previous_runtime"], dict)):
            raise HarnessError("split controller requires a stopped same-active promotion")
        runtime = operation["previous_runtime"]
        if (type(runtime.get("pid")) is not int or runtime["pid"] <= 0
                or not isinstance(runtime.get("command"), str) or not runtime["command"]
                or not isinstance(runtime.get("start_token"), str) or not runtime["start_token"]):
            raise HarnessError("split controller predecessor identity is invalid")
    controller = target if operation["kind"] == "promote" else previous
    if controller is None or not _same_pinned_manifest(controller, operation["controller_manifest"]):
        raise HarnessError("ordinary controller manifest differs from its command")
    if operation["previous_runtime"] is not None and not isinstance(operation["previous_runtime"], dict):
        raise HarnessError("ordinary operation previous runtime is invalid")
    if previous is None and (operation["previous_runtime"] is not None or operation["previous_was_live"]):
        raise HarnessError("first installation has an unknown predecessor")
    if operation["previous_was_live"] and operation["previous_runtime"] is None:
        raise HarnessError("ordinary operation lost its previous live runtime")
    if (operation["previous_runtime"] is not None
            and operation["previous_runtime"].get("source_sha") != previous["source_sha"]):
        raise HarnessError("ordinary previous runtime differs from its pinned manifest")
    checkouts = operation["checkouts"]
    roles = {"controller", "target"} | ({"previous"} if previous is not None else set())
    if not isinstance(checkouts, dict) or set(checkouts) != roles:
        raise HarnessError("ordinary operation checkouts are invalid")
    for role in roles:
        record = checkouts[role]
        manifest = operation["controller_manifest"] if role == "controller" else operation[role]
        if (not isinstance(record, dict) or not isinstance(record.get("root"), str)
                or not Path(record["root"]).is_absolute()
                or record.get("source_sha") != (controller_source if role == "controller" and controller_source else manifest["source_sha"])
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(record.get("digest", "")))):
            raise HarnessError("ordinary operation checkout identity is invalid")
        if not _checked_state_path(Path(record["root"])).is_dir():
            raise HarnessError("pinned ordinary checkout is missing")
    if controller_source and checkouts["previous"] != checkouts["target"]:
        raise HarnessError("stopped recovery requires one pinned runtime checkout")
    if (operation["previous_runtime"] is not None
            and str(operation["previous_runtime"].get("runtime_definition_digest", "")).lower() != checkouts["previous"]["digest"]):
        raise HarnessError("ordinary previous runtime differs from its pinned definition")
    backup = operation["backup"]
    if backup is not None:
        if not isinstance(backup, str) or not re.fullmatch(r"transactions/previous-[A-Za-z0-9-]+\.app", backup):
            raise HarnessError("ordinary operation backup path is invalid")
        location = _checked_state_path(root / backup)
        if (previous is None or not location.is_dir() or location.is_symlink()
                or _tree_digest(location) != operation["backup_digest"]):
            raise HarnessError("ordinary operation backup identity is invalid")
    elif operation["backup_digest"] is not None or operation["app_was_running"]:
        raise HarnessError("ordinary operation backup is missing")
    return operation


def _assert_ordinary_controller(root, manifest):
    operation = _read_ordinary_operation(root)
    if operation is None:
        return None
    held = _HELD_OPERATION_LOCK.get()
    adapter = GrafLocalAdapter(_repo_root(), root)
    if (held is None or held[:2] != (os.getpid(), root.resolve())
            or operation["controller_pid"] != os.getpid()
            or operation["controller_start"] != adapter._process_start_token(os.getpid())
            or not any(value is not None and _same_pinned_manifest(value, manifest)
                       for value in (operation["previous"], operation["target"]))):
        raise HarnessError("ordinary operation requires its current verified controller")
    if "controller_source_sha" in operation:
        _assert_no_schema_transition(root)
        pins = operation["checkouts"]
        if Path(pins["controller"]["root"]).resolve() != adapter.root.resolve():
            raise HarnessError("stopped recovery requires its actual controller root")
        lock_info = os.fstat(held[2])
        path_info = (root / "promote.lock").lstat()
        if (lock_info.st_dev, lock_info.st_ino) != (path_info.st_dev, path_info.st_ino):
            raise HarnessError("ordinary operation lock changed")
        for role, pin in pins.items():
            source = {"source_sha": operation["controller_source_sha"]} if role == "controller" else operation[role]
            frozen = adapter._checkout_adapter(Path(pin["root"]), source)
            if frozen._runtime_definition_digest() != pin["digest"]:
                raise HarnessError("pinned recovery runtime bytes changed")
        adapter._assert_stopped_startup(Path(pins["target"]["root"]))
    return operation


def _schema_start_guard(root, source_sha):
    if _checked_state_path(root) != state_dir(live=True):
        raise HarnessError("startup requires the repository-global state directory; use dev-harness")
    journal = _read_schema_transition(root)
    if not journal or journal["phase"] in {"complete", "recovered"}:
        operation = _read_ordinary_operation(root)
        if operation is not None:
            adapter = GrafLocalAdapter(_repo_root(), root)
            pid = operation["controller_pid"]
            if (os.environ.get("GRAF_DEV_OPERATION_ID") != operation["id"]
                    or os.environ.get("GRAF_DEV_CONTROLLER_PID") != str(pid)
                    or not any(value is not None and value["source_sha"] == source_sha
                               and value["manifest_id"] == os.environ.get("GRAF_DEV_OPERATION_MANIFEST")
                               for value in (operation["target"], operation["previous"]))
                    or not adapter._pid_alive(pid)
                    or adapter._process_start_token(pid) != operation["controller_start"]):
                raise HarnessError("startup blocked by unfinished ordinary operation")
            parent = _run_command(["ps", "-p", str(os.getppid()), "-o", "ppid="], cwd=_repo_root()).strip()
            if parent != str(pid):
                raise HarnessError("ordinary startup must be a child of its recovery controller")
        return
    phase = journal["phase"]
    chosen = "target" if phase == "writers_may_have_started" else "previous" if phase == "previous_writers_may_have_started" else None
    pid = journal.get("controller_pid")
    adapter = GrafLocalAdapter(_repo_root(), root)
    if not chosen or source_sha != journal[chosen]["source_sha"] or os.environ.get("GRAF_DEV_SCHEMA_OPERATION") != journal["operation_id"] or str(pid) != os.environ.get("GRAF_DEV_SCHEMA_CONTROLLER_PID") or not isinstance(pid, int) or not adapter._pid_alive(pid) or adapter._process_start_token(pid) != journal.get("controller_start"):
        raise HarnessError("startup blocked by schema transition; use its recovery controller")
    parent = _run_command(["ps", "-p", str(os.getppid()), "-o", "ppid="], cwd=_repo_root()).strip()
    if parent != str(pid):
        raise HarnessError("schema startup must be a child of its recovery controller")



SCHEMA_STARTUP_GATE = """import os,sys
fd = int(sys.argv[1])
allowed = os.read(fd, 1) == b'1'
os.close(fd)
if not allowed: sys.exit(1)
os.execv('/bin/sh', ['sh', sys.argv[2]])
"""


class GrafLocalAdapter:
    """Explicit-opt-in adapter for the single full-stack GRAF Dev runtime."""

    def __init__(self, root: Path, state: Path):
        self.root = root
        self.state = state
        self.compose_file = root / "infra" / "docker-compose.dev.yml"
        self.start_script = root / "infra" / "scripts" / "start-dev-runtime.sh"
        self.migration_preflight = root / "infra" / "scripts" / "dev-migration-preflight.py"
        self.build_app_script = root / "apps" / "macos" / "Scripts" / "build-dev-app.sh"
        self.install_app_script = root / "apps" / "macos" / "Scripts" / "install-dev-app.sh"
        self.app_lifecycle_script = root / "apps" / "macos" / "Scripts" / "dev-app-lifecycle.swift"

    def _env(self, manifest: Dict[str, Any], *, pin_images: bool = True) -> Dict[str, str]:
        boundary = manifest["dev_boundary"]
        backend = str(boundary["backend_origin"])
        frontend = str(boundary["frontend_origin"])
        _origin_parts(backend)
        _origin_parts(frontend)
        if frontend != backend:
            raise HarnessError(
                "current GRAF adapter supports the server-rendered frontend on the backend origin"
            )
        env = os.environ.copy()
        # Clear inherited provider endpoints/secrets before adding the explicit
        # local deny-by-default values below.  This is intentionally done in a
        # separate pass so the safe empty values are not removed themselves.
        for key in tuple(env):
            if any(
                marker in key
                for marker in ("API_KEY", "TOKEN", "PASSWORD_FILE", "SECRET_FILE", "CREDENTIAL_FILE", "GITHUB_TOKEN", "MEDIASCRIBE", "LITELLM", "LANGFUSE")
            ):
                env.pop(key, None)
        env.update(
            {
                "GRAF_BACKEND_ORIGIN": backend,
                "GRAF_FRONTEND_ORIGIN": frontend,
                "GRAF_DEV_ORIGIN": backend,
                "GRAF_DEV_SOURCE_SHA": str(manifest["source_sha"]),
                "GRAF_DEV_MANIFEST_ID": str(manifest["manifest_id"]),
                "TWOBRAIN_ENV": "development",
                "TWOBRAIN_LEGACY_HEADER_AUTH_ENABLED": "true",
                "TWOBRAIN_PUBLIC_BASE_URL": backend,
                "TWOBRAIN_DATABASE_URL": "postgresql+asyncpg://twobrain_rec:twobrain_rec@127.0.0.1:54329/twobrain_rec",
                "TWOBRAIN_MINIO_ENDPOINT": "127.0.0.1:9002",
                "TWOBRAIN_MINIO_ACCESS_KEY": "twobrain_rec_api",
                "TWOBRAIN_MINIO_SECRET_KEY": "twobrain_rec_api_dev_secret",
                "TWOBRAIN_MINIO_BUCKET": "twobrain-rec-ingest",
                "TWOBRAIN_MINIO_SECURE": "false",
                "TWOBRAIN_PROCESSING_ENABLED": "true",
                "TWOBRAIN_PLAYBACK_NORMALIZATION_ENABLED": "true",
                "TWOBRAIN_PLAYBACK_NORMALIZATION_AUTOMATIC_DISPATCH_ENABLED": "true",
                "TWOBRAIN_OUTCOME_GENERATION_ENABLED": "false",
                "TWOBRAIN_BILLING_CHECKOUT_ENABLED": "false",
                "TWOBRAIN_PRODUCT_ANALYTICS_ENABLED": "false",
                "TWOBRAIN_PUBLIC_ANALYTICS_ENABLED": "false",
                "TWOBRAIN_AUTH_BASE_URL": backend,
                "TWOBRAIN_MEDIASCRIBE_BASE_URL": "",
                "TWOBRAIN_MEDIASCRIBE_API_KEY_FILE": "",
                "TWOBRAIN_LITELLM_BASE_URL": "",
                "TWOBRAIN_LITELLM_API_KEY_FILE": "",
                "TWOBRAIN_LANGFUSE_BASE_URL": "",
                "TWOBRAIN_LANGFUSE_PUBLIC_KEY": "",
                "TWOBRAIN_LANGFUSE_SECRET_KEY": "",
                "GRAF_DEV_COMPOSE_PROJECT": "graf-dev",
                "GRAF_DEV_STATE_ROOT": str(self.state),
                "GRAF_DEV_EXPECTED_MIGRATION_HEAD": str(manifest.get("migration_head", "")),
                "GRAF_DEV_DATABASE_URL": "postgresql+asyncpg://twobrain_rec:twobrain_rec@127.0.0.1:54329/twobrain_rec",
            }
        )
        # Do not let an operator's production credentials or provider endpoints
        # bleed into the explicitly local process environment.
        explicit_empty = {
            "TWOBRAIN_MEDIASCRIBE_API_KEY_FILE",
            "TWOBRAIN_LITELLM_API_KEY_FILE",
        }
        for key in tuple(env):
            if key in explicit_empty:
                continue
            if any(
                marker in key
                for marker in (
                    "API_KEY",
                    "TOKEN",
                    "PASSWORD_FILE",
                    "SECRET_FILE",
                    "CREDENTIAL_FILE",
                    "GITHUB_TOKEN",
                )
            ):
                env.pop(key, None)
        # Credentials belong to the machine-local Dev state, never to the
        # checkout (which may be shared, published or removed independently).
        env["GRAF_CREDENTIAL_ENCRYPTION_KEY_FILE"] = str(
            self.state / "secrets" / "graf_credential_encryption_key"
        )
        host, port = _origin_parts(backend)
        env["TWOBRAIN_API_HOST"] = host
        env["TWOBRAIN_API_PORT"] = str(port)
        for service, (component, variable, fallback, _source_bound) in COMPOSE_IMAGE_COMPONENTS.items():
            if pin_images:
                component_data = manifest["components"].get(component)
                if not isinstance(component_data, dict):
                    raise HarnessError(
                        f"manifest image identity is missing for {service}; rebuild the candidate"
                    )
                env[variable] = str(component_data.get("digest", ""))
            else:
                env[variable] = fallback
        return env

    def _runtime_definition_digest(self) -> str:
        digest = hashlib.sha256()
        for relative in RUNTIME_DEFINITION_PATHS:
            path = self.root / relative
            if path.is_dir():
                tracked = _run_command(
                    ["git", "ls-files", "--", relative], cwd=self.root
                ).splitlines()
                if not tracked:
                    raise HarnessError(f"runtime definition directory is empty: {relative}")
                for tracked_relative in tracked:
                    tracked_path = self.root / tracked_relative
                    if not tracked_path.is_file():
                        raise HarnessError(
                            f"runtime definition input is missing: {tracked_relative}"
                        )
                    digest.update(tracked_relative.encode("utf-8") + b"\0")
                    digest.update(tracked_path.read_bytes())
            elif path.is_file():
                digest.update(relative.encode("utf-8") + b"\0")
                digest.update(path.read_bytes())
            else:
                raise HarnessError(f"runtime definition input is missing: {relative}")
        return "sha256:" + digest.hexdigest()

    def _assert_runtime_definition_compatible(self, record: Dict[str, Any]) -> None:
        expected = str(record.get("runtime_definition_digest", ""))
        if not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", expected):
            raise HarnessError(
                "active Dev runtime predates runtime-definition binding; explicit operator cutover required"
            )
        if expected.lower() != self._runtime_definition_digest().lower():
            raise HarnessError(
                "active Dev runtime definition differs from checkout; explicit operator cutover required"
            )

    def _checkout_adapter(self, checkout: Path, manifest: Dict[str, Any], record=None):
        """Load only clean, exact-SHA tooling from this repository, before mutation."""
        checkout = checkout.resolve()
        probe = GrafLocalAdapter(checkout, self.state)
        probe._assert_source_matches_checkout(manifest)
        if _repo_identity(checkout) != _repo_identity(self.root):
            raise HarnessError("transition checkout must belong to this Git repository")
        if record is not None:
            probe._assert_runtime_definition_compatible(record)
        # Read tracked bytes explicitly: status can hide assume-unchanged files,
        # and import loaders may execute an ignored stale __pycache__.
        sources = {}
        for relative in RUNTIME_DEFINITION_PATHS:
            path = checkout / relative
            if not path.is_file() or not path.resolve().is_relative_to(checkout):
                raise HarnessError(f"transition input is not a checkout file: {relative}")
            source = path.read_bytes()
            expected = subprocess.check_output(
                ["git", "show", f"{manifest['source_sha']}:{relative}"], cwd=checkout
            )
            if source != expected:
                raise HarnessError(f"transition input differs from committed bytes: {relative}")
            sources[relative] = source
        source_path = checkout / "scripts" / "dev-harness.py"
        # The pinned startup script will run its own resolver and schema guard.
        # Probe those exact bytes before stopping anything; never patch the old guard.
        resolver_probe = (
            "import json,sys,types; p=json.load(sys.stdin); "
            "m=types.ModuleType('graf_dev_resolver_probe'); m.__file__=p['path']; "
            "exec(compile(p['source'],p['path'],'exec'),m.__dict__); "
            "print(json.dumps(str(m.global_state_dir())))"
        )
        try:
            result = subprocess.run(
                [sys.executable, "-c", resolver_probe], cwd=checkout,
                input=json.dumps({"path": str(source_path), "source": sources["scripts/dev-harness.py"].decode("utf-8")}),
                text=True, capture_output=True, timeout=15,
            )
            if result.returncode != 0 or json.loads(result.stdout) != str(self.state):
                raise ValueError()
        except (OSError, subprocess.SubprocessError, ValueError, UnicodeError):
            raise HarnessError("pinned checkout resolver does not match the adopted Dev state") from None
        module = types.ModuleType("graf_dev_transition")
        module.__file__ = str(source_path)
        exec(compile(sources["scripts/dev-harness.py"], str(source_path), "exec"), module.__dict__)
        module.HarnessError = HarnessError
        if module.RUNTIME_DEFINITION_PATHS != RUNTIME_DEFINITION_PATHS:
            raise HarnessError("transition runtime-definition contract is unsupported")
        adapter = module.GrafLocalAdapter(checkout, self.state)
        adapter._assert_supported()
        adapter._assert_source_matches_checkout(manifest)
        if record is not None:
            adapter._assert_runtime_definition_compatible(record)
        return adapter

    def _previous_adapter(self, record, manifest, checkout):
        if checkout is not None:
            return self._checkout_adapter(Path(checkout), manifest, record)
        self._assert_runtime_definition_compatible(record)
        return self

    @staticmethod
    def _assert_stopped_startup(checkout):
        # Only this inspected frozen guard supports the split-controller lane.
        for relative, expected in (
            ("scripts/dev-harness.py", "b23eddeb435140b4cbe6bebaede4a0095f889428eb8b0082df3d2fd7f737469a"),
            ("infra/scripts/start-dev-runtime.sh", "da350be23ae5b6af319ae809ecd81f9c724494fb3f6bdf4f91893df02f880486"),
        ):
            if hashlib.sha256((checkout / relative).read_bytes()).hexdigest() != expected:
                raise HarnessError("unsupported stopped-runtime startup; preserve its pinned checkout")

    @staticmethod
    def _assert_transition_compatible(previous, target):
        # This lane changes tooling/app code, not persistent service formats.
        if previous["migration_head"] != target["migration_head"] or any(
            previous["components"][key]["digest"] != target["components"][key]["digest"]
            for key in ("database", "storage", "temporal")
        ):
            raise HarnessError("cross-definition transition requires matching database schema and stateful images")

    @staticmethod
    def _assert_transition_smoke(checks, *, app_was_running=True):
        required = {
            "backend_health", "frontend_reachability", "auth_session_bootstrap",
            "representative_api", "processing_worker_readiness", "media_worker_readiness",
            "database_readiness", "storage_readiness", "temporal_readiness",
            "migration_readiness", "exact_source_sha", "app_identity", "app_presentation",
            "maintenance_readiness",
        }
        if not app_was_running:
            required.remove("app_presentation")
        if not required.issubset(checks) or any(checks[key] != "pass" for key in required):
            raise HarnessError("cross-definition transition smoke is incomplete or failed")

    def _assert_supported(self) -> None:
        _state_ownership(self.state, live=True, repository_root=self.root)
        if sys.platform != "darwin":
            raise HarnessError("live GRAF adapter requires macOS for the signed Dev app")
        for path in (
            self.compose_file,
            self.start_script,
            self.build_app_script,
            self.install_app_script,
            self.app_lifecycle_script,
        ):
            if not path.is_file():
                raise HarnessError(f"GRAF adapter input is missing: {path}")

    def _assert_source_matches_checkout(self, manifest: Dict[str, Any]) -> None:
        current_sha = _run_command(["git", "rev-parse", "HEAD"], cwd=self.root)
        if _sha(current_sha) != _sha(str(manifest["source_sha"])):
            raise HarnessError(
                "live adapter requires candidate source_sha to equal the checked-out HEAD"
            )
        if _run_command(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.root):
            raise HarnessError("live adapter requires a clean checkout; commit or stash local changes first")

    def _compose_config(self, env: Dict[str, str]) -> None:
        _run_command(
            ["docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file), "config", "--quiet"],
            cwd=self.root,
            env=env,
        )

    def _assert_manifest_images(self, manifest: Dict[str, Any], env: Dict[str, str]) -> None:
        """Fail before runtime mutation unless every manifest image is locally exact."""
        expected_sha = str(manifest["source_sha"])
        for service, (component, variable, _fallback, source_bound) in COMPOSE_IMAGE_COMPONENTS.items():
            component_data = manifest["components"].get(component)
            if not isinstance(component_data, dict):
                raise HarnessError(
                    f"manifest image identity is missing for {service}; rebuild the candidate"
                )
            expected_image = str(component_data.get("digest", ""))
            if env.get(variable) != expected_image:
                raise HarnessError(f"Dev image pin is missing for {service}")
            try:
                observed_image = _run_command(
                    ["docker", "image", "inspect", "--format", "{{.Id}}", expected_image],
                    cwd=self.root,
                    env=env,
                ).strip()
            except HarnessError as exc:
                raise HarnessError(
                    f"required Dev image is unavailable for {service}; "
                    f"rehydrate manifest {manifest['manifest_id']}"
                ) from exc
            if observed_image.lower() != expected_image.lower():
                raise HarnessError(f"Dev image identity mismatch for {service}")
            if source_bound:
                observed_sha = _run_command(
                    [
                        "docker",
                        "image",
                        "inspect",
                        "--format",
                        '{{ index .Config.Labels "org.2brain.graf.dev.source-sha" }}',
                        expected_image,
                    ],
                    cwd=self.root,
                    env=env,
                ).strip()
                if observed_sha.lower() != expected_sha.lower():
                    raise HarnessError(f"Dev image source SHA mismatch for {service}")

    def _compose_service_ready(self, service: str, env: Dict[str, str]) -> str:
        """Return pass only for the owned Dev Compose service."""
        expected_sha = str(env.get("GRAF_DEV_SOURCE_SHA", ""))
        if not SHA_RE.fullmatch(expected_sha):
            return "fail"
        container_id = _run_command(
            ["docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file), "ps", "-q", service],
            cwd=self.root,
            env=env,
        ).strip()
        if not container_id or "\n" in container_id:
            return "fail"
        observed_sha = _run_command(
            ["docker", "inspect", "--format", "{{ index .Config.Labels \"org.2brain.graf.dev.source-sha\" }}", container_id],
            cwd=self.root,
            env=env,
        ).strip()
        if observed_sha.lower() != expected_sha.lower():
            return "fail"
        image_config = COMPOSE_IMAGE_COMPONENTS.get(service)
        if image_config is not None:
            expected_image = str(env.get(image_config[1], ""))
            if expected_image:
                observed_image = _run_command(
                    ["docker", "inspect", "--format", "{{.Image}}", container_id],
                    cwd=self.root,
                    env=env,
                ).strip()
                if observed_image.lower() != expected_image.lower():
                    return "fail"
        output = _run_command(
            ["docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file), "ps", "--format", "json", service],
            cwd=self.root,
            env=env,
        )
        try:
            value: Any = json.loads(output)
            rows = value if isinstance(value, list) else [value]
        except json.JSONDecodeError:
            rows = []
            for line in output.splitlines():
                with contextlib.suppress(json.JSONDecodeError):
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        rows.append(parsed)
        for row in rows:
            if not isinstance(row, dict):
                continue
            state = str(row.get("State", row.get("state", ""))).lower()
            health = str(row.get("Health", row.get("health", ""))).lower()
            if state == "running" and (not health or health in {"healthy", "running"}):
                return "pass"
        return "fail"

    @staticmethod
    def _tcp_ready(host: str, port: int, timeout: float = 2.0) -> str:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return "pass"
        except OSError:
            return "fail"

    def build(self, manifest: Dict[str, Any], *, allow_schema_recovery: bool = False) -> Dict[str, str]:
        recovery_journal = None
        if allow_schema_recovery:
            recovery_journal = _read_schema_transition(self.state)
            _assert_schema_recovery_target(
                self.state,
                recovery_journal,
                manifest,
                require_stateful_digests=False,
                require_distinct_manifest=True,
            )
        else:
            _assert_no_ordinary_operation(self.state)
        self._assert_supported()
        self._assert_source_matches_checkout(manifest)
        env = self._env(manifest, pin_images=False)
        self._compose_config(env)
        _run_command(
            ["uv", "run", "python", "-c", "import twobrain_rec_server"],
            cwd=self.root / "apps" / "server",
            env=env,
        )
        _run_command(
            [
                "docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file),
                "build", "--build-arg", f"GRAF_DEV_SOURCE_SHA={manifest['source_sha']}",
                "api", "rec-migrate", "rec-processing-worker", "rec-maintenance", "rec-media-worker",
            ],
            cwd=self.root,
            env=env,
        )
        _run_command(
            [
                "docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file),
                "pull", "--quiet", "--policy", "missing", "rec-temporal", "rec-postgres",
            ],
            cwd=self.root,
            env=env,
        )
        _run_command(
            [
                "docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file),
                "pull", "--quiet", "--policy", "missing", "rec-minio", "rec-minio-init",
            ],
            cwd=self.root,
            env=env,
        )
        resolved_digests: Dict[str, str] = {}
        for service, (component_name, _variable, image_ref, _source_bound) in COMPOSE_IMAGE_COMPONENTS.items():
            digest = _run_command(
                ["docker", "image", "inspect", "--format", "{{.Id}}", image_ref],
                cwd=self.root,
                env=env,
            ).strip()
            if not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
                raise HarnessError(f"Dev image digest is invalid for {service}")
            resolved_digests[component_name] = digest
        if recovery_journal is not None:
            for component_name in ("database", "storage", "temporal"):
                if resolved_digests[component_name] != recovery_journal["target"]["components"][component_name]["digest"]:
                    raise HarnessError(f"replacement target cannot change stateful image: {component_name}")
        for service, (component_name, _variable, _image_ref, _source_bound) in COMPOSE_IMAGE_COMPONENTS.items():
            digest = resolved_digests[component_name]
            manifest["components"][component_name]["digest"] = digest
            _run_command(
                [
                    "docker", "image", "tag", digest,
                    f"graf-dev-immutable:{manifest['manifest_id']}-{component_name.replace('_', '-')}",
                ],
                cwd=self.root,
                env=env,
            )
        manifest["components"]["frontend"]["digest"] = manifest["components"]["backend"]["digest"]
        manifest["components"]["worker"]["digest"] = manifest["components"]["processing_worker"]["digest"]
        artifact_root = self.state / "artifacts" / str(manifest["manifest_id"])
        artifact_root.mkdir(parents=True, exist_ok=True)
        # The immutable image archive belongs to the rollback target and is
        # created by promote, not by every candidate build (Feature 269 R1/R2).
        build_dir = artifact_root / "build"
        app_bundle = artifact_root / "GRAF Dev.app"
        env.update(
            {
                "GRAF_DEV_BUILD_DIR": str(build_dir),
                "GRAF_DEV_APP_BUNDLE": str(app_bundle),
            }
        )
        _run_command(["sh", str(self.build_app_script)], cwd=self.root, env=env)
        if not app_bundle.is_dir():
            raise HarnessError("GRAF Dev builder did not produce GRAF Dev.app")
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(build_dir)
        signing_identity, designated_requirement, entitlements_digest = self._measure_signed_app_identity(app_bundle)
        manifest["app_identity"].update(
            {
                "signing_identity": signing_identity,
                "designated_requirement": designated_requirement,
                "entitlements_digest": entitlements_digest,
            }
        )
        manifest["components"]["macos_app"]["digest"] = _tree_digest(app_bundle)
        # The fresh candidate must survive until it is promoted; everything
        # outside the active/target pair and the candidate is stale.
        active = _load_active(self.state)
        target, blocked = self._rollback_target(active)
        # Without a proven rollback target, retention cannot tell recovery
        # material from stale material, so nothing is removed while a rollback
        # is still required.
        if not allow_schema_recovery and blocked is None:
            self._apply_retention(active, target, keep_extra=(str(manifest["manifest_id"]),))
        return {"mode": "live", "app_bundle_digest": manifest["components"]["macos_app"]["digest"]}

    def rehydrate(self, manifest: Dict[str, Any]) -> Dict[str, str]:
        """Restore archived exact image IDs without rebuilding the candidate."""
        _assert_no_ordinary_operation(self.state)
        self._assert_supported()
        self._assert_source_matches_checkout(manifest)
        archive = self.state / "artifacts" / str(manifest["manifest_id"]) / "runtime-images.tar"
        if not archive.is_file():
            raise HarnessError("immutable Dev image archive is unavailable; rebuild a new candidate")
        _run_command(
            ["docker", "image", "load", "--input", str(archive)],
            cwd=self.root,
            env=self._env(manifest, pin_images=False),
        )
        env = self._env(manifest)
        self._assert_manifest_images(manifest, env)
        return {"mode": "live", "images": "rehydrated"}

    def _ensure_rollback_archive(self, manifest: Optional[Dict[str, Any]]) -> None:
        """Archive the future rollback target exactly once, before publishing.

        Feature 269 keeps one immutable archive on disk: the target manifest of
        the active candidate.  Its images are still loaded because they served
        the runtime until this operation, so the archive can be created here.
        """
        if manifest is None:
            return
        artifact_root = self.state / "artifacts" / str(manifest["manifest_id"])
        artifact_root.mkdir(parents=True, exist_ok=True)
        archive = artifact_root / "runtime-images.tar"
        if archive.is_file():
            # Reuse is safe only when the archive is complete: a truncated or
            # unreadable file must be rebuilt instead of being trusted as
            # rollback material.
            if archive.stat().st_size > 0 and tarfile.is_tarfile(archive):
                return
            archive.unlink()
        env = self._env(manifest, pin_images=False)
        # The predecessor manifest owns the definition of what it ran: a newer
        # checkout may add a component this manifest legitimately lacks, and
        # reading the current definition would then demand an image the rollback
        # target never had.  Only image components are archived; the app bundle
        # has its own digest and is not a container image.
        image_components = {
            component for component, _variable, _fallback, _source_bound in COMPOSE_IMAGE_COMPONENTS.values()
        }
        components = manifest.get("components") or {}
        digests = sorted(
            {
                str(components[name]["digest"])
                for name in components
                if name in image_components and components[name].get("digest")
            }
        )
        for digest in digests:
            try:
                observed = _run_command(
                    ["docker", "image", "inspect", "--format", "{{.Id}}", digest],
                    cwd=self.root,
                    env=env,
                ).strip()
            except HarnessError as exc:
                raise HarnessError(
                    "rollback target images are unavailable; refusing to publish the candidate"
                ) from exc
            if observed.lower() != digest.lower():
                raise HarnessError(
                    "rollback target image identity changed; refusing to publish the candidate"
                )
        temporary_archive = artifact_root / ".runtime-images.tar.tmp"
        with contextlib.suppress(FileNotFoundError):
            temporary_archive.unlink()
        try:
            _run_command(
                ["docker", "image", "save", "--output", str(temporary_archive), *digests],
                cwd=self.root,
                env=env,
            )
            os.replace(temporary_archive, archive)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary_archive.unlink()

    def _live_state_owns_tags(self, manifest_ids) -> bool:
        """Fixtures never own shared tags, regardless of copied manifest IDs."""
        return not _state_ownership(self.state)

    def _rollback_target(self, active: Optional[Dict[str, Any]]) -> tuple:
        """Return the recorded rollback target and why it is unusable.

        The parent manifest of the active candidate is the only material an
        automatic rollback can restore.  A caller that removes files must know
        whether that parent is proven present and intact before deciding what is
        stale, so an unusable target is reported instead of being silently
        treated as absent.
        """
        if not active or not active.get("parent_manifest_id"):
            return None, None
        target_id = _safe_id(str(active["parent_manifest_id"]), "manifest_id")
        target_path = _manifest_path(self.state, target_id)
        if not target_path.exists():
            return None, f"rollback manifest missing: {target_id}"
        candidate = _read_json(target_path)
        try:
            _validate_manifest(candidate)
        except HarnessError as exc:
            return None, f"rollback manifest invalid: {target_id}: {exc}"
        if candidate.get("manifest_id") != target_id:
            return None, f"rollback manifest identity differs: {target_id}"
        return candidate, None

    def _pending_candidate_ids(self, active: Optional[Dict[str, Any]]) -> tuple:
        """Return manifests that are built but not promoted yet.

        A build keeps its candidate until it is promoted, and the documented
        cleanup command may run in between.  Retention must therefore not treat
        a ready candidate as stale merely because it is neither the active
        manifest nor its recorded parent.
        """
        directory = self.state / "manifests"
        if not directory.is_dir():
            return ()
        active_id = str(active.get("manifest_id")) if active else None
        pending = []
        for path in sorted(directory.glob("*.json")):
            if path.is_symlink():
                continue
            try:
                manifest = _read_json(path)
            except HarnessError:
                continue
            manifest_id = str(manifest.get("manifest_id") or "")
            if manifest_id and manifest_id != active_id and str(manifest.get("status")) == "ready":
                pending.append(manifest_id)
        return tuple(pending)

    def _apply_retention(
        self,
        active_manifest: Optional[Dict[str, Any]],
        target_manifest: Optional[Dict[str, Any]],
        *,
        keep_extra: tuple = (),
        dry_run: bool = False,
        removed: Optional[list] = None,
        partial_reasons: Optional[list] = None,
    ) -> Dict[str, set]:
        """Delete artifact sets outside the policy; never fail the operation.

        Tag removal is best effort: the Dev runtime is already healthy, so a
        Docker hiccup must be reported as a partial result instead of undoing a
        successful build, promotion or rollback.
        """
        _assert_no_ordinary_operation(self.state)
        removed = removed if removed is not None else []
        partial_reasons = partial_reasons if partial_reasons is not None else []
        # Validate before deleting local files, including direct adapter callers.
        _state_ownership(self.state)
        active_id = str(active_manifest["manifest_id"]) if active_manifest else None
        target_id = str(target_manifest["manifest_id"]) if target_manifest else None
        keep = _retention_keep(active_id, target_id, keep_extra)
        artifacts = self.state / "artifacts"
        removed_manifests: list[str] = []
        if artifacts.is_dir():
            for child in sorted(artifacts.iterdir()):
                if not child.is_dir() or child.is_symlink():
                    continue
                if child.name not in keep:
                    removed_manifests.append(child.name)
                    _remove_within_state(child, self.state, "artifact_set", removed, dry_run=dry_run)
                    continue
                keep_for_manifest = keep.get(child.name, set())
                build_dir = child / "build"
                if build_dir.exists():
                    _remove_within_state(build_dir, self.state, "build_dir", removed, dry_run=dry_run)
                # An interrupted archive save leaves a large temporary file that
                # the policy never retains.
                for temporary in sorted(child.glob("*.tmp")):
                    _remove_within_state(temporary, self.state, "archive_temp", removed, dry_run=dry_run)
                archive = child / "runtime-images.tar"
                if archive.exists() and "archive" not in keep_for_manifest:
                    # A consumed archive: the active manifest keeps only its app
                    # bundle, and the rollback archive belongs to its parent.
                    _remove_within_state(archive, self.state, "archive", removed, dry_run=dry_run)
        transactions = self.state / "transactions"
        if transactions.is_dir():
            for child in sorted(transactions.glob("previous-*.app")):
                _remove_within_state(child, self.state, "app_backup", removed, dry_run=dry_run)
        env_manifest = active_manifest or target_manifest
        tag_owners: Dict[str, str] = {}
        for manifest_id in sorted(removed_manifests):
            for _service, (component, _variable, _fallback, _source_bound) in COMPOSE_IMAGE_COMPONENTS.items():
                tag_owners[f"graf-dev-immutable:{manifest_id}-{component.replace('_', '-')}"] = manifest_id
        # A previous prune may have removed the artifact directories but failed
        # to remove their tags, for example while Docker was unavailable; those
        # tags are retried instead of being reported as success forever.
        for tag in _retained_tag_backlog(self.state):
            tag_owners.setdefault(tag, "")
        if tag_owners and env_manifest is not None:
            if self._live_state_owns_tags({owner for owner in tag_owners.values() if owner}):
                partial_reasons.append(
                    "image tags retained: manifests belong to the repository-global state"
                )
            else:
                env = self._env(env_manifest, pin_images=False)
                for tag in sorted(tag_owners):
                    if dry_run:
                        # A dry run reports the plan; it must not change the host.
                        removed.append({"path": tag, "bytes": 0, "kind": "image_tag"})
                        continue
                    try:
                        _run_command(["docker", "image", "rm", tag], cwd=self.root, env=env)
                    except HarnessError:
                        partial_reasons.append(f"image tag retained: {tag}")
                    else:
                        removed.append({"path": tag, "bytes": 0, "kind": "image_tag"})
        return keep

    def _cleanup_schema_snapshots(self, *, keep_operation: Optional[str] = None, dry_run: bool = False) -> list:
        """Delete cold volume snapshots of finished schema transitions."""
        _assert_no_ordinary_operation(self.state)
        directory = self.state / "schema-transactions"
        removed: list = []
        if not directory.is_dir():
            return removed
        for child in sorted(directory.iterdir()):
            if keep_operation and child.name == keep_operation:
                continue
            _remove_within_state(child, self.state, "schema_snapshot", removed, dry_run=dry_run)
        return removed

    def estimate_or_apply_prune(self, *, dry_run: bool) -> tuple:
        """Compute the retention plan and optionally apply it under the state lock."""
        _assert_no_ordinary_operation(self.state)
        active = _load_active(self.state)
        target, blocked_reason = self._rollback_target(active)
        removed: list = []
        partial_reasons: list = []
        if blocked_reason is not None:
            partial_reasons.append(f"prune blocked: {blocked_reason}")
            return removed, partial_reasons, []
        keep = self._apply_retention(
            active,
            target,
            keep_extra=self._pending_candidate_ids(active),
            dry_run=dry_run,
            removed=removed,
            partial_reasons=partial_reasons,
        )
        journal = _read_schema_transition(self.state)
        keep_operation = journal["operation_id"] if journal and journal["phase"] not in {"complete", "recovered"} else None
        removed.extend(self._cleanup_schema_snapshots(keep_operation=keep_operation, dry_run=dry_run))
        return removed, partial_reasons, _retention_kept_paths(self.state, keep)


    def _measure_signed_app_identity(self, app_bundle: Path) -> tuple[str, str, str]:
        """Read signing facts from the final bundle, never from configuration."""
        details = _run_command_combined(
            ["codesign", "-dv", "--verbose=4", str(app_bundle)], cwd=self.root
        )
        authorities = re.findall(r"^Authority=(.+)$", details, re.MULTILINE)
        if not authorities or not authorities[0].strip():
            raise HarnessError("signed Dev app has no codesign authority")
        requirement_output = _run_command_combined(
            ["codesign", "-dr", "-", str(app_bundle)], cwd=self.root
        )
        requirement_match = re.search(r"^designated => (.+)$", requirement_output, re.MULTILINE)
        if not requirement_match or not requirement_match.group(1).strip():
            raise HarnessError("signed Dev app has no designated requirement")
        # codesign stderr includes the bundle path; identity comes only from the plist.
        entitlements = _run_command(
            ["codesign", "-d", "--entitlements", ":-", str(app_bundle)], cwd=self.root
        )
        try:
            values = plistlib.loads(entitlements.encode("utf-8"))
            if not isinstance(values, dict):
                raise ValueError("entitlements must be a dictionary")
            canonical = plistlib.dumps(values, sort_keys=True).decode("utf-8")
        except Exception as exc:
            raise HarnessError("signed Dev app has no readable entitlements") from exc
        return authorities[0].strip(), requirement_match.group(1).strip(), _digest(canonical)

    def _runtime_record(self) -> Path:
        return self.state / "runtime.json"

    def _pid_alive(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except (OSError, ProcessLookupError):
            return False
        # macOS keeps a terminated child as a zombie until its parent reaps it;
        # kill(pid, 0) still succeeds for that interval. Treat Z state as
        # stopped so promotion can recover without signalling a new process.
        try:
            state = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "stat="],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            return False
        return bool(state) and not state.startswith("Z")

    @staticmethod
    def _parse_ps_lstart(value: str) -> Optional[dt.datetime]:
        months = {
            "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
            "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
        }
        match = re.fullmatch(
            r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+([A-Z][a-z]{2})\s+(\d{1,2})\s+"
            r"(\d{2}):(\d{2}):(\d{2})\s+(\d{4})",
            value.strip(),
        )
        if not match or match.group(1) not in months:
            return None
        try:
            return dt.datetime(
                int(match.group(6)),
                months[match.group(1)],
                int(match.group(2)),
                int(match.group(3)),
                int(match.group(4)),
                int(match.group(5)),
            )
        except ValueError:
            return None

    def _pid_owned(self, record: Dict[str, Any]) -> bool:
        """Only signal a process whose command and start identity we recorded."""
        pid = record.get("pid")
        command = record.get("command")
        start_token = record.get("start_token")
        if (
            not isinstance(pid, int)
            or not isinstance(command, str)
            or not command
            or not isinstance(start_token, str)
            or not start_token
        ):
            return False
        try:
            ps_env = dict(os.environ, LC_ALL="C")
            observed = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "command="], text=True, stderr=subprocess.DEVNULL, env=ps_env
            ).strip()
            observed_start = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "lstart="], text=True, stderr=subprocess.DEVNULL, env=ps_env
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            return False
        if command not in observed:
            return False
        if observed_start == start_token:
            return True
        started_at = record.get("started_at")
        if not isinstance(started_at, str) or not started_at:
            return False
        observed_local = self._parse_ps_lstart(observed_start)
        recorded_local = self._parse_ps_lstart(start_token)
        if observed_local is None or recorded_local is None:
            return False
        try:
            parsed_started_at = dt.datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        if parsed_started_at.tzinfo is None:
            return False
        recorded_utc = parsed_started_at.astimezone(dt.timezone.utc)
        if not any(
            abs((observed_local.replace(fold=fold).astimezone(dt.timezone.utc) - recorded_utc).total_seconds()) <= 2.0
            for fold in (0, 1)
        ):
            return False
        offset_seconds = (recorded_local - recorded_utc.replace(tzinfo=None)).total_seconds()
        return abs(offset_seconds) <= 14 * 3600 + 2 and abs(offset_seconds - round(offset_seconds / 900) * 900) <= 2.0

    def _process_start_token(self, pid: int) -> str:
        try:
            token = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "lstart="],
                text=True,
                stderr=subprocess.DEVNULL,
                env=dict(os.environ, LC_ALL="C"),
            ).strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            raise HarnessError(f"could not prove Dev backend start time for pid {pid}") from exc
        if not token:
            raise HarnessError(f"Dev backend pid {pid} has no process start identity")
        return token

    def _process_command(self, pid: int) -> str:
        """Capture the post-exec command used for ownership checks."""
        try:
            command = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "command="],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            raise HarnessError(f"could not prove Dev backend command for pid {pid}") from exc
        if not command:
            raise HarnessError(f"Dev backend pid {pid} has no process command")
        return command

    def _stop_previous(self) -> None:
        if not self._runtime_record().exists():
            return
        record = _read_json(self._runtime_record())
        pid = record.get("pid")
        if not isinstance(pid, int) or not self._pid_alive(pid):
            return
        if not self._pid_owned(record):
            raise HarnessError(f"refusing to terminate unverified Dev backend pid {pid}")
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return
        deadline = time.monotonic() + RUNTIME_CLEANUP_TIMEOUT_SECONDS
        while self._pid_alive(pid) and time.monotonic() < deadline:
            time.sleep(PROBE_RETRY_DELAY_SECONDS)
        if self._pid_alive(pid):
            raise HarnessError(
                f"previous Dev backend pid {pid} did not exit after SIGTERM; refusing to start another"
            )

    def _runtime_is_live(self, record: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(record, dict):
            return False
        pid = record.get("pid")
        return isinstance(pid, int) and self._pid_alive(pid) and self._pid_owned(record)

    def _start_backend(self, manifest: Dict[str, Any], env: Dict[str, str]) -> None:
        journal = _read_schema_transition(self.state)
        if journal and journal["phase"] not in {"complete", "recovered"}:
            phase = "writers_may_have_started" if manifest["source_sha"] == journal["target"]["source_sha"] else "previous_writers_may_have_started"
            if getattr(self, "_schema_operation", None) != journal["operation_id"] or journal["phase"] != phase:
                raise HarnessError("backend start requires the schema recovery controller")
        schema_pending = journal is not None and journal["phase"] not in {"complete", "recovered"}
        ordinary = None if schema_pending else _assert_ordinary_controller(self.state, manifest)
        if ordinary is not None:
            env = dict(env, GRAF_DEV_OPERATION_ID=ordinary["id"],
                       GRAF_DEV_CONTROLLER_PID=str(os.getpid()),
                       GRAF_DEV_OPERATION_MANIFEST=manifest["manifest_id"])
        gated = schema_pending or ordinary is not None
        gate_read, gate_write = os.pipe() if gated else (None, None)
        command = [sys.executable, "-c", SCHEMA_STARTUP_GATE, str(gate_read), str(self.start_script)] if gated else ["sh", str(self.start_script)]
        runtime = self._runtime_record()
        log_path = self.state / "logs" / "backend.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = log_path.open("a", encoding="utf-8")
        try:
            process = subprocess.Popen(
                command,
                cwd=str(self.root),
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                pass_fds=(gate_read,) if gated else (),
            )
        except OSError as exc:
            if gate_write is not None:
                os.close(gate_write)
            raise HarnessError(f"could not start local backend: {exc}") from exc
        finally:
            log_handle.close()
            if gate_read is not None:
                os.close(gate_read)
        try:
            record = {
                    "pid": process.pid,
                    "source_sha": manifest["source_sha"],
                    "compose_project": "graf-dev",
                    "services": ["api", "rec-processing-worker", "rec-maintenance", "rec-media-worker"],
                    "images": {
                        service: env[variable]
                        for service, (_component, variable, _fallback, _source_bound) in COMPOSE_IMAGE_COMPONENTS.items()
                        if variable in env
                    },
                    "runtime_definition_digest": self._runtime_definition_digest(),
                    "runtime_mode": "compose",
                    "started_at": now(),
                    "command": "sh " + str(self.start_script) if gated else self._process_command(process.pid),
                    "start_token": self._process_start_token(process.pid),
                }
            _write_json(runtime, record)
            if gate_write is not None:
                if ordinary is not None:
                    observed = _assert_ordinary_controller(self.state, manifest)
                    if observed != ordinary:
                        raise HarnessError("ordinary operation changed before startup admission")
                    if "controller_source_sha" in ordinary:
                        pin = ordinary["checkouts"]["target"]
                        if (self.root.resolve() != Path(pin["root"])
                                or _read_json(runtime) != record or record["pid"] != process.pid
                                or record["command"] != "sh " + str(self.start_script)
                                or record["start_token"] != self._process_start_token(process.pid)
                                or process.poll() is not None):
                            raise HarnessError("stopped startup runtime readback differs from its gate child")
                os.write(gate_write, b"1")
        finally:
            if gate_write is not None:
                os.close(gate_write)
        try:
            self._wait_runtime_ready(manifest, env)
        except HarnessError:
            with contextlib.suppress(OSError):
                process.terminate()
            try:
                process.wait(timeout=RUNTIME_CLEANUP_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                _run_command(
                    ["docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file), "stop"],
                    cwd=self.root,
                    env=env,
                )
            raise

    def _wait_runtime_ready(self, manifest: Dict[str, Any], env: Dict[str, str], *, timeout: int = RUNTIME_STARTUP_TIMEOUT_SECONDS) -> None:
        """Wait for the newly started exact-SHA runtime, not an old HTTP listener.

        The loopback port can remain served by the previous Compose container
        while ``start-dev-runtime.sh`` is still recreating the stack.  A lone
        200 from ``health/live`` would therefore let promotion smoke inspect a
        stale runtime and race the startup process.  Require the API and every
        named live dependency to expose the candidate SHA before returning.
        """
        backend = str(manifest["dev_boundary"]["backend_origin"])
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(1, int(deadline - time.monotonic()))
            try:
                live_status = self._wait_http(backend, "/api/v1/health/live", timeout=min(3, remaining))
            except HarnessError:
                live_status = 0
            if live_status == 200 and all(
                self._compose_service_ready(service, env) == "pass"
                for service in RUNTIME_READY_SERVICES
            ):
                return
            time.sleep(PROBE_RETRY_DELAY_SECONDS)
        raise HarnessError("live Dev runtime did not reach exact-SHA service readiness")

    def _ensure_backend(self, manifest: Dict[str, Any], env: Dict[str, str]) -> None:
        runtime = self._runtime_record()
        if runtime.exists():
            record = _read_json(runtime)
            if record.get("source_sha") == manifest["source_sha"] and isinstance(record.get("pid"), int):
                if self._pid_alive(record["pid"]):
                    return
        self._stop_previous()
        self._start_backend(manifest, env)

    def _checked_app_bundle(self, manifest: Dict[str, Any]) -> Path:
        app_bundle = self.state / "artifacts" / str(manifest["manifest_id"]) / "GRAF Dev.app"
        if not app_bundle.is_dir():
            raise HarnessError("live promote requires the exact app bundle produced by live build")
        expected_digest = str(manifest["components"]["macos_app"]["digest"])
        actual_digest = _tree_digest(app_bundle)
        if actual_digest != expected_digest:
            raise HarnessError("live promote app bundle digest does not match the manifest")
        return app_bundle

    def _install_app(self, manifest: Dict[str, Any], env: Dict[str, str]) -> None:
        env = dict(env)
        env["GRAF_DEV_INSTALL_PATH"] = str(_dev_app_destination())
        env["GRAF_DEV_APP_SOURCE_BUNDLE"] = str(self._checked_app_bundle(manifest))
        _run_command(["sh", str(self.install_app_script)], cwd=self.root, env=env)

    def _app_is_running(self, destination: Path) -> bool:
        self._assert_dev_app_destination(destination)
        state = _run_command(
            ["swift", str(self.app_lifecycle_script), "status", str(destination)],
            cwd=self.root,
        )
        if state not in {"running", "stopped"}:
            raise HarnessError(f"unexpected Dev app lifecycle state: {state!r}")
        return state == "running"

    def _terminate_dev_app(self, destination: Path, *, expected_identity: Optional[str] = None) -> bool:
        if not self._app_is_running(destination):
            return False
        command = ["swift", str(self.app_lifecycle_script), "terminate", str(destination)]
        if expected_identity is not None:
            command.append(expected_identity)
        _run_command(command, cwd=self.root)
        deadline = time.monotonic() + APP_STOP_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if not self._app_is_running(destination):
                return True
            time.sleep(PROBE_RETRY_DELAY_SECONDS)
        if not self._app_is_running(destination):
            return True
        raise HarnessError("GRAF Dev.app did not exit after graceful termination")

    def _launch_dev_app(self, destination: Path, *, log_directory: Optional[Path] = None) -> None:
        self._assert_dev_app_destination(destination)
        if not destination.is_dir():
            raise HarnessError("installed GRAF Dev.app is missing")
        if self._app_is_running(destination):
            if log_directory is not None:
                raise HarnessError("refusing to reuse a running Dev process for fresh launch logs")
            return
        command = ["/usr/bin/open", "-n"]
        if log_directory is not None:
            command += ["--env", f"GRAF_LOG_DIRECTORY={log_directory}"]
        _run_command([*command, str(destination)], cwd=self.root)
        deadline = time.monotonic() + PROCESS_STOP_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if self._app_is_running(destination):
                return
            time.sleep(PROBE_RETRY_DELAY_SECONDS)
        if self._app_is_running(destination):
            return
        raise HarnessError("newly installed GRAF Dev.app did not launch")

    def _app_launch_identity(self, destination: Path) -> str:
        identity = _run_command(
            ["swift", str(self.app_lifecycle_script), "identity", str(destination)], cwd=self.root
        )
        if not re.fullmatch(r"[1-9][0-9]*:[0-9]+(?:\.[0-9]+)?", identity):
            raise HarnessError("installed Dev process identity is invalid")
        return identity

    def _assert_launch_tooling(self, tooling_sha: str) -> None:
        self._assert_source_matches_checkout({"source_sha": tooling_sha})
        for relative in (
            "scripts/dev-harness.py", "infra/scripts/dev-harness.sh",
            "apps/macos/Scripts/dev-app-lifecycle.swift",
            "apps/macos/Scripts/validate-packaged-app-launch.sh",
        ):
            path = self.root / relative
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(self.root.resolve()):
                raise HarnessError("launch validation tooling must be regular checkout files")
            actual = _run_command(["git", "hash-object", "--no-filters", "--", relative], cwd=self.root)
            expected = _run_command(["git", "rev-parse", f"{tooling_sha}:{relative}"], cwd=self.root)
            if actual != expected:
                raise HarnessError("launch validation tooling bytes differ from committed source")

    def _validate_launch_bundle(self, manifest: Dict[str, Any], destination: Path) -> None:
        if destination != DEV_APP_PATH or destination.resolve() != DEV_APP_PATH:
            raise HarnessError("launch validation requires /Applications/GRAF Dev.app without symlinks")
        try:
            info = plistlib.loads((destination / "Contents/Info.plist").read_bytes())
        except (OSError, ValueError, plistlib.InvalidFileException) as exc:
            raise HarnessError("installed Dev metadata is unreadable") from exc
        if (
            not isinstance(info, dict)
            or not isinstance(info.get("LSEnvironment"), dict)
            or info.get("CFBundleIdentifier") != APP_BUNDLE_ID
            or info.get("GRAFSourceSHA") != manifest["source_sha"]
            or info.get("LSEnvironment", {}).get("GRAF_APP_CHANNEL") != APP_CHANNEL
        ):
            raise HarnessError("installed Dev identity or source SHA differs from active manifest")
        if _tree_digest(destination) != manifest["components"]["macos_app"]["digest"]:
            raise HarnessError("installed Dev bytes differ from active manifest")
        _run_command(["codesign", "--verify", "--deep", "--strict", str(destination)], cwd=self.root)
        measured = self._measure_signed_app_identity(destination)
        expected = manifest["app_identity"]
        if measured != tuple(expected[key] for key in (
            "signing_identity", "designated_requirement", "entitlements_digest"
        )):
            raise HarnessError("installed Dev signing identity differs from active manifest")

    @staticmethod
    def _refresh_dev_app_registration(destination: Path) -> None:
        with contextlib.suppress(OSError):
            os.utime(destination, None)
        lsregister = Path(
            "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
            "LaunchServices.framework/Support/lsregister"
        )
        if lsregister.is_file():
            try:
                subprocess.run(
                    [str(lsregister), "-f", str(destination)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    pass_fds=_command_lock_fds(),
                )
            except subprocess.CalledProcessError as exc:
                raise HarnessError("LaunchServices registration failed") from exc

    def _snapshot_app(self) -> Optional[Path]:
        destination = _dev_app_destination()
        self._assert_dev_app_destination(destination)
        if not destination.exists():
            return None
        backup = self.state / "transactions" / f"previous-{os.getpid()}-{int(time.time() * 1000)}.app"
        backup.parent.mkdir(parents=True, exist_ok=True)
        # Keep the original in place so install-dev-app.sh can still compare
        # designated requirements before replacing it.  The copy is a local
        # rollback snapshot, never evidence or application data.
        shutil.copytree(destination, backup, symlinks=True)
        return backup

    @staticmethod
    def _assert_dev_app_destination(destination: Path) -> None:
        """Reject invalid or production app destinations before mutation."""
        _validate_dev_app_destination(destination)

    def _atomic_swap_dev_app(self, staged: Path, destination: Path) -> None:
        _run_command(
            ["swift", str(self.app_lifecycle_script), "swap", str(staged), str(destination)],
            cwd=self.root,
        )

    def _restore_app(self, backup: Optional[Path]) -> None:
        destination = _dev_app_destination()
        self._assert_dev_app_destination(destination)
        self._terminate_dev_app(destination)
        if backup is None:
            if destination.exists() or destination.is_symlink():
                discarded = destination.parent / f".{destination.name}.discard.{os.getpid()}.{time.time_ns()}"
                os.replace(destination, discarded)
                if discarded.is_dir() and not discarded.is_symlink():
                    shutil.rmtree(discarded)
                else:
                    discarded.unlink()
            return
        restored = destination.parent / f".{destination.name}.restore.{os.getpid()}.{time.time_ns()}"
        try:
            shutil.copytree(backup, restored, symlinks=True)
            if destination.is_dir() and not destination.is_symlink():
                self._atomic_swap_dev_app(restored, destination)
            else:
                os.replace(restored, destination)
            self._refresh_dev_app_registration(destination)
        finally:
            if restored.is_dir() and not restored.is_symlink():
                shutil.rmtree(restored)
            elif restored.exists() or restored.is_symlink():
                restored.unlink()

    def _restore_runtime(
        self,
        previous: Optional[Dict[str, Any]],
        previous_manifest: Optional[Dict[str, Any]],
        previous_was_live: bool,
    ) -> None:
        runtime = self._runtime_record()
        if runtime.exists():
            current = _read_json(runtime)
            pid = current.get("pid")
            if isinstance(pid, int) and self._pid_alive(pid):
                if not self._pid_owned(current):
                    raise HarnessError(f"refusing to restore over unverified Dev backend pid {pid}")
                self._stop_previous()
        if previous_was_live:
            if previous_manifest is None:
                raise HarnessError("cannot restore live Dev backend without its previous manifest")
            self._start_backend(previous_manifest, self._env(previous_manifest))
        elif previous is None:
            with contextlib.suppress(FileNotFoundError):
                runtime.unlink()
        else:
            _write_json(runtime, previous)

    def _mark_rollback_required(self, manifest: Dict[str, Any]) -> None:
        path = self.state / "rollback-required.json"
        if path.exists():
            receipt = _read_json(path)
            if "operation" in receipt:
                # Publication failure must not replace the pinned operation
                # with the old, non-resumable compensation marker.
                return
        blocked = dict(manifest)
        blocked["status"] = "rollback_required"
        blocked["health"] = {
            "result": "fail",
            "checked_at": now(),
            "checks": {"compensation": "fail"},
        }
        _validate_manifest(blocked)
        _write_json(
            self.state / "rollback-required.json",
            {
                "schema_version": "dev-rollback-required.v1",
                "status": "rollback_required",
                "manifest_id": blocked["manifest_id"],
                "source_sha": blocked["source_sha"],
                "checked_at": now(),
            },
        )
        _write_json(_manifest_path(self.state, str(blocked["manifest_id"])), blocked)

    def _schema_compose(self, manifest, *args):
        return _run_command(["docker", "compose", "-p", "graf-dev", "-f", str(self.compose_file), *args], cwd=self.root, env=self._env(manifest))

    def _schema_revision(self, manifest):
        value = self._schema_compose(manifest, "exec", "-T", "rec-postgres", "psql", "-U", "twobrain_rec", "-d", "twobrain_rec", "-At", "-c", "SELECT version_num FROM alembic_version ORDER BY version_num")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
            raise HarnessError("schema transition requires one observed database revision")
        return value

    def _schema_container_ids(self, *, running=False, operation=None):
        filters = ["label=com.docker.compose.project=graf-dev",
                   "volume=graf-dev-postgres-data", "volume=graf-dev-minio-data"]
        if operation:
            filters.append("label=pro.2brain.graf.schema-operation=" + operation)
        return sorted({cid for value in filters for cid in _run_command(
            ["docker", "ps", "-q" if running else "-aq", "--filter", value], cwd=self.root
        ).split()})

    def _schema_inventory(self, manifest, *, cold=False):
        """Inspect only bounded metadata; never return container environments."""
        volumes = {"graf-dev-postgres-data": "rec-postgres-dev-data", "graf-dev-minio-data": "rec-minio-dev-data"}
        identities = {}
        for name, key in volumes.items():
            info = json.loads(_run_command(["docker", "volume", "inspect", name], cwd=self.root))[0]
            labels = info.get("Labels") or {}
            if info.get("Name") != name or info.get("Driver") != "local" or info.get("Options") or labels.get("com.docker.compose.project") != "graf-dev" or labels.get("com.docker.compose.volume") != key:
                raise HarnessError("schema transition volume ownership mismatch")
            identities[name] = {k: info.get(k) for k in ("Name", "Driver", "CreatedAt", "Mountpoint", "Labels", "Options")}
        ids = self._schema_container_ids()
        stateful = {}
        for cid in ids:
            info = json.loads(_run_command(["docker", "inspect", cid], cwd=self.root))[0]
            labels = info.get("Config", {}).get("Labels") or {}
            running = info.get("State", {}).get("Running", False)
            mounts = {m.get("Name"): m.get("Destination") for m in info.get("Mounts", []) if m.get("Type") == "volume"}
            service = labels.get("com.docker.compose.service")
            owned = labels.get("com.docker.compose.project") == "graf-dev"
            touches = set(mounts) & set(volumes)
            if touches and (not owned or service not in {"rec-postgres", "rec-minio"}):
                raise HarnessError("unexpected container mounts a Dev state volume")
            if cold and running and (touches or owned):
                raise HarnessError("schema snapshot requires all Dev containers stopped")
            if owned and running and service in COMPOSE_IMAGE_COMPONENTS:
                component = COMPOSE_IMAGE_COMPONENTS[service][0]
                if info.get("Image") != manifest["components"][component]["digest"]:
                    raise HarnessError("running Dev image differs from manifest")
                if service in {"rec-postgres", "rec-minio", "rec-temporal"}:
                    stateful[service] = info["Image"]
                # Dev has no external provider work; inspect actual values, never log them.
                values = dict(v.split("=", 1) for v in info.get("Config", {}).get("Env", []) if "=" in v)
                if service in {"api", "rec-processing-worker", "rec-media-worker", "rec-maintenance"}:
                    empty = ("TWOBRAIN_MEDIASCRIBE_BASE_URL", "TWOBRAIN_MEDIASCRIBE_API_KEY_FILE", "TWOBRAIN_LITELLM_BASE_URL", "TWOBRAIN_LITELLM_API_KEY_FILE", "TWOBRAIN_LANGFUSE_BASE_URL", "TWOBRAIN_YANDEX_CLIENT_ID", "TWOBRAIN_VK_CLIENT_ID", "TWOBRAIN_TELEGRAM_CLIENT_ID")
                    if any(values.get(k) != "" for k in empty) or values.get("TWOBRAIN_OUTCOME_GENERATION_ENABLED") != "false" or any(values.get(k, "false") != "false" for k in ("TWOBRAIN_EMAIL_LOGIN_DELIVERY_ENABLED", "TWOBRAIN_GOOGLE_CALENDAR_ENABLED", "TWOBRAIN_BILLING_CHECKOUT_ENABLED")):
                        raise HarnessError("schema transition requires disabled external integrations")
            if owned and service in {"rec-postgres", "rec-minio"}:
                expected = {"rec-postgres": ("graf-dev-postgres-data", "/var/lib/postgresql/data"), "rec-minio": ("graf-dev-minio-data", "/data")}[service]
                data_mounts = [m for m in info.get("Mounts", []) if m.get("Destination") == expected[1]]
                if len(data_mounts) != 1 or data_mounts[0].get("Type") != "volume" or data_mounts[0].get("Name") != expected[0] or touches != {expected[0]}:
                    raise HarnessError("Dev state volume mount mismatch")
                mountpoint = identities[expected[0]].get("Mountpoint")
                if not isinstance(mountpoint, str) or not mountpoint.startswith("/") or data_mounts[0].get("Source") != mountpoint:
                    raise HarnessError("Dev data mount must expose the whole verified volume root")
                if any(m.get("Target") == expected[1] and (m.get("VolumeOptions") or {}).get("Subpath") for m in info.get("HostConfig", {}).get("Mounts", [])):
                    raise HarnessError("Dev data volume subpaths are not supported")
                if any(m.get("Destination", "").startswith(expected[1] + "/") for m in info.get("Mounts", [])):
                    raise HarnessError("nested mount hides data from the Dev snapshot")
                values = dict(v.split("=", 1) for v in info.get("Config", {}).get("Env", []) if "=" in v)
                if service == "rec-postgres" and values.get("PGDATA") != expected[1]:
                    raise HarnessError("PostgreSQL data directory differs from the Dev volume")
                if service == "rec-minio" and info.get("Config", {}).get("Cmd") != ["server", "/data", "--console-address", ":9001"]:
                    raise HarnessError("MinIO data command differs from the Dev volume")
        if not cold and set(stateful) != {"rec-postgres", "rec-minio", "rec-temporal"}:
            raise HarnessError("schema transition requires all previous stateful images observed")
        return identities

    def _schema_heads(self, manifest):
        code = '''import json
from alembic.config import Config
from alembic.script import ScriptDirectory
s = ScriptDirectory.from_config(Config("alembic.ini"))
print(json.dumps({"heads": s.get_heads()}))'''
        payload = json.loads(_run_command(["docker", "run", "--rm", "--network", "none", "--entrypoint", "python", manifest["components"]["migration"]["digest"], "-c", code], cwd=self.root, env=self._env(manifest)))
        heads = payload.get("heads")
        if not isinstance(heads, list):
            raise HarnessError("invalid migration heads output")
        return heads

    def _schema_graph(self, previous, target):
        code = '''import json
from alembic.config import Config
from alembic.script import ScriptDirectory
s = ScriptDirectory.from_config(Config("alembic.ini"))
print(json.dumps({"heads": s.get_heads(), "parents": {r.revision: list(r._normalized_down_revisions) for r in s.walk_revisions()}}))'''
        graph = json.loads(_run_command(["docker", "run", "--rm", "--network", "none", "--entrypoint", "python", target["components"]["migration"]["digest"], "-c", code], cwd=self.root, env=self._env(target)))
        return _schema_upgrade_path(graph, previous["migration_head"], target["migration_head"])

    def _schema_phase(self, journal, phase):
        journal["phase"] = phase
        journal["updated_at"] = now()
        _write_json(self.state / "schema-transition.json", journal)
        if phase in {"complete", "recovered"}:
            # Feature 269: cold volume snapshots are only needed while the
            # transition is unfinished; remove them as soon as it completes.
            # The journal already records the finished phase, so a filesystem
            # failure here must not report the whole transition as failed; the
            # leftover is reported and stays for the next cleanup.
            try:
                self._cleanup_schema_snapshots(keep_operation=None, dry_run=False)
            except (HarnessError, OSError) as exc:
                print(
                    json.dumps(
                        {"status": "warning", "error": f"schema snapshot cleanup incomplete: {exc}"},
                        ensure_ascii=False,
                    ),
                    file=sys.stderr,
                )

    def _schema_stop(self, manifest):
        self._terminate_dev_app(_dev_app_destination())
        self._stop_previous()
        self._schema_compose(manifest, "stop", "--timeout", "60")
        journal = _read_schema_transition(self.state)
        if journal:
            # Docker clients can die while their migration/copy container survives.
            ids = self._schema_container_ids(running=True, operation=journal["operation_id"])
            for cid in ids:
                info = json.loads(_run_command(["docker", "inspect", cid], cwd=self.root))[0]
                labels = info.get("Config", {}).get("Labels") or {}
                service = labels.get("com.docker.compose.service")
                copy = labels.get("pro.2brain.graf.schema-operation") == journal["operation_id"]
                project = labels.get("com.docker.compose.project") == "graf-dev"
                if not copy and not project:
                    continue
                if copy:
                    expected_image = journal["target"]["components"]["migration"]["digest"]
                    mounts = info.get("Mounts", [])
                    volume = next((m.get("Name") for m in mounts if m.get("Destination") == "/volume"), None)
                    backup = str(self.state / "schema-transactions" / journal["operation_id"])
                    if info.get("Image") != expected_image or volume not in journal["volumes"] or info.get("HostConfig", {}).get("NetworkMode") != "none" or not any(m.get("Destination") == "/backup" and m.get("Source") == backup for m in mounts):
                        raise HarnessError("unverified schema tool container; recovery blocked")
                elif service not in COMPOSE_IMAGE_COMPONENTS or info.get("Image") not in {j["components"][COMPOSE_IMAGE_COMPONENTS[service][0]]["digest"] for j in (journal["previous"], journal["target"], *journal.get("superseded_targets", []))}:
                    raise HarnessError("unverified Dev container; recovery blocked")
                _run_command(["docker", "stop", "--time", "60", cid], cwd=self.root)
        self._schema_inventory(manifest, cold=True)

    def _schema_volume_tool(self, journal, volume, action):
        backup = self.state / "schema-transactions" / journal["operation_id"]
        if backup.is_symlink() or backup.parent.is_symlink() or not backup.is_dir() or backup.stat().st_mode & 0o077:
            raise HarnessError("schema backup directory must be private and real")
        return json.loads(_run_command([
            "docker", "run", "--rm", "--network", "none", "--user", "0:0",
            "--label", "pro.2brain.graf.schema-operation=" + journal["operation_id"],
            "--mount", f"type=volume,src={volume},dst=/volume" + (",readonly" if action != "restore" else ""),
            "--mount", f"type=bind,src={backup},dst=/backup",
            "--entrypoint", "python", journal["target"]["components"]["migration"]["digest"],
            "-c", SCHEMA_VOLUME_TOOL, action, volume,
            json.dumps(journal.get("snapshots", {}).get(volume)),
        ], cwd=self.root, env=self._env(journal["target"])))

    def _schema_check_volumes(self, journal):
        observed = self._schema_inventory(journal["target"], cold=True)
        if observed != journal["volumes"]:
            raise HarnessError("Dev volumes changed since transition preparation")

    def _schema_restore_pair(self, journal):
        self._schema_check_volumes(journal)
        if set(journal.get("snapshots", {})) != set(journal["volumes"]):
            raise HarnessError("complete snapshot pair is required")
        for volume in journal["volumes"]:
            self._schema_volume_tool(journal, volume, "verify")
        self._schema_phase(journal, "restoring")
        for volume in journal["volumes"]:
            self._schema_check_volumes(journal)
            self._schema_volume_tool(journal, volume, "restore")
        self._schema_phase(journal, "restored")

    def _schema_start_database(self, manifest):
        self._schema_compose(manifest, "up", "-d", "--wait", "--no-deps", "rec-postgres")

    def _schema_resume(self, journal, *, previous_adapter):
        phase = journal["phase"]
        forward = phase in {"writers_may_have_started", "verified"}
        if not forward and phase not in {"prepared", "snapshots_complete", "migrating", "migrated", "restoring", "restored", "previous_writers_may_have_started"}:
            raise HarnessError("unknown schema recovery phase")
        chosen = journal["target"] if forward else journal["previous"]
        adapter = self if forward else previous_adapter
        self._schema_stop(journal["target"])
        self._schema_check_volumes(journal)
        if not forward and phase in {"migrating", "migrated", "restoring", "restored"}:
            self._schema_restore_pair(journal)
        self._schema_start_database(chosen)
        if self._schema_revision(chosen) != chosen["migration_head"]:
            raise HarnessError("recovery database revision mismatch; stack remains blocked")
        databases = self._schema_compose(chosen, "exec", "-T", "rec-postgres", "psql", "-U", "twobrain_rec", "-d", "postgres", "-At", "-c", "SELECT datname FROM pg_database WHERE datname IN ('temporal','temporal_visibility','twobrain_rec') ORDER BY datname")
        if databases.splitlines() != ["temporal", "temporal_visibility", "twobrain_rec"]:
            raise HarnessError("recovery database inventory mismatch")
        adapter._install_app(chosen, adapter._env(chosen))
        self._schema_phase(journal, "writers_may_have_started" if forward else "previous_writers_may_have_started")
        self._schema_start_authorized(adapter, chosen, journal)
        if forward or journal["app_was_running"]:
            self._launch_dev_app(_dev_app_destination())
        checker = self if forward else GrafLocalAdapter(adapter.root, adapter.state)
        checks = checker.smoke(chosen)
        self._assert_transition_smoke(checks, app_was_running=forward or journal["app_was_running"])
        result = dict(chosen, status="active", health={"result": "pass", "checked_at": now(), "checks": checks})
        _publish_active(self.state, result, "live")
        self._schema_phase(journal, "complete" if forward else "recovered")
        return {"mode": "live", "checks": checks, "manifest": result}

    def _schema_start_authorized(self, adapter, manifest, journal):
        # The frozen predecessor is called only by this controller after durable phase validation.
        self._schema_operation = journal["operation_id"]
        env = adapter._env(manifest)
        env["GRAF_DEV_SCHEMA_CONTROLLER_PID"] = str(os.getpid())
        env["GRAF_DEV_SCHEMA_OPERATION"] = journal["operation_id"]
        adapter._schema_operation = journal["operation_id"]
        GrafLocalAdapter._start_backend(adapter, manifest, env)

    def _promote_schema(self, previous, target, previous_adapter):
        _assert_no_schema_transition(self.state)
        if any(previous["components"][k]["digest"] != target["components"][k]["digest"] for k in ("database", "storage", "temporal")):
            raise HarnessError("schema transition cannot change stateful images")
        if self._schema_revision(previous) != previous["migration_head"]:
            raise HarnessError("observed schema differs from active manifest")
        self._checkout_adapter(self.root, target)
        for item in (previous, target):
            self._checked_app_bundle(item)
        path = self._schema_graph(previous, target)
        volumes = self._schema_inventory(previous)
        operation = "upgrade-" + str(time.time_ns())
        directory = self.state / "schema-transactions" / operation
        directory.mkdir(parents=True, mode=0o700)
        os.chmod(directory.parent, 0o700)
        journal = {"schema_version": "dev-schema-transition.v1", "operation_id": operation,
                   "previous": previous, "target": target, "previous_checkout": str(previous_adapter.root),
                   "target_checkout": str(self.root), "previous_runtime": _read_json(self._runtime_record()), "volumes": volumes, "migration_path": path,
                   "app_was_running": self._app_is_running(_dev_app_destination()),
                   "controller_pid": os.getpid(), "controller_start": self._process_start_token(os.getpid()), "snapshots": {}}
        self._schema_phase(journal, "prepared")
        try:
            self._schema_stop(previous)
            self._schema_check_volumes(journal)
            for volume in volumes:
                self._schema_check_volumes(journal)
                journal["snapshots"][volume] = self._schema_volume_tool(journal, volume, "snapshot")
            self._schema_phase(journal, "snapshots_complete")
            self._schema_phase(journal, "migrating")
            self._schema_start_database(target)
            self._schema_compose(target, "run", "--rm", "--no-deps", "rec-migrate")
            if self._schema_revision(target) != target["migration_head"]:
                raise HarnessError("target migration head was not reached")
            self._schema_phase(journal, "migrated")
            self._install_app(target, self._env(target))
            self._schema_phase(journal, "writers_may_have_started")
            self._schema_start_authorized(self, target, journal)
            self._launch_dev_app(_dev_app_destination())
            checks = self.smoke(target)
            self._assert_transition_smoke(checks)
            self._schema_phase(journal, "verified")
            return {"mode": "live", "checks": checks, "schema_operation": operation}
        except BaseException as failure:
            # Re-read the durable phase: even a failed fsync may have published the marker.
            durable = _read_schema_transition(self.state)
            if durable and durable["phase"] in {"prepared", "snapshots_complete", "migrating", "migrated", "restoring", "restored"}:
                try:
                    self._schema_resume(durable, previous_adapter=previous_adapter)
                except BaseException:
                    with contextlib.suppress(Exception):
                        self._schema_stop(target)
                    self._mark_rollback_required(target)
                    raise HarnessError("schema transition recovery incomplete; use recover-schema") from failure
            else:
                with contextlib.suppress(Exception):
                    self._schema_stop(target)
                self._mark_rollback_required(target)
                raise HarnessError("schema transition requires forward recovery; snapshots must not be restored") from failure
            raise

    def _ordinary_transition(self, kind, target, *, previous_checkout=None, target_checkout=None):
        """Repeat one pinned operation; publish and verify before releasing recovery material."""
        held = _HELD_OPERATION_LOCK.get()
        if held is None:
            with state_lock(self.state):
                return self._ordinary_transition(kind, target, previous_checkout=previous_checkout,
                                                 target_checkout=target_checkout)
        if held[:2] != (os.getpid(), self.state.resolve()):
            raise HarnessError("ordinary transition requires its original state lock")
        self._assert_supported()
        _assert_no_schema_transition(self.state)
        operation = _read_ordinary_operation(self.state)
        active = _load_active(self.state)
        controller_source = operation.get("controller_source_sha") if operation else None
        if operation is not None:
            if operation["kind"] != kind or not _same_pinned_manifest(operation["target"], target):
                raise HarnessError("recovery requires the same command and complete pinned target")
            if not any((value is None and active is None) or
                       (value is not None and active is not None and _same_pinned_manifest(value, active))
                       for value in (operation["previous"], operation["target"])):
                raise HarnessError("active manifest is outside the ordinary recovery pair")
            if (operation["controller_pid"] != os.getpid()
                    and self._pid_alive(operation["controller_pid"])):
                start = self._process_start_token(operation["controller_pid"])
                if not start or start == operation["controller_start"]:
                    raise HarnessError("ordinary operation has another live controller")
            controller_manifest = operation["controller_manifest"]
            previous = operation["previous"]
            paths = operation["checkouts"]
            if Path(paths["controller"]["root"]).resolve() != self.root.resolve():
                raise HarnessError("recovery requires its pinned controller checkout")
            for argument, role in ((previous_checkout, "previous"), (target_checkout, "target")):
                if argument is not None and (role not in paths or Path(argument).resolve() != Path(paths[role]["root"])):
                    raise HarnessError("recovery checkout argument differs from its pinned operation")
        else:
            previous = active
            if kind == "rollback" and previous is None:
                raise HarnessError("rollback requires an active Dev manifest")
            if kind == "promote":
                if previous is None and target.get("parent_manifest_id") is not None:
                    raise HarnessError("candidate parent manifest is unavailable")
                if previous is not None:
                    if target["manifest_id"] == previous["manifest_id"]:
                        if not _same_pinned_manifest(target, previous):
                            raise HarnessError("active manifest identity must not be changed")
                    elif target.get("parent_manifest_id") != previous["manifest_id"]:
                        raise HarnessError("candidate parent manifest is stale")
            controller_manifest = target if kind == "promote" else previous
            paths = {"controller": {"root": str(self.root.resolve())},
                     "target": {"root": str(Path(target_checkout or self.root).resolve())}}
            if previous is not None:
                paths["previous"] = {"root": str(Path(previous_checkout or self.root).resolve())}
            source_sha = (_sha(_run_command(["git", "rev-parse", "HEAD"], cwd=self.root))
                          if (kind == "promote" and previous_checkout is not None and previous is not None
                              and _same_pinned_manifest(previous, target)) else controller_manifest["source_sha"])
            if source_sha != controller_manifest["source_sha"]:
                pointer = _read_json(self.state / "active-manifest.json") if active else {}
                if (kind != "promote" or previous is None or not _same_pinned_manifest(previous, target)
                        or previous_checkout is None or target_checkout is not None
                        or pointer.get("runtime_mode") != "live"):
                    raise HarnessError("different controller source requires a stopped same-active promotion")
                controller_source = source_sha
                paths["target"] = dict(paths["previous"])
        if controller_source and self.root.resolve() != _repo_root().resolve():
            raise HarnessError("stopped recovery requires the executing controller checkout")
        self._assert_source_matches_checkout({"source_sha": controller_source} if controller_source else controller_manifest)
        adapters = {}
        for role, record in paths.items():
            manifest = ({"source_sha": controller_source} if controller_source else controller_manifest) if role == "controller" else target if role == "target" else previous
            frozen = self._checkout_adapter(Path(record["root"]), manifest)
            # Only exact source/resolver validation uses frozen code. Every
            # mutation and nested self call executes this current class.
            adapter = GrafLocalAdapter(frozen.root, self.state)
            digest = adapter._runtime_definition_digest()
            if operation is not None and (record["source_sha"] != manifest["source_sha"] or record["digest"] != digest):
                raise HarnessError("pinned recovery runtime bytes changed")
            adapters[role] = adapter
            if operation is None:
                record.update(source_sha=manifest["source_sha"], digest=digest)
        target_adapter = adapters["target"]
        previous_adapter = adapters.get("previous")
        if controller_source:
            self._assert_stopped_startup(target_adapter.root)
        if previous is not None:
            self._assert_transition_compatible(previous, target)
        runtime_path = self._runtime_record()
        current_runtime = _read_json(runtime_path) if runtime_path.exists() else None
        if current_runtime is not None:
            roles = [role for role in ("previous", "target") if role in adapters and
                     (previous if role == "previous" else target)["source_sha"] == current_runtime.get("source_sha")]
            if (not roles or type(current_runtime.get("pid")) is not int or current_runtime["pid"] <= 0
                    or not isinstance(current_runtime.get("command"), str) or not current_runtime["command"]
                    or not isinstance(current_runtime.get("start_token"), str) or not current_runtime["start_token"]):
                raise HarnessError("ordinary transition runtime identity is unknown")
            if operation is None and (previous is None or current_runtime["source_sha"] != previous["source_sha"]):
                raise HarnessError("previous Dev runtime does not match the active manifest")
            for role in roles:
                adapters[role]._assert_runtime_definition_compatible(current_runtime)
            if self._pid_alive(current_runtime["pid"]) and not self._pid_owned(current_runtime):
                raise HarnessError("refusing to stop an unverified ordinary Dev runtime")
        elif previous is None and operation is None:
            _assert_empty_dev_machine()
        for role in ("target", "previous"):
            if role in adapters:
                manifest = target if role == "target" else previous
                adapter = adapters[role]
                env = adapter._env(manifest)
                adapter._compose_config(env)
                adapter._assert_manifest_images(manifest, env)
                adapter._checked_app_bundle(manifest)
        app_destination = _dev_app_destination()
        if operation is None:
            previous_app_was_running = self._app_is_running(app_destination)
            if controller_source:
                if (current_runtime is None or self._pid_alive(current_runtime["pid"])
                        or previous_app_was_running or self._schema_container_ids(running=True)):
                    raise HarnessError("same-active recovery requires stopped runtime, app and Dev containers")
            if previous_app_was_running and not app_destination.exists():
                raise HarnessError("running Dev app has no installed bundle; quit it before repeating promote/rollback")
            if app_destination.exists():
                if previous is None:
                    raise HarnessError("first installation cannot replace an unknown Dev app")
                previous_adapter._validate_launch_bundle(previous, app_destination)
            target_path = _manifest_path(self.state, target["manifest_id"])
            target_record = (_read_json(_checked_state_path(target_path, file=True))
                             if target_path.exists() or target_path.is_symlink() else None)
            if target_record is not None:
                _validate_manifest(target_record)
                if not _same_pinned_manifest(target_record, target):
                    raise HarnessError("stored target record differs from its pinned target")
            app_backup = self._snapshot_app()
            operation = {"id": f"ordinary-{os.getpid()}-{time.time_ns()}", "kind": kind,
                         "previous": previous, "target": target, "target_record": target_record,
                         "controller_manifest": controller_manifest, "checkouts": paths,
                         "previous_runtime": current_runtime,
                         "previous_was_live": self._runtime_is_live(current_runtime),
                         "app_was_running": previous_app_was_running,
                         "backup": str(app_backup.relative_to(self.state)) if app_backup is not None else None,
                         "backup_digest": _tree_digest(app_backup) if app_backup is not None else None}
            if controller_source:
                operation["controller_source_sha"] = controller_source
        operation.update(controller_pid=os.getpid(), controller_start=self._process_start_token(os.getpid()))
        self._write_ordinary_receipt(operation)
        # Re-read validates backup, manifests and the complete pinned record
        # before the first stop/install, including after a failed fsync/retry.
        operation = _read_ordinary_operation(self.state)
        app_backup = self.state / operation["backup"] if operation["backup"] is not None else None
        try:
            self._stop_previous()
            self._terminate_dev_app(app_destination)
            target_adapter._install_app(target, target_adapter._env(target))
            target_adapter._start_backend(target, target_adapter._env(target))
            self._launch_dev_app(app_destination)
            checks = target_adapter.smoke(target)
            self._assert_transition_smoke(checks)
            target_adapter._validate_launch_bundle(target, app_destination)
            if kind == "promote" and previous is not None:
                previous_adapter._ensure_rollback_archive(previous)
        except BaseException as failure:
            try:
                self._restore_app(app_backup)
                restore_adapter = previous_adapter or self
                restore_adapter._restore_runtime(operation["previous_runtime"], previous, operation["previous_was_live"])
                if operation["app_was_running"]:
                    self._launch_dev_app(app_destination)
                if app_backup is not None:
                    previous_adapter._validate_launch_bundle(previous, app_destination)
                elif app_destination.exists() or app_destination.is_symlink():
                    raise HarnessError("compensation did not restore the absent Dev app")
                if self._app_is_running(app_destination) != operation["app_was_running"]:
                    raise HarnessError("compensation did not restore the Dev launch state")
                if previous is not None:
                    if operation["previous_was_live"]:
                        restored_checks = previous_adapter.smoke(previous)
                        self._assert_transition_smoke(restored_checks, app_was_running=operation["app_was_running"])
                        restored = dict(previous, status="active", health={"result": "pass", "checked_at": now(), "checks": restored_checks})
                    else:
                        observed = _read_json(runtime_path) if runtime_path.exists() else None
                        if observed != operation["previous_runtime"] or self._runtime_is_live(observed):
                            raise HarnessError("compensation did not restore the stopped runtime")
                        restored = dict(previous, health={"result": "unknown", "checked_at": now(),
                                                         "checks": {"previous_runtime_stopped": "pass"}})
                else:
                    if runtime_path.exists():
                        raise HarnessError("first-install compensation left a runtime record")
                    restored = None
                if self._complete_ordinary(operation, restored):
                    self._cleanup_ordinary(operation, restored)
            except BaseException as compensation:
                # Keep the original operation and sole backup for an exact retry.
                raise HarnessError("ordinary transition compensation incomplete; repeat its exact command") from compensation
            detail = str(failure) if isinstance(failure, HarnessError) else type(failure).__name__
            raise HarnessError(f"live {kind} failed: {detail}") from failure
        result = dict(target, status="active", promoted_at=now(),
                      health={"result": "pass", "checked_at": now(), "checks": checks})
        if self._complete_ordinary(operation, result):
            self._cleanup_ordinary(operation, result)
        return {"mode": "live", "backend": "started", "app": "installed", "checks": checks, "published": True}

    def _write_ordinary_receipt(self, operation):
        target = operation["target"]
        _write_json(self.state / "rollback-required.json", {
            "schema_version": "dev-rollback-required.v1", "status": "rollback_required",
            "manifest_id": target["manifest_id"], "source_sha": target["source_sha"],
            "checked_at": now(), "operation": operation,
        })

    def _complete_ordinary(self, operation, manifest):
        _assert_ordinary_controller(self.state, operation["target"])
        if manifest is None:
            with contextlib.suppress(FileNotFoundError):
                (self.state / "active-manifest.json").unlink()
            _fsync_directory(self.state)
            if _load_active(self.state) is not None:
                raise HarnessError("first-install compensation left an active pointer")
        else:
            _publish_active(self.state, manifest, "live")
            pointer = _read_json(self.state / "active-manifest.json")
            if (pointer.get("runtime_mode") != "live" or pointer.get("manifest_id") != manifest["manifest_id"]
                    or _load_active(self.state) != manifest):
                raise HarnessError("ordinary publication readback differs from its verified result")
        if manifest is None or manifest["manifest_id"] != operation["target"]["manifest_id"]:
            path = _manifest_path(self.state, operation["target"]["manifest_id"])
            original = operation["target_record"]
            if original is None:
                path.unlink(missing_ok=True)
                if path.parent.exists():
                    _fsync_directory(path.parent)
                if path.exists() or path.is_symlink():
                    raise HarnessError("ordinary compensation did not restore the absent target record")
            else:
                _write_json(path, original)
                if _read_json(path) != original:
                    raise HarnessError("ordinary compensation target record readback differs")
        try:
            (self.state / "rollback-required.json").unlink()
        except OSError as exc:
            raise HarnessError("ordinary receipt removal failed; recovery required") from exc
        try:
            _fsync_directory(self.state)
        except OSError:
            print(json.dumps({"status": "warning", "error": "recovery receipt removed; directory sync failed; cleanup deferred"}), file=sys.stderr)
            return False
        return True

    def _cleanup_ordinary(self, operation, active):
        _assert_no_ordinary_operation(self.state)
        try:
            if operation["backup"] is not None:
                shutil.rmtree(self.state / operation["backup"])
            if active is not None:
                rollback_target, blocked = self._rollback_target(active)
                if blocked is None:
                    self._apply_retention(active, rollback_target,
                                          keep_extra=(operation["target"]["manifest_id"],))
        except (HarnessError, OSError) as exc:
            print(json.dumps({"status": "warning", "error": "ordinary cleanup deferred: " + type(exc).__name__}), file=sys.stderr)

    def promote(self, manifest: Dict[str, Any], *, previous_checkout=None) -> Dict[str, Any]:
        if _HELD_OPERATION_LOCK.get() is None:
            with state_lock(self.state):
                return self.promote(manifest, previous_checkout=previous_checkout)
        self._assert_supported()
        _assert_no_schema_transition(self.state)
        pending = _read_ordinary_operation(self.state)
        previous = _load_active(self.state)
        if (pending is None and previous is not None
                and previous["migration_head"] != manifest["migration_head"]):
            self._assert_supported()
            self._assert_source_matches_checkout(manifest)
            runtime = _read_json(self._runtime_record()) if self._runtime_record().exists() else None
            if not self._runtime_is_live(runtime):
                raise HarnessError("schema transition requires a live verified predecessor checkout")
            if runtime.get("source_sha") != previous["source_sha"]:
                raise HarnessError("previous Dev runtime does not match the active manifest")
            previous_adapter = self._previous_adapter(runtime, previous, previous_checkout)
            if previous_adapter is self:
                raise HarnessError("schema transition requires a live verified predecessor checkout")
            for adapter, candidate in ((self, manifest), (previous_adapter, previous)):
                env = adapter._env(candidate)
                adapter._compose_config(env)
                adapter._assert_manifest_images(candidate, env)
            self._ensure_rollback_archive(previous)
            return self._promote_schema(previous, manifest, previous_adapter)
        return self._ordinary_transition("promote", manifest, previous_checkout=previous_checkout)

    def rollback(self, active: Dict[str, Any], target: Dict[str, Any], *, previous_checkout=None, target_checkout=None) -> Dict[str, Any]:
        if _HELD_OPERATION_LOCK.get() is None:
            with state_lock(self.state):
                return self.rollback(active, target, previous_checkout=previous_checkout, target_checkout=target_checkout)
        if not (self.state / "rollback-required.json").exists() and _load_active(self.state) != active:
            raise HarnessError("rollback active manifest changed")
        return self._ordinary_transition("rollback", target, previous_checkout=previous_checkout,
                                         target_checkout=target_checkout)

    def _wait_http(self, origin: str, path: str, *, headers: Optional[Dict[str, str]] = None, timeout: int = 10) -> int:
        deadline = dt.datetime.now(dt.timezone.utc).timestamp() + timeout
        last_error = "unreachable"
        while dt.datetime.now(dt.timezone.utc).timestamp() < deadline:
            try:
                request = Request(origin.rstrip("/") + path, headers=headers or {})
                with urlopen(request, timeout=3) as response:
                    return int(response.status)
            except HTTPError as exc:
                # Authentication challenges are useful probe results.  Keep
                # their status so callers can distinguish expected 401/403
                # from a broken 404/5xx route instead of treating all HTTP
                # errors as unreachable.
                if exc.code in {401, 403, 404}:
                    return int(exc.code)
                if 500 <= exc.code <= 599:
                    last_error = f"HTTP {exc.code}"
                    time.sleep(PROBE_RETRY_DELAY_SECONDS)
                    continue
                return int(exc.code)
            except (OSError, URLError) as exc:
                last_error = type(exc).__name__
                time.sleep(PROBE_RETRY_DELAY_SECONDS)
        raise HarnessError(f"live probe failed for {path}: {last_error}")

    def smoke(self, manifest: Dict[str, Any]) -> Dict[str, str]:
        self._assert_supported()
        journal = _read_schema_transition(self.state)
        schema_pending = journal and journal["phase"] not in {"complete", "recovered"}
        ordinary = None if schema_pending else _assert_ordinary_controller(self.state, manifest)
        backend = str(manifest["dev_boundary"]["backend_origin"])
        frontend = str(manifest["dev_boundary"]["frontend_origin"])
        checks: Dict[str, str] = {}

        def probe(origin: str, path: str, headers: Optional[Dict[str, str]] = None) -> str:
            try:
                return "pass" if self._wait_http(origin, path, headers=headers) == 200 else "fail"
            except HarnessError:
                return "fail"

        checks["backend_health"] = probe(backend, "/api/v1/health/live")
        internal_ready = probe(
            backend, "/api/v1/health/ready/internal", headers={"X-Internal-Health-Check": "true"}
        )
        runtime_env = self._env(manifest)
        try:
            api_ready = self._compose_service_ready("api", runtime_env)
            processing_ready = self._compose_service_ready("rec-processing-worker", runtime_env)
            media_ready = self._compose_service_ready("rec-media-worker", runtime_env)
            maintenance_ready = self._compose_service_ready("rec-maintenance", runtime_env)
            temporal_ready = self._compose_service_ready("rec-temporal", runtime_env)
            database_ready = self._compose_service_ready("rec-postgres", runtime_env)
            storage_ready = self._compose_service_ready("rec-minio", runtime_env)
        except HarnessError:
            api_ready = processing_ready = media_ready = maintenance_ready = temporal_ready = database_ready = storage_ready = "fail"
        checks["backend_health"] = "pass" if checks["backend_health"] == "pass" and api_ready == "pass" else "fail"
        checks["processing_worker_readiness"] = "pass" if internal_ready == "pass" and processing_ready == "pass" else "fail"
        checks["media_worker_readiness"] = "pass" if internal_ready == "pass" and media_ready == "pass" else "fail"
        checks["maintenance_readiness"] = maintenance_ready
        checks["database_readiness"] = database_ready
        checks["storage_readiness"] = storage_ready
        checks["frontend_reachability"] = probe(frontend, "/login")
        checks["auth_session_bootstrap"] = probe(backend, "/api/v1/auth/providers")
        try:
            representative_status = self._wait_http(backend, "/api/v1/cabinet/meetings")
            # An unauthenticated Dev probe may correctly receive an auth
            # challenge; a 404/5xx still proves that the route is broken.
            checks["representative_api"] = "pass" if representative_status in {200, 401, 403} else "fail"
        except HarnessError:
            checks["representative_api"] = "fail"
        app_path = _dev_app_destination()
        info_plist = app_path / "Contents" / "Info.plist"
        try:
            app_sha = _run_command(["plutil", "-extract", "GRAFSourceSHA", "raw", str(info_plist)], cwd=self.root)
            app_id = _run_command(["plutil", "-extract", "CFBundleIdentifier", "raw", str(info_plist)], cwd=self.root)
            display_name = _run_command(["plutil", "-extract", "CFBundleDisplayName", "raw", str(info_plist)], cwd=self.root)
            bundle_name = _run_command(["plutil", "-extract", "CFBundleName", "raw", str(info_plist)], cwd=self.root)
            icon_name = _run_command(["plutil", "-extract", "CFBundleIconFile", "raw", str(info_plist)], cwd=self.root)
            app_channel = _run_command(["plutil", "-extract", "LSEnvironment.GRAF_APP_CHANNEL", "raw", str(info_plist)], cwd=self.root)
            app_origin = _run_command(
                ["plutil", "-extract", "LSEnvironment.GRAF_CABINET_BASE_URL", "raw", str(info_plist)], cwd=self.root
            )
            dev_icon = app_path / "Contents" / "Resources" / "AppIcon.icns"
            production_icon = self.root / "apps" / "macos" / "RecApp" / "Resources" / "AppIcon.icns"
            checks["exact_source_sha"] = "pass" if app_sha == manifest["source_sha"] else "fail"
            checks["app_identity"] = "pass" if (
                app_sha == manifest["source_sha"] and app_id == APP_BUNDLE_ID and app_origin == backend
            ) else "fail"
            checks["app_presentation"] = "pass" if (
                display_name == "GRAF Dev"
                and bundle_name == "GRAF Dev"
                and icon_name == "AppIcon"
                and app_channel == APP_CHANNEL
                and dev_icon.is_file()
                and production_icon.is_file()
                and _tree_digest(dev_icon) != _tree_digest(production_icon)
                and self._app_is_running(app_path)
            ) else "fail"
        except HarnessError:
            checks["exact_source_sha"] = "fail"
            checks["app_identity"] = "fail"
            checks["app_presentation"] = "fail"
        host, port = _origin_parts(backend)
        checks["temporal_readiness"] = "pass" if temporal_ready == "pass" and self._tcp_ready(host, 7233) == "pass" else "fail"
        migration_result = self.state / "migration-preflight.json"
        try:
            observed = _read_json(migration_result)
            checks["migration_readiness"] = "pass" if observed.get("status") in {"empty", "matching"} else "fail"
        except HarnessError:
            checks["migration_readiness"] = "fail"
        if ordinary is not None:
            observed = _assert_ordinary_controller(self.state, manifest)
            if observed is None or observed["id"] != ordinary["id"]:
                raise HarnessError("ordinary operation changed during smoke")
        elif not schema_pending:
            _assert_no_ordinary_operation(self.state)
        return checks


def _mkdirs(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    marker = root / ".dev-boundary"
    if not marker.exists():
        _atomic_write(marker, "GRAF Dev metadata-only boundary\n")


def _fsync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
        _fsync_directory(path.parent)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp_name)


@contextlib.contextmanager
def state_lock(root: Path) -> Iterator[None]:
    if _HELD_OPERATION_LOCK.get() is not None:
        raise HarnessError("nested Dev operation locks are not allowed")
    _state_ownership(root)
    _checked_state_path(root / "promote.lock", file=True)
    root.mkdir(parents=True, exist_ok=True)
    with _state_file_lock(root / "promote.lock") as fd:
        token = _HELD_OPERATION_LOCK.set((os.getpid(), root.resolve(), fd))
        try:
            _state_ownership(root)  # Recheck binding and paths after waiting.
            _mkdirs(root)
            if (root / "app-launch-validation-recovery.json").exists():
                raise HarnessError("launch validation requires resolved recovery state before further lifecycle work")
            yield
        finally:
            _HELD_OPERATION_LOCK.reset(token)


def _manifest_path(root: Path, manifest_id: str) -> Path:
    _safe_id(manifest_id, "manifest_id")
    return root / "manifests" / f"{manifest_id}.json"


def _write_json(path: Path, value: Dict[str, Any]) -> None:
    _atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"Cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise HarnessError(f"Expected JSON object in {path}")
    return value


def _load_active(root: Path) -> Optional[Dict[str, Any]]:
    pointer = root / "active-manifest.json"
    if not pointer.exists():
        return None
    raw = _read_json(pointer)
    if raw.get("schema_version") != POINTER_VERSION:
        raise HarnessError("active-manifest.json has unsupported pointer schema")
    if raw.get("runtime_mode") not in ("live", "metadata-only"):
        raise HarnessError("active-manifest.json has unsupported runtime mode")
    manifest_id = _safe_id(str(raw.get("manifest_id", "")), "manifest_id")
    manifest = _read_json(_manifest_path(root, manifest_id))
    _validate_manifest(manifest)
    return manifest


def _validate_manifest_base(manifest: Dict[str, Any]) -> None:
    required = {"schema_version", "manifest_id", "feature_id", "source_sha", "components", "migration_head", "app_identity", "operator", "created_at", "parent_manifest_id", "health", "dev_boundary"}
    missing = sorted(required - set(manifest))
    if missing:
        raise HarnessError("manifest missing required fields: " + ", ".join(missing))
    if manifest["schema_version"] != SCHEMA_VERSION:
        raise HarnessError("unsupported manifest schema")
    _safe_id(str(manifest["manifest_id"]), "manifest_id")
    _safe_id(str(manifest["feature_id"]), "feature_id")
    _sha(str(manifest["source_sha"]))
    identity = manifest["app_identity"]
    if not isinstance(identity, dict) or identity.get("bundle_id") != APP_BUNDLE_ID or identity.get("channel") != APP_CHANNEL:
        raise HarnessError("manifest is not for the single GRAF Dev app")
    if not identity.get("signing_identity") or not identity.get("designated_requirement"):
        raise HarnessError("manifest app identity is incomplete")
    boundary = manifest["dev_boundary"]
    if not isinstance(boundary, dict) or boundary.get("environment") != "development":
        raise HarnessError("manifest is outside the development boundary")
    for key in ("backend_origin", "frontend_origin"):
        if not _is_loopback_origin(str(boundary.get(key, ""))):
            raise HarnessError(f"manifest {key} must be loopback-only")
    data_root = str(boundary.get("data_root", ""))
    if not data_root or any(token in data_root.lower() for token in ("production", "prod-data", "prod_data")):
        raise HarnessError("manifest data root is outside the Dev boundary")
    health = manifest["health"]
    if not isinstance(health, dict) or health.get("result") not in {"pass", "fail", "unknown"}:
        raise HarnessError("manifest health result is invalid")



def _validate_manifest(manifest: Dict[str, Any]) -> None:
    _validate_manifest_base(manifest)
    source_sha = _sha(str(manifest["source_sha"]))
    components = manifest["components"]
    if not isinstance(components, dict):
        raise HarnessError("manifest components must be an object")
    component_names = (
        "backend", "frontend", "worker", "processing_worker", "media_worker",
        "maintenance", "temporal", "migration", "database", "storage", "macos_app",
    ) + (("storage_init",) if "storage_init" in components else ())
    for name in component_names:
        component = components.get(name)
        if not isinstance(component, dict):
            raise HarnessError(f"manifest component missing: {name}")
        if _sha(str(component.get("source_sha", ""))) != source_sha:
            raise HarnessError(f"component {name} does not match manifest source SHA")
        if not component.get("version"):
            raise HarnessError(f"component {name} has no version")
        if not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", str(component.get("digest", ""))):
            raise HarnessError(f"component {name} has invalid digest")

def build_manifest(sha: str, feature_id: str, operator: str = "local", migration_head: str = "unknown", root: Optional[Path] = None, *, allow_schema_recovery: bool = False, parent_manifest_id: Optional[str] = None) -> Dict[str, Any]:
    _assert_dev_environment()
    source_sha = _sha(sha)
    feature_id = _safe_id(feature_id, "feature_id")
    operator = operator.strip() or "local"
    root = root or state_dir()
    _state_ownership(root)
    if not allow_schema_recovery:
        _assert_no_ordinary_operation(root)
    active = _load_active(root)
    manifest_id = f"dev-{source_sha[:12]}"
    components = {
        name: {"source_sha": source_sha, "version": source_sha[:12], "digest": _digest(f"{name}:{source_sha}")}
        for name in (
            "backend", "frontend", "worker", "processing_worker", "media_worker",
            "maintenance", "temporal", "migration", "database", "storage", "storage_init", "macos_app",
        )
    }
    backend_origin = os.environ.get("GRAF_BACKEND_ORIGIN", DEFAULT_BACKEND_ORIGIN)
    frontend_origin = os.environ.get("GRAF_FRONTEND_ORIGIN", DEFAULT_FRONTEND_ORIGIN)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "manifest_id": manifest_id,
        "feature_id": feature_id,
        "source_sha": source_sha,
        "components": components,
        "migration_head": migration_head,
        "app_identity": {
            "bundle_id": APP_BUNDLE_ID,
            "channel": APP_CHANNEL,
            "signing_identity": _configured_signing_identity(),
            "designated_requirement": os.environ.get("GRAF_DEV_DESIGNATED_REQUIREMENT", f"identifier {APP_BUNDLE_ID}"),
            "entitlements_digest": _digest("graf-dev-entitlements"),
            "update_trust": os.environ.get("GRAF_DEV_UPDATE_TRUST", "local-dev-trust-v1"),
        },
        "operator": operator,
        "created_at": now(),
        "promoted_at": None,
        "parent_manifest_id": parent_manifest_id if parent_manifest_id is not None else (active.get("manifest_id") if active else None),
        "status": "ready",
        "health": {"result": "unknown", "checked_at": now(), "checks": {}},
        "dev_boundary": {
            "environment": "development",
            "backend_origin": backend_origin,
            "frontend_origin": frontend_origin,
            "data_root": str(root / "data"),
        },
    }
    _validate_manifest(manifest)
    return manifest


def operation_build(args: argparse.Namespace) -> Dict[str, Any]:
    root = state_dir(live=bool(getattr(args, "live", False)))
    for_schema_recovery = bool(getattr(args, "for_schema_recovery", False))
    with state_lock(root):
        recovery_journal = None
        if for_schema_recovery:
            recovery_journal = _read_schema_transition(root)
            if not recovery_journal or recovery_journal["phase"] != "writers_may_have_started":
                raise HarnessError("--for-schema-recovery requires phase writers_may_have_started")
        else:
            _assert_no_schema_transition(root)
            _assert_no_ordinary_operation(root)
        feature_id = args.feature_id or os.environ.get("GRAF_FEATURE_ID") or _active_feature_id()
        migration_head = args.migration_head
        if migration_head in {None, "", "unknown"}:
            migration_head = _resolve_migration_head(_repo_root())
        elif recovery_journal is not None:
            resolved_head = _resolve_migration_head(_repo_root())
            if migration_head != resolved_head:
                raise HarnessError("replacement target migration_head does not match checkout Alembic head")
        manifest = build_manifest(
            args.sha,
            feature_id,
            args.operator,
            migration_head,
            root,
            allow_schema_recovery=for_schema_recovery,
            parent_manifest_id=(recovery_journal["previous"]["manifest_id"] if recovery_journal is not None else None),
        )
        if recovery_journal is not None:
            _assert_schema_recovery_target(root, recovery_journal, manifest, require_stateful_digests=False, require_distinct_manifest=True)
        active = _load_active(root)
        # A manifest ID is derived from the source SHA. Rebuilding the active SHA
        # must not silently replace its active record (or detach runtime metadata).
        if active and active.get("manifest_id") == manifest["manifest_id"]:
            return {
                "operation": "build",
                "dry_run": bool(args.dry_run),
                "status": active.get("status", "active"),
                "adapter": {"mode": "existing-active"},
                "manifest": active,
                "idempotent": True,
            }
        existing_path = _manifest_path(root, manifest["manifest_id"])
        is_live_build = bool(getattr(args, "live", False) and not args.dry_run)
        if existing_path.exists() or existing_path.is_symlink():
            _checked_state_path(existing_path, file=True)
            existing = _read_json(existing_path)
            if existing == manifest and not is_live_build and recovery_journal is None:
                return {"operation": "build", "dry_run": bool(args.dry_run), "status": existing.get("status", "built"), "adapter": {"mode": "existing"}, "manifest": existing, "idempotent": True}
            if not _same_manifest_identity(existing, manifest):
                raise HarnessError("manifest identity already exists with different metadata")
            if recovery_journal is not None and existing.get("parent_manifest_id") != recovery_journal["previous"]["manifest_id"]:
                raise HarnessError("replacement target parent_manifest_id must match the transition previous manifest")
            # The documented deeper-rollback path rebuilds a previously seen
            # SHA after retention removed its artifacts but kept its record.
            # The rebuild keeps the recorded lineage, so it cannot silently
            # repoint the rollback target of that candidate.
            manifest = {
                **manifest,
                "created_at": existing.get("created_at", manifest["created_at"]),
                "parent_manifest_id": existing.get("parent_manifest_id"),
            }
        adapter_info: Dict[str, str] = {"mode": "metadata-only"}
        if getattr(args, "live", False) and not args.dry_run:
            adapter = GrafLocalAdapter(_repo_root(), root)
            adapter_info = (
                adapter.build(manifest, allow_schema_recovery=True)
                if for_schema_recovery
                else adapter.build(manifest)
            )
            _validate_manifest(manifest)
            if recovery_journal is not None:
                _assert_schema_recovery_target(root, recovery_journal, manifest, require_stateful_digests=True, require_distinct_manifest=True)
        elif getattr(args, "live", False):
            adapter_info = {"mode": "live-dry-run"}
        if not args.dry_run:
            _mkdirs(root)
            _write_json(existing_path, manifest)
        return {"operation": "build", "dry_run": bool(args.dry_run), "adapter": adapter_info, "manifest": manifest}


def _same_manifest_identity(existing: Dict[str, Any], candidate: Dict[str, Any]) -> bool:
    """Say whether two records describe the same immutable candidate.

    Rebuilding artifacts after retention removed the files must stay possible,
    so the comparison covers the identity of the candidate and ignores the
    fields that legitimately differ between two runs. Live build resolves
    image and app digests after this comparison, so those derived digests must
    not prevent rebuilding a candidate whose source identity is unchanged.
    """
    fields = ("schema_version", "manifest_id", "feature_id", "source_sha", "migration_head")
    if not all(existing.get(field) == candidate.get(field) for field in fields):
        return False
    existing_components = existing.get("components")
    candidate_components = candidate.get("components")
    if not isinstance(existing_components, dict) or not isinstance(candidate_components, dict):
        return False
    if set(existing_components) != set(candidate_components):
        return False
    if not all(
        isinstance(existing_components[name], dict) and isinstance(candidate_components[name], dict)
        for name in existing_components
    ):
        return False
    return all(
        existing_components[name].get("source_sha") == candidate_components[name].get("source_sha")
        and existing_components[name].get("version") == candidate_components[name].get("version")
        for name in existing_components
    )


def _publish_active(root: Path, manifest: Dict[str, Any], mode: str) -> None:
    if _state_ownership(root) and mode != "live":
        raise HarnessError("shared Dev state requires live active publication")
    try:
        _mkdirs(root)
        _write_json(_manifest_path(root, manifest["manifest_id"]), manifest)
        _write_json(root / "active-manifest.json", {
            "schema_version": POINTER_VERSION, "manifest_id": manifest["manifest_id"],
            "runtime_mode": mode, "updated_at": now(),
        })
        recovery = root / "rollback-required.json"
        if recovery.exists():
            receipt = _read_json(recovery)
            journal = _read_schema_transition(root)
            if "operation" not in receipt and journal and journal["phase"] not in {"complete", "recovered"}:
                recovery.unlink()
    except OSError as exc:
        if mode == "live":
            GrafLocalAdapter(_repo_root(), root)._mark_rollback_required(manifest)
        raise HarnessError("active Dev metadata publication failed; recovery required") from exc


def operation_promote(args: argparse.Namespace) -> Dict[str, Any]:
    _assert_dev_environment()
    root = state_dir(live=bool(getattr(args, "live", False)))
    if _state_ownership(root) and not getattr(args, "live", False) and not args.dry_run:
        raise HarnessError("shared Dev state requires live promotion")
    candidate = _read_json(Path(args.manifest).resolve())
    _validate_manifest(candidate)
    if candidate.get("migration_head") in {None, "", "unknown"}:
        raise HarnessError("manifest migration_head must be resolved before promotion")
    with state_lock(root):
        _assert_no_schema_transition(root)
        recovery = _read_ordinary_operation(root)
        if recovery is not None and (not getattr(args, "live", False) or args.dry_run):
            raise HarnessError("unfinished operation requires an exact live retry")
        if recovery is not None and not _same_pinned_manifest(candidate, recovery["target"]):
            raise HarnessError("recovery candidate differs from its complete pinned target")
        active = _load_active(root)
        expected_parent = candidate.get("parent_manifest_id")
        same_active = active is not None and candidate["manifest_id"] == active["manifest_id"]
        if recovery is None and same_active and candidate != active:
            raise HarnessError("active manifest identity must not be changed")
        if recovery is None and active and not same_active and expected_parent != active["manifest_id"]:
            raise HarnessError("candidate parent manifest is stale; rebuild from current active Dev manifest")
        if recovery is None and active is None and expected_parent is not None:
            raise HarnessError("candidate parent manifest is unavailable")
        if recovery is None and active and candidate["manifest_id"] == active["manifest_id"]:
            pointer = _read_json(root / "active-manifest.json") if (root / "active-manifest.json").exists() else {}
            runtime_mode = pointer.get("runtime_mode")
            live_runtime = GrafLocalAdapter(_repo_root(), root)._runtime_is_live(
                _read_json(root / "runtime.json") if (root / "runtime.json").exists() else None
            ) if getattr(args, "live", False) and not args.dry_run else False
            installed_app = _installed_app_state()["installed"] if getattr(args, "live", False) and not args.dry_run else False
            if not getattr(args, "live", False) or (
                runtime_mode == "live" and live_runtime and installed_app
            ):
                return {"operation": "promote", "dry_run": bool(args.dry_run), "status": "active", "manifest": active, "idempotent": True}
        if str(candidate.get("feature_id")) == "229" and not args.dry_run and not getattr(args, "live", False):
            health = candidate.get("health", {})
            if not isinstance(health, dict) or health.get("result") != "pass":
                raise HarnessError(
                    "metadata-only promotion requires an authoritative smoke-PASS manifest; use --live"
                )
        promoted = dict(candidate)
        promoted["status"] = "active"
        promoted["promoted_at"] = now()
        promoted["parent_manifest_id"] = expected_parent if same_active else active["manifest_id"] if active else None
        _validate_manifest(promoted)
        adapter_info: Dict[str, str] = {"mode": "metadata-only"}
        if getattr(args, "live", False) and not args.dry_run:
            options = {"previous_checkout": args.previous_checkout} if getattr(args, "previous_checkout", None) else {}
            adapter_info = GrafLocalAdapter(_repo_root(), root).promote(promoted, **options)
            checks = adapter_info.get("checks", {})
            promoted["health"] = {
                "result": "pass" if checks and all(value == "pass" for value in checks.values()) else "fail",
                "checked_at": now(),
                "checks": checks,
            }
            _validate_manifest(promoted)
        if not args.dry_run:
            if not adapter_info.get("published"):
                _publish_active(root, promoted, adapter_info["mode"])
            if adapter_info.get("schema_operation"):
                journal = _read_schema_transition(root)
                GrafLocalAdapter(_repo_root(), root)._schema_phase(journal, "complete")
    return {"operation": "promote", "dry_run": bool(args.dry_run), "status": "ready" if args.dry_run else "active", "adapter": adapter_info, "manifest": promoted}


def operation_recover_schema(args):
    _assert_dev_environment()
    root = state_dir(live=True)
    target_manifest_arg = getattr(args, "target_manifest", None)
    with state_lock(root):
        journal = _read_schema_transition(root)
        if not journal or journal["phase"] in {"complete", "recovered"}:
            raise HarnessError("no unfinished schema transition")
        adapter = GrafLocalAdapter(_repo_root(), root)
        adapter._assert_supported()
        if target_manifest_arg:
            replacement_path = Path(target_manifest_arg).resolve()
            _checked_state_path(replacement_path, file=True)
            replacement = _read_json(replacement_path)
            _validate_manifest(replacement)
            _assert_schema_recovery_target(root, journal, replacement, require_stateful_digests=True, require_distinct_manifest=True)
            adapter._checkout_adapter(adapter.root, replacement)
            previous = adapter._checkout_adapter(Path(journal["previous_checkout"]), journal["previous"], journal["previous_runtime"])
            for controller, manifest in ((adapter, replacement), (previous, journal["previous"])):
                controller._assert_manifest_images(manifest, controller._env(manifest))
            adapter._checked_app_bundle(replacement)
            adapter._compose_config(adapter._env(replacement))
            actual_heads = adapter._schema_heads(replacement)
            if actual_heads != [replacement["migration_head"]]:
                raise HarnessError("replacement migration image Alembic head does not match manifest migration_head")
            # Stop any surviving containers from the superseded target before updating the journal.
            adapter._schema_stop(journal["target"])
            adapter._schema_check_volumes(journal)
            superseded = list(journal.get("superseded_targets", []))
            superseded.append(journal["target"])
            journal["superseded_targets"] = superseded
            journal["target"] = replacement
            journal["target_checkout"] = str(adapter.root)
        else:
            adapter._checkout_adapter(adapter.root, journal["target"])
            previous = adapter._checkout_adapter(Path(journal["previous_checkout"]), journal["previous"], journal["previous_runtime"])
            for controller, manifest in ((adapter, journal["target"]), (previous, journal["previous"])):
                controller._assert_manifest_images(manifest, controller._env(manifest))
        journal["controller_pid"] = os.getpid()
        journal["controller_start"] = adapter._process_start_token(os.getpid())
        try:
            adapter._schema_phase(journal, journal["phase"])
            if target_manifest_arg:
                adapter._mark_rollback_required(journal["target"])
            result = adapter._schema_resume(journal, previous_adapter=previous)
        except BaseException:
            with contextlib.suppress(Exception):
                adapter._schema_stop(journal["target"])
            adapter._mark_rollback_required(journal["target"])
            raise HarnessError("schema recovery incomplete; stack stopped, journal retained")
        return {"operation": "recover-schema", "status": "active", "adapter": result}


def operation_rehydrate(args: argparse.Namespace) -> Dict[str, Any]:
    _assert_dev_environment()
    root = state_dir(live=True)
    manifest = _read_json(Path(args.manifest).resolve())
    _validate_manifest(manifest)
    with state_lock(root):
        adapter_info = GrafLocalAdapter(_repo_root(), root).rehydrate(manifest)
    return {"operation": "rehydrate", "status": "ready", "adapter": adapter_info, "manifest": manifest}


def operation_status(args: argparse.Namespace) -> Dict[str, Any]:
    _assert_dev_environment()
    root = state_dir(live=bool(getattr(args, "live", False)))
    journal = _read_schema_transition(root)
    if journal and journal["phase"] not in {"complete", "recovered"}:
        app_fields = _status_app_fields(
            recovery_hint="recover the unfinished schema transition before manual checks"
        )
        return {
            "operation": "status",
            "status": "rollback_required",
            "phase": journal["phase"],
            "source_sha": journal["target"]["source_sha"],
            "state_dir": str(root),
            **app_fields,
        }
    recovery_path = root / "rollback-required.json"
    if recovery_path.exists():
        recovery = _read_json(recovery_path)
        if (
            recovery.get("schema_version") != "dev-rollback-required.v1"
            or recovery.get("status") != "rollback_required"
            or not re.fullmatch(r"[0-9a-fA-F]{40}", str(recovery.get("source_sha", "")))
        ):
            raise HarnessError("rollback-required receipt is invalid")
        if "operation" in recovery:
            manifest = _read_ordinary_operation(root)["target"]
        else:
            manifest = _read_json(
                _manifest_path(root, _safe_id(str(recovery.get("manifest_id", "")), "manifest_id"))
            )
        _validate_manifest(manifest)
        if manifest["source_sha"] != recovery["source_sha"]:
            raise HarnessError("rollback-required receipt does not match its manifest")
        app_fields = _status_app_fields(
            recovery_hint="restore it from the rollback-required manifest before manual checks"
        )
        return {
            "operation": "status",
            "status": "rollback_required",
            "state_dir": str(root),
            "manifest": manifest,
            "recovery": recovery,
            **app_fields,
        }
    launch_recovery = root / "app-launch-validation-recovery.json"
    if launch_recovery.exists():
        return {
            "operation": "status", "status": "blocked", "state_dir": str(root),
            "reason": "inspect app-launch-validation-recovery.json before further app lifecycle work",
            "app_launch_recovery": _read_json(launch_recovery),
            **_status_app_fields(recovery_hint="resolve the interrupted launch validation first"),
        }
    active = _load_active(root)
    if active is None:
        app_fields = _status_app_fields(
            recovery_hint="no active manifest is available"
        )
        return {
            "operation": "status",
            "status": "blocked",
            "reason": "no active Dev manifest",
            "state_dir": str(root),
            **app_fields,
        }
    retention = {
        "active_manifest_id": str(active["manifest_id"]),
        "rollback_target_id": None,
        "artifacts_bytes": 0,
        "archive_present": False,
    }
    parent_id = active.get("parent_manifest_id")
    if isinstance(parent_id, str) and parent_id:
        retention["rollback_target_id"] = parent_id
        retention["archive_present"] = (root / "artifacts" / parent_id / "runtime-images.tar").is_file()
    artifacts = root / "artifacts"
    if artifacts.is_dir():
        retention["artifacts_bytes"] = sum(_path_bytes(child) for child in artifacts.iterdir())
    app_fields = _status_app_fields(
        recovery_hint="re-promote the active manifest from its exact-SHA checkout to restore it before manual checks"
    )
    return {
        "operation": "status",
        "status": active.get("status", "active"),
        "state_dir": str(root),
        "manifest": active,
        "retention": retention,
        **app_fields,
    }


def operation_prune(args: argparse.Namespace) -> Dict[str, Any]:
    """Apply the local artifact retention policy without building anything."""
    _assert_dev_environment()
    root = state_dir(live=bool(getattr(args, "live", False)))
    started_at = now()
    with state_lock(root):
        # An unfinished schema transition owns cold volume snapshots; a
        # rollback-required receipt means the runtime is not in a steady state.
        _assert_no_schema_transition(root)
        if (root / "rollback-required.json").exists():
            raise HarnessError("prune is blocked while rollback is required; recover the Dev runtime first")
        adapter = GrafLocalAdapter(_repo_root(), root)
        removed, partial_reasons, kept = adapter.estimate_or_apply_prune(dry_run=bool(args.dry_run))
        receipt = _prune_receipt(
            operation="prune",
            dry_run=bool(args.dry_run),
            removed=removed,
            kept=kept,
            status="partial" if partial_reasons else "ok",
            partial_reasons=partial_reasons,
            started_at=started_at,
            finished_at=now(),
        )
        if not args.dry_run:
            history = root / PRUNE_HISTORY_FILE
            if history.is_symlink():
                raise HarnessError(f"refusing to append to a symlinked prune history: {history}")
            try:
                with history.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n")
            except OSError as exc:
                preserved = root / f"{PRUNE_HISTORY_FILE}.failed-{started_at.replace(':', '').replace('-', '')}"
                _write_json(preserved, receipt)
                raise HarnessError(
                    f"prune receipt could not be appended to history; receipt preserved at {preserved}: {exc}"
                ) from exc
        return {"operation": "prune", **receipt}


def operation_validate_app_launch(args: argparse.Namespace) -> Dict[str, Any]:
    _assert_dev_environment()
    if not getattr(args, "live", False):
        raise HarnessError("launch validation requires explicit --live")
    root = state_dir(live=True)
    with state_lock(root):
        _assert_no_schema_transition(root)
        if (root / "rollback-required.json").exists():
            raise HarnessError("launch validation requires resolved recovery state")
        active = _load_active(root)
        if active is None:
            raise HarnessError("launch validation requires an active live Dev manifest")
        _validate_manifest(active)
        pointer = _read_json(root / "active-manifest.json")
        if active["status"] != "active" or pointer.get("runtime_mode") != "live":
            raise HarnessError("launch validation requires an active live Dev manifest")
        adapter = GrafLocalAdapter(_repo_root(), root)
        adapter._assert_supported()
        tooling_sha = _sha(_run_command(["git", "rev-parse", "HEAD"], cwd=adapter.root))
        # The checked tool can observe an older installed app; these are distinct SHAs.
        adapter._assert_launch_tooling(tooling_sha)
        destination = _dev_app_destination()
        adapter._validate_launch_bundle(active, destination)
        was_running = adapter._app_is_running(destination)
        if was_running and not getattr(args, "restart_idle_app", False):
            raise HarnessError("Dev is running; confirm idle before explicit --restart-idle-app")
        initial_identity = adapter._app_launch_identity(destination) if was_running else None
        log_directory = Path(tempfile.mkdtemp(prefix="graf-dev-launch-"))
        recovery_path = root / "app-launch-validation-recovery.json"
        recovery = {
            "status": "in_progress", "source_sha": active["source_sha"],
            "tooling_sha": tooling_sha, "was_running": was_running,
            "initial_identity": initial_identity, "owned_identity": None,
            "temporary_log_directory": str(log_directory),
        }
        try:
            _write_json(recovery_path, recovery)
        except BaseException:
            shutil.rmtree(log_directory)
            raise
        attempted_launch = False
        owned_identity = None
        validation_error = None
        try:
            if was_running:
                adapter._terminate_dev_app(destination, expected_identity=initial_identity)
            attempted_launch = True
            adapter._launch_dev_app(destination, log_directory=log_directory)
            owned_identity = adapter._app_launch_identity(destination)
            recovery["owned_identity"] = owned_identity
            _write_json(recovery_path, recovery)
            result = _run_command([
                "sh", str(adapter.root / "apps/macos/Scripts/validate-packaged-app-launch.sh"),
                "--observe-installed-dev", owned_identity, str(log_directory),
            ], cwd=adapter.root)
            if result != "packaged_app_launch=pass minimum_seconds=5 architecture=native lifecycle=dev-harness":
                raise HarnessError("installed startup validator did not return its expected result")
        except BaseException as exc:
            validation_error = exc
        try:
            if attempted_launch and adapter._app_is_running(destination):
                if owned_identity is None or adapter._app_launch_identity(destination) != owned_identity:
                    raise HarnessError("refusing to terminate an unverified replacement Dev process")
                adapter._terminate_dev_app(destination, expected_identity=owned_identity)
            # The test process has stopped; no process can still use this log root.
            shutil.rmtree(log_directory)
            if was_running:
                adapter._launch_dev_app(destination)
            if adapter._app_is_running(destination) != was_running:
                raise HarnessError("installed Dev running state was not restored")
        except BaseException as exc:
            _write_json(recovery_path, {
                **recovery, "status": "recovery_required",
                "temporary_log_directory": str(log_directory) if log_directory.exists() else None,
                "validation_failed": validation_error is not None,
                "validation_error": type(validation_error).__name__ if validation_error else None,
                "validation_message": str(validation_error)[:500] if validation_error else None,
                "restoration_error": type(exc).__name__,
                "restoration_message": str(exc)[:500],
            })
            raise HarnessError(
                "installed startup restoration failed; inspect app-launch-validation-recovery.json; "
                f"validation_failed={validation_error is not None}"
            ) from exc
        recovery_path.unlink()
        if validation_error is not None:
            raise validation_error
        adapter._assert_launch_tooling(tooling_sha)
        adapter._validate_launch_bundle(active, destination)
        if _load_active(root) != active:
            raise HarnessError("active Dev manifest changed during launch validation")
        return {
            "operation": "validate-app-launch", "status": "pass", "lifecycle": "dev-harness",
            "tooling_sha": tooling_sha, "source_sha": active["source_sha"],
            "manifest_id": active["manifest_id"], "process_identity": owned_identity,
            "minimum_seconds": 5, "markers": ["app_launch_finished", "app_main_window_presented"],
            "restored_running": was_running, "temporary_logs_removed": True,
        }


def operation_smoke(args: argparse.Namespace) -> Dict[str, Any]:
    _assert_dev_environment()
    if not getattr(args, "live", False) and not getattr(args, "fixture", False):
        raise HarnessError("smoke requires an explicit --live or --fixture mode")
    root = state_dir(live=bool(getattr(args, "live", False)))
    _assert_no_schema_transition(root)
    _assert_no_ordinary_operation(root)
    active = _load_active(root)
    if active is None:
        raise HarnessError("smoke requires an active Dev manifest")
    _validate_manifest(active)
    if getattr(args, "live", False) and not args.fixture:
        checks = GrafLocalAdapter(_repo_root(), root).smoke(active)
        status = "pass" if all(value == "pass" for value in checks.values()) else "fail"
        checks["mode"] = "live"
    else:
        checks = {
            "backend_health": "pass",
            "frontend_reachability": "pass",
            "auth_session_bootstrap": "pass",
            "representative_api": "pass",
            "temporal_readiness": "pass",
            "processing_worker_readiness": "pass",
            "media_worker_readiness": "pass",
            "maintenance_readiness": "pass",
            "app_identity": "pass",
            "app_presentation": "pass",
            "exact_source_sha": "pass",
            "database_readiness": "pass",
            "storage_readiness": "pass",
            "migration_readiness": "pass",
            "mode": "fixture" if args.fixture else "metadata-only; use --live for local probes",
            "authoritative": "false" if args.fixture else "unknown",
        }
        status = "pass"
    if getattr(args, "live", False):
        _state_ownership(root, live=True)
        _assert_no_ordinary_operation(root)
        if _load_active(root) != active:
            raise HarnessError("active Dev identity changed during smoke; retry after the operation")
    return {"operation": "smoke", "status": status, "manifest_id": active["manifest_id"], "source_sha": active["source_sha"], "checks": checks}


def operation_rollback(args: argparse.Namespace) -> Dict[str, Any]:
    _assert_dev_environment()
    # Rollback may inspect an explicitly isolated fixture; live promotion/build
    # remain pinned to the repository-global runtime state.
    root = state_dir(live=bool(getattr(args, "live", False)))
    if _state_ownership(root) and not getattr(args, "live", False) and not args.dry_run:
        raise HarnessError("shared Dev state requires live rollback")
    with state_lock(root):
        _assert_no_schema_transition(root)
        recovery = _read_ordinary_operation(root)
        if recovery is not None and (not getattr(args, "live", False) or args.dry_run):
            raise HarnessError("unfinished operation requires an exact live retry")
        active = _load_active(root)
        if active is None:
            raise HarnessError("rollback requires an active Dev manifest")
        pointer_path = root / "active-manifest.json"
        if not args.dry_run and pointer_path.exists() and not getattr(args, "live", False):
            pointer = _read_json(pointer_path)
            if pointer.get("runtime_mode") == "live" or (root / "runtime.json").exists():
                raise HarnessError(
                    "live Dev state is active; refusing metadata-only rollback without runtime restoration"
                )
        target_id = args.manifest_id or (recovery["target"]["manifest_id"] if recovery else active.get("parent_manifest_id"))
        if not target_id:
            raise HarnessError("no parent manifest is available for rollback")
        target = _read_json(_manifest_path(root, _safe_id(str(target_id), "manifest_id")))
        _validate_manifest(target)
        adapter_info: Dict[str, Any] = {"mode": "metadata-only"}
        if getattr(args, "live", False) and not args.dry_run:
            options = {key: getattr(args, key) for key in ("previous_checkout", "target_checkout") if getattr(args, key, None)}
            adapter_info = GrafLocalAdapter(_repo_root(), root).rollback(active, target, **options)
        if not args.dry_run:
            target = dict(target)
            target["status"] = "active"
            if getattr(args, "live", False):
                target["promoted_at"] = now()
                target["health"] = {
                    "result": "pass",
                    "checked_at": now(),
                    "checks": adapter_info.get("checks", {}),
                }
            if not adapter_info.get("published"):
                _publish_active(root, target, adapter_info["mode"])
    return {
        "operation": "rollback",
        "dry_run": bool(args.dry_run),
        "status": "ready" if args.dry_run else "active",
        "adapter": adapter_info,
        "manifest": target,
    }


def operation_reset_data(args: argparse.Namespace) -> Dict[str, Any]:
    if not args.confirm_dev_reset:
        raise HarnessError("reset-data requires --confirm-dev-reset")
    root = state_dir(live=bool(getattr(args, "live", False)))
    if _state_ownership(root) and not args.dry_run:
        raise HarnessError("shared Dev state cannot be reset by a metadata-only operation")
    _assert_dev_environment()
    with state_lock(root):
        _assert_no_schema_transition(root)
        _assert_no_ordinary_operation(root)
        if not args.dry_run:
            pointer_path = root / "active-manifest.json"
            if pointer_path.exists():
                pointer = _read_json(pointer_path)
                runtime_path = root / "runtime.json"
                runtime = _read_json(runtime_path) if runtime_path.exists() else None
                live_runtime = GrafLocalAdapter(_repo_root(), root)._runtime_is_live(runtime)
                if pointer.get("runtime_mode") == "live" or live_runtime:
                    raise HarnessError(
                        "refusing metadata-only reset while the live Dev runtime is active; "
                        "stop or restore it first"
                    )
            _atomic_write(root / "last-reset.json", json.dumps({"operation": "reset-data", "scope": "metadata-only-dev-state", "at": now()}, indent=2) + "\n")
            with contextlib.suppress(FileNotFoundError):
                pointer_path.unlink()
    return {"operation": "reset-data", "dry_run": bool(args.dry_run), "status": "ready" if args.dry_run else "reset", "scope": "metadata-only-dev-state", "state_dir": str(root)}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Portable metadata-only GRAF Dev harness")
    sub = p.add_subparsers(dest="operation", required=True)
    adoption = sub.add_parser("adopt-state", help="bind the repository to its existing machine state without moving it")
    adoption.add_argument("--state-root", type=Path, required=True)
    adoption.add_argument("--expected-repository", required=True)
    expected = adoption.add_mutually_exclusive_group(required=True)
    expected.add_argument("--expected-active-sha")
    expected.add_argument("--expect-empty", action="store_true")
    adoption.add_argument("--confirm-repository-ownership", action="store_true")
    adoption.add_argument("--classification", type=Path, help="explicit complete plan for preserved historical roots")
    build = sub.add_parser("build")
    build.add_argument("--sha", required=True)
    build.add_argument("--feature-id", default=None)
    build.add_argument("--operator", default=os.environ.get("GRAF_DEV_OPERATOR", "local"))
    build.add_argument("--migration-head", default="unknown")
    build.add_argument("--dry-run", action="store_true")
    build.add_argument("--live", action="store_true", help="explicitly run the GRAF local build adapter")
    build.add_argument("--for-schema-recovery", action="store_true", help="build a same-head replacement manifest while a schema transition is in writers_may_have_started")
    promote = sub.add_parser("promote")
    promote.add_argument("--manifest", required=True)
    promote.add_argument("--dry-run", action="store_true")
    promote.add_argument("--live", action="store_true", help="explicitly start the local stack and install GRAF Dev")
    promote.add_argument("--previous-checkout", help="clean exact-SHA checkout of the active runtime for verified compensation")
    rehydrate = sub.add_parser("rehydrate")
    rehydrate.add_argument("--manifest", required=True)
    status = sub.add_parser("status")
    status.add_argument("--json", action="store_true")
    smoke = sub.add_parser("smoke")
    smoke.add_argument("--json", action="store_true")
    smoke.add_argument("--fixture", action="store_true")
    smoke.add_argument("--live", action="store_true", help="explicitly run HTTP and installed-app probes")
    launch = sub.add_parser("validate-app-launch")
    launch.add_argument("--live", action="store_true")
    launch.add_argument("--restart-idle-app", action="store_true", help="operator has just verified idle, no calls or unsaved work")
    rollback = sub.add_parser("rollback")
    rollback.add_argument("--manifest-id")
    rollback.add_argument("--dry-run", action="store_true")
    rollback.add_argument("--live", action="store_true", help="explicitly restore the local live Dev target")
    rollback.add_argument("--previous-checkout", help="clean exact-SHA checkout of the active runtime for verified compensation")
    rollback.add_argument("--target-checkout", help="clean exact-SHA checkout of the rollback target; run controller from the active SHA")
    prune = sub.add_parser("prune")
    prune.add_argument("--dry-run", action="store_true")
    prune.add_argument("--json", action="store_true")
    recover = sub.add_parser("recover-schema")
    recover.add_argument("--target-manifest", help="verified same-head replacement manifest for forward recovery from writers_may_have_started")
    guard = sub.add_parser("schema-start-guard")
    guard.add_argument("--state-root", type=Path, required=True)
    guard.add_argument("--sha", required=True)
    reset = sub.add_parser("reset-data")
    reset.add_argument("--confirm-dev-reset", action="store_true")
    reset.add_argument("--dry-run", action="store_true")
    return p


def dispatch(args: argparse.Namespace) -> Dict[str, Any]:
    if args.operation == "adopt-state":
        return operation_adopt_state(args)
    if args.operation == "schema-start-guard":
        _schema_start_guard(args.state_root, args.sha)
        return {"status": "allowed"}
    if args.operation == "recover-schema":
        return operation_recover_schema(args)
    if args.operation == "validate-app-launch":
        return operation_validate_app_launch(args)
    return {"build": operation_build, "promote": operation_promote, "rehydrate": operation_rehydrate, "status": operation_status, "smoke": operation_smoke, "rollback": operation_rollback, "reset-data": operation_reset_data, "prune": operation_prune}[args.operation](args)


def main(argv: Optional[list[str]] = None) -> int:
    args = parser().parse_args(argv)
    try:
        result = dispatch(args)
    except HarnessError as exc:
        print(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if args.operation == "status" and result.get("status") in {"blocked", "rollback_required"}:
        return 1
    if args.operation == "smoke" and result.get("status") != "pass":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
