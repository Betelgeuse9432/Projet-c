from __future__ import annotations

import json
import os

import pytest

from campaign_controller.local_runtime import (
    LocalRuntimeError,
    default_runtime_path,
    load_local_runtime,
)


def test_default_runtime_path_is_next_to_campaign_config(tmp_path):
    config = tmp_path / "campaign.json"
    assert default_runtime_path(config) == tmp_path / "runtime.local.json"


def test_missing_local_runtime_is_rejected(tmp_path):
    config = tmp_path / "campaign.json"
    config.write_text("{}", encoding="utf-8")

    with pytest.raises(LocalRuntimeError, match="configuration locale absente"):
        load_local_runtime(config)


def test_local_runtime_loads_environment(tmp_path, monkeypatch):
    config = tmp_path / "campaign.json"
    config.write_text("{}", encoding="utf-8")
    runtime = tmp_path / "runtime.local.json"
    runtime.write_text(
        json.dumps(
            {
                "environment": {
                    "PROJECT_C_TEST_LOCAL_RUNTIME": "loaded",
                    "PROJECT_C_TEST_EMPTY": "",
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("PROJECT_C_TEST_LOCAL_RUNTIME", raising=False)
    monkeypatch.delenv("PROJECT_C_TEST_EMPTY", raising=False)

    report = load_local_runtime(config)

    assert os.environ["PROJECT_C_TEST_LOCAL_RUNTIME"] == "loaded"
    assert os.environ["PROJECT_C_TEST_EMPTY"] == ""
    assert "PROJECT_C_TEST_LOCAL_RUNTIME" in report["loaded_keys"]


def test_environment_must_be_an_object(tmp_path):
    config = tmp_path / "campaign.json"
    config.write_text("{}", encoding="utf-8")
    runtime = tmp_path / "runtime.local.json"
    runtime.write_text('{"environment": []}', encoding="utf-8")

    with pytest.raises(LocalRuntimeError, match="objet 'environment'"):
        load_local_runtime(config)
