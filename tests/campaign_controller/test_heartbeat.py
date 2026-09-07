from __future__ import annotations

import json
from pathlib import Path

import pytest

from campaign_controller.heartbeat import (
    DEFAULT_DEADMAN_ENV,
    HeartbeatError,
    load_deadman_settings,
    ping_deadman,
)


def _write_config(path: Path, *, enabled: bool) -> None:
    path.write_text(
        json.dumps(
            {
                "deadman": {
                    "enabled": enabled,
                    "url_env": DEFAULT_DEADMAN_ENV,
                    "timeout_seconds": 2,
                    "interval_seconds": 30,
                    "grace_seconds": 120,
                }
            }
        ),
        encoding="utf-8",
    )


def test_deadman_disabled_is_a_noop(tmp_path: Path) -> None:
    config = tmp_path / "campaign.json"
    _write_config(config, enabled=False)
    result = ping_deadman(config)
    assert result == {"sent": False, "reason": "deadman_disabled"}


def test_deadman_settings_are_bounded(tmp_path: Path) -> None:
    config = tmp_path / "campaign.json"
    config.write_text(
        json.dumps(
            {
                "deadman": {
                    "enabled": True,
                    "interval_seconds": 1,
                    "grace_seconds": 1,
                    "timeout_seconds": 0.1,
                }
            }
        ),
        encoding="utf-8",
    )
    settings = load_deadman_settings(config)
    assert settings.interval_seconds == 10.0
    assert settings.grace_seconds == 30.0
    assert settings.timeout_seconds == 1.0


def test_deadman_requires_external_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "campaign.json"
    _write_config(config, enabled=True)
    monkeypatch.delenv(DEFAULT_DEADMAN_ENV, raising=False)
    with pytest.raises(HeartbeatError, match="absente ou vide"):
        ping_deadman(config)


def test_deadman_sends_get_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "campaign.json"
    _write_config(config, enabled=True)
    monkeypatch.setenv(DEFAULT_DEADMAN_ENV, "https://example.invalid/ping")

    captured = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self, size=-1):
            return b"ok"

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    result = ping_deadman(config)
    assert result["sent"] is True
    assert captured == {
        "url": "https://example.invalid/ping",
        "method": "GET",
        "timeout": 2.0,
    }
