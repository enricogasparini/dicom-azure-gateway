"""Tests for the health check endpoint."""

from __future__ import annotations

import json
import threading
import time
from http.client import HTTPConnection
from unittest.mock import MagicMock, PropertyMock

from dicom_gateway.health import start_health_server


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
