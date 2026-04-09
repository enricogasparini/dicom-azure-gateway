"""DICOMWeb client protocol — the interface the gateway depends on."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class StowResponse:
    """Result of a STOW-RS operation."""

    status_code: int
    failed_instances: list[str] = field(default_factory=list)


class DICOMWebClient(Protocol):
    """Protocol defining the DICOMWeb operations the gateway requires.

    Implementations must be thread-safe as pynetdicom SCP handlers
    run in separate threads per association.
    """

    def ping(self) -> bool:
        """Health check — returns True if the DICOMWeb endpoint is reachable."""
        ...

    def store(self, dicom_bytes: bytes) -> StowResponse:
        """STOW-RS: store a single DICOM instance.

        Args:
            dicom_bytes: Raw DICOM Part 10 file bytes.

        Returns:
            StowResponse with status and optional failure details.
        """
        ...

    def search_studies(self, query_params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """QIDO-RS: search for studies matching the given parameters."""
        ...

    def search_series(
        self,
        study_uid: str,
        query_params: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """QIDO-RS: search for series within a study."""
        ...

    def search_instances(
        self,
        study_uid: str | None = None,
        series_uid: str | None = None,
        query_params: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """QIDO-RS: search for instances, optionally scoped to study/series."""
        ...

    def retrieve_instance(self, study_uid: str, series_uid: str, instance_uid: str) -> bytes:
        """WADO-RS: retrieve a single DICOM instance as bytes."""
        ...

    def close(self) -> None:
        """Release any held resources."""
        ...
