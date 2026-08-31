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


def _state_value(state: dict[str, Any], *names: str, default: str = "unknown") -> str:
    for name in names:
        value = state.get(name)
        if value is not None and str(value).strip():
            return str(value)
    return default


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
        return {
            "meaning": "state_dimension_answer",
            "dimension": requested_dimension,
            "value": value,
            "granularity": "direct",
            "max_details": 1,
        }

    mood = _state_value(state, "mood", "valence", default="neutral")
    activation = _state_value(state, "activation", "arousal", default="moderate")
    tension = _state_value(state, "tension", default="moderate")
    caveats: list[dict[str, str]] = []
    if _normalized(tension) in {"high", "very high", "eleve", "elevee", "tres eleve", "tres elevee"}:
        caveats.append({"dimension": "tension", "value": tension})

    return {
        "meaning": "wellbeing_summary",
        "overall": mood,
        "energy": activation,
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
        "willingness", "together", "ensemble", "shared activity", "with sender",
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
        if openness in {"high", "very high"}:
            stance = "open"
        elif openness == "low":
            stance = "reluctant"
        else:
            stance = "conditional"
        return {
            "meaning": "situational_willingness",
            "stance": stance,
            "condition": "activity_unspecified",
            "social_coloring": "playful" if playfulness in {"high", "very high"} else "neutral",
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


def language_brief_from_causal_frame(frame: dict[str, Any]) -> dict[str, Any]:
    """Transforme le causal en intention linguistique, à l'intérieur de llm_work.

    Cette fonction ne prend aucune décision comportementale : elle compresse seulement une
    direction causale déjà choisie en contraintes de sens adaptées à un encodeur de langage.
    Les variables internes servent à déterminer le sens à exprimer ; elles ne deviennent jamais
    automatiquement une liste de variables à réciter.
    """
    if not isinstance(frame, dict) or frame.get("kind") != "communicative_intent":
        raise ValueError("causal_frame encode invalide.")

    selected_sources = [str(value) for value in frame.get("selected_sources", [])]
    if "current_state" in selected_sources:
        content = _current_state_brief(frame)
    elif "desire" in selected_sources:
        content = _desire_brief(frame)
    else:
        content = _generic_content(frame)

    plan = frame.get("speech_plan", {}) if isinstance(frame.get("speech_plan"), dict) else {}
    surface = frame.get("surface_context", {}) if isinstance(frame.get("surface_context"), dict) else {}
    return {
        "speaker_intention": {
            "act": str(plan.get("act", "communicate")),
            "response_relation": str(plan.get("response_relation", "")),
            "semantic_focus": list(frame.get("semantic_focus", []))[:8],
            "intent_vector": dict(frame.get("intent_vector", {})),
            "parametric_intent": frame.get("parametric_intent", {}),
        },
        "content": content,
        "stimulus_semantics": frame.get("stimulus_semantics", {}),
        "style": frame.get("style", {}),
        "surface_context": {
            "previous_output_text": str(surface.get("previous_output_text", ""))[:1200],
            "relation_to_previous_turn": str(surface.get("relation_to_previous_turn", "new_turn")),
            "required_novelty": float(surface.get("required_novelty", 0.0) or 0.0),
        },
        "validation": frame.get("validation", {}),
    }
