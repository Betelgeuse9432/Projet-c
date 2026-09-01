from __future__ import annotations

from typing import Any

from codec_protocol.compact import compact_intent
from codec_protocol.parametric import axis
from codec_protocol.semantic_frame import first_request, primary_speech_act, rebuild_parametric


_CONTEXTUAL_RELATIONS = {
    "continuation",
    "follow_up",
    "reaction",
    "correction",
    "answer",
    "clarification",
}
_CONTEXTUAL_REFERENCE_TYPES = {"pronoun", "demonstrative", "ellipsis"}
_SELF_TARGETS = {"assistant", "self", "agent", "entity", "entite", "entité"}
_SENDER_TARGETS = {"sender", "user", "interlocutor", "interlocuteur"}


class SemanticFramePolicy:
    """Normalisations structurelles du frame, sans relecture du langage humain.

    Cette couche peut résoudre une contradiction entre champs déjà produits par le codec, mais elle
    n'inspecte jamais les mots ou la ponctuation de l'énoncé original pour refaire le travail du LLM.
    """

    @staticmethod
    def _sanitize_style_requests(result: dict[str, Any]) -> None:
        questions = result.get("questions", [])
        desire_or_intent_question = any(
            isinstance(item, dict)
            and str(item.get("type", "")) in {"desire_query", "intent_query"}
            for item in questions
        )
        requests = [dict(item) for item in result.get("requests", []) if isinstance(item, dict)]
        cleaned: list[dict[str, Any]] = []
        removed = False
        for request in requests:
            if str(request.get("action", "")) != "simulate_style":
                cleaned.append(request)
                continue
            if desire_or_intent_question:
                removed = True
                continue
            if not bool(request.get("explicit")) or str(request.get("style", "none")) in {"none", "other"}:
                request["action"] = "other"
                request["style"] = "none"
            cleaned.append(request)
        result["requests"] = cleaned
        if removed and not cleaned:
            acts = [dict(item) for item in result.get("speech_acts", []) if isinstance(item, dict)]
            kept = [item for item in acts if str(item.get("type", "")) != "request"]
            if kept:
                result["speech_acts"] = kept
                result["primary_act"] = next(
                    (index for index, item in enumerate(kept) if str(item.get("type", "")) == "question"),
                    0,
                )

    @staticmethod
    def _normalize_question_semantics(result: dict[str, Any]) -> None:
        questions = [dict(item) for item in result.get("questions", []) if isinstance(item, dict)]
        for question in questions:
            domain = str(question.get("domain", "")).strip().casefold()
            qtype = str(question.get("type", "")).strip().casefold()
            answer_form = str(question.get("answer_form", "")).strip().casefold()
            aspect = str(question.get("aspect", "")).strip().casefold()
            if domain == "desire" or qtype in {"desire_query", "intent_query"}:
                if answer_form == "boolean" and aspect in {
                    "", "general", "other", "unspecified", "desire", "intent",
                }:
                    question["aspect"] = "situational_willingness"
        result["questions"] = questions

    @staticmethod
    def _sanitize_sender_state_leak(result: dict[str, Any]) -> None:
        expressed_states = result.get("expressed_states", [])
        sender_state = any(
            isinstance(item, dict)
            and str(item.get("entity", "")).strip().casefold() in _SENDER_TARGETS
            for item in expressed_states
        )
        if not sender_state:
            return
        explicit_self_state_question = any(
            isinstance(item, dict)
            and str(item.get("domain", "")).strip().casefold() == "internal_state"
            and str(item.get("target", "")).strip().casefold() in _SELF_TARGETS
            for item in result.get("questions", [])
        )
        if explicit_self_state_question:
            return
        intent = dict(result.get("intent_axes", {}))
        if "self_state_relevance" in intent:
            intent["self_state_relevance"] = min(
                0.05,
                max(0.0, float(intent.get("self_state_relevance", 0.0) or 0.0)),
            )
            result["intent_axes"] = intent

    @classmethod
    def normalize(cls, decoded: dict[str, Any]) -> dict[str, Any]:
        result = {
            **decoded,
            "speech_acts": [dict(item) for item in decoded.get("speech_acts", []) if isinstance(item, dict)],
            "questions": [dict(item) for item in decoded.get("questions", []) if isinstance(item, dict)],
            "requests": [dict(item) for item in decoded.get("requests", []) if isinstance(item, dict)],
            "references": [dict(item) for item in decoded.get("references", []) if isinstance(item, dict)],
        }
        cls._sanitize_style_requests(result)
        cls._normalize_question_semantics(result)
        cls._sanitize_sender_state_leak(result)
        return rebuild_parametric(result)


class MemoryPolicy:
    """Décide la persistance à partir de la perception sémantique, jamais de mots français."""

    @staticmethod
    def decide(
        message: str,
        decoded: dict[str, Any],
        appraisal: dict[str, float],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        request = first_request(decoded, "remember")
        explicit = bool(request and request.get("explicit"))
        speech_act = primary_speech_act(decoded)
        confidence = float(decoded.get("decoder_confidence", 0.0) or 0.0)
        semantic_density = axis(decoded, "meta.semantic_density", 0.0)
        durable_statement = (
            speech_act in {"statement", "correction"}
            and bool(decoded.get("propositions"))
            and appraisal["salience"] >= 0.48
            and confidence >= 0.55
            and semantic_density >= 0.18
        )
        store = bool(explicit or durable_statement)
        tags = ["communication", speech_act]
        for topic in decoded.get("topics", [])[:3]:
            normalized = str(topic).strip().casefold().replace(" ", "_")[:60]
            if normalized:
                tags.append(normalized)
        return {
            "store": store,
            "kind": "semantic" if explicit else "episodic",
            "content": f"{actor_id} a écrit : {message}",
            "tags": list(dict.fromkeys(tags)),
            "reason": "explicit_request" if explicit else "durable_statement" if durable_statement else "not_durable",
        }


def _context_required(decoded: dict[str, Any]) -> bool:
    relation = decoded.get("dialogue_relation", {})
    if isinstance(relation, dict):
        relation_type = str(relation.get("type", ""))
        target_turn = str(relation.get("target_turn", "none"))
        if relation_type in _CONTEXTUAL_RELATIONS or target_turn not in {"", "none"}:
            return True
    for reference in decoded.get("references", []):
        if not isinstance(reference, dict):
            continue
        if str(reference.get("type", "")) in _CONTEXTUAL_REFERENCE_TYPES and (
            bool(reference.get("ambiguous")) or not str(reference.get("resolved_to", "")).strip()
        ):
            return True
    return False


def _last_dialogue_turn(
    recent_dialogue: list[dict[str, Any]], *, speaker: str | None = None
) -> dict[str, Any] | None:
    for item in reversed(recent_dialogue):
        if not isinstance(item, dict):
            continue
        if speaker is None or str(item.get("speaker", "")) == speaker:
            return item
    return None


def resolve_conversation_context(
    decoded: dict[str, Any],
    *,
    actor_id: str,
    subject_id: str,
    recent_dialogue: list[dict[str, Any]],
    recent_decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Résout une dépendance conversationnelle dans l'espace causal de l'entité.

    Le décodeur indique qu'une phrase dépend du contexte mais ne reçoit jamais ce contexte. Cette
    fonction utilise ensuite le segment actif possédé par l'entité. Quand la cible est une ancienne
    prise de parole de l'entité, on privilégie son intention causale enregistrée plutôt que son texte.
    """
    relation = decoded.get("dialogue_relation", {})
    relation = dict(relation) if isinstance(relation, dict) else {}
    unresolved_refs = [
        {
            "type": str(item.get("type", "")),
            "resolved_to": str(item.get("resolved_to", "")),
            "confidence": float(item.get("confidence", 0.0) or 0.0),
        }
        for item in decoded.get("references", [])
        if isinstance(item, dict)
        and str(item.get("type", "")) in _CONTEXTUAL_REFERENCE_TYPES
        and (bool(item.get("ambiguous")) or not str(item.get("resolved_to", "")).strip())
    ]
    required = _context_required(decoded)
    result: dict[str, Any] = {
        "required": required,
        "status": "not_required" if not required else "unresolved",
        "dialogue_relation": relation,
        "unresolved_references": unresolved_refs,
        "active_turn_count": len(recent_dialogue),
        "active_decision_count": len(recent_decisions),
        "target": None,
    }
    if not required:
        return result
    if not recent_dialogue and not recent_decisions:
        result["status"] = "missing_active_context"
        return result

    target_turn = str(relation.get("target_turn", "unspecified"))
    if target_turn in {"previous_assistant", "recent_context", "unspecified"} and recent_decisions:
        previous = recent_decisions[-1]
        intent = previous.get("communicative_intent", {})
        if isinstance(intent, dict) and intent:
            result["target"] = {
                "kind": "previous_entity_intent",
                "speaker_id": subject_id,
                "completed_at": previous.get("completed_at"),
                "intent": compact_intent(intent, include_basis=True),
            }
            result["status"] = "resolved"
            return result

    desired_speaker = actor_id if target_turn == "previous_user" else None
    previous_turn = _last_dialogue_turn(recent_dialogue, speaker=desired_speaker)
    if previous_turn is not None:
        # Le texte reste dans le contexte interne de Nora. Il n'est pas destiné au codec sortant.
        result["target"] = {
            "kind": "previous_dialogue_turn",
            "speaker_id": str(previous_turn.get("speaker", "")),
            "occurred_at": previous_turn.get("occurred_at"),
            "text": str(previous_turn.get("text", "")),
        }
        result["status"] = "resolved"
        return result

    result["status"] = "partial"
    return result
