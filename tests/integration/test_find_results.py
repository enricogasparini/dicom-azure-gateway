"""Integration test: C-FIND finds what the client asked for and returns its text unchanged."""

from __future__ import annotations

import struct
from typing import Any

import pytest
from pydicom.datadict import dictionary_VR
from pydicom.dataset import Dataset
from pydicom.tag import Tag

from .conftest import Bench, gateway_log, identifier
from .fake_dicomweb import FakeDicomWeb, make_instance

STUDY = "1.2.826.0.1.1"
SERIES = "1.2.826.0.1.1.1"
REFUSED = 0xA900

NAMES = ["Müller^Jürgen", "Wałęsa^Lech", "Иванов^Иван", "Yamada^Tarou=山田^太郎=やまだ^たろう"]


def _send_as_is(
    monkeypatch: pytest.MonkeyPatch, keyword: str, character_set: str, raw: bytes
) -> None:
    """Make the client send a query with these bytes, which pydicom would encode correctly."""

    def element(keyword: str, value: bytes) -> bytes:
        tag, vr = Tag(keyword), dictionary_VR(keyword).encode()
        value += b" " * (len(value) % 2)
        return struct.pack("<HH2sH", tag.group, tag.element, vr, len(value)) + value

    query = element("SpecificCharacterSet", character_set.encode())
    query += element("QueryRetrieveLevel", b"STUDY") + element(keyword, raw)
    monkeypatch.setattr("pynetdicom.association.encode", lambda *args: query)


@pytest.mark.integration
class TestCharacterSets:
    @pytest.mark.parametrize("requested", [None, "", "ISO_IR 100", "ISO_IR 192"])
    @pytest.mark.parametrize("name", [*NAMES, "=山田^太郎"])
    def test_name_comes_back_unchanged_and_declared(
        self, bench: Bench, backend: FakeDicomWeb, name: str, requested: str | None
    ) -> None:
        backend.instances = [
            make_instance(
                SpecificCharacterSet="ISO_IR 192", PatientName=name, StudyDescription="Żebra"
            )
        ]
        query = identifier("STUDY", PatientID="SYNTH-1", PatientName="", StudyDescription="")
        if requested is not None:
            query.SpecificCharacterSet = requested

        status, (found,) = bench.find(query)

        assert status == 0x0000
        assert found.SpecificCharacterSet == "ISO_IR 192"
        assert str(found.PatientName) == name
        assert found.StudyDescription == "Żebra"

    @pytest.mark.parametrize(
        ("character_set", "name"),
        [
            ("ISO_IR 100", NAMES[0]),
            ("ISO_IR 101", NAMES[1]),
            ("ISO_IR 144", NAMES[2]),
            (["", "ISO 2022 IR 87"], NAMES[3]),
            (["", "ISO 2022 IR 149"], "Hong^Gildong=洪^吉洞=홍^길동"),
            *[("ISO_IR 192", name) for name in NAMES],
        ],
    )
    def test_search_value_reaches_the_service_as_the_client_meant_it(
        self, bench: Bench, backend: FakeDicomWeb, character_set: Any, name: str
    ) -> None:
        backend.instances = [
            make_instance(SpecificCharacterSet="ISO_IR 192", PatientName=name),
            make_instance(),
        ]
        query = identifier("STUDY", SpecificCharacterSet=character_set, PatientName=name)

        _, found = bench.find(query)

        assert backend.searches() == [("/v2/studies", {"PatientName": name})]
        assert [str(ds.PatientName) for ds in found] == [name]

    @pytest.mark.parametrize("character_set", [None, "ISO_IR 999", "ISO_IR 6", "ISO 2022 IR 6"])
    def test_search_value_in_an_unknown_character_set_is_refused(
        self, bench: Bench, backend: FakeDicomWeb, character_set: str | None
    ) -> None:
        query = identifier("STUDY", PatientName="Müller")
        if character_set:
            query.SpecificCharacterSet = character_set
        assert bench.find(query) == (REFUSED, [])
        assert backend.requests == []

    @pytest.mark.parametrize(
        ("keyword", "character_set", "raw"),
        [
            ("PatientName", "\\ISO 2022 IR 87", "Müller".encode()),
            ("PatientName", "ISO 2022 IR 6\\ISO 2022 IR 100", b"M\xfcller"),
            ("PatientName", "\\ISO 2022 IR 100", b"\x1b-AM\xfcller^J\xfcrgen"),
            ("PatientName", "\\ISO 2022 IR 100", b"\x1b-AM\xfcller=J\xfcrgen"),
            ("StudyDescription", "\\ISO 2022 IR 100", b"\x1b-A\xe0\x1b(B \xe9"),
            ("PatientName", "\\ISO 2022 IR 58", b"\x1b$)A\xd5\xc5^\xd0\xa1"),
            ("PatientName", "\\ISO 2022 IR 58", b"\x1b$)A\xd5\xc5\xff"),
            ("PatientName", "\\ISO 2022 IR 87", b"\x1b$)A\xd5\xc5"),
        ],
        ids=[
            "other extension",
            "no escape",
            "next part",
            "next group",
            "back to ASCII",
            "next part in Chinese",
            "invalid Chinese",
            "undeclared Chinese",
        ],
    )
    def test_bytes_outside_ascii_without_their_escape_sequence_are_refused(
        self,
        bench: Bench,
        backend: FakeDicomWeb,
        monkeypatch: pytest.MonkeyPatch,
        keyword: str,
        character_set: str,
        raw: bytes,
    ) -> None:
        _send_as_is(monkeypatch, keyword, character_set, raw)
        assert bench.find(Dataset()) == (REFUSED, [])
        assert backend.requests == []

    @pytest.mark.parametrize(
        ("keyword", "character_set", "raw", "text"),
        [
            (
                "PatientName",
                "\\ISO 2022 IR 100",
                b"\x1b-AM\xfcller^\x1b-AJ\xfcrgen",
                "Müller^Jürgen",
            ),
            ("StudyDescription", "\\ISO 2022 IR 100", b"CT \x1b-A\xe0^=\xe9", "CT à^=é"),
            ("StudyDescription", "\\ISO 2022 IR 149", b"CT \x1b$)C\xb1\xe8", "CT 김"),
            ("StudyDescription", "ISO 2022 IR 100\\ISO 2022 IR 101", b"CT \xe0", "CT à"),
            # The example in DICOM PS3.5 section K.2.
            (
                "PatientName",
                "\\ISO 2022 IR 58",
                b"Zhang^XiaoDong=\x1b$)A\xd5\xc5^\x1b$)A\xd0\xa1\xb6\xab=",
                "Zhang^XiaoDong=张^小东",
            ),
            ("StudyDescription", "\\ISO 2022 IR 58", b"CT \x1b$)A\xd0\xa1 1", "CT 小 1"),
        ],
    )
    def test_correctly_encoded_text_is_searched(
        self,
        bench: Bench,
        backend: FakeDicomWeb,
        monkeypatch: pytest.MonkeyPatch,
        keyword: str,
        character_set: str,
        raw: bytes,
        text: str,
    ) -> None:
        _send_as_is(monkeypatch, keyword, character_set, raw)
        assert bench.find(Dataset())[0] == 0x0000
        assert backend.searches() == [("/v2/studies", {keyword: text})]

    def test_ascii_value_in_the_default_character_set_is_searched(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        backend.instances = [make_instance()]
        query = identifier("STUDY", SpecificCharacterSet="ISO_IR 6", PatientName="Synth^One")
        status, found = bench.find(query)
        assert (status, len(found)) == (0x0000, 1)


@pytest.mark.integration
class TestFilters:
    @pytest.mark.parametrize("level", ["STUDY", "SERIES", "IMAGE", "PATIENT"])
    def test_birth_date_and_description_narrow_the_result(
        self, bench: Bench, backend: FakeDicomWeb, level: str
    ) -> None:
        backend.instances = [
            make_instance(PatientBirthDate="19700101", StudyDescription="CT Head", PatientID="A"),
            make_instance(PatientBirthDate="19800101", StudyDescription="CT Head", PatientID="B"),
            make_instance(PatientBirthDate="19700101", StudyDescription="CT Chest", PatientID="C"),
        ]
        for birth_date in ("19700101", "19691231-19700102", "-19700101"):
            query = identifier(
                level, PatientBirthDate=birth_date, StudyDescription="CT Head", PatientID=""
            )
            status, found = bench.find(query, "patient")
            assert status == 0x0000
            assert [ds.PatientID for ds in found] == ["A"]

    @pytest.mark.parametrize(
        ("level", "keys"),
        [
            ("STUDY", {"PatientSex": "F"}),
            ("STUDY", {"StudyTime": "1200-1300"}),
            ("STUDY", {"StudyID": "7"}),
            ("STUDY", {"Modality": "CT"}),
            ("STUDY", {"SeriesInstanceUID": SERIES}),
            ("STUDY", {"PatientName": "Synth*"}),
            ("STUDY", {"PatientName": "S?nth"}),
            ("STUDY", {"ModalitiesInStudy": ["CT", "MR"]}),
            ("STUDY", {"StudyDate": "-"}),
            ("STUDY", {"StudyInstanceUID": f"{STUDY}/../1.2.3"}),
            ("STUDY", {"StudyInstanceUID": ".."}),
            ("SERIES", {"StudyInstanceUID": "x/../../instances"}),
            ("SERIES", {"SeriesNumber": 0}),
            ("SERIES", {"SOPInstanceUID": SERIES}),
            ("SERIES", {"PerformedProcedureStepStartDate": "20260101-20260102"}),
            ("SERIES", {"StudyInstanceUID": [STUDY, "1.2.3"]}),
            ("SERIES", {"RequestAttributesSequence": [identifier(None, RequestedProcedureID="1")]}),
            ("IMAGE", {"InstanceNumber": 1}),
            ("NONSENSE", {}),
        ],
    )
    def test_filter_that_cannot_be_applied_is_refused(
        self,
        bench: Bench,
        backend: FakeDicomWeb,
        caplog: pytest.LogCaptureFixture,
        level: str,
        keys: dict[str, Any],
    ) -> None:
        backend.instances = [make_instance()]
        assert bench.find(identifier(level, **keys)) == (REFUSED, [])
        assert backend.requests == []
        assert "Refused a C-FIND" in gateway_log(caplog)
        assert "Synth" not in gateway_log(caplog)

    def test_keys_that_match_everything_are_not_filters(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        backend.instances = [make_instance()]
        query = identifier(
            "STUDY",
            PatientName="*",
            PatientSex="",
            StudyTime=None,
            RequestAttributesSequence=[identifier(None, RequestedProcedureID="")],
        )
        query.private_block(0x0009, "ACME", create=True).add_new(1, "LO", "")
        query.add_new(0x00080000, "UL", 10)
        status, found = bench.find(query)
        assert (status, len(found)) == (0x0000, 1)
        assert backend.searches() == [("/v2/studies", {})]

    def test_list_of_uids_returns_each_match(self, bench: Bench, backend: FakeDicomWeb) -> None:
        backend.instances = [make_instance(StudyInstanceUID=f"1.2.{n}") for n in range(4)]
        _, found = bench.find(identifier("STUDY", StudyInstanceUID=["1.2.1", "1.2.3", "1.2.9"]))
        assert [ds.StudyInstanceUID for ds in found] == ["1.2.1", "1.2.3"]

    @pytest.mark.parametrize("study", ["", STUDY])
    def test_series_query_returns_series(
        self, bench: Bench, backend: FakeDicomWeb, study: str
    ) -> None:
        backend.instances = [
            make_instance(StudyInstanceUID=STUDY, SeriesInstanceUID=SERIES),
            make_instance(StudyInstanceUID=STUDY),
        ]
        query = identifier(
            "SERIES", PatientID="SYNTH-1", StudyInstanceUID=study, SeriesInstanceUID=SERIES
        )
        status, found = bench.find(query, "patient")
        assert status == 0x0000
        assert [ds.SeriesInstanceUID for ds in found] == [SERIES]

    @pytest.mark.parametrize(
        ("requested", "returned"),
        [
            ("STUDY", "STUDY"),
            ("series", "SERIES"),
            ("IMAGE", "IMAGE"),
            ("PATIENT", "PATIENT"),
            (None, "STUDY"),
        ],
    )
    def test_response_names_its_level(
        self, bench: Bench, backend: FakeDicomWeb, requested: str | None, returned: str
    ) -> None:
        backend.instances = [make_instance()]
        _, (found,) = bench.find(identifier(requested, PatientID=""), "patient")
        assert found.QueryRetrieveLevel == returned

    def test_text_that_cannot_be_encoded_is_an_error(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        body = (
            b'[{"0020000D":{"vr":"UI","Value":["1.2"]},"00100020":{"vr":"LO","Value":["\\ud800"]}}]'
        )
        backend.override = lambda method, path: (200, body)
        assert bench.find(identifier("STUDY", PatientID="")) == (0xC000, [])


@pytest.mark.integration
class TestUntrustworthyAnswers:
    @pytest.mark.parametrize("body", [b"{}", b"null", b"0", b'""', b"false"])
    def test_answer_that_is_not_a_list_never_reads_as_no_matches(
        self, bench: Bench, backend: FakeDicomWeb, body: bytes
    ) -> None:
        backend.override = lambda method, path: (200, body)
        assert bench.find(identifier("STUDY", PatientID="SYNTH-1")) == (0xC000, [])
        assert bench.move(identifier("STUDY", StudyInstanceUID=STUDY)).Status == 0xA701

    @pytest.mark.parametrize(
        ("level", "wanted", "returned"),
        [
            ("STUDY", {"PatientID": "SYNTH-1"}, {"PatientID": "SYNTH-2"}),
            ("STUDY", {"StudyInstanceUID": STUDY}, {}),
            ("SERIES", {"SeriesInstanceUID": SERIES}, {}),
            ("IMAGE", {"SOPInstanceUID": f"{SERIES}.1"}, {}),
            # The ID differs only in case, but the study is another one.
            ("STUDY", {"PatientID": "synth-1", "StudyInstanceUID": STUDY}, {}),
        ],
    )
    def test_result_for_other_identifiers_ends_the_query(
        self,
        bench: Bench,
        backend: FakeDicomWeb,
        caplog: pytest.LogCaptureFixture,
        level: str,
        wanted: dict[str, str],
        returned: dict[str, str],
    ) -> None:
        # A service that ignores the filters returns everything.
        backend.instances = [make_instance(**returned)]
        answer = backend._get
        backend._get = lambda parts, params: answer(  # type: ignore[method-assign]
            parts, {k: v for k, v in params.items() if k in ("limit", "offset")}
        )

        assert bench.find(identifier(level, **wanted)) == (0xC000, [])

        assert "another" in caplog.text
        assert "synth" not in gateway_log(caplog).lower()

    def test_id_that_differs_only_in_case_is_still_returned(
        self, bench: Bench, backend: FakeDicomWeb
    ) -> None:
        backend.instances = [make_instance(PatientID="SYNTH-1"), make_instance(PatientID="synth-1")]
        status, found = bench.find(identifier("STUDY", PatientID="SYNTH-1"))
        assert status == 0x0000
        assert sorted(ds.PatientID for ds in found) == ["SYNTH-1", "synth-1"]
