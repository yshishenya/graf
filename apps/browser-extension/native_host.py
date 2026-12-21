#!/usr/bin/env python3
"""Minimal Native Messaging stdio <-> local Unix socket bridge for GRAF Desktop."""
from __future__ import annotations

import os
import socket
import struct
import sys
from pathlib import Path

MAX_FRAME_BYTES = 16 * 1024


def default_socket_path() -> Path:
    override = os.environ.get("GRAF_APPLICATION_SUPPORT_DIRECTORY")
    base = Path(override) if override else Path.home() / "Library" / "Application Support"
    channel = os.environ.get("GRAF_APP_CHANNEL")
    if channel == "dev":
        return base / "GRAF Dev" / "MeetingDetection" / "bridge.sock"
    prod = base / "GRAF" / "MeetingDetection" / "bridge.sock"
    dev = base / "GRAF Dev" / "MeetingDetection" / "bridge.sock"
    return prod if prod.exists() or not dev.exists() else dev


def read_frame() -> bytes | None:
    header = sys.stdin.buffer.read(4)
    if len(header) != 4:
        return None
    (length,) = struct.unpack("<I", header)
    if length == 0 or length > MAX_FRAME_BYTES:
        return None
    body = sys.stdin.buffer.read(length)
    return body if len(body) == length else None


def forward(payload: bytes, sock_path: Path) -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(1.0)
        client.connect(str(sock_path))
        client.sendall(struct.pack("<I", len(payload)) + payload)


def main() -> int:
    sock_path = default_socket_path()
    while True:
        payload = read_frame()
        if payload is None:
            return 0
        try:
            forward(payload, sock_path)
        except OSError:
            # Desktop app may be closed; never crash the browser host loudly.
            pass


if __name__ == "__main__":
    raise SystemExit(main())
