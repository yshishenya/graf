"""F302/T007: the app update is signed into the draft during preparation.

The actual release driver runs from the go decision to publication with fake
GitHub, deployment and app-update helpers.  Nothing reaches a network, a host
or a signing key.  The tests prove the order the release depends on: nothing
public before the deploy passes, the release before the appcast, no signed
draft left behind a failed deploy, and no second signature on a repeated
preparation.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VERSION = "2099.12.11.1"
TAG = f"v{VERSION}"
RUNTIME = "sha256:" + "1" * 64
MEDIA = "sha256:" + "2" * 64

STUB_CANDIDATE = r"""#!/usr/bin/env bash
set -euo pipefail
python3 -c 'import json,os,sys; open(os.environ["FIXTURE"]+"/calls","a").write(json.dumps(["release-candidate", *sys.argv[1:]])+"\n")' "$@"
case "$1" in
  train-attest) cp "$2" "${2%.json}-go.json"; echo "train_attest=go" ;;
  decide)
    mkdir -p .dev/release/decisions
    python3 - "$FIXTURE_SHA" "$FIXTURE_TAG" <<'PY'
import json, sys
open(".dev/release/decisions/rc-fixture.decision.json", "w").write(json.dumps(
    {"candidate_id": "rc-fixture", "source_sha": sys.argv[1], "tag": sys.argv[2],
     "status": "go", "decision": "go"}))
PY
    echo "decision=go" ;;
  attest) echo "attest=done" ;;
esac
"""

STUB_REMOTE = r"""#!/usr/bin/env bash
set -euo pipefail
python3 -c 'import json,os,sys; open(os.environ["FIXTURE"]+"/calls","a").write(json.dumps(["cd-remote", *sys.argv[1:]])+"\n")' "$@"
case " $* " in
  *" --prepare-images "*)
    printf 'release_image=runtime %s\nrelease_image=media-runtime %s\nprepare_images_result=pass\n' "$FIXTURE_RUNTIME" "$FIXTURE_MEDIA" ;;
  *" --dry-run "*) echo "deploy_result=dry_run" ;;
  *" --execute "*)
    if [[ "${SCENARIO:-}" == deploy_fail ]]; then echo "deploy_result=failed"; exit 1; fi
    echo "deploy_result=pass" ;;
esac
"""

STUB_APPCAST = r"""#!/usr/bin/env bash
python3 -c 'import json,os,sys; open(os.environ["FIXTURE"]+"/calls","a").write(json.dumps(["publish-appcast", *sys.argv[1:]])+"\n")' "$@"
if [[ "${SCENARIO:-}" == appcast_fail ]]; then echo "appcast_result=failed"; exit 1; fi
"""

# The fake signer writes the four signed files and uploads them to the draft,
# exactly like the real helper does with its upload step.
STUB_APP_UPDATE = r"""#!/usr/bin/env bash
set -euo pipefail
python3 -c 'import json,os,sys; open(os.environ["FIXTURE"]+"/calls","a").write(json.dumps(["release-app-update", *sys.argv[1:]])+"\n")' "$@"
case " $* " in
  *" --phase publish "*)
    out=apps/macos/.build/updates
    mkdir -p "$out"
    printf 'signed archive %s\n' "$FIXTURE_SHA" > "$out/GRAF-$FIXTURE_VERSION.zip"
    printf '<rss>%s</rss>\n' "$FIXTURE_VERSION" > "$out/graf-appcast.xml"
    printf 'checksum\n' > "$out/GRAF-$FIXTURE_VERSION.sha256"
    printf '{"commit": "%s", "state": "ready"}\n' "$FIXTURE_SHA" > "$out/GRAF-$FIXTURE_VERSION-signing-attestation.json"
    gh release upload "v$FIXTURE_VERSION" "$out/GRAF-$FIXTURE_VERSION.zip" "$out/graf-appcast.xml" \
      "$out/GRAF-$FIXTURE_VERSION.sha256" "$out/GRAF-$FIXTURE_VERSION-signing-attestation.json"
    printf 'draft_assets_uploaded=yes\nproduction_feed=awaiting_outer_release_driver\n' ;;
esac
"""


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def sandbox(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for name in ("release.sh", "release_timing.py", "release_candidate_state.py"):
        shutil.copy2(ROOT / "scripts" / name, repo / "scripts" / name)
    executable(repo / "infra/scripts/release-candidate.sh", STUB_CANDIDATE)
    executable(repo / "infra/scripts/cd-remote.sh", STUB_REMOTE)
    executable(repo / "infra/scripts/publish-appcast-remote.sh", STUB_APPCAST)
    executable(repo / "apps/macos/Installer/Scripts/release-app-update.sh", STUB_APP_UPDATE)
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    executable(bin_dir / "gh", f"#!{sys.executable}\n" + (ROOT / "tests/governance/fixtures/feature_302/fake_gh.py").read_text())
    env = {
        "PATH": f'{bin_dir}:{os.environ["PATH"]}',
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0",
        "FIXTURE": str(tmp_path),
        "FIXTURE_TAG": TAG,
        "FIXTURE_VERSION": VERSION,
        "FIXTURE_RUNTIME": RUNTIME,
        "FIXTURE_MEDIA": MEDIA,
        "GRAF_RELEASE_OPERATOR": "fixture",
        "PYTHONNOUSERSITE": "1",
        "LC_ALL": "C",
    }

    def git(*args, cwd=repo):
        return subprocess.check_output(["git", *args], cwd=cwd, env=env, text=True).strip()

    git("init", "-q", "--bare", str(tmp_path / "origin.git"), cwd=tmp_path)
    git("init", "-q", "-b", "master")
    git("config", "user.name", "fixture")
    git("config", "user.email", "fixture@invalid")
    (repo / "CHANGELOG.md").write_text(
        f"<!-- Release features: F302 -->\n\n## [{VERSION}] - 2099-12-11\n\n- Проверка.\n"
    )
    (repo / ".gitignore").write_text(".dev/\napps/macos/.build/\n")
    git("add", "-A")
    git("commit", "-qm", "fixture")
    git("tag", "v2099.01.01.1")
    git("remote", "add", "origin", str(tmp_path / "origin.git"))
    git("push", "-q", "origin", "master")
    sha = git("rev-parse", "HEAD")
    env["FIXTURE_SHA"] = sha

    candidates = repo / ".dev/release/candidates"
    candidates.mkdir(parents=True)
    (candidates / "rc-fixture.json").write_text(
        json.dumps({"candidate_id": "rc-fixture", "source_sha": sha, "status": "frozen"})
    )
    trains = repo / ".dev/release/trains"
    trains.mkdir(parents=True)
    (trains / "train-fixture.json").write_text(json.dumps({"train": "fixture"}))
    evidence = repo / ".dev/ci-evidence"
    evidence.mkdir(parents=True)
    (evidence / "authoritative-rc-fixture.json").write_text(json.dumps({"authoritative_full": True}))
    final = repo / f"apps/macos/.build/notary/{VERSION}-{sha}-app/final"
    final.mkdir(parents=True)
    (final / f"GRAF-{VERSION}-candidate.zip").write_text("candidate app\n")
    (final / f"GRAF-{VERSION}.pkg").write_text("installer\n")
    handoff = repo / "apps/macos/.build/release-state"
    handoff.mkdir(parents=True)
    (handoff / f"{VERSION}.handoff").write_text(f"source={sha}\n")
    return repo, env


def run(sandbox, *args, scenario="ok"):
    repo, env = sandbox
    return subprocess.run(
        ["bash", "scripts/release.sh", *args],
        cwd=repo, env=dict(env, SCENARIO=scenario), text=True, capture_output=True, timeout=120,
    )


def prepare(sandbox):
    return run(sandbox, "prepare", VERSION, "--from", "decide")


def deploy(sandbox, scenario="ok"):
    return run(sandbox, VERSION, "--from", "deploy", "--deploy", scenario=scenario)


def calls(sandbox):
    path = Path(sandbox[1]["FIXTURE"]) / "calls"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def reset_calls(sandbox):
    (Path(sandbox[1]["FIXTURE"]) / "calls").unlink(missing_ok=True)


def gh_release(sandbox):
    return json.loads((Path(sandbox[1]["FIXTURE"]) / "gh_state.json").read_text())["release"]


def index(log, predicate):
    return next(i for i, call in enumerate(log) if predicate(call))


def is_signing(call):
    return call[0] == "release-app-update" and "--phase" in call and "publish" in call


def is_undraft(call):
    return call[:2] == ["gh", "release"] and call[2] == "edit" and "--draft=false" in call


def is_execute(call):
    return call[0] == "cd-remote" and "--execute" in call


def snapshot(sandbox):
    return json.loads((sandbox[0] / f".dev/release/ready-{VERSION}.json").read_text())


def test_prepare_signs_into_the_draft_and_publishes_nothing(sandbox):
    result = prepare(sandbox)
    assert result.returncode == 0, (result.stdout, result.stderr)
    log = calls(sandbox)
    assert sum(is_signing(c) for c in log) == 1
    assert not any(is_undraft(c) or c[0] == "publish-appcast" or is_execute(c) for c in log)
    release = gh_release(sandbox)
    assert release["draft"] is True
    signed = {f"GRAF-{VERSION}.zip", "graf-appcast.xml", f"GRAF-{VERSION}.sha256",
              f"GRAF-{VERSION}-signing-attestation.json"}
    assert signed <= set(release["assets"])
    assert snapshot(sandbox)["draft_assets"] == release["assets"]
    assert snapshot(sandbox)["images"] == {"runtime": RUNTIME, "media-runtime": MEDIA}
    # Six files: the candidate archive and notes the signer reads, plus the
    # four signed files it uploads.
    assert len(release["assets"]) == 6
    assert f"release_app_attach=draft tag={TAG} files=6" in result.stdout


def test_deploy_publishes_after_pass_and_replaces_the_appcast_last(sandbox):
    assert prepare(sandbox).returncode == 0
    reset_calls(sandbox)
    result = deploy(sandbox)
    assert result.returncode == 0, (result.stdout, result.stderr)
    log = calls(sandbox)
    # The draft was signed during preparation: the deploy run never signs again.
    assert not any(is_signing(c) for c in log)
    execute, undraft = index(log, is_execute), index(log, is_undraft)
    appcast = index(log, lambda c: c[0] == "publish-appcast")
    assert execute < undraft < appcast
    assert "deploy_result=pass" in result.stdout
    assert result.stdout.index("deploy_result=pass") < result.stdout.index(f"release_published={TAG}")
    assert gh_release(sandbox)["draft"] is False
    assert "release_result=pass" in result.stdout


def test_failed_deploy_deletes_the_signed_draft_and_publishes_nothing(sandbox):
    assert prepare(sandbox).returncode == 0
    reset_calls(sandbox)
    result = deploy(sandbox, scenario="deploy_fail")
    assert result.returncode != 0
    log = calls(sandbox)
    assert not any(is_undraft(c) or c[0] == "publish-appcast" for c in log)
    assert index(log, is_execute) < index(log, lambda c: c[:3] == ["gh", "release", "delete"])
    assert ["gh", "release", "delete", TAG, "--yes"] in log
    assert gh_release(sandbox) is None
    assert f"release_cleanup=deleting_draft tag={TAG} reason=deploy_failed" in result.stderr


def test_a_draft_changed_after_preparation_stops_the_deploy_before_production(sandbox):
    assert prepare(sandbox).returncode == 0
    state = Path(sandbox[1]["FIXTURE"]) / "gh_state.json"
    data = json.loads(state.read_text())
    data["release"]["assets"]["graf-appcast.xml"] = "sha256:" + "f" * 64
    state.write_text(json.dumps(data))
    reset_calls(sandbox)
    result = deploy(sandbox)
    assert result.returncode != 0
    assert "draft release files changed after preparation: graf-appcast.xml" in result.stderr
    log = calls(sandbox)
    assert not any(c[0] == "cd-remote" for c in log)
    assert not any(is_undraft(c) or c[0] == "publish-appcast" for c in log)
    # A refusal before production actions keeps the draft.
    assert gh_release(sandbox) is not None


def test_a_local_signed_file_changed_after_preparation_stops_the_deploy(sandbox):
    assert prepare(sandbox).returncode == 0
    (sandbox[0] / f"apps/macos/.build/updates/GRAF-{VERSION}.zip").write_text("other bytes\n")
    reset_calls(sandbox)
    result = deploy(sandbox)
    assert result.returncode != 0
    assert f"local signed file GRAF-{VERSION}.zip differs from the draft release" in result.stderr
    assert not any(c[0] == "cd-remote" for c in calls(sandbox))


def test_repeated_preparation_reuses_the_signed_draft(sandbox):
    assert prepare(sandbox).returncode == 0
    assets = gh_release(sandbox)["assets"]
    reset_calls(sandbox)
    again = prepare(sandbox)
    assert again.returncode == 0, (again.stdout, again.stderr)
    log = calls(sandbox)
    assert not any(is_signing(c) for c in log)
    assert not any(c[:3] == ["gh", "release", "upload"] for c in log)
    assert gh_release(sandbox)["assets"] == assets
    assert f"release_app_attach=reused tag={TAG}" in again.stdout


def test_a_draft_signed_for_another_source_is_not_reused(sandbox):
    assert prepare(sandbox).returncode == 0
    attestation = sandbox[0] / f"apps/macos/.build/updates/GRAF-{VERSION}-signing-attestation.json"
    attestation.write_text(json.dumps({"commit": "0" * 40}))
    reset_calls(sandbox)
    again = prepare(sandbox)
    # Not reused: the signer runs again for the exact source and the snapshot
    # binds what is on the draft afterwards.
    assert sum(is_signing(c) for c in calls(sandbox)) == 1
    assert again.returncode == 0, (again.stdout, again.stderr)
    assert "release_app_attach=reused" not in again.stdout
    assert snapshot(sandbox)["draft_assets"] == gh_release(sandbox)["assets"]


def test_signing_that_conflicts_with_the_draft_stops_the_preparation(sandbox):
    assert prepare(sandbox).returncode == 0
    state = Path(sandbox[1]["FIXTURE"]) / "gh_state.json"
    data = json.loads(state.read_text())
    data["release"]["assets"]["graf-appcast.xml"] = "sha256:" + "f" * 64
    state.write_text(json.dumps(data))
    reset_calls(sandbox)
    again = prepare(sandbox)
    # The draft holds other bytes under a signed name: never overwritten, never
    # recorded as ready.
    assert again.returncode != 0
    assert "release_app_attach=reused" not in again.stdout
    assert json.loads(state.read_text())["release"]["assets"]["graf-appcast.xml"] == "sha256:" + "f" * 64
    assert not any(is_undraft(c) or c[0] == "publish-appcast" for c in calls(sandbox))


def test_legacy_one_run_still_signs_next_to_the_deploy():
    driver = (ROOT / "scripts/release.sh").read_text(encoding="utf-8")
    assert '[[ "$app_attached_ready" == true ]] || start_app_sign' in driver
    publish = driver[driver.index("# ------------------------------------------------------------- step: publish"):]
    assert publish.index('gh release edit "$tag" --draft=false') < publish.index("publish-appcast-remote.sh")


def test_publish_refuses_a_prepared_draft_without_a_passed_deploy(sandbox):
    # "--from publish" right after preparation must not make the signed draft
    # public: no deploy of this source has passed.
    assert prepare(sandbox).returncode == 0
    reset_calls(sandbox)
    result = run(sandbox, VERSION, "--from", "publish")
    assert result.returncode != 0
    assert "выкладка этого SHA не прошла" in result.stderr
    assert not any(is_undraft(c) or c[0] == "publish-appcast" for c in calls(sandbox))
    assert gh_release(sandbox)["draft"] is True


def test_a_failed_deploy_removes_the_pass_record_of_an_earlier_attempt(sandbox):
    assert prepare(sandbox).returncode == 0
    record = sandbox[0] / f".dev/release/deploy-pass-{VERSION}.json"
    record.write_text(json.dumps({"version": VERSION, "source_sha": sandbox[1]["FIXTURE_SHA"],
                                  "deploy_result": "pass"}))
    assert deploy(sandbox, scenario="deploy_fail").returncode != 0
    assert not record.exists()


def test_a_passed_deploy_records_its_source(sandbox):
    assert prepare(sandbox).returncode == 0
    assert deploy(sandbox).returncode == 0
    record = json.loads((sandbox[0] / f".dev/release/deploy-pass-{VERSION}.json").read_text())
    assert record["source_sha"] == sandbox[1]["FIXTURE_SHA"] and record["deploy_result"] == "pass"


def test_a_draft_file_without_a_reported_digest_is_downloaded_and_hashed(sandbox):
    repo, env = sandbox
    assert prepare(sandbox).returncode == 0
    reset_calls(sandbox)
    result = subprocess.run(
        ["bash", "scripts/release.sh", VERSION, "--from", "deploy", "--deploy"],
        cwd=repo, env=dict(env, SCENARIO="ok", FIXTURE_NO_DIGEST="graf-appcast.xml"),
        text=True, capture_output=True, timeout=120,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    downloads = [c for c in calls(sandbox) if c[:2] == ["gh", "api"] and "application/octet-stream" in " ".join(c)]
    assert downloads and all(c[-1].endswith("/graf-appcast.xml") for c in downloads)


def test_publication_retry_after_the_release_went_public_checks_the_published_files(sandbox):
    # The appcast step fails after the release became public: no draft is left.
    # A retried publication must still check the published files against the
    # snapshot and then finish the appcast, without signing or un-drafting again.
    assert prepare(sandbox).returncode == 0
    failed = deploy(sandbox, scenario="appcast_fail")
    assert failed.returncode != 0
    assert gh_release(sandbox)["draft"] is False
    reset_calls(sandbox)
    retry = run(sandbox, VERSION, "--from", "publish")
    assert retry.returncode == 0, (retry.stdout, retry.stderr)
    assert f"release_publish_retry=already_public tag={TAG} check=published_assets" in retry.stdout
    log = calls(sandbox)
    assert not any(is_signing(c) or is_undraft(c) for c in log)
    assert any(c[0] == "publish-appcast" for c in log)
    assert any(c[:2] == ["gh", "api"] and ".draft==false" in " ".join(c) for c in log)


def test_publication_retry_refuses_published_files_that_changed(sandbox):
    assert prepare(sandbox).returncode == 0
    assert deploy(sandbox, scenario="appcast_fail").returncode != 0
    state = Path(sandbox[1]["FIXTURE"]) / "gh_state.json"
    data = json.loads(state.read_text())
    data["release"]["assets"]["graf-appcast.xml"] = "sha256:" + "e" * 64
    state.write_text(json.dumps(data))
    reset_calls(sandbox)
    retry = run(sandbox, VERSION, "--from", "publish")
    assert retry.returncode != 0
    assert "draft release files changed after preparation: graf-appcast.xml" in retry.stderr
    assert not any(c[0] == "publish-appcast" for c in calls(sandbox))
