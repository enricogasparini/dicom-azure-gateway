"""Tests for DIMSE C-FIND to QIDO-RS query parameter mapping."""

from __future__ import annotations

from pydicom.dataset import Dataset

from dicom_gateway.mapping.query import (
    determine_query_level,
    identifier_to_qido_params,
    qido_params_for_level,
)


class TestDetermineQueryLevel:
    def test_study_level(self) -> None:
        ds = Dataset()
        ds.QueryRetrieveLevel = "STUDY"
        assert determine_query_level(ds) == "STUDY"

    def test_series_level(self) -> None:
        ds = Dataset()
        ds.QueryRetrieveLevel = "SERIES"
        assert determine_query_level(ds) == "SERIES"

    def test_image_level(self) -> None:
        ds = Dataset()
        ds.QueryRetrieveLevel = "IMAGE"
        assert determine_query_level(ds) == "IMAGE"

    def test_default_when_missing(self) -> None:
        ds = Dataset()
        assert determine_query_level(ds) == "STUDY"

    def test_strips_whitespace(self) -> None:
        ds = Dataset()
        ds.QueryRetrieveLevel = "  series  "
        assert determine_query_level(ds) == "SERIES"

    def test_case_insensitive(self) -> None:
        ds = Dataset()
        ds.QueryRetrieveLevel = "study"
        assert determine_query_level(ds) == "STUDY"


class TestIdentifierToQidoParams:
    def test_patient_id(self) -> None:
        ds = Dataset()
        ds.PatientID = "TEST-001"
        result = identifier_to_qido_params(ds)
        assert result == {"PatientID": "TEST-001"}

    def test_multiple_params(self) -> None:
        ds = Dataset()
        ds.PatientID = "TEST-001"
        ds.StudyDate = "20260101"
        ds.Modality = "CT"
        result = identifier_to_qido_params(ds)
        assert result == {
            "PatientID": "TEST-001",
            "StudyDate": "20260101",
            "Modality": "CT",
        }

    def test_empty_values_excluded(self) -> None:
        ds = Dataset()
        ds.PatientID = ""
        ds.StudyDate = "20260101"
        result = identifier_to_qido_params(ds)
        assert result == {"StudyDate": "20260101"}

    def test_none_values_excluded(self) -> None:
        ds = Dataset()
        ds.PatientID = None
        result = identifier_to_qido_params(ds)
        assert result == {}

    def test_unknown_keyword_ignored(self) -> None:
        ds = Dataset()
        ds.PatientID = "TEST-001"
        ds.StudyDescription = "Brain CT"  # not in searchable keywords
        result = identifier_to_qido_params(ds)
        assert result == {"PatientID": "TEST-001"}

    def test_empty_dataset(self) -> None:
        ds = Dataset()
        assert identifier_to_qido_params(ds) == {}

    def test_series_level_params(self) -> None:
        ds = Dataset()
        ds.SeriesInstanceUID = "1.2.3.4"
        ds.SeriesNumber = "3"
        result = identifier_to_qido_params(ds)
        assert result == {
            "SeriesInstanceUID": "1.2.3.4",
            "SeriesNumber": "3",
        }

    def test_instance_level_params(self) -> None:
        ds = Dataset()
        ds.SOPInstanceUID = "1.2.3.4.5"
        ds.InstanceNumber = "1"
        result = identifier_to_qido_params(ds)
        assert result == {
            "SOPInstanceUID": "1.2.3.4.5",
            "InstanceNumber": "1",
        }


class TestQidoParamsForLevel:
    def test_study_level(self) -> None:
        ds = Dataset()
        ds.QueryRetrieveLevel = "STUDY"
        ds.PatientID = "TEST-001"
        ds.StudyInstanceUID = "1.2.3"

        level, params, study_uid, series_uid = qido_params_for_level(ds)

        assert level == "STUDY"
        assert params == {"PatientID": "TEST-001"}
        assert study_uid == "1.2.3"
        assert series_uid is None

    def test_series_level(self) -> None:
        ds = Dataset()
        ds.QueryRetrieveLevel = "SERIES"
        ds.StudyInstanceUID = "1.2.3"
        ds.SeriesInstanceUID = "4.5.6"
        ds.Modality = "CT"

        level, params, study_uid, series_uid = qido_params_for_level(ds)

        assert level == "SERIES"
        assert params == {"Modality": "CT"}
        assert study_uid == "1.2.3"
        assert series_uid == "4.5.6"
