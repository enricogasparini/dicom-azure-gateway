"""A DICOMweb server on localhost that answers as Microsoft documents. Synthetic data only."""

from __future__ import annotations

import io
import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from pydicom import dcmread, dcmwrite
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import UID, ExplicitVRLittleEndian, generate_uid

SECONDARY_CAPTURE = "1.2.840.10008.5.1.4.1.1.7"

STUDY_TAGS = {
    "StudyDate": "DA",
    "AccessionNumber": "SH",
    "StudyDescription": "LO",
    "ReferringPhysicianName": "PN",
    "PatientName": "PN",
    "PatientID": "LO",
    "PatientBirthDate": "DA",
    "StudyInstanceUID": "UI",
}
SERIES_TAGS = {**STUDY_TAGS, "Modality": "CS", "SeriesInstanceUID": "UI"}
INSTANCE_TAGS = {**SERIES_TAGS, "SOPInstanceUID": "UI"}
RETURNED = {"studies": STUDY_TAGS, "series": SERIES_TAGS, "instances": INSTANCE_TAGS}
LEVEL_UID = {
    "studies": "StudyInstanceUID",
    "series": "SeriesInstanceUID",
    "instances": "SOPInstanceUID",
}


def make_instance(syntax: str = ExplicitVRLittleEndian, **attributes: Any) -> Dataset:
    """Return a small image. Keyword arguments set or replace attributes."""
    ds = Dataset()
    ds.SOPClassUID = SECONDARY_CAPTURE
    for keyword in LEVEL_UID.values():
        setattr(ds, keyword, generate_uid())
    ds.PatientID = "SYNTH-1"
    ds.PatientName = "Synth^One"
    ds.StudyDate = "20260101"
    ds.Modality = "OT"
    ds.Rows = ds.Columns = 8
    ds.BitsAllocated = ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelData = bytes(64)
    for keyword, value in attributes.items():
        setattr(ds, keyword, value)
    ds.file_meta = FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = UID(syntax)
    ds.file_meta.MediaStorageSOPClassUID = ds.SOPClassUID
    ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    return ds


def to_bytes(ds: Dataset) -> bytes:
    buffer = io.BytesIO()
    dcmwrite(buffer, ds, enforce_file_format=True)
    return buffer.getvalue()


class FakeDicomWeb:
    """Holds instances, answers requests for them and records what was asked."""

    def __init__(self) -> None:
        self.instances: list[Dataset] = []
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.tokens: list[str] = []
        self.bodies: list[bytes] = []
        self._files: dict[str, bytes] = {}  # stored files, by SOP instance UID
        # Return a (status, body) to replace the normal answer, or None to keep it.
        self.override: Callable[[str, str], tuple[int, bytes] | None] = lambda method, path: None
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                self._answer(b"")

            def do_POST(self) -> None:
                self._answer(self.rfile.read(int(self.headers["Content-Length"])))

            def _answer(self, received: bytes) -> None:
                url = urlsplit(self.path)
                params = dict(parse_qsl(url.query))
                fake.requests.append((self.command, url.path, params))
                fake.tokens.append(self.headers["Authorization"])
                status, body = (
                    fake.override(self.command, url.path)
                    or (self.command == "POST" and fake._store(received))
                    or fake._get(url.path.removeprefix("/v2/").split("/"), dict(params))
                )
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def searches(self) -> list[tuple[str, dict[str, str]]]:
        """Return the path and filters of the first page of each search."""
        return [
            (path, {k: v for k, v in params.items() if k not in ("limit", "offset")})
            for method, path, params in self.requests
            if method == "GET" and params.get("offset") == "0"
        ]

    def _store(self, received: bytes) -> tuple[int, bytes]:
        self.bodies.append(received)
        ds = dcmread(io.BytesIO(received))
        item: dict[str, Any] = {"00081155": {"vr": "UI", "Value": [ds.SOPInstanceUID]}}
        if ds.file_meta.TransferSyntaxUID.is_implicit_VR:
            item["00081197"] = {"vr": "US", "Value": [272]}
            return 409, json.dumps({"00081198": {"vr": "SQ", "Value": [item]}}).encode()
        self.instances.insert(0, ds)
        self._files[ds.SOPInstanceUID] = received
        return 200, json.dumps({"00081199": {"vr": "SQ", "Value": [item]}}).encode()

    def _get(self, parts: list[str], params: dict[str, str]) -> tuple[int, bytes]:
        if len(parts) == 6:
            for ds in self.instances:
                if [ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.SOPInstanceUID] == parts[1::2]:
                    return 200, self._files.get(ds.SOPInstanceUID) or to_bytes(ds)
            return 404, b""

        tags = RETURNED[parts[-1]]
        offset, limit = int(params.pop("offset", 0)), int(params.pop("limit", 100))
        include = params.pop("includefield", None)
        if not set(params) <= {*tags, "ModalitiesInStudy", "PerformedProcedureStepStartDate"}:
            return 400, b""
        found = {}
        for ds in self.instances:
            if all(_matches(str(ds.get(k, "")), v) for k, v in params.items()):
                found.setdefault(ds[LEVEL_UID[parts[-1]]].value, ds)
        page = [
            _to_json(ds, {**tags, **({include: "UI"} if include else {})}) for ds in found.values()
        ][offset : offset + limit]
        return (200, json.dumps(page).encode()) if page else (204, b"")


def _matches(value: str, wanted: str) -> bool:
    if "-" in wanted and value.isdigit():
        first, last = wanted.split("-")
        return (first or "0") <= value <= (last or "9")
    return value.casefold() == wanted.casefold()


def _to_json(ds: Dataset, tags: dict[str, str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for keyword, vr in tags.items():
        if keyword in ds:
            elem = ds[keyword]
            value: Any = str(elem.value)
            if vr == "PN":
                groups = zip(
                    ("Alphabetic", "Ideographic", "Phonetic"), value.split("="), strict=False
                )
                value = {name: text for name, text in groups if text}
            result[f"{int(elem.tag):08X}"] = {"vr": vr, "Value": [value]}
    return result
