"""Integration test: C-FIND end-to-end via pynetdicom SCU."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom.sop_class import PatientRootQueryRetrieveInformationModelFind

from dicom_gateway.config import GatewayConfig
from dicom_gateway.server import DicomGatewayServer


@pytest.fixture
def find_server(free_port: int, sample_qido_response: list[dict[str, Any]]) -> DicomGatewayServer:
    config = GatewayConfig(
        ae_title="TEST_GW",
        bind_address="127.0.0.1",
        bind_port=free_port,
        dicomweb_base_url="https://test.dicom.azure.com",
    )
    with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider"):
        server = DicomGatewayServer(config)
    mock_client = MagicMock()
    mock_client.search_studies.return_value = sample_qido_response
    server._client = mock_client
    server.start(block=False)
    yield server
    server.stop()


@pytest.mark.integration
class TestFindIntegration:
    def test_c_find_study_level(self, find_server: DicomGatewayServer, free_port: int) -> None:
        scu = AE(ae_title="TEST_SCU")
        scu.add_requested_context(PatientRootQueryRetrieveInformationModelFind)

        assoc = scu.associate("127.0.0.1", free_port)
        assert assoc.is_established

        query = Dataset()
        query.QueryRetrieveLevel = "STUDY"
        query.PatientID = "TEST-001"
        query.PatientName = ""
        query.StudyDate = ""

        results = []
        responses = assoc.send_c_find(query, PatientRootQueryRetrieveInformationModelFind)
        for status, identifier in responses:
            if status and status.Status in (0xFF00, 0xFF01):
                results.append(identifier)

        assoc.release()

        assert len(results) == 1
        assert results[0].PatientID == "TEST-001"
