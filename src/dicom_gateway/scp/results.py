"""Read QIDO-RS results, and check them against the keys of the request."""

from __future__ import annotations

from typing import Any

from dicom_gateway.dicomweb.errors import QidoError

# DICOM+JSON tags of the keys that say whose data a result is.
_KEY_TAGS = {
    "PatientID": "00100020",
    "StudyInstanceUID": "0020000D",
    "SeriesInstanceUID": "0020000E",
    "SOPInstanceUID": "00080018",
}


def is_in_scope(result: dict[str, Any], filters: dict[str, str]) -> bool:
    """Return whether a search result has the patient ID and UIDs that the client gave.

    Azure ignores case, so it can also return a patient whose ID differs only in
    that. DICOM does not, so such a result is not a match. Any other difference
    means that the service did not apply the filter, and raises an error.
    """
    same = True
    for keyword, tag in _KEY_TAGS.items():
        if keyword in filters:
            wanted, found = filters[keyword], extract_uid(result, tag).strip(" \0")
            if found.casefold() != wanted.casefold():
                raise QidoError(f"QIDO-RS returned a result with another {keyword}")
            same = same and found == wanted
    return same


def first_value(result: dict[str, Any], tag_hex: str) -> str | None:
    """Return the first value of an attribute in a DICOM+JSON object, if it has one."""
    entry = result.get(tag_hex)
    values = entry.get("Value") if isinstance(entry, dict) else None
    return str(values[0]) if values else None


def extract_uid(result: dict[str, Any], tag_hex: str) -> str:
    """Extract an identifier that must be there from a DICOM+JSON object."""
    value = first_value(result, tag_hex)
    if value is None:
        raise QidoError(f"A search result has no value for tag {tag_hex}")
    return value
