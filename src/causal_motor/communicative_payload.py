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


def evaluation_target(
    decoded: dict[str, Any], actor_id: str, *, entity_id: str, display_name: str
) -> str:
    """Résout la cible d'une évaluation depuis le frame sémantique uniquement."""
    _ = display_name
    for question in decoded.get("questions", []):
        if not isinstance(question, dict) or str(question.get("domain", "")) != "evaluation":
            continue
        aspect = str(question.get("aspect", "")).strip().casefold()
        if aspect in {"sender", "user", "interlocutor", "interlocuteur", actor_id.casefold()}:
            return actor_id
        if aspect in {"self", "assistant", "entity", "entite", "entité", entity_id.casefold()}:
            return "self"
        if aspect in {"previous_topic", "previous_turn", "previous_answer"}:
            return "previous_topic"
        target = str(question.get("target", "")).strip().casefold()
        if target in {"sender", "user", "interlocutor", "interlocuteur", actor_id.casefold()}:
            return actor_id
    relation = decoded.get("dialogue_relation", {})
    if isinstance(relation, dict) and str(relation.get("target_turn", "")) == "previous_assistant":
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
            return "social_contact"
        if thanks >= max(greeting, reaction, 0.35):
            return "acknowledge"
        if reaction >= 0.35:
            return "acknowledge"
        if decoded.get("questions"):
            return "explain" if intent_vector.get("explain", 0.0) > intent_vector.get("answer", 0.0) else "answer"
        return "acknowledge"
    if decoded.get("questions"):
        return "explain" if intent_vector.get("explain", 0.0) > intent_vector.get("answer", 0.0) else "answer"
    if intent_vector.get("social_contact", 0.0) >= 0.45:
        return "social_contact"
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


def _primary_speech_act(decoded: dict[str, Any]) -> str:
    acts = decoded.get("speech_acts", [])
    if not isinstance(acts, list) or not acts:
        return ""
    index = decoded.get("primary_act", 0)
    if not isinstance(index, int) or not 0 <= index < len(acts):
        index = 0
    item = acts[index]
    return str(item.get("type", "")) if isinstance(item, dict) else ""


def _requires_previous_intent(decoded: dict[str, Any]) -> bool:
    """Détermine si le sens courant dépend réellement du contenu du tour précédent.

    Être dans la même conversation ne suffit pas. Une nouvelle question explicite reste un nouveau
    sujet causal même si le décodeur la marque vaguement comme continuation. Une réaction sociale
    pure peut viser le tour précédent sans avoir besoin d'en réinjecter le contenu causal.
    """
    relation = decoded.get("dialogue_relation", {})
    relation = dict(relation) if isinstance(relation, dict) else {}
    relation_type = str(relation.get("type", ""))
    target_turn = str(relation.get("target_turn", "none"))
    if relation_type in {"correction", "clarification"} and target_turn == "previous_assistant":
        return True

    for reference in decoded.get("references", []):
        if not isinstance(reference, dict):
            continue
        if str(reference.get("type", "")) in {"pronoun", "demonstrative", "ellipsis"} and (
            bool(reference.get("ambiguous")) or not str(reference.get("resolved_to", "")).strip()
        ):
            return True

    for question in decoded.get("questions", []):
        if not isinstance(question, dict):
            continue
        domain = str(question.get("domain", ""))
        aspect = str(question.get("aspect", "")).casefold()
        if domain in {"other", "conversation", "answer_relevance"} and any(
            marker in aspect for marker in ("previous", "continu", "earlier", "prior")
        ):
            return True
        if domain == "motivation" and any(
            marker in aspect for marker in ("previous", "reason_for", "prior")
        ):
            return True
        if domain == "evaluation" and aspect in {"previous_topic", "previous_turn", "previous_answer"}:
            return True

    if _primary_speech_act(decoded) in {"social_reaction", "thanks", "greeting"}:
        return False
    return not decoded.get("questions") and relation_type == "follow_up" and target_turn == "previous_assistant"


def _context_resolution(
    decoded: dict[str, Any], recent_decisions: list[dict[str, Any]]
) -> dict[str, Any]:
    required = _requires_previous_intent(decoded)
    result: dict[str, Any] = {
        "required": required,
        "status": "not_required" if not required else "missing_active_context",
        "target": None,
    }
    if not required:
        return result
    if recent_decisions:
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
    """Construit une spécification d'expression sans produire de langage humain."""
    selected = _selected_sources(basis, selected_sources)
    context_resolution = _context_resolution(decoded, recent_decisions)
    relation = decoded.get("dialogue_relation", {})
    relation = dict(relation) if isinstance(relation, dict) else {}
    relation_type = str(relation.get("type", ""))
    if relation_type == "correction" or intent_vector.get("correct", 0.0) >= 0.45:
        relation_to_previous = "repair_previous_answer"
    elif context_resolution["required"]:
        relation_to_previous = "continue_previous_intent"
    else:
        relation_to_previous = "new_turn"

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
    topic = selected[0] if selected else (
        str(decoded.get("questions", [{}])[0].get("domain", ""))
        if decoded.get("questions") and isinstance(decoded.get("questions")[0], dict)
        else "conversation"
    )
    evaluation_state = basis.get("evaluation_state") if isinstance(basis.get("evaluation_state"), dict) else {}
    evaluation = None
    if "evaluation" in selected:
        target = str(evaluation_state.get("target", "")).strip()
        evaluation = {
            "target": target or evaluation_target(
                decoded,
                actor_id,
                entity_id=str((basis.get("identity") or {}).get("subject_id", "self")),
                display_name=str((basis.get("identity") or {}).get("display_name", "self")),
            )
        }

    targets = _response_targets(decoded, recent_decisions)
    targets["context_resolution"] = context_resolution
    return {
        "version": "2.0",
        "speech_act": speech_act,
        "topic": topic,
        "recipient": actor_id,
        "selected_sources": selected,
        "content_goals": content_goals,
        "response_targets": targets,
        "relation_to_previous_turn": relation_to_previous,
        "required_novelty": 0.0,
        "evaluation": evaluation,
        "constraints": {
            "preserve_causal_meaning": True,
        },
        "propositions": [],
        "forbidden_proposition_ids": [],
    }
