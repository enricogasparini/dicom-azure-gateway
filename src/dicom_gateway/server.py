"""Gateway server — wires together DIMSE SCP and DICOMWeb client."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from pynetdicom import AE, AllStoragePresentationContexts, StoragePresentationContexts, evt
from pynetdicom.sop_class import (  # type: ignore[attr-defined]
    PatientRootQueryRetrieveInformationModelFind,
    PatientRootQueryRetrieveInformationModelMove,
    StudyRootQueryRetrieveInformationModelFind,
    StudyRootQueryRetrieveInformationModelMove,
    Verification,
)

from dicom_gateway.dicomweb.azure_client import AzureDICOMWebClient
from dicom_gateway.scp.association import handle_accepted, handle_rejected, handle_sent
from dicom_gateway.scp.echo import handle_echo
from dicom_gateway.scp.find import handle_find
from dicom_gateway.scp.move import handle_move
from dicom_gateway.scp.stalled import limit_transfers
from dicom_gateway.scp.store import handle_store
from dicom_gateway.transfer_syntaxes import STORE_SYNTAXES

if TYPE_CHECKING:
    from pynetdicom.transport import ThreadedAssociationServer

    from dicom_gateway.config import GatewayConfig

logger = logging.getLogger(__name__)

# How often a blocking start checks whether the server has been stopped.
_STOP_POLL_SECS = 0.5

# How often a shutdown checks for open associations.
_DRAIN_POLL_SECS = 0.05

# How long a shutdown waits for handlers to end after it aborts their associations.
_ABORT_WAIT_SECS = 5.0


class DicomGatewayServer:
    """Orchestrates the DIMSE SCP server and DICOMWeb client lifecycle."""

    def __init__(self, config: GatewayConfig) -> None:
        self._config = config
        self._client = AzureDICOMWebClient(config)
        self._ae = self._build_ae()
        self._server: ThreadedAssociationServer | None = None

    def _build_ae(self) -> AE:
        ae = AE(ae_title=self._config.ae_title)
        ae.maximum_pdu_size = self._config.max_pdu_size

        # C-ECHO (Verification)
        ae.add_supported_context(Verification)

        # C-STORE — all standard storage SOP classes.
        for cx in AllStoragePresentationContexts:
            ae.add_supported_context(cx.abstract_syntax, list(STORE_SYNTAXES))  # type: ignore[arg-type]

        # C-FIND — Patient Root and Study Root query models.
        ae.add_supported_context(PatientRootQueryRetrieveInformationModelFind)
        ae.add_supported_context(StudyRootQueryRetrieveInformationModelFind)

        # C-MOVE — Patient Root and Study Root query models.
        ae.add_supported_context(PatientRootQueryRetrieveInformationModelMove)
        ae.add_supported_context(StudyRootQueryRetrieveInformationModelMove)

        # C-MOVE offers its destination contexts for the instances it finds.
        # These are for a move that ends before that: pynetdicom still opens
        # the association, and needs contexts to do so.
        for cx in StoragePresentationContexts:
            ae.add_requested_context(cx.abstract_syntax)  # type: ignore[arg-type]

        return ae

    def _event_handlers(self) -> list[tuple[object, ...]]:
        client = self._client
        move_dests = self._config.move_destinations
        return [
            (evt.EVT_CONN_OPEN, limit_transfers),
            (evt.EVT_ACCEPTED, handle_accepted),
            (evt.EVT_REJECTED, handle_rejected),
            (evt.EVT_DIMSE_SENT, handle_sent),
            (evt.EVT_PDU_SENT, handle_sent),
            (evt.EVT_C_ECHO, handle_echo, [client]),
            (evt.EVT_C_STORE, handle_store, [client]),
            (evt.EVT_C_FIND, handle_find, [client]),
            (evt.EVT_C_MOVE, handle_move, [client, move_dests]),
        ]

    def start(self, block: bool = True) -> None:
        """Start the SCP server.

        Args:
            block: If True, blocks the calling thread until the server
                   stops. If False, returns immediately. The server runs
                   in a background thread either way.
        """
        address = (self._config.bind_address, self._config.bind_port)
        logger.info(
            "Starting DIMSE SCP on %s:%d (AE title: %s)",
            address[0],
            address[1],
            self._config.ae_title,
        )

        # pynetdicom returns the server only when it does not block, and
        # is_running and stop() both need it.
        self._server = self._ae.start_server(
            address,
            block=False,
            evt_handlers=self._event_handlers(),  # type: ignore[arg-type]
        )
        if not block:
            return

        try:
            # Poll rather than wait on a lock: stop() can run in a signal
            # handler that interrupts this thread.
            while self.is_running:
                time.sleep(_STOP_POLL_SECS)
        except KeyboardInterrupt:
            self._stop_scp()

    def stop(self) -> bool:
        """Shut down the SCP server and release resources.

        Accepts no more associations, and waits up to ``shutdown_timeout``
        seconds for the open ones to end. Then aborts the rest, which tells each
        sender that its transfer failed.

        Returns:
            False if a handler is still at work. The HTTP client stays open then,
            because closing it could break a request to Azure half way.
        """
        self._stop_scp()
        drained = self._wait_for_associations(self._config.shutdown_timeout)
        if not drained:
            logger.warning(
                "Aborting the associations that are still open after %g seconds",
                self._config.shutdown_timeout,
            )
        # Also ends any connection that has not opened an association yet.
        for assoc in self._ae.active_associations:
            if assoc.is_acceptor:
                # abort() waits for the peer, so one peer must not hold up the others.
                threading.Thread(target=assoc.abort, daemon=True).start()
        if not drained and not self._wait_for_associations(_ABORT_WAIT_SECS):
            logger.error("Gateway server stopped with a request to Azure still open")
            return False
        self._client.close()
        logger.info("Gateway server stopped")
        return True

    def _wait_for_associations(self, timeout: float) -> bool:
        """Wait for every association to end. Return whether they all did.

        Ignores a connection that has agreed no presentation context. It cannot
        carry a transfer, and pynetdicom keeps one from a port check for 30 seconds.
        """
        deadline = time.monotonic() + timeout
        while any(assoc.accepted_contexts for assoc in self._ae.active_associations):
            if time.monotonic() >= deadline:
                return False
            time.sleep(_DRAIN_POLL_SECS)
        return True

    def _stop_scp(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None

    @property
    def is_running(self) -> bool:
        """True if the server is currently accepting associations."""
        return self._server is not None
