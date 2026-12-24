"""DICOMWeb client exception hierarchy."""

from __future__ import annotations

# HTTP statuses that say nothing against the request, so the same one can work later.
# 401 and 403 are about the identity of the gateway, which an administrator can correct.
_TEMPORARY_STATUSES = frozenset({401, 403, 408, 424, 429})


class DICOMWebError(Exception):
    """Base exception for DICOMWeb client operations.

    ``temporary`` says whether the same request can succeed later.
    """

    def __init__(
        self, message: str, status_code: int | None = None, *, temporary: bool | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        if temporary is None:
            temporary = status_code is not None and (
                status_code in _TEMPORARY_STATUSES or status_code >= 500
            )
        self.temporary = temporary


class AuthenticationError(DICOMWebError):
    """Raised when the gateway cannot obtain an Azure access token."""


class StowError(DICOMWebError):
    """Raised when a STOW-RS operation fails."""


class QidoError(DICOMWebError):
    """Raised when a QIDO-RS query fails."""


class WadoError(DICOMWebError):
    """Raised when a WADO-RS retrieval fails."""
