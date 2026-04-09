"""Azure Health Data Services DICOMWeb client implementation."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from dicom_gateway.config import GatewayConfig
from dicom_gateway.dicomweb.auth import AzureTokenProvider
from dicom_gateway.dicomweb.client import StowResponse
from dicom_gateway.dicomweb.errors import QidoError, StowError, WadoError

logger = logging.getLogger(__name__)


class AzureDICOMWebClient:
    """DICOMWeb client for Azure Health Data Services DICOM service.

    Thread-safe: uses ``httpx.Client`` which is safe for concurrent use.
    """

    def __init__(self, config: GatewayConfig) -> None:
        base = config.dicomweb_base_url.rstrip("/")
        self._base_url = f"{base}/{config.dicomweb_api_version}"
        self._token_provider = AzureTokenProvider(config.azure_token_audience)
        self._client = httpx.Client(
            timeout=config.http_timeout,
            transport=httpx.HTTPTransport(retries=config.http_max_retries),
        )

    def _auth_headers(self) -> dict[str, str]:
        token = self._token_provider.get_token()
        return {"Authorization": f"Bearer {token}"}

    def ping(self) -> bool:
        """Check connectivity to the DICOMWeb endpoint."""
        try:
            resp = self._client.get(
                f"{self._base_url}/studies",
                headers={
                    **self._auth_headers(),
                    "Accept": "application/dicom+json",
                },
                params={"limit": "1"},
            )
            return resp.status_code < 500
        except Exception:
            logger.exception("DICOMWeb ping failed")
            return False

    def store(self, dicom_bytes: bytes) -> StowResponse:
        """STOW-RS: store a single DICOM instance."""
        try:
            resp = self._client.post(
                f"{self._base_url}/studies",
                headers={
                    **self._auth_headers(),
                    "Content-Type": "application/dicom",
                    "Accept": "application/dicom+json",
                },
                content=dicom_bytes,
            )
            # 409 Conflict means the instance already exists — treat as success.
            if resp.status_code != 409:
                resp.raise_for_status()
            return StowResponse(status_code=resp.status_code)
        except httpx.HTTPStatusError as exc:
            raise StowError(
                f"STOW-RS failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from exc
        except httpx.HTTPError as exc:
            raise StowError(f"STOW-RS transport error: {exc}") from exc

    def search_studies(self, query_params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """QIDO-RS: search for studies."""
        return self._qido_search(f"{self._base_url}/studies", query_params)

    def search_series(
        self,
        study_uid: str,
        query_params: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """QIDO-RS: search for series within a study."""
        return self._qido_search(f"{self._base_url}/studies/{study_uid}/series", query_params)

    def search_instances(
        self,
        study_uid: str | None = None,
        series_uid: str | None = None,
        query_params: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """QIDO-RS: search for instances."""
        if study_uid and series_uid:
            url = f"{self._base_url}/studies/{study_uid}/series/{series_uid}/instances"
        elif study_uid:
            url = f"{self._base_url}/studies/{study_uid}/instances"
        else:
            url = f"{self._base_url}/instances"
        return self._qido_search(url, query_params)

    def retrieve_instance(self, study_uid: str, series_uid: str, instance_uid: str) -> bytes:
        """WADO-RS: retrieve a single DICOM instance as bytes."""
        url = f"{self._base_url}/studies/{study_uid}/series/{series_uid}/instances/{instance_uid}"
        try:
            resp = self._client.get(
                url,
                headers={
                    **self._auth_headers(),
                    "Accept": "application/dicom; transfer-syntax=*",
                },
            )
            resp.raise_for_status()
            return resp.content
        except httpx.HTTPStatusError as exc:
            raise WadoError(
                f"WADO-RS failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from exc
        except httpx.HTTPError as exc:
            raise WadoError(f"WADO-RS transport error: {exc}") from exc

    def _qido_search(self, url: str, query_params: dict[str, str] | None) -> list[dict[str, Any]]:
        """Execute a QIDO-RS search request."""
        try:
            resp = self._client.get(
                url,
                headers={
                    **self._auth_headers(),
                    "Accept": "application/dicom+json",
                },
                params=query_params or {},
            )
            resp.raise_for_status()
            if resp.status_code == 204:
                return []
            return resp.json()  # type: ignore[no-any-return]
        except httpx.HTTPStatusError as exc:
            raise QidoError(
                f"QIDO-RS failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from exc
        except httpx.HTTPError as exc:
            raise QidoError(f"QIDO-RS transport error: {exc}") from exc

    def close(self) -> None:
        """Release HTTP client and credential resources."""
        self._client.close()
        self._token_provider.close()
