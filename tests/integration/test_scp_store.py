"""Integration test: C-STORE end-to-end via pynetdicom SCU."""

from __future__ import annotations

from collections.abc import Sequence
from unittest.mock import MagicMock, patch

import pytest
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid
from pynetdicom import AE

from dicom_gateway.config import GatewayConfig
from dicom_gateway.dicomweb.client import StowResponse
from dicom_gateway.server import DicomGatewayServer


def _make_ct_dataset() -> Dataset:
    """Create a minimal CT dataset for C-STORE testing."""
    ds = Dataset()
    ds.PatientID = "INT-TEST-001"
    ds.PatientName = "Integration^Test"
    ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.SOPInstanceUID = generate_uid()
    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"  # CT Image Storage
    ds.Modality = "CT"
    ds.Rows = 1
    ds.Columns = 1
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelData = b"\x00"

    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = ds.SOPClassUID
    file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.file_meta = file_meta

    return ds


@pytest.fixture
def store_server(free_port: int) -> DicomGatewayServer:
    config = GatewayConfig(
        ae_title="TEST_GW",
        bind_address="127.0.0.1",
        bind_port=free_port,
        dicomweb_base_url="https://test.dicom.azure.com",
    )
    with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider"):
        server = DicomGatewayServer(config)
    mock_client = MagicMock()
    mock_client.sent = []

    def store(parts: Sequence[bytes | memoryview], uid: str) -> StowResponse:
        mock_client.sent.append(b"".join(parts))
        return StowResponse(status_code=200)

    mock_client.store.side_effect = store
    server._client = mock_client
    server.start(block=False)
    yield server
    server.stop()


@pytest.mark.integration
class TestStoreIntegration:
    def test_c_store_ct(self, store_server: DicomGatewayServer, free_port: int) -> None:
        ds = _make_ct_dataset()

        scu = AE(ae_title="TEST_SCU")
        scu.add_requested_context(ds.SOPClassUID, ExplicitVRLittleEndian)

        assoc = scu.associate("127.0.0.1", free_port)
        assert assoc.is_established

        status = assoc.send_c_store(ds)
        assert status.Status == 0x0000

        assoc.release()

        # Verify the mock client received the STOW-RS call.
        store_server._client.store.assert_called_once()
        (sent_bytes,) = store_server._client.sent
        # Should be valid Part 10 — starts with 128-byte preamble + DICM.
        assert sent_bytes[128:132] == b"DICM"
