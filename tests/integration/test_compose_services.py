"""`make up` brings up postgres and redis on localhost (run with `make test-int`).

Speaks just enough of each wire protocol to prove the right server answers; no client library
is needed before M3/M4.
"""

from __future__ import annotations

import os
import socket
import struct

import pytest

pytestmark = pytest.mark.integration

HOST = "127.0.0.1"
POSTGRES_SSL_REQUEST_CODE = 80877103  # PostgreSQL protocol: SSLRequest magic number


def _port(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def test_postgres_answers_ssl_request() -> None:
    with socket.create_connection((HOST, _port("POSTGRES_PORT", 55432)), timeout=5) as sock:
        sock.sendall(struct.pack("!ii", 8, POSTGRES_SSL_REQUEST_CODE))
        assert sock.recv(1) in (b"S", b"N")  # 'S'/'N' is only ever sent by a postgres server


def test_redis_answers_ping() -> None:
    with socket.create_connection((HOST, _port("REDIS_PORT", 56379)), timeout=5) as sock:
        sock.sendall(b"PING\r\n")
        assert sock.recv(64) == b"+PONG\r\n"
