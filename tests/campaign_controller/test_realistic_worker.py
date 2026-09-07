from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from tools.campaign_realistic_worker import run


ROOT = Path(__file__).resolve().parents[2]


def test_realistic_worker_exercises_full_message_cycle(tmp_path: Path) -> None:
    output = tmp_path / "run"
    summary = run(
        seed=424242,
        output=output,
        entity_config=ROOT / "entities" / "nora" / "entity.json",
        motor_config=ROOT / "config" / "causal_motor.json",
        sim_minutes=12.0,
        messages_per_hour=30.0,
        stimuli_per_hour=12.0,
        snapshot_every=4,
    )

    assert summary["worker_kind"] == "causal_motor_realistic_harness"
    assert summary["entity_id"] == "nora"
    assert summary["seed"] == 424242
    assert summary["action_suppressed_for_benchmark"] is False
    assert summary["full_causal_message_cycle"] is True
    assert summary["codec_mode"] == "synthetic_deterministic"
    assert summary["llm_network_calls"] == 0
    assert summary["messages_in"] >= 3
    assert summary["messages_out"] >= 1
    assert summary["codec_jobs"] >= summary["messages_in"]
    assert summary["codec_tasks"].get("decode_message", 0) >= summary["messages_in"]
    assert summary["database_counts"]["events"] > summary["messages_in"]
    assert summary["database_counts"]["llm_jobs"] == summary["codec_jobs"]

    for name in (
        "entity.db",
        "entity.json",
        "genesis.json",
        "scenario.json",
        "trajectory.jsonl",
        "transcript.jsonl",
        "final_status.json",
        "summary.json",
    ):
        assert (output / name).is_file(), name

    with sqlite3.connect(output / "entity.db") as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    transcript = [
        json.loads(line)
        for line in (output / "transcript.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert any(item["direction"] == "inbound" for item in transcript)
    assert any(item["direction"] == "outbound" for item in transcript)


def test_realistic_scenario_is_seed_deterministic(tmp_path: Path) -> None:
    scenarios = []
    for index in range(2):
        output = tmp_path / f"run-{index}"
        run(
            seed=777,
            output=output,
            entity_config=ROOT / "entities" / "nora" / "entity.json",
            motor_config=ROOT / "config" / "causal_motor.json",
            sim_minutes=4.0,
            messages_per_hour=30.0,
            stimuli_per_hour=12.0,
            snapshot_every=4,
        )
        scenario = json.loads((output / "scenario.json").read_text(encoding="utf-8"))
        scenarios.append(
            {
                "start_at": scenario["start_at"],
                "messages": scenario["messages"],
                "external_stimuli": scenario["external_stimuli"],
                "seeded_expectations": [
                    {
                        "importance": item["importance"],
                        "not_before_at": item["not_before_at"],
                        "due_at": item["due_at"],
                    }
                    for item in scenario["seeded_expectations"]
                ],
            }
        )

    assert scenarios[0] == scenarios[1]
