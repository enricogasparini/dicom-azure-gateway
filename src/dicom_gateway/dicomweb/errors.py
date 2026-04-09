"""DICOMWeb client exception hierarchy."""

from __future__ import annotations


class DICOMWebError(Exception):
    """Base exception for DICOMWeb client operations."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthenticationError(DICOMWebError):
    """Raised when Azure authentication fails."""


class StowError(DICOMWebError):
    """Raised when a STOW-RS operation fails."""


class QidoError(DICOMWebError):
    """Raised when a QIDO-RS query fails."""


class WadoError(DICOMWebError):
    """Raised when a WADO-RS retrieval fails."""
