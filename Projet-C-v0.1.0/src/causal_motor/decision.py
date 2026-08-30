from __future__ import annotations

from typing import Any

from codec_protocol.parametric import axis

from .models import CandidateAction


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _relation_value(record: dict[str, Any] | None, name: str, default: float = 0.5) -> float:
    values = (record or {}).get("values", {}) if isinstance(record, dict) else {}
    try:
        return float(values.get(name, default))
    except (TypeError, ValueError):
        return default


class DecisionEngine:
    """Sélectionne des intentions d'action à partir de l'état et des stimuli.

    Depuis v0.8, un message n'implique jamais structurellement une réponse. Le semantic
    frame entrant contribue à des activations concurrentes. Le silence est un candidat
    de première classe, au même titre que parler, clarifier ou corriger sa propre sortie.
    """

    def __init__(self, primary_contact_id: str):
        self.primary_contact_id = primary_contact_id

    def stimulus_candidates(
        self,
        decoded: dict[str, Any],
        personality: dict[str, float],
        state: dict[str, float],
        relationship: dict[str, Any] | None,
        *,
        addressed_to_self: float = 1.0,
        has_reliable_basis: bool = True,
        action_requested: bool = False,
    ) -> list[CandidateAction]:
        """Met en compétition les intentions possibles après un stimulus externe."""
        response_expected = axis(decoded, "intent.response_expected")
        information = axis(decoded, "intent.information_seeking")
        explanation = axis(decoded, "intent.explanation_seeking")
        confirmation = axis(decoded, "intent.confirmation_seeking")
        correction = axis(decoded, "intent.correction_force")
        social_contact = axis(decoded, "intent.social_contact")
        meta_conversation = axis(decoded, "intent.meta_conversation")
        question_strength = axis(decoded, "act.question")
        request_strength = axis(decoded, "act.request")
        statement_strength = axis(decoded, "act.statement")
        reaction_strength = axis(decoded, "act.social_reaction")
        greeting_strength = axis(decoded, "act.greeting")
        thanks_strength = axis(decoded, "act.thanks")
        dialogue_reaction = axis(decoded, "dialogue.reaction")
        dialogue_follow_up = axis(decoded, "dialogue.follow_up")
        ambiguity = max(axis(decoded, "meta.ambiguity_load"), axis(decoded, "meta.reference_ambiguity"))
        confidence = axis(decoded, "meta.decoder_confidence", 0.5)
        explicit_request = axis(decoded, "meta.explicit_request")
        hostility = axis(decoded, "pragmatic.hostility")
        warmth = axis(decoded, "pragmatic.warmth", 0.5)

        fatigue = float(state.get("fatigue", 0.2))
        inhibition = float(state.get("inhibition", 0.15))
        avoidance = float(state.get("avoidance_drive", 0.14))
        engagement = float(state.get("engagement", 0.38))
        interest = float(state.get("interest", 0.34))
        irritation = float(state.get("irritation", 0.05))
        motivation = float(state.get("motivation", 0.45))
        uncertainty = float(state.get("uncertainty", 0.2))
        approach = float(state.get("approach_drive", 0.46))
        reciprocity = _relation_value(relationship, "reciprocity", 0.5)
        safety = _relation_value(relationship, "safety", 0.5)

        initiative = float(personality.get("initiative", 0.5))
        directness = float(personality.get("directness", 0.5))
        coherence = float(personality.get("need_for_coherence", 0.5))

        addressed = _clamp(addressed_to_self)

        communicate = (
            0.11
            + addressed * (
                0.31 * response_expected + 0.18 * information + 0.10 * explanation
                + 0.08 * confirmation + 0.08 * explicit_request
                + 0.10 * question_strength + 0.07 * request_strength
            )
            + 0.10 * engagement
            + 0.07 * interest
            + 0.06 * approach
            + 0.05 * reciprocity
            + 0.05 * motivation
            + 0.05 * dialogue_follow_up
            + 0.08 * addressed
            - 0.08 * reaction_strength
            - 0.05 * dialogue_reaction
            - 0.04 * greeting_strength
            - 0.16 * fatigue
            - 0.12 * inhibition
            - 0.14 * avoidance
            - 0.08 * irritation
        )

        if not has_reliable_basis and information > 0.35:
            # L'absence de source n'interdit pas de parler : elle rend simplement plus probable
            # une intention de reconnaître la limite plutôt qu'une réponse affirmative.
            communicate -= 0.05 * information

        clarify = (
            0.08
            + addressed * (0.34 * ambiguity + 0.20 * (1.0 - confidence) + 0.12 * response_expected + 0.10 * information)
            + 0.16 * uncertainty
            + 0.08 * coherence
            + 0.04 * directness
            - 0.12 * fatigue
            - 0.10 * inhibition
        )

        acknowledge = (
            0.08
            + addressed * (0.30 * correction + 0.08 * meta_conversation)
            + 0.25 * social_contact
            + 0.24 * reaction_strength
            + 0.16 * dialogue_reaction
            + 0.12 * statement_strength * (1.0 - information)
            + 0.10 * greeting_strength
            + 0.08 * thanks_strength
            + 0.08 * warmth
            + 0.06 * reciprocity
            + 0.05 * addressed
            - 0.10 * fatigue
            - 0.08 * avoidance
        )


        # Le silence n'est pas une erreur ni un fallback : il possède sa propre utilité.
        silence = (
            0.22
            + 0.22 * fatigue
            + 0.20 * inhibition
            + 0.18 * avoidance
            + 0.08 * irritation
            + 0.05 * hostility * (1.0 - safety)
            - 0.20 * response_expected
            - 0.10 * social_contact
            - 0.10 * engagement
            - 0.06 * approach
            - 0.06 * addressed
        )

        if action_requested:
            communicate += 0.10 * explicit_request

        result = [
            CandidateAction(
                "communicate", _clamp(communicate),
                "L'expression du stimulus courant est suffisamment pertinente pour envisager une prise de parole.",
                {"origin": "external_stimulus"},
            ),
            CandidateAction(
                "clarify", _clamp(clarify),
                "L'ambiguïté ou l'incertitude rend une demande de clarification pertinente.",
                {"origin": "external_stimulus"},
            ),
            CandidateAction(
                "acknowledge", _clamp(acknowledge),
                "Le stimulus appelle surtout une reconnaissance ou un ajustement conversationnel.",
                {"origin": "external_stimulus"},
            ),
            CandidateAction(
                "silence", _clamp(silence),
                "Aucune prise de parole n'est suffisamment utile au regard de l'état actuel.",
                {"origin": "external_stimulus"},
            ),
        ]
        return sorted(result, key=lambda action: action.utility, reverse=True)

    def self_perception_candidates(
        self,
        alignment: dict[str, Any],
        personality: dict[str, float],
        state: dict[str, float],
        *,
        correction_depth: int = 0,
    ) -> list[CandidateAction]:
        """Décide quoi faire après avoir perçu sa propre phrase."""
        mismatch = _clamp(float(alignment.get("mismatch_score", 0.0)))
        confusion = float(state.get("confusion", 0.05))
        uncertainty = float(state.get("uncertainty", 0.2))
        fatigue = float(state.get("fatigue", 0.2))
        inhibition = float(state.get("inhibition", 0.15))
        need_coherence = float(personality.get("need_for_coherence", 0.5))
        reflection = float(personality.get("self_reflection", 0.5))
        directness = float(personality.get("directness", 0.5))

        correction = (
            0.08
            + 0.48 * mismatch
            + 0.16 * need_coherence * mismatch
            + 0.10 * reflection * mismatch
            + 0.08 * confusion
            + 0.05 * uncertainty
            + 0.04 * directness
            - 0.14 * fatigue
            - 0.10 * inhibition
        )
        # Une correction peut elle-même être imparfaite. Pour éviter une boucle auto-verbale,
        # une seule correction spontanée est autorisée pour une même chaîne d'énonciation.
        if correction_depth >= 1:
            correction = 0.0

        reflect = (
            0.10
            + 0.24 * mismatch
            + 0.20 * reflection
            + 0.14 * uncertainty
            + 0.10 * confusion
            - 0.12 * fatigue
        )
        silence = (
            0.34
            + 0.36 * (1.0 - mismatch)
            + 0.16 * fatigue
            + 0.10 * inhibition
            - 0.08 * need_coherence * mismatch
        )
        return sorted([
            CandidateAction(
                "self_correct", _clamp(correction),
                "L'écart entre l'intention et la phrase perçue justifie peut-être une correction spontanée.",
                {"origin": "self_perception", "mismatch": mismatch, "correction_depth": correction_depth},
            ),
            CandidateAction(
                "reflect", _clamp(reflect),
                "L'écart mérite une intégration interne sans nécessairement reprendre la parole.",
                {"origin": "self_perception", "mismatch": mismatch},
            ),
            CandidateAction(
                "silence", _clamp(silence),
                "L'énoncé est suffisamment aligné ou ne mérite pas d'intervention supplémentaire.",
                {"origin": "self_perception", "mismatch": mismatch},
            ),
        ], key=lambda action: action.utility, reverse=True)

    def autonomous_candidates(
        self,
        personality: dict[str, float],
        state: dict[str, float],
        *,
        has_interacted: bool,
        contact_available: bool,
        reflection_available: bool,
    ) -> list[CandidateAction]:
        """Intentions possibles en l'absence de nouveau message externe."""
        silence = (
            0.30 + 0.25 * state.get("fatigue", 0.2) + 0.18 * state.get("inhibition", 0.15)
            + 0.10 * state.get("need_for_rest", 0.2) - 0.08 * state.get("motivation", 0.45)
        )
        result = [
            CandidateAction(
                "silence", _clamp(silence),
                "Aucune impulsion interne ne justifie actuellement d'action observable.", {},
            )
        ]

        if has_interacted and contact_available:
            contact = (
                0.15
                + 0.24 * personality.get("initiative", 0.5)
                + 0.24 * state.get("social_need", 0.3)
                + 0.16 * state.get("loneliness", 0.2)
                + 0.12 * state.get("curiosity_activation", 0.48)
                + 0.10 * state.get("attachment_activation", 0.2)
                + 0.08 * state.get("interest", 0.34)
                - 0.22 * state.get("fatigue", 0.2)
                - 0.14 * state.get("inhibition", 0.15)
                - 0.10 * state.get("avoidance_drive", 0.14)
            )
            result.append(CandidateAction(
                "initiate_contact", _clamp(contact),
                "L'état interne rend une prise de contact spontanée suffisamment utile.",
                {"actor_id": self.primary_contact_id, "origin": "autonomous_tick"},
            ))

        if reflection_available:
            reflection = (
                0.12
                + 0.18 * personality.get("self_reflection", 0.5)
                + 0.24 * state.get("uncertainty", 0.2)
                + 0.12 * state.get("surprise", 0.1)
                + 0.10 * personality.get("need_for_coherence", 0.5)
                + 0.08 * state.get("boredom", 0.2)
                - 0.18 * state.get("fatigue", 0.2)
                - 0.10 * state.get("cognitive_load", 0.18)
            )
            result.append(CandidateAction(
                "reflect", _clamp(reflection),
                "L'incertitude et le besoin de cohérence favorisent une réflexion interne.", {},
            ))
        return sorted(result, key=lambda action: action.utility, reverse=True)

    # Compatibilité de surface avec la v0.7.
    def candidates(
        self,
        personality: dict[str, float],
        state: dict[str, float],
        *,
        has_interacted: bool,
        contact_available: bool,
        reflection_available: bool,
    ) -> list[CandidateAction]:
        return self.autonomous_candidates(
            personality, state,
            has_interacted=has_interacted,
            contact_available=contact_available,
            reflection_available=reflection_available,
        )
