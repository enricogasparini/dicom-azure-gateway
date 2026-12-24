"""Map between HTTP status codes and DICOM status codes."""

from __future__ import annotations

# DICOM status codes used in gateway responses.
SUCCESS = 0x0000
PENDING = 0xFF00
CANCEL = 0xFE00
FAILURE = 0xC000
SOP_CLASS_NOT_SUPPORTED = 0x0122
UNABLE_TO_PROCESS = 0xC001
# A condition that can pass, so the client can try again.
OUT_OF_RESOURCES = 0xA700
# "Identifier does not match SOP Class": the gateway cannot run the request as asked.
IDENTIFIER_REFUSED = 0xA900
# C-MOVE "Unable to calculate number of matches" (DICOM PS3.4, Table C.4-2).
MOVE_MATCHES_UNKNOWN = 0xA701


def http_to_dicom_find_status(http_status: int) -> int:
    """Map an HTTP status code from QIDO-RS to a C-FIND DICOM status."""
    if 200 <= http_status < 300:
        return SUCCESS
    return FAILURE


def http_to_dicom_move_status(http_status: int) -> int:
    """Map an HTTP status code from WADO-RS to a C-MOVE sub-op status."""
    if 200 <= http_status < 300:
        return SUCCESS
    return FAILURE
