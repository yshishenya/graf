#!/usr/bin/env python3
"""Build the private T123 account and usage report from an authorized snapshot."""

import argparse
from datetime import UTC, date, datetime
import fcntl
from html import escape
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import uuid4


SCOPES = {
    "all_active": "Все активные аккаунты",
    "without_known_smoke": "Без известной тестовой метки",
}
TOTALS = {
    "active_accounts": "Активные аккаунты",
    "new_accounts": "Новые аккаунты за период",
    "accounts_with_meetings": "Аккаунты с сохранёнными встречами",
    "accounts_with_processed": "Аккаунты с обработанными встречами",
    "meetings": "Сохранённые встречи",
}
STATES = {
    "processing": (
        "not_submitted pending_processing starting workflow_started submitting submitted polling "
        "waiting_retry blocked_unknown importing processed blocked failed_retryable failed_terminal canceled unknown"
    ).split(),
    "attribution": "missing unknown weak linked".split(),
    "milestones": (
        "desktop_account_connected desktop_autorecord_enabled first_recording_completed "
        "first_result_viewed first_value_session_completed"
    ).split(),
    "posthog": "not_requested pending pre_send_retry dispatching submitted ambiguous confirmed cancelled rejected".split(),
}
STATES["yandex"] = STATES["posthog"]
SECTIONS = {
    "processing": "Состояния обработки",
    "attribution": "Атрибуция новых аккаунтов",
    "milestones": "Локально принятые вехи",
    "posthog": "Состояния доставки PostHog",
    "yandex": "Состояния доставки Яндекс",
}
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
SQL_FILE = Path(__file__).with_suffix(".sql")


class ReportUnavailable(ValueError):
    pass


class SafeParser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, '{"status":"unavailable"}\n')


def utc_date(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("expected a UTC calendar date")
    return date.fromisoformat(value)


def safe_label(value):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}", value):
        raise ValueError("expected an explicit profile or identifier")
    return value


def parse_args(argv):
    parser = SafeParser(description="Закрытый отчёт по аккаунтам и использованию ГРАФ")
    parser.add_argument("--since", required=True, type=utc_date)
    parser.add_argument("--until", required=True, type=utc_date)
    parser.add_argument("--service", required=True, type=safe_label, help="Проверенный профиль libpq")
    parser.add_argument("--expected-database", required=True, type=safe_label)
    parser.add_argument("--operator-id", required=True, type=safe_label, help="Операторский идентификатор без имени")
    parser.add_argument("--output-dir", required=True, type=Path)
    return parser.parse_args(argv)


def validate_counts(values, allowed):
    if not isinstance(values, dict) or not set(values).issubset(allowed):
        raise ReportUnavailable
    if any(isinstance(count, bool) or not isinstance(count, int) or count < 0 for count in values.values()):
        raise ReportUnavailable


def validate_snapshot(payload, since, until):
    if not isinstance(payload, dict) or payload.keys() != {"status", "since", "until", "snapshot_utc", "scopes"}:
        raise ReportUnavailable
    if payload["status"] != "measured" or payload["since"] != since.isoformat() or payload["until"] != until.isoformat():
        raise ReportUnavailable
    snapshot = datetime.fromisoformat(payload["snapshot_utc"])
    if snapshot.utcoffset() != UTC.utcoffset(snapshot) or snapshot.date() < until:
        raise ReportUnavailable
    scopes = payload["scopes"]
    if not isinstance(scopes, dict) or scopes.keys() != SCOPES.keys():
        raise ReportUnavailable
    for data in scopes.values():
        if not isinstance(data, dict) or data.keys() != set(TOTALS) | set(STATES) | {"cohorts"}:
            raise ReportUnavailable
        validate_counts({key: data[key] for key in TOTALS}, TOTALS)
        for section, allowed in STATES.items():
            validate_counts(data[section], allowed)
        cohorts = data["cohorts"]
        if not isinstance(cohorts, list):
            raise ReportUnavailable
        for row in cohorts:
            if not isinstance(row, dict) or row.keys() != {"week", "end_day", "eligible", "returned"}:
                raise ReportUnavailable
            week = utc_date(row["week"])
            if week.weekday() != 0 or (since - week).days > 6 or week >= until:
                raise ReportUnavailable
            validate_counts({key: row[key] for key in ("end_day", "eligible", "returned")},
                            ("end_day", "eligible", "returned"))
            if row["end_day"] not in (7, 14, 21, 28) or row["returned"] > row["eligible"]:
                raise ReportUnavailable
    return payload


def read_snapshot(args):
    if args.since >= args.until:
        raise ReportUnavailable
    command = ["psql", "-X", "-q", "-A", "-t", "--no-password",
               "--dbname=service=" + args.service, "--set=ON_ERROR_STOP=1"]
    for name in ("since", "until", "expected_database", "operator_id"):
        command.append(f"--set={name}={getattr(args, name)}")
    with SQL_FILE.open("rb") as query:
        result = subprocess.run(command, stdin=query, capture_output=True, timeout=35, check=True)
    if len(result.stdout) > MAX_RESPONSE_BYTES or result.stderr:
        raise ReportUnavailable
    return validate_snapshot(json.loads(result.stdout), args.since, args.until)


def render_html(payload):
    parts = [
        '<!doctype html><html lang="ru"><meta charset="utf-8">',
        "<title>ГРАФ · операторский отчёт</title><h1>Использование ГРАФ</h1>",
        f"<p>Окно UTC: {escape(payload['since'])} — {escape(payload['until'])}, конец исключён.</p>",
    ]
    if payload["status"] == "unavailable":
        return "\n".join(parts + ["<p>Данные недоступны.</p></html>"])
    parts.extend([
        f"<p>Снимок UTC: {escape(payload['snapshot_utc'])}</p>",
        "<p>Отчёт описывает сохранившуюся историю. Отсутствие тестовой метки не подтверждает внешний статус.</p>",
        "<p>Обработка встречи не подтверждает просмотр результата. Локальные вехи и доставка считаются отдельно.</p>",
    ])
    for scope, title in SCOPES.items():
        data = payload["scopes"][scope]
        parts.append(f"<h2>{title}</h2><table>")
        parts.extend(f"<tr><th scope='row'>{label}</th><td>{data[key]}</td></tr>" for key, label in TOTALS.items())
        parts.append("</table>")
        for section, title in SECTIONS.items():
            parts.append(f"<h3>{title}</h3><table>")
            parts.extend(f"<tr><th scope='row'>{label}</th><td>{data[section].get(label, 0)}</td></tr>"
                         for label in STATES[section])
            parts.append("</table>")
        parts.append("<h3>Когорты</h3><table><tr><th>Неделя UTC</th><th>Возраст, дни</th>"
                     "<th>Зрелые</th><th>С обработанной встречей</th></tr>")
        for row in data["cohorts"]:
            end = row["end_day"]
            parts.append(f"<tr><td>{escape(row['week'])}</td><td>[{end - 7}, {end})</td>"
                         f"<td>{row['eligible']}</td><td>{row['returned']}</td></tr>")
        parts.append("</table>")
    return "\n".join(parts + ["</html>"])


def write_file(directory, name, contents):
    temporary = ".tmp-" + uuid4().hex
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def open_report_directory(path):
    if ".." in path.parts:
        raise ReportUnavailable
    parts = path.absolute().parts
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(parts[0], flags)
    try:
        for index, part in enumerate(parts[1:], 1):
            if index == len(parts) - 1:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=directory)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        return directory
    except BaseException:
        os.close(directory)
        raise


def publish_reports(directory, payload):
    write_file(directory, "report.json", json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    write_file(directory, "report.html", render_html(payload) + "\n")


def discard_reports(directory):
    for name in ("report.json", "report.html"):
        try:
            os.unlink(name, dir_fd=directory)
        except FileNotFoundError:
            pass
    os.fsync(directory)


def run(args):
    fallback = {"status": "unavailable", "since": str(args.since), "until": str(args.until)}
    directory = open_report_directory(args.output_dir)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ReportUnavailable
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Invalidate stale output before fetching a new snapshot.
        for name in ("report.json", "report.html"):
            try:
                existing = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(existing.st_mode):
                raise ReportUnavailable
        try:
            publish_reports(directory, fallback)
        except OSError:
            discard_reports(directory)
            raise
        try:
            payload = read_snapshot(args)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            return "unavailable"
        try:
            publish_reports(directory, payload)
        except OSError:
            # With the directory locked, remove both halves of a failed publication
            # before trying to persist the unavailable pair.
            discard_reports(directory)
            publish_reports(directory, fallback)
            return "unavailable"
        return "measured"
    finally:
        os.close(directory)


def main(argv=None):
    args = parse_args(argv)
    try:
        status = run(args)
    except (OSError, ReportUnavailable):
        status = "unavailable"
    print(json.dumps({"status": status}))
    return 0 if status == "measured" else 2


if __name__ == "__main__":
    raise SystemExit(main())
