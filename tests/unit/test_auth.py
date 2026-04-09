"""Tests for the Azure token provider."""

from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

import pytest

from dicom_gateway.dicomweb.auth import AzureTokenProvider
from dicom_gateway.dicomweb.errors import AuthenticationError


class TestAzureTokenProvider:
    @patch("dicom_gateway.dicomweb.auth.DefaultAzureCredential")
    def test_get_token(self, mock_cred_cls: MagicMock) -> None:
        mock_token = MagicMock()
        mock_token.token = "test-token-123"
        mock_token.expires_on = time.time() + 3600
        mock_cred_cls.return_value.get_token.return_value = mock_token

        provider = AzureTokenProvider("https://dicom.healthcareapis.azure.com")
        token = provider.get_token()

        assert token == "test-token-123"
        mock_cred_cls.return_value.get_token.assert_called_once_with(
            "https://dicom.healthcareapis.azure.com/.default"
        )

    @patch("dicom_gateway.dicomweb.auth.DefaultAzureCredential")
    def test_caches_token(self, mock_cred_cls: MagicMock) -> None:
        mock_token = MagicMock()
        mock_token.token = "cached-token"
        mock_token.expires_on = time.time() + 3600
        mock_cred_cls.return_value.get_token.return_value = mock_token

        provider = AzureTokenProvider("https://dicom.healthcareapis.azure.com")
        token1 = provider.get_token()
        token2 = provider.get_token()

        assert token1 == token2
        # Should only call get_token once — second call uses cache.
        mock_cred_cls.return_value.get_token.assert_called_once()

    @patch("dicom_gateway.dicomweb.auth.DefaultAzureCredential")
    def test_authentication_error(self, mock_cred_cls: MagicMock) -> None:
        mock_cred_cls.return_value.get_token.side_effect = Exception("no creds")

        provider = AzureTokenProvider("https://dicom.healthcareapis.azure.com")
        with pytest.raises(AuthenticationError, match="Failed to obtain"):
            provider.get_token()

    @patch("dicom_gateway.dicomweb.auth.DefaultAzureCredential")
    def test_close(self, mock_cred_cls: MagicMock) -> None:
        provider = AzureTokenProvider("https://dicom.healthcareapis.azure.com")
        provider.close()
        mock_cred_cls.return_value.close.assert_called_once()
