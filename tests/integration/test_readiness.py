"""Integration test: /readyz follows the DIMSE server in both start modes."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable
from http.client import HTTPConnection
from unittest.mock import MagicMock, patch

import pytest

from dicom_gateway.config import GatewayConfig
from dicom_gateway.health import start_health_server
from dicom_gateway.server import DicomGatewayServer


def _wait_for(condition: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def _accepts_connections(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def _readyz(port: int) -> int:
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/readyz")
        return conn.getresponse().status
    finally:
        conn.close()


@pytest.fixture
def server(free_port: int) -> DicomGatewayServer:
    config = GatewayConfig(
        bind_address="127.0.0.1",
        bind_port=free_port,
        dicomweb_base_url="https://test.dicom.azure.com",
    )
    with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider"):
        gateway = DicomGatewayServer(config)
    gateway._client = MagicMock()
    return gateway


@pytest.fixture
def health_port(server: DicomGatewayServer) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
    start_health_server(port, server)
    return port


@pytest.mark.integration
class TestReadiness:
    @pytest.mark.parametrize("block", [True, False])
    def test_readyz_follows_server_state(
        self, server: DicomGatewayServer, free_port: int, health_port: int, block: bool
    ) -> None:
        assert _readyz(health_port) == 503

        thread = threading.Thread(target=server.start, kwargs={"block": block}, daemon=True)
        thread.start()
        try:
            assert _wait_for(lambda: _accepts_connections(free_port))
            assert _wait_for(lambda: _readyz(health_port) == 200)
            assert _wait_for(lambda: thread.is_alive() is block)
        finally:
            server.stop()

        assert _readyz(health_port) == 503
        assert not _accepts_connections(free_port)
        thread.join(timeout=5)
        assert not thread.is_alive()

    def test_readyz_not_ready_when_port_is_taken(
        self, server: DicomGatewayServer, free_port: int, health_port: int
    ) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", free_port))
            s.listen()
            with pytest.raises(OSError):
                server.start(block=True)
        assert _readyz(health_port) == 503

    def test_keyboard_interrupt_stops_blocking_server(
        self, server: DicomGatewayServer, free_port: int
    ) -> None:
        with patch("dicom_gateway.server.time.sleep", side_effect=KeyboardInterrupt):
            server.start(block=True)
        assert not server.is_running
        assert not _accepts_connections(free_port)
