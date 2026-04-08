"""Tests for C-FIND SCP handler."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, PropertyMock

from pydicom.dataset import Dataset

from dicom_gateway.dicomweb.errors import QidoError
from dicom_gateway.mapping.status import CANCEL, FAILURE, PENDING
from dicom_gateway.scp.find import handle_find


def _make_find_event(
    level: str = "STUDY",
    patient_id: str = "TEST-001",
    is_cancelled: bool = False,
) -> MagicMock:
    identifier = Dataset()
    identifier.QueryRetrieveLevel = level
    if patient_id:
        identifier.PatientID = patient_id
    identifier.PatientName = ""
    identifier.StudyDate = ""

    event = MagicMock()
    event.identifier = identifier
    type(event).is_cancelled = PropertyMock(return_value=is_cancelled)
    return event


class TestHandleFind:
    def test_no_results(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_studies.return_value = []
        results = list(handle_find(_make_find_event(), mock_dicomweb_client))
        # Should only have implicit success (empty generator).
        assert results == []

    def test_single_result(
        self,
        mock_dicomweb_client: MagicMock,
        sample_qido_response: list[dict[str, Any]],
    ) -> None:
        mock_dicomweb_client.search_studies.return_value = sample_qido_response
        results = list(handle_find(_make_find_event(), mock_dicomweb_client))

        assert len(results) == 1
        status, ds = results[0]
        assert status == PENDING
        assert ds is not None
        assert ds.PatientID == "TEST-001"

    def test_cancelled(
        self,
        mock_dicomweb_client: MagicMock,
        sample_qido_response: list[dict[str, Any]],
    ) -> None:
        mock_dicomweb_client.search_studies.return_value = sample_qido_response
        event = _make_find_event(is_cancelled=True)
        results = list(handle_find(event, mock_dicomweb_client))

        assert len(results) == 1
        assert results[0][0] == CANCEL

    def test_qido_error(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.search_studies.side_effect = QidoError("fail")
        results = list(handle_find(_make_find_event(), mock_dicomweb_client))

        assert len(results) == 1
        assert results[0][0] == FAILURE

    def test_series_level(self, mock_dicomweb_client: MagicMock) -> None:
        event = _make_find_event(level="SERIES")
        event.identifier.StudyInstanceUID = "1.2.3"
        mock_dicomweb_client.search_series.return_value = []

        list(handle_find(event, mock_dicomweb_client))
        mock_dicomweb_client.search_series.assert_called_once()

    def test_image_level(self, mock_dicomweb_client: MagicMock) -> None:
        event = _make_find_event(level="IMAGE")
        event.identifier.StudyInstanceUID = "1.2.3"
        event.identifier.SeriesInstanceUID = "4.5.6"
        mock_dicomweb_client.search_instances.return_value = []

        list(handle_find(event, mock_dicomweb_client))
        mock_dicomweb_client.search_instances.assert_called_once()
