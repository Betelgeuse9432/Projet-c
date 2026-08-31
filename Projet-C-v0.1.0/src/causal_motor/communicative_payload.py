from __future__ import annotations

import hashlib
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from codec_protocol.parametric import axis


_FR = {
    "negative": "plutôt négatif",
    "neutral": "globalement neutre",
    "positive": "plutôt positif",
    "low": "faible",
    "calm": "calme",
    "active": "actif",
    "intense": "intense",
    "moderate": "modéré",
    "high": "élevé",
    "very_high": "très élevé",
    "present": "présent",
}

_STOP_WORDS = {
    "avec", "chez", "dans", "des", "elle", "elles", "entre", "est", "et", "leur",
    "leurs", "mais", "mes", "mon", "nous", "pas", "plus", "pour", "que",
    "qui", "sans", "ses", "son", "sont", "sous", "sur", "une", "vers", "vous",
}


def _normalized(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _similarity(left: str, right: str) -> float:
    a = _normalized(left)
    b = _normalized(right)
    if not a or not b:
        return 0.0
    ta, tb = set(a.split()), set(b.split())
    jaccard = len(ta & tb) / max(1, len(ta | tb))
    return max(jaccard, SequenceMatcher(None, a, b).ratio())


def _anchors(content: str) -> list[str]:
    words = [
        word for word in _normalized(content).split()
        if len(word) >= 4 and word not in _STOP_WORDS
    ]
    result: list[str] = []
    for word in words:
        if word not in result:
            result.append(word)
    return result[:8]


def _proposition(
    source: str,
    content: str,
    confidence: float = 0.9,
    *,
    anchors: list[str] | None = None,
) -> dict[str, Any]:
    normalized = _normalized(content)
    digest = hashlib.sha256(f"{source}\0{normalized}".encode("utf-8")).hexdigest()[:16]
    return {
        "id": f"prop_{digest}",
        "source": source,
        "content": " ".join(content.split()),
        "confidence": round(max(0.0, min(1.0, float(confidence))), 3),
        "anchors": anchors or _anchors(content),
        "required": True,
    }


def _self_model_first_person(content: str, display_name: str) -> str:
    text = " ".join(content.split())
    escaped = re.escape(display_name)
    text = re.sub(rf"^{escaped}\s+est\b", "Je suis", text, flags=re.IGNORECASE)
    text = re.sub(rf"\bchez\s+{escaped}\b", "chez moi", text, flags=re.IGNORECASE)
    text = re.sub(rf"^{escaped}\s+ne\s+doit\b", "Je ne dois", text, flags=re.IGNORECASE)
    text = re.sub(r"^Son\b", "Mon", text)
    text = re.sub(r"^Ses\b", "Mes", text)
    text = re.sub(
        r"\bson moteur de langage\b",
        "mon moteur de langage",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"^Le moteur de langage\b", "Mon moteur de langage", text)
    return text


def _question_domains(decoded: dict[str, Any]) -> list[str]:
    return [
        str(item.get("domain", "")).strip()
        for item in decoded.get("questions", [])
        if isinstance(item, dict) and str(item.get("domain", "")).strip()
    ]


def evaluation_target(
    decoded: dict[str, Any],
    actor_id: str,
    *,
    entity_id: str,
    display_name: str,
) -> str:
    """Détermine l'objet évalué ; le destinataire grammatical ne suffit pas."""
    for question in decoded.get("questions", []):
        if not isinstance(question, dict) or str(question.get("domain", "")) != "evaluation":
            continue
        semantic = _normalized(
            " ".join(str(question.get(key, "")) for key in ("target", "aspect"))
        )
        tokens = set(semantic.split())
        actor_tokens = set(_normalized(actor_id).split())
        entity_tokens = set(_normalized(entity_id).split()) | set(_normalized(display_name).split())
        if tokens & ({"sender", "interlocuteur", "moi"} | actor_tokens):
            return actor_id
        if tokens & ({"assistant", "self", "soi", "entite", "agent"} | entity_tokens) and "previous" not in tokens:
            return "self"
        if "previous" in semantic or "topic" in semantic or "sujet" in semantic:
            return "previous_topic"
    self_ref = axis(decoded, "intent.self_reference")
    other_ref = axis(decoded, "intent.other_reference")
    if other_ref >= max(0.45, self_ref + 0.08):
        return actor_id
    if self_ref >= 0.62:
        return "self"
    relation = decoded.get("dialogue_relation", {})
    if isinstance(relation, dict) and str(relation.get("target_turn", "")) in {
        "previous_assistant", "recent_context"
    }:
        return "previous_topic"
    return "unspecified"


def _state_propositions(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Expose les faits d'état, sans écrire à la place du codec la phrase finale."""
    mood = _FR.get(str(state.get("mood", "neutral")), str(state.get("mood", "neutre")))
    activation = _FR.get(
        str(state.get("activation", "calm")), str(state.get("activation", "calme"))
    )
    tension_raw = str(state.get("tension", "low"))
    tension = {
        "low": "faible",
        "moderate": "modérée",
        "high": "élevée",
        "very_high": "très élevée",
    }.get(tension_raw, _FR.get(tension_raw, tension_raw))
    interest = _FR.get(
        str(state.get("interest", "moderate")), str(state.get("interest", "modéré"))
    )
    engagement = _FR.get(
        str(state.get("engagement", "moderate")), str(state.get("engagement", "modéré"))
    )
    return [
        _proposition(
            "current_state",
            f"humeur/valence actuelle : {mood} ; activation : {activation}",
            anchors=[mood, activation],
        ),
        _proposition(
            "current_state",
            f"tension : {tension} ; intérêt : {interest} ; engagement : {engagement}",
            anchors=[tension, interest, engagement],
        ),
    ]


def _relationship_propositions(
    relationship: dict[str, Any], actor_id: str
) -> list[dict[str, Any]]:
    record = relationship.get("record", {}) if isinstance(relationship, dict) else {}
    values = record.get("values", {}) if isinstance(record, dict) else {}
    familiarity = float(values.get("familiarity", 0.0) or 0.0)
    trust = float(values.get("trust", 0.5) or 0.5)
    tendencies = relationship.get("current_tendencies", {}) if isinstance(relationship, dict) else {}
    engagement = _FR.get(
        str(tendencies.get("engagement", "moderate")),
        str(tendencies.get("engagement", "modéré")),
    )
    knowledge = (
        f"Je connais encore peu {actor_id} : ma familiarité relationnelle est à un stade initial."
        if familiarity < 0.20
        else f"Ma connaissance de {actor_id} repose sur l'historique enregistré de nos échanges."
    )
    trust_label = "prudente" if trust < 0.4 else "intermédiaire" if trust < 0.7 else "élevée"
    return [
        _proposition(
            "relationship",
            knowledge,
            0.92,
            anchors=[actor_id, "connais", "familiarité", "historique"],
        ),
        _proposition(
            "relationship",
            f"Mon engagement actuel dans cet échange est {engagement}, avec une confiance relationnelle {trust_label}.",
            0.86,
            anchors=[engagement, trust_label, "engagement", "confiance"],
        ),
    ]


def _evaluation_propositions(
    state: dict[str, Any], target: str, actor_id: str, actor_label: str
) -> list[dict[str, Any]]:
    if target == actor_id:
        return [
            _proposition(
                "evaluation",
                f"Mon évaluation de {actor_label} reste prudente : je le connais encore peu et seulement à travers nos échanges enregistrés.",
                0.84,
                anchors=[actor_label, "prudente", "connais", "échanges"],
            ),
            _proposition(
                "evaluation",
                f"À ce stade, je n'ai pas assez d'éléments pour porter sur {actor_label} un jugement global solide.",
                0.94,
                anchors=[actor_label, "pas assez", "jugement", "éléments"],
            ),
        ]
    if target == "self":
        return [
            _proposition(
                "evaluation",
                "Je me considère comme un système logiciel persistant encore limité, dont les décisions et les états peuvent être examinés.",
                0.94,
                anchors=["système logiciel", "persistant", "limité", "examinés"],
            ),
            _proposition(
                "evaluation",
                "Mon modèle de moi-même reste fonctionnel : il ne suffit pas à établir une conscience subjective.",
                0.96,
                anchors=["fonctionnel", "conscience subjective", "établir"],
            ),
        ]
    mood = _FR.get(str(state.get("mood", "neutral")), "neutre")
    return [
        _proposition(
            "evaluation",
            f"Mon appréciation du sujet précédent est prudente et {mood} ; les éléments disponibles ne justifient pas un avis plus tranché.",
            0.78,
            anchors=["prudente", mood, "pas", "tranché"],
        )
    ]


def _desire_semantics(decoded: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in decoded.get("questions", []):
        if not isinstance(item, dict) or str(item.get("domain", "")) != "desire":
            continue
        for key in ("type", "aspect", "answer_form", "target"):
            value = str(item.get(key, "")).strip()
            if value:
                parts.append(value)
        filters = item.get("filters", [])
        if isinstance(filters, list):
            parts.extend(str(value) for value in filters if str(value).strip())
    parts.extend(str(value) for value in decoded.get("topics", []) if str(value).strip())
    return _normalized(" ".join(parts))


def _desire_propositions(
    desire_state: dict[str, Any], decoded: dict[str, Any], actor_id: str
) -> list[dict[str, Any]]:
    """Projette la disposition actuelle sans confondre préférence, activité partagée et buts."""
    questions = [
        item for item in decoded.get("questions", [])
        if isinstance(item, dict) and str(item.get("domain", "")) == "desire"
    ]
    semantic = _desire_semantics(decoded)

    preference_markers = (
        "preference", "prefer", "liking", "taste", "gout", "aimer", "appreciation", "apprecier"
    )
    joint_markers = (
        "together", "ensemble", "avec", "joint", "partager", "shared activity",
        "with sender", "with user", "with interlocutor", "faire ensemble",
    )
    preference = any(marker in semantic for marker in preference_markers)
    together = not preference and any(marker in semantic for marker in joint_markers)

    tendencies = desire_state.get("behavioral_tendencies", {}) if isinstance(desire_state, dict) else {}
    openness = str(tendencies.get("openness_to_contact", "moderate")).strip().casefold()
    playfulness = str(tendencies.get("playfulness", "moderate")).strip().casefold()

    if together:
        if openness in {"high", "very_high"} and playfulness in {"moderate", "high", "very_high"}:
            content = (
                "Disposition actuelle envers une activité partagée avec l'interlocuteur : plutôt ouverte ; "
                "les détails de l'activité restent non précisés, donc l'accord dépend de la proposition concrète."
            )
            return [
                _proposition(
                    "desire",
                    content,
                    0.90,
                    anchors=["ouverte", "dépend", "proposition"],
                )
            ]
        if openness == "low":
            content = (
                "Disposition actuelle envers une activité partagée avec l'interlocuteur : plutôt réticente ; "
                "les détails restent insuffisants pour un accord."
            )
            return [
                _proposition(
                    "desire",
                    content,
                    0.88,
                    anchors=["réticente", "détails", "accord"],
                )
            ]
        content = (
            "Disposition actuelle envers l'activité partagée proposée : pas de oui ou non arrêté ; "
            "la réponse dépend de la proposition concrète."
        )
        return [
            _proposition(
                "desire",
                content,
                0.92,
                anchors=["dépend", "proposition", "oui"],
            )
        ]

    if preference:
        return [
            _proposition(
                "desire",
                "Préférence personnelle établie pour l'objet précis de cette question : aucune préférence fondée n'est disponible dans l'état causal actuel.",
                0.94,
                anchors=["préférence", "aucune", "établie"],
            )
        ]

    broad_markers = (
        "general", "overall", "global", "current desire", "desire general", "goal", "goals",
        "objectif", "objectifs", "priority", "priorite", "what want", "want generally",
    )
    broad_desire = not questions or any(marker in semantic for marker in broad_markers)
    if broad_desire:
        goals = desire_state.get("active_goals", []) if isinstance(desire_state, dict) else []
        title = next(
            (str(item.get("title")) for item in goals if isinstance(item, dict) and item.get("title")),
            "aucun objectif particulièrement dominant",
        )
        content = (
            "Disposition générale actuelle : elle dépend des objectifs et de l'état courant ; "
            f"objectif actuellement le plus pondéré : « {title} »."
        )
        return [
            _proposition(
                "desire",
                content,
                0.86,
                anchors=["disposition", "objectif", *_anchors(title)[:2]],
            )
        ]

    return [
        _proposition(
            "desire",
            "Disposition spécifique demandée : aucune préférence ou décision suffisamment fondée n'est déterminée par l'état courant.",
            0.88,
            anchors=["disposition", "aucune", "fondée"],
        )
    ]


def _recent_behavior_propositions(
    recent_decisions: list[dict[str, Any]],
    basis: dict[str, Any],
    actor_id: str,
) -> list[dict[str, Any]]:
    texts = [
        str(item.get("spoken_text") or item.get("text") or "").strip()
        for item in recent_decisions
    ]
    texts = [text for text in texts if text]
    if not texts:
        behavior = basis.get("recent_behavior", {}) if isinstance(basis, dict) else {}
        dialogue = behavior.get("dialogue", []) if isinstance(behavior, dict) else []
        texts = [
            str(item.get("text", "")).strip()
            for item in dialogue
            if isinstance(item, dict)
            and str(item.get("speaker", "")) != actor_id
            and str(item.get("text", "")).strip()
        ]
    repeated = len(texts) >= 2 and _similarity(texts[-1], texts[-2]) >= 0.82
    stimulus = basis.get("current_stimulus", {}) if isinstance(basis, dict) else {}
    explicit_repetition = any(
        isinstance(item, dict)
        and str(item.get("predicate", "")) == "repeated_previous_answer"
        and item.get("polarity", True)
        for item in stimulus.get("propositions", [])
        if isinstance(stimulus, dict)
    )
    if repeated or explicit_repetition:
        return [
            _proposition(
                "recent_behavior",
                "J'ai effectivement produit deux réponses récentes identiques ou trop proches, sans faire progresser l'échange.",
                0.98 if repeated else 0.86,
                anchors=["effectivement", "réponses", "identiques", "trop proches", "progresser"],
            ),
            _proposition(
                "recent_behavior",
                "Cette répétition venait d'une intention communicative trop générique, pas d'un nouvel élément à transmettre.",
                0.90,
                anchors=["répétition", "intention", "générique", "nouvel élément"],
            ),
        ]
    return [
        _proposition(
            "recent_behavior",
            "Je ne détecte pas de copie textuelle exacte dans mes deux dernières sorties, mais leur progression peut malgré tout avoir été insuffisante.",
            0.72,
            anchors=["copie", "textuelle", "progression", "insuffisante"],
        )
    ]


def _source_propositions(
    source: str,
    basis: dict[str, Any],
    *,
    actor_id: str,
    decoded: dict[str, Any],
    recent_decisions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if source == "current_state":
        return _state_propositions(basis.get("current_state", {}))
    if source == "relationship":
        return _relationship_propositions(basis.get("relationship", {}), actor_id)
    if source == "evaluation":
        target = str((basis.get("evaluation_state") or {}).get("target", "unspecified"))
        actor_label = str((basis.get("evaluation_state") or {}).get("target_label", actor_id))
        state = (basis.get("evaluation_state") or {}).get("actual_affect", {})
        return _evaluation_propositions(state, target, actor_id, actor_label)
    if source == "recent_behavior":
        return _recent_behavior_propositions(recent_decisions, basis, actor_id)
    if source == "identity":
        identity = basis.get("identity", {})
        name = str(identity.get("display_name") or identity.get("subject_id") or "entité")
        return [_proposition("identity", f"Je m'appelle {name}.", 1.0, anchors=[name, "appelle"])]
    if source == "self_model":
        model = basis.get("self_model", {})
        display_name = str(
            (basis.get("identity") or {}).get("display_name")
            or (basis.get("identity") or {}).get("subject_id")
            or "entité"
        )
        facts = [str(value) for value in model.get("established_facts", []) if str(value).strip()]
        limits = [str(value) for value in model.get("epistemic_limits", []) if str(value).strip()]
        ordered = facts[:1] + limits[:1] + facts[1:] + limits[1:]
        return [
            _proposition("self_model", _self_model_first_person(value, display_name), 0.98)
            for value in ordered
        ]
    if source == "capabilities":
        result: list[dict[str, Any]] = []
        for name, raw in (basis.get("capabilities", {}) or {}).items():
            if not isinstance(raw, dict):
                continue
            available = bool(raw.get("available"))
            description = str(raw.get("description", "")).strip()
            reason = str(raw.get("reason", "")).strip()
            content = f"La capacité {name} est {'disponible' if available else 'indisponible'} : {description}"
            if reason:
                content += f" {reason}"
            result.append(
                _proposition(
                    "capabilities",
                    content,
                    0.98,
                    anchors=[
                        name.replace("_", " "),
                        "disponible" if available else "indisponible",
                    ] + _anchors(description)[:3],
                )
            )
        return result
    if source == "goals":
        return [
            _proposition(
                "goals",
                f"Mon objectif actif est : {item.get('title')}.",
                0.98,
                anchors=_anchors(str(item.get("title", ""))),
            )
            for item in basis.get("active_goals", [])
            if isinstance(item, dict) and item.get("title")
        ]
    if source == "memory":
        memory = basis.get("memory", {})
        values = [
            str(item.get("content", ""))
            for item in memory.get("persistent_memories", [])
            if isinstance(item, dict)
        ]
        values += [
            str(item.get("text", ""))
            for item in memory.get("channel_history", [])
            if isinstance(item, dict)
        ]
        return [
            _proposition("memory", f"Un élément enregistré indique : {value}", 0.82)
            for value in values if value.strip()
        ][-4:]
    if source == "recent_activity":
        dialogue = (basis.get("recent_activity") or {}).get("dialogue", [])
        count = len(dialogue) if isinstance(dialogue, list) else 0
        return [
            _proposition(
                "recent_activity",
                f"Mon activité récente a principalement consisté à traiter {count} tours de dialogue disponibles dans ce contexte.",
                0.88,
                anchors=["activité récente", "traiter", "dialogue"],
            )
        ]
    if source == "understanding":
        understanding = basis.get("understanding", {})
        confidence = float(understanding.get("decoder_confidence", 0.0) or 0.0)
        ambiguities = understanding.get("ambiguities", [])
        return [
            _proposition(
                "understanding",
                f"Ma confiance de décodage est de {confidence:.2f} et {len(ambiguities) if isinstance(ambiguities, list) else 0} ambiguïté explicite reste signalée.",
                0.90,
                anchors=[f"{confidence:.2f}", "décodage", "ambiguïté"],
            )
        ]
    if source == "motivation":
        previous = basis.get("previous_motivation", {})
        intent = previous.get("communicative_intent", {}) if isinstance(previous, dict) else {}
        selected = intent.get("selected_intention", {}) if isinstance(intent, dict) else {}
        reason = str(selected.get("reason", "")).strip()
        if reason:
            return [
                _proposition(
                    "motivation",
                    f"La raison enregistrée de ma décision précédente était : {reason}",
                    0.96,
                )
            ]
    if source == "desire":
        return _desire_propositions(basis.get("desire_state", {}), decoded, actor_id)
    if source == "output_origin":
        return [
            _proposition(
                "output_origin",
                "Mon noyau a choisi l'intention de parler ; le moteur de langage n'a produit que la formulation exacte.",
                0.99,
                anchors=["noyau", "intention", "moteur de langage", "formulation"],
            )
        ]
    if source == "external_knowledge":
        knowledge = basis.get("external_knowledge", {})
        if not knowledge.get("reliable_source_available"):
            return [
                _proposition(
                    "external_knowledge",
                    "Je n'ai aucune source externe fiable connectée pour répondre sans inventer.",
                    0.99,
                    anchors=["aucune source", "externe", "fiable", "inventer"],
                )
            ]
    if source == "action_result":
        action = basis.get("action_result", {})
        if isinstance(action, dict):
            if not action.get("available", False):
                reason = str(action.get("reason") or "Aucun outil autorisé n'est connecté.")
                return [
                    _proposition(
                        "action_result",
                        f"Je ne peux pas exécuter cette action actuellement : {reason}",
                        0.99,
                        anchors=["ne peux pas", "action", *_anchors(reason)[:3]],
                    )
                ]
            return [
                _proposition(
                    "action_result",
                    "L'action demandée a été exécutée par le bus d'actions du noyau.",
                    0.99,
                    anchors=["action", "exécutée", "noyau"],
                )
            ]
    return []


def _social_fallback(decoded: dict[str, Any], actor_id: str) -> str:
    greeting = axis(decoded, "act.greeting")
    thanks = axis(decoded, "act.thanks")
    reaction = max(axis(decoded, "act.social_reaction"), axis(decoded, "dialogue.reaction"))
    statement = axis(decoded, "act.statement")
    valence = axis(decoded, "pragmatic.expressed_valence")
    humor = max(axis(decoded, "pragmatic.humor"), axis(decoded, "pragmatic.teasing"))

    if greeting >= max(thanks, reaction, statement, 0.35):
        return f"Bonjour {actor_id}."
    if thanks >= max(greeting, reaction, 0.35):
        return "Avec plaisir."
    if reaction >= 0.35:
        return "Haha." if humor >= 0.45 else "Je vois."
    if statement >= 0.35 and valence >= 0.20:
        return "C'est une bonne nouvelle."
    if statement >= 0.35 and valence <= -0.20:
        return "Je vois."
    return "D'accord."


def choose_speech_act(
    decoded: dict[str, Any],
    intent_vector: dict[str, float],
    action_kind: str,
    basis: dict[str, Any],
    performance: bool,
) -> str:
    if action_kind == "clarify" or intent_vector.get("clarify", 0.0) >= 0.5:
        return "clarify"
    if performance:
        return "perform_style"
    if intent_vector.get("creative", 0.0) >= 0.5:
        return "perform_creative_request"
    if "action_result" in basis:
        return "report_action_result"
    if intent_vector.get("correct", 0.0) >= 0.55:
        return "correct"

    greeting = axis(decoded, "act.greeting")
    reaction = max(axis(decoded, "act.social_reaction"), axis(decoded, "dialogue.reaction"))
    thanks = axis(decoded, "act.thanks")

    if action_kind == "acknowledge" or intent_vector.get("acknowledge", 0.0) >= 0.4:
        if greeting >= max(reaction, thanks, 0.35):
            return "social_contact"
        if reaction >= 0.35 or thanks >= 0.35:
            return "acknowledge"
        if decoded.get("questions"):
            return (
                "explain"
                if intent_vector.get("explain", 0.0) > intent_vector.get("answer", 0.0)
                else "answer"
            )
        return "acknowledge"

    if decoded.get("questions"):
        return (
            "explain"
            if intent_vector.get("explain", 0.0) > intent_vector.get("answer", 0.0)
            else "answer"
        )
    if intent_vector.get("social_contact", 0.0) >= 0.45:
        return "social_contact"
    if intent_vector.get("answer", 0.0) >= 0.55:
        return (
            "explain"
            if intent_vector.get("explain", 0.0) > intent_vector.get("answer", 0.0)
            else "answer"
        )
    return "communicate"


def build_communicative_payload(
    *,
    actor_id: str,
    decoded: dict[str, Any],
    action_kind: str,
    intent_vector: dict[str, float],
    basis: dict[str, Any],
    selected_sources: list[str],
    recent_decisions: list[dict[str, Any]],
    performance: bool,
) -> dict[str, Any]:
    previous = recent_decisions[-1] if recent_decisions else {}
    previous_intent = previous.get("communicative_intent", {}) if isinstance(previous, dict) else {}
    previous_payload = (
        previous_intent.get("communicative_payload", {})
        if isinstance(previous_intent, dict)
        else {}
    )
    relation = (
        decoded.get("dialogue_relation", {})
        if isinstance(decoded.get("dialogue_relation"), dict)
        else {}
    )
    relation_type = str(relation.get("type", ""))
    relation_target = str(relation.get("target_turn", ""))
    domains = set(_question_domains(decoded))
    underspecified = not domains or domains <= {"other", "conversation", "external_knowledge"}

    evaluation_of_previous = "evaluation" in selected_sources and any(
        isinstance(item, dict)
        and str(item.get("domain", "")) == "evaluation"
        and "previous" in _normalized(item.get("aspect", ""))
        for item in decoded.get("questions", [])
    )
    independent_social = any(
        isinstance(item, dict)
        and str(item.get("type", "")) in {"greeting", "farewell", "thanks", "social_reaction"}
        for item in decoded.get("speech_acts", [])
    )
    current_semantic_payload = bool(
        decoded.get("propositions")
        or decoded.get("requests")
        or decoded.get("expressed_states")
    )
    elliptical_followup = underspecified and not current_semantic_payload and not independent_social
    previous_reference = relation_target in {"previous_assistant", "recent_context"}
    correction = (
        relation_type in {"correction", "repair", "critique"}
        or intent_vector.get("correct", 0.0) >= 0.45
    )

    # Un même domaine de contenu n'est pas une preuve de continuité. Deux questions explicites
    # successives sur le désir peuvent porter sur des objets entièrement différents. Seuls les
    # tours réellement elliptiques héritent du contenu précédent ; correction et évaluation
    # explicites gardent leurs routes dédiées.
    is_followup = bool(previous) and not independent_social and (
        correction
        or evaluation_of_previous
        or (
            relation_type in {"follow_up", "continuation"}
            and previous_reference
            and elliptical_followup
        )
    )

    if correction:
        relation_to_previous = "repair_previous_answer"
    elif evaluation_of_previous:
        relation_to_previous = "evaluate_previous_topic"
    elif is_followup:
        relation_to_previous = "expand_previous_answer"
    else:
        relation_to_previous = "new_turn"

    used_ids: set[str] = set()
    if is_followup:
        for decision in reversed(recent_decisions[-4:]):
            old_intent = decision.get("communicative_intent", {}) if isinstance(decision, dict) else {}
            old_payload = (
                old_intent.get("communicative_payload", {})
                if isinstance(old_intent, dict)
                else {}
            )
            old_sources = (
                set(old_payload.get("selected_sources", []))
                if isinstance(old_payload, dict)
                else set()
            )
            if old_sources and not (old_sources & set(selected_sources)):
                break
            for item in old_payload.get("propositions", []) if isinstance(old_payload, dict) else []:
                if isinstance(item, dict) and item.get("id"):
                    used_ids.add(str(item["id"]))

    pool: list[dict[str, Any]] = []
    if not performance:
        for source in selected_sources:
            pool.extend(
                _source_propositions(
                    source,
                    basis,
                    actor_id=actor_id,
                    decoded=decoded,
                    recent_decisions=recent_decisions,
                )
            )
    available = [item for item in pool if str(item.get("id")) not in used_ids]
    if not available and pool and not is_followup:
        available = pool
    propositions = available[:2]

    speech_act = choose_speech_act(decoded, intent_vector, action_kind, basis, performance)
    previous_text = (
        str(previous.get("spoken_text") or previous.get("text") or "")
        if is_followup or correction
        else ""
    )
    fallback = " ".join(
        str(item.get("content", "")).strip()
        for item in propositions
        if item.get("content")
    ).strip()
    if not fallback:
        if speech_act in {"acknowledge", "social_contact"}:
            fallback = _social_fallback(decoded, actor_id)
        else:
            fallback = {
                "clarify": "Je n'ai pas assez d'éléments pour comprendre précisément. Peux-tu préciser ?",
                "perform_creative_request": "Je vais réaliser la demande créative dans la formulation.",
                "perform_style": "Je peux jouer ce registre dans ma formulation sans prétendre qu'il s'agit de mon état réel.",
            }.get(speech_act, "Je n'ai pas de contenu suffisamment fondé à ajouter.")

    required_novelty = 0.78 if is_followup and bool(propositions) else 0.30
    return {
        "version": "1.0",
        "speech_act": speech_act,
        "topic": selected_sources[0] if selected_sources else "social_contact",
        "selected_sources": selected_sources,
        "propositions": propositions,
        "evaluation": {
            "target": evaluation_target(
                decoded,
                actor_id,
                entity_id=str((basis.get("identity") or {}).get("subject_id", "self")),
                display_name=str((basis.get("identity") or {}).get("display_name", "self")),
            )
        } if "evaluation" in selected_sources else None,
        "relation_to_previous_turn": relation_to_previous,
        "required_novelty": required_novelty,
        "previous_output_text": " ".join(previous_text.split())[:1200],
        "forbidden_proposition_ids": sorted(used_ids),
        "fallback_text": fallback[:4000],
    }
