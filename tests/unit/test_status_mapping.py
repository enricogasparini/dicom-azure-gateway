"""Tests for HTTP-to-DICOM status code mapping."""

from __future__ import annotations

from dicom_gateway.mapping.status import (
    FAILURE,
    SUCCESS,
    http_to_dicom_find_status,
    http_to_dicom_move_status,
)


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
