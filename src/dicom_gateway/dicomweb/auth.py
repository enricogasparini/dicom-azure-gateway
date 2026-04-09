"""Thread-safe Azure token provider."""

from __future__ import annotations

import threading
import time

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
        self._token: str = ""
        self._expires_at: float = 0.0

    def get_token(self) -> str:
        """Return a valid access token, refreshing if necessary."""
        now = time.monotonic()
        if self._token and now < self._expires_at - _REFRESH_BUFFER_SECS:
            return self._token
        return self._refresh(now)

    def _refresh(self, now: float) -> str:
        with self._lock:
            # Double-check after acquiring lock.
            if self._token and now < self._expires_at - _REFRESH_BUFFER_SECS:
                return self._token
            try:
                token_info = self._credential.get_token(self._scope)
            except Exception as exc:
                raise AuthenticationError(f"Failed to obtain Azure access token: {exc}") from exc
            self._token = token_info.token
            # expires_on is wall-clock epoch; convert to monotonic offset.
            self._expires_at = now + (token_info.expires_on - time.time())
            return self._token

    def close(self) -> None:
        """Release credential resources."""
        self._credential.close()
