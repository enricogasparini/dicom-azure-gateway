"""C-MOVE SCP handler — retrieve via WADO-RS and forward to destination."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from io import BytesIO
from typing import TYPE_CHECKING, Any

from pydicom import dcmread
from pydicom.dataset import Dataset
from pydicom.pixels.utils import get_expected_length
from pydicom.uid import UID
from pynetdicom import StoragePresentationContexts, build_context, evt
from pynetdicom.sop_class import (  # type: ignore[attr-defined]
    PatientRootQueryRetrieveInformationModelMove,
)

from dicom_gateway.dicomweb.errors import DICOMWebError, WadoError
from dicom_gateway.mapping.query import IdentifierError, move_filters
from dicom_gateway.mapping.status import (
    CANCEL,
    FAILURE,
    IDENTIFIER_REFUSED,
    MOVE_MATCHES_UNKNOWN,
    PENDING,
)
from dicom_gateway.scp.association import uid_names
from dicom_gateway.scp.errors import log_unexpected_error
from dicom_gateway.scp.results import extract_uid, first_value, is_in_scope
from dicom_gateway.scp.stalled import wait_for_slow_destination
from dicom_gateway.transfer_syntaxes import CONVERTIBLE_SYNTAXES, EXACT_SYNTAXES

if TYPE_CHECKING:
    from pynetdicom.events import Event

    from dicom_gateway.dicomweb.client import DICOMWebClient

logger = logging.getLogger(__name__)

# DICOM allows this many presentation contexts in one association.
_MAX_CONTEXTS = 128

_SOP_CLASS_TAG = "00080016"


def handle_move(
    event: Event,
    client: DICOMWebClient,
    move_destinations: dict[str, tuple[str, int]],
) -> Iterator[tuple[str, int] | tuple[str, int, dict[str, Any]] | int | tuple[int, Dataset | None]]:
    """Handle EVT_C_MOVE: discover instances via QIDO-RS, retrieve via WADO-RS.

    Refuses a request whose keys do not limit it as DICOM requires, before any
    search.

    Yields in the order pynetdicom expects:
    1. (address, port) of the destination, with options for the association
    2. Number of instances to send
    3. For each instance: (status, dataset) tuples
    """
    dest_ae: str | bytes | None = event.move_destination
    if isinstance(dest_ae, bytes):
        dest_ae = dest_ae.decode(errors="replace")
    if dest_ae is None:
        dest_ae = ""
    dest_ae = dest_ae.strip()

    if dest_ae not in move_destinations:
        logger.warning(
            "Unknown C-MOVE destination: %s",
            dest_ae,
            extra={"operation": "C-MOVE", "move_destination": dest_ae},
        )
        yield (FAILURE, None)
        return

    addr, port = move_destinations[dest_ae]

    # Search before yielding the destination, because the association to it needs
    # the SOP classes of the instances.
    try:
        patient_root = (
            event.request.AffectedSOPClassUID == PatientRootQueryRetrieveInformationModelMove
        )
        _, searches = move_filters(event.identifier, patient_root=patient_root)
        instances: list[dict[str, Any]] = []
        left_out = 0
        cancelled = False
        for filters in searches:
            for instance in client.search_instances(
                query_params={**filters, "includefield": "SOPClassUID"}
            ):
                if is_in_scope(instance, filters):
                    instances.append(instance)
                else:
                    left_out += 1
                # pynetdicom reports a C-CANCEL once only, so remember it.
                if event.is_cancelled:
                    cancelled = True
                    break
            if cancelled:
                break
    except IdentifierError as exc:
        logger.warning("Refused a C-MOVE: %s", exc, extra={"operation": "C-MOVE"})
        yield (addr, port)
        yield from _refused(IDENTIFIER_REFUSED)
        return
    except DICOMWebError as exc:
        logger.exception(
            "QIDO-RS discovery for C-MOVE failed",
            extra={"operation": "C-MOVE"},
        )
        # 0xA701 invites a retry, which cannot help if Azure rejects the search itself.
        final = exc.status_code is not None and not exc.temporary
        yield (addr, port)
        yield from _refused(FAILURE if final else MOVE_MATCHES_UNKNOWN)
        return
    except Exception as exc:
        log_unexpected_error(
            logger, "QIDO-RS discovery for C-MOVE failed", exc, {"operation": "C-MOVE"}
        )
        yield (addr, port)
        yield from _refused(MOVE_MATCHES_UNKNOWN)
        return

    logger.info(
        "C-MOVE to %s — %d instances to retrieve",
        dest_ae,
        len(instances),
        extra={
            "operation": "C-MOVE",
            "move_destination": dest_ae,
            "instance_count": len(instances),
        },
    )
    if left_out:
        logger.warning(
            "C-MOVE left out %d of %d instances, because their identifiers differ "
            "from the request in upper and lower case",
            left_out,
            left_out + len(instances),
            extra={"operation": "C-MOVE", "move_destination": dest_ae},
        )
        if not instances:
            # Azure holds what the client asked for under another form of the ID,
            # so Success with nothing sent would mislead.
            yield (addr, port)
            yield from _refused(CANCEL if cancelled else FAILURE)
            return

    yield (
        addr,
        port,
        {
            "contexts": _contexts_for(instances),
            "evt_handlers": [
                (evt.EVT_CONN_OPEN, wait_for_slow_destination),
                (evt.EVT_ESTABLISHED, _allow_slow_retrieval),
                (evt.EVT_DIMSE_RECV, _log_store_response),
            ],
        },
    )
    yield len(instances)

    if cancelled:
        yield (CANCEL, None)
        return

    for number, inst_json in enumerate(instances, start=1):
        if event.is_cancelled:
            yield (CANCEL, None)
            return

        try:
            ds = _retrieve(client, inst_json)
            yield (PENDING, ds)

        except DICOMWebError:
            logger.exception(
                "Failed to retrieve instance for C-MOVE (%d of %d)",
                number,
                len(instances),
                extra={"operation": "C-MOVE"},
            )
            yield (FAILURE, None)
        except Exception as exc:  # e.g. bytes that are not a DICOM instance
            log_unexpected_error(
                logger,
                f"Failed to retrieve instance for C-MOVE ({number} of {len(instances)})",
                exc,
                {"operation": "C-MOVE"},
            )
            yield (FAILURE, None)


def _refused(status: int) -> Iterator[int | tuple[int, Dataset | None]]:
    """Yield the count and status that make pynetdicom report a failure.

    pynetdicom answers Success to a count of 0 without reading a status, so the
    count is a placeholder of 1. The client sees it as one failed sub-operation.
    """
    yield 1
    yield (status, None)


def _contexts_for(instances: list[dict[str, Any]]) -> list[Any]:
    """Return presentation contexts for the SOP classes of the instances.

    Fills the rest of the list with common storage classes only if Azure did not
    give the class of every instance.

    A search does not say how Azure holds an instance. Each class therefore also
    has a context for each encoding by itself, as far as the limit allows. An
    instance that the destination cannot take counts as failed.
    """
    found = dict.fromkeys(first_value(instance, _SOP_CLASS_TAG) for instance in instances)
    classes = [uid for uid in found if uid]
    if len(classes) < len(found) or not found:
        common = (str(cx.abstract_syntax) for cx in StoragePresentationContexts)
        classes = list(dict.fromkeys([*classes, *common]))
    elif len(classes) > _MAX_CONTEXTS:
        logger.error(
            "C-MOVE found %d SOP classes, but one association can offer only %d. "
            "The instances of the others will fail: %s",
            len(classes),
            _MAX_CONTEXTS,
            uid_names(classes[_MAX_CONTEXTS:]),
            extra={"operation": "C-MOVE"},
        )
    offers: list[tuple[str, list[str | UID]]] = [
        (uid, list(CONVERTIBLE_SYNTAXES)) for uid in classes
    ]
    offers += [(uid, [syntax]) for syntax in EXACT_SYNTAXES for uid in classes]
    _log_syntaxes_not_offered(offers[max(_MAX_CONTEXTS, len(classes)) :], len(classes))
    return [build_context(uid, syntaxes) for uid, syntaxes in offers[:_MAX_CONTEXTS]]


def _log_syntaxes_not_offered(offers: list[tuple[str, list[str | UID]]], classes: int) -> None:
    """Log the transfer syntaxes that the limit on contexts leaves out of a move."""
    left_out: dict[str, list[str]] = {}
    for uid, syntaxes in offers:
        left_out.setdefault(uid_names(syntaxes), []).append(uid)
    for syntax, uids in left_out.items():
        logger.warning(
            "The C-MOVE did not offer %s for %s, because one association can offer only %d "
            "contexts. An instance in that transfer syntax may fail",
            syntax,
            f"any of the {classes} SOP classes" if len(uids) == classes else uid_names(uids),
            _MAX_CONTEXTS,
            extra={"operation": "C-MOVE"},
        )


def _allow_slow_retrieval(event: Event) -> None:
    """Keep the association to the destination open, however long a retrieval takes.

    The destination is silent then only because it waits for the gateway.
    pynetdicom still limits the wait for each answer to a C-STORE.
    """
    event.assoc.network_timeout = None


def _log_store_response(event: Event) -> None:
    """Log a C-STORE that the move destination did not answer with Success."""
    command = event.message.command_set
    status = command.get("Status", 0)
    if status:
        uid = command.get("AffectedSOPInstanceUID", "unknown")
        logger.warning(
            "The C-MOVE destination answered 0x%04X for %s",
            status,
            uid,
            extra={"operation": "C-MOVE", "sop_instance_uid": str(uid)},
        )


def _retrieve(client: DICOMWebClient, instance: dict[str, Any]) -> Dataset:
    """Retrieve and decode one instance.

    A separate function, so that the encoded copy is gone from memory before
    pynetdicom encodes the dataset again.
    """
    study_uid = extract_uid(instance, "0020000D")
    series_uid = extract_uid(instance, "0020000E")
    instance_uid = extract_uid(instance, "00080018")
    ds = dcmread(BytesIO(client.retrieve_instance(study_uid, series_uid, instance_uid)))
    _check_retrieved(ds, instance_uid)
    return ds


def _check_retrieved(ds: Dataset, instance_uid: str) -> None:
    """Raise if a retrieved dataset is another instance, or lacks some of its pixels."""
    if ds.get("SOPInstanceUID") != instance_uid:
        raise WadoError("WADO-RS returned another instance")

    # The length of compressed pixel data does not follow from its attributes.
    if ds.file_meta.TransferSyntaxUID.is_compressed:
        return
    for keyword in ("PixelData", "FloatPixelData", "DoubleFloatPixelData"):
        if keyword in ds:
            try:
                expected = get_expected_length(ds)
            except (AttributeError, TypeError, ValueError):
                return  # attributes missing, so there is nothing to compare with
            if len(ds[keyword].value or b"") < expected:
                raise WadoError("WADO-RS returned an instance with incomplete pixel data")
