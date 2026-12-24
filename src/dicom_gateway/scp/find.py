"""C-FIND SCP handler — translate DIMSE queries to QIDO-RS."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from pydicom.dataset import Dataset

from dicom_gateway.dicomweb.errors import DICOMWebError
from dicom_gateway.mapping.query import IdentifierError, find_filters, query_level
from dicom_gateway.mapping.response import qido_json_to_identifier
from dicom_gateway.mapping.status import CANCEL, FAILURE, IDENTIFIER_REFUSED, PENDING
from dicom_gateway.scp.errors import log_unexpected_error
from dicom_gateway.scp.results import is_in_scope

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)


def handle_find(event: Event, client: DICOMWebClient) -> Iterator[tuple[int, Dataset | None]]:
    """Handle EVT_C_FIND: translate to QIDO-RS and stream results.

    Yields (status, identifier) tuples. Pending results use 0xFF00,
    final success uses 0x0000. A key that Azure cannot filter on ends the query
    with 0xA900, because the results would be too broad without it.
    """
    try:
        identifier = event.identifier
        level = query_level(identifier, default="STUDY")
        filters = find_filters(identifier, level)

        logger.info(
            "C-FIND at %s level with %d filters",
            level,
            len(filters[0]),
            extra={"operation": "C-FIND", "query_level": level},
        )

        for params in filters:
            for result_json in _search(client, level, params):
                if event.is_cancelled:
                    yield (CANCEL, None)
                    return

                # Raises for the data of another patient, study, series or instance.
                # An ID that differs only in case stays, because the client can see it.
                is_in_scope(result_json, params)
                response_ds = qido_json_to_identifier(result_json, identifier, level)
                yield (PENDING, response_ds)

    except IdentifierError as exc:
        logger.warning("Refused a C-FIND: %s", exc, extra={"operation": "C-FIND"})
        yield (IDENTIFIER_REFUSED, None)
        return
    except DICOMWebError:
        logger.exception("QIDO-RS query failed", extra={"operation": "C-FIND"})
        yield (FAILURE, None)
        return
    except Exception as exc:
        log_unexpected_error(logger, "Unexpected error in C-FIND", exc, {"operation": "C-FIND"})
        yield (FAILURE, None)
        return


def _search(
    client: DICOMWebClient, level: str, params: dict[str, str]
) -> Iterable[dict[str, object]]:
    """Run the QIDO-RS search for a query level.

    Searches all studies, series or instances and gives any UIDs as filters.
    Azure accepts patient and study filters only in that form.
    """
    if level == "STUDY":
        return client.search_studies(params)
    if level == "SERIES":
        return client.search_series(query_params=params)
    return client.search_instances(query_params=params)
