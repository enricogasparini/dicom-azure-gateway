"""End an association whose peer stops part way, and keep one that is only slow.

pynetdicom sends and receives without a time limit, so a peer that keeps its connection
open but stops reading, or stops part way through a message, would hold an association
for ever. A socket timeout counts only the free space in the send buffer, and
TCP_USER_TIMEOUT also ends some connections to a peer that reads in bursts. This module
therefore measures what the peer has taken. TCP reports that only when the peer has freed
part of its receive buffer, so the limit must be long enough for a slow peer to do that.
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

# How often to check for progress, and whether the association has ended.
_CHECK_SECS = 0.5

# The pause before another attempt, if the send buffer turns out to be full.
_RETRY_SECS = 0.05


def limit_transfers(event: Event) -> None:
    """Handle EVT_CONN_OPEN: limit each send and receive by the network timeout of the gateway.

    pynetdicom has no setting for this, so put another socket in place of its own.
    """
    transport = event.assoc.dul.socket
    transport.socket = _LimitedSocket(  # type: ignore[union-attr]
        transport.socket.detach(),  # type: ignore[union-attr]
        event.assoc,
        event.assoc.ae.network_timeout,
    )
    _count_idle_time_from_last_progress(event.assoc)


def _count_idle_time_from_last_progress(assoc: Association) -> None:
    """Restart the idle time of the peer whenever it takes data that was sent earlier.

    The system can hold the end of an answer long after pynetdicom has sent it, while a
    slow peer still takes it. pynetdicom calls this check often while no handler runs.
    """
    dul = assoc.dul
    has_expired = dul.idle_timer_expired
    waiting = 0

    def idle_timer_expired() -> bool:
        nonlocal waiting
        left = _bytes_waiting(assoc)
        if left < waiting:
            dul._idle_timer.restart()
        waiting = left
        return has_expired()

    dul.idle_timer_expired = idle_timer_expired  # type: ignore[method-assign]


def _bytes_waiting(assoc: Association) -> int:
    """Return how much sent data the peer has not acknowledged, or 0 if it is gone."""
    transport = assoc.dul.socket
    sock = transport.socket if transport else None
    if not isinstance(sock, _LimitedSocket):
        return 0
    try:
        return sock.bytes_waiting()
    except (OSError, ValueError):  # closed by the other thread
        return 0


def wait_for_slow_destination(event: Event) -> None:
    """Handle EVT_CONN_OPEN: limit each transfer, and start the wait for an answer after it.

    pynetdicom counts the DIMSE timeout from the moment that it queues an instance. A
    destination on a slow network could not take a large one in that time.
    """
    limit_transfers(event)
    event.assoc.dimse.msg_queue = _AnswerQueue(event.assoc)


class _LimitedSocket(socket.socket):
    """A blocking socket whose transfers fail if the peer does nothing for some time."""

    def __init__(self, fileno: int, assoc: Association, limit: float | None) -> None:
        super().__init__(fileno=fileno)
        self._assoc = assoc
        self._limit = limit
        self._ended_at: float | None = None
        self.is_sending = False

    def send(self, data: bytes, flags: int = 0) -> int:  # type: ignore[override]
        """Send all the data."""
        self.is_sending = True
        try:
            view = memoryview(data)
            sent = 0
            waiting = self.bytes_waiting()
            since = time.monotonic()
            while sent < len(view):
                if select.select([], [self], [], _CHECK_SECS)[1]:
                    try:
                        sent += super().send(view[sent:], flags | _DONT_WAIT)
                    except BlockingIOError:  # no room after all
                        time.sleep(_RETRY_SECS)
                    else:
                        waiting = self.bytes_waiting()
                        since = time.monotonic()
                        continue
                # Not before the first attempt: the last message, such as an abort, goes
                # out after the association has ended.
                self._stop_if_ended()
                left = self.bytes_waiting()
                if left < waiting:
                    since = time.monotonic()
                elif self._limit is not None and time.monotonic() - since >= self._limit:
                    self._give_up("it took no data")
                waiting = left
            return sent
        finally:
            self.is_sending = False

    def recv(self, size: int, flags: int = 0) -> bytes:
        """Receive part of a message.

        pynetdicom calls this only when a message has begun to arrive, so an idle peer
        does not reach the limit here. Each part counts as a sign of life.
        """
        since = time.monotonic()
        while not select.select([self], [], [], _CHECK_SECS)[0]:
            self._stop_if_ended()
            if self._limit is not None and time.monotonic() - since >= self._limit:
                self._give_up("it stopped part way through a message")
        data = super().recv(size, flags)
        if data:  # otherwise the peer has closed the connection, as it should
            self._stop_if_ended()
            self._assoc.dul._idle_timer.restart()
        return data

    def _stop_if_ended(self) -> None:
        """Fail if the association ended a moment ago, because its thread waits for this one.

        The short delay lets the last messages through, such as an abort.
        """
        if not self._assoc._kill:
            return
        if self._ended_at is None:
            self._ended_at = time.monotonic()
        elif time.monotonic() - self._ended_at >= _CHECK_SECS:
            raise ConnectionAbortedError("the association has ended")

    def _give_up(self, reason: str) -> NoReturn:
        peer = peer_title(self._assoc)
        logger.warning(
            "Closed the association with %s, because %s for %g seconds",
            peer or "an unknown peer",  # it stopped before it gave its title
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
        if not dul.is_alive():  # the connection has closed, so nothing sends the rest
            return 0
        sock = dul.socket.socket if dul.socket else None
        if isinstance(sock, _LimitedSocket) and (
            sock.is_sending or not dul.to_provider_queue.empty()
        ):
            return None
        return _bytes_waiting(self._assoc)
