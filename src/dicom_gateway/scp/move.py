"""C-MOVE SCP handler — retrieve via WADO-RS and forward to destination."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from io import BytesIO
from typing import TYPE_CHECKING

from pydicom import dcmread
from pydicom.dataset import Dataset

from dicom_gateway.dicomweb.errors import DICOMWebError
from dicom_gateway.mapping.query import identifier_to_qido_params
from dicom_gateway.mapping.status import CANCEL, FAILURE, PENDING

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)


def handle_move(
    event: Event,
    client: DICOMWebClient,
    move_destinations: dict[str, tuple[str, int]],
) -> Iterator[tuple[str, int] | int | tuple[int, Dataset | None]]:
    """Handle EVT_C_MOVE: discover instances via QIDO-RS, retrieve via WADO-RS.

    Yields in the order pynetdicom expects:
    1. (address, port) of the destination
    2. Number of instances to send
    3. For each instance: (status, dataset) tuples
    """
    dest_ae: str | bytes | None = event.move_destination
    if isinstance(dest_ae, bytes):
        dest_ae = dest_ae.decode(errors="replace")
    if dest_ae is None:
        dest_ae = ""
    dest_ae = dest_ae.strip()

    if dest_ae not in move_destinations:
        logger.warning(
            "Unknown C-MOVE destination: %s",
            dest_ae,
            extra={"operation": "C-MOVE", "move_destination": dest_ae},
        )
        yield (FAILURE, None)
        return

    addr, port = move_destinations[dest_ae]
    yield (addr, port)

    # Discover instances via QIDO-RS.
    try:
        params = identifier_to_qido_params(event.identifier)
        instances = client.search_instances(query_params=params)
    except DICOMWebError:
        logger.exception(
            "QIDO-RS discovery for C-MOVE failed",
            extra={"operation": "C-MOVE"},
        )
        yield 0  # zero instances
        return

    yield len(instances)

    logger.info(
        "C-MOVE to %s — %d instances to retrieve",
        dest_ae,
        len(instances),
        extra={
            "operation": "C-MOVE",
            "move_destination": dest_ae,
            "instance_count": len(instances),
        },
    )

    for inst_json in instances:
        if event.is_cancelled:
            yield (CANCEL, None)
            return

        try:
            study_uid = _extract_uid(inst_json, "0020000D")
            series_uid = _extract_uid(inst_json, "0020000E")
            instance_uid = _extract_uid(inst_json, "00080018")

            dicom_bytes = client.retrieve_instance(study_uid, series_uid, instance_uid)
            ds = dcmread(BytesIO(dicom_bytes))
            yield (PENDING, ds)

        except (DICOMWebError, KeyError):
            logger.exception(
                "Failed to retrieve instance for C-MOVE",
                extra={"operation": "C-MOVE"},
            )
            yield (FAILURE, None)


def _extract_uid(result: dict[str, object], tag_hex: str) -> str:
    """Extract a UID value from a DICOM+JSON object."""
    entry = result[tag_hex]
    if isinstance(entry, dict):
        values = entry.get("Value", [])
        if values:
            return str(values[0])
    msg = f"Missing UID for tag {tag_hex}"
    raise KeyError(msg)
