from __future__ import annotations

from typing import Any

from codec_protocol.compact import compact_intent
from codec_protocol.parametric import axis


_SOURCE_BASIS_KEYS = {
    "current_state": "current_state",
    "capabilities": "capabilities",
    "relationship": "relationship",
    "goals": "active_goals",
    "memory": "memory",
    "recent_activity": "recent_activity",
    "understanding": "understanding",
    "recent_behavior": "recent_behavior",
    "motivation": "previous_motivation",
    "desire": "desire_state",
    "output_origin": "output_origin",
    "evaluation": "evaluation_state",
    "identity": "identity",
    "self_model": "self_model",
    "external_knowledge": "external_knowledge",
    "action_result": "action_result",
}
_CONTEXTUAL_RELATIONS = {"continuation", "follow_up", "reaction", "correction", "clarification"}


def evaluation_target(
    decoded: dict[str, Any], actor_id: str, *, entity_id: str, display_name: str
) -> str:
    """Résout la cible d'une évaluation depuis le frame sémantique uniquement."""
    _ = display_name
    for question in decoded.get("questions", []):
        if not isinstance(question, dict) or str(question.get("domain", "")) != "evaluation":
            continue
        target = str(question.get("target", "")).strip().casefold()
        if target in {"sender", "user", "interlocutor", "interlocuteur", actor_id.casefold()}:
            return actor_id
        if target in {"assistant", "self", "entity", "entite", "entité", entity_id.casefold()}:
            return "self"
    relation = decoded.get("dialogue_relation", {})
    if isinstance(relation, dict) and str(relation.get("target_turn", "")) in {
        "previous_assistant", "recent_context",
    }:
        return "previous_topic"
    self_ref = axis(decoded, "intent.self_reference")
    other_ref = axis(decoded, "intent.other_reference")
    if other_ref >= max(0.45, self_ref + 0.08):
        return actor_id
    if self_ref >= 0.62:
        return "self"
    return "unspecified"


def _selected_sources(basis: dict[str, Any], candidates: list[str]) -> list[str]:
    result: list[str] = []
    for source in candidates:
        source = str(source)
        key = _SOURCE_BASIS_KEYS.get(source)
        if key and key in basis and source not in result:
            result.append(source)
    if "action_result" in basis and "action_result" not in result:
        result.append("action_result")
    return result


def choose_speech_act(
    decoded: dict[str, Any],
    intent_vector: dict[str, float],
    action_kind: str,
    basis: dict[str, Any],
    performance: bool,
) -> str:
    """Choisit une catégorie communicative, jamais une formulation humaine."""
    if action_kind == "clarify" or intent_vector.get("clarify", 0.0) >= 0.5:
        return "clarify"
    if performance:
        return "perform_style"
    if intent_vector.get("creative", 0.0) >= 0.5:
        return "perform_creative_request"
    if "action_result" in basis:
        return "report_action_result"
    if intent_vector.get("correct", 0.0) >= 0.55:
        return "correct"

    greeting = axis(decoded, "act.greeting")
    reaction = max(axis(decoded, "act.social_reaction"), axis(decoded, "dialogue.reaction"))
    thanks = axis(decoded, "act.thanks")
    if action_kind == "acknowledge" or intent_vector.get("acknowledge", 0.0) >= 0.4:
        if greeting >= max(reaction, thanks, 0.35):
            return "greet"
        if thanks >= max(greeting, reaction, 0.35):
            return "respond_to_thanks"
        if reaction >= 0.35:
            return "social_reaction"
        if decoded.get("questions"):
            return "explain" if intent_vector.get("explain", 0.0) > intent_vector.get("answer", 0.0) else "answer"
        return "acknowledge"
    if decoded.get("questions"):
        return "explain" if intent_vector.get("explain", 0.0) > intent_vector.get("answer", 0.0) else "answer"
    if intent_vector.get("social_contact", 0.0) >= 0.45:
        return "social_reaction"
    return "communicate"


def _surface_free_intent(intent: dict[str, Any]) -> dict[str, Any]:
    compact = compact_intent(intent, include_basis=True)
    grounding = compact.get("grounding")
    if isinstance(grounding, dict):
        grounding["context_only"] = {}
    payload = compact.get("communicative_payload")
    if isinstance(payload, dict):
        payload.pop("propositions", None)
        payload.pop("fallback_text", None)
        payload.pop("previous_output_text", None)
    return compact


def _context_resolution(
    decoded: dict[str, Any], recent_decisions: list[dict[str, Any]]
) -> dict[str, Any]:
    relation = decoded.get("dialogue_relation", {})
    relation = dict(relation) if isinstance(relation, dict) else {}
    relation_type = str(relation.get("type", ""))
    target_turn = str(relation.get("target_turn", "none"))
    required = relation_type in _CONTEXTUAL_RELATIONS or target_turn in {
        "previous_assistant", "recent_context",
    }
    result: dict[str, Any] = {
        "required": required,
        "status": "not_required" if not required else "missing_active_context",
        "target": None,
    }
    if not required:
        return result
    if target_turn in {"previous_assistant", "recent_context", "unspecified"} and recent_decisions:
        previous = recent_decisions[-1]
        intent = previous.get("communicative_intent", {})
        if isinstance(intent, dict) and intent:
            result["status"] = "resolved"
            result["target"] = {
                "kind": "previous_entity_intent",
                "completed_at": previous.get("completed_at"),
                "intent": _surface_free_intent(intent),
            }
    return result


def _response_targets(
    decoded: dict[str, Any], recent_decisions: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "questions": [
            {
                key: item.get(key)
                for key in (
                    "type", "target", "domain", "aspect", "temporal_scope", "answer_form", "filters", "confidence"
                )
                if key in item
            }
            for item in decoded.get("questions", [])
            if isinstance(item, dict)
        ],
        "requests": [
            {
                key: item.get(key)
                for key in ("action", "target", "style", "explicit", "confidence")
                if key in item
            }
            for item in decoded.get("requests", [])
            if isinstance(item, dict)
        ],
        "speech_acts": [
            {
                key: item.get(key)
                for key in ("type", "subtype", "target", "strength", "confidence")
                if key in item
            }
            for item in decoded.get("speech_acts", [])
            if isinstance(item, dict)
        ],
        "dialogue_relation": dict(decoded.get("dialogue_relation", {}))
        if isinstance(decoded.get("dialogue_relation"), dict)
        else {},
        "context_resolution": _context_resolution(decoded, recent_decisions),
    }


def build_communicative_payload(
    *,
    actor_id: str,
    decoded: dict[str, Any],
    action_kind: str,
    intent_vector: dict[str, float],
    basis: dict[str, Any],
    selected_sources: list[str],
    recent_decisions: list[dict[str, Any]],
    performance: bool,
) -> dict[str, Any]:
    """Construit une spécification d'expression sans produire de langage humain.

    Le nom ``communicative_payload`` est conservé provisoirement pour compatibilité interne. Son
    contenu n'est plus un brouillon de réponse : aucune proposition française, aucun fallback et
    aucune ancienne phrase ne sont générés ici.
    """
    selected = _selected_sources(basis, selected_sources)
    relation = decoded.get("dialogue_relation", {})
    relation = dict(relation) if isinstance(relation, dict) else {}
    relation_type = str(relation.get("type", ""))
    target_turn = str(relation.get("target_turn", "none"))
    contextual = bool(recent_decisions) and (
        relation_type in _CONTEXTUAL_RELATIONS
        or target_turn in {"previous_assistant", "recent_context"}
    )
    if relation_type == "correction" or intent_vector.get("correct", 0.0) >= 0.45:
        relation_to_previous = "repair_previous_answer"
    elif contextual:
        relation_to_previous = "continue_active_context"
    else:
        relation_to_previous = "current_turn"

    speech_act = choose_speech_act(decoded, intent_vector, action_kind, basis, performance)
    content_goals = [
        {
            "source": source,
            "priority": round(float(intent_vector.get(f"content_{source}", 0.0) or 0.0), 6),
            "basis_key": _SOURCE_BASIS_KEYS[source],
        }
        for source in selected
        if source in _SOURCE_BASIS_KEYS
    ]
    return {
        "version": "2.0",
        "speech_act": speech_act,
        "recipient": actor_id,
        "selected_sources": selected,
        "content_goals": content_goals,
        "response_targets": _response_targets(decoded, recent_decisions),
        "relation_to_previous_turn": relation_to_previous,
        "required_novelty": 0.72 if contextual else 0.25,
        "evaluation": {
            "target": evaluation_target(
                decoded,
                actor_id,
                entity_id=str((basis.get("identity") or {}).get("subject_id", "self")),
                display_name=str((basis.get("identity") or {}).get("display_name", "self")),
            )
        }
        if "evaluation" in selected
        else None,
        "constraints": {
            "ground_only_in_selected_sources": True,
            "do_not_invent_facts_preferences_memories_or_relationships": True,
            "do_not_recite_internal_variable_names": True,
            "do_not_copy_interlocutor_as_own_statement": True,
        },
        "propositions": [],
        "forbidden_proposition_ids": [],
    }
