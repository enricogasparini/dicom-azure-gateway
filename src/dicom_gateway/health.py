"""Lightweight HTTP health check endpoint for container orchestration."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dicom_gateway.server import DicomGatewayServer

logger = logging.getLogger(__name__)

_server_ref: DicomGatewayServer | None = None


class _HealthHandler(BaseHTTPRequestHandler):
    """Handles /healthz and /readyz HTTP requests."""

    # Seconds to wait for a client that has connected but sends nothing.
    timeout = 5

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._respond(200, {"status": "ok"})
        elif self.path == "/readyz":
            if _server_ref is not None and _server_ref.is_running:
                self._respond(200, {"status": "ready"})
            else:
                self._respond(503, {"status": "not ready"})
        else:
            self._respond(404, {"error": "not found"})

    def _respond(self, code: int, body: dict[str, str]) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # Suppress default stderr logging — use structured logger instead.
        pass


class _HealthServer(ThreadingHTTPServer):
    """Answers each connection in its own thread, so that no client can hold up a probe."""

    def handle_error(self, request: Any, client_address: Any) -> None:
        # A probe can close its connection early. The default prints a traceback.
        logger.debug("A health check client disconnected early")


def start_health_server(port: int, server: DicomGatewayServer) -> None:
    """Start the health check HTTP server in a daemon thread.

    Args:
        port: TCP port to listen on.
        server: Reference to the gateway server for readiness checks.
    """
    global _server_ref
    _server_ref = server

    httpd = _HealthServer(("0.0.0.0", port), _HealthHandler)  # noqa: S104
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    logger.info("Health endpoint listening on port %d", port)
