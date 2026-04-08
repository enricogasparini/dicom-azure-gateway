"""Tests for C-ECHO SCP handler."""

from __future__ import annotations

from unittest.mock import MagicMock

from dicom_gateway.mapping.status import FAILURE, SUCCESS
from dicom_gateway.scp.echo import handle_echo


def _make_event(ae_title: str = "TEST_SCU") -> MagicMock:
    event = MagicMock()
    event.assoc.requestor.ae_title = ae_title.encode()
    return event


class TestHandleEcho:
    def test_success_when_backend_reachable(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.ping.return_value = True
        result = handle_echo(_make_event(), mock_dicomweb_client)
        assert result == SUCCESS

    def test_failure_when_backend_unreachable(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.ping.return_value = False
        result = handle_echo(_make_event(), mock_dicomweb_client)
        assert result == FAILURE

    def test_logs_calling_ae(self, mock_dicomweb_client: MagicMock) -> None:
        mock_dicomweb_client.ping.return_value = True
        result = handle_echo(_make_event("MY_PACS"), mock_dicomweb_client)
        assert result == SUCCESS

    def test_handles_string_ae_title(self, mock_dicomweb_client: MagicMock) -> None:
        event = MagicMock()
        event.assoc.requestor.ae_title = "STRING_AE"
        mock_dicomweb_client.ping.return_value = True
        result = handle_echo(event, mock_dicomweb_client)
        assert result == SUCCESS
