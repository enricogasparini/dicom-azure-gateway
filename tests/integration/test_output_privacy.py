"""Integration test: nothing from a query, a result or an instance reaches the process output.

Runs in separate processes, because pytest intercepts the warnings that pydicom
would otherwise print to standard error.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

SCRIPT = """
import sys
from io import BytesIO
from unittest.mock import MagicMock, patch

import httpx
from pydicom.dataelem import RawDataElement
from pydicom.dataset import Dataset
from pydicom.tag import Tag

from dicom_gateway.config import GatewayConfig
from dicom_gateway.dicomweb.azure_client import AzureDICOMWebClient
from dicom_gateway.logging import configure_logging
from dicom_gateway.scp.find import handle_find
from dicom_gateway.scp.move import handle_move
from dicom_gateway.scp.store import handle_store

configure_logging("DEBUG", "text")
with patch("dicom_gateway.dicomweb.azure_client.AzureTokenProvider") as provider:
    provider.return_value.get_token.return_value = "fake"
    client = AzureDICOMWebClient(GatewayConfig(dicomweb_base_url="https://test.invalid"))

VALUES = [
    (0x00080020, "DA", "2020-ZZ"), (0x00080030, "TM", "ZZTIME"), (0x00080050, "SH", "ZZ" * 20),
    (0x00080060, "CS", "zzmod"), (0x00100010, "PN", "ZZNAME" * 20), (0x00100020, "LO", "ZZ" * 40),
    (0x00100030, "DA", "1980-ZZ"), (0x00101010, "AS", "ZZAGE"), (0x00101030, "DS", "ZZWEIGHT"),
    (0x00200011, "IS", "ZZSER"), (0x00200013, "IS", "ZZINS"), (0x0020000D, "UI", "1.2.0123.ZZ"),
]
UIDS = {t: {"vr": "UI", "Value": ["1.2.777ZZ"]} for t in ("0020000D", "0020000E", "00080018")}

def respond_with(status, body=None):
    def respond(request):
        if "/instances/" in request.url.path:
            return httpx.Response(404)
        if status != 200:
            return httpx.Response(status)
        if request.url.params.get("offset", "0") != "0":
            return httpx.Response(204)
        return httpx.Response(200, json=[{**UIDS, **(body or {})}])
    client._client = httpx.Client(transport=httpx.MockTransport(respond))

def event(tag, vr, raw):
    identifier = Dataset()
    identifier.QueryRetrieveLevel = "STUDY"
    identifier[Tag(tag)] = RawDataElement(Tag(tag), vr, len(raw), raw, 0, True, True)
    return MagicMock(identifier=identifier, is_cancelled=False, move_destination="DEST")

for tag, vr, text in VALUES:
    value = [{"Alphabetic": text}] if vr == "PN" else [text]
    for status in (200, 400):
        for body in ({}, {f"{tag:08X}": {"vr": vr, "Value": value}}):
            for raw in (text.encode(), b""):
                respond_with(status, body)
                list(handle_find(event(tag, vr, raw), client))
                list(handle_move(event(tag, vr, raw), client, {"DEST": ("127.0.0.1", 1)}))
    stored = MagicMock()
    stored.request.AffectedSOPClassUID = "1.2.3"
    stored.request.AffectedSOPInstanceUID = "1.2.4"
    stored.request.DataSet = BytesIO(text.encode())
    stored.context.transfer_syntax = "1.2.840.10008.1.2.1"
    for status in (200, 409, 500):
        client._client = httpx.Client(transport=httpx.MockTransport(
            lambda request, status=status: httpx.Response(status, text=text)))
        handle_store(stored, client)
print("finished")
"""

# Sends the same kind of values over real associations, so that pynetdicom and
# pydicom decode and encode them.
NETWORK_SCRIPT = """
from dicom_gateway.logging import configure_logging
from tests.integration.conftest import Bench, identifier
from tests.integration.fake_dicomweb import FakeDicomWeb, make_instance, to_bytes

configure_logging("DEBUG", "text")
backend = FakeDicomWeb()
# Takes implicit VR only, so that pynetdicom has to convert each instance.
bench = Bench(backend, destination_syntaxes=["1.2.840.10008.1.2"])

ds = make_instance(PatientID="ZZID", PatientName="ZZNAME^Żebra", StudyDate="ZZDATE",
                   SpecificCharacterSet="ISO_IR 192", StudyInstanceUID="1.2.3",
                   StudyDescription="ZZ" * 50, PatientBirthDate="ZZBIRTH")
assert bench.store(ds) == 0
keys = ["PatientName", "PatientID", "StudyDate", "StudyDescription", "PatientBirthDate"]
for level in ("STUDY", "SERIES", "IMAGE", "PATIENT", "ZZLEVEL"):
    bench.find(identifier(level, **dict.fromkeys(keys, "")), "patient")
    for key, value in [("PatientName", "ZZNAME*"), ("PatientName", "ZZŻebra"),
                       ("PatientID", "ZZID"), ("StudyDate", "ZZDATE"), ("PatientSex", "ZZSEX")]:
        bench.find(identifier(level, **{key: value}), "patient")
        bench.move(identifier(level, **{key: value}), "patient")

move = identifier("STUDY", StudyInstanceUID="1.2.3")
assert bench.move(move).Status == 0
bench.destination_status = 0xA700
assert bench.move(move).Status == 0xA702

# An element that no encoder accepts, an instance cut short and no instance at all.
broken = to_bytes(ds).replace(b"\\x28\\x00\\x03\\x01US\\x02\\x00\\x00\\x00",
                              b"\\x28\\x00\\x03\\x01US\\x03\\x00ZZZ")
assert b"ZZZ" in broken
for body in (broken, to_bytes(ds)[:-10], b"ZZSECRET"):
    backend.override = lambda m, p, body=body: (200, body) if "/series/" in p else None
    assert bench.move(move).Status != 0
backend.override = lambda method, path: (400, b"ZZERROR")
bench.find(identifier("STUDY", PatientID="ZZID"))
bench.close()
print("finished")
"""


def _output_of(script: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed command
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return done.stdout + done.stderr


@pytest.mark.integration
def test_no_value_reaches_output_from_the_network() -> None:
    output = _output_of(NETWORK_SCRIPT)
    assert "finished" in output
    assert "Refused a C-FIND" in output
    assert "The C-MOVE destination answered 0xA700" in output
    assert "incomplete pixel data" in output
    assert "pynetdicom reported a problem in" in output
    leaks = [line for line in output.splitlines() if "ZZ" in line.upper()]
    assert leaks == []


@pytest.mark.integration
def test_no_value_reaches_standard_output_or_error() -> None:
    output = _output_of(SCRIPT)
    assert "finished" in output
    assert "QIDO-RS failed: 400" in output  # failures are still logged
    assert "WADO-RS failed: 404" in output
    leaks = [line for line in output.splitlines() if "ZZ" in line.upper()]
    assert leaks == []
