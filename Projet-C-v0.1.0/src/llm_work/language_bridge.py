from __future__ import annotations

import re
import unicodedata
from typing import Any


def _normalized(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _question_semantics(frame: dict[str, Any]) -> str:
    stimulus = frame.get("stimulus_semantics", {}) if isinstance(frame.get("stimulus_semantics"), dict) else {}
    parts: list[str] = []
    for question in stimulus.get("questions", []) if isinstance(stimulus.get("questions"), list) else []:
        if not isinstance(question, dict):
            continue
        for key in ("type", "domain", "aspect", "answer_form", "target"):
            if question.get(key) is not None:
                parts.append(str(question[key]))
        if isinstance(question.get("filters"), list):
            parts.extend(str(value) for value in question["filters"])
    parts.extend(str(value) for value in stimulus.get("topics", []) if str(value).strip())
    return _normalized(" ".join(parts))


def _stimulus_act(frame: dict[str, Any]) -> str:
    stimulus = frame.get("stimulus_semantics", {}) if isinstance(frame.get("stimulus_semantics"), dict) else {}
    acts = stimulus.get("speech_acts", []) if isinstance(stimulus.get("speech_acts"), list) else []
    if not acts:
        return "other"
    index = stimulus.get("primary_act", 0)
    if not isinstance(index, int) or not 0 <= index < len(acts):
        index = 0
    item = acts[index] if isinstance(acts[index], dict) else {}
    return str(item.get("type", "other"))


def _state_value(state: dict[str, Any], *names: str, default: str = "unknown") -> str:
    for name in names:
        value = state.get(name)
        if value is not None and str(value).strip():
            return str(value)
    return default


def _energy_level(value: Any) -> str:
    normalized = _normalized(value)
    return {
        "low": "low",
        "calm": "moderate",
        "active": "high",
        "intense": "very_high",
        "moderate": "moderate",
        "high": "high",
        "very high": "very_high",
        "very_high": "very_high",
    }.get(normalized, str(value or "moderate"))


def _current_state_brief(frame: dict[str, Any]) -> dict[str, Any]:
    basis = frame.get("state_basis", {}) if isinstance(frame.get("state_basis"), dict) else {}
    state = basis.get("current_state", {}) if isinstance(basis.get("current_state"), dict) else {}
    semantics = _question_semantics(frame)

    dimension_markers = {
        "tension": ("tension", "stress"),
        "activation": ("activation", "energie", "energy", "arousal"),
        "interest": ("interet", "interest"),
        "engagement": ("engagement",),
        "mood": ("humeur", "mood", "valence"),
    }
    requested_dimension = next(
        (
            dimension
            for dimension, markers in dimension_markers.items()
            if any(marker in semantics for marker in markers)
        ),
        None,
    )

    if requested_dimension:
        value = _state_value(
            state,
            requested_dimension,
            "valence" if requested_dimension == "mood" else requested_dimension,
        )
        if requested_dimension == "activation":
            value = _energy_level(value)
        return {
            "meaning": "state_dimension_answer",
            "dimension": requested_dimension,
            "value": value,
            "granularity": "direct",
            "max_details": 1,
        }

    mood = _state_value(state, "mood", "valence", default="neutral")
    activation = _energy_level(_state_value(state, "activation", "arousal", default="moderate"))
    tension = _state_value(state, "tension", default="moderate")
    caveats: list[dict[str, str]] = []
    if _normalized(tension) in {"high", "very high", "very_high", "eleve", "elevee", "tres eleve", "tres elevee"}:
        caveats.append({"dimension": "tension", "value": tension})

    return {
        "meaning": "wellbeing_summary",
        "overall": mood,
        "energy_level": activation,
        "notable_caveats": caveats,
        "granularity": "casual",
        "max_details": 1,
        "do_not_enumerate_all_state_dimensions": True,
    }


def _desire_brief(frame: dict[str, Any]) -> dict[str, Any]:
    basis = frame.get("state_basis", {}) if isinstance(frame.get("state_basis"), dict) else {}
    desire = basis.get("desire_state", {}) if isinstance(basis.get("desire_state"), dict) else {}
    tendencies = desire.get("behavioral_tendencies", {}) if isinstance(desire.get("behavioral_tendencies"), dict) else {}
    semantics = _question_semantics(frame)

    preference = any(marker in semantics for marker in (
        "preference", "prefer", "liking", "taste", "gout", "aimer", "appreciation", "apprecier"
    ))
    together = any(marker in semantics for marker in (
        "willingness", "situational willingness", "together", "ensemble", "shared activity", "with sender",
        "with user", "with interlocutor", "faire", "activite partagee",
    ))

    if preference:
        return {
            "meaning": "preference_answer",
            "status": "not_established",
            "granularity": "casual",
            "max_details": 1,
        }

    if together:
        openness = _normalized(tendencies.get("openness_to_contact", "moderate"))
        playfulness = _normalized(tendencies.get("playfulness", "moderate"))
        if openness in {"high", "very high", "very_high"}:
            stance = "open"
        elif openness == "low":
            stance = "reluctant"
        else:
            stance = "conditional"
        return {
            "meaning": "situational_willingness",
            "stance": stance,
            "condition": "activity_unspecified",
            "social_coloring": "playful" if playfulness in {"high", "very high", "very_high"} else "neutral",
            "granularity": "casual",
            "max_details": 1,
            "natural_followup_question_allowed": True,
        }

    goals = desire.get("active_goals", []) if isinstance(desire.get("active_goals"), list) else []
    dominant = next(
        (str(item.get("title")) for item in goals if isinstance(item, dict) and item.get("title")),
        None,
    )
    return {
        "meaning": "current_goal_orientation",
        "dominant_goal": dominant,
        "granularity": "concise",
        "max_details": 1,
    }


def _social_response_brief(frame: dict[str, Any]) -> dict[str, Any]:
    act = _stimulus_act(frame)
    if act == "greeting":
        response_to = "greeting"
    elif act == "thanks":
        response_to = "thanks"
    elif act == "social_reaction":
        response_to = "social_reaction"
    elif act == "farewell":
        response_to = "farewell"
    else:
        response_to = "current_utterance"
    return {
        "meaning": "social_response",
        "response_to": response_to,
        "granularity": "casual",
        "max_details": 1,
        "greeting_allowed": response_to == "greeting",
        "do_not_echo_stimulus_as_own_statement": True,
        "do_not_invent_factual_content": True,
    }


def _frame_from_compact_intent(intent: dict[str, Any]) -> dict[str, Any]:
    grounding = intent.get("grounding", {}) if isinstance(intent.get("grounding"), dict) else {}
    basis = grounding.get("answer_basis", {}) if isinstance(grounding.get("answer_basis"), dict) else {}
    payload = intent.get("communicative_payload", {}) if isinstance(intent.get("communicative_payload"), dict) else {}
    return {
        "kind": "communicative_intent",
        "authority": intent.get("authority", "causal_core"),
        "decision_origin": intent.get("decision_origin", ""),
        "recipient": intent.get("recipient", ""),
        "selected_intention": intent.get("selected_intention", {}),
        "intent_vector": intent.get("intent_vector", {}),
        "parametric_intent": intent.get("parametric_intent", {}),
        "semantic_focus": intent.get("semantic_focus", []),
        "speech_plan": intent.get("speech_plan", {}),
        "selected_sources": payload.get("selected_sources", []),
        "state_basis": basis,
        "stimulus_semantics": intent.get("stimulus_semantics", {}),
        "validation": {},
        "style": intent.get("style", {}),
        "surface_context": {
            "previous_output_text": payload.get("previous_output_text", ""),
            "relation_to_previous_turn": payload.get("relation_to_previous_turn", "new_turn"),
            "required_novelty": payload.get("required_novelty", 0.0),
        },
    }


def _generic_content(frame: dict[str, Any]) -> dict[str, Any]:
    basis = frame.get("state_basis", {}) if isinstance(frame.get("state_basis"), dict) else {}
    selected = frame.get("selected_sources", []) if isinstance(frame.get("selected_sources"), list) else []
    return {
        "meaning": "grounded_answer",
        "selected_sources": selected,
        "facts": {key: basis.get(key) for key in selected if key in basis},
        "granularity": "concise",
        "max_details": 2,
    }


def _content_from_frame(frame: dict[str, Any], *, depth: int = 0) -> dict[str, Any]:
    selected_sources = [str(value) for value in frame.get("selected_sources", [])]
    decision_origin = str(frame.get("decision_origin", ""))
    if decision_origin == "self_perception" or "self_perception" in selected_sources:
        basis = frame.get("state_basis", {}) if isinstance(frame.get("state_basis"), dict) else {}
        original = basis.get("original_internal_intent", {}) if isinstance(basis.get("original_internal_intent"), dict) else {}
        target = _generic_content(frame)
        if original and depth < 3:
            target = _content_from_frame(_frame_from_compact_intent(original), depth=depth + 1)
        return {
            "meaning": "self_correction",
            "target_content": target,
            "previous_spoken_text": str(basis.get("previous_spoken_text", ""))[:1200],
            "expression_alignment": basis.get("expression_alignment", {}),
            "granularity": "casual",
            "max_details": int(target.get("max_details", 1) or 1) if isinstance(target, dict) else 1,
            "must_change_surface_if_previous_was_misaligned": True,
            "must_preserve_original_intention": True,
        }
    if "current_state" in selected_sources:
        return _current_state_brief(frame)
    if "desire" in selected_sources:
        return _desire_brief(frame)

    selected = frame.get("selected_intention", {}) if isinstance(frame.get("selected_intention"), dict) else {}
    vector = frame.get("intent_vector", {}) if isinstance(frame.get("intent_vector"), dict) else {}
    if (
        str(selected.get("kind", "")) == "acknowledge"
        or float(vector.get("acknowledge", 0.0) or 0.0) >= 0.35
        or float(vector.get("social_contact", 0.0) or 0.0) >= 0.55
    ):
        return _social_response_brief(frame)
    return _generic_content(frame)


def language_brief_from_causal_frame(frame: dict[str, Any]) -> dict[str, Any]:
    """Transforme le causal en intention linguistique, à l'intérieur de llm_work.

    Cette fonction ne prend aucune décision comportementale : elle compresse seulement une
    direction causale déjà choisie en contraintes de sens adaptées à un encodeur de langage.
    Les variables internes servent à déterminer le sens à exprimer ; elles ne deviennent jamais
    automatiquement une liste de variables à réciter.
    """
    if not isinstance(frame, dict) or frame.get("kind") != "communicative_intent":
        raise ValueError("causal_frame encode invalide.")

    plan = frame.get("speech_plan", {}) if isinstance(frame.get("speech_plan"), dict) else {}
    surface = frame.get("surface_context", {}) if isinstance(frame.get("surface_context"), dict) else {}
    return {
        "speaker_intention": {
            "decision_origin": str(frame.get("decision_origin", "")),
            "act": str(plan.get("act", "communicate")),
            "response_relation": str(plan.get("response_relation", "")),
            "semantic_focus": list(frame.get("semantic_focus", []))[:8],
            "intent_vector": dict(frame.get("intent_vector", {})),
            "parametric_intent": frame.get("parametric_intent", {}),
            "source_message_id": str(frame.get("source_message_id", "")),
        },
        "content": _content_from_frame(frame),
        "stimulus_semantics": frame.get("stimulus_semantics", {}),
        "style": frame.get("style", {}),
        "surface_context": {
            "previous_output_text": str(surface.get("previous_output_text", ""))[:1200],
            "relation_to_previous_turn": str(surface.get("relation_to_previous_turn", "new_turn")),
            "required_novelty": float(surface.get("required_novelty", 0.0) or 0.0),
        },
        "validation": frame.get("validation", {}),
    }
