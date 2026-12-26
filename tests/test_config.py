"""Unit tests for environment configuration helpers."""

from __future__ import annotations

from pathlib import Path

import pytest

from cli_bridge_toolkit import config


def test_defaults():
    assert config.get_agy_bin() == "agy"
    assert config.get_print_timeout() == "30m"
    assert config.get_agy_timeout() == 1830.0
    assert config.get_skip_permissions() is False
    assert config.get_data_dir() == Path.home() / ".cli-bridge-toolkit"
    assert config.get_debug_dir() is None
    assert config.get_api_host() == "127.0.0.1"
    assert config.get_api_port() == 8000
    assert config.get_api_key() is None
    assert config.get_max_concurrent() == 3
    assert config.get_empty_output_retries() == 2
    assert config.get_retry_delay() == 3.0


def test_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("CLI_BRIDGE_AGY_BIN", "/opt/example/agy")
    monkeypatch.setenv("CLI_BRIDGE_PRINT_TIMEOUT", "10m")
    monkeypatch.setenv("CLI_BRIDGE_AGY_TIMEOUT", "42.5")
    monkeypatch.setenv("CLI_BRIDGE_SKIP_PERMISSIONS", "true")
    monkeypatch.setenv("CLI_BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CLI_BRIDGE_DEBUG_DIR", str(tmp_path / "debug"))
    monkeypatch.setenv("CLI_BRIDGE_AGY_CONVERSATIONS_DIR", str(tmp_path / "conv"))
    monkeypatch.setenv("CLI_BRIDGE_API_HOST", "127.0.0.1")
    monkeypatch.setenv("CLI_BRIDGE_API_PORT", "9001")
    monkeypatch.setenv("CLI_BRIDGE_API_KEY", "sample-token")
    monkeypatch.setenv("CLI_BRIDGE_MAX_CONCURRENT", "5")
    monkeypatch.setenv("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "0")
    monkeypatch.setenv("CLI_BRIDGE_RETRY_DELAY", "0.25")

    assert config.get_agy_bin() == "/opt/example/agy"
    assert config.get_print_timeout() == "10m"
    assert config.get_agy_timeout() == 42.5
    assert config.get_skip_permissions() is True
    assert config.get_data_dir() == tmp_path / "data"
    assert config.get_debug_dir() == tmp_path / "debug"
    assert config.get_conversations_dir() == tmp_path / "conv"
    assert config.get_api_port() == 9001
    assert config.get_api_key() == "sample-token"
    assert config.get_max_concurrent() == 5
    assert config.get_empty_output_retries() == 0
    assert config.get_retry_delay() == 0.25


@pytest.mark.parametrize(
    "raw, expected",
    [("1", True), ("true", True), ("yes", True), ("on", True), ("0", False), ("false", False)],
)
def test_boolean_parsing(monkeypatch, raw, expected):
    monkeypatch.setenv("CLI_BRIDGE_SKIP_PERMISSIONS", raw)
    assert config.get_skip_permissions() is expected


@pytest.mark.parametrize(
    "name, value",
    [
        ("CLI_BRIDGE_API_PORT", "not-a-port"),
        ("CLI_BRIDGE_AGY_TIMEOUT", "soon"),
        ("CLI_BRIDGE_MAX_CONCURRENT", "many"),
        ("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "one"),
        ("CLI_BRIDGE_RETRY_DELAY", "later"),
    ],
)
def test_invalid_numbers_raise(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    getter = {
        "CLI_BRIDGE_API_PORT": config.get_api_port,
        "CLI_BRIDGE_AGY_TIMEOUT": config.get_agy_timeout,
        "CLI_BRIDGE_MAX_CONCURRENT": config.get_max_concurrent,
        "CLI_BRIDGE_EMPTY_OUTPUT_RETRIES": config.get_empty_output_retries,
        "CLI_BRIDGE_RETRY_DELAY": config.get_retry_delay,
    }[name]
    with pytest.raises(ValueError):
        getter()


@pytest.mark.parametrize(
    "name, value", [("CLI_BRIDGE_API_PORT", "0"), ("CLI_BRIDGE_API_PORT", "70000")]
)
def test_port_range(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        config.get_api_port()


def test_non_positive_limits(monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_AGY_TIMEOUT", "0")
    with pytest.raises(ValueError):
        config.get_agy_timeout()
    monkeypatch.setenv("CLI_BRIDGE_MAX_CONCURRENT", "0")
    with pytest.raises(ValueError):
        config.get_max_concurrent()
    monkeypatch.setenv("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "-1")
    with pytest.raises(ValueError):
        config.get_empty_output_retries()
    monkeypatch.setenv("CLI_BRIDGE_RETRY_DELAY", "-0.1")
    with pytest.raises(ValueError):
        config.get_retry_delay()


@pytest.mark.parametrize(
    "host, expected",
    [
        ("127.0.0.1", True),
        ("127.1.2.3", True),
        ("localhost", True),
        ("LOCALHOST", True),
        ("::1", True),
        ("0.0.0.0", False),
        ("192.168.1.10", False),
        ("example.com", False),
        ("", False),
    ],
)
def test_loopback_detection(host, expected):
    assert config.is_loopback_host(host) is expected


def test_bind_security():
    config.validate_bind_security("127.0.0.1", None)
    config.validate_bind_security("localhost", None)
    config.validate_bind_security("0.0.0.0", "sample-token")
    with pytest.raises(ValueError, match="CLI_BRIDGE_API_KEY"):
        config.validate_bind_security("0.0.0.0", None)
    with pytest.raises(ValueError):
        config.validate_bind_security("192.168.1.10", "")
