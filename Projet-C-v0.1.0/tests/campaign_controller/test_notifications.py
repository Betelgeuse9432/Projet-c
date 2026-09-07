from __future__ import annotations

import json

import pytest

from campaign_controller.notifications import (
    NotificationError,
    build_failed_message,
    load_telegram_config,
    try_notify_failed,
)


def _write_config(tmp_path, telegram):
    path = tmp_path / "campaign.json"
    path.write_text(
        json.dumps(
            {
                "campaign_id": "test",
                "command": ["python", "worker.py"],
                "notifications": {"telegram": telegram},
            }
        ),
        encoding="utf-8",
    )
    return path


def test_telegram_defaults_to_disabled(tmp_path):
    path = _write_config(tmp_path, {})
    settings = load_telegram_config(path)
    assert settings.enabled is False
    assert settings.bot_token_env == "PROJECT_C_TELEGRAM_BOT_TOKEN"
    assert settings.chat_id_env == "PROJECT_C_TELEGRAM_CHAT_ID"


def test_failed_message_contains_context():
    message = build_failed_message(
        "C0042",
        {
            "completed_runs": 123,
            "failed_runs": 4,
            "active_runs": 2,
            "workers": 16,
        },
        "disk full",
    )
    assert "C0042" in message
    assert "disk full" in message
    assert "123" in message
    assert "16" in message


def test_missing_credentials_are_non_fatal_for_failed_notification(tmp_path, monkeypatch):
    path = _write_config(tmp_path, {"enabled": True})
    monkeypatch.delenv("PROJECT_C_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("PROJECT_C_TELEGRAM_CHAT_ID", raising=False)

    report = try_notify_failed(path, "C0042", {"state": "FAILED"}, "boom")

    assert report["sent"] is False
    assert report["reason"] == "notification_error"
    assert "PROJECT_C_TELEGRAM_BOT_TOKEN" in report["error"]


def test_empty_environment_variable_names_are_rejected(tmp_path):
    path = _write_config(tmp_path, {"enabled": True, "bot_token_env": ""})
    with pytest.raises(NotificationError):
        load_telegram_config(path)
