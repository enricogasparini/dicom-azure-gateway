"""Integration test: a peer that stops reading loses its association, and a slow one does not."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pynetdicom.association
import pytest
from pydicom.dataset import Dataset
from pydicom.uid import ExplicitVRLittleEndian
from pynetdicom import AE, evt
from pynetdicom.association import Association

from dicom_gateway.scp.stalled import _LimitedSocket, wait_for_slow_destination

from .conftest import FIND, MOVE, Bench, gateway_log, identifier
from .fake_dicomweb import SECONDARY_CAPTURE, FakeDicomWeb, make_instance

LIMIT = 3.0
STUDY = "1.2.826.0.1.1"
RESULTS = 200


@pytest.fixture
def wake() -> Iterator[threading.Event]:
    """Set at the end, so that a peer that stopped reading can end in every case."""
    event = threading.Event()
    yield event
    event.set()


def _use_ethernet_segments(listener: socket.socket) -> None:
    """Replace the 64 KB segments of a loopback connection.

    A full receiver takes no more data until it has room for a whole segment.
    """
    listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 1460)


def _use_small_receive_buffer(sock: socket.socket) -> None:
    """Let a slow reader show its progress often.

    A full receiver reports nothing until it has freed part of its buffer. A small one
    keeps that time far below LIMIT, even on a busy machine.
    """
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)


@pytest.fixture
def limited(bench: Bench) -> Bench:
    bench.server._ae.network_timeout = LIMIT
    bench.server._ae.dimse_timeout = LIMIT
    # Small buffers fill up quickly. Accepted sockets inherit this one.
    assert bench.server._server is not None
    _use_ethernet_segments(bench.server._server.socket)
    bench.server._server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
    return bench


def _return_many_results(backend: FakeDicomWeb) -> None:
    def page(method: str, path: str) -> tuple[int, bytes]:
        params = backend.requests[-1][2]
        first = int(params["offset"])
        results = [
            {
                "0020000D": {"vr": "UI", "Value": [f"{STUDY}.{n}"]},
                "00081030": {"vr": "LO", "Value": ["D" * 4000]},
            }
            for n in range(first, min(first + int(params["limit"]), RESULTS))
        ]
        return (200, json.dumps(results).encode()) if results else (204, b"")

    backend.override = page


def _search(port: int, on_data: Callable[[Any], None]) -> tuple[Any, Any, list[Any]]:
    """Run a search in the background with a client that calls on_data for each PDU."""
    client = AE(ae_title="SLOW_SCU")
    client.add_requested_context(FIND["study"])
    assoc = client.associate(
        "127.0.0.1",
        port,
        evt_handlers=[
            (evt.EVT_CONN_OPEN, lambda e: _use_small_receive_buffer(e.assoc.dul.socket.socket)),
            (evt.EVT_PDU_RECV, on_data),
        ],
    )
    assert assoc.is_established
    statuses: list[Any] = []

    def run() -> None:
        query = identifier("STUDY", StudyInstanceUID="", StudyDescription="")
        statuses.extend(status for status, _ in assoc.send_c_find(query, FIND["study"]))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return assoc, thread, statuses


def _open(bench: Bench) -> int:
    return len(bench.server._ae.active_associations)


def _ends(bench: Bench, within: float) -> bool:
    deadline = time.monotonic() + within
    while _open(bench) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not _open(bench)


@pytest.mark.integration
class TestClient:
    def test_client_that_stops_reading_loses_its_association(
        self,
        limited: Bench,
        backend: FakeDicomWeb,
        wake: threading.Event,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        _return_many_results(backend)
        limited.server._ae.maximum_associations = 1
        # The first PDU is the answer to the association request.
        received: list[None] = []

        def stop_reading(event: Any) -> None:
            received.append(None)
            if len(received) > 3:
                wake.wait()

        _search(limited.port, stop_reading)

        assert _ends(limited, within=8 * LIMIT)
        assert "SLOW_SCU, because it took no data for 3 seconds" in gateway_log(caplog)
        assert "DDDD" not in caplog.text
        assert STUDY not in gateway_log(caplog)
        limited.associate(FIND["study"]).release()  # the slot is free

    def test_slow_client_receives_every_result(
        self, limited: Bench, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        _return_many_results(backend)
        started = time.monotonic()

        assoc, thread, statuses = _search(limited.port, lambda event: time.sleep(0.02))
        thread.join(60)

        assert time.monotonic() - started > 1.5 * LIMIT
        assert len(statuses) == RESULTS + 1
        assert statuses[-1].Status == 0x0000
        assert "took no data" not in gateway_log(caplog)
        time.sleep(LIMIT / 4)  # an abort would arrive after the results
        assert assoc.is_established
        assoc.release()

    def test_data_still_on_its_way_does_not_count_as_silence(
        self, limited: Bench, backend: FakeDicomWeb
    ) -> None:
        # The send buffer holds the last results, which take the client longer than the limit.
        assert limited.server._server is not None
        limited.server._server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 200_000)
        _return_many_results(backend)
        last_sent: list[float] = []
        limited.server._server.bind(
            evt.EVT_PDU_SENT, lambda event: last_sent.append(time.monotonic())
        )

        assoc, thread, statuses = _search(limited.port, lambda event: time.sleep(0.03))
        thread.join(60)
        finished = time.monotonic()

        assert len(statuses) == RESULTS + 1
        assert statuses[-1].Status == 0x0000
        time.sleep(LIMIT / 4)  # an abort would arrive after the results
        assert assoc.is_established
        assert finished - last_sent[-1] > 1.1 * LIMIT
        assoc.release()


class Destination:
    """A move destination that calls on_data for each PDU, and on_store for each instance."""

    def __init__(self, on_data: Callable[[], None], on_store: Callable[[], None]) -> None:
        self.received = 0

        def store(event: Any) -> int:
            on_store()
            self.received += 1
            return 0x0000

        destination = AE(ae_title="DEST")
        destination.network_timeout = 30
        destination.add_supported_context(SECONDARY_CAPTURE, ExplicitVRLittleEndian)
        self._server = destination.start_server(
            ("127.0.0.1", 0),
            block=False,
            evt_handlers=[
                (evt.EVT_C_STORE, store),
                (evt.EVT_PDU_RECV, lambda event: on_data()),
            ],
        )
        _use_ethernet_segments(self._server.socket)
        _use_small_receive_buffer(self._server.socket)
        self.address = ("127.0.0.1", self._server.server_address[1])

    def drop_connection(self) -> None:
        """Close the TCP connection without an abort."""
        sock = self._server.active_associations[0].dul.socket.socket
        sock.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        self._server.shutdown()


def _trickle(sock: socket.socket, stop: threading.Event) -> None:
    """Send a byte now and then, until the other end closes the connection."""
    while not stop.wait(0.2):
        try:
            sock.sendall(b"\x00")
        except OSError:
            return


def _move(bench: Bench, backend: FakeDicomWeb, destination: Destination) -> Dataset | None:
    """Move one instance of 8 MB. Return the final response, or None after 30 seconds."""
    backend.instances = [
        make_instance(StudyInstanceUID=STUDY, Rows=4000, Columns=2000, PixelData=bytes(8_000_000))
    ]
    bench.server._config.move_destinations["DEST"] = destination.address
    client = AE(ae_title="TEST_SCU")
    client.add_requested_context(MOVE["study"])
    assoc = client.associate("127.0.0.1", bench.port)
    responses: list[Dataset] = []

    def run() -> None:
        query = identifier("STUDY", StudyInstanceUID=STUDY)
        responses.extend(s for s, _ in assoc.send_c_move(query, "DEST", MOVE["study"]))
        assoc.release()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(30)
    return None if thread.is_alive() else responses[-1]


@pytest.mark.integration
class TestDestination:
    def test_destination_that_stops_reading_ends_the_move(
        self,
        limited: Bench,
        backend: FakeDicomWeb,
        wake: threading.Event,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        received: list[None] = []

        def stop_reading() -> None:
            received.append(None)
            if len(received) > 3:
                wake.wait()

        destination = Destination(stop_reading, lambda: None)

        final = _move(limited, backend, destination)

        assert final is not None
        assert final.Status == 0xA702
        assert final.NumberOfFailedSuboperations == 1
        assert _ends(limited, within=8 * LIMIT)
        assert "DEST, because it took no data for 3 seconds" in gateway_log(caplog)
        assert "SYNTH" not in gateway_log(caplog).upper()
        wake.set()
        destination.close()

    def test_slow_destination_receives_the_instance(
        self, limited: Bench, backend: FakeDicomWeb
    ) -> None:
        # The destination takes 16 KB at a time.
        destination = Destination(lambda: time.sleep(0.01), lambda: None)
        started = time.monotonic()

        final = _move(limited, backend, destination)

        assert time.monotonic() - started > 1.5 * LIMIT
        assert final is not None
        assert final.Status == 0x0000
        assert destination.received == 1
        destination.close()

    def test_destination_that_never_answers_ends_the_move(
        self, limited: Bench, backend: FakeDicomWeb, wake: threading.Event
    ) -> None:
        destination = Destination(lambda: None, lambda: wake.wait() and None)
        started = time.monotonic()

        final = _move(limited, backend, destination)

        assert final is not None
        assert final.Status == 0xA702
        assert time.monotonic() - started < 8 * LIMIT
        wake.set()
        destination.close()

    def test_connection_that_drops_while_an_instance_is_encoded_ends_the_move(
        self, limited: Bench, backend: FakeDicomWeb, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        destination = Destination(lambda: None, lambda: None)
        encode = pynetdicom.association.encode
        dropped: list[None] = []

        def drop_then_encode(ds: Dataset, *args: Any) -> bytes | None:
            if "PixelData" in ds:
                destination.drop_connection()
                time.sleep(LIMIT / 3)  # the gateway notices, and stops its network thread
                dropped.append(None)
            return encode(ds, *args)

        monkeypatch.setattr("pynetdicom.association.encode", drop_then_encode)

        final = _move(limited, backend, destination)

        assert dropped
        assert final is not None
        assert final.Status == 0xA702
        assert _ends(limited, within=2 * LIMIT)
        destination.close()

    def test_destination_that_trickles_its_answer_ends_the_move(
        self, limited: Bench, backend: FakeDicomWeb, wake: threading.Event
    ) -> None:
        def answer() -> None:
            sock = destination._server.active_associations[0].dul.socket.socket
            sock.sendall(b"\x04\x00\x00\x00\x10\x00")  # announces 4096 bytes
            _trickle(sock, wake)

        destination = Destination(lambda: None, answer)

        final = _move(limited, backend, destination)

        assert final is not None
        assert final.Status == 0xA702
        assert _ends(limited, within=2 * LIMIT)
        wake.set()
        destination.close()


@pytest.mark.integration
class TestUnfinishedMessages:
    """A peer that stops sending part way through a message."""

    def test_unfinished_association_request_ends(
        self, limited: Bench, caplog: pytest.LogCaptureFixture
    ) -> None:
        limited.server._ae.acse_timeout = LIMIT
        with socket.create_connection(("127.0.0.1", limited.port)) as peer:
            peer.sendall(b"\x01\x00\x00\x00\x01\x00")  # announces 256 bytes
            time.sleep(LIMIT / 4)
            assert _open(limited) == 1
            assert _ends(limited, within=8 * LIMIT)
        assert (
            "with an unknown peer, because it stopped part way through a message for 3 seconds"
            in gateway_log(caplog)
        )

    def test_association_request_that_trickles_in_ends(
        self, limited: Bench, wake: threading.Event
    ) -> None:
        limited.server._ae.acse_timeout = LIMIT
        with socket.create_connection(("127.0.0.1", limited.port)) as peer:
            peer.sendall(b"\x01\x00\x00\x00\x10\x00")  # announces 4096 bytes
            threading.Thread(target=_trickle, args=(peer, wake), daemon=True).start()
            time.sleep(LIMIT / 4)
            assert _open(limited) == 1
            assert _ends(limited, within=3 * LIMIT)

    def test_unfinished_message_ends_the_association(
        self, limited: Bench, caplog: pytest.LogCaptureFixture
    ) -> None:
        assoc = limited.associate(FIND["study"])
        assoc.dul.socket.socket.sendall(b"\x04\x00\x00\x00\x01\x00")
        assert _ends(limited, within=8 * LIMIT)
        assert "TEST_SCU, because it stopped part way" in gateway_log(caplog)

    def test_slow_sender_stores_its_instance(self, limited: Bench, backend: FakeDicomWeb) -> None:
        ds = make_instance()
        assoc = limited.associate(ds.SOPClassUID)
        transport = assoc.dul.socket

        def send_slowly(data: bytes) -> None:
            for start in range(0, len(data), 64):
                transport.socket.sendall(data[start : start + 64])
                time.sleep(LIMIT / 4)

        transport.send = send_slowly
        started = time.monotonic()
        assert assoc.send_c_store(ds).Status == 0x0000
        assert time.monotonic() - started > 2 * LIMIT
        assert backend.instances[0].SOPInstanceUID == ds.SOPInstanceUID
        del transport.send
        assoc.release()


def test_progress_counts_even_if_the_send_buffer_stays_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dicom_gateway.scp.stalled._CHECK_SECS", 0.05)
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        server.bind(("127.0.0.1", 0))
        server.listen()
        ours = socket.create_connection(server.getsockname())
        ours.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 131072)
        peer, _ = server.accept()
    data = bytes(range(256)) * 1600
    received = bytearray()

    def read() -> None:
        # So slow that the send buffer has no room again before the limit.
        while len(received) < len(data):
            time.sleep(0.02)
            received.extend(peer.recv(2048))

    with _LimitedSocket(ours.detach(), Association(AE(), "requestor"), 0.5) as limited, peer:
        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        assert limited.send(data) == len(data)
        thread.join(20)
    assert bytes(received) == data


@pytest.mark.parametrize("errors", [2, None])
def test_full_buffer_after_the_check_is_tried_again_within_the_limit(
    monkeypatch: pytest.MonkeyPatch, errors: int | None
) -> None:
    ours, peer = socket.socketpair()
    send = socket.socket.send
    calls: list[None] = []

    def fail_first(self: socket.socket, *args: Any) -> int:
        calls.append(None)
        if errors is None or len(calls) <= errors:
            raise BlockingIOError
        return send(self, *args)

    with _LimitedSocket(ours.detach(), Association(AE(), "requestor"), 0.5) as limited, peer:
        monkeypatch.setattr(socket.socket, "send", fail_first)
        if errors is None:
            with pytest.raises(TimeoutError):
                limited.send(b"data")
            assert len(calls) < 100  # it pauses between attempts
        else:
            assert limited.send(b"data") == 4
            assert peer.recv(10) == b"data"


def test_send_gives_up_once_the_association_has_ended() -> None:
    ours, peer = socket.socketpair()
    assoc = Association(AE(), "requestor")
    with _LimitedSocket(ours.detach(), assoc, 60) as limited, peer:
        threading.Timer(0.3, setattr, (assoc, "_kill", True)).start()
        started = time.monotonic()
        with pytest.raises(ConnectionAbortedError):
            limited.send(bytes(10_000_000))
        assert time.monotonic() - started < 10


@pytest.mark.integration
class TestLastMessage:
    """pynetdicom sends an abort or a release reply after it has ended the association."""

    def test_silent_client_receives_an_abort(self, limited: Bench) -> None:
        limited.server._ae.network_timeout = 0.5
        received: list[str] = []
        client = AE(ae_title="TEST_SCU")
        client.add_requested_context(FIND["study"])
        client.associate("127.0.0.1", limited.port, evt_handlers=[_record_pdus(received)])

        assert _ends(limited, within=2 * LIMIT)
        assert _arrives("A_ABORT_RQ", received)

    def test_client_that_releases_receives_a_reply(self, limited: Bench) -> None:
        received: list[str] = []
        client = AE(ae_title="TEST_SCU")
        client.add_requested_context(FIND["study"])
        assoc = client.associate("127.0.0.1", limited.port, evt_handlers=[_record_pdus(received)])

        assoc.release()

        assert received[-1] == "A_RELEASE_RP"
        assert assoc.is_released

    def test_destination_that_never_answers_receives_an_abort(
        self, limited: Bench, backend: FakeDicomWeb, wake: threading.Event
    ) -> None:
        received: list[str] = []
        destination = Destination(lambda: None, lambda: wake.wait() and None)
        destination._server.bind(*_record_pdus(received))

        final = _move(limited, backend, destination)

        assert final is not None
        assert final.Status == 0xA702
        assert _arrives("A_ABORT_RQ", received)
        wake.set()
        destination.close()

    def test_destination_that_releases_receives_a_reply(self) -> None:
        received: list[str] = []
        destination = Destination(lambda: None, lambda: None)
        destination._server.bind(*_record_pdus(received))
        gateway = AE(ae_title="GATEWAY")
        gateway.add_requested_context(SECONDARY_CAPTURE, ExplicitVRLittleEndian)
        gateway.associate(
            *destination.address, evt_handlers=[(evt.EVT_CONN_OPEN, wait_for_slow_destination)]
        )

        destination._server.active_associations[0].release()

        assert _arrives("A_RELEASE_RP", received)
        destination.close()


def _record_pdus(received: list[str]) -> tuple[Any, Callable[[Any], None]]:
    return evt.EVT_PDU_RECV, lambda event: received.append(type(event.pdu).__name__)


def _arrives(pdu: str, received: list[str]) -> bool:
    deadline = time.monotonic() + LIMIT
    while pdu not in received and time.monotonic() < deadline:
        time.sleep(0.02)
    return pdu in received
