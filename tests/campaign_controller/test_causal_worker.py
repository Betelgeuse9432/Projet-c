from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from tools.campaign_causal_worker import run


ROOT = Path(__file__).resolve().parents[2]


def test_real_causal_worker_is_isolated_and_produces_a_trajectory(tmp_path: Path) -> None:
    output = tmp_path / "run"
    summary = run(
        seed=424242,
        output=output,
        entity_config=ROOT / "entities" / "nora" / "entity.json",
        motor_config=ROOT / "config" / "causal_motor.json",
        sim_minutes=1.0,
        snapshot_every=1,
    )

    assert summary["worker_kind"] == "causal_motor"
    assert summary["entity_id"] == "nora"
    assert summary["seed"] == 424242
    assert summary["ticks"] == 2
    assert summary["action_suppressed_for_benchmark"] is True
    assert sum(summary["decision_counts"].values()) == summary["ticks"]

    for name in ("entity.db", "entity.json", "genesis.json", "scenario.json", "trajectory.jsonl", "final_status.json", "summary.json"):
        assert (output / name).is_file(), name

    with sqlite3.connect(output / "entity.db") as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    scenario = json.loads((output / "scenario.json").read_text(encoding="utf-8"))
    assert scenario["seed"] == 424242
    assert scenario["expectations"]

    lines = (output / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    last = json.loads(lines[-1])
    assert first["step"] == 1
    assert last["step"] == 2
    assert last["state_revision"] >= first["state_revision"]


def test_same_seed_reuses_same_causal_scenario_values(tmp_path: Path) -> None:
    scenarios = []
    for index in range(2):
        output = tmp_path / f"run-{index}"
        run(
            seed=777,
            output=output,
            entity_config=ROOT / "entities" / "nora" / "entity.json",
            motor_config=ROOT / "config" / "causal_motor.json",
            sim_minutes=1.0,
            snapshot_every=2,
        )
        scenario = json.loads((output / "scenario.json").read_text(encoding="utf-8"))
        scenarios.append(
            {
                "start_at": scenario["start_at"],
                "initial_impulses": scenario["initial_impulses"],
                "expectations": [
                    {
                        "importance": item["importance"],
                        "earliest_at": item["earliest_at"],
                        "due_at": item["due_at"],
                    }
                    for item in scenario["expectations"]
                ],
            }
        )

    assert scenarios[0] == scenarios[1]
