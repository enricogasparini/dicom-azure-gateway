"""Tests for QIDO-RS JSON response to pydicom Dataset mapping."""

from __future__ import annotations

from typing import Any

from pydicom.dataset import Dataset

from dicom_gateway.mapping.response import (
    qido_json_to_dataset,
    qido_json_to_identifier,
)


class TestQidoJsonToDataset:
    def test_basic_attributes(self, sample_qido_response: list[dict[str, Any]]) -> None:
        ds = qido_json_to_dataset(sample_qido_response[0])
        assert ds.PatientID == "TEST-001"
        assert ds.StudyDate == "20260101"
        assert ds.StudyInstanceUID == "1.2.3.4.5.6.7.8.9"
        assert ds.AccessionNumber == "ACC001"
        assert str(ds.Modality) == "CT"

    def test_patient_name(self, sample_qido_response: list[dict[str, Any]]) -> None:
        ds = qido_json_to_dataset(sample_qido_response[0])
        assert str(ds.PatientName) == "Test^Patient"

    def test_empty_values(self) -> None:
        result: dict[str, Any] = {
            "00100020": {"vr": "LO", "Value": []},
            "00080020": {"vr": "DA"},
        }
        ds = qido_json_to_dataset(result)
        assert ds.PatientID == ""
        assert ds.StudyDate == ""

    def test_unknown_tag(self) -> None:
        result: dict[str, Any] = {
            "7FE00010": {"vr": "OW", "Value": ["data"]},
        }
        ds = qido_json_to_dataset(result)
        assert (0x7FE0, 0x0010) in ds

    def test_invalid_tag_skipped(self) -> None:
        result: dict[str, Any] = {
            "ZZZZ": {"vr": "CS", "Value": ["bad"]},
        }
        ds = qido_json_to_dataset(result)
        assert len(ds) == 0


class TestQidoJsonToIdentifier:
    def test_filters_to_requested_attributes(
        self, sample_qido_response: list[dict[str, Any]]
    ) -> None:
        request_id = Dataset()
        request_id.QueryRetrieveLevel = "STUDY"
        request_id.PatientID = ""
        request_id.StudyDate = ""

        ds = qido_json_to_identifier(sample_qido_response[0], request_id)

        assert ds.PatientID == "TEST-001"
        assert ds.StudyDate == "20260101"
        assert "Modality" not in ds
        assert "StudyInstanceUID" not in ds

    def test_absent_attribute_returns_empty(self) -> None:
        result: dict[str, Any] = {
            "00100020": {"vr": "LO", "Value": ["TEST-001"]},
        }
        request_id = Dataset()
        request_id.QueryRetrieveLevel = "STUDY"
        request_id.PatientID = ""
        request_id.PatientBirthDate = ""

        ds = qido_json_to_identifier(result, request_id)

        assert ds.PatientID == "TEST-001"
        assert ds.PatientBirthDate == ""
