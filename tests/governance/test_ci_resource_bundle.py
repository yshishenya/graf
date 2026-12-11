"""Offline contract for the pinned CI resource verifier (refusals, never downloads)."""

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci_resource_bundle.py"


def load():
    spec = importlib.util.spec_from_file_location("ci_resource_bundle", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload(tmp_path, name="tool.tar.gz", data=b"payload"):
    path = tmp_path / name
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest(), len(data)


def manifest(path, sha, size, arch="amd64", archive="tar.gz"):
    return {
        "schema_version": 1,
        "resources": [
            {
                "name": path.name,
                "version": "1.2.3",
                "os": "linux",
                "arch": arch,
                "url": "https://example.invalid/tool.tar.gz",
                "sha256": sha,
                "size": size,
                "archive": archive,
            }
        ],
    }


def write(tmp_path, manifest_value, revoked=()):
    m, r = tmp_path / "manifest.json", tmp_path / "revoked.json"
    m.write_text(json.dumps(manifest_value))
    r.write_text(json.dumps({"schema_version": 1, "revoked": [{"sha256": x} for x in revoked]}))
    return m, r


def tar_with(names, tmp_path):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for name in names:
            data = b"x"
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_verified_bundle_reports_version_and_hash(tmp_path):
    archive, sha, size = payload(tmp_path)
    archive.write_bytes(tar_with(["bin/tool"], tmp_path))
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    size = archive.stat().st_size
    m, r = write(tmp_path, manifest(archive, sha, size))
    verified = load().verify(m, r, "linux", "amd64", tmp_path)
    assert verified == [(archive.name, "1.2.3", sha)]


def test_missing_mismatched_and_revoked_are_refused(tmp_path):
    archive, sha, size = payload(tmp_path)
    archive.write_bytes(tar_with(["bin/tool"], tmp_path))
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    size = archive.stat().st_size
    module = load()
    m, r = write(tmp_path, manifest(archive, sha, size))
    assert module.verify(m, r, "linux", "amd64", tmp_path)
    # A different hash is a mismatch, not a fallback.
    m2, r2 = write(tmp_path, manifest(archive, "0" * 64, size))
    try:
        module.verify(m2, r2, "linux", "amd64", tmp_path)
    except module.Refused as exc:
        assert str(exc) == "resource_hash_mismatch"
    else:
        raise AssertionError("hash mismatch accepted")
    # An absent file is refused before any archive is opened.
    m3, r3 = write(tmp_path, manifest(Path("absent.tar.gz"), sha, size))
    try:
        module.verify(m3, r3, "linux", "amd64", tmp_path)
    except module.Refused as exc:
        assert str(exc) == "resource_missing"
    else:
        raise AssertionError("missing resource accepted")
    # Revocation wins over a byte-perfect archive.
    m4, r4 = write(tmp_path, manifest(archive, sha, size), revoked=[sha])
    try:
        module.verify(m4, r4, "linux", "amd64", tmp_path)
    except module.Refused as exc:
        assert str(exc) == "resource_revoked"
    else:
        raise AssertionError("revoked resource accepted")


def test_wrong_size_and_profile_are_refused(tmp_path):
    archive, sha, size = payload(tmp_path)
    module = load()
    m, r = write(tmp_path, manifest(archive, sha, size + 1))
    for call, reason in [
        ((m, r, "linux", "amd64", tmp_path), "resource_size_mismatch"),
        ((m, r, "linux", "arm64", tmp_path), "no_resources_for_profile"),
    ]:
        try:
            module.verify(*call)
        except module.Refused as exc:
            assert str(exc) == reason
        else:
            raise AssertionError(f"{reason} not refused")


def test_unsafe_archives_are_refused_before_extraction(tmp_path):
    module = load()
    for names in (["../escape"], ["/etc/passwd"], ["ok", "../../escape"]):
        archive = tmp_path / "bad.tar.gz"
        archive.write_bytes(tar_with(names, tmp_path))
        try:
            module.safe_members(archive)
        except module.Refused as exc:
            assert str(exc) == "archive_path_invalid"
        else:
            raise AssertionError(f"unsafe archive accepted: {names}")
    link = tmp_path / "link.tar.gz"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        info = tarfile.TarInfo("link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        bundle.addfile(info)
    link.write_bytes(buffer.getvalue())
    try:
        module.safe_members(link)
    except module.Refused as exc:
        assert str(exc) == "archive_link"
    else:
        raise AssertionError("symlink archive accepted")


def test_zip_symlink_and_empty_manifest_are_refused(tmp_path):
    module = load()
    zpath = tmp_path / "b.zip"
    with zipfile.ZipFile(zpath, "w") as bundle:
        info = zipfile.ZipInfo("link")
        info.external_attr = (0o120777) << 16
        bundle.writestr(info, "/etc/passwd")
    try:
        module.safe_members(zpath)
    except module.Refused as exc:
        assert str(exc) == "archive_link"
    else:
        raise AssertionError("zip symlink accepted")
    m, r = write(tmp_path, {"schema_version": 1, "resources": []})
    try:
        module.verify(m, r, "linux", "amd64", tmp_path)
    except module.Refused as exc:
        assert str(exc) == "no_resources_for_profile"
    else:
        raise AssertionError("empty manifest selected resources")


def test_cli_refuses_without_traceback(tmp_path):
    m, r = write(tmp_path, {"schema_version": 1, "resources": []})
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--manifest", str(m), "--revoked", str(r),
         "--bundle-dir", str(tmp_path), "--require-resources"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 1 and "refused" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_plan_lists_only_the_target_profile_and_refuses_empty(tmp_path):
    archive, sha, size = payload(tmp_path)
    module = load()
    m, r = write(tmp_path, manifest(archive, sha, size))
    assert module.plan(m, r, "linux", "amd64") == [
        {
            "name": archive.name,
            "version": "1.2.3",
            "url": "https://example.invalid/tool.tar.gz",
            "sha256": sha,
            "size": size,
            "archive": "tar.gz",
        }
    ]
    empty, empty_revoked = write(tmp_path, {"schema_version": 1, "resources": []})
    try:
        module.plan(empty, empty_revoked, "linux", "amd64")
    except module.Refused as exc:
        assert str(exc) == "no_resources_for_profile"
    else:
        raise AssertionError("empty plan accepted")
    # Revocation is decided before any download can start.
    revoked_manifest, revoked_register = write(tmp_path, manifest(archive, sha, size), revoked=[sha])
    try:
        module.plan(revoked_manifest, revoked_register, "linux", "amd64")
    except module.Refused as exc:
        assert str(exc) == "resource_revoked"
    else:
        raise AssertionError("revoked resource planned for download")


def test_declared_zip_format_wins_over_the_file_suffix(tmp_path):
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as bundle:
        bundle.writestr("bin/tool", "x")
    archive = tmp_path / "tool.bin"
    archive.write_bytes(body.getvalue())
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    module = load()
    m, r = write(tmp_path, manifest(archive, sha, archive.stat().st_size, archive="zip"))
    assert module.verify(m, r, "linux", "amd64", tmp_path) == [("tool.bin", "1.2.3", sha)]


def test_root_directory_entries_in_archives_are_allowed(tmp_path):
    module = load()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        root = tarfile.TarInfo(".")
        root.type = tarfile.DIRTYPE
        bundle.addfile(root)
        data = b"x"
        info = tarfile.TarInfo("./binary")
        info.size = len(data)
        bundle.addfile(info, io.BytesIO(data))
    archive = tmp_path / "root.tar.gz"
    archive.write_bytes(buffer.getvalue())
    assert module.safe_members(archive, "tar.gz") == ["./binary"]
