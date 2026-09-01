from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from codec_protocol.mailbox_auth import read_secret, sign_payload, verify_payload
from codec_protocol.poste import request_from_job
from codec_protocol.version import PROTOCOL_VERSION

from .config import EngineConfig, SourceConfig
from .ollama import GenerationResult

UTC = timezone.utc


class PermanentJobError(ValueError):
    """Erreur déterministe qui ne changera pas lors d'un retry identique."""


def iso_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class LanguageClient(Protocol):
    def generate(
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        temperature: float,
    ) -> GenerationResult: ...


@dataclass(frozen=True, slots=True)
class ResolvedSource:
    config: SourceConfig
    outgoing: Path
    incoming: Path
    secret_path: Path


class SharedLLMWorker:
    """Compatibilité mailbox historique, sans logique linguistique.

    Ce chemin n'est plus exposé par le lanceur normal. S'il est utilisé par des migrations/tests,
    il vérifie la preuve de mailbox, applique la même frontière de transport que La Poste puis
    exécute uniquement ``llm_instruction``. Il ne construit aucun prompt, aucun fallback et aucun
    diagnostic comportemental.
    """

    def __init__(self, config: EngineConfig, config_path: Path, client: LanguageClient):
        self.config = config
        self.config_path = config_path
        self.client = client
        self.worker_id = f"worker_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        self.sources: list[ResolvedSource] = []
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
            "contract_version", "causal_seq", "mailbox_proof", "llm_instruction",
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
        transport = request_from_job(request, causal_seq=int(request["causal_seq"]))
        instruction = transport["llm_instruction"]
        prompt = str(instruction["prompt"])
        if len(prompt) > self.config.max_prompt_characters:
            raise PermanentJobError(
                f"Prompt trop long : {len(prompt)} caractères, maximum {self.config.max_prompt_characters}."
            )

        generation = self.client.generate(
            task=str(transport["task"]),
            system=str(instruction["system"]),
            prompt=prompt,
            schema=dict(instruction["schema"]),
            temperature=float(instruction["temperature"]),
        )
        if not isinstance(generation.output, dict):
            raise PermanentJobError("Le backend LLM n'a pas renvoyé un objet JSON.")

        reply = {
            "protocol_version": request["protocol_version"],
            "job_id": request["job_id"],
            "interpreter_id": request["interpreter_id"],
            "subject_id": request["subject_id"],
            "task": request["task"],
            "contract_version": request["contract_version"],
            "causal_seq": request["causal_seq"],
            "output": generation.output,
            "engine_metadata": {
                "engine_id": self.config.engine_id,
                "model": generation.model,
                "completed_at": iso_now(),
                "total_duration": generation.total_duration,
                "prompt_tokens": generation.prompt_tokens,
                "output_tokens": generation.output_tokens,
                "format_mode": generation.format_mode,
                "transport": "legacy_mailbox_execution_only",
            },
        }
        reply["mailbox_proof"] = sign_payload(reply, self._secret(source))
        self._write_atomic(incoming_path, reply)
        return {
            "job_id": request["job_id"],
            "source": source.config.name,
            "task": request["task"],
            "status": "answered",
            "model": generation.model,
            "format_mode": generation.format_mode,
            "causal_seq": request["causal_seq"],
            "prompt_characters": len(prompt),
            "instruction_owner": "causal_motor",
        }

    def _request_order(self, source: ResolvedSource, path: Path) -> tuple[int, str]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return (int(raw.get("causal_seq", 10**18)), path.name)
        except Exception:
            return (10**18, path.name)

    def _round_robin_files(self) -> list[tuple[ResolvedSource, Path]]:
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
            "job_id": job_id,
            "source": source,
            "error_type": type(error).__name__,
            "error": str(error)[:2000],
            "attempt": attempt,
            "occurred_at": iso_now(),
        })

    def _dead_letter(self, source: ResolvedSource, path: Path, error: Exception, attempts: int) -> dict[str, Any]:
        try:
            request = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            request = {
                "job_id": path.stem,
                "subject_id": source.config.subject_id,
                "interpreter_id": source.config.interpreter_id,
                "task": "unknown",
                "contract_version": "unknown",
                "protocol_version": PROTOCOL_VERSION,
                "causal_seq": 0,
            }
        failure = {
            "protocol_version": request.get("protocol_version", PROTOCOL_VERSION),
            "job_id": request.get("job_id", path.stem),
            "interpreter_id": request.get("interpreter_id", source.config.interpreter_id),
            "subject_id": request.get("subject_id", source.config.subject_id),
            "task": request.get("task", "unknown"),
            "contract_version": request.get("contract_version", "unknown"),
            "causal_seq": request.get("causal_seq", 0),
            "worker_error": {
                "type": type(error).__name__,
                "message": str(error)[:2000],
                "attempts": attempts,
                "dead_lettered_at": iso_now(),
            },
        }
        failure["mailbox_proof"] = sign_payload(failure, self._secret(source))
        self._write_atomic(source.incoming / f"{path.stem}.json", failure)
        destination = self.dead_letter_directory / source.config.subject_id / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.replace(destination)
        self._failures.pop(path.stem, None)
        return {
            "job_id": path.stem,
            "source": source.config.name,
            "status": "dead_letter",
            "attempt": attempts,
            "error": str(error),
        }

    def process_cycle(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        now = time.monotonic()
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
                if isinstance(error, PermanentJobError) or attempts >= self.config.max_attempts_per_job:
                    try:
                        results.append(self._dead_letter(source, path, error, attempts))
                    except Exception as dead_error:
                        results.append({
                            "job_id": path.stem,
                            "source": source.config.name,
                            "status": "error",
                            "attempt": attempts,
                            "retry_in_seconds": 30.0,
                            "error": f"dead-letter failed: {dead_error}; original: {error}",
                        })
                        self._failures[path.stem] = (attempts, now + 30.0)
                else:
                    delay = min(30.0, 2.0 ** min(attempts - 1, 5))
                    self._failures[path.stem] = (attempts, now + delay)
                    results.append({
                        "job_id": path.stem,
                        "source": source.config.name,
                        "status": "error",
                        "attempt": attempts,
                        "retry_in_seconds": delay,
                        "error": str(error),
                    })
                blocked_sources.add(sid)
            finally:
                claim.unlink(missing_ok=True)
        return results
