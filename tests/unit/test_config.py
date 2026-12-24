"""Tests for gateway configuration."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from dicom_gateway.config import GatewayConfig, _load_move_destinations


class TestGatewayConfig:
    def test_defaults(self) -> None:
        config = GatewayConfig()
        assert config.ae_title == "DICOM_GW"
        assert config.bind_address == "0.0.0.0"
        assert config.bind_port == 11112
        assert config.max_pdu_size == 65536
        assert config.dicomweb_base_url == ""
        assert config.dicomweb_api_version == "v2"
        assert config.log_level == "INFO"
        assert config.log_format == "json"
        assert config.health_enabled is True
        assert config.health_port == 8080
        assert config.http_timeout == 30.0
        assert config.http_max_retries == 3
        assert config.shutdown_timeout == 20.0
        assert config.move_destinations == {}

    def test_frozen(self) -> None:
        config = GatewayConfig()
        with pytest.raises(AttributeError):
            config.ae_title = "CHANGED"  # type: ignore[misc]

    def test_from_env_with_all_vars(self) -> None:
        env = {
            "DICOM_GATEWAY_AE_TITLE": "MY_GW",
            "DICOM_GATEWAY_BIND_ADDRESS": "127.0.0.1",
            "DICOM_GATEWAY_BIND_PORT": "4242",
            "DICOM_GATEWAY_MAX_PDU_SIZE": "16384",
            "DICOM_GATEWAY_DICOMWEB_BASE_URL": "https://test.dicom.azure.com",
            "DICOM_GATEWAY_DICOMWEB_API_VERSION": "v1",
            "DICOM_GATEWAY_AZURE_TOKEN_AUDIENCE": "https://custom.audience",
            "DICOM_GATEWAY_LOG_LEVEL": "DEBUG",
            "DICOM_GATEWAY_LOG_FORMAT": "text",
            "DICOM_GATEWAY_HEALTH_ENABLED": "false",
            "DICOM_GATEWAY_HEALTH_PORT": "9090",
            "DICOM_GATEWAY_HTTP_TIMEOUT": "60.0",
            "DICOM_GATEWAY_HTTP_MAX_RETRIES": "5",
            "DICOM_GATEWAY_SHUTDOWN_TIMEOUT": "7.5",
        }
        with patch.dict(os.environ, env, clear=False):
            config = GatewayConfig.from_env()

        assert config.ae_title == "MY_GW"
        assert config.bind_address == "127.0.0.1"
        assert config.bind_port == 4242
        assert config.max_pdu_size == 16384
        assert config.dicomweb_base_url == "https://test.dicom.azure.com"
        assert config.dicomweb_api_version == "v1"
        assert config.azure_token_audience == "https://custom.audience"
        assert config.log_level == "DEBUG"
        assert config.log_format == "text"
        assert config.health_enabled is False
        assert config.health_port == 9090
        assert config.http_timeout == 60.0
        assert config.http_max_retries == 5
        assert config.shutdown_timeout == 7.5

    def test_from_env_uses_defaults(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            config = GatewayConfig.from_env()
        assert config.ae_title == "DICOM_GW"
        assert config.bind_port == 11112

    def test_validate_missing_base_url(self) -> None:
        config = GatewayConfig()
        with pytest.raises(ValueError, match="DICOM_GATEWAY_DICOMWEB_BASE_URL"):
            config.validate()

    def test_validate_with_base_url(self, gateway_config: GatewayConfig) -> None:
        gateway_config.validate()  # should not raise

    def test_bool_parsing(self) -> None:
        for truthy in ("true", "True", "TRUE", "1", "yes", "Yes"):
            env = {
                "DICOM_GATEWAY_HEALTH_ENABLED": truthy,
                "DICOM_GATEWAY_DICOMWEB_BASE_URL": "https://x",
            }
            with patch.dict(os.environ, env, clear=True):
                assert GatewayConfig.from_env().health_enabled is True

        for falsy in ("false", "False", "0", "no", ""):
            env = {
                "DICOM_GATEWAY_HEALTH_ENABLED": falsy,
                "DICOM_GATEWAY_DICOMWEB_BASE_URL": "https://x",
            }
            with patch.dict(os.environ, env, clear=True):
                assert GatewayConfig.from_env().health_enabled is False


class TestLoadMoveDestinations:
    def test_empty_path(self) -> None:
        assert _load_move_destinations("") == {}

    def test_missing_file(self) -> None:
        assert _load_move_destinations("/nonexistent/file.json") == {}

    def test_valid_file(self, tmp_path: Path) -> None:
        destinations = {
            "STORE_SCP": {"host": "192.168.1.100", "port": 11112},
            "PACS_DEST": {"host": "10.0.0.50", "port": 104},
        }
        dest_file = tmp_path / "destinations.json"
        dest_file.write_text(json.dumps(destinations))

        result = _load_move_destinations(str(dest_file))

        assert result == {
            "STORE_SCP": ("192.168.1.100", 11112),
            "PACS_DEST": ("10.0.0.50", 104),
        }

    def test_from_env_with_destinations_file(self, tmp_path: Path) -> None:
        destinations = {"MY_PACS": {"host": "10.0.0.1", "port": 104}}
        dest_file = tmp_path / "dest.json"
        dest_file.write_text(json.dumps(destinations))

        env = {
            "DICOM_GATEWAY_MOVE_DESTINATIONS_FILE": str(dest_file),
        }
        with patch.dict(os.environ, env, clear=True):
            config = GatewayConfig.from_env()

        assert config.move_destinations == {"MY_PACS": ("10.0.0.1", 104)}
