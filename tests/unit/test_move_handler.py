"""Tests for C-MOVE SCP handler."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, PropertyMock

import pytest
from pydicom.dataset import Dataset
from pynetdicom.sop_class import PatientRootQueryRetrieveInformationModelMove

from dicom_gateway.dicomweb.errors import QidoError, WadoError
from dicom_gateway.mapping.status import CANCEL, FAILURE, MOVE_MATCHES_UNKNOWN, PENDING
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
    identifier.QueryRetrieveLevel = "PATIENT"
    identifier.PatientID = patient_id

    event = MagicMock()
    event.request.AffectedSOPClassUID = PatientRootQueryRetrieveInformationModelMove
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
            "00080016": {"vr": "UI", "Value": ["1.2.840.10008.5.1.4.1.1.2"]},
            "00100020": {"vr": "LO", "Value": ["TEST-001"]},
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

        # First yield: (address, port, association options)
        assert results[0][:2] == ("192.168.1.100", 11112)
        contexts = results[0][2]["contexts"]
        assert [cx.abstract_syntax for cx in contexts] == ["1.2.840.10008.5.1.4.1.1.2"]
        # Second yield: count
        assert results[1] == 1
        # Third yield: (PENDING, dataset)
        assert results[2][0] == PENDING

    def test_cancelled(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = _sample_instance_json()
        event = _make_move_event(is_cancelled=True)

        results = list(handle_move(event, mock_dicomweb_client, DESTINATIONS))

        # Should have: (addr, port), count, then (CANCEL, None)
        assert results[0][:2] == ("192.168.1.100", 11112)
        assert results[1] == 1
        assert results[2][0] == CANCEL

    def test_cancelled_during_discovery_stops_search(self, mock_dicomweb_client: MagicMock) -> None:
        found = 0

        def pages() -> Iterator[dict[str, object]]:
            nonlocal found
            while found < 1000:
                found += 1
                yield _sample_instance_json()[0]

        mock_dicomweb_client.search_instances.return_value = pages()
        event = _make_move_event()
        type(event).is_cancelled = PropertyMock(side_effect=[False, False, True, False])

        results = list(handle_move(event, mock_dicomweb_client, DESTINATIONS))

        assert results[1:] == [3, (CANCEL, None)]
        assert found == 3
        mock_dicomweb_client.retrieve_instance.assert_not_called()

    def test_cancelled_with_every_match_left_out(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = _sample_instance_json()
        event = _make_move_event(patient_id="test-001", is_cancelled=True)

        results = list(handle_move(event, mock_dicomweb_client, DESTINATIONS))

        # A count of 0 would make pynetdicom answer Success and ignore the cancellation.
        assert results == [("192.168.1.100", 11112), 1, (CANCEL, None)]

    def test_search_error(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.side_effect = QidoError("fail")

        results = list(handle_move(_make_move_event(), mock_dicomweb_client, DESTINATIONS))

        # A count of 0 would make pynetdicom answer Success and ignore the status.
        assert results == [("192.168.1.100", 11112), 1, (MOVE_MATCHES_UNKNOWN, None)]

    def test_wado_error(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = _sample_instance_json()
        mock_dicomweb_client.retrieve_instance.side_effect = WadoError("fail")

        results = list(handle_move(_make_move_event(), mock_dicomweb_client, DESTINATIONS))

        assert results[2][0] == FAILURE

    def test_undecodable_instance_is_logged_without_its_text(
        self, mock_dicomweb_client: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        mock_dicomweb_client.search_instances.return_value = _sample_instance_json()
        mock_dicomweb_client.retrieve_instance.return_value = b"garbage ZZSECRET"

        results = list(handle_move(_make_move_event(), mock_dicomweb_client, DESTINATIONS))

        assert results[-1] == (FAILURE, None)
        assert "Failed to retrieve instance for C-MOVE (1 of 1): InvalidDicomError" in caplog.text
        assert "ZZSECRET" not in caplog.text

    def test_zero_instances(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_instances.return_value = []

        results = list(handle_move(_make_move_event(), mock_dicomweb_client, DESTINATIONS))

        assert results[0][:2] == ("192.168.1.100", 11112)
        assert results[1] == 0


def _minimal_dicom_bytes() -> bytes:
    """Build minimal valid DICOM Part 10 bytes for testing."""
    from io import BytesIO

    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian

    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
    file_meta.MediaStorageSOPInstanceUID = "7.8.9"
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
