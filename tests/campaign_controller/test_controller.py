from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

import campaign_controller.core as campaign_core
from campaign_controller.core import (
    CampaignConfig,
    CampaignController,
    auto_worker_candidates,
    load_status,
    request_stop,
    select_best_worker_count,
    verify_campaign,
)
from campaign_controller.machine import collect_machine_profile


def _make_config(tmp_path: Path, worker_source: str, *, fixed_workers: int = 2) -> CampaignConfig:
    worker = tmp_path / "worker.py"
    worker.write_text(worker_source, encoding="utf-8")
    config_path = tmp_path / "campaign.json"
    config_path.write_text(
        json.dumps(
            {
                "campaign_id": "test",
                "root_dir": "runtime",
                "working_directory": ".",
                "command": ["{python}", str(worker), "{seed}", "{run_dir}"],
                "seed_start": 100,
                "fixed_workers": fixed_workers,
                "calibration": {"enabled": False},
                "min_free_disk_gb": 0,
                "max_consecutive_failures": 5,
            }
        ),
        encoding="utf-8",
    )
    return CampaignConfig.from_file(config_path)


def _wait_for(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition non atteinte avant timeout")


def _windows_access_denied() -> PermissionError:
    error = PermissionError("simulated Windows access denied")
    error.winerror = 5
    return error


def test_atomic_write_retries_transient_windows_access_denied(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "state.json"
    original_replace = campaign_core.os.replace
    calls = 0

    def flaky_replace(source, destination) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _windows_access_denied()
        original_replace(source, destination)

    monkeypatch.setattr(campaign_core.os, "replace", flaky_replace)
    monkeypatch.setattr(campaign_core.time, "sleep", lambda _: None)

    campaign_core._atomic_write_json(target, {"ok": True})

    assert calls == 2
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}


def test_atomic_write_propagates_persistent_windows_access_denied(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "state.json"
    calls = 0

    def denied_replace(source, destination) -> None:
        nonlocal calls
        calls += 1
        raise _windows_access_denied()

    monkeypatch.setattr(campaign_core.os, "replace", denied_replace)
    monkeypatch.setattr(campaign_core.time, "sleep", lambda _: None)

    with pytest.raises(PermissionError):
        campaign_core._atomic_write_json(target, {"ok": True})

    assert calls == campaign_core._ATOMIC_REPLACE_ATTEMPTS
    assert not target.exists()


def test_atomic_write_does_not_retry_unrelated_permission_error(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "state.json"
    replace_calls = 0
    sleep_calls = 0

    def denied_replace(source, destination) -> None:
        nonlocal replace_calls
        replace_calls += 1
        raise PermissionError("simulated unrelated permission error")

    def record_sleep(seconds: float) -> None:
        nonlocal sleep_calls
        sleep_calls += 1

    monkeypatch.setattr(campaign_core.os, "replace", denied_replace)
    monkeypatch.setattr(campaign_core.time, "sleep", record_sleep)

    with pytest.raises(PermissionError):
        campaign_core._atomic_write_json(target, {"ok": True})

    assert replace_calls == 1
    assert sleep_calls == 0
    assert not target.exists()


def test_atomic_write_cleans_temp_after_definitive_replace_failure(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "state.json"
    failure = _windows_access_denied()

    def denied_replace(source, destination) -> None:
        raise failure

    monkeypatch.setattr(campaign_core.os, "replace", denied_replace)
    monkeypatch.setattr(campaign_core.time, "sleep", lambda _: None)

    with pytest.raises(PermissionError) as exc_info:
        campaign_core._atomic_write_json(target, {"ok": True})

    assert exc_info.value is failure
    assert not target.exists()
    assert list(tmp_path.glob(".state.json.*.tmp")) == []


def test_atomic_write_preserves_replace_error_when_temp_cleanup_fails(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "state.json"
    replace_failure = _windows_access_denied()
    cleanup_failure = PermissionError("simulated temp cleanup failure")
    original_unlink = Path.unlink
    cleanup_calls = 0

    def denied_replace(source, destination) -> None:
        raise replace_failure

    def denied_unlink(path: Path, *args, **kwargs) -> None:
        nonlocal cleanup_calls
        cleanup_calls += 1
        raise cleanup_failure

    monkeypatch.setattr(campaign_core.os, "replace", denied_replace)
    monkeypatch.setattr(campaign_core.time, "sleep", lambda _: None)
    monkeypatch.setattr(Path, "unlink", denied_unlink)

    with pytest.raises(PermissionError) as exc_info:
        campaign_core._atomic_write_json(target, {"ok": True})

    assert exc_info.value is replace_failure
    assert cleanup_calls == 1
    assert not target.exists()

    temp_files = list(tmp_path.glob(".state.json.*.tmp"))
    assert len(temp_files) == 1
    original_unlink(temp_files[0])


def test_auto_candidates_are_bounded_and_sorted() -> None:
    assert auto_worker_candidates(1) == [1]
    values = auto_worker_candidates(32, max_workers=20)
    assert values == sorted(set(values))
    assert values[0] == 1
    assert values[-1] == 20
    assert all(1 <= value <= 20 for value in values)


def test_select_best_prefers_smallest_within_two_percent() -> None:
    samples = [
        {"workers": 8, "throughput_runs_per_second": 9.8},
        {"workers": 12, "throughput_runs_per_second": 10.15},
        {"workers": 16, "throughput_runs_per_second": 10.18},
    ]
    assert select_best_worker_count(samples) == 12


def test_machine_profile_is_portable(tmp_path: Path) -> None:
    profile = collect_machine_profile(tmp_path)
    assert profile["logical_cpu_count"] >= 1
    assert profile["python_executable"] == sys.executable
    assert profile["disk_total_bytes"] > 0


def test_manual_stop_drains_active_jobs_and_verifies(tmp_path: Path) -> None:
    config = _make_config(
        tmp_path,
        """
import pathlib
import sys
import time

seed = int(sys.argv[1])
run_dir = pathlib.Path(sys.argv[2])
(run_dir / "started.txt").write_text(str(seed), encoding="utf-8")
time.sleep(0.08)
(run_dir / "payload.txt").write_text(f"done:{seed}", encoding="utf-8")
""",
        fixed_workers=2,
    )

    errors: list[BaseException] = []

    def target() -> None:
        try:
            CampaignController(config).run()
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()

    _wait_for(lambda: load_status(config).get("active_runs", 0) >= 1)
    request_stop(config)
    thread.join(timeout=10)

    assert not thread.is_alive()
    assert not errors
    status = load_status(config)
    assert status["state"] == "READY"
    assert status["stop_requested"] is True
    assert status["completed_runs"] >= 1
    assert status["active_runs"] == 0

    report = verify_campaign(config)
    assert report["ok"] is True
    assert report["checked_runs"] == status["completed_runs"]


def test_stop_does_not_kill_running_job(tmp_path: Path) -> None:
    config = _make_config(
        tmp_path,
        """
import pathlib
import sys
import time

seed = int(sys.argv[1])
run_dir = pathlib.Path(sys.argv[2])
(run_dir / "started.txt").write_text(str(seed), encoding="utf-8")
time.sleep(0.25)
(run_dir / "finished.txt").write_text(str(seed), encoding="utf-8")
""",
        fixed_workers=1,
    )

    thread = threading.Thread(target=lambda: CampaignController(config).run(), daemon=True)
    thread.start()
    _wait_for(lambda: load_status(config).get("active_runs", 0) == 1)
    request_stop(config)
    thread.join(timeout=10)

    assert not thread.is_alive()
    status = load_status(config)
    assert status["state"] == "READY"
    assert status["completed_runs"] == 1
    assert status["failed_runs"] == 0

    run_dirs = list((config.campaign_dir / "completed").iterdir())
    assert len(run_dirs) == 1
    assert (run_dirs[0] / "finished.txt").exists()
