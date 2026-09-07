from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from project_runtime.runtime import _build_causal_engine
from project_schema import CausalMotorConfig


BASE_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def _prepare_isolated_entity(source_config: Path, output: Path) -> Path:
    raw = json.loads(source_config.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("entity.json doit contenir un objet JSON")

    genesis_value = str(raw.get("genesis", "")).strip()
    if not genesis_value:
        raise ValueError("genesis absent de la configuration d'entité")
    genesis_source = Path(genesis_value)
    if not genesis_source.is_absolute():
        genesis_source = (source_config.parent / genesis_source).resolve()
    if not genesis_source.is_file():
        raise FileNotFoundError(f"genesis introuvable: {genesis_source}")

    # Chaque run possède sa propre genèse et surtout sa propre base SQLite. Aucun worker
    # ne peut donc écrire dans l'instance persistante de Nora ni dans la base d'un voisin.
    shutil.copy2(genesis_source, output / "genesis.json")
    raw["genesis"] = "genesis.json"
    raw["database"] = "entity.db"
    isolated_config = output / "entity.json"
    _write_json(isolated_config, raw)
    return isolated_config


def _seed_scenario(engine, rng: random.Random, seed: int, start: datetime, sim_seconds: float) -> dict[str, Any]:
    actor_id = engine.config.primary_contact_id
    impulses = {
        "arousal": rng.uniform(-0.08, 0.16),
        "uncertainty": rng.uniform(0.00, 0.18),
        "social_need": rng.uniform(0.00, 0.22),
        "motivation": rng.uniform(-0.04, 0.16),
        "tension": rng.uniform(0.00, 0.14),
        "valence": rng.uniform(-0.12, 0.12),
    }
    expectations: list[dict[str, Any]] = []

    with engine.storage.transaction():
        engine.storage.ensure_relationship(actor_id, start, label=actor_id)
        seed_event_id = engine.storage.add_event(
            "campaign_seed_initialization",
            "campaign_harness",
            {"seed": seed, "impulses": impulses},
            start,
        )
        engine.state_engine.apply_impulses(
            impulses,
            start,
            reason="campaign_seed_initialization",
            event_id=seed_event_id,
        )

        # Les seeds ne changent pas les lois du moteur. Elles définissent seulement un petit
        # contexte causal reproductible afin que deux runs ne soient pas des clones parfaits.
        expectation_count = 1 + rng.randrange(3)
        for index in range(expectation_count):
            due_offset = rng.uniform(max(60.0, sim_seconds * 0.15), max(120.0, sim_seconds * 0.90))
            earliest_offset = max(0.0, due_offset - rng.uniform(60.0, min(1800.0, max(120.0, due_offset))))
            importance = rng.uniform(0.20, 0.95)
            earliest = start + timedelta(seconds=earliest_offset)
            due = start + timedelta(seconds=due_offset)
            expectation_id = engine.storage.create_expectation(
                "message_received",
                actor_id,
                f"Scénario campagne seed={seed} attente={index + 1}",
                importance,
                start,
                earliest,
                due,
                source_event_id=seed_event_id,
            )
            expectations.append(
                {
                    "expectation_id": expectation_id,
                    "importance": importance,
                    "earliest_at": earliest.isoformat(),
                    "due_at": due.isoformat(),
                }
            )

    return {
        "schema_version": 1,
        "seed": seed,
        "start_at": start.isoformat(),
        "initial_impulses": impulses,
        "expectations": expectations,
        "notes": "Contexte synthétique reproductible; les lois et décisions sont celles du vrai causal_motor.",
    }


def run(
    *,
    seed: int,
    output: Path,
    entity_config: Path,
    motor_config: Path,
    sim_minutes: float,
    snapshot_every: int,
) -> dict[str, Any]:
    if sim_minutes <= 0:
        raise ValueError("sim_minutes doit être strictement positif")
    if snapshot_every < 1:
        raise ValueError("snapshot_every doit être >= 1")

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    entity_config = entity_config.resolve()
    motor_config = motor_config.resolve()

    isolated_entity_config = _prepare_isolated_entity(entity_config, output)
    motor = CausalMotorConfig.load(motor_config)

    # Heure absolue déterministe par seed : un même seed donne le même scénario quel que soit
    # le serveur ou l'heure réelle à laquelle le benchmark est lancé.
    year_seconds = 365 * 24 * 3600
    start = BASE_EPOCH + timedelta(seconds=seed % year_seconds)
    rng = random.Random(seed)
    wall_started = time.perf_counter()

    engine = _build_causal_engine(
        entity_config_path=isolated_entity_config,
        motor_config=motor,
        motor_config_path=motor_config,
        initialize=True,
        now=start,
    )

    sim_seconds = sim_minutes * 60.0
    scenario = _seed_scenario(engine, rng, seed, start, sim_seconds)
    _write_json(output / "scenario.json", scenario)

    tick_seconds = float(engine.config.tick_seconds)
    total_ticks = max(1, int(math.ceil(sim_seconds / tick_seconds)))
    decision_counts: Counter[str] = Counter()
    would_act = 0
    trajectory_path = output / "trajectory.jsonl"

    with trajectory_path.open("w", encoding="utf-8", newline="\n") as trajectory:
        for step in range(1, total_ticks + 1):
            elapsed = min(sim_seconds, step * tick_seconds)
            at = start + timedelta(seconds=elapsed)

            # allow_action=False évite de dépendre du LLM pendant le benchmark CPU, mais le vrai
            # moteur calcule quand même l'espace des décisions et sélectionne son intention.
            tick = engine.tick(at, allow_action=False)
            selected = tick.get("selected") or {}
            kind = str(selected.get("kind", "unknown"))
            decision_counts[kind] += 1
            if kind != "silence" and float(selected.get("utility", 0.0)) >= engine.config.action_threshold:
                would_act += 1

            if step == 1 or step == total_ticks or step % snapshot_every == 0:
                status = engine.status(at)
                record = {
                    "step": step,
                    "simulated_seconds": elapsed,
                    "time": at.isoformat(),
                    "selected": selected,
                    "candidates": tick.get("candidates") or [],
                    "state_revision": status.get("state_revision"),
                    "state": status.get("state"),
                    "personality": status.get("personality"),
                    "relationship_primary_contact": status.get("relationship_primary_contact"),
                    "expectations": status.get("expectations"),
                }
                trajectory.write(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n")

    final_time = start + timedelta(seconds=sim_seconds)
    final_status = engine.status(final_time)
    _write_json(output / "final_status.json", final_status)

    wall_seconds = max(time.perf_counter() - wall_started, 1e-9)
    summary = {
        "schema_version": 1,
        "worker_kind": "causal_motor",
        "entity_id": engine.config.entity_id,
        "model_id": engine.model.model_id,
        "model_version": engine.model.version,
        "seed": seed,
        "start_at": start.isoformat(),
        "simulated_minutes": sim_minutes,
        "tick_seconds": tick_seconds,
        "ticks": total_ticks,
        "wall_seconds": wall_seconds,
        "ticks_per_second": total_ticks / wall_seconds,
        "decision_counts": dict(sorted(decision_counts.items())),
        "would_act_without_action_suppression": would_act,
        "action_suppressed_for_benchmark": True,
        "artifacts": {
            "database": "entity.db",
            "scenario": "scenario.json",
            "trajectory": "trajectory.jsonl",
            "final_status": "final_status.json",
        },
    }
    _write_json(output / "summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Worker de campagne utilisant le vrai moteur causal de Projet C dans une instance isolée."
    )
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--entity-config", type=Path, default=Path("entities/nora/entity.json"))
    parser.add_argument("--motor-config", type=Path, default=Path("config/causal_motor.json"))
    parser.add_argument("--sim-minutes", type=float, default=180.0)
    parser.add_argument("--snapshot-every", type=int, default=10)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    summary = run(
        seed=args.seed,
        output=args.output,
        entity_config=args.entity_config,
        motor_config=args.motor_config,
        sim_minutes=args.sim_minutes,
        snapshot_every=args.snapshot_every,
    )
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
