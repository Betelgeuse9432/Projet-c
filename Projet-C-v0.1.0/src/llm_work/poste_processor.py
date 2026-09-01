from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from codec_protocol.version import PROTOCOL_VERSION

from .config import EngineConfig
from .ollama import GenerationResult
from .worker import LanguageClient, iso_now


@dataclass(frozen=True, slots=True)
class ProcessedCodecMessage:
    reply: dict[str, Any]
    log: dict[str, Any]


class PosteCodecProcessor:
    """Exécuteur LLM strictement stateless.

    ``llm_work`` ne construit aucune instruction, n'interprète aucune intention, ne choisit aucun
    schéma, ne corrige aucun comportement et ne possède aucun contexte. Il vérifie uniquement la
    forme technique du job, transmet exactement l'instruction reçue au backend LLM et retourne
    l'objet produit au demandeur.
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
            raise ValueError("La requête LLM transportée doit être un objet JSON.")
        required = {
            "protocol_version",
            "job_id",
            "interpreter_id",
            "subject_id",
            "task",
            "causal_seq",
            "llm_instruction",
        }
        missing = required - set(request)
        if missing:
            raise ValueError(f"Requête LLM incomplète : {sorted(missing)}")
        forbidden = {"context", "decision", "causal_frame", "conversation_history"} & set(request)
        if forbidden:
            raise ValueError(
                "llm_work ne reçoit aucune donnée cognitive ou conversationnelle hors de "
                f"llm_instruction : {sorted(forbidden)}"
            )
        if request["protocol_version"] != PROTOCOL_VERSION:
            raise ValueError("Version du protocole LLM incompatible.")
        source = self.source(str(request["subject_id"]))
        if str(request["interpreter_id"]) != str(source.interpreter_id):
            raise ValueError("L'interpréteur demandé ne correspond pas au sujet.")
        causal_seq = request["causal_seq"]
        if not isinstance(causal_seq, int) or causal_seq < 0:
            raise ValueError("causal_seq invalide.")

        instruction = request["llm_instruction"]
        if not isinstance(instruction, dict):
            raise ValueError("llm_instruction doit être un objet.")
        if set(instruction) != {"system", "prompt", "schema", "temperature"}:
            raise ValueError("llm_instruction doit définir exactement system, prompt, schema et temperature.")
        if not str(instruction.get("system", "")).strip():
            raise ValueError("llm_instruction.system est requis.")
        if not str(instruction.get("prompt", "")).strip():
            raise ValueError("llm_instruction.prompt est requis.")
        if not isinstance(instruction.get("schema"), dict) or not instruction["schema"]:
            raise ValueError("llm_instruction.schema doit être un schéma JSON non vide.")
        temperature = instruction.get("temperature")
        if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
            raise ValueError("llm_instruction.temperature doit être numérique.")
        if not 0.0 <= float(temperature) <= 2.0:
            raise ValueError("llm_instruction.temperature invalide.")
        return request

    def process(self, raw_request: dict[str, Any]) -> ProcessedCodecMessage:
        request = self._validate_request(raw_request)
        task = str(request["task"])
        instruction = request["llm_instruction"]
        prompt = str(instruction["prompt"])
        if len(prompt) > self.config.max_prompt_characters:
            raise ValueError(
                f"Prompt trop long : {len(prompt)} caractères, maximum {self.config.max_prompt_characters}."
            )

        generation: GenerationResult = self.client.generate(
            task=task,
            system=str(instruction["system"]),
            prompt=prompt,
            schema=dict(instruction["schema"]),
            temperature=float(instruction["temperature"]),
        )
        output = generation.output
        if not isinstance(output, dict):
            raise ValueError("Le backend LLM doit renvoyer un objet JSON.")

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
                "transport": "la_poste",
            },
        }
        trigger = request.get("trigger", {}) if isinstance(request.get("trigger"), dict) else {}
        log = {
            "job_id": request["job_id"],
            "source": str(self.source(str(request["subject_id"])).name),
            "task": task,
            "status": "answered",
            "model": generation.model,
            "format_mode": generation.format_mode,
            "causal_seq": int(request["causal_seq"]),
            "prompt_characters": len(prompt),
            "transport": "la_poste",
            "instruction_owner": "causal_motor",
            "temperature": float(instruction["temperature"]),
            "source_message_id": str(
                trigger.get("source_message_id") or trigger.get("message_id") or ""
            ),
        }
        return ProcessedCodecMessage(reply=reply, log=log)
