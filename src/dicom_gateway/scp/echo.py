"""C-ECHO SCP handler — verification / connectivity check."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from dicom_gateway.mapping.status import FAILURE, SUCCESS

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)


def handle_echo(event: Event, client: DICOMWebClient) -> int:
    """Handle EVT_C_ECHO: verify DICOMWeb backend connectivity.

    Returns DICOM success if the DICOMWeb endpoint is reachable,
    failure otherwise.
    """
    calling_ae = getattr(event.assoc.requestor, "ae_title", b"UNKNOWN")
    if isinstance(calling_ae, bytes):
        calling_ae = calling_ae.decode(errors="replace").strip()

    reachable = client.ping()
    status = SUCCESS if reachable else FAILURE

    logger.info(
        "C-ECHO from %s — backend %s",
        calling_ae,
        "reachable" if reachable else "unreachable",
        extra={"operation": "C-ECHO", "calling_ae": calling_ae},
    )

    return status
