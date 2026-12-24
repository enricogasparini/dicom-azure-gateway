"""Tests for the health check endpoint."""

from __future__ import annotations

import json
import socket
import time
from http.client import HTTPConnection
from unittest.mock import MagicMock, PropertyMock

import pytest

from dicom_gateway.health import _HealthHandler, start_health_server


class TestHealthEndpoint:
    def test_healthz(self) -> None:
        server = MagicMock()
        type(server).is_running = PropertyMock(return_value=True)
        start_health_server(18080, server)
        time.sleep(0.2)

        conn = HTTPConnection("127.0.0.1", 18080)
        conn.request("GET", "/healthz")
        resp = conn.getresponse()
        body = json.loads(resp.read())
        conn.close()

        assert resp.status == 200
        assert body["status"] == "ok"

    def test_readyz_ready(self) -> None:
        conn = HTTPConnection("127.0.0.1", 18080)
        conn.request("GET", "/readyz")
        resp = conn.getresponse()
        body = json.loads(resp.read())
        conn.close()

        assert resp.status == 200
        assert body["status"] == "ready"

    def test_not_found(self) -> None:
        conn = HTTPConnection("127.0.0.1", 18080)
        conn.request("GET", "/unknown")
        resp = conn.getresponse()
        conn.close()

        assert resp.status == 404

    def test_idle_connections_do_not_block_a_probe(self) -> None:
        with (
            socket.create_connection(("127.0.0.1", 18080)),
            socket.create_connection(("127.0.0.1", 18080)),
        ):
            conn = HTTPConnection("127.0.0.1", 18080, timeout=3)
            conn.request("GET", "/healthz")
            assert conn.getresponse().status == 200
            conn.close()

    def test_idle_connection_is_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(_HealthHandler, "timeout", 0.2)
        with socket.create_connection(("127.0.0.1", 18080), timeout=3) as idle:
            assert idle.recv(1) == b""
