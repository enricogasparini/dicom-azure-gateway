"""Integration test: a shutdown lets open transfers finish, within a limit."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any

import pytest
from pynetdicom import AE

from .conftest import Bench
from .fake_dicomweb import SECONDARY_CAPTURE, FakeDicomWeb, make_instance


def _refuses_connections(port: int) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        except OSError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.integration
class TestShutdown:
    def test_open_association_can_finish(self, bench: Bench, backend: FakeDicomWeb) -> None:
        assoc = bench.associate(SECONDARY_CAPTURE)
        stopping = threading.Thread(target=bench.server.stop)
        stopping.start()
        assert _refuses_connections(bench.port)

        statuses = [assoc.send_c_store(make_instance()).Status for _ in range(3)]
        assert statuses == [0x0000] * 3
        assert stopping.is_alive()

        assoc.release()
        stopping.join(timeout=5)
        assert not stopping.is_alive()
        assert bench.server._client._client.is_closed

    def test_idle_association_is_aborted_at_the_limit(self, backend: FakeDicomWeb) -> None:
        bench = Bench(backend, shutdown_timeout=0.5)
        assoc = bench.associate(SECONDARY_CAPTURE)
        started = time.monotonic()
        assert bench.server.stop() is True
        assert time.monotonic() - started < 4
        assert not bench.server._ae.active_associations
        assoc.join(timeout=5)
        assert assoc.is_aborted
        bench.close()

    def test_client_stays_open_under_a_request_that_does_not_end(
        self, backend: FakeDicomWeb, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("dicom_gateway.server._ABORT_WAIT_SECS", 0.5)
        bench = Bench(backend, shutdown_timeout=0.5)
        arrived, finish = threading.Event(), threading.Event()

        def hold(method: str, path: str) -> None:
            arrived.set()
            finish.wait(10)

        backend.override = hold
        assoc = bench.associate(SECONDARY_CAPTURE)
        sender = threading.Thread(target=assoc.send_c_store, args=(make_instance(),))
        sender.start()
        assert arrived.wait(5)

        assert bench.server.stop() is False
        assert not bench.server._client._client.is_closed

        finish.set()
        sender.join(timeout=5)
        while bench.server._ae.active_associations:
            time.sleep(0.05)
        assert len(backend.instances) == 1
        assert bench.server.stop() is True
        bench.close()


def _start_process(
    backend: FakeDicomWeb, port: int, pipe_size: int = -1, **settings: str
) -> subprocess.Popen[str]:
    code = (
        "from unittest.mock import patch\n"
        "with patch('dicom_gateway.dicomweb.auth.DefaultAzureCredential') as credential:\n"
        "    credential.return_value.get_token.return_value.expires_on = 9999999999\n"
        "    credential.return_value.get_token.return_value.token = 'fake'\n"
        "    from dicom_gateway.__main__ import main\n"
        "    main()\n"
    )
    env = {
        **os.environ,
        "DICOM_GATEWAY_DICOMWEB_BASE_URL": backend.url,
        "DICOM_GATEWAY_BIND_ADDRESS": "127.0.0.1",
        "DICOM_GATEWAY_BIND_PORT": str(port),
        "DICOM_GATEWAY_HEALTH_ENABLED": "false",
        "DICOM_GATEWAY_LOG_FORMAT": "text",
        **settings,
    }
    return subprocess.Popen(  # noqa: S603 - fixed command
        [sys.executable, "-c", code],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        pipesize=pipe_size,
    )


def _associate_when_ready(port: int) -> Any:
    client = AE()
    client.add_requested_context(SECONDARY_CAPTURE)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        assoc = client.associate("127.0.0.1", port)
        if assoc.is_established:
            return assoc
        time.sleep(0.2)
    raise AssertionError("the gateway did not start")


@pytest.mark.integration
class TestSignals:
    def test_sigterm_lets_a_transfer_finish(self, backend: FakeDicomWeb, free_port: int) -> None:
        process = _start_process(backend, free_port)
        assoc = _associate_when_ready(free_port)
        process.send_signal(signal.SIGTERM)
        assert _refuses_connections(free_port)
        process.send_signal(signal.SIGTERM)  # a second one must not cut the wait short
        assert assoc.send_c_store(make_instance()).Status == 0x0000
        assoc.release()
        output, _ = process.communicate(timeout=10)
        assert process.returncode == 0, output
        assert "Gateway server stopped" in output

    def test_port_check_does_not_delay_the_exit(
        self, backend: FakeDicomWeb, free_port: int
    ) -> None:
        process = _start_process(backend, free_port)
        _associate_when_ready(free_port).release()
        socket.create_connection(("127.0.0.1", free_port)).close()
        with socket.create_connection(("127.0.0.1", free_port)):
            time.sleep(0.5)  # time for the gateway to accept both
            started = time.monotonic()
            process.send_signal(signal.SIGTERM)
            output, _ = process.communicate(timeout=45)
        assert process.returncode == 0, output
        assert time.monotonic() - started < 10

    def test_process_ends_even_if_azure_does_not_answer(
        self, backend: FakeDicomWeb, free_port: int
    ) -> None:
        process = _start_process(backend, free_port, DICOM_GATEWAY_SHUTDOWN_TIMEOUT="0.5")
        assoc = _associate_when_ready(free_port)
        arrived, finish = threading.Event(), threading.Event()

        def hold(method: str, path: str) -> None:
            arrived.set()
            finish.wait(30)

        backend.override = hold
        results: list[object] = []
        sender = threading.Thread(
            target=lambda: results.append(assoc.send_c_store(make_instance()))
        )
        sender.start()
        assert arrived.wait(5)
        started = time.monotonic()
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=20)
        finish.set()
        sender.join(timeout=5)
        assert process.returncode == 1, output
        assert time.monotonic() - started < 10
        assert "Status" not in results[0]  # the sender saw no success

    @pytest.mark.skipif(sys.platform != "linux", reason="sets the size of a pipe")
    def test_unread_log_holds_up_neither_transfers_nor_the_exit(
        self, backend: FakeDicomWeb, free_port: int
    ) -> None:
        process = _start_process(backend, free_port, pipe_size=4096)
        try:
            assoc = _associate_when_ready(free_port)
            assoc.dimse_timeout = 5
            instance = make_instance()
            for _ in range(60):  # several times what the pipe holds
                assert assoc.send_c_store(instance).get("Status") == 0x0000
            assoc.release()
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=10) == 0
        finally:
            process.kill()
            output, _ = process.communicate()
        assert output.startswith("2")
        assert "Starting DIMSE SCP" in output
        assert output.count("STOW-RS completed") < 60
