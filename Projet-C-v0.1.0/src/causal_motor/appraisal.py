from __future__ import annotations

import re
import unicodedata
from typing import Any

from codec_protocol.semantic_frame import first_request, primary_speech_act, rebuild_parametric
from codec_protocol.parametric import axis


def _normalized(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(
        "".join(char for char in decomposed if not unicodedata.combining(char)).split()
    )


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _normalized(text)).strip()


class DecoderPolicy:
    """Corrige uniquement des contradictions linguistiques sûres du semantic frame.

    Le noyau n'essaie pas de comprendre le français à la place du décodeur. Cette couche
    protège des frontières déterministes : une vraie salutation isolée ne doit pas être
    perdue, `greeting` ne doit pas apparaître sans marque lexicale, et une question de désir
    ne doit pas être convertie en ordre de simulation de style par simple proximité lexicale.
    """

    GREETING_WORDS = {"bonjour", "salut", "hello", "coucou", "bonsoir", "hey", "yo"}

    @classmethod
    def _has_greeting_marker(cls, message: str) -> bool:
        words = set(_plain(message).split())
        return bool(words & cls.GREETING_WORDS)

    @classmethod
    def _is_pure_greeting(cls, message: str, display_name: str) -> bool:
        words = _plain(message).split()
        names = set(_plain(display_name).split())
        return bool(words) and words[0] in cls.GREETING_WORDS and all(
            word in cls.GREETING_WORDS | names for word in words
        )

    @staticmethod
    def _sanitize_style_requests(result: dict[str, Any]) -> None:
        """Évite qu'une question de désir devienne une performance émotionnelle.

        Le schéma expose `simulate_style` pour des demandes réellement performatives. Une
        question comme « tu veux faire X ? » peut contenir le verbe faire sans demander de
        jouer un état. Si le décodeur a déjà identifié une desire/intent query, cette lecture
        conflictuelle est supprimée. Les simulations non explicites ou sans style défini sont
        également rétrogradées vers `other` plutôt que d'imposer un contrat impossible.
        """
        questions = result.get("questions", [])
        desire_or_intent_question = any(
            isinstance(item, dict)
            and str(item.get("type", "")) in {"desire_query", "intent_query"}
            for item in questions
        )
        requests = [dict(item) for item in result.get("requests", []) if isinstance(item, dict)]
        cleaned: list[dict[str, Any]] = []
        removed_style_request = False
        for request in requests:
            if str(request.get("action", "")) != "simulate_style":
                cleaned.append(request)
                continue
            explicit = bool(request.get("explicit"))
            style = str(request.get("style", "none"))
            if desire_or_intent_question:
                removed_style_request = True
                continue
            if not explicit or style in {"none", "other"}:
                request["action"] = "other"
                request["style"] = "none"
            cleaned.append(request)
        result["requests"] = cleaned

        if removed_style_request and not cleaned:
            acts = [dict(item) for item in result.get("speech_acts", []) if isinstance(item, dict)]
            kept = [item for item in acts if str(item.get("type", "")) != "request"]
            if kept:
                result["speech_acts"] = kept
                result["primary_act"] = next(
                    (i for i, item in enumerate(kept) if str(item.get("type", "")) == "question"),
                    0,
                )

    @staticmethod
    def _normalize_question_semantics(result: dict[str, Any]) -> None:
        """Affine les questions déjà comprises sans réinterpréter le texte brut.

        Une question de désir binaire porte sur une disposition face à l'action proposée,
        pas automatiquement sur le but abstrait le plus prioritaire de l'entité. Cette
        distinction est suffisamment structurelle pour être réparée depuis le semantic frame
        lui-même : domaine désir + réponse booléenne => volonté situationnelle.
        """
        questions = [dict(item) for item in result.get("questions", []) if isinstance(item, dict)]
        for question in questions:
            domain = str(question.get("domain", "")).strip().casefold()
            qtype = str(question.get("type", "")).strip().casefold()
            answer_form = str(question.get("answer_form", "")).strip().casefold()
            aspect = str(question.get("aspect", "")).strip().casefold()
            if domain == "desire" or qtype in {"desire_query", "intent_query"}:
                if answer_form in {"boolean", "binary", "yes_no", "closed"} and aspect in {
                    "", "general", "other", "unspecified", "desire", "intent",
                }:
                    question["aspect"] = "situational_willingness"
                    if qtype == "other":
                        question["type"] = "desire_query"
        result["questions"] = questions

    @staticmethod
    def _sanitize_sender_state_leak(message: str, result: dict[str, Any]) -> None:
        """Empêche l'état exprimé par le sender d'ouvrir l'état interne de l'entité.

        `self_state_relevance` décrit la pertinence de l'état DE L'ENTITÉ pour répondre. Un
        décodeur peut néanmoins le suractiver devant « je suis content », alors que le « je »
        est le sender. Si le frame marque explicitement cet état comme appartenant au sender
        et qu'aucune vraie question ne vise l'état de l'assistant, on coupe cette route.
        """
        expressed_states = result.get("expressed_states", [])
        sender_state = any(
            isinstance(item, dict)
            and str(item.get("entity", "")).strip().casefold() in {
                "sender", "user", "interlocutor", "interlocuteur",
            }
            for item in expressed_states
        )
        if not sender_state:
            return

        questions = [dict(item) for item in result.get("questions", []) if isinstance(item, dict)]
        self_targets = {"assistant", "self", "agent", "entity", "entite", "entité"}
        explicit_self_state_question = any(
            str(item.get("domain", "")).strip().casefold() == "internal_state"
            and str(item.get("target", "")).strip().casefold() in self_targets
            for item in questions
        )
        if explicit_self_state_question:
            return

        if "?" not in message:
            questions = [
                item for item in questions
                if str(item.get("domain", "")).strip().casefold() != "internal_state"
            ]
            result["questions"] = questions

        intent = dict(result.get("intent_axes", {}))
        if "self_state_relevance" in intent:
            try:
                intent["self_state_relevance"] = min(
                    0.05, max(0.0, float(intent.get("self_state_relevance", 0.0)))
                )
            except (TypeError, ValueError):
                intent["self_state_relevance"] = 0.0
            result["intent_axes"] = intent

    @classmethod
    def normalize(
        cls, message: str, decoded: dict[str, Any], *, subject_id: str, display_name: str
    ) -> dict[str, Any]:
        result = {
            **decoded,
            "speech_acts": [dict(item) for item in decoded.get("speech_acts", [])],
            "questions": [dict(item) for item in decoded.get("questions", [])],
            "requests": [dict(item) for item in decoded.get("requests", [])],
        }
        acts = result["speech_acts"]

        if cls._is_pure_greeting(message, display_name):
            result["speech_acts"] = [{"type": "greeting", "subtype": "", "target": "assistant", "strength": 1.0, "confidence": 1.0}]
            result["primary_act"] = 0
            result["questions"] = []
            # Conserver les requêtes décodées ici est volontaire : une requête hallucinéee par
            # le codec doit encore atteindre la frontière d'autorisation, où ActionBus peut la
            # rejeter comme non confirmée par le texte brut. L'effacer ici masquerait le défaut.
            result["propositions"] = []
            intent = {key: 0.0 for key in result.get("intent_axes", {})}
            if intent:
                intent.update({"response_expected": 0.55, "social_contact": 1.0, "self_reference": 0.35})
                result["intent_axes"] = intent
            return rebuild_parametric(result)

        if not cls._has_greeting_marker(message):
            kept = [item for item in acts if item.get("type") != "greeting"]
            if kept and len(kept) != len(acts):
                old_primary = primary_speech_act(result)
                result["speech_acts"] = kept
                new_index = next((i for i, item in enumerate(kept) if item.get("type") == old_primary), 0)
                result["primary_act"] = new_index

        cls._sanitize_style_requests(result)
        cls._normalize_question_semantics(result)
        cls._sanitize_sender_state_leak(message, result)

        # Réparation sémantique bornée : un très court message que le décodeur lui-même
        # juge fortement absurde, sans proposition ni requête, est une réaction sociale
        # plutôt qu'une pseudo-question sur l'état de l'entité. On utilise ici les champs
        # sémantiques produits par le décodeur, pas une liste de mots français.
        pragmatics = result.get("pragmatics", {})
        absurdity = float(pragmatics.get("absurdity", 0.0)) if isinstance(pragmatics, dict) else 0.0
        short = len(_plain(message).split()) <= 4
        no_payload = not result.get("requests") and not result.get("propositions")
        if short and absurdity >= 0.60 and no_payload and "?" not in message:
            result["questions"] = []
            result["speech_acts"] = [
                {"type": "social_reaction", "subtype": "absurd_reaction", "target": "recent_context", "strength": 1.0, "confidence": max(0.75, float(result.get("decoder_confidence", 0.75)))}
            ]
            result["primary_act"] = 0
            intent = {key: 0.0 for key in result.get("intent_axes", {})}
            if intent:
                intent.update({
                    "response_expected": 0.45, "social_contact": max(0.75, absurdity),
                    "meta_conversation": 0.15,
                })
                result["intent_axes"] = intent
            relation = result.get("dialogue_relation")
            if isinstance(relation, dict):
                result["dialogue_relation"] = {"type": "reaction", "target_turn": "previous_assistant", "confidence": max(0.75, float(result.get("decoder_confidence", 0.75)))}
        return rebuild_parametric(result)


class AppraisalEngine:
    """Transforme les indices observables en appréciation du stimulus par l'entité.

    Cette étape ne choisit toujours pas un état émotionnel final. Elle calcule des propriétés
    du stimulus *pour l'entité* en tenant compte de sa sensibilité et de la relation, puis le
    StateResponseEngine applique les lois d'évolution aux variables d'état.
    """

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
        requested = any(bool(item.get("explicit")) and item.get("action") != "none" for item in requests)
        questioned = bool(questions) or speech_act == "question"

        # Une taquinerie familière n'a pas la même portée qu'une attaque. La familiarité
        # atténue donc sa contribution au threat sans pouvoir annuler une hostilité explicite.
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
            0.18 + 0.22 * intensity + 0.16 * goal_relevance
            + 0.10 * urgency + 0.08 * axis(decoded, "intent.correction_force")
        )
        if any(item.get("action") in {"remember", "create_file", "execute_command"} for item in requests):
            salience += 0.18

        references = decoded.get("references", [])
        ambiguous_refs = sum(1 for item in references if bool(item.get("ambiguous")))
        reference_ambiguity = min(1.0, ambiguous_refs / 3.0)

        return {
            "valence": max(-1.0, min(1.0, axis(decoded, "pragmatic.expressed_valence", float(pragmatics["expressed_valence"])))),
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
            "politeness": max(0.0, min(1.0, axis(decoded, "pragmatic.politeness", float(pragmatics.get("politeness", 0.0))))),
            "urgency": max(0.0, min(1.0, urgency)),
            "social_contact": max(0.0, min(1.0, axis(decoded, "intent.social_contact"))),
            "information_seeking": max(0.0, min(1.0, axis(decoded, "intent.information_seeking"))),
            "correction_force": max(0.0, min(1.0, axis(decoded, "intent.correction_force"))),
            "decoder_confidence": max(0.0, min(1.0, confidence)),
            "semantic_density": max(0.0, min(1.0, axis(decoded, "meta.semantic_density"))),
            "reference_ambiguity": reference_ambiguity,
            "repetition": repetition,
        }


class MemoryPolicy:
    """Décide dans le noyau si le message brut mérite un souvenir durable."""

    @staticmethod
    def decide(
        message: str, decoded: dict[str, Any], appraisal: dict[str, float], *, actor_id: str
    ) -> dict[str, Any]:
        request = first_request(decoded, "remember")
        source = _normalized(message)
        explicit_words = any(
            fragment in source
            for fragment in ("retiens", "souviens", "memorise", "garde en memoire")
        )
        explicit = bool(request and request.get("explicit") and explicit_words)
        speech_act = primary_speech_act(decoded)
        durable_statement = (
            speech_act in {"statement", "correction"}
            and bool(decoded.get("propositions"))
            and len(message) >= 32
            and appraisal["salience"] >= 0.48
        )
        store = bool(explicit or durable_statement)
        tags = ["communication", speech_act]
        for topic in decoded.get("topics", [])[:3]:
            normalized = str(topic).strip().lower().replace(" ", "_")[:60]
            if normalized:
                tags.append(normalized)
        return {
            "store": store,
            "kind": "semantic" if explicit else "episodic",
            "content": f"{actor_id} a écrit : {message}",
            "tags": list(dict.fromkeys(tags)),
            "reason": "explicit_request" if explicit else "durable_statement" if durable_statement else "not_durable",
        }
