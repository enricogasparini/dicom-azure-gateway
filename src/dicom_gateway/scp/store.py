"""C-STORE SCP handler — forward DICOM instances to DICOMWeb via STOW-RS."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from dicom_gateway.dicomweb.errors import DICOMWebError
from dicom_gateway.mapping.status import FAILURE, SUCCESS

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)


def handle_store(event: Event, client: DICOMWebClient) -> int:
    """Handle EVT_C_STORE: forward the instance to DICOMWeb via STOW-RS.

    Uses the raw encoded bytes from the event to avoid unnecessary
    decode/re-encode overhead.
    """
    sop_instance_uid = getattr(event.request, "AffectedSOPInstanceUID", "unknown")

    try:
        # Get the raw DICOM bytes — avoids decoding the dataset.
        raw = event.request.DataSet.getvalue()  # type: ignore[union-attr]
        if not raw:
            logger.warning(
                "Empty dataset received for %s",
                sop_instance_uid,
                extra={"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
            )
            return FAILURE

        # Build a complete DICOM Part 10 bytestream with file meta.
        dicom_bytes = _build_part10_bytes(event, raw)

        response = client.store(dicom_bytes)
        logger.info(
            "STOW-RS completed for %s (HTTP %d)",
            sop_instance_uid,
            response.status_code,
            extra={
                "operation": "C-STORE",
                "sop_instance_uid": sop_instance_uid,
                "stow_status": response.status_code,
            },
        )
        return SUCCESS

    except DICOMWebError:
        logger.exception(
            "STOW-RS failed for %s",
            sop_instance_uid,
            extra={"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
        )
        return FAILURE
    except Exception:
        logger.exception(
            "Unexpected error storing %s",
            sop_instance_uid,
            extra={"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
        )
        return FAILURE


def _build_part10_bytes(event: Event, dataset_bytes: bytes) -> bytes:
    """Build DICOM Part 10 file bytes from event metadata and raw dataset."""
    from io import BytesIO

    from pydicom.dataset import FileMetaDataset
    from pydicom.filewriter import write_file_meta_info
    from pydicom.uid import UID

    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = UID(event.request.AffectedSOPClassUID)  # type: ignore[arg-type]
    file_meta.MediaStorageSOPInstanceUID = UID(event.request.AffectedSOPInstanceUID)  # type: ignore[union-attr,arg-type]
    file_meta.TransferSyntaxUID = UID(event.context.transfer_syntax)

    buffer = BytesIO()
    # 128-byte preamble + DICM prefix.
    buffer.write(b"\x00" * 128 + b"DICM")
    write_file_meta_info(buffer, file_meta)  # type: ignore[arg-type]
    buffer.write(dataset_bytes)
    return buffer.getvalue()
