"""Azure Health Data Services DICOMWeb client implementation."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from typing import Any

import httpx

from dicom_gateway.config import GatewayConfig
from dicom_gateway.dicomweb.auth import AzureTokenProvider
from dicom_gateway.dicomweb.client import StowResponse
from dicom_gateway.dicomweb.errors import DICOMWebError, QidoError, StowError, WadoError
from dicom_gateway.mapping.query import is_valid_uid

logger = logging.getLogger(__name__)

# STOW-RS failure reason: an instance with the same Study, Series and SOP Instance
# UIDs is already stored. A 409 can carry other reasons, which are real failures.
_REASON_ALREADY_STORED = 45070

# Largest page the DICOM service accepts for a QIDO-RS search.
_QIDO_PAGE_SIZE = 200

# Stop a search after this many pages in a row with nothing new.
_MAX_PAGES_WITHOUT_NEWS = 3

# Study, Series and SOP Instance UID: together they identify a QIDO-RS result.
_UID_TAGS = ("0020000D", "0020000E", "00080018")

# Send an instance in pieces of this size, so that no layer copies all of it.
_UPLOAD_CHUNK_BYTES = 1024 * 1024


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

    def _send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        params: dict[str, str] | None = None,
        content: Iterator[bytes] | None = None,
    ) -> httpx.Response:
        """Send a request with an access token.

        Does not try again after a 401. The credential and the managed identity
        service keep a token until it expires, so a retry would send the same one.
        """
        token = self._token_provider.get_token()
        return self._client.request(
            method,
            url,
            headers={**headers, "Authorization": f"Bearer {token}"},
            params=params,
            content=content,
        )

    def ping(self) -> bool:
        """Check connectivity to the DICOMWeb endpoint."""
        try:
            resp = self._send(
                "GET",
                f"{self._base_url}/studies",
                {"Accept": "application/dicom+json"},
                params={"limit": "1"},
            )
            return resp.status_code < 500
        except Exception:
            logger.exception("DICOMWeb ping failed")
            return False

    def store(self, parts: Sequence[bytes | memoryview], sop_instance_uid: str) -> StowResponse:
        """STOW-RS: store a single DICOM instance."""
        try:
            resp = self._send(
                "POST",
                f"{self._base_url}/studies",
                {
                    "Content-Type": "application/dicom",
                    "Accept": "application/dicom+json",
                    # Without this, httpx would use chunked encoding.
                    "Content-Length": str(sum(len(part) for part in parts)),
                },
                content=_chunks(parts),
            )
            if resp.status_code != 409:
                resp.raise_for_status()
            warning = _check_stored(resp, sop_instance_uid)
            return StowResponse(status_code=resp.status_code, warning_reason=warning)
        except httpx.HTTPStatusError as exc:
            raise StowError(
                f"STOW-RS failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from exc
        except httpx.HTTPError as exc:
            raise StowError(f"STOW-RS transport error: {exc}", temporary=True) from exc

    def search_studies(
        self, query_params: dict[str, str] | None = None
    ) -> Iterator[dict[str, Any]]:
        """QIDO-RS: search for studies."""
        return self._qido_search(f"{self._base_url}/studies", query_params)

    def search_series(
        self,
        study_uid: str | None = None,
        query_params: dict[str, str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """QIDO-RS: search for series."""
        path = f"studies/{_checked_uid(study_uid)}/series" if study_uid else "series"
        return self._qido_search(f"{self._base_url}/{path}", query_params)

    def search_instances(
        self,
        study_uid: str | None = None,
        series_uid: str | None = None,
        query_params: dict[str, str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """QIDO-RS: search for instances."""
        url = self._base_url
        if study_uid:
            url += f"/studies/{_checked_uid(study_uid)}"
            if series_uid:
                url += f"/series/{_checked_uid(series_uid)}"
        url += "/instances"
        return self._qido_search(url, query_params)

    def retrieve_instance(self, study_uid: str, series_uid: str, instance_uid: str) -> bytes:
        """WADO-RS: retrieve a single DICOM instance as bytes."""
        study, series, instance = map(_checked_uid, (study_uid, series_uid, instance_uid))
        try:
            resp = self._send(
                "GET",
                f"{self._base_url}/studies/{study}/series/{series}/instances/{instance}",
                {"Accept": "application/dicom; transfer-syntax=*"},
            )
            resp.raise_for_status()
            return resp.content
        # "from None": the httpx error text holds the URL, and so the UIDs.
        except httpx.HTTPStatusError as exc:
            raise WadoError(
                f"WADO-RS failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from None
        except httpx.HTTPError as exc:
            raise WadoError(f"WADO-RS transport error: {_describe(exc)}") from None

    def _qido_search(
        self, url: str, query_params: dict[str, str] | None
    ) -> Iterator[dict[str, Any]]:
        """Run a QIDO-RS search, fetching each page only when the caller reaches it.

        The data can change between requests. The service returns the newest
        match first, so an arrival moves the rest down, and a deletion moves
        them up past a point already read. Each page therefore starts at the
        last result of the page before. If a page holds no result already
        seen, matches may have been missed, and the search raises an error
        rather than ending as if complete.
        """
        seen: set[tuple[str, ...]] = set()
        offset = 0
        overlaps = False
        pages_without_news = 0
        while page := self._qido_page(url, query_params, offset):
            keys = [_result_key(result) for result in page]
            if overlaps:
                if seen.isdisjoint(keys):
                    break
                if len(page) == 1:
                    return  # only the overlap is left, so this is the end

            new = 0
            for key, result in zip(keys, page, strict=True):
                if key not in seen:
                    seen.add(key)
                    new += 1
                    yield result

            # Arrivals can fill a page with results already seen, and later pages
            # then move on. If they never do, the service is ignoring the offset.
            # That is still a complete answer if it fits within one page.
            pages_without_news = 0 if new else pages_without_news + 1
            if pages_without_news == _MAX_PAGES_WITHOUT_NEWS:
                if len(page) < _QIDO_PAGE_SIZE:
                    return
                break

            # A page of one result cannot overlap and still move on.
            overlaps = len(page) > 1
            offset += len(page) - 1 if overlaps else 1
        else:
            if not overlaps:
                return
        raise QidoError(f"QIDO-RS search incomplete: results changed at offset {offset}")

    def _qido_page(
        self, url: str, query_params: dict[str, str] | None, offset: int
    ) -> list[dict[str, Any]]:
        """Fetch one page of a QIDO-RS search; empty when there are no more results."""
        try:
            resp = self._send(
                "GET",
                url,
                {"Accept": "application/dicom+json"},
                params={
                    **(query_params or {}),
                    "limit": str(_QIDO_PAGE_SIZE),
                    "offset": str(offset),
                },
            )
            resp.raise_for_status()
            if resp.status_code == 204:
                return []
            return _results(resp)
        # "from None": the httpx error text holds the URL, and so the query values.
        except httpx.HTTPStatusError as exc:
            raise QidoError(
                f"QIDO-RS failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from None
        except httpx.HTTPError as exc:
            raise QidoError(f"QIDO-RS transport error: {_describe(exc)}") from None

    def close(self) -> None:
        """Release HTTP client and credential resources."""
        self._client.close()
        self._token_provider.close()


def _chunks(parts: Sequence[bytes | memoryview]) -> Iterator[bytes]:
    """Yield the content of buffers in small pieces."""
    for part in parts:
        for start in range(0, len(part), _UPLOAD_CHUNK_BYTES):
            yield bytes(part[start : start + _UPLOAD_CHUNK_BYTES])


def _checked_uid(uid: str) -> str:
    """Return a UID that is safe in a URL path, or raise."""
    if not is_valid_uid(uid):
        raise DICOMWebError("A UID is not valid, so the gateway did not send the request")
    return uid


def _describe(exc: httpx.HTTPError) -> str:
    """Describe a transport error without exposing the request URL."""
    name = type(exc).__name__
    if isinstance(exc, httpx.NetworkError | httpx.TimeoutException):
        return f"{name}: {exc}"  # text from the socket layer, which never sees the URL
    return name


def _results(resp: httpx.Response) -> list[dict[str, Any]]:
    """Return the results in a QIDO-RS response, or raise if it does not hold a list.

    Azure answers 204 for no matches. Anything else without a list came from
    another service, such as a proxy, and does not say that nothing matches.
    """
    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, list):
        raise QidoError(f"QIDO-RS failed: {resp.status_code} (the response is not a list)")
    return body


def _result_key(result: dict[str, Any]) -> tuple[str, ...]:
    """Identify a QIDO-RS result by its UIDs."""
    if not any(tag in result for tag in _UID_TAGS):
        raise QidoError("QIDO-RS search incomplete: a result has no UID")
    return tuple(str(result.get(tag)) for tag in _UID_TAGS)


def _check_stored(resp: httpx.Response, sop_instance_uid: str) -> int | None:
    """Raise unless the response proves that Azure holds the instance.

    A 2xx must name the instance in ReferencedSOPSequence, the list of stored
    instances. A 409 must say that Azure already holds it.

    Returns the warning reason, if Azure stored the instance with a warning. The
    service answers 202 for that, and lists the instance as stored.
    """
    status = resp.status_code
    if status == 204:
        raise StowError("STOW-RS failed: 204 (Azure received no content)", status_code=status)

    try:
        body = resp.json()
    except ValueError:
        body = None
    failed = _items(body, "00081198")

    if status != 409 and not failed:
        stored = _items(body, "00081199")
        if [_value(item, "00081155") for item in stored] != [sop_instance_uid]:
            raise StowError(
                f"STOW-RS failed: {status} (the response does not name the instance as stored)",
                status_code=status,
            )
        warning = _value(stored[0], "00081196")
        return warning if isinstance(warning, int) else None

    # Each request holds one instance, so more than one entry proves nothing.
    reason = _value(failed[0], "00081197") if len(failed) == 1 else None
    if status == 409 and reason == _REASON_ALREADY_STORED:
        if _value(failed[0], "00081155") in (None, sop_instance_uid):
            return None
        raise StowError("STOW-RS failed: 409 (names another instance)", status_code=status)
    detail = reason if isinstance(reason, int) else "unreadable"
    raise StowError(f"STOW-RS failed: {status} (failure reason: {detail})", status_code=status)


def _items(body: Any, tag: str) -> list[Any]:
    """Return the items of a sequence in a DICOM+JSON object, if it has any."""
    try:
        items = body[tag]["Value"]
    except (KeyError, TypeError):
        return []
    return items if isinstance(items, list) else [items]


def _value(item: Any, tag: str) -> Any:
    """Return the only value of an attribute in a DICOM+JSON object, or None."""
    values = _items(item, tag)
    return values[0] if len(values) == 1 else None
