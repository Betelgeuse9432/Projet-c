from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from campaign_controller.core import CampaignConfig, CampaignPaths
from campaign_controller.watchdog import (
    WatchdogSettings,
    inspect_campaign,
    load_watchdog_settings,
)


def _config(tmp_path):
    config_path = tmp_path / "campaign.json"
    config_path.write_text(
        json.dumps(
            {
                "campaign_id": "watch-test",
                "root_dir": "campaigns",
                "working_directory": ".",
                "command": ["python", "-c", "print('ok')"],
                "watchdog": {
                    "poll_interval_seconds": 2,
                    "stale_after_seconds": 20,
                    "alert_cooldown_seconds": 30,
                },
            }
        ),
        encoding="utf-8",
    )
    return CampaignConfig.from_file(config_path)


def test_watchdog_settings_load_from_campaign_json(tmp_path):
    config = _config(tmp_path)
    settings = load_watchdog_settings(config.source_path)

    assert settings.poll_interval_seconds == 2
    assert settings.stale_after_seconds == 20
    assert settings.alert_cooldown_seconds == 30


def test_running_campaign_with_live_controller_is_healthy(tmp_path, monkeypatch):
    config = _config(tmp_path)
    paths = CampaignPaths.from_config(config)
    paths.ensure()
    paths.state.write_text(
        json.dumps(
            {
                "state": "RUNNING",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "completed_runs": 10,
            }
        ),
        encoding="utf-8",
    )
    paths.lock.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    monkeypatch.setattr("campaign_controller.watchdog._pid_exists", lambda pid: True)

    report = inspect_campaign(
        config,
        WatchdogSettings(
            poll_interval_seconds=1,
            stale_after_seconds=60,
            alert_cooldown_seconds=30,
        ),
    )

    assert report["controller_alive"] is True
    assert report["issues"] == []


def test_running_campaign_with_dead_controller_is_alerted(tmp_path, monkeypatch):
    config = _config(tmp_path)
    paths = CampaignPaths.from_config(config)
    paths.ensure()
    paths.state.write_text(
        json.dumps(
            {
                "state": "RUNNING",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        ),
        encoding="utf-8",
    )
    paths.lock.write_text(json.dumps({"pid": 424242}), encoding="utf-8")
    monkeypatch.setattr("campaign_controller.watchdog._pid_exists", lambda pid: False)

    report = inspect_campaign(
        config,
        WatchdogSettings(
            poll_interval_seconds=1,
            stale_after_seconds=60,
            alert_cooldown_seconds=30,
        ),
    )

    assert {item["code"] for item in report["issues"]} == {"controller_missing"}


def test_stale_running_campaign_is_alerted(tmp_path, monkeypatch):
    config = _config(tmp_path)
    paths = CampaignPaths.from_config(config)
    paths.ensure()
    stale_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    paths.state.write_text(
        json.dumps(
            {
                "state": "RUNNING",
                "updated_at": stale_at.isoformat(),
            }
        ),
        encoding="utf-8",
    )
    paths.lock.write_text(json.dumps({"pid": 1234}), encoding="utf-8")
    monkeypatch.setattr("campaign_controller.watchdog._pid_exists", lambda pid: True)

    report = inspect_campaign(
        config,
        WatchdogSettings(
            poll_interval_seconds=1,
            stale_after_seconds=30,
            alert_cooldown_seconds=30,
        ),
    )

    assert {item["code"] for item in report["issues"]} == {"state_stale"}
