"""Integration test: C-MOVE status when the search for instances fails, end to end."""

from __future__ import annotations

import socket
import time
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom.sop_class import (
    CTImageStorage,
    StudyRootQueryRetrieveInformationModelMove,
)

from dicom_gateway.config import GatewayConfig
from dicom_gateway.dicomweb.errors import AuthenticationError
from dicom_gateway.mapping.status import CANCEL, MOVE_MATCHES_UNKNOWN, SUCCESS
from dicom_gateway.server import DicomGatewayServer

# Synthetic identifiers. None of them may reach a log.
PATIENT_ID = "SYNTH-42"
STUDY_UID = "1.2.826.0.1.99999.1"
FOUND_UID = "1.2.826.0.1.99999.2"

Responder = Callable[[httpx.Request], httpx.Response]


def _raise(make: Callable[[str], Exception]) -> Responder:
    def respond(request: httpx.Request) -> httpx.Response:
        raise make(f"cannot use {request.url}")

    return respond


def _page() -> httpx.Response:
    result = {
        "0020000D": {"vr": "UI", "Value": [STUDY_UID]},
        "0020000E": {"vr": "UI", "Value": [FOUND_UID]},
        "00080018": {"vr": "UI", "Value": [FOUND_UID]},
        "00100020": {"vr": "LO", "Value": [PATIENT_ID]},
    }
    return httpx.Response(200, json=[result])


SEARCH_FAILURES: dict[str, Responder] = {
    "forbidden": lambda _: httpx.Response(403),
    "unavailable": lambda _: httpx.Response(503),
    "connection refused": _raise(lambda _: httpx.ConnectError("refused")),
    "timeout": _raise(lambda _: httpx.ReadTimeout("timed out")),
    "protocol error": _raise(httpx.RemoteProtocolError),
    "invalid URL": _raise(httpx.InvalidURL),
    "unexpected error": _raise(RuntimeError),
    "body is not JSON": lambda _: httpx.Response(200, content=b"not json"),
    "body is not a list": lambda _: httpx.Response(200, json={"error": "x"}),
}


class Gateway:
    """A running gateway whose Azure responses the test controls."""

    def __init__(self, server: DicomGatewayServer, port: int) -> None:
        self.server = server
        self.port = port

    def answer(self, *pages: Responder) -> None:
        remaining = iter(pages)

        def respond(request: httpx.Request) -> httpx.Response:
            return next(remaining)(request)

        self.server._client._client = httpx.Client(transport=httpx.MockTransport(respond))

    def move(self, on_associated: Callable[[Any], None] | None = None) -> list[Dataset]:
        model = StudyRootQueryRetrieveInformationModelMove
        scu = AE(ae_title="TEST_SCU")
        scu.add_requested_context(model)
        assoc = scu.associate("127.0.0.1", self.port)
        assert assoc.is_established
        query = Dataset()
        query.QueryRetrieveLevel = "STUDY"
        query.PatientID = PATIENT_ID
        query.StudyInstanceUID = STUDY_UID
        if on_associated:
            on_associated(assoc)
        responses = [status for status, _ in assoc.send_c_move(query, "DEST", model, msg_id=5)]
        assoc.release()
        return responses


@pytest.fixture
def gateway(free_port: int) -> Iterator[Gateway]:
    destination = AE(ae_title="DEST")
    destination.add_supported_context(CTImageStorage)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        dest_port = s.getsockname()[1]
    dest_server = destination.start_server(("127.0.0.1", dest_port), block=False)

    config = GatewayConfig(
        bind_address="127.0.0.1",
        bind_port=free_port,
        dicomweb_base_url="https://test.dicom.azure.com",
        move_destinations={"DEST": ("127.0.0.1", dest_port)},
    )
    with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider") as provider:
        provider.return_value.get_token.return_value = "fake-token"
        server = DicomGatewayServer(config)
    server.start(block=False)
    yield Gateway(server, free_port)
    server.stop()
    dest_server.shutdown()


@pytest.mark.integration
class TestMoveSearchFailure:
    @pytest.mark.parametrize("earlier_pages", [0, 1], ids=["first page", "later page"])
    @pytest.mark.parametrize("failure", SEARCH_FAILURES.values(), ids=SEARCH_FAILURES.keys())
    def test_failed_search_is_not_success(
        self,
        gateway: Gateway,
        caplog: pytest.LogCaptureFixture,
        failure: Responder,
        earlier_pages: int,
    ) -> None:
        gateway.answer(*[lambda _: _page()] * earlier_pages, failure)

        responses = gateway.move()

        assert [r.Status for r in responses] == [MOVE_MATCHES_UNKNOWN]
        assert "QIDO-RS discovery for C-MOVE failed" in caplog.text
        for value in (PATIENT_ID, STUDY_UID, FOUND_UID):
            assert value not in caplog.text

    def test_repeated_page_is_not_success(self, gateway: Gateway) -> None:
        gateway.answer(lambda _: _page(), lambda _: _page())
        assert [r.Status for r in gateway.move()] == [MOVE_MATCHES_UNKNOWN]

    def test_token_failure_is_not_success(
        self, gateway: Gateway, caplog: pytest.LogCaptureFixture
    ) -> None:
        provider = gateway.server._client._token_provider
        provider.get_token.side_effect = AuthenticationError("Failed to obtain Azure access token")
        assert [r.Status for r in gateway.move()] == [MOVE_MATCHES_UNKNOWN]
        assert "Failed to obtain Azure access token" in caplog.text

    def test_no_matches_is_success(self, gateway: Gateway) -> None:
        gateway.answer(lambda _: httpx.Response(204))
        assert [r.Status for r in gateway.move()] == [SUCCESS]

    def test_cancel_during_search_is_cancel(self, gateway: Gateway) -> None:
        associations: list[Any] = []

        def cancel_then_answer(_: httpx.Request) -> httpx.Response:
            associations[0].send_c_cancel(5, query_model=StudyRootQueryRetrieveInformationModelMove)
            time.sleep(0.5)  # time for the gateway to receive the request
            return _page()

        gateway.answer(cancel_then_answer)
        assert [r.Status for r in gateway.move(associations.append)] == [CANCEL]
