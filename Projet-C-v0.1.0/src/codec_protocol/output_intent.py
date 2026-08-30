from __future__ import annotations

import math
from typing import Any

# Espace géométrique des intentions communicatives produites par l'entité.
#
# v3.0 sépare explicitement :
#   - la DIRECTION de l'intention communicative (point sur une hypersphère unité) ;
#   - son INTENSITÉ (rayon dans [0, 1]) ;
#   - le CONTENU sémantique, qui reste hors de cet espace et voyage via
#     communicative_payload / grounding / content_competition.
#
# Une intention est donc représentée comme p = r * u, avec ||u||_2 = 1 quand r > 0
# et 0 <= r <= 1. Les axes sont interprétables et regroupés par sous-espaces.

INTENT_AXIS_GROUPS: dict[str, tuple[str, ...]] = {
    "act": (
        "assert", "inform", "answer", "ask", "clarify", "confirm", "deny", "agree",
        "disagree", "accept", "refuse", "propose", "invite", "request", "offer", "promise",
        "warn", "advise", "encourage", "congratulate", "apologize", "thank", "greet",
        "farewell", "joke", "tease", "challenge", "reassure", "comfort", "acknowledge",
        "react", "evaluate", "express_preference", "express_desire", "express_uncertainty",
        "explain", "correct", "summarize", "disclose", "report_action", "create", "perform",
        "initiate_contact", "self_correct",
    ),
    "discourse": (
        "new_turn", "continue", "follow_up", "expand", "elaborate", "repair", "reframe",
        "reaffirm", "echo", "close", "leave_open", "shift_topic", "return_topic",
        "answer_previous", "react_previous", "evaluate_previous", "interrupt", "resume",
        "contrast", "summarize_previous",
    ),
    "epistemic": (
        "certainty", "uncertainty", "belief", "doubt", "confidence", "skepticism",
        "evidence_based", "tentative", "speculative", "ignorance", "knowledge_limit",
        "correction_confidence", "question_openness", "commitment_to_truth",
        "seek_information", "seek_explanation",
    ),
    "evaluative": (
        "approval", "disapproval", "positive_evaluation", "negative_evaluation",
        "neutral_evaluation", "admiration", "appreciation", "criticism", "preference",
        "aversion", "importance", "relevance", "novelty", "surprise",
    ),
    "relation": (
        "affiliation", "distance", "reciprocity", "trust_display", "vulnerability", "support",
        "care", "reassurance", "bonding", "contact_maintenance", "attention_seeking",
        "inclusion", "exclusivity", "playfulness", "teasing", "flirtation", "dominance",
        "deference", "confrontation", "boundary_setting", "repair", "politeness", "gratitude",
        "solidarity",
    ),
    "affect": (
        "warmth", "joy", "amusement", "excitement", "calm", "sadness", "fear", "anger",
        "irritation", "disgust", "surprise", "tenderness", "empathy", "enthusiasm",
        "frustration", "embarrassment", "pride", "relief",
    ),
    "volition": (
        "initiative", "willingness", "unwillingness", "desire", "reluctance", "persistence",
        "insistence", "hesitation", "commitment", "withdrawal", "approach", "avoidance",
        "cooperation", "resistance", "spontaneity", "patience",
    ),
    "control": (
        "communicate", "silence", "concise", "elaborate", "direct", "indirect", "literal",
        "playful", "formal", "informal", "disclose_self", "withhold_self",
    ),
    "target": (
        "self", "interlocutor", "relationship", "previous_utterance", "current_topic",
        "external_entity", "group", "future_action", "past_event", "unspecified",
    ),
}

OUTPUT_INTENT_AXES = tuple(
    f"{group}.{axis_name}"
    for group, axes in INTENT_AXIS_GROUPS.items()
    for axis_name in axes
)

# Le contenu est volontairement séparé de la géométrie de l'intention.
# Ces clés restent reconnues ailleurs dans le noyau pour la compétition sémantique.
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

# Alias temporaires pour que le reste du moteur puisse migrer sans Big Bang.
# Ils ne font PAS partie des 174 dimensions : ils sont uniquement résolus à la lecture.
LEGACY_AXIS_ALIASES = {
    "communicate": "control.communicate",
    "silence": "control.silence",
    "clarify": "act.clarify",
    "acknowledge": "act.acknowledge",
    "answer": "act.answer",
    "ask": "act.ask",
    "explain": "act.explain",
    "confirm": "act.confirm",
    "correct": "act.correct",
    "social_contact": "relation.affiliation",
    "creative": "act.create",
    "initiative": "volition.initiative",
    "self_correction": "act.self_correct",
    "reflect": "control.withhold_self",
    "disclose_state": "control.disclose_self",
    "disclose_relationship": "target.relationship",
    "disclose_self_model": "target.self",
    "report_action": "act.report_action",
}


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _put(raw: dict[str, float], axis_name: str, value: float) -> None:
    if axis_name not in raw:
        return
    raw[axis_name] = max(raw[axis_name], _clamp(value))


def _project_legacy(source: dict[str, Any]) -> dict[str, float]:
    """Projette l'ancien petit vecteur vers le nouvel espace interprétable.

    Cette projection assure la compatibilité pendant que le moteur causal apprend à produire
    directement des axes fins. Elle n'est pas censée être la destination finale : les appels
    peuvent déjà fournir des clés `act.*`, `relation.*`, etc. directement.
    """
    raw = {name: 0.0 for name in OUTPUT_INTENT_AXES}

    # Les axes v3 fournis directement ont priorité par maximum.
    for name in OUTPUT_INTENT_AXES:
        if name in source:
            _put(raw, name, float(source.get(name, 0.0)))

    communicate = _clamp(float(source.get("communicate", 0.0)))
    silence = _clamp(float(source.get("silence", 0.0)))
    clarify = _clamp(float(source.get("clarify", 0.0)))
    acknowledge = _clamp(float(source.get("acknowledge", 0.0)))
    answer = _clamp(float(source.get("answer", 0.0)))
    ask = _clamp(float(source.get("ask", 0.0)))
    explain = _clamp(float(source.get("explain", 0.0)))
    confirm = _clamp(float(source.get("confirm", 0.0)))
    correct = _clamp(float(source.get("correct", 0.0)))
    social = _clamp(float(source.get("social_contact", 0.0)))
    creative = _clamp(float(source.get("creative", 0.0)))
    initiative = _clamp(float(source.get("initiative", 0.0)))
    self_correction = _clamp(float(source.get("self_correction", 0.0)))
    reflect = _clamp(float(source.get("reflect", 0.0)))
    disclose_state = _clamp(float(source.get("disclose_state", 0.0)))
    disclose_relationship = _clamp(float(source.get("disclose_relationship", 0.0)))
    disclose_self_model = _clamp(float(source.get("disclose_self_model", 0.0)))
    report_action = _clamp(float(source.get("report_action", 0.0)))

    _put(raw, "control.communicate", communicate)
    _put(raw, "control.silence", silence)

    _put(raw, "act.clarify", clarify)
    _put(raw, "act.ask", max(ask, 0.72 * clarify))
    _put(raw, "epistemic.seek_information", max(ask, 0.80 * clarify))
    _put(raw, "epistemic.question_openness", max(ask, 0.65 * clarify))

    _put(raw, "act.acknowledge", acknowledge)
    _put(raw, "act.answer", answer)
    _put(raw, "discourse.answer_previous", answer)

    _put(raw, "act.explain", explain)
    _put(raw, "epistemic.seek_explanation", 0.65 * explain)
    _put(raw, "discourse.elaborate", 0.75 * explain)

    _put(raw, "act.confirm", confirm)
    _put(raw, "discourse.reaffirm", 0.85 * confirm)
    _put(raw, "epistemic.certainty", 0.55 * confirm)

    _put(raw, "act.correct", correct)
    _put(raw, "discourse.repair", max(correct, self_correction))
    _put(raw, "epistemic.correction_confidence", 0.70 * correct)

    _put(raw, "relation.affiliation", social)
    _put(raw, "relation.contact_maintenance", 0.82 * social)
    _put(raw, "relation.reciprocity", 0.62 * social)
    _put(raw, "affect.warmth", 0.55 * social)

    _put(raw, "act.create", creative)
    _put(raw, "control.playful", 0.30 * creative)

    _put(raw, "volition.initiative", initiative)
    _put(raw, "act.initiate_contact", min(initiative, social if social > 0.0 else initiative))
    _put(raw, "volition.spontaneity", 0.65 * initiative)

    _put(raw, "act.self_correct", self_correction)
    _put(raw, "target.previous_utterance", self_correction)
    _put(raw, "control.withhold_self", 0.35 * reflect)

    disclosure = max(disclose_state, disclose_relationship, disclose_self_model)
    _put(raw, "act.disclose", disclosure)
    _put(raw, "control.disclose_self", max(disclose_state, disclose_self_model))
    _put(raw, "target.self", max(disclose_state, disclose_self_model))
    _put(raw, "target.relationship", disclose_relationship)

    _put(raw, "act.report_action", report_action)
    _put(raw, "target.future_action", 0.45 * report_action)

    # Quelques modulations de style historiques, si présentes, sont acceptées sans obliger
    # tous les appelants à adopter v3 immédiatement.
    _put(raw, "control.direct", float(source.get("direct", source.get("directness", 0.0))))
    _put(raw, "control.concise", float(source.get("concise", 0.0)))
    _put(raw, "control.elaborate", float(source.get("elaborate", 0.0)))
    _put(raw, "control.playful", float(source.get("playful", source.get("playfulness", 0.0))))
    _put(raw, "relation.playfulness", float(source.get("playfulness", 0.0)))
    _put(raw, "relation.teasing", float(source.get("teasing", 0.0)))
    _put(raw, "affect.amusement", float(source.get("amusement", 0.0)))
    _put(raw, "affect.joy", float(source.get("joy", 0.0)))
    _put(raw, "affect.irritation", float(source.get("irritation", 0.0)))
    _put(raw, "affect.warmth", float(source.get("warmth", 0.0)))

    return raw


def build_output_intent_vector(values: dict[str, Any] | None = None) -> dict[str, Any]:
    """Construit un point dans la boule unité de l'espace d'intention v3.

    `raw_values` conserve les activations causales interprétables. `direction` est leur
    normalisation L2. `magnitude` représente la force globale de l'intention et `values`
    contient le point géométrique final, dont la norme L2 vaut `magnitude`.
    """
    source = values or {}
    raw = _project_legacy(source)
    raw_values = [raw[name] for name in OUTPUT_INTENT_AXES]
    norm = math.sqrt(sum(value * value for value in raw_values))
    magnitude = max(raw_values, default=0.0)

    if norm > 0.0:
        direction = [value / norm for value in raw_values]
        point = [magnitude * value for value in direction]
    else:
        direction = [0.0 for _ in raw_values]
        point = [0.0 for _ in raw_values]

    dominant = sorted(
        ((name, raw[name]) for name in OUTPUT_INTENT_AXES if raw[name] > 0.0),
        key=lambda item: item[1],
        reverse=True,
    )[:16]

    group_norms: dict[str, float] = {}
    for group, group_axes in INTENT_AXIS_GROUPS.items():
        group_values = [raw[f"{group}.{axis_name}"] for axis_name in group_axes]
        group_norms[group] = round(math.sqrt(sum(value * value for value in group_values)), 6)

    return {
        "version": "3.0",
        "geometry": "unit_ball_l2",
        "dimension": len(OUTPUT_INTENT_AXES),
        "axes": list(OUTPUT_INTENT_AXES),
        "raw_values": [round(value, 6) for value in raw_values],
        "direction": [round(value, 6) for value in direction],
        "magnitude": round(magnitude, 6),
        "values": [round(value, 6) for value in point],
        "group_norms": group_norms,
        "dominant_axes": [
            {"axis": name, "activation": round(value, 6)} for name, value in dominant
        ],
    }


def compact_output_intent_vector(vector: dict[str, Any] | None, *, limit: int = 20) -> dict[str, Any]:
    """Vue sparse de l'hypersphère pour le codec linguistique.

    Le noyau conserve les 174 dimensions. Le LLM ne reçoit que les dimensions actives les
    plus importantes afin de ne pas transformer la précision causale en inflation de prompt.
    """
    vector = vector if isinstance(vector, dict) else {}
    dominant = vector.get("dominant_axes", [])
    active = []
    if isinstance(dominant, list):
        for item in dominant[:limit]:
            if not isinstance(item, dict):
                continue
            active.append({
                "axis": str(item.get("axis", ""))[:120],
                "activation": round(_clamp(float(item.get("activation", 0.0))), 6),
            })
    return {
        "version": str(vector.get("version", "3.0")),
        "geometry": str(vector.get("geometry", "unit_ball_l2")),
        "dimension": int(vector.get("dimension", len(OUTPUT_INTENT_AXES)) or len(OUTPUT_INTENT_AXES)),
        "magnitude": round(_clamp(float(vector.get("magnitude", 0.0) or 0.0)), 6),
        "group_norms": {
            str(key): round(float(value), 6)
            for key, value in (vector.get("group_norms", {}) or {}).items()
            if isinstance(value, (int, float))
        },
        "active_axes": active,
    }


def output_axis(intent: dict[str, Any], name: str, default: float = 0.0) -> float:
    """Lit l'activation causale brute d'un axe v3, avec alias v2 transitoires."""
    vector = intent.get("parametric_intent")
    if not isinstance(vector, dict):
        return default
    axes = vector.get("axes")
    raw_values = vector.get("raw_values")
    values = raw_values if isinstance(raw_values, list) else vector.get("values")
    if not isinstance(axes, list) or not isinstance(values, list):
        return default
    lookup = LEGACY_AXIS_ALIASES.get(name, name)
    try:
        idx = axes.index(lookup)
        return float(values[idx])
    except (ValueError, IndexError, TypeError):
        return default


def intent_similarity(left: dict[str, Any], right: dict[str, Any]) -> float:
    """Similarité cosinus des directions d'intention, indépendante de leur intensité."""
    left_direction = left.get("direction") if isinstance(left, dict) else None
    right_direction = right.get("direction") if isinstance(right, dict) else None
    if not isinstance(left_direction, list) or not isinstance(right_direction, list):
        return 0.0
    if len(left_direction) != len(right_direction) or not left_direction:
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(left_direction, right_direction))
    left_norm = math.sqrt(sum(float(value) ** 2 for value in left_direction))
    right_norm = math.sqrt(sum(float(value) ** 2 for value in right_direction))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))
