"""Integration test: a C-MOVE sends the instances that its keys name, and no others."""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Bench, gateway_log, identifier
from .fake_dicomweb import FakeDicomWeb, make_instance

STUDY = "1.2.826.0.1.1"
SERIES = "1.2.826.0.1.1.1"
OTHER_STUDY = "1.2.826.0.1.2"
IMAGES = [f"{SERIES}.{n}" for n in range(1, 4)]

REFUSED = 0xA900


@pytest.fixture
def archive(backend: FakeDicomWeb) -> FakeDicomWeb:
    """Three images of one patient in a series, and one image of each of two others."""
    for uid in IMAGES:
        backend.instances.append(
            make_instance(
                PatientID="synth-A",
                StudyInstanceUID=STUDY,
                SeriesInstanceUID=SERIES,
                SOPInstanceUID=uid,
            )
        )
    backend.instances.append(make_instance(PatientID="SYNTH-a", StudyInstanceUID=OTHER_STUDY))
    backend.instances.append(make_instance(PatientID="SYNTH-C"))
    return backend


@pytest.mark.integration
class TestMoveScope:
    @pytest.mark.parametrize(
        ("model", "level", "keys"),
        [
            ("study", "STUDY", {}),
            ("study", "STUDY", {"StudyInstanceUID": ""}),
            ("study", "STUDY", {"StudyInstanceUID": "*"}),
            ("study", "STUDY", {"StudyInstanceUID": "1.2.826.*"}),
            ("study", "STUDY", {"StudyInstanceUID": f"{STUDY}/../{OTHER_STUDY}"}),
            ("study", "STUDY", {"StudyInstanceUID": [STUDY, ""]}),
            ("study", "STUDY", {"PatientID": "synth-A"}),
            ("study", "STUDY", {"PatientBirthDate": "19700101", "StudyDescription": "X"}),
            ("study", "STUDY", {"StudyInstanceUID": STUDY, "PatientSex": "F"}),
            ("study", "STUDY", {"StudyInstanceUID": STUDY, "PatientName": "S*"}),
            ("study", "STUDY", {"StudyInstanceUID": STUDY, "SeriesInstanceUID": SERIES}),
            ("study", "SERIES", {"SeriesInstanceUID": SERIES}),
            ("study", "SERIES", {"StudyInstanceUID": STUDY}),
            ("study", "SERIES", {"StudyInstanceUID": STUDY, "SeriesInstanceUID": ""}),
            (
                "study",
                "SERIES",
                {"StudyInstanceUID": [STUDY, OTHER_STUDY], "SeriesInstanceUID": SERIES},
            ),
            ("study", "IMAGE", {"StudyInstanceUID": STUDY, "SeriesInstanceUID": SERIES}),
            ("study", "PATIENT", {"PatientID": "synth-A"}),
            ("study", "EVERYTHING", {"StudyInstanceUID": STUDY}),
            ("study", None, {"StudyInstanceUID": STUDY}),
            ("patient", "PATIENT", {}),
            ("patient", "PATIENT", {"PatientID": ""}),
            ("patient", "PATIENT", {"PatientID": "*"}),
            ("patient", "PATIENT", {"PatientID": "synth*"}),
            ("patient", "PATIENT", {"PatientID": "synth-?"}),
            ("patient", "PATIENT", {"PatientID": ["synth-A", "SYNTH-C"]}),
            ("patient", "STUDY", {"StudyInstanceUID": STUDY}),
            ("patient", "STUDY", {"PatientID": "", "StudyInstanceUID": STUDY}),
        ],
    )
    def test_unsafe_scope_is_refused_before_any_search(
        self,
        bench: Bench,
        archive: FakeDicomWeb,
        caplog: pytest.LogCaptureFixture,
        model: str,
        level: str | None,
        keys: dict[str, Any],
    ) -> None:
        final = bench.move(identifier(level, **keys), model)

        assert final.Status == REFUSED
        assert archive.requests == []
        assert bench.received == []
        assert "Refused a C-MOVE" in gateway_log(caplog)
        for value in ("synth", "19700101", STUDY):
            assert value not in gateway_log(caplog)

    @pytest.mark.parametrize(
        ("model", "level", "keys", "count"),
        [
            ("study", "STUDY", {"StudyInstanceUID": STUDY}, 3),
            ("study", "STUDY", {"StudyInstanceUID": STUDY, "PatientID": ""}, 3),
            ("study", "STUDY", {"StudyInstanceUID": STUDY, "PatientID": "SYNTH-C"}, 0),
            ("study", "STUDY", {"StudyInstanceUID": STUDY, "SeriesInstanceUID": ""}, 3),
            ("study", "STUDY", {"StudyInstanceUID": [STUDY, OTHER_STUDY, STUDY]}, 4),
            ("study", "SERIES", {"StudyInstanceUID": STUDY, "SeriesInstanceUID": SERIES}, 3),
            (
                "study",
                "IMAGE",
                {
                    "StudyInstanceUID": STUDY,
                    "SeriesInstanceUID": SERIES,
                    "SOPInstanceUID": IMAGES[:2],
                },
                2,
            ),
            ("patient", "STUDY", {"PatientID": "synth-A", "StudyInstanceUID": STUDY}, 3),
            # Azure ignores case, but these are the IDs of two patients.
            ("patient", "PATIENT", {"PatientID": "synth-A"}, 3),
            ("patient", "PATIENT", {"PatientID": "SYNTH-a"}, 1),
        ],
    )
    def test_safe_scope_moves_only_what_it_names(
        self,
        bench: Bench,
        archive: FakeDicomWeb,
        model: str,
        level: str,
        keys: dict[str, Any],
        count: int,
    ) -> None:
        final = bench.move(identifier(level, **keys), model)

        assert final.Status == 0x0000
        assert final.NumberOfCompletedSuboperations == count
        assert len({ds.SOPInstanceUID for ds in bench.received}) == count
        for ds in bench.received:
            for keyword, wanted in keys.items():
                assert not wanted or ds[keyword].value in wanted

    def test_partial_match_logs_how_many_instances_it_left_out(
        self, bench: Bench, archive: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("INFO")
        final = bench.move(identifier("PATIENT", PatientID="synth-A"), "patient")
        assert (final.Status, final.NumberOfCompletedSuboperations) == (0x0000, 3)
        assert "left out 1 of 4 instances" in gateway_log(caplog)
        assert "3 instances to retrieve" in gateway_log(caplog)
        assert "synth" not in gateway_log(caplog).lower()

    def test_move_whose_every_match_is_left_out_is_a_failure(
        self, bench: Bench, archive: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("INFO")
        keys = {"PatientID": "Synth-A", "StudyInstanceUID": STUDY}
        final = bench.move(identifier("STUDY", **keys), "patient")
        assert final.Status == 0xC000
        assert bench.received == []
        assert "left out 3 of 3 instances" in gateway_log(caplog)
        assert "0 instances to retrieve" in gateway_log(caplog)
        assert "synth" not in gateway_log(caplog).lower()
        assert STUDY not in gateway_log(caplog)

    def test_move_without_a_match_logs_its_count(
        self, bench: Bench, archive: FakeDicomWeb, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("INFO")
        assert bench.move(identifier("STUDY", StudyInstanceUID="1.2.3.4")).Status == 0x0000
        assert "0 instances to retrieve" in gateway_log(caplog)
        assert "left out" not in gateway_log(caplog)

    @pytest.mark.parametrize(
        ("http_status", "dicom_status"),
        [(400, 0xC000), (404, 0xC000), (401, 0xA701), (403, 0xA701), (429, 0xA701), (503, 0xA701)],
    )
    def test_search_status_tells_a_final_failure_from_a_temporary_one(
        self, bench: Bench, archive: FakeDicomWeb, http_status: int, dicom_status: int
    ) -> None:
        archive.override = lambda method, path: (http_status, b"")
        final = bench.move(identifier("STUDY", StudyInstanceUID=STUDY))
        assert final.Status == dicom_status
        assert bench.received == []

    def test_service_that_ignores_a_filter_moves_nothing(
        self, bench: Bench, archive: FakeDicomWeb, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("tests.integration.fake_dicomweb._matches", lambda value, wanted: True)
        final = bench.move(identifier("STUDY", StudyInstanceUID=OTHER_STUDY))
        assert final.Status == 0xA701
        assert bench.received == []
