from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from codec_protocol.semantic_frame import validate_decode_frame
from codec_protocol.version import PROTOCOL_VERSION


class ContractRegistry:
    def __init__(self, path: Path):
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.protocol_version = str(raw["protocol_version"])
        if self.protocol_version != PROTOCOL_VERSION:
            raise ValueError(
                f"Contrat LLM incompatible : {self.protocol_version} != protocole runtime {PROTOCOL_VERSION}."
            )
        self.tasks: dict[str, dict[str, Any]] = raw["tasks"]

    def contract(self, task: str) -> dict[str, Any]:
        try:
            return self.tasks[task]
        except KeyError as error:
            raise ValueError(f"Contrat de communication inconnu : {task}") from error

    @staticmethod
    def _text(value: Any, maximum: int, *, required: bool = False) -> str:
        result = " ".join(str(value).strip().split())
        if required and not result:
            raise ValueError("Texte communicatif requis manquant.")
        return result[:maximum]

    def validate_reply(
        self,
        reply: dict[str, Any],
        *,
        expected_job_id: str,
        expected_task: str,
        interpreter_id: str,
        subject_id: str,
    ) -> dict[str, Any]:
        identity = {
            "protocol_version": self.protocol_version,
            "job_id": expected_job_id,
            "task": expected_task,
            "interpreter_id": interpreter_id,
            "subject_id": subject_id,
            "contract_version": self.contract(expected_task)["contract_version"],
        }
        for key, expected in identity.items():
            if reply.get(key) != expected:
                raise ValueError(f"Réponse LLM rejetée : {key} ne correspond pas au job attendu.")
        output = reply.get("output")
        if not isinstance(output, dict):
            raise ValueError("Réponse LLM rejetée : output doit être un objet.")
        if expected_task == "decode_message":
            return validate_decode_frame(output)
        if expected_task == "encode_message":
            return self._validate_encode(output)
        raise ValueError(f"Tâche LLM non communicative : {expected_task}")

    def _validate_encode(self, output: dict[str, Any]) -> dict[str, Any]:
        if set(output) != {"text"}:
            raise ValueError("L'encodeur doit fournir uniquement text.")
        return {"text": self._text(output["text"], 4000, required=True)}
