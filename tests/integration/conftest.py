"""Fixtures that join a real DICOM peer, the gateway and a fake DICOMweb server."""

from __future__ import annotations

from collections.abc import Iterator
from socketserver import BaseServer
from typing import Any
from unittest.mock import patch

import pytest
from pydicom.dataset import Dataset
from pydicom.uid import ExplicitVRLittleEndian
from pynetdicom import AE, AllStoragePresentationContexts, evt
from pynetdicom.sop_class import (
    PatientRootQueryRetrieveInformationModelFind,
    PatientRootQueryRetrieveInformationModelMove,
    StudyRootQueryRetrieveInformationModelFind,
    StudyRootQueryRetrieveInformationModelMove,
)

from dicom_gateway.config import GatewayConfig
from dicom_gateway.server import DicomGatewayServer

from .fake_dicomweb import FakeDicomWeb

FIND = {
    "study": StudyRootQueryRetrieveInformationModelFind,
    "patient": PatientRootQueryRetrieveInformationModelFind,
}
MOVE = {
    "study": StudyRootQueryRetrieveInformationModelMove,
    "patient": PatientRootQueryRetrieveInformationModelMove,
}


def identifier(level: str | None, **keys: Any) -> Dataset:
    ds = Dataset()
    if level is not None:
        ds.QueryRetrieveLevel = level
    for keyword, value in keys.items():
        setattr(ds, keyword, value)
    return ds


class Bench:
    """The gateway between the fake server and a move destination, with a client for each call."""

    def __init__(self, backend: FakeDicomWeb, **config: Any) -> None:
        self.backend = backend
        self.received: list[Dataset] = []
        self.destination_status = 0x0000

        destination = AE(ae_title="DEST")
        destination.supported_contexts = AllStoragePresentationContexts
        self._destination = destination.start_server(
            ("127.0.0.1", 0), block=False, evt_handlers=[(evt.EVT_C_STORE, self._receive)]
        )
        with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider") as provider:
            provider.return_value.get_token.return_value = "fake-token"
            self.server = DicomGatewayServer(
                GatewayConfig(
                    dicomweb_base_url=backend.url,
                    bind_address="127.0.0.1",
                    bind_port=0,
                    move_destinations={
                        "DEST": ("127.0.0.1", self._destination.server_address[1]),
                    },
                    **config,
                )
            )
        self.server.start(block=False)
        assert self.server._server is not None
        self.port = self.server._server.server_address[1]

    def _receive(self, event: Any) -> int:
        ds = event.dataset
        ds.file_meta = event.file_meta
        self.received.append(ds)
        return self.destination_status

    def close(self) -> None:
        self.server.stop()
        self._destination.shutdown()

    def associate(self, *abstract_syntaxes: str) -> Any:
        client = AE(ae_title="TEST_SCU")
        for uid in abstract_syntaxes:
            client.add_requested_context(uid, ExplicitVRLittleEndian)
        assoc = client.associate("127.0.0.1", self.port)
        assert assoc.is_established
        return assoc

    def store(self, ds: Dataset) -> int:
        assoc = self.associate(ds.SOPClassUID)
        status = assoc.send_c_store(ds)
        assoc.release()
        return int(status.Status)

    def find(self, query: Dataset, model: str = "study") -> tuple[int, list[Dataset]]:
        assoc = self.associate(FIND[model])
        responses = list(assoc.send_c_find(query, FIND[model]))
        assoc.release()
        return int(responses[-1][0].Status), [ds for _, ds in responses if ds is not None]

    def move(self, query: Dataset, model: str = "study") -> Dataset:
        assoc = self.associate(MOVE[model])
        responses = list(assoc.send_c_move(query, "DEST", MOVE[model]))
        assoc.release()
        return responses[-1][0]


@pytest.fixture(autouse=True)
def _stop_servers_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shorten the half second that each server otherwise takes to notice its shutdown."""
    monkeypatch.setattr(BaseServer.serve_forever, "__defaults__", (0.02,))


def gateway_log(caplog: pytest.LogCaptureFixture) -> str:
    """Return what the gateway logged, without the libraries that the test client uses too."""
    return "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("dicom_gateway"))


@pytest.fixture
def backend() -> Iterator[FakeDicomWeb]:
    server = FakeDicomWeb()
    yield server
    server.close()


@pytest.fixture
def bench(backend: FakeDicomWeb) -> Iterator[Bench]:
    gateway = Bench(backend)
    yield gateway
    gateway.close()
