"""Tests for log output that nothing reads."""

from __future__ import annotations

import json
import logging
import os
import select
import sys
import threading
import time
from collections.abc import Iterator

import pytest

from dicom_gateway import log_output
from dicom_gateway.log_output import LogOutput
from dicom_gateway.logging import configure_logging

pytestmark = pytest.mark.skipif(not hasattr(select, "poll"), reason="needs poll()")


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[int, int]]:
    monkeypatch.setattr(log_output, "_WAIT_SECS", 0.1)
    reader, writer = os.pipe()
    yield reader, writer
    os.close(reader)
    os.close(writer)


def _read_all(reader: int) -> str:
    data = b""
    while select.select([reader], [], [], 0)[0]:
        data += os.read(reader, 65536)
    return data.decode()


def _output(writer: int) -> LogOutput:
    return LogOutput(writer, lambda count: f"dropped {count}\n")


class TestLogOutput:
    def test_writes_at_once(self, pipe: tuple[int, int]) -> None:
        reader, writer = pipe
        output = _output(writer)
        output.write("first \u00e9\n")
        assert _read_all(reader) == "first \u00e9\n"
        long_line = "x" * 20000 + "\n"  # more than one write to a pipe can take
        output.write(long_line)
        assert _read_all(reader) == long_line

    def test_counts_every_line_that_it_drops(self, pipe: tuple[int, int]) -> None:
        reader, writer = pipe
        output = _output(writer)
        total = 5000
        started = time.monotonic()
        for number in range(total):
            output.write(f"line {number} {'x' * 100}\n")
        assert time.monotonic() - started < 5  # it waits once, not for each line

        # The line that the full pipe cut short ends before the notice starts.
        before = _read_all(reader)
        output.write("after\n")
        lines = (before + _read_all(reader)).splitlines()
        *kept, notice, last = lines
        assert last == "after"
        assert all(line.startswith(f"line {n} ") for n, line in enumerate(kept))
        assert all(line.endswith("x" * 100) for line in kept)
        assert notice == f"dropped {total - len(kept)}"

        output.write("next\n")
        assert _read_all(reader) == "next\n"

    def test_waits_for_a_reader_that_is_only_busy(
        self, pipe: tuple[int, int], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        reader, writer = pipe
        monkeypatch.setattr(log_output, "_WAIT_SECS", 30)
        received: list[bytes] = []

        def read() -> None:
            while sum(chunk.count(b"\n") for chunk in received) < 2000:
                received.append(os.read(reader, 4096))
                time.sleep(0.001)

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        output = _output(writer)
        for number in range(2000):
            output.write(f"line {number} {'x' * 100}\n")
        thread.join(timeout=10)
        lines = b"".join(received).decode().splitlines()
        assert [int(line.split()[1]) for line in lines] == list(range(2000))


def test_dropped_lines_are_reported_in_the_log_format(
    pipe: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    reader, writer = pipe
    for name in ("dicom_gateway", "pynetdicom"):
        monkeypatch.setattr(logging.getLogger(name), "handlers", [])
    with open(writer, "w", closefd=False) as stdout:
        monkeypatch.setattr(sys, "stdout", stdout)
        configure_logging(level="INFO", fmt="json")
    gateway, network = (logging.getLogger(n) for n in ("dicom_gateway.x", "pynetdicom.x"))
    for _ in range(1000):
        gateway.info("x" * 100)
        network.warning("Association Aborted")
    before = _read_all(reader)
    gateway.info("after")

    entries = [json.loads(line) for line in (before + _read_all(reader)).splitlines()]
    *kept, notice, last = entries
    assert last["message"] == "after"
    assert notice["level"] == "WARNING"
    assert notice["dropped_lines"] == 2000 - len(kept)
    assert notice["message"].startswith(f"Dropped {2000 - len(kept)} log lines")
