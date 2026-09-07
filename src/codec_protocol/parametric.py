from __future__ import annotations

from typing import Any

# Projection numérique fixe consommable par le noyau causal de l’entité.
# Les catégories sont encodées comme des activations indépendantes, pas comme une classe unique.
# Les axes continus restent dans leur domaine naturel : expressed_valence ∈ [-1, 1], les autres ∈ [0, 1].

INTENT_AXES = [
    "response_expected", "information_seeking", "explanation_seeking", "confirmation_seeking",
    "action_seeking", "memory_relevance", "self_state_relevance", "capability_relevance",
    "activity_relevance", "understanding_relevance", "behavior_relevance", "motivation_relevance",
    "knowledge_relevance", "relationship_relevance", "answer_relevance", "desire_relevance", "goal_relevance", "origin_relevance", "evaluation_relevance", "meta_conversation",
    "social_contact", "correction_force", "self_reference", "other_reference",
]

PRAGMATIC_AXES = [
    "expressed_valence", "intensity", "warmth", "hostility", "uncertainty",
    "humor", "sarcasm", "teasing", "provocation", "politeness", "urgency", "absurdity",
]


def _max_activation(items: list[dict[str, Any]], key: str, value: str, *, confidence_key: str = "confidence", strength_key: str | None = None) -> float:
    best = 0.0
    for item in items:
        if str(item.get(key, "")) != value:
            continue
        confidence = float(item.get(confidence_key, 1.0))
        strength = float(item.get(strength_key, 1.0)) if strength_key else 1.0
        best = max(best, confidence * strength)
    return max(0.0, min(1.0, best))


def vector_axes(*, speech_acts: list[str], question_types: list[str], question_domains: list[str], dialogue_relations: list[str], temporal_scopes: list[str]) -> tuple[str, ...]:
    axes: list[str] = []
    axes += [f"act.{name}" for name in speech_acts]
    axes += [f"question_type.{name}" for name in question_types]
    axes += [f"question_domain.{name}" for name in question_domains]
    axes += [f"dialogue.{name}" for name in dialogue_relations]
    axes += [f"temporal.{name}" for name in temporal_scopes]
    axes += [f"pragmatic.{name}" for name in PRAGMATIC_AXES]
    axes += [f"intent.{name}" for name in INTENT_AXES]
    axes += [
        "meta.decoder_confidence",
        "meta.ambiguity_load",
        "meta.reference_ambiguity",
        "meta.explicit_request",
        "meta.semantic_density",
    ]
    return tuple(axes)


def build_parametric_vector(
    frame: dict[str, Any],
    *,
    speech_acts: list[str],
    question_types: list[str],
    question_domains: list[str],
    dialogue_relations: list[str],
    temporal_scopes: list[str],
) -> dict[str, Any]:
    axes = vector_axes(
        speech_acts=speech_acts,
        question_types=question_types,
        question_domains=question_domains,
        dialogue_relations=dialogue_relations,
        temporal_scopes=temporal_scopes,
    )
    values: dict[str, float] = {}

    acts = frame.get("speech_acts", [])
    for name in speech_acts:
        values[f"act.{name}"] = _max_activation(acts, "type", name, strength_key="strength")

    questions = frame.get("questions", [])
    for name in question_types:
        values[f"question_type.{name}"] = _max_activation(questions, "type", name)
    for name in question_domains:
        values[f"question_domain.{name}"] = _max_activation(questions, "domain", name)

    dialogue = frame.get("dialogue_relation", {})
    dialogue_type = str(dialogue.get("type", "other"))
    dialogue_conf = float(dialogue.get("confidence", 1.0))
    for name in dialogue_relations:
        values[f"dialogue.{name}"] = dialogue_conf if name == dialogue_type else 0.0

    temporal_strength = {name: 0.0 for name in temporal_scopes}
    for question in questions:
        scope = str(question.get("temporal_scope", "unspecified"))
        if scope in temporal_strength:
            temporal_strength[scope] = max(temporal_strength[scope], float(question.get("confidence", 1.0)))
    for ref in frame.get("temporal_references", []):
        typ = str(ref.get("type", ""))
        mapped = {
            "relative_past": "past", "absolute": "past", "relative_future": "future",
            "duration": "unspecified", "frequency": "unspecified", "sequence": "unspecified",
        }.get(typ, "unspecified")
        temporal_strength[mapped] = max(temporal_strength.get(mapped, 0.0), float(ref.get("confidence", 1.0)))
    for name in temporal_scopes:
        values[f"temporal.{name}"] = max(0.0, min(1.0, temporal_strength[name]))

    pragmatics = frame.get("pragmatics", {})
    for name in PRAGMATIC_AXES:
        values[f"pragmatic.{name}"] = float(pragmatics.get(name, 0.0))

    intent = frame.get("intent_axes", {})
    for name in INTENT_AXES:
        values[f"intent.{name}"] = max(0.0, min(1.0, float(intent.get(name, 0.0))))

    ambiguities = frame.get("ambiguities", [])
    references = frame.get("references", [])
    explicit_requests = [item for item in frame.get("requests", []) if bool(item.get("explicit"))]
    density_items = (
        len(frame.get("speech_acts", [])) + len(frame.get("questions", []))
        + len(frame.get("requests", [])) + len(frame.get("propositions", []))
        + len(frame.get("entities", [])) + len(frame.get("references", []))
        + len(frame.get("temporal_references", [])) + len(frame.get("expressed_states", []))
    )
    values["meta.decoder_confidence"] = float(frame.get("decoder_confidence", 0.0))
    values["meta.ambiguity_load"] = min(1.0, len(ambiguities) / 4.0)
    ambiguous_refs = sum(1 for item in references if bool(item.get("ambiguous")))
    values["meta.reference_ambiguity"] = min(1.0, ambiguous_refs / 3.0)
    values["meta.explicit_request"] = 1.0 if explicit_requests else 0.0
    values["meta.semantic_density"] = min(1.0, density_items / 12.0)

    return {
        "version": "1.0",
        "axes": list(axes),
        "values": [round(values[name], 6) for name in axes],
    }


def axis(frame: dict[str, Any], name: str, default: float = 0.0) -> float:
    vector = frame.get("parametric")
    if not isinstance(vector, dict):
        return default
    axes = vector.get("axes")
    values = vector.get("values")
    if not isinstance(axes, list) or not isinstance(values, list):
        return default
    try:
        index = axes.index(name)
    except ValueError:
        return default
    try:
        return float(values[index])
    except (IndexError, TypeError, ValueError):
        return default
