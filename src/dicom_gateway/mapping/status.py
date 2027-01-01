"""The DICOM status codes that the gateway returns."""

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
# C-STORE "Data Set does not match SOP Class" (DICOM PS3.4, Table B.2-1).
DATASET_MISMATCH = 0xA900
# C-MOVE "Unable to calculate number of matches" (DICOM PS3.4, Table C.4-2).
MOVE_MATCHES_UNKNOWN = 0xA701
