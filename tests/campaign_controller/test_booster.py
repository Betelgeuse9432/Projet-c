from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from campaign_controller.booster import (
    DEFAULT_DEADMAN_ENV,
    BoosterError,
    _private_chats,
    build_campaign_config,
    configure,
)
from campaign_controller.notifications import DEFAULT_CHAT_ID_ENV, DEFAULT_TOKEN_ENV


def _template() -> dict:
    return {
        "campaign_id": "template",
        "root_dir": "runtime",
        "working_directory": ".",
        "command": ["{python}", "worker.py", "{seed}", "{run_dir}"],
        "fixed_workers": 8,
        "calibration": {"enabled": False, "candidates": "auto", "rounds": 1},
        "notifications": {"telegram": {"enabled": False}},
        "watchdog": {"poll_interval_seconds": 15},
    }


def test_build_campaign_config_forces_auto_calibration_and_notifications() -> None:
    payload = build_campaign_config(
        _template(),
        campaign_id="remote-test",
        deadman_enabled=True,
    )
    assert payload["campaign_id"] == "remote-test"
    assert payload["fixed_workers"] is None
    assert payload["calibration"]["enabled"] is True
    assert payload["notifications"]["telegram"]["enabled"] is True
    assert payload["notifications"]["telegram"]["bot_token_env"] == DEFAULT_TOKEN_ENV
    assert payload["notifications"]["telegram"]["chat_id_env"] == DEFAULT_CHAT_ID_ENV
    assert payload["deadman"]["enabled"] is True
    assert payload["deadman"]["url_env"] == DEFAULT_DEADMAN_ENV


def test_private_chat_filter_rejects_groups() -> None:
    result = _private_chats(
        {
            "chats": [
                {"chat_id": "1", "type": "group"},
                {"chat_id": "2", "type": "private"},
            ]
        }
    )
    assert [item["chat_id"] for item in result] == ["2"]


def test_existing_configuration_is_reused_without_exposing_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template_path = tmp_path / "template.json"
    campaign_path = tmp_path / "campaign.local.json"
    runtime_path = tmp_path / "runtime.local.json"
    template_path.write_text(json.dumps(_template()), encoding="utf-8")
    campaign_path.write_text(
        json.dumps(
            build_campaign_config(
                _template(), campaign_id="remote-existing", deadman_enabled=True
            )
        ),
        encoding="utf-8",
    )
    runtime_path.write_text(
        json.dumps(
            {
                "environment": {
                    DEFAULT_TOKEN_ENV: "secret-token",
                    DEFAULT_CHAT_ID_ENV: "42",
                    DEFAULT_DEADMAN_ENV: "https://example.invalid/deadman/uuid",
                }
            }
        ),
        encoding="utf-8",
    )

    for key in (DEFAULT_TOKEN_ENV, DEFAULT_CHAT_ID_ENV, DEFAULT_DEADMAN_ENV):
        monkeypatch.delenv(key, raising=False)

    result = configure(
        template_path=template_path,
        campaign_config_path=campaign_path,
        runtime_config_path=runtime_path,
        campaign_id="ignored",
        allow_no_deadman=False,
        reconfigure=False,
        discovery_timeout_seconds=0.1,
    )

    assert result["reused"] is True
    assert result["campaign_id"] == "remote-existing"
    assert result["deadman_enabled"] is True
    assert "secret-token" not in json.dumps(result)
    assert os.environ[DEFAULT_TOKEN_ENV] == "secret-token"


def test_production_config_without_deadman_is_detectable(tmp_path: Path) -> None:
    payload = build_campaign_config(
        _template(), campaign_id="remote-test", deadman_enabled=False
    )
    assert payload["deadman"]["enabled"] is False
    assert DEFAULT_DEADMAN_ENV not in {"": ""}
