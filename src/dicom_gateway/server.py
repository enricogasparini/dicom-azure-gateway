"""Gateway server — wires together DIMSE SCP and DICOMWeb client."""

from __future__ import annotations

import logging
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
from dicom_gateway.scp.echo import handle_echo
from dicom_gateway.scp.find import handle_find
from dicom_gateway.scp.move import handle_move
from dicom_gateway.scp.store import handle_store

if TYPE_CHECKING:
    from pynetdicom.transport import ThreadedAssociationServer

    from dicom_gateway.config import GatewayConfig

logger = logging.getLogger(__name__)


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
            ae.add_supported_context(cx.abstract_syntax)  # type: ignore[arg-type]

        # C-FIND — Patient Root and Study Root query models.
        ae.add_supported_context(PatientRootQueryRetrieveInformationModelFind)
        ae.add_supported_context(StudyRootQueryRetrieveInformationModelFind)

        # C-MOVE — Patient Root and Study Root query models.
        ae.add_supported_context(PatientRootQueryRetrieveInformationModelMove)
        ae.add_supported_context(StudyRootQueryRetrieveInformationModelMove)

        # C-MOVE sub-operations require SCU (requested) contexts so the
        # gateway can open a sub-association to C-STORE instances to the
        # move destination.
        for cx in StoragePresentationContexts:
            ae.add_requested_context(cx.abstract_syntax)  # type: ignore[arg-type]

        return ae

    def _event_handlers(self) -> list[tuple[object, ...]]:
        client = self._client
        move_dests = self._config.move_destinations
        return [
            (evt.EVT_C_ECHO, handle_echo, [client]),
            (evt.EVT_C_STORE, handle_store, [client]),
            (evt.EVT_C_FIND, handle_find, [client]),
            (evt.EVT_C_MOVE, handle_move, [client, move_dests]),
        ]

    def start(self, block: bool = True) -> None:
        """Start the SCP server.

        Args:
            block: If True, blocks the calling thread. If False, runs
                   in a background thread and returns immediately.
        """
        address = (self._config.bind_address, self._config.bind_port)
        logger.info(
            "Starting DIMSE SCP on %s:%d (AE title: %s)",
            address[0],
            address[1],
            self._config.ae_title,
        )

        self._server = self._ae.start_server(
            address,
            block=block,
            evt_handlers=self._event_handlers(),  # type: ignore[arg-type]
        )

    def stop(self) -> None:
        """Shut down the SCP server and release resources."""
        if self._server is not None:
            self._server.shutdown()
            self._server = None
        self._client.close()
        logger.info("Gateway server stopped")

    @property
    def is_running(self) -> bool:
        """True if the server is currently accepting associations."""
        return self._server is not None
