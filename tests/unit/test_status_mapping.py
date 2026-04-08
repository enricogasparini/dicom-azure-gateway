"""Tests for HTTP-to-DICOM status code mapping."""

from __future__ import annotations

from dicom_gateway.mapping.status import (
    FAILURE,
    OUT_OF_RESOURCES,
    SUCCESS,
    http_to_dicom_find_status,
    http_to_dicom_move_status,
    http_to_dicom_store_status,
)


class TestHttpToDicomStoreStatus:
    def test_200_success(self) -> None:
        assert http_to_dicom_store_status(200) == SUCCESS

    def test_202_accepted(self) -> None:
        assert http_to_dicom_store_status(202) == SUCCESS

    def test_409_conflict_treated_as_success(self) -> None:
        assert http_to_dicom_store_status(409) == SUCCESS

    def test_503_out_of_resources(self) -> None:
        assert http_to_dicom_store_status(503) == OUT_OF_RESOURCES

    def test_400_failure(self) -> None:
        assert http_to_dicom_store_status(400) == FAILURE

    def test_500_failure(self) -> None:
        assert http_to_dicom_store_status(500) == FAILURE


class TestHttpToDicomFindStatus:
    def test_200_success(self) -> None:
        assert http_to_dicom_find_status(200) == SUCCESS

    def test_204_success(self) -> None:
        assert http_to_dicom_find_status(204) == SUCCESS

    def test_400_failure(self) -> None:
        assert http_to_dicom_find_status(400) == FAILURE


class TestHttpToDicomMoveStatus:
    def test_200_success(self) -> None:
        assert http_to_dicom_move_status(200) == SUCCESS

    def test_404_failure(self) -> None:
        assert http_to_dicom_move_status(404) == FAILURE
