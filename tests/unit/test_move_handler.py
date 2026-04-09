"""Tests for C-MOVE SCP handler."""

from __future__ import annotations

from unittest.mock import MagicMock, PropertyMock

from pydicom.dataset import Dataset

from dicom_gateway.dicomweb.errors import WadoError
from dicom_gateway.mapping.status import CANCEL, FAILURE, PENDING
from dicom_gateway.scp.move import handle_move

DESTINATIONS = {
    "STORE_SCP": ("192.168.1.100", 11112),
    "PACS_DEST": ("10.0.0.50", 104),
}


def _make_move_event(
    destination: str = "STORE_SCP",
    patient_id: str = "TEST-001",
    is_cancelled: bool = False,
) -> MagicMock:
    identifier = Dataset()
    identifier.PatientID = patient_id

    event = MagicMock()
    event.move_destination = destination.encode()
    event.identifier = identifier
    type(event).is_cancelled = PropertyMock(return_value=is_cancelled)
    return event


def _sample_instance_json() -> list[dict[str, object]]:
    return [
        {
            "0020000D": {"vr": "UI", "Value": ["1.2.3"]},
            "0020000E": {"vr": "UI", "Value": ["4.5.6"]},
            "00080018": {"vr": "UI", "Value": ["7.8.9"]},
        }
    ]


class TestHandleMove:
    def test_unknown_destination(self, mock_dicomweb_client: MagicMock) -> None:
        event = _make_move_event(destination="UNKNOWN_AE")
        results = list(handle_move(event, mock_dicomweb_client, DESTINATIONS))
        assert results[0][0] == FAILURE

    def test_yields_destination_and_count(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = _sample_instance_json()
        # Need valid DICOM bytes for dcmread.
        mock_dicomweb_client.retrieve_instance.return_value = _minimal_dicom_bytes()

        results = list(handle_move(_make_move_event(), mock_dicomweb_client, DESTINATIONS))

        # First yield: (address, port)
        assert results[0] == ("192.168.1.100", 11112)
        # Second yield: count
        assert results[1] == 1
        # Third yield: (PENDING, dataset)
        assert results[2][0] == PENDING

    def test_cancelled(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = _sample_instance_json()
        event = _make_move_event(is_cancelled=True)

        results = list(handle_move(event, mock_dicomweb_client, DESTINATIONS))

        # Should have: (addr, port), count, then (CANCEL, None)
        assert results[0] == ("192.168.1.100", 11112)
        assert results[1] == 1
        assert results[2][0] == CANCEL

    def test_wado_error(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = _sample_instance_json()
        mock_dicomweb_client.retrieve_instance.side_effect = WadoError("fail")

        results = list(handle_move(_make_move_event(), mock_dicomweb_client, DESTINATIONS))

        assert results[2][0] == FAILURE

    def test_zero_instances(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = []

        results = list(handle_move(_make_move_event(), mock_dicomweb_client, DESTINATIONS))

        assert results[0] == ("192.168.1.100", 11112)
        assert results[1] == 0


def _minimal_dicom_bytes() -> bytes:
    """Build minimal valid DICOM Part 10 bytes for testing."""
    from io import BytesIO

    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid

    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
    file_meta.MediaStorageSOPInstanceUID = generate_uid()
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian

    ds = Dataset()
    ds.file_meta = file_meta
    ds.is_little_endian = True
    ds.is_implicit_VR = False
    ds.PatientID = "TEST"
    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
    ds.SOPInstanceUID = file_meta.MediaStorageSOPInstanceUID

    buf = BytesIO()
    ds.save_as(buf, enforce_file_format=True)
    return buf.getvalue()
