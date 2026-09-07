from __future__ import annotations

from codec_protocol.output_intent import build_output_intent_vector

from datetime import datetime, timedelta
from threading import RLock
from typing import Any

from .actions import ActionBus
from .intentions import IntentionEngine
from .appraisal import AppraisalEngine, DecoderPolicy, MemoryPolicy
from .entity_config import EntityConfig
from codec_protocol.compact import compact_intent, compact_semantic_frame
from .decision import DecisionEngine
from .definitions import ModelDefinition, load_json
from .dynamics import StateEngine
from .codec_adapter import CodecAdapter
from .models import InboundMessage, iso, parse_time, utc_now
from .state_response import StateResponseEngine, repetition_index
from .repositories import Repositories
from .storage import Storage
from .self_perception import analyze_expression


class CausalEngine:
    def __init__(
        self,
        config: EntityConfig,
        model: ModelDefinition,
        storage: Storage,
        state_engine: StateEngine,
        interpreter: CodecAdapter,
        capabilities: dict[str, Any],
    ):
        self.config = config
        self.model = model
        self.storage = storage
        self.stores = Repositories.from_storage(storage)
        self.state_engine = state_engine
        self.interpreter = interpreter
        self.decisions = DecisionEngine(config.primary_contact_id)
        self.appraisal = AppraisalEngine()
        self.memory_policy = MemoryPolicy()
        self.actions = ActionBus(
            capabilities,
            subject_id=config.entity_id,
            display_name=config.display_name,
            human_id=config.primary_contact_id,
        )
        self.intentions = IntentionEngine(
            capabilities, subject_id=config.entity_id, display_name=config.display_name
        )
        self.state_response = StateResponseEngine()
        self._lock = RLock()

    def _continuous_drivers(self) -> dict[str, float]:
        expectations = self.storage.pending_expectations()
        total_expectation = sum(float(item["importance"]) for item in expectations)
        goals = self.storage.active_goals()
        goal_pressure = sum(float(goal["priority"]) * float(goal["urgency"]) for goal in goals)
        return {
            "uncertainty": 0.010 * total_expectation,
            "social_need": 0.006 * total_expectation,
            "attachment_activation": 0.004 * total_expectation,
            "motivation": 0.003 * goal_pressure,
        }

    def _miss_expectation(self, expectation: dict[str, Any], at: datetime) -> None:
        importance = float(expectation["importance"])
        self.storage.mark_expectation_missed(expectation["expectation_id"], at)
        event_id = self.storage.add_event(
            "expectation_missed",
            "expectation_engine",
            {
                "expectation_id": expectation["expectation_id"],
                "expected_event_type": expectation["expected_event_type"],
                "actor_id": expectation["actor_id"],
                "description": expectation["description"],
                "importance": importance,
            },
            at,
        )
        self.state_engine.apply_impulses(
            {
                "disappointment": 0.20 * importance,
                "uncertainty": 0.14 * importance,
                "tension": 0.10 * importance,
                "valence": -0.10 * importance,
                "social_need": 0.08 * importance,
            },
            at,
            reason="expectation_missed",
            event_id=event_id,
        )
        actor_id = expectation.get("actor_id")
        if actor_id and self.storage.relationship(str(actor_id)):
            self.storage.update_relationship(
                str(actor_id),
                {"uncertainty": 0.025 * importance, "reciprocity": -0.008 * importance},
                at,
            )

    def advance_time(
        self, now: datetime | None = None, *, miss_at_boundary: bool = True
    ) -> dict[str, Any]:
        now = now or utc_now()
        # L'avance temporelle, y compris les attentes manquées à ses frontières, est atomique.
        with self._lock, self.storage.transaction():
            results: list[dict[str, object]] = []
            while True:
                pending = self.storage.pending_expectations()
                due = [
                    item for item in pending
                    if (parse_time(item["due_at"]) <= now if miss_at_boundary else parse_time(item["due_at"]) < now)
                ]
                if not due:
                    break
                expectation = min(due, key=lambda item: parse_time(item["due_at"]))
                current = parse_time(self.storage.state_updated_at())
                due_at = parse_time(expectation["due_at"])
                event_time = max(current, due_at)
                if event_time > current:
                    results.append(self.state_engine.advance(event_time, self._continuous_drivers()))
                self._miss_expectation(expectation, event_time)
            results.append(self.state_engine.advance(now, self._continuous_drivers()))
            return {"segments": results}

    def receive_message(
        self, message: InboundMessage, *, now: datetime | None = None
    ) -> dict[str, Any]:
        """Applique un stimulus de langage déjà validé par la couche de transport."""
        message.validate_for(self.config.entity_id)
        cleaned = message.normalized_content
        now = now or parse_time(message.created_at)
        actor_id = message.sender_id
        envelope_record = message.envelope_record or {
            "message_id": message.message_id,
            "channel_id": message.channel_id,
            "sender_id": message.sender_id,
            "recipient_ids": list(message.recipient_ids),
            "visibility": message.visibility,
            "content_type": "human_language",
            "content": message.content,
            "normalized_content": message.normalized_content,
            "created_at": message.created_at,
            "reply_to": message.reply_to,
            "thread_id": message.thread_id,
            "hop_count": message.hop_count,
        }
        with self._lock:
            cached = self.storage.inbound_delivery_result(message.message_id, self.config.entity_id)
            if cached is not None:
                return {**cached, "idempotent_replay": True}
            if self.storage.has_open_llm_jobs():
                raise RuntimeError(
                    f"Instance {self.config.entity_id} occupée causalement par le job "
                    f"{self.storage.causal_head_job_id()}."
                )
            with self.storage.transaction():
                self.storage.begin_inbound_delivery(
                    message.message_id, self.config.entity_id, envelope_record, now
                )
                self.advance_time(now, miss_at_boundary=False)
                self.storage.ensure_relationship(actor_id, now, label=actor_id)
                pending_before = {
                    item["expectation_id"]: item
                    for item in self.storage.pending_expectations()
                    if item["expected_event_type"] in {"message_received", "user_message"}
                    and (item["actor_id"] is None or item["actor_id"] == actor_id)
                }
                fulfilled = self.storage.resolve_expectations(
                    "message_received", actor_id, now,
                    reply_to_message_id=message.reply_to, thread_id=message.thread_id, maximum=1,
                )
                if not fulfilled:
                    fulfilled = self.storage.resolve_expectations(
                        "user_message", actor_id, now,
                        reply_to_message_id=message.reply_to, thread_id=message.thread_id, maximum=1,
                    )
                event_id = self.storage.add_event(
                    "message_received", "message_router",
                    {"envelope": envelope_record, "fulfilled_expectations": fulfilled}, now,
                )
                satisfaction = min(
                    0.22,
                    sum(
                        float(pending_before[item]["importance"])
                        for item in fulfilled if item in pending_before
                    ) * 0.12,
                )
                self.state_engine.apply_impulses(
                    {
                        "arousal": 0.04, "attention": 0.12, "social_need": -0.14,
                        # Ne pas pousser loneliness sur la borne logit proche de zéro : sinon
                        # sa relaxation visible vers le baseline devient artificiellement quasi figée.
                        "loneliness": -0.04, "satisfaction": satisfaction, "surprise": 0.04,
                    },
                    now, reason="message_presence", event_id=event_id,
                )
                self.storage.update_relationship(
                    actor_id,
                    {"familiarity": 0.004, "reciprocity": 0.003, "uncertainty": -0.004},
                    now,
                )
                request = self.interpreter.prepare(
                    "decode_message",
                    {
                        "event_id": event_id,
                        "event_type": "message_received",
                        "actor_id": actor_id,
                        "text": cleaned,
                        "raw_text": message.content,
                        "message_id": message.message_id,
                        "channel_id": message.channel_id,
                        "visibility": message.visibility,
                        "reply_to": message.reply_to,
                        "thread_id": message.thread_id,
                        "hop_count": message.hop_count,
                        "message_envelope": envelope_record,
                    },
                    now,
                )
                result = {
                    "event_id": event_id,
                    "message_id": message.message_id,
                    "channel_id": message.channel_id,
                    "thread_id": message.thread_id,
                    "fulfilled_expectations": fulfilled,
                    "llm_job_id": request["job_id"],
                    "state_revision": self.storage.state_revision(),
                }
                self.storage.complete_inbound_delivery(
                    message.message_id, self.config.entity_id, result, now
                )
                return result

    def process_codec_reply(
        self, reply: dict[str, Any], now: datetime | None = None
    ) -> dict[str, Any]:
        now = now or utc_now()
        job_id = str(reply.get("job_id", ""))
        with self._lock:
            job = self.storage.job(job_id)
            if job is None:
                raise ValueError("Réponse LLM rejetée : travail inconnu.")
            if int(reply.get("causal_seq", job.causal_seq)) != job.causal_seq:
                raise ValueError("Réponse LLM rejetée : causal_seq incohérent.")
            cached = self.storage.llm_application_result(job_id, reply)
            if cached is not None:
                return {**cached, "idempotent_replay": True}
            with self.storage.transaction():
                cached = self.storage.llm_application_result(job_id, reply)
                if cached is not None:
                    return {**cached, "idempotent_replay": True}
                self.storage.assert_causal_head(job_id)
                # Le snapshot est désormais opératoire : toute dérive est explicitement rebasée
                # sur l'état courant, mais l'ordre causal interdit qu'un job ultérieur soit déjà appliqué.
                revision_before_rebase = self.storage.state_revision()
                snapshot_drift = revision_before_rebase - job.snapshot_revision
                if snapshot_drift < 0:
                    raise RuntimeError("Révision d'état inférieure au snapshot du job : base incohérente.")
                temporal = self.advance_time(now, miss_at_boundary=False)
                if snapshot_drift:
                    self.storage.add_event(
                        "llm_snapshot_rebased", f"{self.config.subject_id}_core",
                        {"job_id": job_id, "causal_seq": job.causal_seq,
                         "snapshot_revision": job.snapshot_revision,
                         "revision_before_rebase": revision_before_rebase,
                         "drift": snapshot_drift}, now,
                    )
                if "worker_error" in reply:
                    error = reply.get("worker_error") or {}
                    self.storage.reject_job(job_id, str(error.get("message", "Erreur permanente du worker LLM")), now)
                    result = {"job_id": job_id, "task": job.task, "dead_letter": True,
                              "worker_error": error, "temporal": temporal, "snapshot_drift": snapshot_drift}
                    self.storage.record_llm_application(job_id, reply, result, now)
                    return result
                task, output = self.interpreter.validate_reply(reply)
                if task == "decode_message":
                    result = self._apply_decoded_message(job.request, output, now)
                elif task == "encode_message":
                    result = self._apply_encoded_message(job.request, output, now)
                else:
                    raise ValueError(f"Tâche LLM non routable : {task}")
                final = {"job_id": job.job_id, "task": task, **result,
                         "temporal": temporal, "snapshot_drift": snapshot_drift}
                self.storage.complete_job(job.job_id, reply, now)
                self.storage.set_metadata("last_applied_causal_seq", str(job.causal_seq))
                self.storage.record_llm_application(job.job_id, reply, final, now)
                return final

    @staticmethod
    def _memories_matching(
        text: str, topic: str, memories: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        ignored = {
            "alors", "avec", "avoir", "dans", "elle", "elles", "encore", "entre",
            "est", "etre", "faire", "mais", "nous", "pour", "quand", "quel", "quelle",
            "sans", "sont", "tout", "tous", "une", "vous", "comment", "pourquoi",
        }
        terms = {
            word.strip(".,!?;:'\"()[]{}-").casefold()
            for word in f"{text} {topic}".split()
            if len(word.strip(".,!?;:'\"()[]{}-")) >= 4
        } - ignored
        if not terms:
            return []
        return [
            item for item in memories
            if any(term in str(item.get("content", "")).casefold() for term in terms)
        ]

    def _apply_decoded_message(
        self, request: dict[str, Any], output: dict[str, Any], now: datetime
    ) -> dict[str, Any]:
        trigger = request["trigger"]
        if str(trigger.get("event_type", "")) == "self_utterance_observation":
            return self._apply_self_utterance_perception(request, output, now)
        actor_id = str(trigger.get("actor_id", self.config.human_id))
        channel_id = str(trigger.get("channel_id", f"private:{self.config.human_id}:{self.config.subject_id}"))
        visibility = str(trigger.get("visibility", "private"))
        source_message_id = str(trigger.get("message_id", ""))
        message = str(trigger.get("text", ""))
        output = DecoderPolicy.normalize(
            message, output, subject_id=self.config.subject_id, display_name=self.config.display_name
        )
        event_id = self.storage.add_event(
            "message_decoded", "language_codec",
            {"source_job": request["job_id"], "channel_id": channel_id, "visibility": visibility, "decoded": output}, now,
        )
        candidate_memories = self.storage.relevant_memories(
            message, limit=self.config.snapshot_memory_limit,
            visibility=visibility, channel_id=channel_id, at=now,
        )
        semantic_terms = " ".join(
            [str(item) for item in output.get("topics", [])]
            + [str(item.get("surface", "")) for item in output.get("entities", [])]
            + [str(item.get("aspect", "")) for item in output.get("questions", [])]
            + [str(value) for item in output.get("questions", []) for value in item.get("filters", [])]
        )
        relevant_memories = self._memories_matching(
            message, semantic_terms, candidate_memories
        )
        previous_frames = [
            item.get("payload", {}).get("decoded", {})
            for item in self.storage.recent_events_by_kind(
                "message_decoded", limit=8, before_event_id=event_id
            )
            if isinstance(item.get("payload", {}).get("decoded"), dict)
        ]
        repetition = repetition_index(output, previous_frames)
        personality = self.state_engine.visible_snapshot("personality")
        state_before = self.state_engine.visible_snapshot("state")
        relationship = self.storage.relationship(actor_id)
        signals = self.appraisal.evaluate(
            output,
            personality=personality,
            relationship=relationship,
            known_topic=bool(relevant_memories),
            repetition=repetition,
        )
        appraisal_event_id = self.storage.add_event(
            "core_appraisal", f"{self.config.subject_id}_core",
            {"source_event_id": event_id, "signals": signals}, now,
        )
        impulses = self.state_response.impulses(
            output, signals,
            personality=personality,
            state=state_before,
            relationship=relationship,
        )
        transition_event_id = self.storage.add_event(
            "state_response", "state_response_engine",
            {
                "source_event_id": event_id,
                "appraisal_event_id": appraisal_event_id,
                "repetition": repetition,
                "impulses": impulses,
                "state_before": {
                    key: state_before[key]
                    for key in (
                        "valence", "arousal", "tension", "amusement", "irritation",
                        "confusion", "interest", "engagement", "playfulness_activation",
                        "approach_drive", "avoidance_drive", "repetition_saturation"
                    )
                    if key in state_before
                },
            },
            now,
        )
        self.state_engine.apply_impulses(
            impulses, now, reason="stimulus_state_response", event_id=transition_event_id,
        )
        self.storage.add_learning_evidence(
            appraisal_event_id, signals, signals["salience"], now
        )
        self.storage.update_goal(
            "understanding",
            progress_delta=0.0015 * signals["novelty"] * signals["salience"],
            urgency_delta=0.002 * (signals["ambiguity"] - 0.5),
            at=now,
        )
        relationship_goal = f"relationship_{actor_id}"
        if self.storage.goal_exists(relationship_goal):
            # Un contact n'est pas automatiquement un progrès relationnel. La chaleur aide,
            # la menace nuit, et une interaction socialement neutre ne doit pas distribuer
            # mécaniquement un epsilon positif à l'objectif.
            relationship_signal = (
                signals["social_warmth"]
                - 0.65 * signals["threat"]
                - 0.30
            )
            self.storage.update_goal(
                relationship_goal,
                progress_delta=0.0012 * relationship_signal * signals["salience"],
                urgency_delta=0.001 * (signals["goal_relevance"] - 0.5),
                at=now,
            )
        memory_plan = self.memory_policy.decide(message, output, signals, actor_id=actor_id)
        memory_id = None
        if memory_plan["store"]:
            memory_id = self.storage.add_memory(
                memory_plan["kind"], memory_plan["content"],
                salience=signals["salience"], valence=signals["valence"],
                confidence=0.75, tags=memory_plan["tags"],
                source_event_id=int(trigger["event_id"]), at=now,
                visibility=visibility, channel_id=channel_id, source_sender_id=actor_id,
            )
        if self.storage.relationship(actor_id):
            self.storage.update_relationship(
                actor_id,
                {
                    "trust": 0.014 * (signals["social_warmth"] - 0.5) - 0.025 * signals["threat"],
                    "warmth": 0.008 * (signals["social_warmth"] - 0.5),
                    "attachment": 0.006 * signals["social_warmth"],
                    "uncertainty": 0.010 * (signals["ambiguity"] - 0.5),
                    "safety": -0.015 * signals["threat"],
                },
                now,
            )
        action_result = self.actions.dispatch(
            output, source_text=message, sender_id=actor_id,
            channel_id=channel_id, visibility=visibility,
        )
        if action_result.get("requested"):
            self.storage.add_event(
                "action_routed", "action_bus",
                {"source_event_id": event_id, **action_result}, now,
            )
        recent_dialogue = self.storage.recent_dialogue(
            actor_id,
            limit=self.config.history_recall_limit,
            before_event_id=int(trigger["event_id"]),
            channel_id=channel_id,
        )
        recent_decisions = self.storage.recent_communicative_decisions(
            actor_id, limit=6, before_event_id=int(trigger["event_id"]), channel_id=channel_id
        )

        # Le message a désormais fini d'affecter l’entité. Ce n'est qu'ici qu'une intention
        # d'action est mise en compétition avec le silence. Aucune question n'implique
        # structurellement une réponse.
        state_after = self.state_engine.visible_snapshot("state")
        personality_after = self.state_engine.visible_snapshot("personality")

        addressed_to_self = 1.0
        if visibility == "community":
            target_items = [*output.get("speech_acts", []), *output.get("questions", []), *output.get("requests", [])]
            targets = {
                str(item.get("target", "")).strip().casefold()
                for item in target_items if isinstance(item, dict) and str(item.get("target", "")).strip()
            }
            self_targets = {"assistant", self.config.subject_id.casefold(), self.config.display_name.casefold()}
            broadcast_targets = {"all", "everyone", "community", "communauté", "tous", "tout_le_monde"}
            if targets & self_targets:
                addressed_to_self = 1.0
            elif targets & broadcast_targets or not targets:
                addressed_to_self = 0.68
            else:
                addressed_to_self = 0.04

        from codec_protocol.parametric import axis
        has_reliable_basis = bool(relevant_memories) or axis(output, "intent.knowledge_relevance") < 0.35
        candidates = self.decisions.stimulus_candidates(
            output, personality_after, state_after, relationship,
            addressed_to_self=addressed_to_self,
            has_reliable_basis=has_reliable_basis,
            action_requested=bool(action_result.get("requested")),
        )
        selected = candidates[0]
        decision_event_id = self.storage.add_event(
            "intention_competition", f"{self.config.subject_id}_core",
            {
                "source_event_id": event_id,
                "source_message_id": source_message_id,
                "channel_id": channel_id,
                "selected": {
                    "kind": selected.kind, "utility": selected.utility, "reason": selected.reason,
                    "parametric_intent": build_output_intent_vector({
                        "communicate": selected.utility if selected.kind in {"communicate", "clarify", "acknowledge"} else 0.0,
                        "silence": selected.utility if selected.kind == "silence" else 0.0,
                        "clarify": selected.utility if selected.kind == "clarify" else 0.0,
                        "acknowledge": selected.utility if selected.kind == "acknowledge" else 0.0,
                    }),
                },
                "candidates": [
                    {"kind": item.kind, "utility": item.utility, "reason": item.reason}
                    for item in candidates
                ],
                "addressed_to_self": addressed_to_self,
            },
            now,
        )

        if selected.kind == "silence":
            self.storage.add_event(
                "silence_decision", f"{self.config.subject_id}_core",
                {
                    "source_event_id": event_id,
                    "decision_event_id": decision_event_id,
                    "source_message_id": source_message_id,
                    "channel_id": channel_id,
                    "utility": selected.utility,
                    "reason": selected.reason,
                },
                now,
            )
            return {
                "memory_id": memory_id, "appraisal": signals, "state_impulses": impulses,
                "action": action_result, "next_job_id": None, "silence": True,
                "selected_intention": {"kind": selected.kind, "utility": selected.utility},
                "decision_candidates": [
                    {"kind": item.kind, "utility": item.utility} for item in candidates
                ],
            }

        intent = self.intentions.from_stimulus(
            candidate=selected,
            actor_id=actor_id,
            decoded=output,
            message=message,
            projection=self.interpreter.projection(actor_id),
            relationship_record=relationship,
            active_goals=self.storage.active_goals(),
            relevant_memories=relevant_memories,
            context_memories=candidate_memories,
            recent_dialogue=recent_dialogue,
            recent_decisions=recent_decisions,
            action_result=action_result,
            channel_context={
                "channel_id": channel_id, "visibility": visibility,
                "source_message_id": source_message_id,
                "thread_id": trigger.get("thread_id"), "hop_count": int(trigger.get("hop_count", 0)),
            },
        )
        expression = self.interpreter.prepare(
            "encode_message",
            {
                "event_type": "selected_intention_expression",
                "actor_id": actor_id,
                "source_event_id": trigger["event_id"],
                "source_job_id": request["job_id"],
                "parent_causal_seq": request.get("causal_seq"),
                "source_message_id": source_message_id,
                "channel_id": channel_id,
                "visibility": visibility,
                "thread_id": trigger.get("thread_id"),
                "hop_count": int(trigger.get("hop_count", 0)),
                "reason": selected.reason,
                "decision_event_id": decision_event_id,
                "selected_intention_kind": selected.kind,
            },
            now,
            decision={
                "kind": "communicate",
                "selected_by": f"{self.config.subject_id}_core",
                "communicative_intent": intent,
            },
        )
        return {
            "memory_id": memory_id,
            "appraisal": signals,
            "state_impulses": impulses,
            "action": action_result,
            "next_job_id": expression["job_id"],
            "silence": False,
            "selected_intention": {"kind": selected.kind, "utility": selected.utility},
            "decision_candidates": [
                {"kind": item.kind, "utility": item.utility} for item in candidates
            ],
        }

    def _apply_encoded_message(
        self, request: dict[str, Any], output: dict[str, Any], now: datetime
    ) -> dict[str, Any]:
        actor_id = str(request["trigger"].get("actor_id", self.config.human_id))
        channel_id = str(request["trigger"].get("channel_id", f"private:{self.config.human_id}:{self.config.subject_id}"))
        visibility = str(request["trigger"].get("visibility", "private"))
        reply_to_message_id = request["trigger"].get("source_message_id")
        intent = request["decision"]["communicative_intent"]
        intent_snapshot = compact_intent(intent, include_basis=True)
        delivery = intent["delivery"]
        message_id = self.storage.queue_outbound(
            output["text"], str((intent.get("selected_intention") or {}).get("kind", intent.get("decision_origin", "communicate"))), now,
            actor_id=actor_id, expect_reply=bool(delivery["expect_reply"]),
            expectation_importance=float(delivery["expectation_importance"]),
            channel_id=channel_id, visibility=visibility,
            reply_to_message_id=str(reply_to_message_id) if reply_to_message_id else None,
        )
        event_id = self.storage.add_event(
            "message_encoded", "language_codec",
            {
                "source_job": request["job_id"],
                "message_id": message_id,
                "channel_id": channel_id,
                "visibility": visibility,
                "recipient_id": actor_id,
                "text": output["text"],
                "communicative_intent": intent_snapshot,
            },
            now,
        )
        self.state_engine.apply_impulses(
            {"cognitive_load": -0.04, "agency": 0.02}, now,
            reason="communication_verbalized", event_id=event_id,
        )
        self_perception = self.interpreter.prepare(
            "decode_message",
            {
                "event_id": event_id,
                "event_type": "self_utterance_observation",
                "actor_id": self.config.subject_id,
                "original_recipient_id": actor_id,
                "text": output["text"],
                "raw_text": output["text"],
                "message_id": message_id,
                "source_encode_job_id": request["job_id"],
                "parent_causal_seq": request.get("causal_seq"),
                "source_message_id": reply_to_message_id,
                "channel_id": channel_id,
                "visibility": visibility,
                "thread_id": request["trigger"].get("thread_id"),
                "hop_count": int(request["trigger"].get("hop_count", 0)),
                "requires_response": False,
                "communicative_intent": intent_snapshot,
                "self_correction_depth": int((intent.get("validation") or {}).get("self_correction_depth", 0)),
            },
            now,
        )
        return {
            "message_id": message_id,
            "self_perception_job_id": self_perception["job_id"],
        }

    def _apply_self_utterance_perception(
        self, request: dict[str, Any], output: dict[str, Any], now: datetime
    ) -> dict[str, Any]:
        trigger = request["trigger"]
        spoken_text = str(trigger.get("raw_text") or trigger.get("text") or "")
        intent = trigger.get("communicative_intent", {})
        if not isinstance(intent, dict):
            intent = {}
        output = DecoderPolicy.normalize(
            spoken_text, output, subject_id=self.config.subject_id, display_name=self.config.display_name
        )
        alignment = analyze_expression(intent, output)
        event_id = self.storage.add_event(
            "self_utterance_perceived",
            f"{self.config.subject_id}_core",
            {
                "source_decode_job": request["job_id"],
                "source_encode_job": trigger.get("source_encode_job_id"),
                "message_id": trigger.get("message_id"),
                "source_message_id": trigger.get("source_message_id"),
                "channel_id": trigger.get("channel_id"),
                "visibility": trigger.get("visibility"),
                "original_recipient_id": trigger.get("original_recipient_id"),
                "spoken_text": spoken_text,
                "intended": compact_intent(intent, include_basis=True),
                "self_decoded": compact_semantic_frame(output),
                "expression_alignment": alignment,
            },
            now,
        )
        mismatch = float(alignment["mismatch_score"])
        if mismatch > 0.0:
            self.state_engine.apply_impulses(
                {
                    "confusion": 0.045 * mismatch,
                    "uncertainty": 0.030 * mismatch,
                    "cognitive_load": 0.018 * mismatch,
                },
                now,
                reason="self_expression_mismatch",
                event_id=event_id,
            )
        correction_depth = int(trigger.get("self_correction_depth", 0))
        personality = self.state_engine.visible_snapshot("personality")
        state = self.state_engine.visible_snapshot("state")
        candidates = self.decisions.self_perception_candidates(
            alignment, personality, state, correction_depth=correction_depth
        )
        selected = candidates[0]
        decision_event_id = self.storage.add_event(
            "self_perception_intention_competition", f"{self.config.subject_id}_core",
            {
                "source_event_id": event_id,
                "selected": {"kind": selected.kind, "utility": selected.utility, "reason": selected.reason},
                "candidates": [
                    {"kind": item.kind, "utility": item.utility, "reason": item.reason}
                    for item in candidates
                ],
                "correction_depth": correction_depth,
            },
            now,
        )

        if selected.kind == "self_correct" and selected.utility >= self.config.action_threshold:
            actor_id = str(trigger.get("original_recipient_id") or self.config.human_id)
            channel_id = str(trigger.get("channel_id") or f"private:{self.config.human_id}:{self.config.subject_id}")
            visibility = str(trigger.get("visibility") or "private")
            correction_intent = self.intentions.from_self_correction(
                actor_id=actor_id,
                candidate=selected,
                original_intent=intent,
                spoken_text=spoken_text,
                self_decoded=output,
                alignment=alignment,
                projection=self.interpreter.projection(actor_id),
                channel_context={
                    "channel_id": channel_id, "visibility": visibility,
                    "source_message_id": trigger.get("source_message_id"),
                    "thread_id": trigger.get("thread_id"), "hop_count": int(trigger.get("hop_count", 0)),
                },
                correction_depth=correction_depth,
            )
            expression = self.interpreter.prepare(
                "encode_message",
                {
                    "event_type": "spontaneous_self_correction",
                    "actor_id": actor_id,
                    "source_event_id": event_id,
                    "source_job_id": request["job_id"],
                    "parent_causal_seq": request.get("causal_seq"),
                    "source_message_id": trigger.get("source_message_id"),
                    "channel_id": channel_id,
                    "visibility": visibility,
                    "thread_id": trigger.get("thread_id"),
                    "hop_count": int(trigger.get("hop_count", 0)),
                    "reason": selected.reason,
                    "decision_event_id": decision_event_id,
                },
                now,
                decision={
                    "kind": "communicate",
                    "selected_by": f"{self.config.subject_id}_core",
                    "communicative_intent": correction_intent,
                },
            )
            return {
                "self_perception_event_id": event_id,
                "expression_alignment": alignment,
                "next_job_id": expression["job_id"],
                "silence": False,
                "selected_intention": {"kind": selected.kind, "utility": selected.utility},
                "decision_candidates": [
                    {"kind": item.kind, "utility": item.utility} for item in candidates
                ],
            }

        if selected.kind == "reflect":
            self.state_engine.apply_impulses(
                {"uncertainty": -0.018 * mismatch, "cognitive_load": 0.012 * mismatch},
                now, reason="self_expression_reflection", event_id=decision_event_id,
            )
        self.storage.add_event(
            "silence_decision", f"{self.config.subject_id}_core",
            {
                "source_event_id": event_id, "decision_event_id": decision_event_id,
                "reason": selected.reason, "origin": "self_perception",
                "selected_kind": selected.kind, "utility": selected.utility,
            },
            now,
        )
        return {
            "self_perception_event_id": event_id,
            "expression_alignment": alignment,
            "next_job_id": None,
            "silence": True,
            "selected_intention": {"kind": selected.kind, "utility": selected.utility},
            "decision_candidates": [
                {"kind": item.kind, "utility": item.utility} for item in candidates
            ],
        }

    def deliver_message(
        self,
        message_id: str,
        now: datetime | None = None,
        *,
        routed_envelope: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = now or utc_now()
        with self._lock, self.storage.transaction():
            existing = self.storage.outbound_message(message_id)
            if existing is None:
                raise ValueError("Message sortant local inconnu.")
            if existing.get("delivered_at") is not None:
                return {
                    "message_id": message_id,
                    "expectation_id": None,
                    "idempotent_replay": True,
                }
            message = self.storage.deliver_outbound(message_id, now)
            payload: dict[str, Any] = {
                "message_id": message_id,
                "channel_id": message.get("channel_id"),
                "visibility": message.get("visibility"),
                "actor_id": message["actor_id"],
            }
            if routed_envelope is not None:
                payload["routed_envelope"] = dict(routed_envelope)
            event_id = self.storage.add_event("message_sent", "message_router", payload, now)
            expectation_id = None
            if bool(message["expect_reply"]):
                expectation_id = self.storage.create_expectation(
                    "message_received", str(message["actor_id"]),
                    f"Réponse à {message_id}", float(message["expectation_importance"]),
                    now,
                    now + timedelta(seconds=self.config.expectation_default_min_seconds),
                    now + timedelta(seconds=self.config.expectation_default_max_seconds),
                    source_event_id=event_id,
                    source_message_id=(str(routed_envelope.get("message_id")) if routed_envelope else message_id),
                    thread_id=(str(routed_envelope.get("thread_id")) if routed_envelope and routed_envelope.get("thread_id") else None),
                )
            return {"message_id": message_id, "expectation_id": expectation_id}


    def consolidate(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or utc_now()
        with self._lock, self.storage.transaction():
            evidence = self.storage.unconsumed_evidence()
            if not evidence:
                self.storage.set_metadata("last_consolidation_at", iso(now))
                return {"consumed": 0, "changed": 0, "directions": {}}
            total_weight = sum(float(item["weight"]) for item in evidence) or 1.0
            signal_keys = sorted({key for item in evidence for key in item.get("signals", {})})
            averages = {
                key: sum(float(item.get("signals", {}).get(key, 0.0)) * float(item["weight"]) for item in evidence) / total_weight
                for key in signal_keys
            }
            def avg(name: str, default: float = 0.5) -> float:
                return float(averages.get(name, default))
            directions = {
                "trait_curiosity": 2.0 * (avg("novelty") - 0.5),
                "optimism": avg("valence", 0.0),
                "sociability": 2.0 * (avg("social_warmth") - 0.5),
                "trust_propensity": avg("social_warmth") - avg("threat", 0.0) - 0.35,
                "skepticism": 2.0 * (avg("ambiguity") - 0.5),
                "adaptability": 2.0 * (avg("novelty") - 0.5),
                "warmth": 2.0 * (avg("social_warmth") - 0.5),
                "self_confidence_trait": avg("goal_relevance") - avg("threat", 0.0) - 0.35,
            }
            event_id = self.storage.add_event(
                "experience_consolidation", "learning_engine",
                {"evidence_count": len(evidence), "weighted_signals": averages, "directions": directions}, now,
            )
            changed = self.state_engine.apply_personality_learning(directions, now, event_id=event_id)
            ids = [int(item["evidence_id"]) for item in evidence]
            self.storage.consume_evidence(ids, now)
            self.storage.set_metadata("last_consolidation_at", iso(now))
            return {"consumed": len(ids), "changed": changed, "directions": directions}

    def tick(self, now: datetime | None = None, *, allow_action: bool = True) -> dict[str, Any]:
        now = now or utc_now()
        with self._lock, self.storage.transaction():
            # Un job linguistique ouvert représente un tour causal non clôturé. Le temps sera
            # intégré atomiquement à l'arrivée de sa réponse, afin d'éviter qu'un tick concurrent
            # ne rende le snapshot du job incohérent ou n'intercale une décision autonome.
            if self.storage.has_open_llm_jobs():
                return {
                    "time": iso(now),
                    "temporal": {"deferred": True, "reason": "llm_turn_open"},
                    "consolidation": None,
                    "acted": False,
                    "selected": {"kind": "silence", "utility": 0.0, "reason": "tour linguistique causal en cours"},
                    "candidates": [],
                    "llm_job_id": self.storage.causal_head_job_id(),
                }
            temporal = self.advance_time(now)
            consolidation = None
            if (
                now - parse_time(self.storage.metadata("last_consolidation_at"))
            ).total_seconds() >= self.config.consolidation_interval_seconds:
                consolidation = self.consolidate(now)
            personality = self.state_engine.visible_snapshot("personality")
            state = self.state_engine.visible_snapshot("state")
            last_user = self.storage.last_event("message_received") or self.storage.last_event("user_message")
            last_initiative = self.storage.last_event("initiate_contact_decision")
            cooldown_ok = True
            if last_initiative:
                cooldown_ok = (
                    now - parse_time(last_initiative["occurred_at"])
                ).total_seconds() >= self.config.initiative_cooldown_seconds
            contact_available = (
                cooldown_ok
                and not self.storage.has_open_llm_jobs()
                and not self.storage.outbound_messages(undelivered_only=True)
            )
            candidates = self.decisions.autonomous_candidates(
                personality, state, has_interacted=last_user is not None,
                contact_available=contact_available,
                reflection_available=True,
            )
            selected = candidates[0]
            acted = False
            job_id = None
            if (
                allow_action and selected.kind != "silence"
                and selected.utility >= self.config.action_threshold
            ):
                event_id = self.storage.add_event(
                    f"{selected.kind}_decision", "decision_engine",
                    {"utility": selected.utility, "reason": selected.reason}, now,
                )
                if selected.kind == "initiate_contact":
                    actor_id = str(selected.payload.get("actor_id", self.config.human_id))
                    intent = self.intentions.from_initiative(
                        actor_id=actor_id, candidate=selected,
                        projection=self.interpreter.projection(actor_id),
                        channel_context={
                            "channel_id": f"private:{self.config.human_id}:{self.config.subject_id}",
                            "visibility": "private", "source_message_id": None,
                            "thread_id": None, "hop_count": 0,
                        },
                    )
                    request = self.interpreter.prepare(
                        "encode_message",
                        {
                            "event_id": event_id,
                            "event_type": selected.kind,
                            "actor_id": actor_id,
                            "channel_id": f"private:{self.config.human_id}:{self.config.subject_id}",
                            "visibility": "private",
                            "reason": selected.reason,
                        },
                        now,
                        decision={
                            "kind": "communicate",
                            "selected_by": f"{self.config.subject_id}_core",
                            "communicative_intent": intent,
                        },
                    )
                    job_id = request["job_id"]
                else:
                    self.state_engine.apply_impulses(
                        {"uncertainty": -0.03, "cognitive_load": 0.03}, now,
                        reason="internal_reflection", event_id=event_id,
                    )
                acted = True
            return {
                "time": iso(now), "temporal": temporal, "consolidation": consolidation,
                "acted": acted,
                "selected": {"kind": selected.kind, "utility": round(selected.utility, 6), "reason": selected.reason},
                "candidates": [
                    {"kind": item.kind, "utility": round(item.utility, 6), "reason": item.reason}
                    for item in candidates
                ],
                "llm_job_id": job_id,
            }

    def status(self, now: datetime | None = None, *, advance: bool = False) -> dict[str, Any]:
        now = now or utc_now()
        with self._lock:
            if advance:
                self.advance_time(now)
            return {
                "subject_id": self.config.subject_id,
                "display_name": self.config.display_name,
                "interpreter_id": self.config.interpreter_id,
                "model": {"id": self.model.model_id, "version": self.model.version, "variables": len(self.model.variables)},
                "state_revision": self.storage.state_revision(),
                "updated_at": self.storage.state_updated_at(),
                "personality": self.state_engine.visible_snapshot("personality"),
                "state": self.state_engine.visible_snapshot("state"),
                "primary_contact_id": self.config.primary_contact_id,
                "relationship_primary_contact": self.storage.relationship(self.config.primary_contact_id),
                "goals": self.storage.active_goals(),
                "expectations": self.storage.pending_expectations(),
                "llm_jobs": [
                    {"job_id": job.job_id, "task": job.task, "status": job.status}
                    for job in self.storage.jobs()
                ],
                "outbound": self.storage.outbound_messages(undelivered_only=True),
            }
