"""Gateway configuration loaded from environment variables."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(value: str) -> bool:
    return value.lower() in ("true", "1", "yes")


@dataclass(frozen=True)
class GatewayConfig:
    """Immutable configuration for the DIMSE-to-DICOMWeb gateway.

    All fields map to environment variables with the ``DICOM_GATEWAY_`` prefix.
    For example, ``ae_title`` maps to ``DICOM_GATEWAY_AE_TITLE``.
    """

    # DIMSE SCP
    ae_title: str = "DICOM_GW"
    bind_address: str = "0.0.0.0"  # noqa: S104
    bind_port: int = 11112
    # Bounded, because a sender can put a whole instance in one PDU of unlimited
    # size, and pynetdicom then holds several copies of it.
    max_pdu_size: int = 65536

    # DICOMWeb backend
    dicomweb_base_url: str = ""
    dicomweb_api_version: str = "v2"

    # Azure auth
    azure_token_audience: str = "https://dicom.healthcareapis.azure.com"  # noqa: S105

    # C-MOVE destinations
    move_destinations: dict[str, tuple[str, int]] = field(default_factory=dict)

    # Operational
    log_level: str = "INFO"
    log_format: str = "json"
    health_enabled: bool = True
    health_port: int = 8080

    # HTTP client
    http_timeout: float = 30.0
    http_max_retries: int = 3

    # Seconds that a shutdown waits for open associations to end
    shutdown_timeout: float = 20.0

    @classmethod
    def from_env(cls) -> GatewayConfig:
        """Load configuration from environment variables.

        Environment variables use the ``DICOM_GATEWAY_`` prefix.
        Azure SDK variables (``AZURE_*``) are handled by DefaultAzureCredential
        and are not loaded here.
        """
        prefix = "DICOM_GATEWAY_"

        def _get(name: str, default: str = "") -> str:
            return os.environ.get(f"{prefix}{name.upper()}", default)

        move_destinations = _load_move_destinations(_get("MOVE_DESTINATIONS_FILE"))

        return cls(
            ae_title=_get("AE_TITLE", "DICOM_GW"),
            bind_address=_get("BIND_ADDRESS", "0.0.0.0"),  # noqa: S104
            bind_port=int(_get("BIND_PORT", "11112")),
            max_pdu_size=int(_get("MAX_PDU_SIZE", "65536")),
            dicomweb_base_url=_get("DICOMWEB_BASE_URL"),
            dicomweb_api_version=_get("DICOMWEB_API_VERSION", "v2"),
            azure_token_audience=_get(
                "AZURE_TOKEN_AUDIENCE",
                "https://dicom.healthcareapis.azure.com",
            ),
            move_destinations=move_destinations,
            log_level=_get("LOG_LEVEL", "INFO"),
            log_format=_get("LOG_FORMAT", "json"),
            health_enabled=_bool(_get("HEALTH_ENABLED", "true")),
            health_port=int(_get("HEALTH_PORT", "8080")),
            http_timeout=float(_get("HTTP_TIMEOUT", "30.0")),
            http_max_retries=int(_get("HTTP_MAX_RETRIES", "3")),
            shutdown_timeout=float(_get("SHUTDOWN_TIMEOUT", "20.0")),
        )

    def validate(self) -> None:
        """Raise ``ValueError`` if required configuration is missing."""
        if not self.dicomweb_base_url:
            msg = (
                "DICOM_GATEWAY_DICOMWEB_BASE_URL is required. "
                "Set it to your Azure DICOM service URL, e.g. "
                "https://workspace-service.dicom.azurehealthcareapis.com"
            )
            raise ValueError(msg)


def _load_move_destinations(path: str) -> dict[str, tuple[str, int]]:
    """Load C-MOVE destination registry from a JSON file.

    Expected format::

        {
            "STORE_SCP": {"host": "192.168.1.100", "port": 11112},
            "PACS_DEST": {"host": "10.0.0.50", "port": 104}
        }
    """
    if not path:
        return {}
    file_path = Path(path)
    if not file_path.is_file():
        return {}
    with file_path.open() as f:
        raw = json.load(f)
    return {ae_title: (entry["host"], int(entry["port"])) for ae_title, entry in raw.items()}
