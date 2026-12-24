"""C-STORE SCP handler — forward DICOM instances to DICOMWeb via STOW-RS."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from dicom_gateway.dicomweb.errors import DICOMWebError
from dicom_gateway.mapping.status import FAILURE, OUT_OF_RESOURCES, SUCCESS
from dicom_gateway.scp.errors import log_unexpected_error

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)


def handle_store(event: Event, client: DICOMWebClient) -> int:
    """Handle EVT_C_STORE: forward the instance to DICOMWeb via STOW-RS.

    Sends the encoded dataset from the buffer that received it, because an
    instance can be large and each copy needs that much memory again.
    """
    sop_instance_uid = getattr(event.request, "AffectedSOPInstanceUID", "unknown")

    try:
        with event.request.DataSet.getbuffer() as dataset:  # type: ignore[union-attr]
            if not dataset:
                logger.warning(
                    "Empty dataset received for %s",
                    sop_instance_uid,
                    extra={"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
                )
                return FAILURE

            # The dataset follows a header, which makes a DICOM Part 10 file.
            response = client.store((_part10_header(event), dataset), str(sop_instance_uid))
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
        if response.warning_reason is not None:
            logger.warning(
                "Azure stored %s with warning %d, so a search may not find it by every attribute",
                sop_instance_uid,
                response.warning_reason,
                extra={"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
            )
        return SUCCESS

    except DICOMWebError as exc:
        logger.exception(
            "STOW-RS failed for %s",
            sop_instance_uid,
            extra={"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
        )
        # Many senders try again after 0xA700, but treat 0xC000 as final.
        return OUT_OF_RESOURCES if exc.temporary else FAILURE
    except Exception as exc:
        log_unexpected_error(
            logger,
            f"Unexpected error storing {sop_instance_uid}",
            exc,
            {"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
        )
        return FAILURE


def _part10_header(event: Event) -> bytes:
    """Build the part of a DICOM Part 10 file that comes before the dataset."""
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
    return buffer.getvalue()
