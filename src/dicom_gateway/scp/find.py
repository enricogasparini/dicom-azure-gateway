"""C-FIND SCP handler — translate DIMSE queries to QIDO-RS."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import TYPE_CHECKING

from pydicom.dataset import Dataset

from dicom_gateway.dicomweb.errors import DICOMWebError
from dicom_gateway.mapping.query import qido_params_for_level
from dicom_gateway.mapping.response import qido_json_to_identifier
from dicom_gateway.mapping.status import CANCEL, FAILURE, PENDING

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)


def handle_find(event: Event, client: DICOMWebClient) -> Iterator[tuple[int, Dataset | None]]:
    """Handle EVT_C_FIND: translate to QIDO-RS and stream results.

    Yields (status, identifier) tuples. Pending results use 0xFF00,
    final success uses 0x0000.
    """
    identifier = event.identifier

    try:
        level, params, study_uid, series_uid = qido_params_for_level(identifier)

        logger.info(
            "C-FIND at %s level with %d params",
            level,
            len(params),
            extra={"operation": "C-FIND", "query_level": level},
        )

        results = _execute_qido(client, level, params, study_uid, series_uid)

        for result_json in results:
            if event.is_cancelled:
                yield (CANCEL, None)
                return

            response_ds = qido_json_to_identifier(result_json, identifier)
            yield (PENDING, response_ds)

    except DICOMWebError:
        logger.exception("QIDO-RS query failed", extra={"operation": "C-FIND"})
        yield (FAILURE, None)
        return
    except Exception:
        logger.exception("Unexpected error in C-FIND", extra={"operation": "C-FIND"})
        yield (FAILURE, None)
        return


def _execute_qido(
    client: DICOMWebClient,
    level: str,
    params: dict[str, str],
    study_uid: str | None,
    series_uid: str | None,
) -> list[dict[str, object]]:
    """Execute the appropriate QIDO-RS search based on query level."""
    if level == "STUDY":
        if study_uid:
            params["StudyInstanceUID"] = study_uid
        return client.search_studies(params)

    if level == "SERIES":
        if study_uid:
            return client.search_series(study_uid, params)
        return client.search_studies(params)

    # IMAGE / INSTANCE level
    return client.search_instances(study_uid, series_uid, params)
