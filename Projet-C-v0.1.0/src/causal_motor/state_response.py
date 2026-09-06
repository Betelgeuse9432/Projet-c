from __future__ import annotations

import math
from typing import Any

from codec_protocol.parametric import axis


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, float(value)))


def _relation_values(relationship: dict[str, Any] | None) -> dict[str, float]:
    raw = (relationship or {}).get("values", {})
    return {str(key): float(value) for key, value in raw.items()}


def _selected_vector(frame: dict[str, Any]) -> dict[str, float]:
    """Projection de similarité sémantique, volontairement distincte du vecteur complet.

    On retire les axes purement techniques et le temps absolu. Le but n'est pas de dire
    que deux phrases sont identiques, mais de mesurer si l’entité reçoit à répétition le même
    *genre de stimulus communicatif*.
    """
    parametric = frame.get("parametric", {})
    axes = parametric.get("axes", []) if isinstance(parametric, dict) else []
    values = parametric.get("values", []) if isinstance(parametric, dict) else []
    result: dict[str, float] = {}
    for name, value in zip(axes, values):
        name = str(name)
        if name.startswith("meta.") or name.startswith("temporal."):
            continue
        if name == "pragmatic.expressed_valence":
            # La valence peut inverser le signe ; elle participe peu à l'identité du stimulus.
            continue
        if (
            name.startswith("act.")
            or name.startswith("question_type.")
            or name.startswith("question_domain.")
            or name.startswith("dialogue.")
            or name.startswith("intent.")
            or name in {
                "pragmatic.humor", "pragmatic.sarcasm", "pragmatic.teasing",
                "pragmatic.provocation", "pragmatic.hostility", "pragmatic.absurdity",
                "pragmatic.uncertainty", "pragmatic.intensity",
            }
        ):
            result[name] = float(value)
    return result


def semantic_similarity(a: dict[str, Any], b: dict[str, Any]) -> float:
    va = _selected_vector(a)
    vb = _selected_vector(b)
    names = set(va) | set(vb)
    if not names:
        return 0.0
    dot = sum(va.get(name, 0.0) * vb.get(name, 0.0) for name in names)
    norm_a = math.sqrt(sum(va.get(name, 0.0) ** 2 for name in names))
    norm_b = math.sqrt(sum(vb.get(name, 0.0) ** 2 for name in names))
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    return _clamp(dot / (norm_a * norm_b))


def repetition_index(current: dict[str, Any], previous: list[dict[str, Any]]) -> float:
    """Pression de répétition récente dans [0,1].

    La ressemblance avec le tour immédiatement précédent compte le plus. Les ressemblances
    plus anciennes décroissent exponentiellement. Le résultat mesure une habituation possible,
    pas une répétition textuelle exacte.
    """
    if not previous:
        return 0.0
    weighted: list[float] = []
    for distance, frame in enumerate(reversed(previous[-8:])):
        similarity = semantic_similarity(current, frame)
        weight = math.exp(-0.42 * distance)
        weighted.append(similarity * weight)
    peak = max(weighted, default=0.0)
    mean = sum(weighted[:4]) / max(1, min(4, len(weighted)))
    return _clamp(0.82 * peak + 0.18 * mean)


class StateResponseEngine:
    """Transforme un stimulus décodé en impulsions d'état propres à l’entité.

    Le codec ne choisit aucune émotion. Les lois ci-dessous croisent le stimulus, la
    personnalité, la relation et l'état courant. Les coefficients sont explicites et testables.
    """

    def impulses(
        self,
        decoded: dict[str, Any],
        appraisal: dict[str, float],
        *,
        personality: dict[str, float],
        state: dict[str, float],
        relationship: dict[str, Any] | None,
    ) -> dict[str, float]:
        rel = _relation_values(relationship)

        humor_signal = max(appraisal.get("humor", 0.0), 0.78 * appraisal.get("absurdity", 0.0))
        teasing = appraisal.get("teasing", 0.0)
        provocation = appraisal.get("provocation", 0.0)
        threat = appraisal.get("threat", 0.0)
        warmth = appraisal.get("social_warmth", 0.0)
        ambiguity = appraisal.get("ambiguity", 0.0)
        novelty = appraisal.get("novelty", 0.0)
        repetition = appraisal.get("repetition", 0.0)
        salience = appraisal.get("salience", 0.0)
        goal_relevance = appraisal.get("goal_relevance", 0.0)
        social_contact = appraisal.get("social_contact", 0.0)
        information = appraisal.get("information_seeking", 0.0)

        familiarity = _clamp(rel.get("familiarity", 0.0))
        relation_safety = _clamp(rel.get("safety", 0.5))
        relation_warmth = _clamp(rel.get("warmth", 0.5))

        fatigue = _clamp(state.get("fatigue", 0.2))
        tension = _clamp(state.get("tension", 0.1))
        current_irritation = _clamp(state.get("irritation", 0.05))
        repetition_saturation = _clamp(state.get("repetition_saturation", 0.08))
        cognitive_load = _clamp(state.get("cognitive_load", 0.2))

        humor_trait = _clamp(personality.get("humor", 0.5))
        playful_trait = _clamp(personality.get("playfulness", 0.5))
        patience = _clamp(personality.get("patience", 0.5))
        sensitivity = _clamp(personality.get("sensitivity", 0.5))
        stability = _clamp(personality.get("emotional_stability", 0.5))
        curiosity_trait = _clamp(personality.get("trait_curiosity", 0.5))
        novelty_trait = _clamp(personality.get("novelty_seeking", 0.5))
        sociability = _clamp(personality.get("sociability", 0.5))

        effective_repetition = _clamp(0.72 * repetition + 0.28 * repetition_saturation)
        # L'habituation n'est pas un simple malus additionnel. À mesure qu'un stimulus devient
        # familier par répétition, sa capacité à produire de la curiosité et de l'intérêt neuf
        # doit elle-même diminuer. Ce gain borné conserve au moins 10 % de sensibilité pour
        # éviter de rendre l'entité aveugle à un message répété mais potentiellement important.
        habituation_gate = max(0.10, 1.0 - 0.90 * effective_repetition)
        friendly_teasing = teasing * (0.25 + 0.75 * familiarity) * (1.0 - 0.75 * threat)
        playful_fit = (0.35 + 0.35 * humor_trait + 0.30 * playful_trait)
        fatigue_damping = 1.0 - 0.55 * fatigue

        amusement = (
            0.105 * humor_signal * playful_fit * fatigue_damping * (1.0 - 0.78 * effective_repetition)
            + 0.030 * friendly_teasing
            - 0.045 * threat
        )

        irritation = (
            0.080 * threat * (0.55 + 0.45 * sensitivity)
            + 0.040 * provocation * (1.0 - 0.45 * familiarity)
            + 0.060 * effective_repetition * (0.45 + 0.55 * (1.0 - patience)) * (0.65 + 0.55 * fatigue)
            + 0.025 * tension * (provocation + threat)
            - 0.025 * warmth * relation_safety
        )

        confusion = (
            0.095 * ambiguity
            + 0.060 * (1.0 - appraisal.get("decoder_confidence", 1.0))
            + 0.025 * appraisal.get("reference_ambiguity", 0.0)
            - 0.020 * state.get("confidence", 0.5)
        )

        curiosity_gain = (0.55 + 0.45 * curiosity_trait) * (0.55 + 0.45 * novelty_trait)
        stimulus_interest = (
            0.075 * novelty * curiosity_gain
            + 0.040 * information * curiosity_gain
            + 0.022 * ambiguity * curiosity_trait
        )
        interest = (
            habituation_gate * stimulus_interest
            - 0.065 * effective_repetition
            - 0.030 * fatigue
        )

        engagement = (
            0.045 * social_contact * (0.55 + 0.45 * sociability)
            + 0.035 * goal_relevance
            + 0.030 * max(0.0, interest)
            + 0.020 * warmth * relation_warmth
            - 0.035 * fatigue
            - 0.025 * cognitive_load
            - 0.018 * effective_repetition
        )

        playfulness_activation = (
            0.075 * humor_signal * (0.45 + 0.55 * playful_trait) * (1.0 - 0.65 * effective_repetition)
            + 0.025 * friendly_teasing
            - 0.045 * threat
            - 0.025 * current_irritation
        )

        approach_drive = (
            0.030 * warmth * relation_safety
            + 0.030 * social_contact
            + 0.025 * max(0.0, interest)
            + 0.018 * state.get("safety", 0.5)
            - 0.050 * threat
            - 0.030 * current_irritation
        )
        avoidance_drive = (
            0.070 * threat
            + 0.035 * current_irritation
            + 0.025 * max(0.0, confusion)
            + 0.020 * provocation * (1.0 - familiarity)
            - 0.025 * relation_safety
        )

        repetition_delta = 0.085 * repetition + 0.025 * appraisal.get("absurdity", 0.0) * repetition

        # Les états historiques restent alimentés, mais désormais par le résultat causal
        # de l'évaluation et non par un tableau fixe indépendant de l’entité.
        valence = (
            0.115 * appraisal.get("valence", 0.0)
            + 0.45 * max(0.0, amusement)
            - 0.40 * max(0.0, irritation)
            + 0.020 * warmth
            - 0.045 * threat
        )
        arousal = (
            0.055 * (appraisal.get("arousal", 0.0) - 0.25)
            + 0.030 * salience
            + 0.20 * max(0.0, irritation)
            + 0.12 * max(0.0, amusement)
        ) * (0.72 + 0.28 * (1.0 - stability))

        curiosity_activation = (
            habituation_gate * (
                0.045 * novelty * curiosity_gain
                + 0.030 * ambiguity * curiosity_trait
            )
            - 0.015 * effective_repetition
        )

        return {
            "valence": valence,
            "arousal": arousal,
            "attention": 0.040 * salience + 0.035 * max(0.0, interest) - 0.020 * confusion,
            "curiosity_activation": curiosity_activation,
            "uncertainty": 0.070 * ambiguity + 0.35 * max(0.0, confusion),
            "surprise": 0.085 * novelty * (1.0 - 0.45 * effective_repetition),
            "safety": -0.085 * threat + 0.015 * warmth * relation_safety,
            "tension": 0.070 * threat + 0.030 * ambiguity + 0.35 * max(0.0, irritation),
            "trust_activation": 0.035 * (warmth - 0.35) - 0.060 * threat,
            "attachment_activation": 0.022 * warmth * (0.5 + 0.5 * familiarity),
            "motivation": 0.035 * goal_relevance + 0.025 * max(0.0, engagement),
            "cognitive_load": 0.030 * salience + 0.30 * max(0.0, confusion),
            "frustration": 0.28 * max(0.0, irritation) + 0.018 * threat,
            "amusement": amusement,
            "irritation": irritation,
            "confusion": confusion,
            "interest": interest,
            "engagement": engagement,
            "playfulness_activation": playfulness_activation,
            "approach_drive": approach_drive,
            "avoidance_drive": avoidance_drive,
            "repetition_saturation": repetition_delta,
        }
