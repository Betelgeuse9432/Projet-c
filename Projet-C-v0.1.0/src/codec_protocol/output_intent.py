from __future__ import annotations

from typing import Any

# Espace paramétrique fixe des intentions produites par l’entité.
#
# v2.0 sépare deux choses qui étaient confondues en v0.8.0 :
#   1) la dynamique de l'acte (répondre, clarifier, se taire, etc.) ;
#   2) le contenu sémantique que l’entité veut réellement exprimer.
#
# Les axes sont indépendants et ne somment jamais obligatoirement à 1.
OUTPUT_ACTION_AXES = (
    "communicate",
    "silence",
    "clarify",
    "acknowledge",
    "answer",
    "ask",
    "explain",
    "confirm",
    "correct",
    "social_contact",
    "creative",
    "initiative",
    "self_correction",
    "reflect",
    "disclose_state",
    "disclose_relationship",
    "disclose_self_model",
    "report_action",
)

OUTPUT_CONTENT_AXES = (
    "content_internal_state",
    "content_capabilities",
    "content_relationship",
    "content_goals",
    "content_memory",
    "content_recent_activity",
    "content_understanding",
    "content_recent_behavior",
    "content_motivation",
    "content_desire",
    "content_output_origin",
    "content_evaluation",
    "content_identity",
    "content_self_model",
    "content_external_knowledge",
    "content_action_result",
)

OUTPUT_INTENT_AXES = OUTPUT_ACTION_AXES + OUTPUT_CONTENT_AXES


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def build_output_intent_vector(values: dict[str, Any] | None = None) -> dict[str, Any]:
    source = values or {}
    normalized = {name: _clamp(float(source.get(name, 0.0))) for name in OUTPUT_INTENT_AXES}
    return {
        "version": "2.0",
        "axes": list(OUTPUT_INTENT_AXES),
        "values": [round(normalized[name], 6) for name in OUTPUT_INTENT_AXES],
    }


def output_axis(intent: dict[str, Any], name: str, default: float = 0.0) -> float:
    vector = intent.get("parametric_intent")
    if not isinstance(vector, dict):
        return default
    axes = vector.get("axes")
    values = vector.get("values")
    if not isinstance(axes, list) or not isinstance(values, list):
        return default
    try:
        idx = axes.index(name)
        return float(values[idx])
    except (ValueError, IndexError, TypeError):
        return default
