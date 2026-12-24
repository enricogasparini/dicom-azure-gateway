"""Integration test: the gateway accepts the encodings that Azure stores, and keeps them."""

from __future__ import annotations

import time
from collections.abc import Sequence

import pytest
from pydicom.dataset import Dataset
from pydicom.encaps import encapsulate
from pydicom.sequence import Sequence as DicomSequence
from pydicom.uid import (
    UID,
    DeflatedExplicitVRLittleEndian,
    ExplicitVRBigEndian,
    ExplicitVRLittleEndian,
    ImplicitVRLittleEndian,
    JPEG2000Lossless,
    JPEGBaseline8Bit,
    JPEGLSLossless,
)
from pynetdicom import AE, AllStoragePresentationContexts
from pynetdicom.sop_class import (
    CTImageStorage,
    ModalityWorklistInformationFind,
    StorageCommitmentPushModel,
)

from .conftest import COMPRESSED, FIND, MOVE, UNCOMPRESSED, Bench, gateway_log, identifier
from .fake_dicomweb import SECONDARY_CAPTURE, FakeDicomWeb, make_instance

STUDY = "1.2.826.0.1.1"
QUERY = identifier("STUDY", StudyInstanceUID=STUDY)


def _image(syntax: str, sop_class: str = SECONDARY_CAPTURE) -> Dataset:
    """Return an image with the content that a conversion is most likely to change."""
    ds = make_instance(syntax, StudyInstanceUID=STUDY, SOPClassUID=sop_class)
    block = ds.private_block(0x0011, "SYNTHETIC", create=True)
    block.add_new(0x01, "SS", -5)
    block.add_new(0x02, "UN", b"\x01\x02\x03\x04")
    item = Dataset()
    item.CodeMeaning = "Synthetic"
    item.private_block(0x0011, "SYNTHETIC", create=True).add_new(0x03, "FD", 1.5)
    ds.ProcedureCodeSequence = DicomSequence([item])
    ds["ProcedureCodeSequence"].is_undefined_length = True
    if ds.file_meta.TransferSyntaxUID.is_compressed:
        ds.NumberOfFrames = 2
        ds.PixelData = encapsulate([b"\xff\x4f\xff\x51first!", bytes(range(256)) * 9])
        ds["PixelData"].VR = "OB"
        ds["PixelData"].is_undefined_length = True
    return ds


def _negotiated(bench: Bench, syntaxes: Sequence[str]) -> str | None:
    """Return the transfer syntax that the gateway picks for storage, or None if it refuses."""
    client = AE()
    client.add_requested_context(SECONDARY_CAPTURE, list(syntaxes))
    assoc = client.associate("127.0.0.1", bench.port)
    if not assoc.accepted_contexts:
        (refused,) = assoc.rejected_contexts
        assert refused.result == 0x04  # transfer syntaxes not supported
        return None
    assoc.release()
    return str(assoc.accepted_contexts[0].transfer_syntax[0])


@pytest.mark.integration
class TestNegotiation:
    @pytest.mark.parametrize("syntax", [ImplicitVRLittleEndian, JPEGLSLossless])
    def test_encoding_that_may_not_reach_azure_is_refused(self, bench: Bench, syntax: str) -> None:
        assert _negotiated(bench, [syntax]) is None

    @pytest.mark.parametrize("other", [ImplicitVRLittleEndian, JPEG2000Lossless])
    def test_explicit_little_endian_is_preferred(self, bench: Bench, other: str) -> None:
        assert _negotiated(bench, [other, ExplicitVRLittleEndian]) == ExplicitVRLittleEndian

    @pytest.mark.parametrize("other", [DeflatedExplicitVRLittleEndian, ExplicitVRBigEndian])
    @pytest.mark.parametrize("compressed", COMPRESSED)
    def test_compressed_is_preferred_to_rare_encodings(
        self, bench: Bench, compressed: str, other: str
    ) -> None:
        assert _negotiated(bench, [other, compressed]) == compressed

    def test_sender_that_offers_both_vr_encodings_can_store(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        ds = _image(ExplicitVRLittleEndian)
        assoc = bench.associate(ds.SOPClassUID, [ImplicitVRLittleEndian, ExplicitVRLittleEndian])
        assert assoc.send_c_store(ds).Status == 0x0000
        assoc.release()

    @pytest.mark.parametrize("model", [*FIND.values(), *MOVE.values()])
    def test_queries_still_accept_implicit_vr(self, bench: Bench, model: str) -> None:
        bench.associate(model, [ImplicitVRLittleEndian]).release()


@pytest.mark.integration
class TestRefusedContexts:
    """The log says which sender could not agree on an encoding, and for what."""

    @staticmethod
    def _offer(bench: Bench, *contexts: tuple[str, list[str]]) -> None:
        client = AE(ae_title="SCANNER_7")
        for sop_class, syntaxes in contexts:
            client.add_requested_context(sop_class, syntaxes)
        assoc = client.associate("127.0.0.1", bench.port)
        if assoc.is_established:
            assoc.release()

    @staticmethod
    def _refusals(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str]]:
        """Wait for the gateway, which logs after it has answered the sender."""
        deadline = time.monotonic() + 2
        while True:
            found = [
                (record.levelname, record.getMessage())
                for record in caplog.records
                if record.name == "dicom_gateway.scp.association"
            ]
            if found or time.monotonic() > deadline:
                return found
            time.sleep(0.02)

    def test_every_context_refused(self, bench: Bench, caplog: pytest.LogCaptureFixture) -> None:
        syntaxes = [ImplicitVRLittleEndian, JPEGLSLossless]
        self._offer(bench, (CTImageStorage, syntaxes), (SECONDARY_CAPTURE, syntaxes))
        ((level, message),) = self._refusals(caplog)
        assert level == "WARNING"
        for text in (
            "SCANNER_7",
            "CT Image Storage",
            "Secondary Capture Image Storage",
            "Implicit VR Little Endian",
            "JPEG-LS Lossless",
        ):
            assert text in message

    def test_some_contexts_refused(self, bench: Bench, caplog: pytest.LogCaptureFixture) -> None:
        self._offer(
            bench,
            (CTImageStorage, [ImplicitVRLittleEndian]),
            (SECONDARY_CAPTURE, [ExplicitVRLittleEndian]),
        )
        ((level, message),) = self._refusals(caplog)
        assert level == "WARNING"
        assert "CT Image Storage" in message
        assert "Secondary Capture" not in message

    def test_class_accepted_in_another_context_is_not_a_warning(
        self, bench: Bench, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("INFO")
        self._offer(
            bench,
            (CTImageStorage, [ImplicitVRLittleEndian]),
            (CTImageStorage, [ExplicitVRLittleEndian]),
        )
        ((level, _),) = self._refusals(caplog)
        assert level == "INFO"

    def test_unknown_storage_class_is_logged_and_other_services_are_not(
        self, bench: Bench, caplog: pytest.LogCaptureFixture
    ) -> None:
        syntaxes = [ExplicitVRLittleEndian]
        self._offer(
            bench,
            (StorageCommitmentPushModel, syntaxes),
            (ModalityWorklistInformationFind, syntaxes),
            ("1.2.826.0.1.3680043.9.1", syntaxes),
        )
        ((_, message),) = self._refusals(caplog)
        assert "1.2.826.0.1.3680043.9.1" in message
        assert "Commitment" not in message
        assert "Worklist" not in message


@pytest.mark.integration
class TestDelivery:
    @pytest.mark.parametrize(
        "syntax",
        [
            ExplicitVRLittleEndian,
            DeflatedExplicitVRLittleEndian,
            ExplicitVRBigEndian,
            *COMPRESSED,
        ],
    )
    def test_store_and_move_keep_every_byte(
        self, bench: Bench, backend: FakeDicomWeb, syntax: str
    ) -> None:
        assert bench.store(_image(syntax)) == 0x0000
        final = bench.move(QUERY)
        assert (final.Status, final.NumberOfCompletedSuboperations) == (0x0000, 1)

        (received,) = bench.received
        assert received == backend.instances[0]
        if syntax != DeflatedExplicitVRLittleEndian:
            assert received.file_meta.TransferSyntaxUID == syntax
            assert backend.bodies[0].endswith(bench.received_bytes[0])

    def test_large_mix_of_classes_can_send_jpeg_baseline(
        self, bench: Bench, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        classes = [str(cx.abstract_syntax) for cx in AllStoragePresentationContexts[:20]]
        backend.instances = [_image(JPEGBaseline8Bit, uid) for uid in classes]
        backend.instances.append(_image(ExplicitVRBigEndian, classes[-1]))

        final = bench.move(QUERY)

        assert (final.NumberOfCompletedSuboperations, final.NumberOfFailedSuboperations) == (20, 1)
        log = gateway_log(caplog)
        assert "not offer Explicit VR Big Endian for any of the 20 SOP classes" in log
        assert "not offer JPEG Baseline" not in log
        # RLE Lossless is the syntax that the limit cuts part of the way through.
        (partly,) = [line for line in log.splitlines() if "RLE Lossless" in line]
        assert UID(classes[-1]).name in partly
        assert UID(classes[0]).name not in partly

    def test_small_move_logs_no_limit(
        self, bench: Bench, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        classes = [str(cx.abstract_syntax) for cx in AllStoragePresentationContexts[:12]]
        backend.instances = [_image(ExplicitVRBigEndian, uid) for uid in classes]
        assert bench.move(QUERY).Status == 0x0000
        assert "not offer" not in gateway_log(caplog)

    def test_destination_without_the_encoding_gets_nothing(
        self, backend: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        backend.instances = [_image(JPEG2000Lossless), _image(ExplicitVRLittleEndian)]
        bench = Bench(backend, destination_syntaxes=UNCOMPRESSED)
        try:
            final = bench.move(QUERY)
        finally:
            bench.close()
        assert final.Status == 0xB000
        assert (final.NumberOfCompletedSuboperations, final.NumberOfFailedSuboperations) == (1, 1)
        assert [ds.SOPInstanceUID for ds in bench.received] == [backend.instances[1].SOPInstanceUID]
        assert "No presentation context" in caplog.text
