"""Integration test: C-ECHO end-to-end via pynetdicom SCU."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from pynetdicom import AE
from pynetdicom.sop_class import Verification

from dicom_gateway.config import GatewayConfig
from dicom_gateway.server import DicomGatewayServer


@pytest.fixture
def echo_server(free_port: int) -> DicomGatewayServer:
    config = GatewayConfig(
        ae_title="TEST_GW",
        bind_address="127.0.0.1",
        bind_port=free_port,
        dicomweb_base_url="https://test.dicom.azure.com",
    )
    with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider"):
        server = DicomGatewayServer(config)
    # Mock the client's ping method.
    server._client = MagicMock()
    server._client.ping.return_value = True
    server.start(block=False)
    yield server
    server.stop()


@pytest.mark.integration
class TestEchoIntegration:
    def test_c_echo_success(self, echo_server: DicomGatewayServer, free_port: int) -> None:
        scu = AE(ae_title="TEST_SCU")
        scu.add_requested_context(Verification)

        assoc = scu.associate("127.0.0.1", free_port)
        assert assoc.is_established

        status = assoc.send_c_echo()
        assert status.Status == 0x0000

        assoc.release()
