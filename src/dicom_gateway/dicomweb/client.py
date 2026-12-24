"""DICOMWeb client protocol — the interface the gateway depends on."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class StowResponse:
    """Result of a STOW-RS operation.

    ``warning_reason`` is set if the service stored the instance with a warning.
    """

    status_code: int
    failed_instances: list[str] = field(default_factory=list)
    warning_reason: int | None = None


class DICOMWebClient(Protocol):
    """Protocol defining the DICOMWeb operations the gateway requires.

    Implementations must be thread-safe as pynetdicom SCP handlers
    run in separate threads per association.

    Searches return every match and may fetch results as the caller
    iterates, so a ``DICOMWebError`` can be raised part way through.
    """

    def ping(self) -> bool:
        """Health check — returns True if the DICOMWeb endpoint is reachable."""
        ...

    def store(self, parts: Sequence[bytes | memoryview], sop_instance_uid: str) -> StowResponse:
        """STOW-RS: store a single DICOM instance.

        Args:
            parts: DICOM Part 10 file bytes, in pieces to send one after the
                other. Joining them would need memory for a second copy.
            sop_instance_uid: SOP Instance UID of that instance.

        Returns:
            StowResponse with status and optional failure details.
        """
        ...

    def search_studies(
        self, query_params: dict[str, str] | None = None
    ) -> Iterator[dict[str, Any]]:
        """QIDO-RS: search for studies matching the given parameters."""
        ...

    def search_series(
        self,
        study_uid: str | None = None,
        query_params: dict[str, str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """QIDO-RS: search for series, optionally within a study."""
        ...

    def search_instances(
        self,
        study_uid: str | None = None,
        series_uid: str | None = None,
        query_params: dict[str, str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """QIDO-RS: search for instances, optionally scoped to study/series."""
        ...

    def retrieve_instance(self, study_uid: str, series_uid: str, instance_uid: str) -> bytes:
        """WADO-RS: retrieve a single DICOM instance as bytes."""
        ...

    def close(self) -> None:
        """Release any held resources."""
        ...
