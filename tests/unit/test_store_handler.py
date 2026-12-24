"""Tests for C-STORE SCP handler."""

from __future__ import annotations

from collections.abc import Sequence
from io import BytesIO
from unittest.mock import MagicMock

import pytest

from dicom_gateway.dicomweb.client import StowResponse
from dicom_gateway.dicomweb.errors import StowError
from dicom_gateway.mapping.status import FAILURE, OUT_OF_RESOURCES, SUCCESS
from dicom_gateway.scp.store import handle_store


def _make_store_event(
    sop_class_uid: str = "1.2.840.10008.5.1.4.1.1.2",
    sop_instance_uid: str = "1.2.3.4.5",
    transfer_syntax: str = "1.2.840.10008.1.2.1",
    dataset_bytes: bytes = b"\x00" * 50,
) -> MagicMock:
    event = MagicMock()
    event.request.AffectedSOPClassUID = sop_class_uid
    event.request.AffectedSOPInstanceUID = sop_instance_uid
    event.request.DataSet = BytesIO(dataset_bytes)
    event.context.transfer_syntax = transfer_syntax
    return event


class TestHandleStore:
    def test_success(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.store.return_value = StowResponse(status_code=200)
        result = handle_store(_make_store_event(), mock_dicomweb_client)
        assert result == SUCCESS
        mock_dicomweb_client.store.assert_called_once()
        assert mock_dicomweb_client.store.call_args[0][1] == "1.2.3.4.5"

    def test_sends_part10_bytes(self, mock_dicomweb_client: MagicMock) -> None:
        sent: list[bytes] = []

        def store(parts: Sequence[bytes | memoryview], uid: str) -> StowResponse:
            sent.append(b"".join(parts))
            return StowResponse(status_code=200)

        mock_dicomweb_client.store.side_effect = store
        handle_store(_make_store_event(), mock_dicomweb_client)

        (sent_bytes,) = sent
        # Verify DICOM Part 10 preamble + DICM prefix.
        assert sent_bytes[:128] == b"\x00" * 128
        assert sent_bytes[128:132] == b"DICM"

    def test_stow_error(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.store.side_effect = StowError("fail", status_code=400)
        result = handle_store(_make_store_event(), mock_dicomweb_client)
        assert result == FAILURE

    def test_temporary_stow_error(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.store.side_effect = StowError("fail", status_code=503)
        result = handle_store(_make_store_event(), mock_dicomweb_client)
        assert result == OUT_OF_RESOURCES

    def test_empty_dataset(self, mock_dicomweb_client: MagicMock) -> None:
        event = _make_store_event(dataset_bytes=b"")
        result = handle_store(event, mock_dicomweb_client)
        assert result == FAILURE
        mock_dicomweb_client.store.assert_not_called()

    def test_unexpected_exception(
        self, mock_dicomweb_client: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        patient_id = "SYNTH-42"
        mock_dicomweb_client.store.side_effect = RuntimeError(f"boom {patient_id}")
        result = handle_store(_make_store_event(), mock_dicomweb_client)
        assert result == FAILURE
        assert "Unexpected error storing 1.2.3.4.5: RuntimeError" in caplog.text
        assert patient_id not in caplog.text
