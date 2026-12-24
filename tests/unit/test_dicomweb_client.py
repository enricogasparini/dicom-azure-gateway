"""Tests for the Azure DICOMWeb client."""

from __future__ import annotations

import random
import traceback
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
import respx

from dicom_gateway.config import GatewayConfig
from dicom_gateway.dicomweb.azure_client import AzureDICOMWebClient
from dicom_gateway.dicomweb.errors import DICOMWebError, QidoError, StowError, WadoError

BASE_URL = "https://test.dicom.azurehealthcareapis.com"
API_BASE = f"{BASE_URL}/v2"

SOP_UID = "1.2.3.4.5"

# Synthetic identifiers, held here so that a traceback's source lines never show them.
PATIENT_QUERY = {"PatientID": "SYNTH-42", "PatientName": "Synth^Name"}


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


def _failed_sop_body(*reasons: int, uid: str = SOP_UID) -> dict[str, Any]:
    """STOW-RS response body listing one failed instance per reason code."""
    return {
        "00081198": {
            "vr": "SQ",
            "Value": [
                {
                    "00081150": {"vr": "UI", "Value": ["1.2.840.10008.5.1.4.1.1.2"]},
                    "00081155": {"vr": "UI", "Value": [uid]},
                    "00081197": {"vr": "US", "Value": [reason]},
                }
                for reason in reasons
            ],
        }
    }


def _stored_body(warning: int | None = None) -> dict[str, Any]:
    """STOW-RS response body for a stored instance, as Microsoft's examples show it."""
    item: dict[str, Any] = {
        "00081150": {"vr": "UI", "Value": ["1.2.840.10008.5.1.4.1.1.2"]},
        "00081155": {"vr": "UI", "Value": [SOP_UID]},
    }
    if warning is not None:
        item["00081196"] = {"vr": "US", "Value": [warning]}
        item["00741048"] = {
            "vr": "SQ",
            "Value": [{"00000902": {"vr": "LO", "Value": ["DICOM100: (0008,0020)"]}}],
        }
    return {"00081199": {"vr": "SQ", "Value": [item]}}


def _studies(start: int, count: int) -> list[dict[str, Any]]:
    return [{"0020000D": {"vr": "UI", "Value": [f"1.2.{n}"]}} for n in range(start, start + count)]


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
        respx.post(f"{API_BASE}/studies").mock(
            return_value=httpx.Response(200, json=_stored_body())
        )
        result = client.store([b"\x00" * 100], SOP_UID)
        assert result.status_code == 200

    @respx.mock
    def test_store_already_stored_is_success(self, client: AzureDICOMWebClient) -> None:
        respx.post(f"{API_BASE}/studies").mock(
            return_value=httpx.Response(409, json=_failed_sop_body(45070))
        )
        result = client.store([b"\x00" * 100], SOP_UID)
        assert result.status_code == 409

    @respx.mock
    @pytest.mark.parametrize("reason", [272, 43264, 43265, 45071, 45073, 45074])
    def test_store_conflict_for_other_reason_fails(
        self, client: AzureDICOMWebClient, reason: int
    ) -> None:
        respx.post(f"{API_BASE}/studies").mock(
            return_value=httpx.Response(409, json=_failed_sop_body(reason))
        )
        with pytest.raises(StowError, match=str(reason)) as exc_info:
            client.store([b"\x00" * 100], SOP_UID)
        assert exc_info.value.status_code == 409

    @respx.mock
    @pytest.mark.parametrize(
        "content",
        [
            b"",
            b"not json",
            b"\xff\xfe",
            b"[]",
            b"{}",
            b'{"00081198": {"vr": "SQ"}}',
            b'{"00081198": {"vr": "SQ", "Value": []}}',
            b'{"00081198": {"vr": "SQ", "Value": [{}]}}',
            b'{"00081198": {"vr": "SQ", "Value": [{"00081197": {"vr": "US", "Value": []}}]}}',
            b'{"00081198": {"vr": "SQ", "Value": [{"00081197": {"vr": "US", "Value": ["x"]}}]}}',
        ],
    )
    def test_store_conflict_without_proof_fails(
        self, client: AzureDICOMWebClient, content: bytes
    ) -> None:
        respx.post(f"{API_BASE}/studies").mock(return_value=httpx.Response(409, content=content))
        with pytest.raises(StowError, match="409") as exc_info:
            client.store([b"\x00" * 100], SOP_UID)
        assert exc_info.value.status_code == 409

    @respx.mock
    def test_store_conflict_with_mixed_reasons_fails(self, client: AzureDICOMWebClient) -> None:
        respx.post(f"{API_BASE}/studies").mock(
            return_value=httpx.Response(409, json=_failed_sop_body(45070, 43264))
        )
        with pytest.raises(StowError):
            client.store([b"\x00" * 100], SOP_UID)

    @respx.mock
    def test_store_conflict_for_another_instance_fails(self, client: AzureDICOMWebClient) -> None:
        body = _failed_sop_body(45070, uid="9.9")
        respx.post(f"{API_BASE}/studies").mock(return_value=httpx.Response(409, json=body))
        with pytest.raises(StowError, match="another instance"):
            client.store([b"\x00" * 100], SOP_UID)

    @respx.mock
    def test_store_already_stored_without_uid_is_success(self, client: AzureDICOMWebClient) -> None:
        body = _failed_sop_body(45070)
        del body["00081198"]["Value"][0]["00081155"]
        respx.post(f"{API_BASE}/studies").mock(return_value=httpx.Response(409, json=body))
        assert client.store([b"\x00" * 100], SOP_UID).status_code == 409

    @respx.mock
    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(204),
            httpx.Response(202, json=_failed_sop_body(43264)),
            httpx.Response(200, json=_failed_sop_body(272)),
            httpx.Response(200, json={**_stored_body(), **_failed_sop_body(272)}),
            httpx.Response(200),
        ],
        ids=["204 no content", "202 failed", "200 failed", "stored and failed", "empty"],
    )
    def test_store_success_status_without_storing_fails(
        self, client: AzureDICOMWebClient, response: httpx.Response
    ) -> None:
        respx.post(f"{API_BASE}/studies").mock(return_value=response)
        with pytest.raises(StowError, match=str(response.status_code)):
            client.store([b"\x00" * 100], SOP_UID)

    @respx.mock
    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(202, json=_stored_body(warning=1)),
            httpx.Response(202, json=_stored_body(warning=45063)),
            httpx.Response(200, json=_stored_body()),
            httpx.Response(200, json={**_stored_body(), "00081198": {"vr": "SQ"}}),
            httpx.Response(200, json={**_stored_body(), "00081198": {"vr": "SQ", "Value": []}}),
        ],
    )
    def test_store_every_documented_success_is_accepted(
        self, client: AzureDICOMWebClient, response: httpx.Response
    ) -> None:
        respx.post(f"{API_BASE}/studies").mock(return_value=response)
        assert client.store([b"\x00" * 100], SOP_UID).status_code == response.status_code

    @respx.mock
    def test_store_transport_error(self, client: AzureDICOMWebClient) -> None:
        respx.post(f"{API_BASE}/studies").mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(StowError, match="transport error"):
            client.store([b"\x00" * 100], SOP_UID)


class TestSearchStudies:
    @respx.mock
    def test_search_studies(self, client: AzureDICOMWebClient) -> None:
        studies = [{"0020000D": {"vr": "UI", "Value": ["1.2.3"]}}]
        respx.get(f"{API_BASE}/studies").mock(
            side_effect=[httpx.Response(200, json=studies), httpx.Response(204)]
        )
        result = list(client.search_studies({"PatientID": "TEST"}))
        assert len(result) == 1

    @respx.mock
    def test_search_studies_empty(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(204))
        assert list(client.search_studies()) == []

    @respx.mock
    @pytest.mark.parametrize("body", ["{}", "null", "0", '""', "false", '{"a": 1}', "", "<html>"])
    def test_search_answer_that_is_not_a_list_is_an_error(
        self, client: AzureDICOMWebClient, body: str
    ) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(200, text=body))
        with pytest.raises(QidoError, match=r"200 .*is not a list"):
            list(client.search_studies())

    @respx.mock
    def test_search_studies_error(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(400, json={}))
        with pytest.raises(QidoError):
            list(client.search_studies())

    @respx.mock
    def test_search_error_does_not_expose_query_values(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(400))
        with pytest.raises(QidoError, match="400") as exc_info:
            list(client.search_studies(PATIENT_QUERY))
        logged = "".join(traceback.format_exception(exc_info.value))
        for value in ("SYNTH-42", "Synth"):
            assert value not in logged

    @respx.mock
    def test_search_transport_error_does_not_expose_query_values(
        self, client: AzureDICOMWebClient
    ) -> None:
        respx.get(f"{API_BASE}/studies").mock(
            side_effect=httpx.UnsupportedProtocol(f"bad URL for {PATIENT_QUERY}")
        )
        with pytest.raises(QidoError, match="UnsupportedProtocol") as exc_info:
            list(client.search_studies(PATIENT_QUERY))
        logged = "".join(traceback.format_exception(exc_info.value))
        assert PATIENT_QUERY["PatientID"] not in logged

    @respx.mock
    def test_search_connection_error_keeps_the_cause(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(QidoError, match="ConnectError: refused"):
            list(client.search_studies())


class FakeSearch:
    """A simulated search service, newest match first, whose data can change between requests."""

    def __init__(
        self,
        count: int,
        *,
        change: Callable[[int, list[int]], list[int]] | None = None,
        page_cap: int = 200,
        ignore_offset: bool = False,
    ) -> None:
        self.rows = list(range(count))
        self.requests: list[dict[str, str]] = []
        self._change = change
        self._page_cap = page_cap
        self._ignore_offset = ignore_offset

    def __call__(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        self.requests.append(params)
        if self._change and len(self.requests) > 1:
            self.rows = self._change(len(self.requests), self.rows)
        start = 0 if self._ignore_offset else int(params["offset"])
        page = self.rows[start : start + min(int(params["limit"]), self._page_cap)]
        if not page:
            return httpx.Response(204)
        return httpx.Response(
            200, json=[{"0020000D": {"vr": "UI", "Value": [f"1.2.{n}"]}} for n in page]
        )


def _insert(count: int, on_request: int = 2) -> Callable[[int, list[int]], list[int]]:
    """New matches arrive at the top, just before the given request."""
    return lambda n, rows: [*range(9000, 9000 + count), *rows] if n == on_request else rows


def _delete(*removed: int, on_request: int = 2) -> Callable[[int, list[int]], list[int]]:
    """Matches disappear just before the given request."""
    return lambda n, rows: [r for r in rows if r not in removed] if n == on_request else rows


def _search(client: AzureDICOMWebClient, service: FakeSearch) -> tuple[list[int], bool]:
    """Run a search. Return the matches received, and whether it ended without an error."""
    found: list[int] = []
    with respx.mock:
        respx.get(f"{API_BASE}/studies").mock(side_effect=service)
        try:
            for result in client.search_studies({"PatientID": "TEST"}):
                found.append(int(result["0020000D"]["Value"][0].removeprefix("1.2.")))
        except QidoError as exc:
            assert "search incomplete" in str(exc)
            return found, False
    assert len(found) == len(set(found))
    return found, True


class TestSearchPaging:
    @pytest.mark.parametrize("count", [0, 1, 2, 199, 200, 201, 399, 400, 450])
    def test_returns_every_match_once(self, client: AzureDICOMWebClient, count: int) -> None:
        assert _search(client, FakeSearch(count)) == (list(range(count)), True)

    def test_pages_overlap_by_one_result(self, client: AzureDICOMWebClient) -> None:
        service = FakeSearch(250)
        _search(client, service)
        assert [(r["PatientID"], r["limit"], r["offset"]) for r in service.requests] == [
            ("TEST", "200", "0"),
            ("TEST", "200", "199"),
            ("TEST", "200", "249"),
        ]

    @pytest.mark.parametrize("arrivals", [1, 5, 150, 199])
    @pytest.mark.parametrize("count", [1, 2, 150, 200, 201, 450])
    def test_arrival_between_pages_loses_nothing(
        self, client: AzureDICOMWebClient, count: int, arrivals: int
    ) -> None:
        found, complete = _search(client, FakeSearch(count, change=_insert(arrivals)))
        assert complete
        assert set(range(count)) <= set(found)

    def test_page_of_only_new_matches_is_an_error(self, client: AzureDICOMWebClient) -> None:
        # Nothing on the page ties it to the page before, so matches could be missing.
        _, complete = _search(client, FakeSearch(2, change=_insert(250)))
        assert not complete

    def test_arrival_before_every_request_loses_nothing(self, client: AzureDICOMWebClient) -> None:
        service = FakeSearch(200, change=lambda n, rows: [9000 + n, *rows])
        found, complete = _search(client, service)
        assert complete
        assert set(range(200)) <= set(found)

    @pytest.mark.parametrize("removed", [(0,), (0, 1, 2), (199,), tuple(range(200))])
    def test_deletion_from_earlier_page_is_an_error(
        self, client: AzureDICOMWebClient, removed: tuple[int, ...]
    ) -> None:
        _, complete = _search(client, FakeSearch(450, change=_delete(*removed)))
        assert not complete

    def test_deletion_that_empties_the_next_page_is_an_error(
        self, client: AzureDICOMWebClient
    ) -> None:
        # 202 matches, three deleted: 200 and 201 still exist, but no page shows them.
        _, complete = _search(client, FakeSearch(202, change=_delete(0, 1, 2)))
        assert not complete

    def test_deletion_from_later_page_is_not_an_error(self, client: AzureDICOMWebClient) -> None:
        found, complete = _search(client, FakeSearch(450, change=_delete(300)))
        assert complete
        assert found == [n for n in range(450) if n != 300]

    def test_arrival_and_deletion_that_cancel_out_lose_nothing(
        self, client: AzureDICOMWebClient
    ) -> None:
        def change(n: int, rows: list[int]) -> list[int]:
            return [9000, 9001, *rows[2:]] if n == 2 else rows

        found, complete = _search(client, FakeSearch(450, change=change))
        assert complete
        assert set(range(450)) <= set(found)

    def test_random_changes_never_end_as_a_silent_partial_result(
        self, client: AzureDICOMWebClient
    ) -> None:
        rng = random.Random(42)  # noqa: S311 - test data, not a secret

        def change(n: int, rows: list[int]) -> list[int]:
            gone = set(rng.sample(rows, min(len(rows), rng.choice([0, 0, 1, 3]))))
            new = [10_000 * n + k for k in range(rng.choice([0, 0, 1, 4]))]
            return [*new, *(r for r in rows if r not in gone)]

        outcomes = set()
        for _ in range(300):
            count = rng.choice([1, 2, 5, 9, 10, 11, 20, 37])
            service = FakeSearch(count, change=change, page_cap=rng.choice([5, 10, 200]))
            found, complete = _search(client, service)
            outcomes.add(complete)
            if complete:
                assert {r for r in service.rows if r < count} <= set(found)
        assert outcomes == {True, False}

    @pytest.mark.parametrize("page_cap", [2, 100, 199])
    def test_service_with_smaller_pages(self, client: AzureDICOMWebClient, page_cap: int) -> None:
        assert _search(client, FakeSearch(450, page_cap=page_cap)) == (list(range(450)), True)

    @pytest.mark.parametrize(
        ("count", "complete"), [(1, True), (150, True), (200, False), (450, False)]
    )
    def test_service_that_ignores_offset(
        self, client: AzureDICOMWebClient, count: int, complete: bool
    ) -> None:
        service = FakeSearch(count, ignore_offset=True)
        assert _search(client, service) == (list(range(min(count, 200))), complete)
        assert len(service.requests) <= 5

    @respx.mock
    def test_same_instance_uid_in_two_studies_is_two_results(
        self, client: AzureDICOMWebClient
    ) -> None:
        page = [
            {
                "0020000D": {"vr": "UI", "Value": [study]},
                "0020000E": {"vr": "UI", "Value": ["4.5.6"]},
                "00080018": {"vr": "UI", "Value": ["7.8.9"]},
            }
            for study in ("1.2.3", "1.2.4")
        ]
        respx.get(f"{API_BASE}/instances").mock(
            side_effect=[httpx.Response(200, json=page), httpx.Response(200, json=page[1:])]
        )
        assert list(client.search_instances()) == page

    @respx.mock
    def test_result_without_uids_is_an_error(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies").mock(return_value=httpx.Response(200, json=[{}, {}]))
        with pytest.raises(QidoError, match="no UID"):
            list(client.search_studies())

    @respx.mock
    def test_next_page_is_fetched_only_when_needed(self, client: AzureDICOMWebClient) -> None:
        route = respx.get(f"{API_BASE}/studies").mock(
            return_value=httpx.Response(200, json=_studies(0, 200))
        )
        next(iter(client.search_studies()))
        assert route.call_count == 1


class TestSearchSeries:
    @respx.mock
    def test_search_series(self, client: AzureDICOMWebClient) -> None:
        series = [{"0020000E": {"vr": "UI", "Value": ["1.2.3.4"]}}]
        respx.get(f"{API_BASE}/studies/1.2.3/series").mock(
            side_effect=[httpx.Response(200, json=series), httpx.Response(204)]
        )
        result = list(client.search_series("1.2.3"))
        assert len(result) == 1


class TestSearchInstances:
    @respx.mock
    def test_search_instances_by_study_and_series(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies/1.2.3/series/4.5.6/instances").mock(
            return_value=httpx.Response(200, json=[])
        )
        result = list(client.search_instances("1.2.3", "4.5.6"))
        assert result == []

    @respx.mock
    def test_search_instances_by_study(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/studies/1.2.3/instances").mock(
            return_value=httpx.Response(200, json=[])
        )
        result = list(client.search_instances(study_uid="1.2.3"))
        assert result == []

    @respx.mock
    def test_search_instances_all(self, client: AzureDICOMWebClient) -> None:
        respx.get(f"{API_BASE}/instances").mock(return_value=httpx.Response(200, json=[]))
        result = list(client.search_instances())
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
        logged = "".join(traceback.format_exception(exc_info.value))
        assert "/instances/" not in logged  # the URL holds the UIDs of the query


class TestUidsInPaths:
    @pytest.mark.parametrize("uid", ["1.2/../1.3", "..", "1.2?x=1", "x/../../instances"])
    def test_unsafe_uid_sends_no_request(self, client: AzureDICOMWebClient, uid: str) -> None:
        with respx.mock:  # any request would raise another error
            for call in (
                lambda: client.search_series(uid),
                lambda: client.search_instances(uid),
                lambda: client.search_instances("1.2", uid),
                lambda: client.retrieve_instance("1.2", "1.3", uid),
            ):
                with pytest.raises(DICOMWebError, match="UID is not valid"):
                    call()


class TestClose:
    def test_close(self, client: AzureDICOMWebClient) -> None:
        client.close()  # should not raise
