"""End an association whose peer stops reading, however long a slow peer takes.

pynetdicom sends without a time limit, so a peer that keeps its connection open but
reads nothing would hold an association for ever. A socket timeout would also limit
each receive, and TCP_USER_TIMEOUT also ends some connections to a peer that reads
in bursts. This module therefore measures what the peer has taken.
"""

from __future__ import annotations

import logging
import queue
import select
import socket
import struct
import sys
import time
from typing import TYPE_CHECKING, Any, NoReturn

from dicom_gateway.scp.association import peer_title

if TYPE_CHECKING:
    from pynetdicom.association import Association
    from pynetdicom.events import Event

logger = logging.getLogger(__name__)

# Send only what fits, instead of waiting inside the call. Windows has no such flag.
_DONT_WAIT = getattr(socket, "MSG_DONTWAIT", 0)

# How often to check whether the peer has taken more data.
_CHECK_SECS = 0.5


def limit_sends(event: Event) -> None:
    """Handle EVT_CONN_OPEN: limit each send by the network timeout of the gateway.

    pynetdicom has no setting for this, so put another socket in place of its own.
    """
    transport = event.assoc.dul.socket
    transport.socket = _LimitedSocket(  # type: ignore[union-attr]
        transport.socket.detach(),  # type: ignore[union-attr]
        event.assoc,
        event.assoc.ae.network_timeout,
    )


def wait_for_slow_destination(event: Event) -> None:
    """Handle EVT_CONN_OPEN: limit each send, and start the wait for an answer after it.

    pynetdicom counts the DIMSE timeout from the moment that it queues an instance. A
    destination on a slow network could not take a large one in that time.
    """
    limit_sends(event)
    event.assoc.dimse.msg_queue = _AnswerQueue(event.assoc)


class _LimitedSocket(socket.socket):
    """A blocking socket whose ``send`` fails if the peer takes nothing for some time."""

    def __init__(self, fileno: int, assoc: Association, limit: float | None) -> None:
        super().__init__(fileno=fileno)
        self._assoc = assoc
        self._limit = limit
        self.is_sending = False

    def send(self, data: bytes, flags: int = 0) -> int:  # type: ignore[override]
        """Send all the data."""
        self.is_sending = True
        try:
            view = memoryview(data)
            sent = 0
            while sent < len(view):
                self._wait_until_writable()
                sent += super().send(view[sent:], flags | _DONT_WAIT)
            return sent
        finally:
            self.is_sending = False

    def _wait_until_writable(self) -> None:
        waiting = self.bytes_waiting()
        since = time.monotonic()
        while not select.select([], [self], [], _CHECK_SECS)[1]:
            left = self.bytes_waiting()
            if left < waiting:
                since = time.monotonic()
            elif self._limit is not None and time.monotonic() - since >= self._limit:
                self._give_up("it took no data")
            waiting = left

    def _give_up(self, reason: str) -> NoReturn:
        peer = peer_title(self._assoc)
        logger.warning(
            "Closed the association with %s, because %s for %g seconds",
            peer,
            reason,
            self._limit,
            extra={"operation": "ASSOCIATE", "peer_ae": peer},
        )
        raise TimeoutError(reason)

    def bytes_waiting(self) -> int:
        """Return how much sent data the peer has not acknowledged, where the system says."""
        if sys.platform == "win32":
            return 0
        import fcntl
        import termios

        (count,) = struct.unpack("i", fcntl.ioctl(self, termios.TIOCOUTQ, bytes(4)))
        return int(count)


class _AnswerQueue(queue.Queue[Any]):
    """Received messages. The time limit on a ``get`` starts once the peer has the request."""

    def __init__(self, assoc: Association) -> None:
        super().__init__()
        self._assoc = assoc

    def get(self, block: bool = True, timeout: float | None = None) -> Any:
        if not block or timeout is None:
            return super().get(block, timeout)
        waiting = self._bytes_waiting()
        since = time.monotonic()
        while True:
            try:
                return super().get(timeout=min(timeout, _CHECK_SECS))
            except queue.Empty:
                left = self._bytes_waiting()
                if left is None or (waiting is not None and left < waiting):
                    since = time.monotonic()
                elif time.monotonic() - since >= timeout:
                    raise
                waiting = left

    def _bytes_waiting(self) -> int | None:
        """Return how much of the request is on its way, or None if some is not sent yet."""
        dul = self._assoc.dul
        sock = dul.socket.socket if dul.socket else None
        if not isinstance(sock, _LimitedSocket) or sock.fileno() < 0:
            return 0
        if sock.is_sending or not dul.to_provider_queue.empty():
            return None
        try:
            return sock.bytes_waiting()
        except (OSError, ValueError):  # closed by the other thread
            return 0
