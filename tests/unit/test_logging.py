"""Tests for logging configuration."""

from __future__ import annotations

import logging

import pytest

from dicom_gateway.logging import configure_logging


class TestConfigureLogging:
    def setup_method(self) -> None:
        logging.getLogger("pynetdicom").handlers.clear()
        logger = logging.getLogger("dicom_gateway")
        logger.handlers.clear()
        logger.setLevel(logging.WARNING)

    def test_json_format(self) -> None:
        configure_logging(level="DEBUG", fmt="json")
        logger = logging.getLogger("dicom_gateway")
        assert logger.level == logging.DEBUG
        assert len(logger.handlers) == 1

    def test_text_format(self) -> None:
        configure_logging(level="INFO", fmt="text")
        logger = logging.getLogger("dicom_gateway")
        assert logger.level == logging.INFO
        assert len(logger.handlers) == 1

    def test_idempotent(self) -> None:
        configure_logging(level="INFO", fmt="json")
        configure_logging(level="DEBUG", fmt="json")
        logger = logging.getLogger("dicom_gateway")
        assert len(logger.handlers) == 1

    def test_invalid_level_defaults_to_info(self) -> None:
        configure_logging(level="INVALID", fmt="json")
        logger = logging.getLogger("dicom_gateway")
        assert logger.level == logging.INFO

    def test_http_library_request_logging_is_off(self, caplog: pytest.LogCaptureFixture) -> None:
        # httpx logs each request URL, including query values, at INFO.
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.NOTSET)

        with caplog.at_level(logging.DEBUG):  # an application logging everything
            configure_logging(level="DEBUG", fmt="json")

            for name in ("httpx", "httpcore"):
                assert not logging.getLogger(name).isEnabledFor(logging.INFO)

    @pytest.mark.parametrize(
        ("message", "shown"),
        [
            ("Association Rejected", "Association Rejected"),
            ("No presentation context for 'X'", "No presentation context for 'X'"),
            ("Cannot use ZZSECRET", "pynetdicom reported a problem in test_logging"),
            (ValueError("ZZSECRET"), "ValueError"),
        ],
    )
    def test_pynetdicom_problems_are_shown_without_unknown_text(
        self, capsys: pytest.CaptureFixture[str], message: object, shown: str
    ) -> None:
        configure_logging(level="INFO", fmt="text")
        logger = logging.getLogger("pynetdicom.association")
        try:
            raise RuntimeError("ZZSECRET")
        except RuntimeError:
            logger.exception(message)
        logger.info("ZZSECRET")
        output = capsys.readouterr().out
        assert shown in output
        assert "ZZSECRET" not in output
