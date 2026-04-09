"""Map between HTTP status codes and DICOM status codes."""

from __future__ import annotations

# DICOM status codes used in gateway responses.
SUCCESS = 0x0000
PENDING = 0xFF00
CANCEL = 0xFE00
FAILURE = 0xC000
SOP_CLASS_NOT_SUPPORTED = 0x0122
OUT_OF_RESOURCES = 0xA700
UNABLE_TO_PROCESS = 0xC001


def http_to_dicom_store_status(http_status: int) -> int:
    """Map an HTTP status code from STOW-RS to a C-STORE DICOM status."""
    if 200 <= http_status < 300:
        return SUCCESS
    if http_status == 409:
        # Conflict — instance already exists. Treat as success.
        return SUCCESS
    if http_status == 503:
        return OUT_OF_RESOURCES
    return FAILURE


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
