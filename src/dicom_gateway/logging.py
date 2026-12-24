"""Structured logging configuration."""

from __future__ import annotations

import logging
import re
import sys
import warnings

import pydicom.config
import pynetdicom._config
from pythonjsonlogger.json import JsonFormatter

# Messages from pynetdicom whose text describes the network or the negotiation.
# Others can quote a dataset, an identifier or the text of any exception.
_SAFE_PYNETDICOM_MESSAGE = re.compile(
    r"(No presentation context for|No accepted presentation contexts|Unknown Move Destination:"
    r"|Move SCP: Unable to associate|C-STORE sub-operation failed|Association (Rejected|Aborted)"
    r"|Aborting Association|Result: |Reason: |Association request failed|TCP Initialisation Error"
    r"|Connection closed|Network timeout reached|(ACSE|DIMSE) timeout reached"
    r"|Failed (to encode|encoding)|The C-MOVE request handler yielded more than)"
)


class _PynetdicomFilter(logging.Filter):
    """Keeps patient data out of the pynetdicom messages that the gateway logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, BaseException):
            kind = f": {type(record.msg).__name__}"
        elif _SAFE_PYNETDICOM_MESSAGE.match(record.getMessage()):
            kind = None
        else:
            kind = ""
        if kind is not None:
            place = f"{record.module}.{record.funcName}, line {record.lineno}"
            record.msg = f"pynetdicom reported a problem in {place}{kind}"
            record.args = None
        record.exc_info = record.exc_text = None
        return True


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    """Configure the root logger for the gateway.

    For the whole process, this also turns off httpx request logging and
    pydicom's value checks and warnings, because their text holds query and
    result values. It shows pynetdicom warnings and errors, but replaces the
    text of any that could hold such a value. A program that embeds the gateway
    and wants to keep them should set up its own logging instead of calling this.

    Args:
        level: Log level name (DEBUG, INFO, WARNING, ERROR, CRITICAL).
        fmt: Output format — ``json`` for structured JSON lines,
             ``text`` for human-readable output.
    """
    # pydicom quotes the value it checked in a warning, which Python prints to stderr.
    pydicom.config.settings.reading_validation_mode = pydicom.config.IGNORE
    pydicom.config.settings.writing_validation_mode = pydicom.config.IGNORE
    warnings.filterwarnings("ignore", module=r"pydicom\b")

    # httpx logs every request URL at INFO. A search URL holds patient identifiers.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)

    # pynetdicom logs query and result values at INFO and DEBUG.
    pynetdicom._config.LOG_REQUEST_IDENTIFIERS = False
    pynetdicom._config.LOG_RESPONSE_IDENTIFIERS = False
    network = logging.getLogger("pynetdicom")
    network.setLevel(logging.WARNING)

    root = logging.getLogger("dicom_gateway")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    if root.handlers:
        return

    handler = logging.StreamHandler(sys.stdout)

    formatter: logging.Formatter
    if fmt == "json":
        formatter = JsonFormatter(
            fmt="%(asctime)s %(name)s %(levelname)s %(message)s",
            rename_fields={
                "asctime": "timestamp",
                "levelname": "level",
            },
        )
    else:
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )

    handler.setFormatter(formatter)
    root.addHandler(handler)

    network_handler = logging.StreamHandler(sys.stdout)
    network_handler.setFormatter(formatter)
    network_handler.addFilter(_PynetdicomFilter())
    network.addHandler(network_handler)
