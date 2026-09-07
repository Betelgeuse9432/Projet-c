from __future__ import annotations

import math
from typing import Any

from codec_protocol.parametric import axis


CONTENT_TO_OUTPUT_AXIS = {
    "current_state": "content_internal_state",
    "capabilities": "content_capabilities",
    "relationship": "content_relationship",
    "goals": "content_goals",
    "memory": "content_memory",
    "recent_activity": "content_recent_activity",
    "understanding": "content_understanding",
    "recent_behavior": "content_recent_behavior",
    "motivation": "content_motivation",
    "desire": "content_desire",
    "output_origin": "content_output_origin",
    "evaluation": "content_evaluation",
    "identity": "content_identity",
    "self_model": "content_self_model",
    "external_knowledge": "content_external_knowledge",
    "action_result": "content_action_result",
}


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _blend(domain_activation: float, intent_activation: float) -> float:
    """Fusionne preuve structurée et axe continu sans laisser un axe isolé dominer seul."""
    d = _clamp(domain_activation)
    i = _clamp(intent_activation)
    return _clamp(0.72 * d + 0.28 * i)


def _previous_content_prior(recent_decisions: list[dict[str, Any]]) -> dict[str, float]:
    if not recent_decisions:
        return {}
    intent = recent_decisions[-1].get("communicative_intent", {})
    vector = intent.get("intent_vector", {}) if isinstance(intent, dict) else {}
    if not isinstance(vector, dict):
        return {}
    result: dict[str, float] = {}
    for content_name, output_axis in CONTENT_TO_OUTPUT_AXIS.items():
        try:
            result[content_name] = _clamp(float(vector.get(output_axis, 0.0)))
        except (TypeError, ValueError):
            result[content_name] = 0.0
    return result


def _state_target_gate(decoded: dict[str, Any], self_ref: float, other_ref: float) -> float:
    """Autorise l'état interne seulement lorsqu'il est réellement la cible sémantique.

    `question_domain.internal_state` et `self_state_relevance` ne suffisent pas si le frame
    indique parallèlement que l'état appartient au sender. Les petits modèles ont justement
    tendance à confondre « je suis content » avec une pertinence de l'état de Nora parce que
    le message parle d'un état. La cible, pas le simple thème, décide donc l'ouverture.
    """
    state_questions = [
        item for item in decoded.get("questions", [])
        if isinstance(item, dict)
        and str(item.get("domain", "")).strip().casefold() == "internal_state"
    ]
    if state_questions:
        other_targets = {"sender", "user", "interlocutor", "interlocuteur"}
        targets = {
            str(item.get("target", "")).strip().casefold()
            for item in state_questions
            if str(item.get("target", "")).strip()
        }
        if targets and targets <= other_targets:
            return 0.0
        # Dans le protocole actuel, une question `internal_state` explicitement ciblée sur
        # autre chose que le sender vise l'entité destinataire. Le nom concret peut être
        # `assistant`, `self` ou directement l'identifiant d'entité (`nora`, `iris`, ...).
        if targets:
            return 1.0

    sender_state = any(
        isinstance(item, dict)
        and str(item.get("entity", "")).strip().casefold() in {
            "sender", "user", "interlocutor", "interlocuteur",
        }
        for item in decoded.get("expressed_states", [])
    )
    if sender_state and not state_questions:
        return _clamp(self_ref * (1.0 - 0.95 * other_ref))
    return _clamp(self_ref * (1.0 - 0.85 * other_ref))


def raw_content_scores(decoded: dict[str, Any], recent_decisions: list[dict[str, Any]] | None = None) -> dict[str, float]:
    """Projection continue du stimulus vers les contenus possibles de l’entité.

    Une dimension n'est pas une route. Elle reçoit une activation à partir de la structure
    linguistique et des axes continus. Les follow-ups réellement elliptiques peuvent hériter
    d'une partie du foyer précédent, sans recopier le texte précédent.
    """
    recent_decisions = recent_decisions or []
    scores = {
        "current_state": _blend(axis(decoded, "question_domain.internal_state"), axis(decoded, "intent.self_state_relevance")),
        "capabilities": _blend(axis(decoded, "question_domain.capabilities"), axis(decoded, "intent.capability_relevance")),
        "relationship": _blend(axis(decoded, "question_domain.relationship"), axis(decoded, "intent.relationship_relevance")),
        "goals": _blend(axis(decoded, "question_domain.goals"), axis(decoded, "intent.goal_relevance")),
        "memory": _blend(axis(decoded, "question_domain.past_event"), axis(decoded, "intent.memory_relevance")),
        "recent_activity": _blend(axis(decoded, "question_domain.recent_activity"), axis(decoded, "intent.activity_relevance")),
        "understanding": _blend(axis(decoded, "question_domain.language_understanding"), axis(decoded, "intent.understanding_relevance")),
        "recent_behavior": _blend(axis(decoded, "question_domain.recent_behavior"), max(axis(decoded, "intent.behavior_relevance"), axis(decoded, "intent.answer_relevance"))),
        "motivation": _blend(axis(decoded, "question_domain.motivation"), axis(decoded, "intent.motivation_relevance")),
        "desire": _blend(axis(decoded, "question_domain.desire"), axis(decoded, "intent.desire_relevance")),
        "output_origin": _blend(axis(decoded, "question_domain.output_origin"), axis(decoded, "intent.origin_relevance")),
        "evaluation": _blend(axis(decoded, "question_domain.evaluation"), axis(decoded, "intent.evaluation_relevance")),
        "external_knowledge": _blend(axis(decoded, "question_domain.external_knowledge"), axis(decoded, "intent.knowledge_relevance")),
    }
    repetition_claim = any(
        isinstance(item, dict)
        and str(item.get("predicate", "")) == "repeated_previous_answer"
        and bool(item.get("polarity", True))
        for item in decoded.get("propositions", [])
    )
    if repetition_claim:
        scores["recent_behavior"] = max(scores["recent_behavior"], 0.96)

    self_ref = axis(decoded, "intent.self_reference")
    other_ref = axis(decoded, "intent.other_reference")
    identity_q = axis(decoded, "question_type.identity_query")
    self_model_q = axis(decoded, "question_domain.self_model")

    # Le thème « état » n'autorise pas à parler de l'état de l'entité si la cible sémantique
    # est en réalité le sender. C'est la barrière qui manquait devant « je suis trop content ».
    scores["current_state"] = _clamp(
        scores["current_state"] * _state_target_gate(decoded, self_ref, other_ref)
    )

    name_only = any(
        isinstance(item, dict)
        and str(item.get("type", "")) == "identity_query"
        and str(item.get("aspect", "")).strip().casefold() in {"name", "display_name", "nom", "own_name"}
        for item in decoded.get("questions", [])
    )
    # Un domaine self_model produit par le codec n'est pas suffisant à lui seul. Le contenu
    # doit réellement porter sur l'entité. Cela évite qu'une question adressée à Nora mais
    # portant sur le sender ouvre automatiquement le modèle de soi de Nora.
    self_gate = _clamp(self_ref * (1.0 - 0.85 * other_ref))

    # Une évaluation centrée sur l’entité peut mobiliser son modèle de soi. Le critère est
    # d'abord la cible sémantique explicite. Pour les anciens décodages dont aspect reste
    # générique, une forte auto-référence sans référence concurrente à autrui conserve la
    # compatibilité. Une cible explicite sender/interlocutor/previous bloque ce pont.
    evaluation_aspects = {
        str(item.get("aspect", "")).strip().casefold()
        for item in decoded.get("questions", [])
        if isinstance(item, dict) and str(item.get("domain", "")) == "evaluation"
    }
    explicit_self_evaluation = "self" in evaluation_aspects
    explicit_non_self_evaluation = bool(evaluation_aspects & {
        "sender", "interlocutor", "previous_topic", "previous_event",
    })
    generic_self_evaluation = (
        not explicit_non_self_evaluation
        and not explicit_self_evaluation
        and self_ref >= 0.75
        and other_ref <= 0.35
    )

    self_evaluation_bridge = (
        axis(decoded, "question_domain.evaluation") * self_gate * 0.72
        if explicit_self_evaluation or generic_self_evaluation
        else 0.0
    )
    scores["identity"] = _clamp(identity_q * self_gate) if name_only else 0.0
    scores["self_model"] = _clamp(max(self_model_q * self_gate, self_evaluation_bridge)) if not name_only else 0.0

    # Continuité paramétrique : on n'hérite du foyer précédent que pour un vrai tour
    # elliptique. Une nouvelle proposition, un état explicitement exprimé par le sender,
    # une requête ou une réaction sociale constituent déjà un contenu courant et coupent
    # cette propagation. Sinon une phrase comme « mon projet avance » finit absurdement
    # par réactiver le self_model de la réponse précédente.
    continuity = max(axis(decoded, "dialogue.follow_up"), axis(decoded, "dialogue.continuation"))
    current_payload = bool(
        decoded.get("propositions")
        or decoded.get("requests")
        or decoded.get("expressed_states")
    )
    social_turn = max(
        axis(decoded, "act.greeting"),
        axis(decoded, "act.social_reaction"),
        axis(decoded, "act.thanks"),
        axis(decoded, "dialogue.reaction"),
    ) >= 0.45
    strongest = max(scores.values(), default=0.0)
    continuity_gain = _clamp(continuity * max(0.0, 0.68 - strongest) / 0.68)
    if continuity_gain > 0.0 and not current_payload and not social_turn:
        prior = _previous_content_prior(recent_decisions)
        for name, previous in prior.items():
            if name in scores:
                scores[name] = _clamp(max(scores[name], 0.82 * continuity_gain * previous))

    return scores


def compete_content(
    raw_scores: dict[str, float],
    *,
    action_kind: str,
    forced_action_result: bool = False,
    max_winners: int = 2,
) -> dict[str, Any]:
    """Compétition winner-take-most entre contenus possibles.

    Le résultat reste continu, mais la latéralisation évite qu'une douzaine de domaines
    vaguement pertinents traversent tous la frontière entité→langage.
    """
    gate = {"communicate": 1.0, "clarify": 0.18, "acknowledge": 0.28}.get(action_kind, 1.0)
    gated = {name: _clamp(value * gate) for name, value in raw_scores.items()}
    if forced_action_result:
        gated["action_result"] = 1.0

    strongest = max(gated.values(), default=0.0)
    if strongest <= 0.0:
        return {"raw": raw_scores, "gated": gated, "selected": {}, "ranking": []}

    # Inhibition latérale douce. Deux contenus de force comparable peuvent survivre ;
    # les activations secondaires nettement plus faibles s'effondrent rapidement.
    beta = 5.0
    competitive: dict[str, float] = {}
    for name, score in gated.items():
        relative = math.exp(beta * (score - strongest))
        competitive[name] = _clamp(score * relative)

    ranked = sorted(competitive.items(), key=lambda item: item[1], reverse=True)
    selected: dict[str, float] = {}
    relative_floor = max(0.20, 0.52 * strongest)
    for name, comp in ranked:
        original = gated.get(name, 0.0)
        if len(selected) >= max_winners:
            break
        if original < relative_floor or comp < 0.08:
            continue
        selected[name] = original

    if forced_action_result:
        selected["action_result"] = 1.0

    return {
        "raw": {k: round(v, 6) for k, v in raw_scores.items()},
        "gated": {k: round(v, 6) for k, v in gated.items()},
        "selected": {k: round(v, 6) for k, v in selected.items()},
        "ranking": [{"content": k, "activation": round(v, 6)} for k, v in ranked[:6]],
    }
