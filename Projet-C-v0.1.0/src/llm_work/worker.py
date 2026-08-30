from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from codec_protocol import blocking_expression_violations, expression_violations
from codec_protocol.mailbox_auth import read_secret, sign_payload, verify_payload
from codec_protocol.version import PROTOCOL_VERSION

from .config import EngineConfig, SourceConfig
from .ollama import GenerationResult
from .prompts import build_prompt
from .schemas import schema_for, validate_output

UTC = timezone.utc

class PermanentJobError(ValueError):
    """Erreur déterministe qui ne changera pas lors d'un retry identique."""




def iso_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class LanguageClient(Protocol):
    def generate(self, *, task: str, system: str, prompt: str, schema: dict[str, Any]) -> GenerationResult: ...


@dataclass(frozen=True, slots=True)
class ResolvedSource:
    config: SourceConfig
    outgoing: Path
    incoming: Path
    secret_path: Path


class SharedLLMWorker:
    def __init__(self, config: EngineConfig, config_path: Path, client: LanguageClient):
        self.config = config
        self.config_path = config_path
        self.client = client
        self.worker_id = f"worker_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        self.sources = []
        for source in config.sources:
            outgoing = EngineConfig.resolve(config_path, source.outgoing).resolve()
            incoming = EngineConfig.resolve(config_path, source.incoming).resolve()
            self.sources.append(ResolvedSource(source, outgoing, incoming, outgoing.parent / ".codec_secret"))
        self.errors_directory = EngineConfig.resolve(config_path, config.errors_directory).resolve()
        self.dead_letter_directory = self.errors_directory / "dead-letter"
        self.errors_directory.mkdir(parents=True, exist_ok=True)
        self.dead_letter_directory.mkdir(parents=True, exist_ok=True)
        for source in self.sources:
            source.outgoing.mkdir(parents=True, exist_ok=True)
            source.incoming.mkdir(parents=True, exist_ok=True)
        self._failures: dict[str, tuple[int, float]] = {}

    @staticmethod
    def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)

    def _secret(self, source: ResolvedSource) -> bytes:
        if not source.secret_path.exists():
            raise FileNotFoundError(
                f"Secret de mailbox absent pour {source.config.subject_id}: {source.secret_path}. "
                "Démarre/initialise l’entité avant le worker."
            )
        return read_secret(source.secret_path)

    def _validate_request(self, request: Any, path: Path, source: ResolvedSource) -> dict[str, Any]:
        if not isinstance(request, dict):
            raise ValueError("La requête n'est pas un objet JSON.")
        required = {
            "protocol_version", "job_id", "interpreter_id", "subject_id", "task",
            "contract_version", "context", "trigger", "constraints", "causal_seq", "mailbox_proof",
        }
        missing = required - set(request)
        if missing:
            raise ValueError(f"Requête incomplète : {sorted(missing)}")
        if request["job_id"] != path.stem:
            raise ValueError("Le nom du fichier ne correspond pas au job_id.")
        if request["subject_id"] != source.config.subject_id:
            raise ValueError("Le sujet ne correspond pas à cette source.")
        if request["interpreter_id"] != source.config.interpreter_id:
            raise ValueError("L'interpréteur ne correspond pas à cette source.")
        if request["task"] not in {"decode_message", "encode_message"}:
            raise ValueError("Le moteur partagé n'accepte que des tâches de communication.")
        if request["protocol_version"] != PROTOCOL_VERSION:
            raise ValueError("Version du protocole incompatible.")
        if not isinstance(request["causal_seq"], int) or request["causal_seq"] < 1:
            raise ValueError("causal_seq invalide.")
        if not verify_payload(request, self._secret(source)):
            raise PermissionError("Preuve de mailbox de la requête invalide.")
        return request

    def process_file(self, source: ResolvedSource, path: Path) -> dict[str, Any]:
        incoming_path = source.incoming / path.name
        if incoming_path.exists():
            return {"job_id": path.stem, "source": source.config.name, "status": "already_answered"}
        request = self._validate_request(json.loads(path.read_text(encoding="utf-8")), path, source)
        task = str(request["task"])
        semantic_attempts = 0
        correction: list[str] | None = None
        rejected_diagnostics: list[str] = []
        diagnostics: list[str] = []
        expression_fallback = False
        maximum_semantic_attempts = 3 if task == "encode_message" else 1
        generation = None
        prompt = ""
        output: dict[str, Any] = {}
        for semantic_attempts in range(1, maximum_semantic_attempts + 1):
            system, prompt = build_prompt(request, correction)
            if len(prompt) > self.config.max_prompt_characters:
                raise PermanentJobError(
                    f"Prompt trop long après compaction : {len(prompt)} caractères, maximum {self.config.max_prompt_characters}."
                )
            generation = self.client.generate(task=task, system=system, prompt=prompt, schema=schema_for(task))
            output = validate_output(task, generation.output)
            if task != "encode_message":
                break
            try:
                diagnostics = expression_violations(request, output)
            except Exception as diagnostic_error:
                diagnostics = [f"diagnostic interne indisponible: {type(diagnostic_error).__name__}: {diagnostic_error}"]
                break
            blocking = blocking_expression_violations(diagnostics)
            if not blocking:
                break
            rejected_diagnostics.extend(blocking)
            correction = blocking
        else:
            # Le noyau a déjà rédigé un repli minimal à partir des propositions fondées.
            # Il vaut mieux une phrase sobre et exacte qu'une quatrième hallucination.
            intent = (request.get("decision") or {}).get("communicative_intent", {})
            payload = intent.get("communicative_payload", {}) if isinstance(intent, dict) else {}
            fallback_text = str(payload.get("fallback_text", "")).strip() if isinstance(payload, dict) else ""
            if not fallback_text:
                raise PermanentJobError("Le codec a échoué aux contrôles sémantiques et aucun repli fondé n'est disponible.")
            output = validate_output(task, {"text": fallback_text})
            diagnostics = expression_violations(request, output)
            blocking = blocking_expression_violations(diagnostics)
            if blocking:
                raise PermanentJobError("Le repli déterministe viole encore le contrat : " + "; ".join(blocking))
            expression_fallback = True

        assert generation is not None
        reply = {
            "protocol_version": request["protocol_version"],
            "job_id": request["job_id"],
            "interpreter_id": request["interpreter_id"],
            "subject_id": request["subject_id"],
            "task": request["task"],
            "contract_version": request["contract_version"],
            "causal_seq": request["causal_seq"],
            "output": output,
            "engine_metadata": {
                "engine_id": self.config.engine_id, "model": generation.model,
                "completed_at": iso_now(), "total_duration": generation.total_duration,
                "prompt_tokens": generation.prompt_tokens, "output_tokens": generation.output_tokens,
                "format_mode": generation.format_mode, "semantic_attempts": semantic_attempts,
                "expression_fallback": expression_fallback,
            },
        }
        reply["mailbox_proof"] = sign_payload(reply, self._secret(source))
        self._write_atomic(incoming_path, reply)
        result = {
            "job_id": request["job_id"], "source": source.config.name, "task": request["task"],
            "status": "answered", "model": generation.model, "format_mode": generation.format_mode,
            "semantic_attempts": semantic_attempts, "causal_seq": request["causal_seq"],
            "prompt_characters": len(prompt),
            "expression_diagnostics": diagnostics,
            "rejected_expression_diagnostics": rejected_diagnostics,
            "expression_fallback": expression_fallback,
        }
        trigger = request.get("trigger", {}) if isinstance(request.get("trigger"), dict) else {}
        result.update({
            "message_id": trigger.get("source_message_id") or trigger.get("message_id"),
            "trigger_event_id": trigger.get("source_event_id") or trigger.get("event_id"),
            "parent_causal_seq": trigger.get("parent_causal_seq"),
            "perception_role": (request.get("context") or {}).get("perception_role"),
        })
        if task == "encode_message":
            intent = (request.get("decision") or {}).get("communicative_intent", {})
            if isinstance(intent, dict):
                selected = intent.get("selected_intention", {}) if isinstance(intent.get("selected_intention"), dict) else {}
                result["decision_mode"] = str(selected.get("kind", intent.get("decision_origin", "")))
                plan = intent.get("speech_plan", {})
                if isinstance(plan, dict):
                    result["speech_act"] = str(plan.get("act", ""))
                payload = intent.get("communicative_payload", {}) if isinstance(intent.get("communicative_payload"), dict) else {}
                result["communicative_payload"] = {
                    "topic": payload.get("topic"),
                    "relation_to_previous_turn": payload.get("relation_to_previous_turn"),
                    "required_novelty": payload.get("required_novelty"),
                    "proposition_ids": [
                        item.get("id") for item in payload.get("propositions", [])
                        if isinstance(item, dict) and item.get("id")
                    ],
                }
                grounding = intent.get("grounding", {}) if isinstance(intent.get("grounding"), dict) else {}
                basis = grounding.get("answer_basis", {}) if isinstance(grounding.get("answer_basis"), dict) else {}
                result["intent_basis_keys"] = sorted(str(key) for key in basis.keys() if str(key) != "current_stimulus")[:12]
                competition = grounding.get("content_competition", {}) if isinstance(grounding.get("content_competition"), dict) else {}
                if isinstance(competition.get("selected"), dict):
                    result["content_winners"] = [
                        {"content": str(name), "value": round(float(value), 3)}
                        for name, value in sorted(
                            competition["selected"].items(), key=lambda item: float(item[1]), reverse=True
                        )[:4]
                    ]
                vector = intent.get("parametric_intent", {})
                if isinstance(vector, dict):
                    axes = vector.get("axes")
                    values = vector.get("values")
                    if isinstance(axes, list) and isinstance(values, list) and len(axes) == len(values):
                        ranked = sorted(
                            ((str(name), float(value)) for name, value in zip(axes, values) if float(value) >= 0.15),
                            key=lambda item: item[1], reverse=True,
                        )
                        result["intent_top_axes"] = [
                            {"axis": name, "value": round(value, 3)} for name, value in ranked[:6]
                        ]
        return result

    def _request_order(self, source: ResolvedSource, path: Path) -> tuple[int, str]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return (int(raw.get("causal_seq", 10**18)), path.name)
        except Exception:
            return (10**18, path.name)

    def _round_robin_files(self) -> list[tuple[ResolvedSource, Path]]:
        """Une seule tête causale par source.

        Tant que la tête n'a pas été importée/archivée par le runtime de l’entité, aucun job suivant de
        cette instance ne peut être traité. Cela garantit l'ordre causal même si
        plusieurs fichiers sont présents dans l'outbox.
        """
        selected: list[tuple[ResolvedSource, Path]] = []
        for source in self.sources:
            queue = sorted(
                source.outgoing.glob("job_*.json"),
                key=lambda p, src=source: self._request_order(src, p),
            )
            if queue and len(selected) < self.config.max_jobs_per_cycle:
                selected.append((source, queue[0]))
        return selected

    def _claim(self, path: Path) -> Path | None:
        claim = path.with_suffix(path.suffix + ".claim")
        now = time.time()
        if claim.exists():
            try:
                age = now - claim.stat().st_mtime
                if age > self.config.claim_stale_seconds:
                    claim.unlink(missing_ok=True)
                else:
                    return None
            except FileNotFoundError:
                pass
        try:
            fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return None
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"worker_id": self.worker_id, "claimed_at": iso_now()}))
        return claim

    def _record_error(self, job_id: str, source: str, error: Exception, attempt: int) -> None:
        self._write_atomic(self.errors_directory / f"{job_id}.json", {
            "job_id": job_id, "source": source, "error_type": type(error).__name__,
            "error": str(error)[:2000], "attempt": attempt, "occurred_at": iso_now(),
        })

    def _dead_letter(self, source: ResolvedSource, path: Path, error: Exception, attempts: int) -> dict[str, Any]:
        try:
            request = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            request = {"job_id": path.stem, "subject_id": source.config.subject_id, "interpreter_id": source.config.interpreter_id,
                       "task": "unknown", "contract_version": "unknown", "protocol_version": PROTOCOL_VERSION,
                       "causal_seq": 0}
        failure = {
            "protocol_version": request.get("protocol_version", PROTOCOL_VERSION),
            "job_id": request.get("job_id", path.stem),
            "interpreter_id": request.get("interpreter_id", source.config.interpreter_id),
            "subject_id": request.get("subject_id", source.config.subject_id),
            "task": request.get("task", "unknown"),
            "contract_version": request.get("contract_version", "unknown"),
            "causal_seq": request.get("causal_seq", 0),
            "worker_error": {"type": type(error).__name__, "message": str(error)[:2000], "attempts": attempts, "dead_lettered_at": iso_now()},
        }
        failure["mailbox_proof"] = sign_payload(failure, self._secret(source))
        self._write_atomic(source.incoming / f"{path.stem}.json", failure)
        destination = self.dead_letter_directory / source.config.subject_id / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.replace(destination)
        self._failures.pop(path.stem, None)
        return {"job_id": path.stem, "source": source.config.name, "status": "dead_letter", "attempt": attempts, "error": str(error)}

    def process_cycle(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        now = time.monotonic()
        # Pour chaque source, si la tête causale est en backoff/claimée, on n'exécute pas les suivantes.
        blocked_sources: set[str] = set()
        for source, path in self._round_robin_files():
            sid = source.config.subject_id
            if sid in blocked_sources:
                continue
            attempts, retry_at = self._failures.get(path.stem, (0, 0.0))
            if retry_at > now:
                blocked_sources.add(sid)
                continue
            claim = self._claim(path)
            if claim is None:
                blocked_sources.add(sid)
                continue
            try:
                result = self.process_file(source, path)
                self._failures.pop(path.stem, None)
                results.append(result)
            except Exception as error:
                attempts += 1
                self._record_error(path.stem, source.config.name, error, attempts)
                if isinstance(error, PermanentJobError):
                    try:
                        results.append(self._dead_letter(source, path, error, attempts))
                    except Exception as dead_error:
                        results.append({"job_id": path.stem, "source": source.config.name, "status": "error", "attempt": attempts,
                                        "retry_in_seconds": 30.0, "error": f"dead-letter failed: {dead_error}; original: {error}"})
                        self._failures[path.stem] = (attempts, now + 30.0)
                elif attempts >= self.config.max_attempts_per_job:
                    try:
                        results.append(self._dead_letter(source, path, error, attempts))
                    except Exception as dead_error:
                        results.append({"job_id": path.stem, "source": source.config.name, "status": "error", "attempt": attempts,
                                        "retry_in_seconds": 30.0, "error": f"dead-letter failed: {dead_error}; original: {error}"})
                        self._failures[path.stem] = (attempts, now + 30.0)
                else:
                    delay = min(30.0, 2.0 ** min(attempts - 1, 5))
                    self._failures[path.stem] = (attempts, now + delay)
                    results.append({"job_id": path.stem, "source": source.config.name, "status": "error",
                                    "attempt": attempts, "retry_in_seconds": delay, "error": str(error)})
                blocked_sources.add(sid)
            finally:
                claim.unlink(missing_ok=True)
        return results
