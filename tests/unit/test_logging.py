"""Tests for logging configuration."""

from __future__ import annotations

import logging

from dicom_gateway.logging import configure_logging


class TestConfigureLogging:
    def setup_method(self) -> None:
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
