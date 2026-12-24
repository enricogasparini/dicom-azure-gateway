"""Tests for the mapping of DIMSE identifiers to QIDO-RS filters."""

from __future__ import annotations

import pytest
from pydicom.dataset import Dataset

from dicom_gateway.mapping.query import (
    IdentifierError,
    find_filters,
    is_valid_uid,
    move_filters,
    query_level,
)


def _identifier(**keys: object) -> Dataset:
    ds = Dataset()
    for keyword, value in keys.items():
        setattr(ds, keyword, value)
    return ds


class TestQueryLevel:
    @pytest.mark.parametrize(
        ("value", "level"),
        [("STUDY", "STUDY"), ("SERIES", "SERIES"), ("IMAGE", "IMAGE"), ("  series  ", "SERIES")],
    )
    def test_known_level(self, value: str, level: str) -> None:
        assert query_level(_identifier(QueryRetrieveLevel=value)) == level

    def test_default_applies_only_when_missing(self) -> None:
        assert query_level(Dataset(), default="STUDY") == "STUDY"
        with pytest.raises(IdentifierError):
            query_level(_identifier(QueryRetrieveLevel="OTHER"), default="STUDY")

    def test_missing_without_default(self) -> None:
        with pytest.raises(IdentifierError, match="QueryRetrieveLevel"):
            query_level(Dataset())


class TestIsValidUid:
    @pytest.mark.parametrize("uid", ["1.2.3", "1", "1.2.0123", "a-b.1", "1" * 64])
    def test_valid(self, uid: str) -> None:
        assert is_valid_uid(uid)

    @pytest.mark.parametrize(
        "uid", ["", ".", "..", "../1", "1/2", "1.2,3", "1.*", "1?", "1 2", "1%2F", "1\n", "1" * 65]
    )
    def test_invalid(self, uid: str) -> None:
        assert not is_valid_uid(uid)


class TestFindFilters:
    def test_values_become_filters(self) -> None:
        query = _identifier(PatientID="TEST-001 ", StudyDate="20260101", Modality="CT")
        assert find_filters(query, "SERIES") == [
            {"PatientID": "TEST-001", "StudyDate": "20260101", "Modality": "CT"}
        ]

    def test_empty_values_are_not_filters(self) -> None:
        query = _identifier(PatientID="", PatientName=None, AccessionNumber="*")
        assert find_filters(query, "STUDY") == [{}]

    @pytest.mark.parametrize("date", ["20260101", "20260101-", "-20260101", "20260101-20260102"])
    def test_date_ranges(self, date: str) -> None:
        assert find_filters(_identifier(StudyDate=date), "STUDY") == [{"StudyDate": date}]

    def test_uid_list_becomes_one_search_each(self) -> None:
        query = _identifier(PatientID="A", StudyInstanceUID=["1.2", "1.3", "1.2"])
        assert find_filters(query, "STUDY") == [
            {"PatientID": "A", "StudyInstanceUID": "1.2"},
            {"PatientID": "A", "StudyInstanceUID": "1.3"},
        ]

    def test_error_names_the_attribute_but_not_the_value(self) -> None:
        with pytest.raises(IdentifierError, match="PatientSex") as error:
            find_filters(_identifier(PatientSex="SECRET"), "STUDY")
        assert "SECRET" not in str(error.value)

    def test_private_attribute_with_a_value_is_refused(self) -> None:
        query = Dataset()
        query.private_block(0x0009, "ACME", create=True).add_new(1, "LO", "x")
        with pytest.raises(IdentifierError, match=r"0009,1001"):
            find_filters(query, "STUDY")


class TestMoveFilters:
    def test_unique_keys_of_each_level(self) -> None:
        query = _identifier(
            QueryRetrieveLevel="SERIES", StudyInstanceUID="1.2", SeriesInstanceUID="1.2.3"
        )
        assert move_filters(query, patient_root=False) == (
            "SERIES",
            [{"StudyInstanceUID": "1.2", "SeriesInstanceUID": "1.2.3"}],
        )

    def test_patient_root_needs_the_patient_id(self) -> None:
        query = _identifier(QueryRetrieveLevel="STUDY", StudyInstanceUID="1.2")
        with pytest.raises(IdentifierError, match="PatientID"):
            move_filters(query, patient_root=True)
