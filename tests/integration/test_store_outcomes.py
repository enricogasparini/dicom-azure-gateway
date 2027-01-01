"""Integration test: C-STORE reports success only for an instance that Azure holds."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pynetdicom._config
import pytest
from pydicom import dcmwrite
from pydicom.uid import (
    DeflatedExplicitVRLittleEndian,
    ExplicitVRBigEndian,
    ExplicitVRLittleEndian,
)

from dicom_gateway.dicomweb.errors import AuthenticationError

from .conftest import Bench, gateway_log
from .fake_dicomweb import SECONDARY_CAPTURE, FakeDicomWeb, make_instance, to_bytes

FAILURE = 0xC000
OUT_OF_RESOURCES = 0xA700
DATASET_MISMATCH = 0xA900
CT_IMAGE = "1.2.840.10008.5.1.4.1.1.2"


def _named(uid: str, warning: int | None = None) -> bytes:
    item: dict[str, Any] = {"00081155": {"vr": "UI", "Value": [uid]}}
    if warning is not None:
        item["00081196"] = {"vr": "US", "Value": [warning]}
    return json.dumps({"00081199": {"vr": "SQ", "Value": [item]}}).encode()


@pytest.mark.integration
class TestStoreOutcomes:
    def test_sends_the_dataset_unchanged(self, bench: Bench, backend: FakeDicomWeb) -> None:
        ds = make_instance(Rows=2048, Columns=2048, PixelData=bytes(range(256)) * 16384)
        assert bench.store(ds) == 0x0000
        (body,) = backend.bodies
        start = to_bytes(ds).index(b"\x08\x00\x16\x00UI")
        assert body[:132] == bytes(128) + b"DICM"
        assert body.endswith(to_bytes(ds)[start:])

    @pytest.mark.parametrize(
        "body",
        [b"", b"<html>Welcome</html>", b"{}", b'{"00081199": {"vr": "SQ"}}', _named("1.2.3")],
        ids=["empty", "web page", "empty object", "nothing stored", "another instance"],
    )
    @pytest.mark.parametrize("status", [200, 202])
    def test_answer_that_does_not_name_the_instance_is_a_failure(
        self, bench: Bench, backend: FakeDicomWeb, status: int, body: bytes
    ) -> None:
        backend.override = lambda method, path: (status, body)
        assert bench.store(make_instance()) == FAILURE

    def test_stored_with_a_warning_is_success_and_logged(
        self, bench: Bench, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        ds = make_instance()
        backend.override = lambda method, path: (202, _named(ds.SOPInstanceUID, warning=1))
        assert bench.store(ds) == 0x0000
        assert "with warning 1" in caplog.text

    @pytest.mark.parametrize(
        ("http_status", "dicom_status"),
        [
            (400, FAILURE),
            (415, FAILURE),
            (401, OUT_OF_RESOURCES),
            (403, OUT_OF_RESOURCES),
            (408, OUT_OF_RESOURCES),
            (424, OUT_OF_RESOURCES),
            (429, OUT_OF_RESOURCES),
            (500, OUT_OF_RESOURCES),
            (503, OUT_OF_RESOURCES),
        ],
    )
    def test_status_tells_a_temporary_failure_from_a_final_one(
        self, bench: Bench, backend: FakeDicomWeb, http_status: int, dicom_status: int
    ) -> None:
        backend.override = lambda method, path: (http_status, b"")
        assert bench.store(make_instance()) == dicom_status

    def test_refused_token_does_not_send_the_instance_again(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        backend.override = lambda method, path: (401, b"")
        bench.store(make_instance())
        assert len(backend.requests) == 1

    def test_no_answer_is_temporary(self, bench: Bench, backend: FakeDicomWeb) -> None:
        backend.close()
        assert bench.store(make_instance()) == OUT_OF_RESOURCES

    def test_no_token_is_temporary(self, bench: Bench) -> None:
        provider = bench.server._client._token_provider
        assert isinstance(provider, MagicMock)
        provider.get_token.side_effect = AuthenticationError("no token", temporary=True)
        assert bench.store(make_instance()) == OUT_OF_RESOURCES


@pytest.mark.integration
class TestSopClassOfTheRequest:
    """The request names Secondary Capture, and the dataset can name another class."""

    @pytest.fixture
    def send(self, bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
        # pynetdicom then takes the class of the request from the file meta information.
        monkeypatch.setattr(pynetdicom._config, "STORE_SEND_CHUNKED_DATASET", True)

        def _send(syntax: str = ExplicitVRLittleEndian, **attributes: Any) -> int:
            ds = make_instance(syntax, **attributes)
            ds.file_meta.MediaStorageSOPClassUID = SECONDARY_CAPTURE
            if not ds.SOPClassUID:
                del ds.SOPClassUID
            path = tmp_path / "instance.dcm"
            ds.preamble = bytes(128)
            dcmwrite(path, ds)
            assoc = bench.associate(SECONDARY_CAPTURE, [syntax])
            status = assoc.send_c_store(path)
            assoc.release()
            return int(status.Status)

        return _send

    @pytest.mark.parametrize(
        "syntax",
        [ExplicitVRLittleEndian, DeflatedExplicitVRLittleEndian, ExplicitVRBigEndian],
    )
    def test_dataset_of_another_class_is_refused(
        self, send: Any, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture, syntax: str
    ) -> None:
        assert send(syntax) == 0x0000
        assert len(backend.bodies) == 1

        assert send(syntax, SOPClassUID=CT_IMAGE) == DATASET_MISMATCH
        assert len(backend.bodies) == 1
        assert f"gives SOP class {SECONDARY_CAPTURE}, but the dataset has {CT_IMAGE}" in (
            gateway_log(caplog)
        )

    def test_text_in_place_of_the_class_is_not_logged(
        self, send: Any, caplog: pytest.LogCaptureFixture
    ) -> None:
        assert send(SOPClassUID="ZZSECRET") == DATASET_MISMATCH
        assert "a value that is not a UID" in gateway_log(caplog)
        assert "ZZSECRET" not in gateway_log(caplog)

    def test_azure_decides_on_a_dataset_without_a_class(
        self, send: Any, backend: FakeDicomWeb
    ) -> None:
        backend.override = lambda method, path: (400, b"")
        assert send(SOPClassUID="") == FAILURE
        assert len(backend.requests) == 1


# Runs the gateway alone in a process, so that its peak memory can be measured.
GATEWAY = r"""
import re, sys
from pathlib import Path
from unittest.mock import patch
from dicom_gateway.config import GatewayConfig
from dicom_gateway.server import DicomGatewayServer
with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider") as provider:
    provider.return_value.get_token.return_value = "fake"
    server = DicomGatewayServer(GatewayConfig(
        dicomweb_base_url=sys.argv[1], bind_address="127.0.0.1", bind_port=0))
server.start(block=False)
peak = lambda: int(re.search(r"VmHWM:\s+(\d+)", Path("/proc/self/status").read_text())[1]) // 1024
print(server._server.server_address[1], peak(), flush=True)
sys.stdin.readline()
print(peak(), flush=True)
server.stop()
"""


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
def test_store_does_not_copy_the_instance(backend: FakeDicomWeb) -> None:
    size = 64  # MiB
    ds = make_instance(Rows=1024, Columns=1024, NumberOfFrames=size, PixelData=bytes(size << 20))
    backend.override = lambda method, path: (200, _named(ds.SOPInstanceUID))
    process = subprocess.Popen(  # noqa: S603 - fixed command
        [sys.executable, "-c", GATEWAY, backend.url],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdin and process.stdout
    port, before = map(int, process.stdout.readline().split())

    bench = Bench.__new__(Bench)
    bench.port = port
    assert bench.store(ds) == 0x0000

    after = int(process.communicate("\n", timeout=30)[0])
    assert after - before < 1.5 * size
