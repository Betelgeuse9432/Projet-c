from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from .entity_config import EntityConfig
from .codec_contracts import ContractRegistry
from .llm_instruction import build_llm_instruction
from .models import iso
from .semantics import semantic_projection


class CodecAdapter:
    """Construit les jobs LLM d'une entité causale et valide leurs réponses.

    Le moteur causal est propriétaire de l'instruction envoyée au LLM. Un job linguistique ne
    contient donc pas de contexte conversationnel caché : seulement le stimulus ou l'intention du
    tour courant, plus l'instruction complète construite par le moteur.
    """

    def __init__(self, config: EntityConfig, storage, state_engine, contracts: ContractRegistry):
        self.config = config
        self.storage = storage
        self.state_engine = state_engine
        self.contracts = contracts

    def projection(self, actor_id: str | None = None) -> dict[str, Any]:
        actor_id = actor_id or self.config.human_id
        return semantic_projection(
            self.state_engine.visible_snapshot("personality"),
            self.state_engine.visible_snapshot("state"),
            self.storage.relationship(actor_id),
        )

    def prepare(
        self,
        task: str,
        trigger: dict[str, Any],
        now: datetime,
        *,
        memory_query: str = "",
        decision: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if task not in {"decode_message", "encode_message"}:
            raise ValueError(f"Le LLM ne peut recevoir qu'une tâche de communication : {task}")

        contract = self.contracts.contract(task)
        revision = self.storage.state_revision()
        job_id = f"job_{uuid.uuid4().hex}"
        request = {
            "protocol_version": self.contracts.protocol_version,
            "job_id": job_id,
            "interpreter_id": self.config.interpreter_id,
            "subject_id": self.config.subject_id,
            "task": task,
            "contract_version": contract["contract_version"],
            "created_at": iso(now),
            "snapshot_revision": revision,
            "contract": contract,
            "trigger": trigger,
            "decision": decision,
            "constraints": {
                "instruction_owner": "causal_motor",
                "llm_role": "execution_only",
                "llm_has_conversation_memory": False,
                "memory_query_ignored": bool(memory_query),
            },
        }
        request["llm_instruction"] = build_llm_instruction(request)
        self.storage.queue_job(job_id, task, revision, request, now)
        return request

    def validate_reply(self, reply: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        job_id = str(reply.get("job_id", ""))
        job = self.storage.job(job_id)
        if job is None:
            raise ValueError("Réponse LLM rejetée : travail inconnu.")
        if job.status not in {"pending", "exported"}:
            raise ValueError("Réponse LLM rejetée : travail déjà clos.")
        output = self.contracts.validate_reply(
            reply,
            expected_job_id=job.job_id,
            expected_task=job.task,
            interpreter_id=self.config.interpreter_id,
            subject_id=self.config.subject_id,
        )
        return job.task, output
