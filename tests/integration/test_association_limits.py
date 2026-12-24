"""Integration test: how long an association stays open, and what the log says if it is refused."""

from __future__ import annotations

import time

import pytest

from .conftest import FIND, MOVE, Bench, gateway_log, identifier
from .fake_dicomweb import FakeDicomWeb, make_instance

NETWORK_TIMEOUT = 1.0
SLOW = 2.0  # longer than the timeout


def _slow_down(backend: FakeDicomWeb, step: str) -> None:
    """Make the fake server slow in its first search, or in the retrieval of each instance."""
    waited: list[str] = []

    def wait(method: str, path: str) -> None:
        if path.endswith("/instances") or path.endswith("/studies"):
            if step == "search" and not waited:
                waited.append(path)
                time.sleep(SLOW)
        elif step == "retrieval":
            time.sleep(SLOW)

    backend.override = wait


@pytest.mark.integration
class TestNetworkTimeout:
    @pytest.mark.parametrize("step", ["search", "retrieval"])
    def test_association_still_works_after_a_long_move(
        self, bench: Bench, backend: FakeDicomWeb, step: str
    ) -> None:
        bench.server._ae.network_timeout = NETWORK_TIMEOUT
        ds = make_instance()
        backend.instances = [ds]
        _slow_down(backend, step)
        query = identifier("STUDY", StudyInstanceUID=ds.StudyInstanceUID)
        assoc = bench.associate(MOVE["study"])

        for _ in range(2):
            final = list(assoc.send_c_move(query, "DEST", MOVE["study"]))[-1][0]
            assert final.get("Status") == 0x0000
            assert final.NumberOfCompletedSuboperations == 1
            time.sleep(NETWORK_TIMEOUT / 4)  # an abort would arrive in this time

        assert assoc.is_established
        assoc.release()

    def test_association_still_works_after_a_long_search(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        bench.server._ae.network_timeout = NETWORK_TIMEOUT
        _slow_down(backend, "search")
        assoc = bench.associate(FIND["study"])

        for _ in range(2):
            responses = list(assoc.send_c_find(identifier("STUDY"), FIND["study"]))
            assert responses[-1][0].get("Status") == 0x0000
            time.sleep(NETWORK_TIMEOUT / 4)

        assert assoc.is_established
        assoc.release()

    @pytest.mark.parametrize("operations", [0, 1])
    def test_silent_peer_is_dropped(
        self, bench: Bench, backend: FakeDicomWeb, operations: int
    ) -> None:
        bench.server._ae.network_timeout = NETWORK_TIMEOUT
        _slow_down(backend, "search")
        assoc = bench.associate(FIND["study"])
        for _ in range(operations):
            list(assoc.send_c_find(identifier("STUDY"), FIND["study"]))

        deadline = time.monotonic() + 10 * NETWORK_TIMEOUT
        while assoc.is_established and time.monotonic() < deadline:
            time.sleep(0.01)

        assert assoc.is_aborted


@pytest.mark.integration
class TestAssociationLimit:
    def test_refusal_at_the_limit_is_logged(
        self, bench: Bench, caplog: pytest.LogCaptureFixture
    ) -> None:
        bench.server._ae.maximum_associations = 1
        first = bench.associate(FIND["study"])
        assert "limit" not in gateway_log(caplog)

        with pytest.raises(AssertionError):
            bench.associate(FIND["study"])

        first.release()
        bench.server.stop()  # waits for the gateway to finish with both
        assert "Refused an association from TEST_SCU" in gateway_log(caplog)
        assert "limit of 1 " in gateway_log(caplog)
