from __future__ import annotations

from typing import Any

from .output_intent import compact_output_intent_vector


def _text(value: Any, limit: int = 600) -> str:
    return " ".join(str(value or "").split())[:limit]


def compact_semantic_frame(decoded: dict[str, Any] | None) -> dict[str, Any]:
    """Vue sémantique bornée et non récursive d'un décodage linguistique.

    Suffisante pour comparer une intention à un énoncé ou expliquer une ancienne prise
    de parole, sans réinjecter le contexte complet qui a servi à produire le décodage.
    """
    decoded = decoded if isinstance(decoded, dict) else {}

    def limited_dict_list(name: str, limit: int) -> list[dict[str, Any]]:
        values = decoded.get(name, [])
        if not isinstance(values, list):
            return []
        result: list[dict[str, Any]] = []
        for item in values[:limit]:
            if not isinstance(item, dict):
                continue
            clean: dict[str, Any] = {}
            for key, value in item.items():
                if key in {"surface", "text", "object", "target", "aspect", "domain", "type", "subtype", "predicate", "subject", "state", "source", "temporal_scope", "answer_form", "style", "action", "entity"}:
                    clean[key] = _text(value, 240)
                elif key in {"polarity", "explicit", "ambiguous"}:
                    clean[key] = bool(value)
                elif key in {"confidence", "certainty"}:
                    try:
                        clean[key] = round(float(value), 6)
                    except (TypeError, ValueError):
                        pass
                elif key == "filters" and isinstance(value, list):
                    clean[key] = [_text(v, 160) for v in value[:6]]
            result.append(clean)
        return result

    relation = decoded.get("dialogue_relation", {})
    if not isinstance(relation, dict):
        relation = {}

    pragmatics = decoded.get("pragmatics", {})
    if not isinstance(pragmatics, dict):
        pragmatics = {}
    compact_pragmatics: dict[str, float] = {}
    for key, value in pragmatics.items():
        try:
            compact_pragmatics[str(key)] = round(float(value), 6)
        except (TypeError, ValueError):
            continue

    return {
        "primary_act": int(decoded.get("primary_act", 0)) if isinstance(decoded.get("primary_act", 0), int) else 0,
        "speech_acts": limited_dict_list("speech_acts", 4),
        "topics": [_text(v, 160) for v in decoded.get("topics", [])[:8]] if isinstance(decoded.get("topics"), list) else [],
        "questions": limited_dict_list("questions", 4),
        "requests": limited_dict_list("requests", 4),
        "propositions": limited_dict_list("propositions", 8),
        "expressed_states": limited_dict_list("expressed_states", 6),
        "dialogue_relation": {
            "type": _text(relation.get("type"), 120),
            "target_turn": _text(relation.get("target_turn"), 120),
        },
        "pragmatics": compact_pragmatics,
        "literal_summary": _text(decoded.get("literal_summary"), 600),
        "decoder_confidence": round(float(decoded.get("decoder_confidence", 0.0) or 0.0), 6),
    }


def compact_answer_basis(basis: dict[str, Any] | None) -> dict[str, Any]:
    """Réduit les sources internes à une forme bornée utilisable pour la verbalisation."""
    basis = basis if isinstance(basis, dict) else {}
    out: dict[str, Any] = {}

    for key, value in basis.items():
        if key == "current_stimulus":
            continue
        if key in {"current_state", "capabilities", "relationship", "understanding", "desire_state", "evaluation_state", "identity", "self_model", "external_knowledge", "action_result"}:
            out[key] = _compact_generic(value, depth=0)
        elif key == "active_goals" and isinstance(value, list):
            out[key] = [_compact_generic(item, depth=0) for item in value[:8]]
        elif key == "memory" and isinstance(value, dict):
            memories = value.get("persistent_memories", []) if isinstance(value.get("persistent_memories"), list) else []
            history = value.get("channel_history", []) if isinstance(value.get("channel_history"), list) else []
            out[key] = {
                "persistent_memories": [_compact_memory(item) for item in memories[:6]],
                "channel_history": [_compact_dialogue(item) for item in history[-8:]],
            }
        elif key == "recent_activity" and isinstance(value, dict):
            dialogue = value.get("dialogue", []) if isinstance(value.get("dialogue"), list) else []
            decisions = value.get("own_recent_decisions", []) if isinstance(value.get("own_recent_decisions"), list) else []
            out[key] = {
                "dialogue": [_compact_dialogue(item) for item in dialogue[-4:]],
                "own_recent_decisions": [compact_decision_record(item, include_intent_basis=False) for item in decisions[-2:]],
            }
        elif key == "recent_behavior" and isinstance(value, dict):
            dialogue = value.get("dialogue", []) if isinstance(value.get("dialogue"), list) else []
            decisions = value.get("own_recent_decisions", []) if isinstance(value.get("own_recent_decisions"), list) else []
            out[key] = {
                "dialogue": [_compact_dialogue(item) for item in dialogue[-4:]],
                "own_recent_decisions": [compact_decision_record(item, include_intent_basis=False) for item in decisions[-2:]],
            }
        elif key in {"previous_motivation", "output_origin"}:
            out[key] = compact_decision_record(value if isinstance(value, dict) else {}, include_intent_basis=False)
        elif key == "original_internal_intent":
            out[key] = compact_intent(value if isinstance(value, dict) else {}, include_basis=True)
        elif key == "self_decoded_previous_utterance":
            out[key] = compact_semantic_frame(value if isinstance(value, dict) else {})
        elif key == "previous_spoken_text":
            out[key] = _text(value, 1200)
        elif key == "expression_alignment":
            out[key] = _compact_generic(value, depth=0)
        else:
            out[key] = _compact_generic(value, depth=0)
    return out


def compact_intent(intent: dict[str, Any] | None, *, include_basis: bool = True) -> dict[str, Any]:
    intent = intent if isinstance(intent, dict) else {}
    plan = intent.get("speech_plan", {}) if isinstance(intent.get("speech_plan"), dict) else {}
    selected = intent.get("selected_intention", {}) if isinstance(intent.get("selected_intention"), dict) else {}
    vector = intent.get("intent_vector", {}) if isinstance(intent.get("intent_vector"), dict) else {}
    provenance = intent.get("expression_provenance", {}) if isinstance(intent.get("expression_provenance"), dict) else {}
    grounding = intent.get("grounding", {}) if isinstance(intent.get("grounding"), dict) else {}
    payload = intent.get("communicative_payload", {}) if isinstance(intent.get("communicative_payload"), dict) else {}

    propositions: list[dict[str, Any]] = []
    for item in payload.get("propositions", [])[:6] if isinstance(payload.get("propositions"), list) else []:
        if not isinstance(item, dict):
            continue
        propositions.append({
            "id": _text(item.get("id"), 100),
            "source": _text(item.get("source"), 100),
            "content": _text(item.get("content"), 1000),
            "confidence": round(float(item.get("confidence", 0.0) or 0.0), 6),
            "anchors": [_text(value, 100) for value in item.get("anchors", [])[:8]] if isinstance(item.get("anchors"), list) else [],
            "required": bool(item.get("required", True)),
        })

    result: dict[str, Any] = {
        "authority": _text(intent.get("authority"), 120),
        "decision_origin": _text(intent.get("decision_origin"), 120),
        "selected_intention": {
            "kind": _text(selected.get("kind"), 100),
            "utility": round(float(selected.get("utility", 0.0) or 0.0), 6),
            "reason": _text(selected.get("reason"), 500),
        },
        "intent_vector": {
            str(key): round(float(value), 6)
            for key, value in vector.items()
            if isinstance(value, (int, float))
        },
        "parametric_intent": compact_output_intent_vector(intent.get("parametric_intent", {}), limit=20),
        "recipient": _text(intent.get("recipient"), 120),
        "semantic_focus": [_text(v, 120) for v in intent.get("semantic_focus", [])[:8]] if isinstance(intent.get("semantic_focus"), list) else [],
        "communicative_payload": {
            "version": _text(payload.get("version"), 40),
            "speech_act": _text(payload.get("speech_act"), 100),
            "topic": _text(payload.get("topic"), 120),
            "selected_sources": [_text(value, 100) for value in payload.get("selected_sources", [])[:6]] if isinstance(payload.get("selected_sources"), list) else [],
            "propositions": propositions,
            "evaluation": _compact_generic(payload.get("evaluation"), depth=0),
            "relation_to_previous_turn": _text(payload.get("relation_to_previous_turn"), 120),
            "required_novelty": round(float(payload.get("required_novelty", 0.0) or 0.0), 6),
            "previous_output_text": _text(payload.get("previous_output_text"), 1200),
            "forbidden_proposition_ids": [_text(value, 100) for value in payload.get("forbidden_proposition_ids", [])[:24]] if isinstance(payload.get("forbidden_proposition_ids"), list) else [],
            "fallback_text": _text(payload.get("fallback_text"), 4000),
        } if payload else {},
        "speech_plan": {
            "act": _text(plan.get("act"), 120),
            "response_relation": _text(plan.get("response_relation"), 160),
            "semantic_focus": [_text(v, 120) for v in plan.get("semantic_focus", [])[:8]] if isinstance(plan.get("semantic_focus"), list) else [],
            "required_meanings": [_text(v, 300) for v in plan.get("required_meanings", [])[:8]] if isinstance(plan.get("required_meanings"), list) else [],
            "conversation_moves": _compact_generic(plan.get("conversation_moves", {}), depth=0),
            "answer_scope": _compact_generic(plan.get("answer_scope", {}), depth=0),
            "length": _text(plan.get("length"), 80),
        },
        "expression_provenance": _compact_generic(provenance, depth=0),
    }
    if include_basis:
        original_context = grounding.get("context_only", {}) if isinstance(grounding.get("context_only"), dict) else {}
        recent_dialogue = original_context.get("recent_dialogue", []) if isinstance(original_context.get("recent_dialogue"), list) else []
        raw_basis = grounding.get("answer_basis", {}) if isinstance(grounding.get("answer_basis"), dict) else {}
        result["grounding"] = {
            "answer_basis": compact_answer_basis(raw_basis),
            "context_only": {
                "recent_dialogue": [_compact_dialogue(item) for item in recent_dialogue[-4:]],
            },
        }
        # Le stimulus courant est de l'évidence conversationnelle, pas une source interne.
        # On le conserve donc séparément du grounding factuel. Cette trace est essentielle
        # pour qu'une réaction sociale et une éventuelle auto-correction restent attachées
        # au message auquel elles répondent.
        if isinstance(raw_basis.get("current_stimulus"), dict):
            result["stimulus_semantics"] = compact_semantic_frame(raw_basis["current_stimulus"])
    return result


def compact_decision_record(item: dict[str, Any] | None, *, include_intent_basis: bool = True) -> dict[str, Any]:
    item = item if isinstance(item, dict) else {}
    perception = item.get("self_perception", {}) if isinstance(item.get("self_perception"), dict) else {}
    alignment = perception.get("expression_alignment", {}) if isinstance(perception.get("expression_alignment"), dict) else {}
    return {
        "communicative_intent": compact_intent(item.get("communicative_intent", {}), include_basis=include_intent_basis),
        "spoken_text": _text(item.get("spoken_text") or item.get("text"), 1200),
        "self_perception": {
            "spoken_text": _text(perception.get("spoken_text"), 1200),
            "self_decoded": compact_semantic_frame(perception.get("self_decoded", {})),
            "expression_alignment": _compact_generic(alignment, depth=0),
        } if perception else {},
        "completed_at": _text(item.get("completed_at"), 80),
    }


def compact_for_encode(intent: dict[str, Any] | None) -> dict[str, Any]:
    """Paquet minimal autorisé à traverser la frontière entité → encodeur linguistique."""
    intent = intent if isinstance(intent, dict) else {}
    result = compact_intent(intent, include_basis=True)
    result.setdefault("grounding", {"answer_basis": {}, "context_only": {}})
    result["grounding"]["context_only"] = {}

    raw_payload = intent.get("communicative_payload", {}) if isinstance(intent.get("communicative_payload"), dict) else {}
    payload_act = str(raw_payload.get("speech_act", ""))
    payload_has_propositions = bool(raw_payload.get("propositions"))
    if raw_payload and (payload_has_propositions or payload_act in {"acknowledge", "social_contact", "initiate_contact", "perform_style"}):
        result["grounding"]["answer_basis"] = {}
        result["grounding"]["selected_source_keys"] = [
            _text(value, 100) for value in raw_payload.get("selected_sources", [])[:6]
        ] if isinstance(raw_payload.get("selected_sources"), list) else []

    vector = intent.get("intent_vector", {}) if isinstance(intent.get("intent_vector"), dict) else {}
    needs_stimulus = (
        max(
            float(vector.get("creative", 0.0) or 0.0),
            float(vector.get("clarify", 0.0) or 0.0),
            float(vector.get("ask", 0.0) or 0.0),
            float(vector.get("correct", 0.0) or 0.0),
            float(vector.get("acknowledge", 0.0) or 0.0),
            float(vector.get("social_contact", 0.0) or 0.0),
        ) >= 0.35
        or payload_act in {"acknowledge", "social_contact", "self_correct"}
    )
    grounding = intent.get("grounding", {}) if isinstance(intent.get("grounding"), dict) else {}
    raw_basis = grounding.get("answer_basis", {}) if isinstance(grounding.get("answer_basis"), dict) else {}
    if needs_stimulus and isinstance(raw_basis.get("current_stimulus"), dict):
        result["stimulus_semantics"] = compact_semantic_frame(raw_basis["current_stimulus"])

    style = intent.get("style", {}) if isinstance(intent.get("style"), dict) else {}
    result["style"] = _compact_generic(style, depth=0)
    performance = intent.get("performance", {}) if isinstance(intent.get("performance"), dict) else {}
    result["performance"] = _compact_generic(performance, depth=0)
    return result


def _compact_dialogue(item: Any) -> dict[str, Any]:
    if not isinstance(item, dict):
        return {"text": _text(item, 700)}
    return {
        "speaker": _text(item.get("speaker"), 100),
        "text": _text(item.get("text"), 700),
        "occurred_at": _text(item.get("occurred_at"), 80),
    }


def _compact_memory(item: Any) -> dict[str, Any]:
    if not isinstance(item, dict):
        return {"content": _text(item, 700)}
    result = {
        "kind": _text(item.get("kind"), 100),
        "content": _text(item.get("content"), 900),
    }
    for key in ("salience", "valence", "confidence"):
        if key in item:
            try:
                result[key] = round(float(item[key]), 6)
            except (TypeError, ValueError):
                pass
    return result


def _compact_generic(value: Any, *, depth: int) -> Any:
    if depth >= 3:
        if isinstance(value, (dict, list)):
            return "[compact]"
        return _text(value, 300)
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in list(value.items())[:24]:
            if key in {"communicative_intent", "self_perception", "self_decoded", "own_recent_decisions"}:
                continue
            result[str(key)] = _compact_generic(item, depth=depth + 1)
        return result
    if isinstance(value, list):
        return [_compact_generic(item, depth=depth + 1) for item in value[:12]]
    if isinstance(value, str):
        return _text(value, 900)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (int, bool)) or value is None:
        return value
    return _text(value, 500)
