"""Convert QIDO-RS JSON responses to pydicom Datasets for C-FIND responses."""

from __future__ import annotations

from typing import Any

from pydicom.dataset import Dataset
from pydicom.sequence import Sequence as DicomSequence
from pydicom.tag import Tag
from pydicom.valuerep import PersonName

# Tag hex string -> pydicom keyword lookup.
_TAG_KEYWORD_MAP: dict[str, str] = {
    "00080005": "SpecificCharacterSet",
    "00080020": "StudyDate",
    "00080030": "StudyTime",
    "00080050": "AccessionNumber",
    "00080060": "Modality",
    "00080061": "ModalitiesInStudy",
    "00080090": "ReferringPhysicianName",
    "00081030": "StudyDescription",
    "00100010": "PatientName",
    "00100020": "PatientID",
    "00100030": "PatientBirthDate",
    "00100040": "PatientSex",
    "0020000D": "StudyInstanceUID",
    "0020000E": "SeriesInstanceUID",
    "00200010": "StudyID",
    "00200011": "SeriesNumber",
    "00200013": "InstanceNumber",
    "00080016": "SOPClassUID",
    "00080018": "SOPInstanceUID",
}


def qido_json_to_dataset(result: dict[str, Any]) -> Dataset:
    """Convert a single QIDO-RS JSON object to a pydicom Dataset.

    Args:
        result: A DICOM+JSON object (tag hex keys with vr/Value fields).

    Returns:
        A pydicom Dataset populated with the returned attributes.
    """
    ds = Dataset()

    for tag_hex, entry in result.items():
        vr = entry.get("vr", "")
        values = entry.get("Value", [])

        keyword = _TAG_KEYWORD_MAP.get(tag_hex)
        if keyword is None:
            # Unknown tag — try to set by tag directly.
            try:
                tag = Tag(int(tag_hex[:4], 16), int(tag_hex[4:], 16))
            except (ValueError, IndexError):
                continue
            if values:
                ds.add_new(tag, vr, _extract_value(vr, values))
            continue

        if not values:
            setattr(ds, keyword, "")
            continue

        value = _extract_value(vr, values)
        setattr(ds, keyword, value)

    return ds


def qido_json_to_identifier(result: dict[str, Any], request_identifier: Dataset) -> Dataset:
    """Convert a QIDO-RS result to a C-FIND response identifier.

    Only includes attributes that were requested in the C-FIND identifier
    (i.e., present in the request_identifier).

    Args:
        result: A DICOM+JSON object from QIDO-RS.
        request_identifier: The original C-FIND request identifier.

    Returns:
        A pydicom Dataset containing only requested attributes.
    """
    full_ds = qido_json_to_dataset(result)
    response_ds = Dataset()

    for elem in request_identifier:
        keyword = elem.keyword
        if keyword == "QueryRetrieveLevel":
            continue
        if keyword in full_ds:
            setattr(response_ds, keyword, getattr(full_ds, keyword))
        else:
            # Return empty value for requested-but-absent attributes.
            setattr(response_ds, keyword, "")

    return response_ds


def _extract_value(vr: str, values: list[Any]) -> Any:
    """Extract the appropriate Python value from a DICOM+JSON Value array."""
    if not values:
        return ""

    if vr == "PN":
        # PersonName is encoded as {"Alphabetic": "Name^Parts"}.
        pn = values[0]
        if isinstance(pn, dict):
            return PersonName(pn.get("Alphabetic", ""))
        return PersonName(str(pn))

    if vr == "SQ":
        # Sequence: list of datasets.
        return DicomSequence([qido_json_to_dataset(item) for item in values])

    if len(values) == 1:
        return values[0]

    return values
