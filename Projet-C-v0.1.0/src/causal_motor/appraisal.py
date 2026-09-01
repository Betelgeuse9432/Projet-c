from __future__ import annotations

from typing import Any

from codec_protocol.parametric import axis
from codec_protocol.semantic_frame import primary_speech_act

from .perception import MemoryPolicy as SemanticMemoryPolicy
from .perception import SemanticFramePolicy


class DecoderPolicy:
    """Compatibilité d'API : le noyau ne reparcourt plus le texte humain.

    Le paramètre ``message`` reste dans la signature parce que le moteur historique l'appelle ainsi,
    mais aucune décision n'en dépend. Toute signification linguistique vient exclusivement du frame
    produit par le décodeur LLM.
    """

    @classmethod
    def normalize(
        cls,
        message: str,
        decoded: dict[str, Any],
        *,
        subject_id: str,
        display_name: str,
    ) -> dict[str, Any]:
        _ = (message, subject_id, display_name)
        return SemanticFramePolicy.normalize(decoded)


class AppraisalEngine:
    """Transforme les indices sémantiques en appréciation causale du stimulus."""

    @staticmethod
    def evaluate(
        decoded: dict[str, Any],
        *,
        personality: dict[str, float],
        relationship: dict[str, Any] | None,
        known_topic: bool,
        repetition: float = 0.0,
    ) -> dict[str, float]:
        pragmatics = decoded["pragmatics"]
        speech_act = primary_speech_act(decoded)
        requests = decoded.get("requests", [])
        questions = decoded.get("questions", [])
        confidence = axis(decoded, "meta.decoder_confidence", float(decoded["decoder_confidence"]))
        sensitivity = float(personality.get("sensitivity", 0.5))
        skepticism = float(personality.get("skepticism", 0.5))
        relation = (relationship or {}).get("values", {})
        relation_safety = float(relation.get("safety", 0.5))
        familiarity = float(relation.get("familiarity", 0.0))

        hostility = axis(decoded, "pragmatic.hostility", float(pragmatics["hostility"]))
        uncertainty = axis(decoded, "pragmatic.uncertainty", float(pragmatics["uncertainty"]))
        teasing = axis(decoded, "pragmatic.teasing", float(pragmatics.get("teasing", 0.0)))
        provocation = axis(decoded, "pragmatic.provocation", float(pragmatics.get("provocation", 0.0)))
        humor = axis(decoded, "pragmatic.humor", float(pragmatics.get("humor", 0.0)))
        absurdity = axis(decoded, "pragmatic.absurdity", float(pragmatics.get("absurdity", 0.0)))
        warmth = axis(decoded, "pragmatic.warmth", float(pragmatics["warmth"]))
        intensity = axis(decoded, "pragmatic.intensity", float(pragmatics["intensity"]))
        urgency = axis(decoded, "pragmatic.urgency", float(pragmatics.get("urgency", 0.0)))
        requested = any(
            bool(item.get("explicit")) and item.get("action") != "none"
            for item in requests
            if isinstance(item, dict)
        )

        social_provocation = provocation * (1.0 - 0.48 * familiarity)
        teasing_threat = 0.22 * teasing * (1.0 - familiarity)
        threat_input = hostility + 0.36 * social_provocation + teasing_threat
        threat = threat_input * (0.65 + 0.35 * sensitivity) * (1.10 - 0.20 * relation_safety)

        ambiguity = uncertainty * 0.55 + (1.0 - confidence) * (0.20 + 0.25 * skepticism)
        if decoded.get("ambiguities"):
            ambiguity += min(0.22, 0.05 * len(decoded["ambiguities"]))

        repetition = max(0.0, min(1.0, float(repetition)))
        novelty_base = 0.30 if known_topic else 0.68
        novelty = novelty_base * (1.0 - 0.74 * repetition) + (0.08 if requested else 0.0)
        goal_relevance = (
            0.20
            + 0.18 * axis(decoded, "intent.response_expected")
            + 0.20 * axis(decoded, "intent.action_seeking")
            + 0.16 * axis(decoded, "intent.information_seeking")
            + 0.10 * axis(decoded, "intent.meta_conversation")
        )
        salience = (
            0.18
            + 0.22 * intensity
            + 0.16 * goal_relevance
            + 0.10 * urgency
            + 0.08 * axis(decoded, "intent.correction_force")
        )
        if any(
            isinstance(item, dict)
            and item.get("action") in {"remember", "create_file", "execute_command"}
            for item in requests
        ):
            salience += 0.18

        references = decoded.get("references", [])
        ambiguous_refs = sum(
            1 for item in references if isinstance(item, dict) and bool(item.get("ambiguous"))
        )
        reference_ambiguity = min(1.0, ambiguous_refs / 3.0)

        return {
            "valence": max(
                -1.0,
                min(
                    1.0,
                    axis(
                        decoded,
                        "pragmatic.expressed_valence",
                        float(pragmatics["expressed_valence"]),
                    ),
                ),
            ),
            "arousal": max(0.0, min(1.0, intensity)),
            "novelty": max(0.0, min(1.0, novelty)),
            "ambiguity": max(0.0, min(1.0, ambiguity)),
            "social_warmth": max(0.0, min(1.0, warmth)),
            "threat": max(0.0, min(1.0, threat)),
            "goal_relevance": max(0.0, min(1.0, goal_relevance)),
            "salience": max(0.0, min(1.0, salience)),
            "humor": max(0.0, min(1.0, humor)),
            "absurdity": max(0.0, min(1.0, absurdity)),
            "teasing": max(0.0, min(1.0, teasing)),
            "provocation": max(0.0, min(1.0, provocation)),
            "politeness": max(
                0.0,
                min(
                    1.0,
                    axis(decoded, "pragmatic.politeness", float(pragmatics.get("politeness", 0.0))),
                ),
            ),
            "urgency": max(0.0, min(1.0, urgency)),
            "social_contact": max(0.0, min(1.0, axis(decoded, "intent.social_contact"))),
            "information_seeking": max(
                0.0, min(1.0, axis(decoded, "intent.information_seeking"))
            ),
            "correction_force": max(0.0, min(1.0, axis(decoded, "intent.correction_force"))),
            "decoder_confidence": max(0.0, min(1.0, confidence)),
            "semantic_density": max(0.0, min(1.0, axis(decoded, "meta.semantic_density"))),
            "reference_ambiguity": reference_ambiguity,
            "repetition": repetition,
            "question_present": 1.0 if (questions or speech_act == "question") else 0.0,
        }


class MemoryPolicy:
    """Compatibilité d'API vers la politique de mémoire sémantique."""

    @staticmethod
    def decide(
        message: str,
        decoded: dict[str, Any],
        appraisal: dict[str, float],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        return SemanticMemoryPolicy.decide(
            message,
            decoded,
            appraisal,
            actor_id=actor_id,
        )
