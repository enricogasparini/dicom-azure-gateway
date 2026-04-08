"""Tests for the Azure DICOMWeb client."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest
import respx

from dicom_gateway.config import GatewayConfig
from dicom_gateway.dicomweb.azure_client import AzureDICOMWebClient
from dicom_gateway.dicomweb.errors import QidoError, StowError, WadoError

BASE_URL = "https://test.dicom.azurehealthcareapis.com"
API_BASE = f"{BASE_URL}/v2"


@pytest.fixture
def config() -> GatewayConfig:
    return GatewayConfig(dicomweb_base_url=BASE_URL)


@pytest.fixture
def client(config: GatewayConfig) -> AzureDICOMWebClient:
    with patch("dicom_gateway.dicomweb.auth.DefaultAzureCredential") as mock_cred_cls:
        mock_cred = MagicMock()
        mock_token = MagicMock()
        mock_token.token = "fake-token"
        mock_token.expires_on = 9999999999.0
        mock_cred.get_token.return_value = mock_token
        mock_cred_cls.return_value = mock_cred
        c = AzureDICOMWebClient(config)
    return c


class TestPing:
    @respx.mock
    def test_ping_success(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(200, json=[]))
        assert client.ping() is True

    @respx.mock
    def test_ping_server_error(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(500))
        assert client.ping() is False

    @respx.mock
    def test_ping_connection_error(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(side_effect=httpx.ConnectError("refused"))
        assert client.ping() is False


class TestStore:
    @respx.mock
    def test_store_success(self, client: AzureDICOMWebClient) -> None:
        respx.post(f"{API_BASE}/studies").mock(return_value=httpx.Response(200, json={}))
        result = client.store(b"\x00" * 100)
        assert result.status_code == 200

    @respx.mock
    def test_store_conflict(self, client: AzureDICOMWebClient) -> None:
        respx.post(f"{API_BASE}/studies").mock(return_value=httpx.Response(409, json={}))
        with pytest.raises(StowError) as exc_info:
            client.store(b"\x00" * 100)
        assert exc_info.value.status_code == 409

    @respx.mock
    def test_store_transport_error(self, client: AzureDICOMWebClient) -> None:
        respx.post(f"{API_BASE}/studies").mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(StowError, match="transport error"):
            client.store(b"\x00" * 100)


class TestSearchStudies:
    @respx.mock
    def test_search_studies(self, client: AzureDICOMWebClient) -> None:
        studies = [{"0020000D": {"vr": "UI", "Value": ["1.2.3"]}}]
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(200, json=studies))
        result = client.search_studies({"PatientID": "TEST"})
        assert len(result) == 1

    @respx.mock
    def test_search_studies_empty(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(204))
        assert client.search_studies() == []

    @respx.mock
    def test_search_studies_error(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(400, json={}))
        with pytest.raises(QidoError):
            client.search_studies()


class TestSearchSeries:
    @respx.mock
    def test_search_series(self, client: AzureDICOMWebClient) -> None:
        series = [{"0020000E": {"vr": "UI", "Value": ["1.2.3.4"]}}]
        respx.get(f"{API_BASE}/studies/1.2.3/series").mock(
            return_value=httpx.Response(200, json=series)
        )
        result = client.search_series("1.2.3")
        assert len(result) == 1


class TestSearchInstances:
    @respx.mock
    def test_search_instances_by_study_and_series(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies/1.2.3/series/4.5.6/instances").mock(
            return_value=httpx.Response(200, json=[])
        )
        result = client.search_instances("1.2.3", "4.5.6")
        assert result == []

    @respx.mock
    def test_search_instances_by_study(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies/1.2.3/instances").mock(
            return_value=httpx.Response(200, json=[])
        )
        result = client.search_instances(study_uid="1.2.3")
        assert result == []

    @respx.mock
    def test_search_instances_all(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/instances").mock(return_value=httpx.Response(200, json=[]))
        result = client.search_instances()
        assert result == []


class TestRetrieveInstance:
    @respx.mock
    def test_retrieve_success(self, client: AzureDICOMWebClient) -> None:
        dicom_bytes = b"\x00DICOM_DATA"
        respx.get(f"{API_BASE}/studies/1.2.3/series/4.5.6/instances/7.8.9").mock(
            return_value=httpx.Response(200, content=dicom_bytes)
        )
        result = client.retrieve_instance("1.2.3", "4.5.6", "7.8.9")
        assert result == dicom_bytes

    @respx.mock
    def test_retrieve_not_found(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies/1.2.3/series/4.5.6/instances/7.8.9").mock(
            return_value=httpx.Response(404)
        )
        with pytest.raises(WadoError) as exc_info:
            client.retrieve_instance("1.2.3", "4.5.6", "7.8.9")
        assert exc_info.value.status_code == 404


class TestClose:
    def test_close(self, client: AzureDICOMWebClient) -> None:
        client.close()  # should not raise
