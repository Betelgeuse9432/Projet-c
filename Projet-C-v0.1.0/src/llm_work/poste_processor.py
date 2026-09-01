from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from codec_protocol import blocking_expression_violations, expression_violations
from codec_protocol.version import PROTOCOL_VERSION

from .config import EngineConfig
from .ollama import GenerationResult
from .prompts import build_prompt
from .schemas import schema_for, validate_output
from .worker import LanguageClient, iso_now


@dataclass(frozen=True, slots=True)
class ProcessedCodecMessage:
    reply: dict[str, Any]
    log: dict[str, Any]


class PosteCodecProcessor:
    """Codec linguistique stateless de llm_work pour le transport La Poste."""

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
            "trigger",
            "constraints",
            "causal_seq",
        }
        missing = required - set(request)
        if missing:
            raise ValueError(f"Requête codec incomplète : {sorted(missing)}")
        if "context" in request:
            raise ValueError("Le transport codec La Poste ne doit contenir aucun contexte conversationnel.")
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
        frame = request.get("causal_frame")
        if not isinstance(frame, dict):
            raise ValueError("Une requête codec doit transporter son causal_frame courant.")
        if task == "encode_message" and frame.get("kind") != "communicative_intent":
            raise ValueError("Une requête d'encodage doit transporter un causal_frame communicatif.")
        if task == "decode_message" and frame.get("kind") != "language_perception_request":
            raise ValueError("Une requête de décodage doit transporter une demande de perception courante.")
        return request

    @staticmethod
    def _guard_request(request: dict[str, Any]) -> dict[str, Any]:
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

    @staticmethod
    def _lexical_key(value: Any) -> str:
        """Normalisation robuste pour comparer le sens de surface sans ponctuation."""
        return " ".join(re.findall(r"[0-9a-zà-öø-ÿ]+", str(value or "").casefold()))

    @classmethod
    def _causal_blocking_violations(
        cls,
        frame: dict[str, Any] | None,
        output: dict[str, Any],
        *,
        subject_id: str = "",
    ) -> list[str]:
        if not isinstance(frame, dict):
            return []

        violations: list[str] = []
        selected = frame.get("selected_intention", {}) if isinstance(frame.get("selected_intention"), dict) else {}
        plan = frame.get("speech_plan", {}) if isinstance(frame.get("speech_plan"), dict) else {}
        stimulus = frame.get("stimulus_semantics", {}) if isinstance(frame.get("stimulus_semantics"), dict) else {}
        current_surface = cls._surface_key(output.get("text"))
        current_lexical = cls._lexical_key(output.get("text"))

        # Un encodeur qui répond en recopiant la question n'a pas réalisé l'acte décidé par Nora.
        # Ce garde ne décide aucun contenu : il refuse seulement une non-réalisation manifeste.
        stimulus_summary = cls._lexical_key(stimulus.get("literal_summary"))
        speech_act = str(plan.get("act", ""))
        if speech_act == "answer" and stimulus_summary and current_lexical == stimulus_summary:
            violations.append(
                "answer_echoes_stimulus: la formulation recopie le stimulus au lieu de réaliser la réponse décidée"
            )

        # Le sujet est le locuteur, pas son propre interlocuteur. L'identité courante fait partie
        # du contrat du tour et n'est pas de la mémoire conversationnelle.
        recipient = cls._lexical_key(frame.get("recipient"))
        speaker = cls._lexical_key(subject_id)
        if speaker and recipient and speaker != recipient:
            greetings = ("bonjour", "salut", "coucou", "bonsoir")
            if any(current_lexical.startswith(f"{greeting} {speaker}") for greeting in greetings):
                violations.append(
                    "speaker_addressed_as_recipient: le codec s'adresse au locuteur lui-même au lieu du destinataire courant"
                )

        is_self_correction = (
            str(frame.get("decision_origin", "")) == "self_perception"
            or str(selected.get("kind", "")) == "self_correct"
        )
        if is_self_correction:
            basis = frame.get("state_basis", {}) if isinstance(frame.get("state_basis"), dict) else {}
            previous = cls._surface_key(basis.get("previous_spoken_text"))
            if previous and current_surface == previous:
                violations.append(
                    "self_correction_unchanged_surface: la correction répète exactement la formulation jugée inadéquate"
                )

        return violations

    def process(self, raw_request: dict[str, Any]) -> ProcessedCodecMessage:
        request = self._validate_request(raw_request)
        task = str(request["task"])
        causal_frame = request.get("causal_frame", {}) if isinstance(request.get("causal_frame"), dict) else {}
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
            causal_blocking = self._causal_blocking_violations(
                causal_frame,
                output,
                subject_id=str(request.get("subject_id", "")),
            )
            diagnostics.extend(causal_blocking)
            blocking.extend(causal_blocking)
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
            selected = causal_frame.get("selected_intention", {}) if isinstance(causal_frame.get("selected_intention"), dict) else {}
            plan = causal_frame.get("speech_plan", {}) if isinstance(causal_frame.get("speech_plan"), dict) else {}
            result.update({
                "decision_origin": str(causal_frame.get("decision_origin", "")),
                "source_message_id": str(trigger.get("source_message_id", "")),
                "selected_intention": str(selected.get("kind", "")),
                "speech_act": str(plan.get("act", "")),
                "selected_sources": [str(value) for value in causal_frame.get("selected_sources", [])]
                if isinstance(causal_frame.get("selected_sources"), list)
                else [],
                "semantic_focus": [str(value) for value in causal_frame.get("semantic_focus", [])]
                if isinstance(causal_frame.get("semantic_focus"), list)
                else [],
            })
        return ProcessedCodecMessage(reply=reply, log=result)
