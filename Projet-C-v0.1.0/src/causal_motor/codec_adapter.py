from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from codec_protocol import blocking_expression_violations, expression_violations

from .entity_config import EntityConfig
from .codec_contracts import ContractRegistry
from .models import iso
from .semantics import expression_projection, semantic_projection


class CodecAdapter:
    """Construit et valide les paquets du codec pour une entité causale."""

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
        contract = self.contracts.contract(task)
        actor_id = str(trigger.get("actor_id", self.config.human_id))
        channel_id = str(trigger.get("channel_id", f"private:{self.config.human_id}:{self.config.subject_id}"))
        visibility = str(trigger.get("visibility", "private"))
        if task == "decode_message":
            self_observation = str(trigger.get("event_type", "")) == "self_utterance_observation"
            before_event_id = trigger.get("event_id")
            raw_dialogue_context = [] if self_observation else self.storage.recent_dialogue(
                actor_id,
                limit=self.config.dialogue_context_limit,
                before_event_id=int(before_event_id) if before_event_id is not None else None,
                channel_id=channel_id,
            )
            dialogue_context = [
                {
                    "speaker": str(item.get("speaker", ""))[:100],
                    "text": " ".join(str(item.get("text", "")).split())[:800],
                    "occurred_at": str(item.get("occurred_at", ""))[:80],
                }
                for item in raw_dialogue_context[-self.config.dialogue_context_limit:]
                if isinstance(item, dict) and str(item.get("text", "")).strip()
            ]
            context = {
                "channel": channel_id,
                "visibility": visibility,
                "transport_role": "read_only_envelope_metadata",
                "language": "fr",
                "sender_id": actor_id,
                "recipient_id": self.config.subject_id,
                "agent_display_name": self.config.display_name,
                "dialogue_context": dialogue_context,
                "dialogue_context_role": "read_only_disambiguation",
            }
            if self_observation:
                context.update({
                    "perception_role": "self_utterance_observation",
                    "original_recipient_id": str(trigger.get("original_recipient_id", "")),
                    "requires_response": False,
                })
        elif task == "encode_message":
            projection = self.projection(actor_id)
            context = {
                "channel": channel_id,
                "visibility": visibility,
                "transport_role": "read_only_envelope_metadata",
                "language": "fr",
                "sender_id": self.config.subject_id,
                "recipient_id": actor_id,
                "agent_display_name": self.config.display_name,
                "communication_style": expression_projection(projection),
            }
        else:
            raise ValueError(f"Le LLM ne peut recevoir qu'une tâche de communication : {task}")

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
            "context": context,
            "constraints": {
                "llm_role": "language_codec_only",
                "llm_may_appraise": False,
                "llm_may_mutate_state": False,
                "llm_may_choose_memory": False,
                "llm_may_decide": False,
                "llm_may_execute_actions": False,
                "language": "fr",
                "memory_query_ignored": bool(memory_query),
            },
        }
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
        if job.task == "encode_message":
            metadata = reply.get("engine_metadata", {}) if isinstance(reply.get("engine_metadata"), dict) else {}
            transported_by_poste = str(metadata.get("transport", "")) == "la_poste"
            if not transported_by_poste:
                # Compatibilité historique : les anciens codecs recevaient des propositions déjà
                # verbalisées et étaient contrôlés par anchors lexicaux. Dans le nouveau trajet
                # La Poste, llm_work reçoit le causal brut, construit le sens linguistique et Nora
                # redécode ensuite sa phrase pour vérifier son alignement. Réappliquer ici les
                # vieux anchors forcerait précisément le langage télémétrique que l'on retire.
                violations = expression_violations(job.request, output)
                blocking = blocking_expression_violations(violations)
                if blocking:
                    raise ValueError(
                        "Réponse LLM rejetée : violation du paquet communicatif : "
                        + "; ".join(blocking)
                    )
        return job.task, output
