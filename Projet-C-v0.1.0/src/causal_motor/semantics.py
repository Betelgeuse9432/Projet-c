from __future__ import annotations

from typing import Any


def _band(value: float, cuts: tuple[float, ...], labels: tuple[str, ...]) -> str:
    for cut, label in zip(cuts, labels):
        if value < cut:
            return label
    return labels[-1]


def semantic_projection(
    personality: dict[str, float],
    state: dict[str, float],
    relationship: dict[str, Any] | None,
) -> dict[str, Any]:
    """Projette l'état numérique en contraintes sémantiques pour cognition et expression.

    Les variables brutes restent dans le noyau. Le codec reçoit des tendances de comportement
    déjà dérivées, afin que l'état influence la manière de parler sans être récité comme un
    tableau de télémétrie.
    """
    relation_values = (relationship or {}).get("values", {})
    familiarity = float(relation_values.get("familiarity", 0.0))
    relation_warmth = float(relation_values.get("warmth", 0.5))
    relation_safety = float(relation_values.get("safety", 0.5))
    relation_stage = _band(
        familiarity, (0.20, 0.45, 0.72),
        ("initial", "developing", "established", "close"),
    )

    valence = float(state.get("valence", 0.0))
    arousal = float(state.get("arousal", 0.25))
    tension = float(state.get("tension", 0.1))
    frustration = float(state.get("frustration", 0.05))
    amusement = float(state.get("amusement", 0.08))
    irritation = float(state.get("irritation", 0.05))
    confusion = float(state.get("confusion", 0.05))
    interest = float(state.get("interest", 0.34))
    engagement = float(state.get("engagement", 0.38))
    playful_state = float(state.get("playfulness_activation", 0.22))
    approach = float(state.get("approach_drive", 0.46))
    avoidance = float(state.get("avoidance_drive", 0.14))
    fatigue = float(state.get("fatigue", 0.2))
    load = float(state.get("cognitive_load", 0.18))

    anger = max(0.0, min(1.0, 0.34 * tension + 0.42 * irritation + 0.24 * frustration + 0.12 * arousal - 0.08))
    warmth_score = max(0.0, min(1.0,
        0.50 * float(personality.get("warmth", 0.5))
        + 0.32 * relation_warmth
        + 0.08 * amusement
        - 0.15 * irritation
        - 0.08 * avoidance
    ))
    play_score = max(0.0, min(1.0,
        0.42 * float(personality.get("playfulness", 0.5))
        + 0.24 * float(personality.get("humor", 0.5))
        + 0.22 * playful_state
        + 0.15 * amusement
        - 0.20 * irritation
        - 0.10 * confusion
    ))
    directness_score = max(0.0, min(1.0,
        float(personality.get("directness", 0.5)) + 0.12 * irritation + 0.06 * engagement
    ))
    assertiveness_score = max(0.0, min(1.0,
        float(personality.get("assertiveness", 0.5)) + 0.10 * irritation + 0.08 * approach - 0.08 * confusion
    ))
    verbosity_drive = 0.48 + 0.18 * engagement + 0.12 * interest - 0.24 * load - 0.20 * fatigue
    openness = max(0.0, min(1.0, 0.55 * approach + 0.25 * relation_safety + 0.20 * engagement - 0.45 * avoidance))

    return {
        "relationship": {
            "stage": relation_stage,
            "closeness_ceiling": {
                "initial": "polite_warmth_only",
                "developing": "growing_familiarity_without_deep_claims",
                "established": "established_trust_without_assumed_intimacy",
                "close": "close_language_allowed_if_supported",
            }[relation_stage],
        },
        "actual_affect": {
            "mood": "negative" if valence < -0.25 else "positive" if valence > 0.25 else "neutral",
            "activation": _band(arousal, (0.25, 0.60, 0.82), ("low", "calm", "active", "intense")),
            "tension": _band(tension, (0.22, 0.50, 0.78), ("low", "moderate", "high", "very_high")),
            "amusement": _band(amusement, (0.18, 0.42, 0.70), ("low", "present", "high", "very_high")),
            "irritation": _band(irritation, (0.16, 0.38, 0.66), ("low", "present", "high", "very_high")),
            "confusion": _band(confusion, (0.16, 0.40, 0.68), ("low", "present", "high", "very_high")),
            "interest": _band(interest, (0.25, 0.50, 0.75), ("low", "moderate", "high", "very_high")),
            "engagement": _band(engagement, (0.25, 0.52, 0.76), ("low", "moderate", "high", "very_high")),
            "functional_anger": round(anger, 4),
        },
        "expression_style": {
            "warmth": _band(warmth_score, (0.32, 0.58, 0.78), ("reserved", "measured", "warm", "very_warm")),
            "directness": _band(directness_score, (0.35, 0.62, 0.82), ("indirect", "balanced", "direct", "very_direct")),
            "playfulness": _band(play_score, (0.28, 0.50, 0.72), ("serious", "light", "playful", "very_playful")),
            "assertiveness": _band(assertiveness_score, (0.35, 0.60, 0.80), ("soft", "balanced", "assertive", "firm")),
            "verbosity": _band(verbosity_drive, (0.34, 0.58, 0.78), ("terse", "concise", "moderate", "expanded")),
            "formality": _band(
                0.52 - 0.28 * familiarity - 0.20 * play_score + 0.08 * float(personality.get("privacy", 0.5)),
                (0.24, 0.48, 0.70), ("informal", "casual", "polite", "formal"),
            ),
        },
        "behavioral_tendencies": {
            "engagement": _band(engagement, (0.25, 0.52, 0.76), ("low", "moderate", "high", "very_high")),
            "curiosity": _band(float(state.get("curiosity_activation", 0.48)), (0.28, 0.55, 0.78), ("low", "moderate", "high", "very_high")),
            "playfulness": _band(play_score, (0.28, 0.50, 0.72), ("low", "moderate", "high", "very_high")),
            "irritability": _band(irritation, (0.16, 0.38, 0.66), ("low", "moderate", "high", "very_high")),
            "openness_to_contact": _band(openness, (0.28, 0.52, 0.75), ("low", "moderate", "high", "very_high")),
        },
        "epistemic_style": "distinguish_fact_model_hypothesis_and_unknown",
    }


def expression_projection(projection: dict[str, Any]) -> dict[str, Any]:
    """Sous-ensemble destiné au codec sortant : influence l'expression sans révéler l'état brut."""
    return {
        "relationship": projection.get("relationship", {}),
        "expression_style": projection.get("expression_style", {}),
        # Les tendances comportementales restent dans le moteur causal. Les exposer au codec pousse les
        # petits modèles à les réciter comme contenu ("je suis concentrée/intéressée") alors
        # qu'elles doivent seulement influencer les décisions et le style déjà dérivé.
        "epistemic_style": projection.get("epistemic_style"),
    }
