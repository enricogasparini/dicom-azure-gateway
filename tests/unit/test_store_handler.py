"""Tests for C-STORE SCP handler."""

from __future__ import annotations

from unittest.mock import MagicMock

from dicom_gateway.dicomweb.client import StowResponse
from dicom_gateway.dicomweb.errors import StowError
from dicom_gateway.mapping.status import FAILURE, SUCCESS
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
    event.request.DataSet.getvalue.return_value = dataset_bytes
    event.context.transfer_syntax = transfer_syntax
    return event


class TestHandleStore:
    def test_success(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.store.return_value = StowResponse(status_code=200)
        result = handle_store(_make_store_event(), mock_dicomweb_client)
        assert result == SUCCESS
        mock_dicomweb_client.store.assert_called_once()

    def test_sends_part10_bytes(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.store.return_value = StowResponse(status_code=200)
        handle_store(_make_store_event(), mock_dicomweb_client)

        sent_bytes = mock_dicomweb_client.store.call_args[0][0]
        # Verify DICOM Part 10 preamble + DICM prefix.
        assert sent_bytes[:128] == b"\x00" * 128
        assert sent_bytes[128:132] == b"DICM"

    def test_stow_error(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.store.side_effect = StowError("fail", status_code=500)
        result = handle_store(_make_store_event(), mock_dicomweb_client)
        assert result == FAILURE

    def test_empty_dataset(self, mock_dicomweb_client: MagicMock) -> None:
        event = _make_store_event(dataset_bytes=b"")
        result = handle_store(event, mock_dicomweb_client)
        assert result == FAILURE
        mock_dicomweb_client.store.assert_not_called()

    def test_unexpected_exception(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.store.side_effect = RuntimeError("boom")
        result = handle_store(_make_store_event(), mock_dicomweb_client)
        assert result == FAILURE
