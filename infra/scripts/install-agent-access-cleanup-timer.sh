#!/usr/bin/env bash
set -euo pipefail

# Идемпотентная установка и включение таймера очистки просроченных записей MCP.
# Запускать на сервере с правами root (или через sudo).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SYSTEMD_SRC="$(cd "$SCRIPT_DIR/../systemd" && pwd)"
SYSTEMD_DST="/etc/systemd/system"

install -m 0644 "$SYSTEMD_SRC/graf-agent-access-cleanup.service" "$SYSTEMD_DST/graf-agent-access-cleanup.service"
install -m 0644 "$SYSTEMD_SRC/graf-agent-access-cleanup.timer" "$SYSTEMD_DST/graf-agent-access-cleanup.timer"

systemctl daemon-reload
systemctl enable --now graf-agent-access-cleanup.timer
systemctl status --no-pager graf-agent-access-cleanup.timer
