"""Entry point for ``python -m dicom_gateway``."""

from __future__ import annotations

import signal
import sys

from dicom_gateway.config import GatewayConfig
from dicom_gateway.logging import configure_logging


def main() -> None:
    """Start the DIMSE-to-DICOMWeb gateway."""
    config = GatewayConfig.from_env()

    configure_logging(level=config.log_level, fmt=config.log_format)

    try:
        config.validate()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        sys.exit(1)

    from dicom_gateway.server import DicomGatewayServer

    server = DicomGatewayServer(config)

    def _shutdown(signum: int, frame: object) -> None:
        server.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    # Optionally start health endpoint.
    if config.health_enabled:
        from dicom_gateway.health import start_health_server

        start_health_server(config.health_port, server)

    server.start(block=True)


if __name__ == "__main__":
    main()
