"""Log output that does not hold up the gateway when nothing reads it."""

from __future__ import annotations

import os
import select
import threading
import time
from collections.abc import Callable

# How long a line waits for space. A pipe holds many lines, so a reader that is only
# busy catches up within this time.
_WAIT_SECS = 1.0


class LogOutput:
    """A text stream that leaves out log lines while its file descriptor takes no data.

    A write to a full pipe blocks until something reads the pipe. Every thread that
    logs would then wait, and the transfers with them. Here, one line waits for up to
    a second. After that, the gateway drops lines until there is space again, and
    writes how many it dropped before the next line.

    Writes go straight to the descriptor, so no line waits in memory at an exit.

    Args:
        fd: The file descriptor to write to.
        describe_dropped: Returns the line that reports a number of dropped lines.
    """

    def __init__(self, fd: int, describe_dropped: Callable[[int], str]) -> None:
        self._fd = fd
        self._describe_dropped = describe_dropped
        self._poll = select.poll()
        self._poll.register(fd, select.POLLOUT)
        # The handlers of several loggers share this stream, and each has its own lock.
        self._lock = threading.Lock()
        self._unfinished = b""
        self._dropped = 0
        self._stalled = False

    def write(self, line: str) -> None:
        """Write one log line, or count it as dropped."""
        with self._lock:
            deadline = time.monotonic() + (0 if self._stalled else _WAIT_SECS)
            # A line that was cut short comes first, so that it does not run into this one.
            self._stalled = not self._send(self._unfinished, deadline)
            if not self._stalled and self._dropped:
                notice = self._describe_dropped(self._dropped)
                self._dropped = 0
                self._stalled = not self._send(notice.encode(), deadline)
            if self._stalled:
                self._dropped += 1
            else:
                self._stalled = not self._send(line.encode(errors="backslashreplace"), deadline)

    def flush(self) -> None:
        """Do nothing, because write() keeps nothing back that the descriptor would take."""

    def _send(self, data: bytes, deadline: float) -> bool:
        """Send the data and keep what does not fit. Return whether all of it went."""
        self._unfinished = data
        while self._unfinished:
            wait_ms = max(0.0, deadline - time.monotonic()) * 1000
            if not self._poll.poll(wait_ms):
                return False
            # A pipe that is ready takes this much without blocking.
            sent = os.write(self._fd, self._unfinished[: select.PIPE_BUF])
            self._unfinished = self._unfinished[sent:]
        return True
