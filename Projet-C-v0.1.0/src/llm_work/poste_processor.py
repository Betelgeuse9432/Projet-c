from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from codec_protocol import blocking_expression_violations, expression_violations
from codec_protocol.version import PROTOCOL_VERSION

from .config import EngineConfig
from .language_bridge import language_brief_from_causal_frame
from .ollama import GenerationResult
from .prompts import build_prompt
from .schemas import schema_for, validate_output
from .worker import LanguageClient, iso_now


@dataclass(frozen=True, slots=True)
class ProcessedCodecMessage:
    reply: dict[str, Any]
    log: dict[str, Any]


class PosteCodecProcessor:
    """Cœur linguistique de llm_work pour les messages transportés par La Poste.

    Il ne possède aucune mailbox et ne décide aucun comportement. Le moteur causal fournit une
    représentation causale ; ce processeur la transforme en prompt adapté au LLM et retourne une
    représentation décodée ou une phrase. L'autorité transport est celle de La Poste.
    """

    def __init__(self, config: EngineConfig, client: LanguageClient) -> None:
        self.config = config
        self.client = client
        self._sources = {str(source.subject_id): source for source in config.sources}
        if len(self._sources) != len(config.sources):
            raise ValueError("Deux sources llm_work partagent le même subject_id.")

    @property
    def subject_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._sources))

    def source(self, subject_id: str):
        try:
            return self._sources[str(subject_id)]
        except KeyError as error:
            raise ValueError(f"Sujet inconnu de llm_work : {subject_id!r}") from error

    def _validate_request(self, request: Any) -> dict[str, Any]:
        if not isinstance(request, dict):
            raise ValueError("La requête codec transportée doit être un objet JSON.")
        required = {
            "protocol_version",
            "job_id",
            "interpreter_id",
            "subject_id",
            "task",
            "context",
            "trigger",
            "constraints",
            "causal_seq",
        }
        missing = required - set(request)
        if missing:
            raise ValueError(f"Requête codec incomplète : {sorted(missing)}")
        if request["protocol_version"] != PROTOCOL_VERSION:
            raise ValueError("Version du protocole codec incompatible.")
        task = str(request["task"])
        if task not in {"decode_message", "encode_message"}:
            raise ValueError(f"Tâche linguistique inconnue : {task!r}")
        source = self.source(str(request["subject_id"]))
        if str(request["interpreter_id"]) != str(source.interpreter_id):
            raise ValueError("L'interpréteur demandé ne correspond pas au sujet.")
        causal_seq = request["causal_seq"]
        if not isinstance(causal_seq, int) or causal_seq < 0:
            raise ValueError("causal_seq invalide.")
        if task == "encode_message":
            frame = request.get("causal_frame")
            if not isinstance(frame, dict) or frame.get("kind") != "communicative_intent":
                raise ValueError("Une requête d'encodage doit transporter un causal_frame communicatif.")
        return request

    @staticmethod
    def _guard_request(request: dict[str, Any]) -> dict[str, Any]:
        """Construit le garde sémantique depuis les contraintes causales, pas depuis du français."""
        frame = request.get("causal_frame", {}) if isinstance(request.get("causal_frame"), dict) else {}
        validation = frame.get("validation", {}) if isinstance(frame.get("validation"), dict) else {}
        return {
            "decision": {
                "communicative_intent": {
                    "validation": validation,
                    "communicative_payload": {},
                }
            }
        }

    @staticmethod
    def _surface_key(value: Any) -> str:
        return " ".join(str(value or "").casefold().split()).strip(" .!?;,:\"'«»")

    @classmethod
    def _bridge_blocking_violations(
        cls,
        brief: dict[str, Any] | None,
        output: dict[str, Any],
    ) -> list[str]:
        if not isinstance(brief, dict):
            return []
        content = brief.get("content", {}) if isinstance(brief.get("content"), dict) else {}
        if content.get("meaning") != "self_correction":
            return []
        if not content.get("must_change_surface_if_previous_was_misaligned"):
            return []
        previous = cls._surface_key(content.get("previous_spoken_text"))
        current = cls._surface_key(output.get("text"))
        if previous and current == previous:
            return [
                "self_correction_unchanged_surface: la correction répète exactement la formulation jugée inadéquate"
            ]
        return []

    def process(self, raw_request: dict[str, Any]) -> ProcessedCodecMessage:
        request = self._validate_request(raw_request)
        task = str(request["task"])
        causal_frame = request.get("causal_frame", {}) if isinstance(request.get("causal_frame"), dict) else {}
        language_brief = (
            language_brief_from_causal_frame(causal_frame)
            if task == "encode_message"
            else None
        )
        maximum_attempts = 3 if task == "encode_message" else 1
        correction: list[str] | None = None
        rejected: list[str] = []
        diagnostics: list[str] = []
        generation: GenerationResult | None = None
        output: dict[str, Any] = {}
        prompt = ""

        for attempt in range(1, maximum_attempts + 1):
            system, prompt = build_prompt(request, correction)
            if len(prompt) > self.config.max_prompt_characters:
                raise ValueError(
                    f"Prompt trop long après compaction : {len(prompt)} caractères, "
                    f"maximum {self.config.max_prompt_characters}."
                )
            generation = self.client.generate(
                task=task,
                system=system,
                prompt=prompt,
                schema=schema_for(task),
            )
            output = validate_output(task, generation.output)
            if task != "encode_message":
                diagnostics = []
                break

            diagnostics = expression_violations(self._guard_request(request), output)
            blocking = list(blocking_expression_violations(diagnostics))
            bridge_blocking = self._bridge_blocking_violations(language_brief, output)
            diagnostics.extend(bridge_blocking)
            blocking.extend(bridge_blocking)
            if not blocking:
                break
            rejected.extend(blocking)
            correction = blocking
        else:
            raise ValueError(
                "Le codec n'a pas produit une formulation compatible avec les contraintes causales : "
                + "; ".join(rejected[-4:])
            )

        assert generation is not None
        reply = {
            "protocol_version": request["protocol_version"],
            "job_id": request["job_id"],
            "interpreter_id": request["interpreter_id"],
            "subject_id": request["subject_id"],
            "task": task,
            "contract_version": str(request.get("contract_version", "transport-v1")),
            "causal_seq": int(request["causal_seq"]),
            "output": output,
            "engine_metadata": {
                "engine_id": self.config.engine_id,
                "model": generation.model,
                "completed_at": iso_now(),
                "total_duration": generation.total_duration,
                "prompt_tokens": generation.prompt_tokens,
                "output_tokens": generation.output_tokens,
                "format_mode": generation.format_mode,
                "semantic_attempts": attempt,
                "transport": "la_poste",
            },
        }
        trigger = request.get("trigger", {}) if isinstance(request.get("trigger"), dict) else {}
        content = language_brief.get("content", {}) if isinstance(language_brief, dict) and isinstance(language_brief.get("content"), dict) else {}
        result = {
            "job_id": request["job_id"],
            "source": str(self.source(str(request["subject_id"])).name),
            "task": task,
            "status": "answered",
            "model": generation.model,
            "format_mode": generation.format_mode,
            "semantic_attempts": attempt,
            "causal_seq": int(request["causal_seq"]),
            "prompt_characters": len(prompt),
            "expression_diagnostics": diagnostics,
            "rejected_expression_diagnostics": rejected,
            "transport": "la_poste",
        }
        if task == "encode_message":
            result.update({
                "decision_origin": str(causal_frame.get("decision_origin", "")),
                "source_message_id": str(trigger.get("source_message_id", "")),
                "brief_meaning": str(content.get("meaning", "")),
                "selected_sources": [str(value) for value in causal_frame.get("selected_sources", [])]
                if isinstance(causal_frame.get("selected_sources"), list)
                else [],
            })
        return ProcessedCodecMessage(reply=reply, log=result)
