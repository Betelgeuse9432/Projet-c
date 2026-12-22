from __future__ import annotations

import argparse
import hashlib
import itertools
import math
import json
import re
import sqlite3
import subprocess
import tempfile
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from chat_ui.gateway import ChatGateway
from la_poste import EventMessageRouter, PosteEventBroker, PosteEventPublisher, PosteEventSubscription
from llm_work.config import EngineConfig
from llm_work.ollama import GenerationResult
from llm_work.poste_processor import PosteCodecProcessor
from llm_work.service import EventDrivenLLMService
from project_runtime import build_runtime
from project_runtime.entity_service import EntityHost

UTC = timezone.utc
_SAFE_ID = re.compile(r"[^a-zA-Z0-9_.-]+")


class SystemExperimentError(RuntimeError):
    pass


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise SystemExperimentError(f"{path} doit contenir un objet JSON")
    return value


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _safe_id(value: str) -> str:
    value = _SAFE_ID.sub("-", value.strip()).strip("-.")
    if not value:
        raise SystemExperimentError("experiment_id vide")
    return value[:96]


def _set_dotted(payload: dict[str, Any], path: str, value: Any) -> None:
    parts = [part for part in path.split(".") if part]
    if not parts:
        raise SystemExperimentError("chemin de paramètre vide")
    cursor = payload
    for part in parts[:-1]:
        child = cursor.get(part)
        if not isinstance(child, dict):
            raise SystemExperimentError(f"chemin invalide: {path}")
        cursor = child
    if parts[-1] not in cursor:
        raise SystemExperimentError(f"paramètre inconnu: {path}")
    cursor[parts[-1]] = value


def expand_parameter_matrix(matrix: dict[str, list[Any]]) -> list[dict[str, Any]]:
    if not matrix:
        return [{}]
    keys = sorted(matrix)
    axes: list[list[Any]] = []
    for key in keys:
        values = matrix[key]
        if not isinstance(values, list) or not values:
            raise SystemExperimentError(f"axe {key!r} vide ou invalide")
        axes.append(values)
    return [dict(zip(keys, values)) for values in itertools.product(*axes)]


@dataclass(frozen=True)
class Protocol:
    source_path: Path
    experiment_id: str
    project_root: Path
    template_entity_id: str
    repetitions: int
    matrix: dict[str, list[Any]]
    messages: tuple[str, ...]
    checks: tuple[dict[str, Any], ...]
    timeout_seconds: float
    max_runs: int
    artifacts_root: Path

    @classmethod
    def load(cls, path: str | Path) -> "Protocol":
        source = Path(path).expanduser().resolve()
        raw = _read_json(source)
        project_raw = Path(str(raw.get("project_root", ".."))).expanduser()
        project_root = project_raw.resolve() if project_raw.is_absolute() else (source.parent / project_raw).resolve()
        artifacts_raw = Path(str(raw.get("artifacts_root", "../experiments/artifacts"))).expanduser()
        artifacts_root = artifacts_raw.resolve() if artifacts_raw.is_absolute() else (source.parent / artifacts_raw).resolve()
        matrix = raw.get("matrix") or {}
        messages = raw.get("messages") or ["Bonjour."]
        checks = raw.get("checks") or []
        if not isinstance(matrix, dict):
            raise SystemExperimentError("matrix doit être un objet")
        if not isinstance(messages, list) or not messages or not all(isinstance(x, str) and x.strip() for x in messages):
            raise SystemExperimentError("messages doit être une liste de chaînes non vides")
        if not checks or not isinstance(checks, list) or not all(isinstance(x, dict) for x in checks):
            raise SystemExperimentError("checks doit être une liste d'objets")
        if not isinstance(raw.get("template_entity_id"), str) or not raw["template_entity_id"].strip():
            raise SystemExperimentError("template_entity_id requis")
        for key, values in matrix.items():
            if not key.startswith(("genesis.initial_values.", "entity.causal_timing.")) or not isinstance(values, list) or not values or any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
                raise SystemExperimentError(f"axe invalide: {key}")
        protocol = cls(
            source_path=source,
            experiment_id=_safe_id(str(raw.get("experiment_id", ""))),
            project_root=project_root,
            template_entity_id=str(raw.get("template_entity_id", "")),
            repetitions=int(raw.get("repetitions", 1)),
            matrix={str(k): v for k, v in matrix.items()},
            messages=tuple(x.strip() for x in messages),
            checks=tuple(deepcopy(checks)),
            timeout_seconds=float(raw.get("timeout_seconds", 8.0)),
            max_runs=int(raw.get("max_runs", 256)),
            artifacts_root=artifacts_root,
        )
        if protocol.repetitions < 1 or protocol.timeout_seconds <= 0 or protocol.max_runs < 1:
            raise SystemExperimentError("repetitions/max_runs doivent être >=1 et timeout_seconds >0")
        if protocol.run_count > protocol.max_runs:
            raise SystemExperimentError(f"matrice trop grande: {protocol.run_count} > max_runs={protocol.max_runs}")
        return protocol

    @property
    def combinations(self) -> list[dict[str, Any]]:
        return expand_parameter_matrix(self.matrix)

    @property
    def run_count(self) -> int:
        return math.prod(map(len, self.matrix.values())) * self.repetitions

    def run_specs(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        index = 0
        for params in self.combinations:
            for repetition in range(1, self.repetitions + 1):
                index += 1
                result.append({"run_id": f"run-{index:05d}", "repetition": repetition, "parameters": deepcopy(params)})
        return result


class DeterministicLanguageClient:
    """Backend de codec déterministe afin que le LLM ne soit pas une variable cachée."""

    def __init__(self) -> None:
        self.tasks: list[dict[str, str]] = []

    @staticmethod
    def _payload(prompt: str) -> dict[str, Any]:
        value = json.loads(prompt.rsplit("\n", 1)[-1])
        if not isinstance(value, dict):
            raise SystemExperimentError("payload codec invalide")
        return value

    def generate(self, *, task, system, prompt, schema, temperature):
        payload = self._payload(prompt)
        if task == "decode_message":
            entity_id = str(payload["recipient_id"])
            text = str(payload["utterance"])
            output = {
                "primary_act": 0,
                "speech_acts": [{"type": "greeting", "subtype": "", "target": entity_id}],
                "topics": ["experiment"], "literal_summary": text, "questions": [], "requests": [],
                "propositions": [], "entities": [], "references": [],
                "dialogue_relation": {"type": "continuation", "target_turn": "unspecified"},
                "temporal_references": [],
                "pragmatics": {"expressed_valence": 0.0, "intensity": 0.25, "warmth": 0.55,
                    "hostility": 0.0, "uncertainty": 0.2, "humor": 0.0, "sarcasm": 0.0,
                    "teasing": 0.0, "provocation": 0.0, "politeness": 0.5, "urgency": 0.0,
                    "absurdity": 0.0},
                "expressed_states": [], "ambiguities": [], "decoder_confidence": 0.9,
            }
        elif task == "encode_message":
            entity_id = str(payload["entity_id"])
            output = {"text": f"Réponse expérimentale déterministe de {entity_id}."}
        else:
            raise SystemExperimentError(f"tâche codec non supportée: {task}")
        self.tasks.append({"task": task, "entity_id": entity_id})
        return GenerationResult(output, "fake:system-experiment", 1, 1, 1)


def _source_entity_paths(root: Path, entity_id: str) -> tuple[Path, Path]:
    project = _read_json(root / "project.json")
    for entry in project.get("entities", []):
        if isinstance(entry, dict) and entry.get("entity_id") == entity_id:
            config_path = (root / str(entry["config"])).resolve()
            entity = _read_json(config_path)
            return config_path, (config_path.parent / str(entity["genesis"])).resolve()
    raise SystemExperimentError(f"entité modèle absente: {entity_id}")


def build_sandbox(protocol: Protocol, parameters: dict[str, Any], sandbox: Path) -> tuple[Path, str]:
    entity_path, genesis_path = _source_entity_paths(protocol.project_root, protocol.template_entity_id)
    entity, genesis = deepcopy(_read_json(entity_path)), deepcopy(_read_json(genesis_path))
    for key, value in parameters.items():
        if key.startswith("genesis."):
            _set_dotted(genesis, key[8:], value)
        elif key.startswith("entity."):
            _set_dotted(entity, key[7:], value)
        else:
            raise SystemExperimentError(f"axe {key!r}: préfixe genesis. ou entity. requis")
    subject = "experiment_subject"
    entity.update({"entity_id": subject, "display_name": "Experiment Subject", "primary_contact_id": "experimenter",
                   "interpreter_id": f"project-c.{subject}.interpreter", "genesis": "genesis.json", "database": "data/entity.db"})
    genesis.update({"subject_id": subject, "display_name": "Experiment Subject", "relationships": []})
    genesis["goals"] = [g for g in genesis["goals"] if g["goal_id"] != "relationship_horizon"]
    _write_json(sandbox / "entities/subject/entity.json", entity)
    _write_json(sandbox / "entities/subject/genesis.json", genesis)
    shared = protocol.project_root / "shared"
    _write_json(sandbox / "config/causal_motor.json", {
        "model_definition": str((shared / "causal_model/model.json").resolve()),
        "model_history_directory": str((shared / "causal_model/history").resolve()),
        "capabilities_definition": str((shared / "capabilities/capabilities.json").resolve()),
        "llm_contracts": str((shared / "contracts/llm_tasks.json").resolve()),
    })
    _write_json(sandbox / "config/la_poste.json", {"router_database": "../runtime/la_poste/router.db",
        "community_channel_id": "community:main", "event_host": "127.0.0.1", "event_port": 8770, "content_processors": {}})
    _write_json(sandbox / "config/llm_work.json", {"engine_id": "project-c.system-experiment-llm",
        "ollama_url": "http://127.0.0.1:11434", "model": "deterministic:experiment", "poll_seconds": 0.05,
        "request_timeout_seconds": protocol.timeout_seconds, "keep_alive": "0m", "context_tokens": 4096,
        "max_prompt_characters": 80000, "errors_directory": "../runtime/llm_work/errors",
        "project_registry": "../project.json", "max_jobs_per_cycle": 32, "max_attempts_per_job": 2,
        "claim_stale_seconds": 30})
    _write_json(sandbox / "config/chat_cli.json", {"principal_id": "experimenter", "default_entity_id": subject,
        "default_mode": "private", "timeout_seconds": protocol.timeout_seconds, "poll_seconds": 0.02})
    project_path = sandbox / "project.json"
    _write_json(project_path, {"schema_version": "1.0", "project_id": f"experiment-{protocol.experiment_id}",
        "version": "0.2.0", "legacy_source_version": "system-experiment",
        "principals": [{"id": "experimenter", "display_name": "Experimenter", "kind": "human"}],
        "entities": [{"entity_id": subject, "config": "entities/subject/entity.json", "active": True}],
        "services": {"causal_motor": "config/causal_motor.json", "la_poste": "config/la_poste.json", "llm_work": "config/llm_work.json"},
        "interfaces": {"chat_cli": "config/chat_cli.json"}})
    return project_path, subject


def _snapshot(path: Path) -> dict[str, Any]:
    con = sqlite3.connect(path); con.row_factory = sqlite3.Row
    try:
        variables = {r["variable_id"]: {"latent_value": float(r["latent_value"]), "confidence": float(r["confidence"]),
            "version": int(r["version"])} for r in con.execute("SELECT variable_id,latent_value,confidence,version FROM variable_state ORDER BY variable_id")}
        counts = {"events": con.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "memories": con.execute("SELECT COUNT(*) FROM memories").fetchone()[0],
            "expectations": con.execute("SELECT COUNT(*) FROM expectations").fetchone()[0],
            "outbound_messages": con.execute("SELECT COUNT(*) FROM outbound_messages").fetchone()[0],
            "open_jobs": con.execute("SELECT COUNT(*) FROM llm_jobs WHERE completed_at IS NULL").fetchone()[0]}
        event_kinds = {r["kind"]: int(r["n"]) for r in con.execute("SELECT kind,COUNT(*) AS n FROM events GROUP BY kind ORDER BY kind")}
        return {"variables": variables, "counts": {k: int(v) for k, v in counts.items()}, "event_kinds": event_kinds}
    finally:
        con.close()


def _delta(initial: dict[str, Any], final: dict[str, Any]) -> dict[str, Any]:
    variables = {key: final["variables"][key]["latent_value"] - initial["variables"][key]["latent_value"]
                 for key in sorted(set(initial["variables"]) & set(final["variables"]))}
    counts = {key: final["counts"].get(key, 0) - initial["counts"].get(key, 0)
              for key in sorted(set(initial["counts"]) | set(final["counts"]))}
    return {"variables": variables, "counts": counts}


def _lookup(payload: Any, path: str) -> Any:
    cursor = payload
    for part in path.split("."):
        if not isinstance(cursor, dict) or part not in cursor:
            raise SystemExperimentError(f"check: chemin absent {path!r}")
        cursor = cursor[part]
    return cursor


def evaluate_checks(result: dict[str, Any], checks: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    evaluated = []
    for raw in checks:
        name, path, op, expected = str(raw.get("name") or raw.get("path") or "check"), str(raw.get("path", "")), str(raw.get("op", "eq")), raw.get("value")
        actual = _lookup(result, path)
        if op == "eq": passed = actual == expected
        elif op == "ne": passed = actual != expected
        elif op == "lt": passed = actual < expected
        elif op == "le": passed = actual <= expected
        elif op == "gt": passed = actual > expected
        elif op == "ge": passed = actual >= expected
        elif op == "between" and isinstance(expected, list) and len(expected) == 2: passed = expected[0] <= actual <= expected[1]
        else: raise SystemExperimentError(f"opérateur de check invalide: {op}")
        evaluated.append({"name": name, "path": path, "op": op, "expected": expected, "actual": actual, "passed": bool(passed)})
    return evaluated


def _wait_message(gateway: ChatGateway, subscriber: Any, sender: str, channel: str, timeout: float) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        event = gateway.wait_event(subscriber, timeout=min(0.25, max(0.01, deadline - time.monotonic())))
        if event is None: continue
        if event.get("type") == "error": raise SystemExperimentError(str(event.get("payload")))
        if event.get("type") == "message" and event["payload"].get("sender_id") == sender and event["payload"].get("channel_id") == channel:
            return event["payload"]
    return None


def _wait_quiet(engine: Any, timeout: float, stable_seconds: float = 0.12) -> bool:
    deadline, quiet_since = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        if engine.storage.has_open_llm_jobs(): quiet_since = None
        elif quiet_since is None: quiet_since = time.monotonic()
        elif time.monotonic() - quiet_since >= stable_seconds: return True
        time.sleep(0.01)
    return False


def _set_endpoint(root: Path, host: str, port: int) -> None:
    path = root / "config/la_poste.json"; raw = _read_json(path); raw.update({"event_host": host, "event_port": port}); _write_json(path, raw)


def run_case(protocol: Protocol, spec: dict[str, Any], artifact_dir: Path) -> dict[str, Any]:
    artifact_dir.mkdir(parents=True, exist_ok=False)
    started = datetime.now(UTC)
    with tempfile.TemporaryDirectory(prefix=f"project-c-{protocol.experiment_id}-") as td:
        sandbox = Path(td); project, subject = build_sandbox(protocol, spec["parameters"], sandbox)
        initialized = build_runtime(project, initialize=True, now=started)
        initial = _snapshot(initialized.entities[subject].engine.storage.path)
        broker = PosteEventBroker("127.0.0.1", 0); broker.start(); host, port = broker.address; _set_endpoint(sandbox, host, port)
        publisher = PosteEventPublisher(host, port); entity_host = EntityHost(project)
        llm_config = EngineConfig.load(sandbox / "config/llm_work.json"); client = DeterministicLanguageClient(); processor = PosteCodecProcessor(llm_config, client)
        llm_results: list[dict[str, Any]] = []
        llm_service = EventDrivenLLMService(None, publisher, PosteEventSubscription(host, port, "llm_work"),
            router=EventMessageRouter(initialized.router.path, publisher), processor=processor, result_handler=llm_results.append)
        gateway = ChatGateway(EventMessageRouter(initialized.router.path, publisher), principal_id="experimenter",
            event_subscription=PosteEventSubscription(host, port, "experimenter")); subscriber = gateway.subscribe(); responses = []
        entity_host.start(); llm_service.start(); gateway.start()
        try:
            channel = f"private:experimenter:{subject}"
            for index, text in enumerate(protocol.messages, 1):
                gateway.send_message(channel, text); response = _wait_message(gateway, subscriber, subject, channel, protocol.timeout_seconds)
                if response is None: raise SystemExperimentError(f"timeout au message {index}")
                responses.append(response); engine = entity_host.runtime.entities[subject].engine
                if not _wait_quiet(engine, protocol.timeout_seconds): raise SystemExperimentError(f"système non quiescent après message {index}")
            final = _snapshot(entity_host.runtime.entities[subject].engine.storage.path)
        finally:
            gateway.unsubscribe(subscriber); gateway.stop(); llm_service.stop(); entity_host.stop(); broker.shutdown()
    result = {"schema_version": "1.0", "run_id": spec["run_id"], "repetition": spec["repetition"], "parameters": spec["parameters"],
        "started_at_utc": started.isoformat(), "finished_at_utc": datetime.now(UTC).isoformat(), "initial": initial, "final": final,
        "delta": _delta(initial, final), "responses": {"count": len(responses), "items": responses},
        "llm": {"backend": "deterministic", "tasks": client.tasks, "results": llm_results}}
    result["checks"] = evaluate_checks(result, protocol.checks); result["status"] = "PASS" if all(x["passed"] for x in result["checks"]) else "FAIL"
    _write_json(artifact_dir / "result.json", result); _write_json(artifact_dir / "resolved_case.json", {"parameters": spec["parameters"], "messages": list(protocol.messages), "checks": list(protocol.checks)})
    return result


def _git_revision(root: Path) -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def run_protocol(protocol: Protocol) -> dict[str, Any]:
    campaign_id = f"{protocol.experiment_id}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"; campaign = protocol.artifacts_root / protocol.experiment_id / campaign_id
    campaign.mkdir(parents=True, exist_ok=False); source_commit = _git_revision(protocol.project_root)
    manifest = {"schema_version": "1.0", "experiment_id": protocol.experiment_id, "campaign_id": campaign_id, "source_commit": source_commit,
        "protocol_sha256": hashlib.sha256(protocol.source_path.read_bytes()).hexdigest(), "run_count": protocol.run_count,
        "backend": "deterministic", "sandboxed": True, "live_entity_state_mutated": False}
    _write_json(campaign / "manifest.json", manifest); results, errors = [], []
    for spec in protocol.run_specs():
        try: results.append(run_case(protocol, spec, campaign / "runs" / spec["run_id"]))
        except Exception as exc:
            error = {"run_id": spec["run_id"], "parameters": spec["parameters"], "error": f"{type(exc).__name__}: {exc}"}; errors.append(error)
            _write_json(campaign / "runs" / spec["run_id"] / "error.json", error)
    failed = [{"run_id": r["run_id"], "parameters": r["parameters"], "failed_checks": [c for c in r["checks"] if not c["passed"]]} for r in results if r["status"] != "PASS"]
    aggregate = {"schema_version": "1.0", "experiment_id": protocol.experiment_id, "campaign_id": campaign_id, "source_commit": source_commit,
        "planned_runs": protocol.run_count, "completed_runs": len(results), "error_runs": len(errors),
        "passed_runs": sum(r["status"] == "PASS" for r in results), "failed_runs": sum(r["status"] == "FAIL" for r in results)}
    aggregate["status"] = "PASS" if len(results) == protocol.run_count and not errors and not failed else "FAIL"
    _write_json(campaign / "aggregate.json", aggregate); _write_json(campaign / "anomalies.json", {"errors": errors, "failed_checks": failed})
    return {"campaign_dir": str(campaign), **aggregate}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m campaign_controller.system_experiment")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run"): p = sub.add_parser(name); p.add_argument("--protocol", required=True)
    args = parser.parse_args(argv)
    try:
        protocol = Protocol.load(args.protocol)
        payload = ({"experiment_id": protocol.experiment_id, "run_count": protocol.run_count, "combinations": protocol.combinations,
            "repetitions": protocol.repetitions, "messages": list(protocol.messages), "checks": list(protocol.checks)}
            if args.command == "plan" else run_protocol(protocol))
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)); return 0 if payload.get("status", "PASS") == "PASS" else 1
    except (OSError, ValueError, json.JSONDecodeError, SystemExperimentError) as exc:
        print(f"Erreur expérience système: {exc}"); return 2


if __name__ == "__main__":
    raise SystemExit(main())
