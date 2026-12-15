from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "post_deploy_playback_checks.py"
spec = importlib.util.spec_from_file_location("post_deploy_playback_checks", SCRIPT)
checks = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(checks)

GOOD_OBS = {
    "job_state": "ready",
    "trigger_kind": "reconcile",
    "canonical_count": 1,
    "attempt_residue": 0,
}
GOOD_RANGE = {
    "full_status": 200,
    "full_headers_ok": True,
    "partial_status": 206,
    "partial_headers_ok": True,
    "past_end_status": 416,
    "anonymous_status": 401,
}
GOOD_SNAPSHOT = {
    "visible": True,
    "run_count": 3,
    "completed_has_timestamp": True,
    "active_legacy_respects_gate": True,
    "counters_reconcile": True,
}
GOOD_CLEANUP = {"cleanup_result": "pass", "residue_records": []}
GOOD_AUTH = {"auth_cleanup_result": "pass"}


def test_retry_passes_only_after_the_retry_path() -> None:
    assert checks.evaluate_retry(True, GOOD_OBS) == ("pass", None)
    assert checks.evaluate_retry(False, GOOD_OBS) == ("fail", "retry_state_not_reached")
    assert checks.evaluate_retry(True, GOOD_OBS | {"job_state": "retry_wait"}) == (
        "fail",
        "job_not_ready",
    )
    # ready without the reconcile trigger means the retry path was never taken
    assert checks.evaluate_retry(True, GOOD_OBS | {"trigger_kind": "finalize"}) == (
        "fail",
        "retry_state_not_reached",
    )
    assert checks.evaluate_retry(True, GOOD_OBS | {"canonical_count": 2}) == (
        "fail",
        "canonical_artifact_count",
    )
    assert checks.evaluate_retry(True, {"error": "timeout"}) == ("fail", "timeout")
    assert checks.evaluate_retry(True, None) == ("fail", "check_error")


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, ("pass", None)),
        ({"full_status": 302}, ("fail", "redirect_refused")),
        ({"anonymous_status": 307}, ("fail", "redirect_refused")),
        ({"anonymous_status": 200}, ("fail", "unauthenticated_allowed")),
        ({"anonymous_status": 500}, ("fail", "unexpected_status")),
        (
            {"anonymous_status": 404},
            ("fail", "unexpected_status"),
        ),  # not a refusal for a missing login
        ({"anonymous_status": 422}, ("fail", "unexpected_status")),
        ({"anonymous_status": 403}, ("pass", None)),
        ({"partial_status": 200}, ("fail", "unexpected_status")),
        ({"past_end_status": 200}, ("fail", "unexpected_status")),
        ({"partial_headers_ok": False}, ("fail", "unexpected_headers")),
        ({"full_headers_ok": False}, ("fail", "unexpected_headers")),
    ],
)
def test_range_verdicts(change: dict[str, object], expected: tuple[str, str | None]) -> None:
    assert checks.evaluate_range(GOOD_RANGE | change) == expected


def test_snapshot_needs_visibility_before_any_verdict() -> None:
    assert checks.evaluate_snapshot(GOOD_SNAPSHOT) == ("pass", None)
    assert checks.evaluate_snapshot(GOOD_SNAPSHOT | {"visible": False, "run_count": 0}) == (
        "fail",
        "check_error",
    )
    assert checks.evaluate_snapshot(GOOD_SNAPSHOT | {"run_count": 0}) == (
        "not_applicable",
        "no_backfill_run_recorded",
    )
    for key in ("completed_has_timestamp", "active_legacy_respects_gate", "counters_reconcile"):
        assert checks.evaluate_snapshot(GOOD_SNAPSHOT | {key: False}) == (
            "fail",
            "inventory_gate_violation",
        )
    # a violation is never hidden by "no run recorded"
    assert (
        checks.evaluate_snapshot(GOOD_SNAPSHOT | {"run_count": 0, "counters_reconcile": False})[0]
        == "fail"
    )


def test_cleanup_needs_clean_attempts_one_file_and_zero_residue() -> None:
    assert checks.evaluate_cleanup(GOOD_OBS, GOOD_CLEANUP, GOOD_AUTH) == ("pass", None)
    assert checks.evaluate_cleanup(GOOD_OBS | {"attempt_residue": 1}, GOOD_CLEANUP, GOOD_AUTH) == (
        "fail",
        "attempt_residue",
    )
    assert checks.evaluate_cleanup(GOOD_OBS | {"canonical_count": 0}, GOOD_CLEANUP, GOOD_AUTH) == (
        "fail",
        "canonical_artifact_count",
    )
    assert checks.evaluate_cleanup(
        GOOD_OBS, GOOD_CLEANUP | {"residue_records": ["x"]}, GOOD_AUTH
    ) == (
        "fail",
        "cleanup_residue",
    )
    assert checks.evaluate_cleanup(GOOD_OBS, {"cleanup_result": "blocked"}, GOOD_AUTH) == (
        "fail",
        "cleanup_residue",
    )
    assert checks.evaluate_cleanup(GOOD_OBS, GOOD_CLEANUP, None) == ("fail", "cleanup_residue")
    assert checks.evaluate_cleanup({"error": "timeout"}, GOOD_CLEANUP, GOOD_AUTH) == (
        "fail",
        "timeout",
    )


def _all(**change: object) -> dict[str, tuple[str, str | None]]:
    arguments: dict[str, object] = dict(
        prepared=True,
        held=True,
        observe=GOOD_OBS,
        range_facts=GOOD_RANGE,
        snapshot=GOOD_SNAPSHOT,
        cleanup=GOOD_CLEANUP,
        auth_cleanup=GOOD_AUTH,
    )
    return checks.evaluate_all(**(arguments | change))


def test_render_is_a_closed_set_of_lines_without_private_data() -> None:
    lines = checks.render(_all())
    assert lines == [f"{name}_result=pass" for name in checks.CHECKS]
    failed = checks.render(_all(prepared=False))
    assert failed == [
        line
        for name in checks.CHECKS
        for line in (f"{name}_result=fail", f"{name}_reason=prepare_failed")
    ]
    allowed = re.compile(
        r"^("
        + "|".join(checks.CHECKS)
        + r")_(result=(pass|fail|not_applicable)|reason=("
        + "|".join(checks.REASONS)
        + r"))$"
    )
    assert all(allowed.fullmatch(line) for line in lines + failed)


def test_render_never_prints_free_text_reasons() -> None:
    verdicts = _all()
    verdicts["range_playback"] = ("fail", "https://secret.example/x?token=abc")
    verdicts["automatic_retry"] = ("fail", None)
    text = "\n".join(checks.render(verdicts))
    assert "secret" not in text and "token" not in text
    assert "range_playback_reason=check_error" in text
    assert "automatic_retry_reason=check_error" in text


def test_report_cli_exit_code_and_missing_facts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {}
    for name, value in {
        "held": {"held": True},
        "observe": GOOD_OBS,
        "range": GOOD_RANGE,
        "snapshot": GOOD_SNAPSHOT,
        "cleanup": GOOD_CLEANUP,
        "auth-cleanup": GOOD_AUTH,
    }.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        files[name] = str(path)
    arguments = [part for name, path in files.items() for part in (f"--{name}", path)]
    assert checks.main(["report", *arguments]) == 0
    capsys.readouterr()

    files["range"] = str(tmp_path / "missing.json")  # a step that produced nothing is never a pass
    arguments = [part for name, path in files.items() for part in (f"--{name}", path)]
    assert checks.main(["report", *arguments]) == 1
    assert "range_playback_reason=check_error" in capsys.readouterr().out

    assert checks.main(["report", "--prepare-failed"]) == 1
    assert capsys.readouterr().out.count("_reason=prepare_failed") == 4


# --- range checks against a local server --------------------------------------------------------

import http.server  # noqa: E402
import threading  # noqa: E402
from uuid import uuid4  # noqa: E402

BODY = bytes(range(256)) * 4  # 1024 bytes


def _handler(mode: str) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            if mode == "redirect":
                self.send_response(302)
                self.send_header("Location", "https://example.invalid/")
                self.end_headers()
                return
            if not self.headers.get("Authorization") and mode != "open":
                # The anonymous request must carry the identity headers; without them this is a 422.
                missing_identity = mode == "anon_needs_identity" and not self.headers.get(
                    "X-Workspace-Id"
                )
                self.send_response(422 if mode == "anon_422" or missing_identity else 401)
                self.end_headers()
                return
            start, end = 0, len(BODY) - 1
            status = 200
            requested = self.headers.get("Range")
            if requested:
                first = int(requested.removeprefix("bytes=").split("-")[0])
                if first >= len(BODY):
                    self.send_response(416)
                    self.end_headers()
                    return
                last = requested.split("-")[1]
                start, end, status = first, int(last) if last else len(BODY) - 1, 206
                if mode == "wide_partial":
                    end = start + 127
            chunk = BODY[start : end + 1]
            self.send_response(status)
            self.send_header("Content-Type", "text/plain" if mode == "bad_type" else "audio/mp4")
            if mode != "no_accept_ranges":
                self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(chunk)))
            if status == 206:
                total = len(BODY) + 1 if mode == "bad_content_range" else len(BODY)
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.end_headers()
            self.wfile.write(chunk)

    return Handler


@pytest.fixture
def playback_server(request: pytest.FixtureRequest):
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), _handler(getattr(request, "param", "ok"))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _token_file(tmp_path: Path, run_id: str, mode: int = 0o600) -> Path:
    path = tmp_path / f"twobrain-rec-smoke-auth-token-{run_id}"
    path.write_text("synthetic-token", encoding="utf-8")
    path.chmod(mode)
    return path


def test_range_checks_pass_against_a_conforming_server(
    tmp_path: Path, playback_server: str
) -> None:
    run_id = "postdeploy-20261215-000000-unit"
    facts = checks.range_checks(
        run_id, playback_server, _token_file(tmp_path, run_id), str(uuid4())
    )
    assert facts == GOOD_RANGE
    assert checks.evaluate_range(facts) == ("pass", None)


@pytest.mark.parametrize(
    ("playback_server", "reason"),
    [("redirect", "redirect_refused"), ("open", "unauthenticated_allowed")],
    indirect=["playback_server"],
)
def test_range_checks_fail_on_redirect_or_open_access(
    tmp_path: Path, playback_server: str, reason: str
) -> None:
    run_id = "postdeploy-20261215-000000-unit"
    facts = checks.range_checks(
        run_id, playback_server, _token_file(tmp_path, run_id), str(uuid4())
    )
    assert checks.evaluate_range(facts) == ("fail", reason)


def test_anonymous_request_carries_the_identity_headers_and_only_lacks_the_login(
    tmp_path: Path,
) -> None:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _handler("anon_needs_identity"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        run_id = "postdeploy-20261215-000000-unit"
        facts = checks.range_checks(
            run_id,
            f"http://127.0.0.1:{server.server_address[1]}",
            _token_file(tmp_path, run_id),
            str(uuid4()),
        )
    finally:
        server.shutdown()

    assert facts["anonymous_status"] == 401
    assert checks.evaluate_range(facts) == ("pass", None)


@pytest.mark.parametrize(
    ("playback_server", "reason"),
    [
        ("bad_type", "unexpected_headers"),
        ("no_accept_ranges", "unexpected_headers"),
        ("bad_content_range", "unexpected_headers"),
        ("wide_partial", "unexpected_headers"),
        ("anon_422", "unexpected_status"),
    ],
    indirect=["playback_server"],
)
def test_range_checks_fail_on_each_broken_header_size_or_anonymous_answer(
    tmp_path: Path, playback_server: str, reason: str
) -> None:
    run_id = "postdeploy-20261215-000000-unit"
    facts = checks.range_checks(
        run_id, playback_server, _token_file(tmp_path, run_id), str(uuid4())
    )
    assert checks.evaluate_range(facts) == ("fail", reason)


class _Response:
    def __init__(self, **headers: str) -> None:
        self.headers = {k.replace("_", "-"): v for k, v in headers.items()}


def test_content_length_must_match_what_was_sent() -> None:
    good = _Response(content_type="audio/mp4", accept_ranges="bytes", content_length="1024")

    assert checks._headers_ok(good, length=1024, partial=False, total=1024)
    assert not checks._headers_ok(good, length=1023, partial=False, total=1024)


def test_range_checks_refuse_a_foreign_or_open_token_file_and_origin(
    tmp_path: Path, playback_server: str
) -> None:
    run_id = "postdeploy-20261215-000000-unit"
    with pytest.raises(ValueError):
        checks.range_checks(
            run_id, playback_server, _token_file(tmp_path, "other-run"), str(uuid4())
        )
    with pytest.raises(ValueError):
        checks.range_checks(
            run_id, playback_server, _token_file(tmp_path, run_id, 0o644), str(uuid4())
        )
    with pytest.raises(ValueError):
        checks.range_checks(
            run_id, "https://example.com", _token_file(tmp_path, run_id), str(uuid4())
        )
