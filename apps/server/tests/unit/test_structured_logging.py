import asyncio
import json
import logging
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import Response

from twobrain_rec_server.observability import logging as observability_logging
from twobrain_rec_server.observability.logging import (
    JsonFormatter,
    is_share_token_path,
    request_logging_middleware,
    template_path,
)


def test_json_formatter_emits_structured_request_metadata_without_headers() -> None:
    record = logging.makeLogRecord(
        {
            "name": "twobrain_rec.request",
            "levelno": logging.INFO,
            "levelname": "INFO",
            "msg": "request.end",
            "request_id": "request-123",
            "method": "GET",
            "path": template_path("/api/v1/upload-sessions/11111111-1111-1111-1111-111111111111"),
            "status_code": 503,
            "duration_ms": 12.34,
        }
    )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["event"] == "request.end"
    assert payload["request_id"] == "request-123"
    assert payload["status_code"] == 503
    assert payload["duration_ms"] == 12.34
    assert payload["path"] == "/api/v1/upload-sessions/{uuid}"
    assert "11111111-1111-1111-1111-111111111111" not in payload["path"]
    assert "headers" not in payload


class _RecordingLogger:
    def __init__(self) -> None:
        self.records: list[logging.LogRecord] = []

    def info(self, event: str, *, extra: dict[str, object]) -> None:
        self.records.append(
            logging.makeLogRecord(
                {
                    "name": "twobrain_rec.request",
                    "levelno": logging.INFO,
                    "levelname": "INFO",
                    "msg": event,
                    **extra,
                }
            )
        )


def test_request_logging_middleware_never_captures_request_headers(monkeypatch) -> None:
    markers = {
        "authorization": "Bearer synthetic-auth-marker",
        "cookie": "session=synthetic-cookie-marker",
        "referer": "https://example.test/synthetic-referer-marker",
        "x-private-header": "synthetic-private-header-marker",
    }
    recorder = _RecordingLogger()
    monkeypatch.setattr(
        observability_logging,
        "logging",
        SimpleNamespace(getLogger=lambda _name: recorder),
    )

    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "https",
            "path": "/health/11111111-1111-1111-1111-111111111111",
            "raw_path": b"/health/11111111-1111-1111-1111-111111111111",
            "query_string": b"synthetic-query-marker",
            "headers": [(key.encode(), value.encode()) for key, value in markers.items()],
            "client": ("testclient", 50000),
            "server": ("testserver", 443),
        }
    )

    async def call_next(_: Request) -> Response:
        return Response(status_code=200)

    response = asyncio.run(request_logging_middleware(request, call_next))

    assert response.status_code == 200
    assert [record.getMessage() for record in recorder.records] == ["request.start", "request.end"]
    for record in recorder.records:
        assert "headers" not in record.__dict__
        payload = json.loads(JsonFormatter().format(record))
        assert "synthetic-query-marker" not in json.dumps(payload)
        assert all(marker not in json.dumps(payload) for marker in markers.values())


def test_request_logging_middleware_redacts_short_referral_tokens_and_sets_privacy_headers(
    monkeypatch,
) -> None:
    recorder = _RecordingLogger()
    monkeypatch.setattr(
        observability_logging,
        "logging",
        SimpleNamespace(getLogger=lambda _name: recorder),
    )

    for raw_path, expected_path in (
        ("/r/synthetic-referral-secret-123", "/r/{share_token}"),
        ("/referral/synthetic-referral-secret-123", "/referral/{share_token}"),
    ):
        recorder.records.clear()
        request = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "GET",
                "scheme": "https",
                "path": raw_path,
                "raw_path": raw_path.encode(),
                "query_string": b"",
                "headers": [],
                "client": ("testclient", 50000),
                "server": ("testserver", 443),
            }
        )

        async def call_next(_: Request) -> Response:
            return Response(status_code=410)

        response = asyncio.run(request_logging_middleware(request, call_next))

        assert response.headers["Cache-Control"] == "private, no-store"
        assert response.headers["Pragma"] == "no-cache"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["X-Robots-Tag"] == "noindex, nofollow, noarchive"
        for record in recorder.records:
            payload = json.loads(JsonFormatter().format(record))
            assert payload["path"] == expected_path
            assert "synthetic-referral-secret-123" not in json.dumps(payload)

    assert template_path("/referral/skip") == "/referral/skip"
    assert is_share_token_path("/referral/skip") is False


def test_json_formatter_redacts_top_level_extra_secret_fields() -> None:
    record = logging.makeLogRecord(
        {
            "name": "twobrain_rec.test",
            "levelno": logging.INFO,
            "levelname": "INFO",
            "msg": "synthetic.event",
            "authorization": "Bearer synthetic-secret",
            "promo_code": "SECRET50",
            "receipt_contact": "user@example.test",
            "status_code": 200,
        }
    )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["authorization"] == "[REDACTED]"
    assert payload["promo_code"] == "[REDACTED]"
    assert payload["receipt_contact"] == "[REDACTED]"
    assert payload["status_code"] == 200
