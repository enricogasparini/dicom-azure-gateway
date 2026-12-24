"""Integration test: instances that a C-MOVE sends reach the destination whole."""

from __future__ import annotations

import os

import pytest
from pydicom.uid import JPEG2000Lossless
from pynetdicom import AllStoragePresentationContexts, StoragePresentationContexts

from .conftest import Bench, identifier
from .fake_dicomweb import FakeDicomWeb, make_instance, to_bytes

STUDY = "1.2.826.0.1.1"
QUERY = identifier("STUDY", StudyInstanceUID=STUDY)

ALL_CLASSES = [str(cx.abstract_syntax) for cx in AllStoragePresentationContexts]
COMMON_CLASSES = {str(cx.abstract_syntax) for cx in StoragePresentationContexts}
UNCOMMON_CLASSES = [uid for uid in ALL_CLASSES if uid not in COMMON_CLASSES]


@pytest.mark.integration
class TestMoveDelivery:
    def test_stored_instance_reaches_the_destination_unchanged(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        ds = make_instance(
            StudyInstanceUID=STUDY,
            SpecificCharacterSet="ISO_IR 100",
            PatientName="Müller^Jürgen",
            BitsAllocated=16,
            PixelData=os.urandom(128),
        )
        assert bench.store(ds) == 0x0000

        final = bench.move(QUERY)

        assert (final.Status, final.NumberOfCompletedSuboperations) == (0x0000, 1)
        assert bench.received[0] == ds

    def test_every_accepted_storage_class_can_be_moved(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        classes = UNCOMMON_CLASSES[:127] + ALL_CLASSES[:1]
        assert len(classes) > 20
        backend.instances = [
            make_instance(StudyInstanceUID=STUDY, SOPClassUID=uid) for uid in classes
        ]
        final = bench.move(QUERY)
        assert (final.Status, final.NumberOfFailedSuboperations) == (0x0000, 0)
        assert {ds.SOPClassUID for ds in bench.received} == set(classes)

    def test_classes_beyond_the_limit_are_logged_and_counted_as_failed(
        self, bench: Bench, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        backend.instances = [
            make_instance(StudyInstanceUID=STUDY, SOPClassUID=uid) for uid in ALL_CLASSES[:130]
        ]
        final = bench.move(QUERY)
        assert final.Status == 0xB000
        assert (final.NumberOfCompletedSuboperations, final.NumberOfFailedSuboperations) == (128, 2)
        assert "found 130 SOP classes" in caplog.text

    def test_search_without_sop_classes_offers_common_ones(
        self, bench: Bench, backend: FakeDicomWeb, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend.instances = [make_instance(StudyInstanceUID=STUDY)]
        monkeypatch.setattr("dicom_gateway.scp.move._SOP_CLASS_TAG", "00080017")
        assert bench.move(QUERY).Status == 0x0000

    def test_failure_at_the_destination_is_logged(
        self, bench: Bench, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        backend.instances = [make_instance(StudyInstanceUID=STUDY)]
        bench.destination_status = 0xA700
        assert bench.move(QUERY).Status == 0xA702
        assert "The C-MOVE destination answered 0xA700" in caplog.text

    @pytest.mark.parametrize("missing", [2, 60])
    def test_short_pixel_data_is_not_sent(
        self,
        bench: Bench,
        backend: FakeDicomWeb,
        caplog: pytest.LogCaptureFixture,
        missing: int,
    ) -> None:
        ds = make_instance(StudyInstanceUID=STUDY)
        backend.instances = [ds]
        cut = to_bytes(ds)[:-missing]
        backend.override = lambda method, path: (200, cut) if "/series/" in path else None

        final = bench.move(QUERY)

        assert final.Status == 0xC000
        assert final.NumberOfFailedSuboperations == 1
        assert bench.received == []
        assert "incomplete pixel data" in caplog.text

    @pytest.mark.parametrize(
        "attributes",
        [
            {"NumberOfFrames": 2, "PixelData": bytes(128)},
            {"BitsAllocated": 1, "BitsStored": 1, "HighBit": 0, "PixelData": bytes(8)},
            {
                "SamplesPerPixel": 3,
                "PhotometricInterpretation": "YBR_FULL_422",
                "PixelData": bytes(128),
            },
            {"Rows": None},
        ],
        ids=["frames", "one bit", "subsampled colour", "no size"],
    )
    def test_complete_pixel_data_is_sent(
        self, bench: Bench, backend: FakeDicomWeb, attributes: dict[str, object]
    ) -> None:
        backend.instances = [make_instance(StudyInstanceUID=STUDY, **attributes)]
        assert bench.move(QUERY).Status == 0x0000
        assert len(bench.received) == 1

    def test_another_instance_than_the_one_asked_for_is_not_sent(
        self, bench: Bench, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        backend.instances = [make_instance(StudyInstanceUID=STUDY)]
        other = to_bytes(make_instance(PatientID="SYNTH-2"))
        backend.override = lambda method, path: (200, other) if "/series/" in path else None
        assert bench.move(QUERY).Status == 0xC000
        assert bench.received == []
        assert "returned another instance" in caplog.text


def test_length_of_compressed_pixel_data_is_not_checked() -> None:
    from dicom_gateway.scp.move import _check_retrieved

    ds = make_instance(PixelData=b"\x00\x00")
    ds.file_meta.TransferSyntaxUID = JPEG2000Lossless
    _check_retrieved(ds, ds.SOPInstanceUID)
