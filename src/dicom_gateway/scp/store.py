"""C-STORE SCP handler — forward DICOM instances to DICOMWeb via STOW-RS."""

from __future__ import annotations

import logging
import zlib
from io import BytesIO
from typing import TYPE_CHECKING

from pydicom.filereader import read_dataset
from pydicom.uid import UID

from dicom_gateway.dicomweb.errors import DICOMWebError
from dicom_gateway.mapping.status import DATASET_MISMATCH, FAILURE, OUT_OF_RESOURCES, SUCCESS
from dicom_gateway.scp.errors import log_unexpected_error

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)

_SOP_CLASS_UID_TAG = 0x00080016

# How much of a deflated dataset to expand. The SOP class is among its first attributes.
_DEFLATED_START_BYTES = 64 * 1024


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

            requested = str(event.request.AffectedSOPClassUID)
            found = _dataset_sop_class(event)
            # Azure refuses a dataset without a SOP class, and gives the reason.
            if found and found != requested:
                logger.warning(
                    "Refused %s: the request gives SOP class %s, but the dataset has %s",
                    sop_instance_uid,
                    requested,
                    # Any other text in the dataset could hold patient data.
                    found if UID(found).is_valid else "a value that is not a UID",
                    extra={"operation": "C-STORE", "sop_instance_uid": sop_instance_uid},
                )
                return DATASET_MISMATCH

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


def _dataset_sop_class(event: Event) -> str:
    """Return the SOP class UID in the dataset, or an empty string if it has none.

    Reads only the start of the dataset, because an instance can be large.
    """
    syntax = UID(event.context.transfer_syntax)
    encoded: BytesIO = event.request.DataSet  # type: ignore[union-attr,assignment]
    encoded.seek(0)
    if syntax.is_deflated:
        start = encoded.read(_DEFLATED_START_BYTES)
        inflated = zlib.decompressobj(-zlib.MAX_WBITS).decompress(start, _DEFLATED_START_BYTES)
        encoded = BytesIO(inflated)
    dataset = read_dataset(
        encoded,
        syntax.is_implicit_VR,
        syntax.is_little_endian,
        stop_when=lambda tag, vr, length: tag > _SOP_CLASS_UID_TAG,
    )
    return str(dataset.get("SOPClassUID") or "").strip(" \0")


def _part10_header(event: Event) -> bytes:
    """Build the part of a DICOM Part 10 file that comes before the dataset."""
    from pydicom.dataset import FileMetaDataset
    from pydicom.filewriter import write_file_meta_info

    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = UID(event.request.AffectedSOPClassUID)  # type: ignore[arg-type]
    file_meta.MediaStorageSOPInstanceUID = UID(event.request.AffectedSOPInstanceUID)  # type: ignore[union-attr,arg-type]
    file_meta.TransferSyntaxUID = UID(event.context.transfer_syntax)

    buffer = BytesIO()
    # 128-byte preamble + DICM prefix.
    buffer.write(b"\x00" * 128 + b"DICM")
    write_file_meta_info(buffer, file_meta)  # type: ignore[arg-type]
    return buffer.getvalue()
