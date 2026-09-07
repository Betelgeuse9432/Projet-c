from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Le harness est volontairement exécuté depuis un checkout complet du dépôt : il réutilise
# le codec synthétique canonique des tests afin d'exercer tout le chemin causal sans dépendre
# d'un serveur LLM ni polluer le benchmark CPU avec un modèle externe.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from causal_motor.models import InboundMessage
from project_runtime.runtime import _build_causal_engine
from project_schema import CausalMotorConfig
from tests.fixtures.synthetic_codec import synthetic_reply


BASE_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)

MESSAGE_TEMPLATES = (
    "comment tu vas ?",
    "bonjour Nora",
    "qu'est-ce que tu penses de moi ?",
    "tu as des objectifs ?",
    "merci, c'est super",
    "je suis un peu triste aujourd'hui",
    "tu me connais ?",
    "pourquoi tu veux me parler ?",
    "tu comprends ce que je dis ?",
    "qu'est-ce que tu penses de toi-même ?",
    "tu sais faire quoi ?",
    "lol",
    "et donc ?",
    "non, ce n'est pas ce que j'ai demandé",
    "quoi de neuf ?",
    "tu te souviens de ce que je t'ai dit récemment ?",
)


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

    shutil.copy2(genesis_source, output / "genesis.json")
    raw["genesis"] = "genesis.json"
    raw["database"] = "entity.db"
    isolated = output / "entity.json"
    _write_json(isolated, raw)
    return isolated


def _normalise(text: str) -> str:
    return " ".join(text.split())


def _scenario_messages(
    rng: random.Random,
    *,
    seed: int,
    sim_minutes: float,
    messages_per_hour: float,
) -> list[dict[str, Any]]:
    count = max(2, int(round((sim_minutes / 60.0) * messages_per_hour)))
    horizon_seconds = max(60.0, sim_minutes * 60.0)

    # On crée des périodes d'activité et de silence. Les fenêtres silencieuses sont utiles pour
    # laisser les attentes et la dynamique temporelle évoluer, au lieu de transformer Nora en
    # standard téléphonique recevant un message toutes les N secondes sans respiration causale.
    offsets: list[float] = [min(30.0, horizon_seconds * 0.05)]
    cycle_seconds = 3600.0
    active_fraction = 0.62
    while len(offsets) < count:
        cycle = rng.randrange(max(1, int(math.ceil(horizon_seconds / cycle_seconds))))
        cycle_start = cycle * cycle_seconds
        active_end = min(horizon_seconds - 1.0, cycle_start + cycle_seconds * active_fraction)
        if active_end <= cycle_start:
            candidate = rng.uniform(1.0, max(1.0, horizon_seconds - 1.0))
        else:
            candidate = rng.uniform(cycle_start + 1.0, active_end)
        offsets.append(candidate)
    offsets = sorted(min(max(1.0, value), horizon_seconds - 0.001) for value in offsets[:count])

    marker = f"M{seed % 997:03d}"
    secret = 10 + (seed % 89)
    forced = [
        "comment tu vas ?",
        f"retiens que le marqueur {marker} vaut {secret}",
        f"tu te souviens du marqueur {marker} ?",
    ]

    messages: list[dict[str, Any]] = []
    for index, offset in enumerate(offsets):
        if index < len(forced):
            text = forced[index]
        else:
            text = rng.choice(MESSAGE_TEMPLATES)
        messages.append(
            {
                "index": index + 1,
                "offset_seconds": offset,
                "text": _normalise(text),
                "message_id": f"sim-{seed}-{index + 1:04d}",
            }
        )
    return messages


def _scenario_stimuli(
    rng: random.Random,
    *,
    sim_minutes: float,
    stimuli_per_hour: float,
) -> list[dict[str, Any]]:
    count = max(1, int(round((sim_minutes / 60.0) * stimuli_per_hour)))
    horizon_seconds = max(60.0, sim_minutes * 60.0)
    offsets = sorted(rng.uniform(1.0, horizon_seconds - 0.001) for _ in range(count))
    events: list[dict[str, Any]] = []
    for index, offset in enumerate(offsets):
        events.append(
            {
                "index": index + 1,
                "offset_seconds": offset,
                "impulses": {
                    "arousal": rng.uniform(-0.04, 0.09),
                    "uncertainty": rng.uniform(-0.03, 0.10),
                    "social_need": rng.uniform(-0.05, 0.08),
                    "motivation": rng.uniform(-0.04, 0.08),
                    "tension": rng.uniform(-0.03, 0.09),
                    "valence": rng.uniform(-0.08, 0.08),
                },
            }
        )
    return events


def _seed_environment(engine, rng: random.Random, seed: int, start: datetime, sim_seconds: float) -> list[dict[str, Any]]:
    initial_impulses = {
        "arousal": rng.uniform(-0.08, 0.16),
        "uncertainty": rng.uniform(0.00, 0.18),
        "social_need": rng.uniform(0.00, 0.22),
        "motivation": rng.uniform(-0.04, 0.16),
        "tension": rng.uniform(0.00, 0.14),
        "valence": rng.uniform(-0.12, 0.12),
    }
    expectations: list[dict[str, Any]] = []
    actor_id = engine.config.primary_contact_id

    with engine.storage.transaction():
        engine.storage.ensure_relationship(actor_id, start, label=actor_id)
        seed_event_id = engine.storage.add_event(
            "campaign_realistic_seed",
            "campaign_harness",
            {"seed": seed, "initial_impulses": initial_impulses},
            start,
        )
        engine.state_engine.apply_impulses(
            initial_impulses,
            start,
            reason="campaign_realistic_seed",
            event_id=seed_event_id,
        )

        # Ces attentes non linguistiques garantissent que le harness exerce aussi la branche
        # "attente manquée" dans une durée de simulation raisonnable. Elles ne modifient aucune
        # loi du moteur et restent entièrement déterministes par seed.
        expectation_count = 2 + rng.randrange(3)
        for index in range(expectation_count):
            due_offset = rng.uniform(max(120.0, sim_seconds * 0.08), max(180.0, sim_seconds * 0.82))
            not_before_offset = max(0.0, due_offset - rng.uniform(60.0, min(900.0, max(120.0, due_offset))))
            importance = rng.uniform(0.25, 0.90)
            not_before = start + timedelta(seconds=not_before_offset)
            due = start + timedelta(seconds=due_offset)
            expectation_id = engine.storage.create_expectation(
                "external_signal",
                None,
                f"Signal environnemental attendu seed={seed} attente={index + 1}",
                importance,
                start,
                not_before,
                due,
                source_event_id=seed_event_id,
            )
            expectations.append(
                {
                    "expectation_id": expectation_id,
                    "importance": importance,
                    "not_before_at": not_before.isoformat(),
                    "due_at": due.isoformat(),
                }
            )
    return expectations


def _drain_codec(engine, at: datetime, metrics: dict[str, Any], transcript, last_outbound_id: str | None) -> str | None:
    protocol_version = engine.interpreter.contracts.protocol_version
    safety = 0
    while engine.storage.has_open_llm_jobs():
        safety += 1
        if safety > 32:
            raise RuntimeError("boucle codec synthétique anormalement longue (>32 jobs pour un tour)")
        job_id = engine.storage.causal_head_job_id()
        if not job_id:
            raise RuntimeError("job causal ouvert sans causal_head_job_id")
        job = engine.storage.job(job_id)
        if job is None:
            raise RuntimeError(f"job causal introuvable: {job_id}")

        reply = synthetic_reply(job, protocol_version)
        result = engine.process_codec_reply(reply, at)
        metrics["codec_jobs"] += 1
        metrics["codec_tasks"][job.task] += 1

        selected = result.get("selected_intention")
        if isinstance(selected, dict) and selected.get("kind"):
            metrics["message_decisions"][str(selected["kind"])] += 1

        if job.task == "encode_message":
            message_id = result.get("message_id")
            if message_id:
                outbound = engine.storage.outbound_message(str(message_id)) or {}
                transcript.write(
                    json.dumps(
                        {
                            "direction": "outbound",
                            "time": at.isoformat(),
                            "message_id": str(message_id),
                            "text": str(outbound.get("text", "")),
                            "reason": outbound.get("reason"),
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    + "\n"
                )
                engine.deliver_message(str(message_id), now=at)
                metrics["messages_out"] += 1
                last_outbound_id = str(message_id)

    return last_outbound_id


def _apply_external_stimulus(engine, item: dict[str, Any], at: datetime) -> None:
    with engine.storage.transaction():
        event_id = engine.storage.add_event(
            "campaign_external_stimulus",
            "campaign_harness",
            {"index": item["index"], "impulses": item["impulses"]},
            at,
        )
        engine.state_engine.apply_impulses(
            dict(item["impulses"]),
            at,
            reason="campaign_external_stimulus",
            event_id=event_id,
        )


def _db_counts(path: Path) -> dict[str, int]:
    tables = (
        "events",
        "variable_changes",
        "memories",
        "relationships",
        "expectations",
        "llm_jobs",
        "outbound_messages",
        "learning_evidence",
    )
    counts: dict[str, int] = {}
    with sqlite3.connect(path) as connection:
        for table in tables:
            counts[table] = int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    return counts


def run(
    *,
    seed: int,
    output: Path,
    entity_config: Path,
    motor_config: Path,
    sim_minutes: float,
    messages_per_hour: float,
    stimuli_per_hour: float,
    snapshot_every: int,
) -> dict[str, Any]:
    if sim_minutes <= 0:
        raise ValueError("sim_minutes doit être strictement positif")
    if messages_per_hour <= 0:
        raise ValueError("messages_per_hour doit être strictement positif")
    if stimuli_per_hour < 0:
        raise ValueError("stimuli_per_hour doit être positif ou nul")
    if snapshot_every < 1:
        raise ValueError("snapshot_every doit être >= 1")

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    entity_config = entity_config.resolve()
    motor_config = motor_config.resolve()
    isolated_entity_config = _prepare_isolated_entity(entity_config, output)
    motor = CausalMotorConfig.load(motor_config)

    year_seconds = 365 * 24 * 3600
    start = BASE_EPOCH + timedelta(seconds=seed % year_seconds)
    rng = random.Random(seed)
    sim_seconds = sim_minutes * 60.0

    messages = _scenario_messages(
        rng,
        seed=seed,
        sim_minutes=sim_minutes,
        messages_per_hour=messages_per_hour,
    )
    stimuli = _scenario_stimuli(
        rng,
        sim_minutes=sim_minutes,
        stimuli_per_hour=stimuli_per_hour,
    )

    wall_started = time.perf_counter()
    engine = _build_causal_engine(
        entity_config_path=isolated_entity_config,
        motor_config=motor,
        motor_config_path=motor_config,
        initialize=True,
        now=start,
    )
    expectations = _seed_environment(engine, rng, seed, start, sim_seconds)

    scenario = {
        "schema_version": 1,
        "seed": seed,
        "start_at": start.isoformat(),
        "simulated_minutes": sim_minutes,
        "codec_mode": "synthetic_deterministic",
        "messages": messages,
        "external_stimuli": stimuli,
        "seeded_expectations": expectations,
        "notes": (
            "Le moteur causal et tout le cycle message->décodage->décision->encodage->"
            "auto-perception->livraison sont réels. Seul le codec LLM est remplacé par le "
            "simulateur déterministe canonique des tests."
        ),
    }
    _write_json(output / "scenario.json", scenario)

    tick_seconds = float(engine.config.tick_seconds)
    total_ticks = max(1, int(math.ceil(sim_seconds / tick_seconds)))
    metrics: dict[str, Any] = {
        "messages_in": 0,
        "messages_out": 0,
        "codec_jobs": 0,
        "codec_tasks": Counter(),
        "tick_decisions": Counter(),
        "message_decisions": Counter(),
        "external_stimuli": 0,
    }

    message_cursor = 0
    stimulus_cursor = 0
    last_outbound_id: str | None = None
    trajectory_path = output / "trajectory.jsonl"
    transcript_path = output / "transcript.jsonl"

    with trajectory_path.open("w", encoding="utf-8", newline="\n") as trajectory, transcript_path.open(
        "w", encoding="utf-8", newline="\n"
    ) as transcript:
        for step in range(1, total_ticks + 1):
            elapsed = min(sim_seconds, step * tick_seconds)
            at = start + timedelta(seconds=elapsed)

            while stimulus_cursor < len(stimuli) and float(stimuli[stimulus_cursor]["offset_seconds"]) <= elapsed:
                item = stimuli[stimulus_cursor]
                _apply_external_stimulus(engine, item, at)
                metrics["external_stimuli"] += 1
                stimulus_cursor += 1

            while message_cursor < len(messages) and float(messages[message_cursor]["offset_seconds"]) <= elapsed:
                item = messages[message_cursor]
                reply_to = last_outbound_id if last_outbound_id and rng.random() < 0.72 else None
                message = InboundMessage(
                    message_id=str(item["message_id"]),
                    channel_id=f"private:{engine.config.primary_contact_id}:{engine.config.entity_id}",
                    sender_id=engine.config.primary_contact_id,
                    recipient_ids=(engine.config.entity_id,),
                    visibility="private",
                    content=str(item["text"]),
                    normalized_content=str(item["text"]),
                    created_at=at.isoformat(),
                    reply_to=reply_to,
                    thread_id=f"campaign-{seed}",
                    hop_count=0,
                )
                engine.receive_message(message, now=at)
                transcript.write(
                    json.dumps(
                        {
                            "direction": "inbound",
                            "time": at.isoformat(),
                            "message_id": message.message_id,
                            "reply_to": reply_to,
                            "text": message.content,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    + "\n"
                )
                metrics["messages_in"] += 1
                last_outbound_id = _drain_codec(engine, at, metrics, transcript, last_outbound_id)
                message_cursor += 1

            tick = engine.tick(at, allow_action=True)
            selected = tick.get("selected") or {}
            metrics["tick_decisions"][str(selected.get("kind", "unknown"))] += 1
            if tick.get("llm_job_id"):
                last_outbound_id = _drain_codec(engine, at, metrics, transcript, last_outbound_id)

            if step == 1 or step == total_ticks or step % snapshot_every == 0:
                status = engine.status(at)
                trajectory.write(
                    json.dumps(
                        {
                            "step": step,
                            "simulated_seconds": elapsed,
                            "time": at.isoformat(),
                            "selected": selected,
                            "state_revision": status.get("state_revision"),
                            "state": status.get("state"),
                            "personality": status.get("personality"),
                            "relationship_primary_contact": status.get("relationship_primary_contact"),
                            "pending_expectations": len(status.get("expectations") or []),
                            "open_llm_jobs": sum(
                                1
                                for job in status.get("llm_jobs") or []
                                if str(job.get("status")) in {"pending", "exported"}
                            ),
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )

    final_time = start + timedelta(seconds=sim_seconds)
    final_status = engine.status(final_time)
    _write_json(output / "final_status.json", final_status)

    counts = _db_counts(output / "entity.db")
    wall_seconds = max(time.perf_counter() - wall_started, 1e-9)
    summary = {
        "schema_version": 1,
        "worker_kind": "causal_motor_realistic_harness",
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
        "messages_per_hour_target": messages_per_hour,
        "stimuli_per_hour_target": stimuli_per_hour,
        "messages_in": metrics["messages_in"],
        "messages_out": metrics["messages_out"],
        "external_stimuli": metrics["external_stimuli"],
        "codec_jobs": metrics["codec_jobs"],
        "codec_tasks": dict(sorted(metrics["codec_tasks"].items())),
        "tick_decisions": dict(sorted(metrics["tick_decisions"].items())),
        "message_decisions": dict(sorted(metrics["message_decisions"].items())),
        "database_counts": counts,
        "action_suppressed_for_benchmark": False,
        "full_causal_message_cycle": True,
        "codec_mode": "synthetic_deterministic",
        "llm_network_calls": 0,
        "artifacts": {
            "database": "entity.db",
            "scenario": "scenario.json",
            "trajectory": "trajectory.jsonl",
            "transcript": "transcript.jsonl",
            "final_status": "final_status.json",
        },
    }
    _write_json(output / "summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Harness réaliste du moteur causal : messages, codec synthétique déterministe, "
            "décisions/actions, auto-perception, attentes, mémoire et stimuli externes."
        )
    )
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--entity-config", type=Path, default=Path("entities/nora/entity.json"))
    parser.add_argument("--motor-config", type=Path, default=Path("config/causal_motor.json"))
    parser.add_argument("--sim-minutes", type=float, default=360.0)
    parser.add_argument("--messages-per-hour", type=float, default=18.0)
    parser.add_argument("--stimuli-per-hour", type=float, default=12.0)
    parser.add_argument("--snapshot-every", type=int, default=20)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    summary = run(
        seed=args.seed,
        output=args.output,
        entity_config=args.entity_config,
        motor_config=args.motor_config,
        sim_minutes=args.sim_minutes,
        messages_per_hour=args.messages_per_hour,
        stimuli_per_hour=args.stimuli_per_hour,
        snapshot_every=args.snapshot_every,
    )
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
