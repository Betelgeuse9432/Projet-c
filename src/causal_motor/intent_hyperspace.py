from __future__ import annotations

from typing import Any

from codec_protocol.output_intent import HYPER_INTENT_AXES
from codec_protocol.parametric import axis

from .models import CandidateAction


_HYPER_AXES = set(HYPER_INTENT_AXES)


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _put(values: dict[str, float], name: str, value: float) -> None:
    if name not in _HYPER_AXES:
        return
    values[name] = max(values.get(name, 0.0), _clamp(value))


def _relation_value(record: dict[str, Any] | None, name: str, default: float = 0.5) -> float:
    source = (record or {}).get("values", {}) if isinstance(record, dict) else {}
    try:
        return _clamp(float(source.get(name, default)))
    except (TypeError, ValueError):
        return _clamp(default)


def _band_value(value: Any, mapping: dict[str, float], default: float = 0.5) -> float:
    return _clamp(mapping.get(str(value or "").strip().casefold(), default))


def _projection_numbers(projection: dict[str, Any]) -> dict[str, float]:
    affect = projection.get("actual_affect", {}) if isinstance(projection.get("actual_affect"), dict) else {}
    style = projection.get("expression_style", {}) if isinstance(projection.get("expression_style"), dict) else {}
    tendencies = projection.get("behavioral_tendencies", {}) if isinstance(projection.get("behavioral_tendencies"), dict) else {}
    relationship = projection.get("relationship", {}) if isinstance(projection.get("relationship"), dict) else {}

    intensity = {"low": 0.16, "present": 0.38, "moderate": 0.46, "high": 0.72, "very_high": 0.92,
                 "calm": 0.34, "active": 0.68, "intense": 0.92}
    style_strength = {
        "reserved": 0.22, "measured": 0.42, "warm": 0.70, "very_warm": 0.90,
        "indirect": 0.24, "balanced": 0.52, "direct": 0.76, "very_direct": 0.93,
        "serious": 0.18, "light": 0.42, "playful": 0.70, "very_playful": 0.92,
        "soft": 0.28, "assertive": 0.74, "firm": 0.92,
        "terse": 0.18, "concise": 0.38, "moderate": 0.58, "expanded": 0.84,
        "informal": 0.86, "casual": 0.70, "polite": 0.42, "formal": 0.16,
    }
    stage = {"initial": 0.10, "developing": 0.38, "established": 0.67, "close": 0.90}

    mood = str(affect.get("mood", "neutral")).casefold()
    return {
        "positive_mood": 0.72 if mood == "positive" else 0.12 if mood == "negative" else 0.36,
        "negative_mood": 0.72 if mood == "negative" else 0.12 if mood == "positive" else 0.30,
        "activation": _band_value(affect.get("activation"), intensity, 0.40),
        "tension": _band_value(affect.get("tension"), intensity, 0.20),
        "amusement": _band_value(affect.get("amusement"), intensity, 0.12),
        "irritation": _band_value(affect.get("irritation"), intensity, 0.10),
        "confusion": _band_value(affect.get("confusion"), intensity, 0.10),
        "interest": _band_value(affect.get("interest"), intensity, 0.42),
        "engagement": _band_value(affect.get("engagement"), intensity, 0.46),
        "warmth": _band_value(style.get("warmth"), style_strength, 0.52),
        "directness": _band_value(style.get("directness"), style_strength, 0.52),
        "playfulness": _band_value(style.get("playfulness"), style_strength, 0.35),
        "assertiveness": _band_value(style.get("assertiveness"), style_strength, 0.52),
        "verbosity": _band_value(style.get("verbosity"), style_strength, 0.50),
        "informality": _band_value(style.get("formality"), style_strength, 0.55),
        "curiosity": _band_value(tendencies.get("curiosity"), intensity, 0.48),
        "openness": _band_value(tendencies.get("openness_to_contact"), intensity, 0.45),
        "familiarity": _band_value(relationship.get("stage"), stage, 0.10),
    }


def _question_targets(decoded: dict[str, Any]) -> set[str]:
    result: set[str] = set()
    for key in ("questions", "speech_acts", "requests"):
        items = decoded.get(key, [])
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict):
                target = str(item.get("target", "")).strip().casefold()
                if target:
                    result.add(target)
    return result


def _apply_target_axes(
    values: dict[str, float],
    decoded: dict[str, Any],
    *,
    actor_id: str,
    subject_id: str,
    display_name: str,
    source_scores: dict[str, float],
) -> None:
    targets = _question_targets(decoded)
    self_names = {"self", "assistant", "agent", "entite", "entité", subject_id.casefold(), display_name.casefold()}
    actor_names = {"sender", "user", "interlocutor", "interlocuteur", actor_id.casefold()}
    self_ref = axis(decoded, "intent.self_reference")
    other_ref = axis(decoded, "intent.other_reference")

    if targets & self_names or self_ref >= 0.55 or source_scores.get("self_model", 0.0) > 0.0 or source_scores.get("current_state", 0.0) > 0.0:
        _put(values, "target.self", max(self_ref, source_scores.get("self_model", 0.0), source_scores.get("current_state", 0.0), 0.55))
    if targets & actor_names or other_ref >= 0.55:
        _put(values, "target.interlocutor", max(other_ref, 0.65))
    if source_scores.get("relationship", 0.0) > 0.0 or axis(decoded, "intent.relationship_relevance") >= 0.45:
        _put(values, "target.relationship", max(source_scores.get("relationship", 0.0), axis(decoded, "intent.relationship_relevance")))
    if axis(decoded, "intent.memory_relevance") >= 0.45:
        _put(values, "target.past_event", axis(decoded, "intent.memory_relevance"))
    relation = decoded.get("dialogue_relation", {}) if isinstance(decoded.get("dialogue_relation"), dict) else {}
    if str(relation.get("target_turn", "")) == "previous_assistant":
        _put(values, "target.previous_utterance", max(0.55, float(relation.get("confidence", 0.0) or 0.0)))
    if not any(name.startswith("target.") for name in values):
        if decoded.get("topics"):
            _put(values, "target.current_topic", 0.62)
        else:
            _put(values, "target.unspecified", 0.50)


def stimulus_intent_axes(
    *,
    candidate: CandidateAction,
    decoded: dict[str, Any],
    projection: dict[str, Any],
    relationship_record: dict[str, Any] | None,
    source_scores: dict[str, float],
    actor_id: str,
    subject_id: str,
    display_name: str,
    has_reliable_basis: bool = True,
) -> dict[str, float]:
    """Produit directement des activations v3 depuis le contexte causal courant.

    Cette fonction ne choisit aucun contenu factuel. Elle détermine uniquement ce que l'entité
    cherche à faire communicativement, avec quelle posture, quelle dynamique relationnelle et
    quelle cible. Les axes peuvent donc varier même lorsque deux phrases finales sont identiques.
    """
    values: dict[str, float] = {}
    p = _projection_numbers(projection)
    utility = _clamp(candidate.utility)
    kind = candidate.kind

    response_expected = axis(decoded, "intent.response_expected")
    information = axis(decoded, "intent.information_seeking")
    explanation = axis(decoded, "intent.explanation_seeking")
    confirmation = axis(decoded, "intent.confirmation_seeking")
    correction = axis(decoded, "intent.correction_force")
    social = axis(decoded, "intent.social_contact")
    ambiguity = max(axis(decoded, "meta.ambiguity_load"), axis(decoded, "meta.reference_ambiguity"))
    decoder_confidence = axis(decoded, "meta.decoder_confidence", float(decoded.get("decoder_confidence", 0.5) or 0.5))
    user_valence = axis(decoded, "pragmatic.expressed_valence")
    user_warmth = axis(decoded, "pragmatic.warmth", 0.5)
    hostility = axis(decoded, "pragmatic.hostility")
    humor = axis(decoded, "pragmatic.humor")
    teasing = axis(decoded, "pragmatic.teasing")
    uncertainty_signal = axis(decoded, "pragmatic.uncertainty")

    greeting = axis(decoded, "act.greeting")
    thanks = axis(decoded, "act.thanks")
    reaction = axis(decoded, "act.social_reaction")
    question = axis(decoded, "act.question")
    request = axis(decoded, "act.request")
    statement = axis(decoded, "act.statement")

    _put(values, "control.communicate", utility if kind != "silence" else 0.0)
    _put(values, "control.silence", utility if kind == "silence" else 0.0)
    if kind == "clarify":
        _put(values, "act.clarify", utility)
        _put(values, "act.ask", max(0.70 * utility, ambiguity))
        _put(values, "epistemic.seek_information", max(0.72 * utility, ambiguity))
        _put(values, "epistemic.question_openness", max(0.60, p["curiosity"]))
    elif kind == "acknowledge":
        _put(values, "act.acknowledge", utility)
    elif kind == "communicate":
        _put(values, "act.answer", _clamp(0.52 * response_expected + 0.38 * information + 0.10 * question))

    _put(values, "act.greet", greeting * max(0.62, p["warmth"]))
    _put(values, "act.thank", thanks)
    _put(values, "act.react", max(reaction, 0.55 * statement * abs(user_valence)))
    _put(values, "act.ask", max(values.get("act.ask", 0.0), 0.62 * ambiguity if kind == "clarify" else 0.0))
    _put(values, "act.request", request * 0.30)
    _put(values, "act.confirm", confirmation * p["assertiveness"])
    _put(values, "act.explain", explanation * max(0.55, p["engagement"]))
    _put(values, "act.correct", correction * p["assertiveness"])
    if source_scores.get("evaluation", 0.0) > 0.0:
        _put(values, "act.evaluate", source_scores["evaluation"])
    if source_scores.get("desire", 0.0) > 0.0:
        _put(values, "act.express_desire", source_scores["desire"])
    if source_scores.get("current_state", 0.0) > 0.0 or source_scores.get("self_model", 0.0) > 0.0:
        _put(values, "act.disclose", max(source_scores.get("current_state", 0.0), source_scores.get("self_model", 0.0)))

    positive_user = _clamp(max(0.0, user_valence))
    negative_user = _clamp(max(0.0, -user_valence))
    supportive_drive = _clamp(0.52 * p["warmth"] + 0.28 * user_warmth + 0.20 * _relation_value(relationship_record, "warmth", 0.5))
    _put(values, "act.congratulate", statement * positive_user * supportive_drive * 0.72)
    _put(values, "act.encourage", statement * max(positive_user, 0.70 * negative_user) * supportive_drive * 0.58)
    _put(values, "act.comfort", negative_user * supportive_drive * 0.70)
    _put(values, "act.reassure", negative_user * (1.0 - hostility) * supportive_drive * 0.46)
    _put(values, "act.joke", max(humor, teasing) * p["playfulness"] * 0.78)
    _put(values, "act.tease", teasing * p["playfulness"] * _relation_value(relationship_record, "safety", 0.5))

    relation = decoded.get("dialogue_relation", {}) if isinstance(decoded.get("dialogue_relation"), dict) else {}
    relation_type = str(relation.get("type", "")).strip().casefold()
    relation_strength = _clamp(float(relation.get("confidence", 0.55) or 0.55))
    discourse_map = {
        "new_topic": "discourse.new_turn", "continuation": "discourse.continue",
        "follow_up": "discourse.follow_up", "reaction": "discourse.react_previous",
        "correction": "discourse.repair", "answer": "discourse.answer_previous",
        "clarification": "discourse.repair", "topic_shift": "discourse.shift_topic",
    }
    if relation_type in discourse_map:
        _put(values, discourse_map[relation_type], relation_strength)
    if confirmation > 0.0:
        _put(values, "discourse.reaffirm", confirmation * max(0.50, p["assertiveness"]))
    if explanation > 0.0:
        _put(values, "discourse.elaborate", explanation * p["verbosity"])
    if correction > 0.0:
        _put(values, "discourse.reframe", correction * 0.62)

    internal_uncertainty = _clamp(0.42 * p["confusion"] + 0.34 * uncertainty_signal + 0.24 * (1.0 - decoder_confidence))
    _put(values, "epistemic.uncertainty", internal_uncertainty)
    _put(values, "epistemic.tentative", internal_uncertainty * 0.82)
    _put(values, "epistemic.confidence", _clamp(decoder_confidence * (1.0 - 0.55 * internal_uncertainty)))
    _put(values, "epistemic.certainty", confirmation * (1.0 - 0.55 * internal_uncertainty))
    _put(values, "epistemic.evidence_based", max(information, explanation) * (0.80 if has_reliable_basis else 0.30))
    _put(values, "epistemic.commitment_to_truth", max(information, explanation, correction) * 0.72)
    if not has_reliable_basis and axis(decoded, "intent.knowledge_relevance") >= 0.35:
        _put(values, "epistemic.knowledge_limit", axis(decoded, "intent.knowledge_relevance"))
        _put(values, "epistemic.ignorance", axis(decoded, "intent.knowledge_relevance") * 0.72)

    if source_scores.get("evaluation", 0.0) > 0.0:
        evaluation_strength = source_scores["evaluation"]
        if p["positive_mood"] > p["negative_mood"] + 0.12:
            _put(values, "evaluative.positive_evaluation", evaluation_strength * p["positive_mood"])
            _put(values, "evaluative.approval", evaluation_strength * 0.66)
        elif p["negative_mood"] > p["positive_mood"] + 0.12:
            _put(values, "evaluative.negative_evaluation", evaluation_strength * p["negative_mood"])
            _put(values, "evaluative.disapproval", evaluation_strength * 0.52)
        else:
            _put(values, "evaluative.neutral_evaluation", evaluation_strength * 0.72)
    _put(values, "evaluative.surprise", axis(decoded, "pragmatic.surprise") * 0.55)
    _put(values, "evaluative.relevance", max(response_expected, information, social) * p["interest"])

    rel_warmth = _relation_value(relationship_record, "warmth", 0.5)
    trust = _relation_value(relationship_record, "trust", 0.5)
    attachment = _relation_value(relationship_record, "attachment", 0.2)
    reciprocity = _relation_value(relationship_record, "reciprocity", 0.4)
    safety = _relation_value(relationship_record, "safety", 0.5)
    conflict = _relation_value(relationship_record, "conflict", 0.0)
    _put(values, "relation.affiliation", social * _clamp(0.45 * p["warmth"] + 0.35 * rel_warmth + 0.20 * p["openness"]))
    _put(values, "relation.reciprocity", max(greeting, thanks, reaction, social) * reciprocity)
    _put(values, "relation.trust_display", trust * p["warmth"] * max(social, 0.28 * response_expected))
    _put(values, "relation.support", supportive_drive * max(positive_user, negative_user) * statement)
    _put(values, "relation.care", negative_user * _clamp(0.55 * p["warmth"] + 0.45 * attachment))
    _put(values, "relation.reassurance", negative_user * safety * supportive_drive)
    _put(values, "relation.bonding", social * attachment * p["familiarity"])
    _put(values, "relation.contact_maintenance", social * max(0.45, reciprocity))
    _put(values, "relation.playfulness", p["playfulness"] * max(humor, teasing, p["amusement"]) * safety)
    _put(values, "relation.teasing", teasing * p["playfulness"] * safety)
    _put(values, "relation.politeness", _clamp(0.78 - 0.38 * p["familiarity"] + 0.18 * (1.0 - hostility)))
    _put(values, "relation.gratitude", thanks)
    _put(values, "relation.solidarity", statement * max(positive_user, negative_user) * supportive_drive * 0.62)
    _put(values, "relation.confrontation", hostility * p["assertiveness"] * (1.0 - 0.45 * safety))
    _put(values, "relation.boundary_setting", max(hostility, conflict) * p["assertiveness"] * 0.65)
    _put(values, "relation.distance", max(hostility * (1.0 - safety), conflict) * 0.65)

    expressivity = _clamp(0.38 + 0.34 * p["engagement"] + 0.28 * p["openness"])
    _put(values, "affect.warmth", p["warmth"] * max(social, user_warmth, 0.35 * response_expected))
    _put(values, "affect.joy", max(p["positive_mood"], positive_user * 0.85) * expressivity * 0.72)
    _put(values, "affect.amusement", max(p["amusement"], humor, teasing * 0.70) * expressivity)
    _put(values, "affect.enthusiasm", positive_user * p["engagement"] * expressivity)
    _put(values, "affect.empathy", negative_user * p["warmth"] * expressivity)
    _put(values, "affect.irritation", max(p["irritation"], hostility * 0.55) * p["directness"] * expressivity)
    _put(values, "affect.frustration", p["tension"] * p["irritation"] * expressivity)
    _put(values, "affect.surprise", axis(decoded, "pragmatic.surprise") * expressivity)
    _put(values, "affect.calm", (1.0 - p["activation"]) * (1.0 - p["irritation"]) * 0.62)

    repetition = _clamp(float(candidate.payload.get("repetition_saturation", 0.0) or 0.0))
    reaffirmation = _clamp(float(candidate.payload.get("reaffirmation_drive", 0.0) or 0.0))
    _put(values, "volition.willingness", utility * p["openness"])
    _put(values, "volition.approach", utility * p["openness"])
    _put(values, "volition.persistence", max(reaffirmation, confirmation * p["assertiveness"]))
    _put(values, "volition.insistence", reaffirmation * p["assertiveness"])
    _put(values, "volition.patience", confirmation * (1.0 - p["irritation"]) * 0.62)
    _put(values, "volition.cooperation", request * p["openness"] * (1.0 - hostility))
    _put(values, "volition.resistance", max(hostility, repetition * (1.0 - response_expected)) * p["assertiveness"] * 0.52)
    _put(values, "volition.hesitation", internal_uncertainty * (1.0 - p["assertiveness"]))

    short_act = max(greeting, thanks, reaction, confirmation, 1.0 if kind == "acknowledge" else 0.0)
    _put(values, "control.concise", _clamp(0.38 + 0.48 * short_act + 0.22 * (1.0 - p["verbosity"])))
    _put(values, "control.elaborate", max(explanation, information * 0.55) * p["verbosity"])
    _put(values, "control.direct", p["directness"] * max(0.42, p["assertiveness"]))
    _put(values, "control.indirect", (1.0 - p["directness"]) * 0.72)
    _put(values, "control.playful", p["playfulness"] * max(humor, teasing, p["amusement"], positive_user * 0.45))
    _put(values, "control.informal", p["informality"])
    _put(values, "control.formal", 1.0 - p["informality"])
    _put(values, "control.literal", _clamp(0.55 + 0.35 * information - 0.35 * humor))
    disclosure = max(source_scores.get("current_state", 0.0), source_scores.get("self_model", 0.0), source_scores.get("relationship", 0.0))
    _put(values, "control.disclose_self", disclosure * expressivity)
    _put(values, "control.withhold_self", (1.0 - disclosure) * 0.42)

    _apply_target_axes(
        values, decoded, actor_id=actor_id, subject_id=subject_id,
        display_name=display_name, source_scores=source_scores,
    )
    return values


def initiative_intent_axes(
    *,
    candidate: CandidateAction,
    projection: dict[str, Any],
    relationship_record: dict[str, Any] | None,
) -> dict[str, float]:
    values: dict[str, float] = {}
    p = _projection_numbers(projection)
    utility = _clamp(candidate.utility)
    drives = candidate.payload.get("drives", {}) if isinstance(candidate.payload.get("drives"), dict) else {}
    motive = str(candidate.payload.get("dominant_motive", "")).strip().casefold()

    def drive(name: str, default: float = 0.0) -> float:
        try:
            return _clamp(float(drives.get(name, default)))
        except (TypeError, ValueError):
            return _clamp(default)

    social = drive("social")
    loneliness = drive("loneliness")
    curiosity = drive("curiosity", p["curiosity"])
    attachment_drive = drive("attachment")
    interest = drive("interest", p["interest"])
    engagement = drive("engagement", p["engagement"])
    relation_attachment = _relation_value(relationship_record, "attachment", 0.2)
    reciprocity = _relation_value(relationship_record, "reciprocity", 0.4)
    warmth = _relation_value(relationship_record, "warmth", 0.5)

    _put(values, "control.communicate", utility)
    _put(values, "act.initiate_contact", utility)
    _put(values, "volition.initiative", utility)
    _put(values, "volition.spontaneity", max(0.55 * utility, engagement))
    _put(values, "volition.willingness", max(utility * p["openness"], social))
    _put(values, "volition.approach", max(social, attachment_drive, engagement) * p["openness"])
    _put(values, "relation.contact_maintenance", max(social, loneliness, 0.55 * utility))
    _put(values, "relation.affiliation", max(social, attachment_drive) * _clamp(0.55 * p["warmth"] + 0.45 * warmth))
    _put(values, "relation.reciprocity", social * max(0.35, reciprocity))
    _put(values, "relation.bonding", max(attachment_drive, loneliness * 0.55) * max(relation_attachment, 0.25))
    _put(values, "relation.attention_seeking", loneliness * 0.72)
    _put(values, "relation.care", attachment_drive * p["warmth"] * 0.62)
    _put(values, "affect.warmth", max(social, attachment_drive, 0.35 * utility) * p["warmth"])
    _put(values, "affect.enthusiasm", interest * engagement * 0.68)
    _put(values, "affect.amusement", p["amusement"] * p["playfulness"])
    _put(values, "control.playful", p["playfulness"] * max(p["amusement"], interest * 0.45))
    _put(values, "control.direct", p["directness"] * 0.72)
    _put(values, "control.concise", _clamp(0.58 + 0.20 * (1.0 - p["verbosity"])))
    _put(values, "control.informal", p["informality"])
    _put(values, "target.interlocutor", 0.88)

    if motive == "curiosity":
        _put(values, "act.ask", max(0.58, curiosity))
        _put(values, "epistemic.seek_information", curiosity)
        _put(values, "epistemic.question_openness", max(0.65, curiosity))
        _put(values, "target.current_topic", max(0.48, interest))
        _put(values, "discourse.return_topic", interest * 0.62)
    elif motive == "attachment":
        _put(values, "relation.bonding", max(attachment_drive, 0.62))
        _put(values, "relation.care", max(attachment_drive, 0.55) * p["warmth"])
    elif motive == "loneliness":
        _put(values, "relation.attention_seeking", max(loneliness, 0.58))
        _put(values, "relation.contact_maintenance", max(loneliness, 0.68))
    elif motive in {"interest", "engagement"}:
        _put(values, "discourse.return_topic", max(interest, engagement) * 0.68)
        _put(values, "act.ask", curiosity * 0.45)
    else:
        _put(values, "relation.contact_maintenance", max(social, 0.62))

    return values


def self_correction_intent_axes(
    *,
    candidate: CandidateAction,
    alignment: dict[str, Any],
    projection: dict[str, Any],
) -> dict[str, float]:
    values: dict[str, float] = {}
    p = _projection_numbers(projection)
    mismatch = _clamp(float(alignment.get("mismatch_score", candidate.payload.get("mismatch", 0.0)) or 0.0))
    utility = _clamp(candidate.utility)
    _put(values, "control.communicate", utility)
    _put(values, "act.self_correct", max(utility, mismatch))
    _put(values, "act.correct", max(0.70, mismatch))
    _put(values, "act.explain", mismatch * 0.58)
    _put(values, "discourse.repair", max(utility, mismatch))
    _put(values, "discourse.reframe", mismatch * 0.76)
    _put(values, "epistemic.correction_confidence", _clamp(0.55 + 0.35 * mismatch))
    _put(values, "epistemic.commitment_to_truth", max(0.70, mismatch))
    _put(values, "volition.persistence", max(0.55, mismatch * p["assertiveness"]))
    _put(values, "control.direct", p["directness"])
    _put(values, "control.concise", 0.66)
    _put(values, "target.previous_utterance", 1.0)
    return values
