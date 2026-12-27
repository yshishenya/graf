from __future__ import annotations

import hashlib
import json
import os
import stat
import struct
import subprocess
import zlib
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infra/scripts/publish-appcast-remote.sh"
VERSION = "2026.09.20.1"


def write_sidecars(archive: Path, appcast: Path, attestation_commit: str = "a" * 40) -> None:
    (archive.parent / f"GRAF-{VERSION}.sha256").write_text(
        "{}  {}\n{}  {}\n".format(
            hashlib.sha256(archive.read_bytes()).hexdigest(),
            archive.name,
            hashlib.sha256(appcast.read_bytes()).hexdigest(),
            appcast.name,
        ),
        encoding="utf-8",
    )
    (archive.parent / f"GRAF-{VERSION}-signing-attestation.json").write_text(
        json.dumps({"releaseRef": f"v{VERSION}", "commit": attestation_commit}),
        encoding="utf-8",
    )


def run_publish(
    tmp_path: Path, *extra: str, attestation_commit: str = "a" * 40
) -> subprocess.CompletedProcess[str]:
    archive = tmp_path / "GRAF-2026.09.20.1.zip"
    archive.write_bytes(b"signed archive")
    appcast = tmp_path / "graf-appcast.xml"
    appcast.write_text(
        """<?xml version=\"1.0\"?>
<rss xmlns:sparkle=\"http://www.andymatuschak.org/xml-namespaces/sparkle\">
  <channel><item>
    <title>2026.09.20.1</title>
    <sparkle:version>2026.09.20.1</sparkle:version>
    <enclosure sparkle:edSignature=\"fixture-signature\" url=\"https://rec.2brain.pro/static/public/downloads/GRAF-2026.09.20.1.zip\" length="14" />
  </item></channel>
</rss>
""",
        encoding="utf-8",
    )
    write_sidecars(archive, appcast, attestation_commit)
    return subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--version",
            "2026.09.20.1",
            "--archive",
            str(archive),
            "--appcast",
            str(appcast),
            "--source-sha",
            "a" * 40,
            "--dry-run",
            *extra,
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_dry_run_validates_signed_archive_and_feed_binding(tmp_path: Path) -> None:
    result = run_publish(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "appcast_local_validation=pass" in result.stdout
    assert "appcast_artifact_binding=pass" in result.stdout
    assert "appcast_publish=dry_run" in result.stdout
    assert "archive_sha256=" in result.stdout
    assert "appcast_sha256=" in result.stdout


def test_publisher_verifies_public_feed_after_remote_install() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "verify_public_feed" in source
    assert "public_feed=pass" in source
    assert "public_archive_length_mismatch" in source
    assert "public_appcast_signature_mismatch" in source
    assert "public_archive_sha256_mismatch" in source
    assert "signing_attestation" in source
    assert "source_sha_required" in source
    assert "release checksum does not match prepared bytes" in source
    assert '[[ "$live_signature" == "$local_appcast_signature" ]]' in source
    assert '[[ "$live_archive_sha" == "$archive_sha" ]]' in source
    assert ".graf-appcast-publish.lock" in source
    assert "remote_publication_in_progress" in source
    assert "appcast_publish=rolled_back" in source
    assert ".graf-appcast-transaction-" in source
    assert "kill -0" in source


def test_remote_transaction_journal_is_durable_before_each_swap() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "recover_stale_transactions()" in source
    assert "rollback_transaction_file()" in source
    assert "archive_name=%s" in source
    assert source.index("recover_stale_transactions\nwrite_transaction") < source.index(
        'if [[ -e "$archive_target" ]]'
    )
    assert source.index('archive_installed=1\n  write_transaction\n  mv -- "$archive_temporary"') < source.index(
        'mv -- "$archive_temporary" "$archive_target"'
    )
    assert source.index('appcast_updated=1\nwrite_transaction\nmv -- "$appcast_temporary"') < source.index(
        'mv -- "$appcast_temporary" "$appcast_target"'
    )


def test_dry_run_rejects_a_feed_length_mismatch(tmp_path: Path) -> None:
    archive = tmp_path / "GRAF-2026.09.20.1.zip"
    archive.write_bytes(b"signed archive")
    appcast = tmp_path / "graf-appcast.xml"
    appcast.write_text(
        '<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">'
        '<item><sparkle:version>2026.09.20.1</sparkle:version>'
        '<enclosure sparkle:edSignature="fixture-signature" '
        'url="https://rec.2brain.pro/static/public/downloads/GRAF-2026.09.20.1.zip" length="1"/>'
        '</item></rss>',
        encoding="utf-8",
    )
    write_sidecars(archive, appcast)
    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--version",
            "2026.09.20.1",
            "--archive",
            str(archive),
            "--appcast",
            str(appcast),
            "--source-sha",
            "a" * 40,
            "--dry-run",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "appcast enclosure length differs" in result.stderr


def test_dry_run_rejects_an_unapproved_remote_path(tmp_path: Path) -> None:
    result = run_publish(tmp_path, "--remote-path", "/tmp/infra/runtime/public-downloads")

    assert result.returncode != 0
    assert "remote_path_not_allowed" in result.stderr


def test_dry_run_rejects_an_unsafe_remote_host(tmp_path: Path) -> None:
    result = run_publish(tmp_path, "--host", "-oProxyCommand=touch /tmp/pwned")

    assert result.returncode != 0
    assert "remote_host_invalid" in result.stderr


def test_dry_run_requires_the_exact_public_archive_path(tmp_path: Path) -> None:
    archive = tmp_path / "GRAF-2026.09.20.1.zip"
    archive.write_bytes(b"signed archive")
    appcast = tmp_path / "graf-appcast.xml"
    appcast.write_text(
        '<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">'
        '<item><sparkle:version>2026.09.20.1</sparkle:version>'
        '<enclosure sparkle:edSignature="fixture-signature" '
        'url="https://rec.2brain.pro/static/other/GRAF-2026.09.20.1.zip" length="14"/>'
        '</item></rss>',
        encoding="utf-8",
    )
    write_sidecars(archive, appcast)
    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--version",
            "2026.09.20.1",
            "--archive",
            str(archive),
            "--appcast",
            str(appcast),
            "--source-sha",
            "a" * 40,
            "--dry-run",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "expected HTTPS public archive" in result.stderr


def test_dry_run_rejects_an_attestation_for_another_source(tmp_path: Path) -> None:
    result = run_publish(tmp_path, attestation_commit="b" * 40)

    assert result.returncode != 0
    assert "attestation commit does not match source SHA" in result.stderr


def make_pkg_bytes(version: str = VERSION, *, bundle_id: str = "pro.2brain.graf") -> bytes:
    """Build a minimal xar installer package matching macos_installer.py."""
    distribution = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<installer-gui-script minSpecVersion="2">'
        '<pkg-ref id="pro.2brain.graf.desktop-app"><bundle-version>'
        f'<bundle CFBundleShortVersionString="{version}" CFBundleVersion="{version}" '
        f'id="{bundle_id}" path="Applications/GRAF.app"/>'
        "</bundle-version></pkg-ref></installer-gui-script>"
    ).encode("utf-8")
    stored = zlib.compress(distribution)
    toc = (
        '<?xml version="1.0" encoding="UTF-8"?><xar><toc>'
        '<file id="1"><name>Payload</name><data><length>1</length><offset>0</offset>'
        '<size>1</size><encoding style="application/octet-stream"/></data></file>'
        f'<file id="2"><name>Distribution</name><data><length>{len(stored)}</length>'
        f'<offset>1</offset><size>{len(distribution)}</size>'
        '<encoding style="application/x-gzip"/></data></file></toc></xar>'
    ).encode("utf-8")
    compressed_toc = zlib.compress(toc)
    header = struct.pack(">4sHHQQI", b"xar!", 28, 1, len(compressed_toc), len(toc), 1)
    return header + compressed_toc + b"P" + stored


def test_dry_run_validates_pkg_distribution_version(tmp_path: Path) -> None:
    pkg = tmp_path / f"GRAF-{VERSION}.pkg"
    pkg.write_bytes(make_pkg_bytes(VERSION))

    result = run_publish(tmp_path, "--pkg", str(pkg))

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"pkg_local_validation=pass version={VERSION}" in result.stdout
    assert "pkg_bytes=" in result.stdout
    assert f"pkg_sha256={hashlib.sha256(pkg.read_bytes()).hexdigest()}" in result.stdout


@pytest.mark.parametrize(
    ("case", "expected_error"),
    [
        ("wrong_version", "pkg_version_mismatch"),
        ("wrong_name", "pkg_name_mismatch"),
        ("corrupt", "pkg_invalid"),
        ("symlink", "pkg_missing"),
    ],
)
def test_dry_run_rejects_invalid_pkg_before_ssh(
    tmp_path: Path, case: str, expected_error: str
) -> None:
    if case == "wrong_version":
        pkg = tmp_path / f"GRAF-{VERSION}.pkg"
        pkg.write_bytes(make_pkg_bytes("2026.09.19.1"))
    elif case == "wrong_name":
        pkg = tmp_path / "graf.pkg"
        pkg.write_bytes(make_pkg_bytes(VERSION))
    elif case == "corrupt":
        pkg = tmp_path / f"GRAF-{VERSION}.pkg"
        pkg.write_bytes(b"not-a-xar-archive")
    else:
        real_pkg = tmp_path / "real.pkg"
        real_pkg.write_bytes(make_pkg_bytes(VERSION))
        pkg = tmp_path / f"GRAF-{VERSION}.pkg"
        pkg.symlink_to(real_pkg)

    result = run_publish(tmp_path, "--pkg", str(pkg))

    assert result.returncode != 0
    assert expected_error in result.stderr


def test_pkg_transaction_order_places_pkg_between_archive_and_appcast() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    archive_swap = source.index('archive_installed=1\n  write_transaction\n  mv -- "$archive_temporary"')
    pkg_swap = source.index('pkg_updated=1\n    write_transaction\n    mv -- "$pkg_temporary"')
    appcast_swap = source.index('appcast_updated=1\nwrite_transaction\nmv -- "$appcast_temporary"')
    assert archive_swap < pkg_swap < appcast_swap
    assert "graf.pkg.pre-v${version}-" in source
    assert "public_download=pass" in source


def _setup_mock_remote_env(
    tmp_path: Path,
    *,
    download_version: str = VERSION,
    tamper_live_pkg: bool = False,
) -> tuple[Path, Path, Path, Path, dict[str, str]]:
    """Create local artifacts, a local dir acting as the remote host, and fake ssh/scp/curl."""
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    archive = artifacts / f"GRAF-{VERSION}.zip"
    archive.write_bytes(b"signed archive")
    appcast = artifacts / "graf-appcast.xml"
    appcast.write_text(
        """<?xml version="1.0"?>
<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel><item>
    <title>2026.09.20.1</title>
    <sparkle:version>2026.09.20.1</sparkle:version>
    <enclosure sparkle:edSignature="fixture-signature" url="https://rec.2brain.pro/static/public/downloads/GRAF-2026.09.20.1.zip" length="14" />
  </item></channel>
</rss>
""",
        encoding="utf-8",
    )
    write_sidecars(archive, appcast)
    pkg = artifacts / f"GRAF-{VERSION}.pkg"
    pkg.write_bytes(make_pkg_bytes(VERSION))

    remote_root = tmp_path / "remote-root"
    public_dir = remote_root / "infra/runtime/public-downloads"
    public_dir.mkdir(parents=True)
    (public_dir / "graf-appcast.xml").write_text("<rss>old-feed</rss>\n", encoding="utf-8")
    (public_dir / "graf.pkg").write_bytes(make_pkg_bytes("2026.09.19.1"))

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'while [[ "${1:-}" == -* ]]; do\n'
        '  case "$1" in -o) shift 2 ;; *) shift ;; esac\n'
        "done\n"
        "shift # host\n"
        'if [[ "${1:-}" == "bash" && "${2:-}" == "-s" ]]; then\n'
        '  exec "$@"\n'
        "fi\n"
        'exec bash -c "$*"\n',
        encoding="utf-8",
    )
    (bin_dir / "ssh").chmod(0o755)

    (bin_dir / "scp").write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'while [[ "${1:-}" == -* ]]; do\n'
        '  case "$1" in -o) shift 2 ;; *) shift ;; esac\n'
        "done\n"
        'src="$1"\n'
        'dst="${2#*:}"\n'
        'cp "$src" "$dst"\n',
        encoding="utf-8",
    )
    (bin_dir / "scp").chmod(0o755)

    (bin_dir / "curl").write_text(
        "#!/usr/bin/env python3\n"
        "import hashlib, os, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "out_file = None\n"
        "write_out = None\n"
        "url = args[-1]\n"
        "i = 0\n"
        "while i < len(args) - 1:\n"
        "    if args[i] == '-o':\n"
        "        out_file = args[i + 1]; i += 2\n"
        "    elif args[i] == '-w':\n"
        "        write_out = args[i + 1]; i += 2\n"
        "    elif args[i] in ('--connect-timeout', '--max-time', '--retry', '--retry-delay'):\n"
        "        i += 2\n"
        "    else:\n"
        "        i += 1\n"
        "pub = pathlib.Path(os.environ['MOCK_PUBLIC_DIR'])\n"
        "if url.endswith('/graf-appcast.xml'):\n"
        "    data = (pub / 'graf-appcast.xml').read_bytes()\n"
        "elif url.endswith('/download'):\n"
        "    pkg_bytes = (pub / 'graf.pkg').read_bytes()\n"
        "    ver_hash = hashlib.sha256(pkg_bytes).hexdigest()[:12]\n"
        "    ver = os.environ['MOCK_DOWNLOAD_VERSION']\n"
        "    data = (f'<span data-installer-version>{ver}</span>'\n"
        "            f'<a href=\"/static/public/downloads/graf.pkg?v={ver_hash}\">dl</a>').encode()\n"
        "elif '/static/public/downloads/graf.pkg' in url:\n"
        "    data = (pub / 'graf.pkg').read_bytes()\n"
        "    if os.environ.get('MOCK_TAMPER_PKG') == '1':\n"
        "        data = data[:-1] + bytes([data[-1] ^ 0xFF])\n"
        "elif '/static/public/downloads/' in url:\n"
        "    name = url.rsplit('/', 1)[-1].split('?', 1)[0]\n"
        "    data = (pub / name).read_bytes()\n"
        "else:\n"
        "    sys.exit(22)\n"
        "if out_file:\n"
        "    pathlib.Path(out_file).write_bytes(data)\n"
        "    if write_out:\n"
        "        sys.stdout.write(f'200 {len(data)}')\n"
        "else:\n"
        "    sys.stdout.buffer.write(data)\n",
        encoding="utf-8",
    )
    (bin_dir / "curl").chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "TWOBRAIN_DEPLOY_HOST": "mock-host",
        "TWOBRAIN_DEPLOY_PATH": str(remote_root),
        "MOCK_PUBLIC_DIR": str(public_dir),
        "MOCK_DOWNLOAD_VERSION": download_version,
        "MOCK_TAMPER_PKG": "1" if tamper_live_pkg else "0",
    }
    return archive, appcast, pkg, public_dir, env


def test_atomic_publish_updates_archive_pkg_and_appcast_and_verifies_download(tmp_path: Path) -> None:
    archive, appcast, pkg, public_dir, env = _setup_mock_remote_env(tmp_path)
    old_pkg = (public_dir / "graf.pkg").read_bytes()
    old_appcast = (public_dir / "graf-appcast.xml").read_bytes()

    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--version",
            VERSION,
            "--archive",
            str(archive),
            "--appcast",
            str(appcast),
            "--pkg",
            str(pkg),
            "--source-sha",
            "a" * 40,
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "appcast_archive=installed" in result.stdout
    assert "pkg_installer=installed" in result.stdout
    assert "appcast_feed=installed" in result.stdout
    assert f"public_feed=pass version={VERSION}" in result.stdout
    assert f"public_download=pass version={VERSION} pkg_http=200" in result.stdout
    assert f"appcast_publish=pass version={VERSION}" in result.stdout
    assert (public_dir / f"GRAF-{VERSION}.zip").read_bytes() == archive.read_bytes()
    assert (public_dir / "graf.pkg").read_bytes() == pkg.read_bytes()
    assert (public_dir / "graf-appcast.xml").read_bytes() == appcast.read_bytes()
    assert stat.S_IMODE((public_dir / "graf.pkg").stat().st_mode) == 0o644
    pkg_backups = list(public_dir.glob(f"graf.pkg.pre-v{VERSION}-*"))
    appcast_backups = list(public_dir.glob(f"graf-appcast.xml.pre-v{VERSION}-*"))
    assert len(pkg_backups) == 1 and pkg_backups[0].read_bytes() == old_pkg
    assert len(appcast_backups) == 1 and appcast_backups[0].read_bytes() == old_appcast
    assert not list(public_dir.glob(".graf-appcast-transaction-*"))
    assert not (public_dir / ".graf-appcast-publish.lock").exists()


@pytest.mark.parametrize(
    ("download_version", "tamper_live_pkg", "expected_reason"),
    [
        ("2026.09.19.1", False, "public_download_version_mismatch"),
        (VERSION, True, "public_pkg_sha256_mismatch"),
    ],
)
def test_failed_download_verification_rolls_back_all_three_files(
    tmp_path: Path, download_version: str, tamper_live_pkg: bool, expected_reason: str
) -> None:
    archive, appcast, pkg, public_dir, env = _setup_mock_remote_env(
        tmp_path, download_version=download_version, tamper_live_pkg=tamper_live_pkg
    )
    old_pkg = (public_dir / "graf.pkg").read_bytes()
    old_appcast = (public_dir / "graf-appcast.xml").read_bytes()

    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--version",
            VERSION,
            "--archive",
            str(archive),
            "--appcast",
            str(appcast),
            "--pkg",
            str(pkg),
            "--source-sha",
            "a" * 40,
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert expected_reason in result.stderr
    assert f"appcast_publish=rolled_back reason=public_feed_verification_failed version={VERSION}" in result.stderr
    assert (public_dir / "graf-appcast.xml").read_bytes() == old_appcast
    assert (public_dir / "graf.pkg").read_bytes() == old_pkg
    assert not (public_dir / f"GRAF-{VERSION}.zip").exists()
    assert not list(public_dir.glob(f"graf.pkg.pre-v{VERSION}-*"))
    assert not list(public_dir.glob(".graf-appcast-transaction-*"))
    assert not (public_dir / ".graf-appcast-publish.lock").exists()


def test_stale_transaction_recovery_restores_previous_pkg_before_publishing(tmp_path: Path) -> None:
    archive, appcast, pkg, public_dir, env = _setup_mock_remote_env(tmp_path)
    original_pkg = (public_dir / "graf.pkg").read_bytes()
    stale_backup = public_dir / "graf.pkg.pre-v2026.09.19.9-stale1"
    stale_backup.write_bytes(original_pkg)
    (public_dir / "graf.pkg").write_bytes(b"corrupted-partial-pkg")
    (public_dir / "GRAF-2026.09.19.9.zip").write_bytes(b"stale-zip")
    (public_dir / ".graf-appcast-transaction-stale-1").write_text(
        "version=2026.09.19.9\n"
        "archive_name=GRAF-2026.09.19.9.zip\n"
        "archive_installed=1\n"
        "pkg_updated=1\n"
        f"pkg_backup={stale_backup}\n"
        "appcast_updated=0\n"
        "appcast_backup=none\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--version",
            VERSION,
            "--archive",
            str(archive),
            "--appcast",
            str(appcast),
            "--pkg",
            str(pkg),
            "--source-sha",
            "a" * 40,
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "appcast_recovery=pass transaction=.graf-appcast-transaction-stale-1" in result.stdout
    assert not (public_dir / "GRAF-2026.09.19.9.zip").exists()
    assert (public_dir / "graf.pkg").read_bytes() == pkg.read_bytes()
    new_backups = list(public_dir.glob(f"graf.pkg.pre-v{VERSION}-*"))
    assert len(new_backups) == 1 and new_backups[0].read_bytes() == original_pkg


def _write_delta_fixture(
    artifacts: Path,
    *,
    prev_version: str = "2026.09.19.1",
) -> tuple[Path, Path, Path, Path]:
    artifacts.mkdir(parents=True, exist_ok=True)
    archive = artifacts / f"GRAF-{VERSION}.zip"
    archive.write_bytes(b"signed archive")
    delta_name = f"GRAF{VERSION}-{prev_version}.delta"
    delta = artifacts / delta_name
    delta.write_bytes(b"signed-delta-payload")
    appcast = artifacts / "graf-appcast.xml"
    appcast.write_text(
        f"""<?xml version="1.0"?>
<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel><item>
    <title>{VERSION}</title>
    <sparkle:version>{VERSION}</sparkle:version>
    <enclosure sparkle:edSignature="fixture-signature" url="https://rec.2brain.pro/static/public/downloads/GRAF-{VERSION}.zip" length="14" />
    <sparkle:deltas>
      <enclosure url="https://rec.2brain.pro/static/public/downloads/{delta_name}" sparkle:deltaFrom="{prev_version}" length="{len(delta.read_bytes())}" sparkle:edSignature="delta-sig" />
    </sparkle:deltas>
  </item></channel>
</rss>
""",
        encoding="utf-8",
    )
    (artifacts / f"GRAF-{VERSION}.sha256").write_text(
        "{}  {}\n{}  {}\n{}  {}\n".format(
            hashlib.sha256(archive.read_bytes()).hexdigest(),
            archive.name,
            hashlib.sha256(appcast.read_bytes()).hexdigest(),
            appcast.name,
            hashlib.sha256(delta.read_bytes()).hexdigest(),
            delta.name,
        ),
        encoding="utf-8",
    )
    (artifacts / f"GRAF-{VERSION}-signing-attestation.json").write_text(
        json.dumps({"releaseRef": f"v{VERSION}", "commit": "a" * 40}),
        encoding="utf-8",
    )
    return archive, delta, appcast, artifacts / f"GRAF-{VERSION}.sha256"


def test_dry_run_validates_delta_and_rejects_mismatch(tmp_path: Path) -> None:
    archive, delta, appcast, _ = _write_delta_fixture(tmp_path / "ok")
    ok = subprocess.run(
        [
            "bash", str(SCRIPT),
            "--version", VERSION,
            "--archive", str(archive),
            "--appcast", str(appcast),
            "--delta", str(delta),
            "--source-sha", "a" * 40,
            "--dry-run",
        ],
        cwd=ROOT, text=True, capture_output=True, check=False,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "deltas=1" in ok.stdout

    missing_delta = subprocess.run(
        [
            "bash", str(SCRIPT),
            "--version", VERSION,
            "--archive", str(archive),
            "--appcast", str(appcast),
            "--source-sha", "a" * 40,
            "--dry-run",
        ],
        cwd=ROOT, text=True, capture_output=True, check=False,
    )
    assert missing_delta.returncode != 0
    assert "appcast delta files mismatch" in missing_delta.stderr

    # Semicolon URL params must be rejected (canonical URL check).
    bad_dir = tmp_path / "semicolon"
    bad_archive, bad_delta, bad_appcast, bad_sha = _write_delta_fixture(bad_dir)
    bad_appcast.write_text(
        bad_appcast.read_text(encoding="utf-8").replace(
            f"{bad_delta.name}\"", f"{bad_delta.name};v=1\""
        ),
        encoding="utf-8",
    )
    bad_sha.write_text(
        "{}  {}\n{}  {}\n{}  {}\n".format(
            hashlib.sha256(bad_archive.read_bytes()).hexdigest(),
            bad_archive.name,
            hashlib.sha256(bad_appcast.read_bytes()).hexdigest(),
            bad_appcast.name,
            hashlib.sha256(bad_delta.read_bytes()).hexdigest(),
            bad_delta.name,
        ),
        encoding="utf-8",
    )
    semicolon = subprocess.run(
        [
            "bash", str(SCRIPT),
            "--version", VERSION,
            "--archive", str(bad_archive),
            "--appcast", str(bad_appcast),
            "--delta", str(bad_delta),
            "--source-sha", "a" * 40,
            "--dry-run",
        ],
        cwd=ROOT, text=True, capture_output=True, check=False,
    )
    assert semicolon.returncode != 0
    assert "canonical" in semicolon.stderr


def test_atomic_publish_and_rollback_handle_deltas(tmp_path: Path) -> None:
    (tmp_path / "ok").mkdir()
    archive, appcast, pkg, public_dir, env = _setup_mock_remote_env(tmp_path / "ok")
    archive, delta, appcast, _ = _write_delta_fixture(archive.parent)

    ok = subprocess.run(
        [
            "bash", str(SCRIPT),
            "--version", VERSION,
            "--archive", str(archive),
            "--appcast", str(appcast),
            "--delta", str(delta),
            "--pkg", str(pkg),
            "--source-sha", "a" * 40,
        ],
        cwd=ROOT, env=env, text=True, capture_output=True, check=False,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert f"appcast_delta=installed name={delta.name}" in ok.stdout
    assert f"public_deltas=pass version={VERSION} count=1" in ok.stdout
    assert (public_dir / delta.name).read_bytes() == delta.read_bytes()
    assert stat.S_IMODE((public_dir / delta.name).stat().st_mode) == 0o644

    # Rollback on failed verification must also remove newly installed delta files.
    (tmp_path / "rollback").mkdir()
    archive2, appcast2, pkg2, public_dir2, env2 = _setup_mock_remote_env(
        tmp_path / "rollback", download_version="2026.09.19.1"
    )
    archive2, delta2, appcast2, _ = _write_delta_fixture(archive2.parent)
    old_appcast2 = (public_dir2 / "graf-appcast.xml").read_bytes()
    old_pkg2 = (public_dir2 / "graf.pkg").read_bytes()
    fail_res = subprocess.run(
        [
            "bash", str(SCRIPT),
            "--version", VERSION,
            "--archive", str(archive2),
            "--appcast", str(appcast2),
            "--delta", str(delta2),
            "--pkg", str(pkg2),
            "--source-sha", "a" * 40,
        ],
        cwd=ROOT, env=env2, text=True, capture_output=True, check=False,
    )
    assert fail_res.returncode != 0
    assert "appcast_publish=rolled_back" in fail_res.stderr
    assert not (public_dir2 / delta2.name).exists()
    assert not (public_dir2 / f"GRAF-{VERSION}.zip").exists()
    assert (public_dir2 / "graf.pkg").read_bytes() == old_pkg2
    assert (public_dir2 / "graf-appcast.xml").read_bytes() == old_appcast2


def test_stale_transaction_recovery_removes_installed_deltas(tmp_path: Path) -> None:
    archive, appcast, pkg, public_dir, env = _setup_mock_remote_env(tmp_path)
    stale_delta = public_dir / "GRAF2026.09.19.9-2026.09.19.8.delta"
    stale_delta.write_bytes(b"stale-delta")
    (public_dir / "GRAF-2026.09.19.9.zip").write_bytes(b"stale-zip")
    (public_dir / ".graf-appcast-transaction-stale-delta").write_text(
        "version=2026.09.19.9\n"
        "archive_name=GRAF-2026.09.19.9.zip\n"
        "archive_installed=1\n"
        f"deltas_installed={stale_delta.name}\n"
        "pkg_updated=0\n"
        "pkg_backup=none\n"
        "appcast_updated=0\n"
        "appcast_backup=none\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            "bash", str(SCRIPT),
            "--version", VERSION,
            "--archive", str(archive),
            "--appcast", str(appcast),
            "--pkg", str(pkg),
            "--source-sha", "a" * 40,
        ],
        cwd=ROOT, env=env, text=True, capture_output=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not stale_delta.exists()
    assert not (public_dir / "GRAF-2026.09.19.9.zip").exists()
