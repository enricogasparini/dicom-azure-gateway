"""Handle the start, the idle time and the refusal of an association."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import TYPE_CHECKING

from pydicom.uid import UID
from pynetdicom import AllStoragePresentationContexts

if TYPE_CHECKING:
    from pynetdicom.association import Association
    from pynetdicom.events import Event

logger = logging.getLogger(__name__)

_STORAGE_CLASSES = frozenset(str(cx.abstract_syntax) for cx in AllStoragePresentationContexts)
_UID = re.compile(r"[0-9.]{1,64}")

# Source and reason of a refusal, from DICOM PS3.8 section 9.3.4.
_LOCAL_LIMIT_EXCEEDED = (3, 2)


def handle_accepted(event: Event) -> None:
    """Handle EVT_ACCEPTED: log each storage context without an agreed transfer syntax.

    The sender cannot store through such a context, and pynetdicom does not say
    which one it was. A class that the sender can store through another context is
    not a warning.
    """
    assoc = event.assoc
    request = assoc.requestor.primitive
    offered = {
        cx.context_id: cx.transfer_syntax
        for cx in request.presentation_context_definition_list  # type: ignore[union-attr]
    }
    accepted = {cx.abstract_syntax for cx in assoc.accepted_contexts}

    refused: dict[tuple[int, str], list[str]] = {}
    for cx in assoc.rejected_contexts:
        uid = str(cx.abstract_syntax)
        if _may_be_storage(uid):
            level = logging.INFO if uid in accepted else logging.WARNING
            key = (level, uid_names(offered[cx.context_id]))
            refused.setdefault(key, []).append(uid)

    caller = peer_title(assoc)
    for (level, syntaxes), classes in refused.items():
        logger.log(
            level,
            "Refused storage contexts from %s for %s. The sender offered %s",
            caller,
            uid_names(classes),
            syntaxes,
            extra={"operation": "ASSOCIATE", "calling_ae": caller},
        )


def handle_rejected(event: Event) -> None:
    """Handle EVT_REJECTED: log an association refused because too many are open.

    pynetdicom reports a refusal at INFO only, which the gateway does not show.
    """
    answer = event.assoc.acceptor.primitive
    if (answer.result_source, answer.diagnostic) == _LOCAL_LIMIT_EXCEEDED:  # type: ignore[union-attr]
        caller = peer_title(event.assoc)
        logger.warning(
            "Refused an association from %s, because the limit of %d open associations is reached",
            caller,
            event.assoc.ae.maximum_associations,
            extra={"operation": "ASSOCIATE", "calling_ae": caller},
        )


def handle_sent(event: Event) -> None:
    """Handle EVT_DIMSE_SENT and EVT_PDU_SENT: count the idle time of the peer from now.

    pynetdicom counts it from the last data that the peer sent, and so counts the
    time that a handler takes. It would abort the association straight after a long
    operation. EVT_DIMSE_SENT comes before pynetdicom checks the time again, and
    EVT_PDU_SENT covers a slow peer that is still taking the answer. pynetdicom has no
    public way to restart its timer.
    """
    event.assoc.dul._idle_timer.restart()


def peer_title(assoc: Association) -> str:
    """Return the AE title of the other end of an association, for the log."""
    title = str((assoc.acceptor if assoc.is_requestor else assoc.requestor).ae_title)
    return "".join(c if c.isprintable() else "?" for c in title).strip()


def uid_names(uids: Iterable[str]) -> str:
    """Return the names of SOP classes or transfer syntaxes, for the log.

    An unknown UID appears as it is, but only if it looks like a UID.
    """
    names = (UID(str(uid)).name if _UID.fullmatch(str(uid)) else "an invalid UID" for uid in uids)
    return ", ".join(dict.fromkeys(names))


def _may_be_storage(uid: str) -> bool:
    """Return whether a SOP class is for storage, or unknown and so could be."""
    name = UID(uid).name
    return (
        uid in _STORAGE_CLASSES or name == uid or ("Storage" in name and "Commitment" not in name)
    )
