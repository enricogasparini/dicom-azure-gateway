"""Entry point for ``python -m dicom_gateway``."""

from __future__ import annotations

import logging
import os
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
        # A second signal must not cut short the wait for open transfers.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    # Optionally start health endpoint.
    if config.health_enabled:
        from dicom_gateway.health import start_health_server

        start_health_server(config.health_port, server)

    try:
        server.start(block=True)
    finally:
        if not server.stop():
            # A thread still waits for Azure and would hold up the exit. Its sender
            # has seen the association abort, so nothing counts as stored.
            logging.shutdown()
            os._exit(1)


if __name__ == "__main__":
    main()
