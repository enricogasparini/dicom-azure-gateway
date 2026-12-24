"""Turn C-FIND and C-MOVE identifiers into QIDO-RS filters.

A key that the gateway cannot apply raises ``IdentifierError``. Leaving it out
would widen a search without telling the client, and could send a move the
images of other patients.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pydicom.charset import python_encoding
from pydicom.dataelem import DataElement
from pydicom.dataset import Dataset

# Attributes that Azure documents as searchable for all studies, all series and
# all instances.
_STUDY_FILTERS = frozenset(
    {
        "StudyInstanceUID",
        "PatientName",
        "PatientID",
        "PatientBirthDate",
        "AccessionNumber",
        "ReferringPhysicianName",
        "StudyDate",
        "StudyDescription",
        "ModalitiesInStudy",
    }
)
_SERIES_FILTERS = _STUDY_FILTERS | {
    "SeriesInstanceUID",
    "Modality",
    "PerformedProcedureStepStartDate",
    "ManufacturerModelName",
}
_INSTANCE_FILTERS = _SERIES_FILTERS | {"SOPInstanceUID"}

# A PATIENT query searches instances, as an IMAGE query does.
_FILTERS_BY_LEVEL = {
    "PATIENT": _INSTANCE_FILTERS,
    "STUDY": _STUDY_FILTERS,
    "SERIES": _SERIES_FILTERS,
    "IMAGE": _INSTANCE_FILTERS,
}

# The unique key of each level, from the highest level down.
_UNIQUE_KEYS = {
    "PATIENT": "PatientID",
    "STUDY": "StudyInstanceUID",
    "SERIES": "SeriesInstanceUID",
    "IMAGE": "SOPInstanceUID",
}
_UID_KEYS = ("StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID")

# Azure matches a range on these dates only.
_RANGE_KEYS = frozenset({"StudyDate", "PatientBirthDate"})
_DATE_OR_RANGE = re.compile(r"\d{8}(-(\d{8})?)?|-\d{8}")
_DATE = re.compile(r"\d{8}")

# The UIDs that Azure accepts. The first character rules out "." and "..".
_UID = re.compile(r"[0-9A-Za-z][0-9A-Za-z.\-]{0,63}")

# These describe the request and do not select anything.
_NOT_KEYS = frozenset({"QueryRetrieveLevel", "SpecificCharacterSet"})

# The default character set, which is ASCII. pydicom reads it as Latin-1 instead.
_ASCII_ONLY = frozenset({"", "ISO_IR 6", "ISO 2022 IR 6"})

# Text that follows the escape sequence of another character set. A return to
# ASCII, or a character that resets the character set, ends it.
_EXTENDED_TEXT = re.compile(rb"\x1b(?!\(B)[^\x1b\r\n\t\f]*")
_EXTENDED_NAME = re.compile(rb"\x1b(?!\(B)[^\x1b\r\n\t\f^=]*")


# Chinese (GB 2312). pydicom decodes this text but leaves the escape sequence in it.
_GB2312 = "ISO 2022 IR 58"
_GB2312_ESCAPE = "\x1b$)A"
_GB2312_TEXT = re.compile(rb"\x1b\$\)A([^\x1b]*)")


class IdentifierError(Exception):
    """The gateway cannot apply a request identifier as it stands.

    The message names the attribute and the rule, never the value.
    """


def is_valid_uid(uid: str) -> bool:
    """Return whether a UID is safe in a URL path and valid for the DICOM service."""
    return _UID.fullmatch(uid) is not None


def query_level(identifier: Dataset, default: str | None = None) -> str:
    """Return the level of a request: ``PATIENT``, ``STUDY``, ``SERIES`` or ``IMAGE``."""
    level = str(identifier.get("QueryRetrieveLevel") or default or "").strip().upper()
    if level not in _UNIQUE_KEYS:
        raise IdentifierError("QueryRetrieveLevel is missing or unknown")
    return level


def find_filters(identifier: Dataset, level: str) -> list[dict[str, str]]:
    """Return the QIDO-RS filters of a C-FIND, one set for each search to run.

    Azure matches a list of UIDs for studies only, so a list becomes one search
    for each UID.
    """
    return _split_by_uid(_read_filters(identifier, level), level)


def move_filters(identifier: Dataset, *, patient_root: bool) -> tuple[str, list[dict[str, str]]]:
    """Return the level of a C-MOVE and its QIDO-RS filters, one set for each search.

    DICOM PS3.4 section C.4.2 requires the unique key of the level and of every
    level above it. The Study Root model has no PATIENT level.
    """
    level = query_level(identifier)
    levels = list(_UNIQUE_KEYS)
    if not patient_root:
        levels.remove("PATIENT")
        if level == "PATIENT":
            raise IdentifierError("the Study Root model has no PATIENT level")
    depth = levels.index(level) + 1

    filters = _read_filters(identifier, level)
    for above in levels[:depth]:
        key = _UNIQUE_KEYS[above]
        if key not in filters:
            raise IdentifierError(f"{key} is missing or empty at {level} level")
    for below in levels[depth:]:
        key = _UNIQUE_KEYS[below]
        if key in filters:
            raise IdentifierError(f"{key} is below the {level} level of the move")
    return level, _split_by_uid(filters, level)


def _split_by_uid(filters: dict[str, list[str]], level: str) -> list[dict[str, str]]:
    """Give each UID in a list its own set of filters."""
    single = {key: values[0] for key, values in filters.items()}
    key = _UNIQUE_KEYS[level]
    return [{**single, key: value} for value in filters[key]] if key in filters else [single]


def _read_filters(identifier: Dataset, level: str) -> dict[str, list[str]]:
    """Return every key that has a value. Raise if Azure cannot match one of them."""
    declared = identifier.get("SpecificCharacterSet") or []
    declared = [declared] if isinstance(declared, str) else list(declared)
    readable = not _ASCII_ONLY.issuperset(declared) and all(
        name in python_encoding for name in declared
    )

    ascii_first = not declared or declared[0] in _ASCII_ONLY

    filters: dict[str, list[str]] = {}
    for tag in sorted(identifier.keys()):
        raw = identifier.get_item(tag).value  # bytes, until pydicom decodes the element
        elem = identifier[tag]
        if elem.keyword in _NOT_KEYS or elem.tag.element == 0 or elem.tag.is_private_creator:
            continue
        if _matches_everything(elem):
            continue
        if elem.keyword not in _FILTERS_BY_LEVEL[level]:
            name = elem.keyword or str(elem.tag)
            raise IdentifierError(f"Azure cannot filter on {name} at {level} level")
        if elem.keyword in _UID_KEYS:
            filters[elem.keyword] = _uids(elem, level)
        else:
            escaped = not ascii_first or _is_escaped(raw, elem.VR)
            text = str(elem.value)
            if ascii_first and _GB2312 in declared and _is_gb2312(raw):
                text = text.replace(_GB2312_ESCAPE, "")
            filters[elem.keyword] = [_text(elem, text, readable and escaped)]
    return filters


def _matches_everything(elem: DataElement) -> bool:
    """Return whether a key asks for an attribute without filtering on it."""
    if elem.VR == "SQ":
        return all(_matches_everything(nested) for item in elem.value for nested in item)
    if elem.is_empty:
        return True
    ignored = " \0" if elem.VR == "UI" else " \0*"
    return not str(elem.value).strip(ignored)


def _is_escaped(raw: object, vr: str) -> bool:
    """Return whether an escape sequence comes before all text outside ASCII.

    Applies if the first character set is ASCII. pydicom reads any other byte as
    Latin-1, without a warning.
    """
    extended = _EXTENDED_NAME if vr == "PN" else _EXTENDED_TEXT
    return not isinstance(raw, bytes) or extended.sub(b"", raw).isascii()


def _is_gb2312(raw: object) -> bool:
    """Return whether all text after a GB 2312 escape sequence is valid.

    If it is not, pydicom reads it as Latin-1 instead.
    """
    if not isinstance(raw, bytes):
        return False
    try:
        for text in _GB2312_TEXT.findall(raw):
            text.decode("gb2312")
    except UnicodeDecodeError:
        return False
    return True


def _uids(elem: DataElement, level: str) -> list[str]:
    """Return the UIDs of a key, without repeats. Only the level's own key can be a list."""
    values: Iterable[str] = [elem.value] if isinstance(elem.value, str) else elem.value
    uids = list(dict.fromkeys(str(value) for value in values))
    if not all(is_valid_uid(uid) for uid in uids):
        raise IdentifierError(f"{elem.keyword} is not a valid UID")
    if len(uids) > 1 and elem.keyword != _UNIQUE_KEYS[level]:
        raise IdentifierError(f"{elem.keyword} cannot be a list at {level} level")
    return uids


def _text(elem: DataElement, text: str, readable: bool) -> str:
    """Return the value of a key that is not a UID, if Azure can match it."""
    keyword = elem.keyword
    if elem.VM > 1:
        raise IdentifierError(f"{keyword} has several values")
    value = text.strip(" \0")
    if "*" in value or "?" in value:
        raise IdentifierError(f"{keyword} has a wildcard, which Azure cannot match")
    if "\ufffd" in value or not value.isprintable() or not (value.isascii() or readable):
        raise IdentifierError(f"{keyword} does not fit the character set that the request declares")
    if elem.VR == "DA":
        pattern = _DATE_OR_RANGE if keyword in _RANGE_KEYS else _DATE
        if not pattern.fullmatch(value):
            raise IdentifierError(f"{keyword} is not a date or range that Azure can match")
    return value
