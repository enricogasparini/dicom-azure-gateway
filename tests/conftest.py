"""Shared test fixtures."""

from __future__ import annotations

import socket
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydicom import Dataset
from pydicom.uid import generate_uid

from dicom_gateway.config import GatewayConfig


@pytest.fixture
def gateway_config() -> GatewayConfig:
    """Minimal valid gateway configuration for testing."""
    return GatewayConfig(
        dicomweb_base_url="https://test.dicom.azurehealthcareapis.com",
    )


@pytest.fixture
def sample_dataset() -> Dataset:
    """Synthetic DICOM dataset for testing — no real patient data."""
    ds = Dataset()
    ds.PatientID = "TEST-001"
    ds.PatientName = "Test^Patient"
    ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.SOPInstanceUID = generate_uid()
    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"  # CT Image Storage
    ds.Modality = "CT"
    ds.StudyDate = "20260101"
    ds.StudyDescription = "Test Study"
    ds.is_little_endian = True
    ds.is_implicit_VR = False
    return ds


@pytest.fixture
def mock_dicomweb_client() -> MagicMock:
    """Mock DICOMWeb client implementing the Protocol interface."""
    client = MagicMock()
    client.ping.return_value = True
    client.store.return_value = MagicMock(status_code=200, failed_instances=[])
    client.search_studies.return_value = []
    client.search_series.return_value = []
    client.search_instances.return_value = []
    client.retrieve_instance.return_value = b""
    return client


@pytest.fixture
def free_port() -> int:
    """Find a free TCP port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def sample_qido_response() -> list[dict[str, Any]]:
    """Sample QIDO-RS JSON response for a single study."""
    return [
        {
            "00080020": {"vr": "DA", "Value": ["20260101"]},
            "00080050": {"vr": "SH", "Value": ["ACC001"]},
            "00080060": {"vr": "CS", "Value": ["CT"]},
            "00080061": {"vr": "CS", "Value": ["CT"]},
            "00100010": {"vr": "PN", "Value": [{"Alphabetic": "Test^Patient"}]},
            "00100020": {"vr": "LO", "Value": ["TEST-001"]},
            "0020000D": {"vr": "UI", "Value": ["1.2.3.4.5.6.7.8.9"]},
            "00200010": {"vr": "SH", "Value": ["STUDY1"]},
        }
    ]
