"""Shared error logging for the SCP handlers."""

from __future__ import annotations

import logging
import traceback


def log_unexpected_error(
    logger: logging.Logger, message: str, exc: Exception, extra: dict[str, str]
) -> None:
    """Log an unexpected error by type and location, without its text.

    The text of an error that the gateway did not raise itself may hold
    patient identifiers, so ``logger.exception`` is not safe here.
    """
    logger.error(
        "%s: %s\n%s",
        message,
        type(exc).__name__,
        "".join(traceback.format_tb(exc.__traceback__)),
        extra=extra,
    )
