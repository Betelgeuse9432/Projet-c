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


def _dominant_motive(drives: dict[str, float]) -> tuple[str, float]:
    if not drives:
        return "none", 0.0
    return max(drives.items(), key=lambda item: item[1])


class DecisionEngine:
    """Sélectionne des intentions d'action à partir de l'état et des stimuli.

    Le moteur ne décide jamais à partir d'une règle textuelle du type « une question exige
    une réponse ». Les actes possibles sont mis en compétition à partir de pressions causales.
    Une répétition de formulation n'est pas une interdiction de parler : elle peut influer sur
    l'état, mais seule la compétition présente décide de parler, confirmer, clarifier ou se taire.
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
        repetition_saturation = float(state.get("repetition_saturation", 0.06))

        reciprocity = _relation_value(relationship, "reciprocity", 0.5)
        safety = _relation_value(relationship, "safety", 0.5)

        initiative = float(personality.get("initiative", 0.5))
        directness = float(personality.get("directness", 0.5))
        coherence = float(personality.get("need_for_coherence", 0.5))
        patience = float(personality.get("patience", 0.5))
        assertiveness = float(personality.get("assertiveness", 0.5))
        persistence = float(personality.get("persistence", 0.5))

        addressed = _clamp(addressed_to_self)

        # Une forte saturation rend une réponse générique moins attractive, mais elle ne peut
        # jamais constituer une interdiction. Une demande de confirmation, une correction ou
        # une forte attente de réponse peut parfaitement justifier de redire la même chose.
        repetition_drag = repetition_saturation * (
            0.07 * (1.0 - response_expected)
            + 0.04 * (1.0 - confirmation)
        )
        reaffirmation_drive = (
            0.08 * confirmation * assertiveness
            + 0.06 * correction * persistence
            + 0.04 * response_expected * patience
        )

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
            + reaffirmation_drive
            - repetition_drag
            - 0.08 * reaction_strength
            - 0.05 * dialogue_reaction
            - 0.04 * greeting_strength
            - 0.16 * fatigue
            - 0.12 * inhibition
            - 0.14 * avoidance
            - 0.08 * irritation
        )

        if not has_reliable_basis and information > 0.35:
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
            + 0.05 * confirmation * assertiveness
            - 0.04 * repetition_saturation * (1.0 - confirmation)
            - 0.10 * fatigue
            - 0.08 * avoidance
        )

        silence = (
            0.22
            + 0.22 * fatigue
            + 0.20 * inhibition
            + 0.18 * avoidance
            + 0.08 * irritation
            + 0.05 * hostility * (1.0 - safety)
            + 0.05 * repetition_saturation * (1.0 - response_expected)
            - 0.20 * response_expected
            - 0.10 * social_contact
            - 0.10 * engagement
            - 0.06 * approach
            - 0.06 * addressed
            - 0.05 * confirmation * persistence
        )

        if action_requested:
            communicate += 0.10 * explicit_request

        causal_context = {
            "origin": "external_stimulus",
            "repetition_saturation": _clamp(repetition_saturation),
            "reaffirmation_drive": _clamp(reaffirmation_drive),
        }
        result = [
            CandidateAction(
                "communicate", _clamp(communicate),
                "L'expression du stimulus courant est suffisamment pertinente pour envisager une prise de parole.",
                dict(causal_context),
            ),
            CandidateAction(
                "clarify", _clamp(clarify),
                "L'ambiguïté ou l'incertitude rend une demande de clarification pertinente.",
                dict(causal_context),
            ),
            CandidateAction(
                "acknowledge", _clamp(acknowledge),
                "Le stimulus appelle surtout une reconnaissance ou un ajustement conversationnel.",
                dict(causal_context),
            ),
            CandidateAction(
                "silence", _clamp(silence),
                "Aucune prise de parole n'est suffisamment utile au regard de l'état actuel.",
                dict(causal_context),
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
        """Intentions possibles en l'absence de nouveau message externe.

        La prise de contact n'est plus un score opaque unique : ses pressions composantes sont
        conservées dans le payload de la décision. Cela permet au reste du noyau de savoir si
        Nora parle surtout par besoin social, curiosité, attachement ou engagement.
        """
        fatigue = float(state.get("fatigue", 0.2))
        inhibition = float(state.get("inhibition", 0.15))
        need_for_rest = float(state.get("need_for_rest", 0.2))
        motivation = float(state.get("motivation", 0.45))
        avoidance = float(state.get("avoidance_drive", 0.14))

        silence = (
            0.30 + 0.25 * fatigue + 0.18 * inhibition
            + 0.10 * need_for_rest - 0.08 * motivation
        )
        result = [
            CandidateAction(
                "silence", _clamp(silence),
                "Aucune impulsion interne ne justifie actuellement d'action observable.",
                {
                    "origin": "autonomous_tick",
                    "rest_pressure": _clamp(0.55 * fatigue + 0.30 * inhibition + 0.15 * need_for_rest),
                },
            )
        ]

        if has_interacted and contact_available:
            initiative_trait = float(personality.get("initiative", 0.5))
            sociability = float(personality.get("sociability", 0.5))
            curiosity_trait = float(personality.get("trait_curiosity", 0.5))
            attachment_trait = float(personality.get("attachment_tendency", 0.5))
            spontaneity = float(personality.get("spontaneity", 0.5))

            drives = {
                "social": _clamp(float(state.get("social_need", 0.3)) * (0.65 + 0.35 * sociability)),
                "loneliness": _clamp(float(state.get("loneliness", 0.2)) * (0.70 + 0.30 * sociability)),
                "curiosity": _clamp(float(state.get("curiosity_activation", 0.48)) * (0.60 + 0.40 * curiosity_trait)),
                "attachment": _clamp(float(state.get("attachment_activation", 0.2)) * (0.60 + 0.40 * attachment_trait)),
                "interest": _clamp(float(state.get("interest", 0.34))),
                "engagement": _clamp(float(state.get("engagement", 0.38))),
            }
            dominant_motive, dominant_value = _dominant_motive(drives)

            contact = (
                0.10
                + 0.18 * initiative_trait
                + 0.08 * spontaneity
                + 0.19 * drives["social"]
                + 0.11 * drives["loneliness"]
                + 0.17 * drives["curiosity"]
                + 0.11 * drives["attachment"]
                + 0.08 * drives["interest"]
                + 0.06 * drives["engagement"]
                - 0.22 * fatigue
                - 0.14 * inhibition
                - 0.10 * avoidance
            )
            reason_by_motive = {
                "social": "Le besoin social courant est la pression dominante vers une prise de contact spontanée.",
                "loneliness": "L'écart relationnel courant est la pression dominante vers une reprise de contact.",
                "curiosity": "La curiosité actuellement activée est la pression dominante vers une prise de contact spontanée.",
                "attachment": "L'activation du lien relationnel est la pression dominante vers une reprise de contact.",
                "interest": "L'intérêt courant est la pression dominante vers une reprise de l'échange.",
                "engagement": "L'engagement courant est la pression dominante vers une reprise de l'échange.",
            }
            result.append(CandidateAction(
                "initiate_contact", _clamp(contact),
                reason_by_motive.get(
                    dominant_motive,
                    "L'état interne rend une prise de contact spontanée suffisamment utile.",
                ),
                {
                    "actor_id": self.primary_contact_id,
                    "origin": "autonomous_tick",
                    "dominant_motive": dominant_motive,
                    "dominant_motive_value": round(dominant_value, 6),
                    "drives": {name: round(value, 6) for name, value in drives.items()},
                },
            ))

        if reflection_available:
            reflection_drives = {
                "uncertainty": _clamp(float(state.get("uncertainty", 0.2))),
                "surprise": _clamp(float(state.get("surprise", 0.1))),
                "boredom": _clamp(float(state.get("boredom", 0.2))),
                "self_reflection": _clamp(float(personality.get("self_reflection", 0.5))),
                "coherence": _clamp(float(personality.get("need_for_coherence", 0.5))),
            }
            dominant_reflection_motive, dominant_reflection_value = _dominant_motive(reflection_drives)
            reflection = (
                0.12
                + 0.18 * reflection_drives["self_reflection"]
                + 0.24 * reflection_drives["uncertainty"]
                + 0.12 * reflection_drives["surprise"]
                + 0.10 * reflection_drives["coherence"]
                + 0.08 * reflection_drives["boredom"]
                - 0.18 * fatigue
                - 0.10 * float(state.get("cognitive_load", 0.18))
            )
            result.append(CandidateAction(
                "reflect", _clamp(reflection),
                "Une pression interne de réflexion dépasse potentiellement l'intérêt du silence.",
                {
                    "origin": "autonomous_tick",
                    "dominant_motive": dominant_reflection_motive,
                    "dominant_motive_value": round(dominant_reflection_value, 6),
                    "drives": {name: round(value, 6) for name, value in reflection_drives.items()},
                },
            ))
        return sorted(result, key=lambda action: action.utility, reverse=True)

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
