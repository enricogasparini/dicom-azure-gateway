"""Thread-safe Azure token provider."""

from __future__ import annotations

import threading
import time

from azure.core.credentials import AccessToken
from azure.identity import DefaultAzureCredential

from dicom_gateway.dicomweb.errors import AuthenticationError

# Buffer in seconds before token expiry to trigger refresh.
_REFRESH_BUFFER_SECS = 300


class AzureTokenProvider:
    """Thread-safe token provider wrapping ``DefaultAzureCredential``.

    Caches the access token and refreshes it when within 5 minutes of expiry.
    """

    def __init__(self, audience: str) -> None:
        self._scope = f"{audience}/.default"
        self._credential = DefaultAzureCredential()
        self._lock = threading.Lock()
        self._cached: AccessToken | None = None

    def get_token(self) -> str:
        """Return a valid access token, refreshing if necessary."""
        token = self._usable()
        if token is not None:
            return token
        with self._lock:
            # Another thread may have refreshed it while this one waited.
            token = self._usable()
            if token is not None:
                return token
            try:
                self._cached = self._credential.get_token(self._scope)
            except Exception as exc:
                raise AuthenticationError(
                    f"Failed to obtain Azure access token: {exc}", temporary=True
                ) from exc
            return self._cached.token

    def _usable(self) -> str | None:
        """Return the cached token, unless it is close to expiry.

        Uses the wall clock, as ``expires_on`` does. A monotonic clock can stop
        while the host is suspended, and an expired token would look valid.
        """
        cached = self._cached
        if cached is None:
            return None
        return cached.token if time.time() < cached.expires_on - _REFRESH_BUFFER_SECS else None

    def close(self) -> None:
        """Release credential resources."""
        self._credential.close()
