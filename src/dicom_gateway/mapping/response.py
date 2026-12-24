"""Convert QIDO-RS JSON responses to pydicom Datasets for C-FIND responses."""

from __future__ import annotations

from typing import Any

from pydicom.dataset import Dataset
from pydicom.sequence import Sequence as DicomSequence
from pydicom.tag import Tag
from pydicom.valuerep import PersonName

# DICOM+JSON is Unicode, so UTF-8 can carry every value that Azure returns.
_CHARACTER_SET = "ISO_IR 192"
_CHARACTER_SET_TAG = 0x00080005
_LEVEL_TAG = 0x00080052

# Component groups of a person name, in the order that DICOM joins them with "=".
_NAME_GROUPS = ("Alphabetic", "Ideographic", "Phonetic")


def qido_json_to_dataset(result: dict[str, Any]) -> Dataset:
    """Convert a single QIDO-RS JSON object to a pydicom Dataset.

    Leaves out SpecificCharacterSet, which describes the stored instance and not
    the Unicode text of the JSON.

    Args:
        result: A DICOM+JSON object (tag hex keys with vr/Value fields).

    Returns:
        A pydicom Dataset populated with the returned attributes.
    """
    ds = Dataset()
    for tag_hex, entry in result.items():
        try:
            tag = Tag(int(tag_hex[:4], 16), int(tag_hex[4:], 16))
        except ValueError:
            continue
        if tag != _CHARACTER_SET_TAG:
            vr = entry.get("vr", "UN")
            ds.add_new(tag, vr, _extract_value(vr, entry.get("Value", [])))
    return ds


def qido_json_to_identifier(result: dict[str, Any], request: Dataset, level: str) -> Dataset:
    """Convert a QIDO-RS result to a C-FIND response identifier.

    Holds the attributes that the request asked for, empty if Azure did not
    return them. DICOM PS3.4 section C.4.1.1.3.2 also requires the level and,
    for text outside ASCII, the character set.

    Args:
        result: A DICOM+JSON object from QIDO-RS.
        request: The original C-FIND request identifier.
        level: The query level of the request.

    Returns:
        A pydicom Dataset to send as the response identifier.
    """
    full_ds = qido_json_to_dataset(result)
    response_ds = Dataset()

    for elem in request:
        if elem.tag.element == 0:  # a group length, which describes the request
            continue
        if elem.tag in full_ds:
            response_ds[elem.tag] = full_ds[elem.tag]
        else:
            response_ds.add_new(elem.tag, elem.VR, [] if elem.VR == "SQ" else None)

    response_ds.add_new(_CHARACTER_SET_TAG, "CS", _CHARACTER_SET)
    response_ds.add_new(_LEVEL_TAG, "CS", level)
    return response_ds


def _extract_value(vr: str, values: list[Any]) -> Any:
    """Extract the appropriate Python value from a DICOM+JSON Value array."""
    if vr == "SQ":
        return DicomSequence([qido_json_to_dataset(item or {}) for item in values])
    if not values:
        return None

    converted = [_person_name(v) if vr == "PN" else _checked(v) for v in values]
    return converted[0] if len(converted) == 1 else converted


def _person_name(value: Any) -> PersonName:
    """Join the component groups of a DICOM+JSON person name."""
    if not isinstance(value, dict):
        return PersonName(_checked(value) or "")
    groups = [_checked(value.get(group)) or "" for group in _NAME_GROUPS]
    return PersonName("=".join(groups).rstrip("="))


def _checked(value: Any) -> Any:
    """Return the value, or raise if UTF-8 cannot carry it.

    pydicom would put "?" in place of such a character. JSON can hold one, as
    half of a surrogate pair.
    """
    if isinstance(value, str):
        value.encode("utf-8")
    return value
