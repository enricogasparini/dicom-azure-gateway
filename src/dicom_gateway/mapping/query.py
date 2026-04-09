"""Map DICOM C-FIND identifier attributes to QIDO-RS query parameters."""

from __future__ import annotations

from pydicom.dataset import Dataset

# DICOM keywords that are searchable via QIDO-RS on Azure Health Data Services.
# Maps pydicom keyword -> QIDO-RS query parameter name.
_STUDY_LEVEL_KEYWORDS: dict[str, str] = {
    "StudyDate": "StudyDate",
    "StudyTime": "StudyTime",
    "AccessionNumber": "AccessionNumber",
    "ModalitiesInStudy": "ModalitiesInStudy",
    "ReferringPhysicianName": "ReferringPhysicianName",
    "PatientName": "PatientName",
    "PatientID": "PatientID",
    "StudyInstanceUID": "StudyInstanceUID",
    "StudyID": "StudyID",
}

_SERIES_LEVEL_KEYWORDS: dict[str, str] = {
    "Modality": "Modality",
    "SeriesInstanceUID": "SeriesInstanceUID",
    "SeriesNumber": "SeriesNumber",
    "PerformedProcedureStepStartDate": "PerformedProcedureStepStartDate",
}

_INSTANCE_LEVEL_KEYWORDS: dict[str, str] = {
    "SOPClassUID": "SOPClassUID",
    "SOPInstanceUID": "SOPInstanceUID",
    "InstanceNumber": "InstanceNumber",
}

_ALL_KEYWORDS: dict[str, str] = {
    **_STUDY_LEVEL_KEYWORDS,
    **_SERIES_LEVEL_KEYWORDS,
    **_INSTANCE_LEVEL_KEYWORDS,
}


def determine_query_level(identifier: Dataset) -> str:
    """Determine the query retrieve level from a C-FIND identifier.

    Returns one of ``STUDY``, ``SERIES``, or ``IMAGE``.
    """
    level = getattr(identifier, "QueryRetrieveLevel", "STUDY")
    if isinstance(level, str):
        return level.strip().upper()
    return "STUDY"


def identifier_to_qido_params(identifier: Dataset) -> dict[str, str]:
    """Convert a C-FIND identifier dataset to QIDO-RS query parameters.

    Only elements with non-empty values that are known QIDO searchable
    attributes are included.

    Args:
        identifier: The C-FIND request identifier dataset.

    Returns:
        Dictionary of QIDO-RS query parameters.
    """
    params: dict[str, str] = {}
    for keyword, qido_param in _ALL_KEYWORDS.items():
        if keyword in identifier:
            value = identifier[keyword].value
            if value is not None and str(value).strip():
                params[qido_param] = str(value)
    return params


def qido_params_for_level(
    identifier: Dataset,
) -> tuple[str, dict[str, str], str | None, str | None]:
    """Determine query level, parameters, and scope UIDs for a C-FIND identifier.

    Returns:
        Tuple of (level, query_params, study_uid, series_uid).
        study_uid and series_uid are extracted and removed from params
        when the query is scoped to a specific study or series.
    """
    level = determine_query_level(identifier)
    params = identifier_to_qido_params(identifier)

    study_uid = params.pop("StudyInstanceUID", None)
    series_uid = params.pop("SeriesInstanceUID", None)

    return level, params, study_uid, series_uid
