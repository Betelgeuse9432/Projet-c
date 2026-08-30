from __future__ import annotations

from typing import Any

from .parametric import INTENT_AXES, PRAGMATIC_AXES, build_parametric_vector

SPEECH_ACTS = [
    "greeting", "question", "request", "statement", "answer", "correction",
    "thanks", "social_reaction", "farewell", "other",
]
QUESTION_TYPES = [
    "state_query", "capability_query", "memory_query", "identity_query",
    "knowledge_query", "activity_query", "understanding_query", "relevance_query",
    "behavior_query", "intent_query", "motivation_query", "desire_query", "relationship_query", "goal_query", "origin_query", "evaluation_query", "confirmation_query", "other",
]
QUESTION_DOMAINS = [
    "internal_state", "capabilities", "past_event", "self_model", "recent_activity",
    "language_understanding", "answer_relevance", "recent_behavior", "external_knowledge",
    "action", "relationship", "goals", "conversation", "motivation", "desire", "output_origin", "evaluation", "other",
]
TEMPORAL_SCOPES = ["current", "recent", "past", "future", "unspecified"]
ANSWER_FORMS = ["boolean", "single_example", "list", "explanation", "open", "other"]
ACTIONS = ["none", "remember", "create_file", "execute_command", "simulate_style", "generate_content", "explain", "other"]
STYLES = ["none", "anger", "sadness", "joy", "fear", "surprise", "disgust", "neutral", "other"]
ENTITY_TYPES = ["person", "agent", "object", "place", "software", "concept", "event", "time", "unknown"]
REFERENCE_TYPES = ["pronoun", "demonstrative", "ellipsis", "named_reference", "other"]
DIALOGUE_RELATIONS = [
    "new_topic", "continuation", "follow_up", "reaction", "correction", "answer",
    "clarification", "topic_shift", "other",
]
TARGET_TURNS = ["none", "previous_user", "previous_assistant", "recent_context", "unspecified"]
TEMPORAL_REFERENCE_TYPES = [
    "absolute", "relative_past", "relative_future", "duration", "frequency", "sequence", "other",
]
TEMPORAL_PRECISIONS = ["exact", "approximate", "fuzzy", "unspecified"]
STATE_SOURCES = ["explicit_statement", "linguistic_signal"]


def _text(value: Any, maximum: int, *, required: bool = False) -> str:
    result = " ".join(str(value).strip().split())
    if required and not result:
        raise ValueError("Texte requis manquant.")
    return result[:maximum]


def _number(value: Any, name: str, lower: float, upper: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} n'est pas numérique.")
    result = float(value)
    if not lower <= result <= upper:
        raise ValueError(f"{name} sort de [{lower}, {upper}].")
    return result


def _enum(value: Any, values: list[str], name: str) -> str:
    result = str(value)
    if result not in values:
        raise ValueError(f"{name} invalide : {result}")
    return result


def _list(value: Any, name: str, maximum: int) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{name} doit être une liste.")
    return value[:maximum]


def _dict_fields(value: Any, required: set[str], optional: set[str], name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} doit être un objet.")
    keys = set(value)
    missing = required - keys
    extra = keys - required - optional
    if missing or extra:
        raise ValueError(f"{name} champs invalides ; manquants={sorted(missing)}, supplémentaires={sorted(extra)}")
    return value


def _derive_intent_axes(frame: dict[str, Any]) -> dict[str, float]:
    """Fallback de compatibilité pour les fixtures/tests anciens, jamais utilisé par le schéma LLM 3.0."""
    axes = {name: 0.0 for name in INTENT_AXES}
    questions = frame.get("questions", [])
    acts = frame.get("speech_acts", [])
    requests = frame.get("requests", [])
    domains = {str(item.get("domain", "")) for item in questions}
    qtypes = {str(item.get("type", "")) for item in questions}
    axes["response_expected"] = 1.0 if questions or requests else 0.25
    axes["information_seeking"] = 1.0 if questions else 0.0
    axes["explanation_seeking"] = 1.0 if any(item.get("answer_form") == "explanation" for item in questions) else 0.0
    axes["confirmation_seeking"] = 1.0 if "confirmation_query" in qtypes else 0.0
    axes["action_seeking"] = 1.0 if any(bool(item.get("explicit")) for item in requests) else 0.0
    axes["memory_relevance"] = 1.0 if "past_event" in domains or "memory_query" in qtypes else 0.0
    axes["self_state_relevance"] = 1.0 if "internal_state" in domains else 0.0
    axes["capability_relevance"] = 1.0 if "capabilities" in domains else 0.0
    axes["activity_relevance"] = 1.0 if "recent_activity" in domains else 0.0
    axes["understanding_relevance"] = 1.0 if "language_understanding" in domains else 0.0
    axes["behavior_relevance"] = 1.0 if "recent_behavior" in domains else 0.0
    axes["motivation_relevance"] = 1.0 if "motivation" in domains else 0.0
    axes["knowledge_relevance"] = 1.0 if "external_knowledge" in domains else 0.0
    axes["relationship_relevance"] = 1.0 if "relationship" in domains else 0.0
    axes["answer_relevance"] = 1.0 if "answer_relevance" in domains or "relevance_query" in qtypes else 0.0
    axes["desire_relevance"] = 1.0 if "desire" in domains or "desire_query" in qtypes else 0.0
    axes["goal_relevance"] = 1.0 if "goals" in domains or "goal_query" in qtypes else 0.0
    axes["origin_relevance"] = 1.0 if "output_origin" in domains or "origin_query" in qtypes else 0.0
    axes["evaluation_relevance"] = 1.0 if "evaluation" in domains or "evaluation_query" in qtypes else 0.0
    relation = frame.get("dialogue_relation", {})
    axes["meta_conversation"] = 1.0 if domains & {"conversation", "recent_behavior", "answer_relevance", "language_understanding", "motivation", "desire", "relationship", "goals", "output_origin", "evaluation"} else 0.0
    axes["social_contact"] = max((float(item.get("strength", 1.0)) for item in acts if item.get("type") in {"greeting", "thanks", "social_reaction", "farewell"}), default=0.0)
    axes["correction_force"] = 1.0 if relation.get("type") == "correction" or any(item.get("type") == "correction" for item in acts) else 0.0
    axes["self_reference"] = 1.0 if any(str(item.get("target", "")) in {"assistant", "self", "soi", "agent", "entite"} for item in questions) else 0.0
    axes["other_reference"] = 1.0 if frame.get("entities") else 0.0
    return axes


def _validate_parametric(value: Any, expected_axes: list[str]) -> dict[str, Any]:
    value = _dict_fields(value, {"version", "axes", "values"}, set(), "parametric")
    if str(value["version"]) != "1.0":
        raise ValueError("parametric.version incompatible.")
    axes = value["axes"]
    values = value["values"]
    if not isinstance(axes, list) or not isinstance(values, list) or len(axes) != len(values):
        raise ValueError("parametric axes/values invalides.")
    if [str(item) for item in axes] != expected_axes:
        raise ValueError("parametric.axes ne correspond pas au contrat courant.")
    cleaned: list[float] = []
    for name, raw in zip(expected_axes, values):
        lower = -1.0 if name == "pragmatic.expressed_valence" else 0.0
        cleaned.append(_number(raw, f"parametric.{name}", lower, 1.0))
    return {"version": "1.0", "axes": expected_axes, "values": cleaned}


def validate_decode_frame(output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise ValueError("Le semantic frame doit être un objet JSON.")
    required = {
        "primary_act", "speech_acts", "topics", "literal_summary", "questions", "requests",
        "propositions", "entities", "references", "dialogue_relation", "temporal_references",
        "pragmatics", "expressed_states", "ambiguities", "decoder_confidence",
    }
    optional = {"intent_axes", "parametric"}
    _dict_fields(output, required, optional, "semantic frame")

    speech_acts: list[dict[str, Any]] = []
    for item in _list(output["speech_acts"], "speech_acts", 8):
        item = _dict_fields(item, {"type", "subtype", "target"}, {"strength", "confidence"}, "speech_act")
        speech_acts.append({
            "type": _enum(item["type"], SPEECH_ACTS, "speech_act.type"),
            "subtype": _text(item["subtype"], 80),
            "target": _text(item["target"], 120),
            "strength": _number(item.get("strength", 1.0), "speech_act.strength", 0, 1),
            "confidence": _number(item.get("confidence", 1.0), "speech_act.confidence", 0, 1),
        })
    if not speech_acts:
        raise ValueError("speech_acts ne peut pas être vide.")
    primary_act = output["primary_act"]
    if isinstance(primary_act, bool) or not isinstance(primary_act, int) or not 0 <= primary_act < len(speech_acts):
        if isinstance(primary_act, int) and not isinstance(primary_act, bool) and primary_act == len(speech_acts):
            primary_act = len(speech_acts) - 1
        else:
            raw_questions = output.get("questions")
            raw_requests = output.get("requests")
            raw_dialogue = output.get("dialogue_relation")
            preferred_type = None
            if isinstance(raw_questions, list) and raw_questions:
                preferred_type = "question"
            elif isinstance(raw_requests, list) and raw_requests:
                preferred_type = "request"
            elif isinstance(raw_dialogue, dict) and raw_dialogue.get("type") == "correction":
                preferred_type = "correction"
            if preferred_type is not None:
                primary_act = next((i for i, item in enumerate(speech_acts) if item.get("type") == preferred_type), 0)
            else:
                primary_act = 0

    topics = [_text(item, 120, required=True) for item in _list(output["topics"], "topics", 8)]

    questions: list[dict[str, Any]] = []
    for item in _list(output["questions"], "questions", 8):
        item = _dict_fields(
            item,
            {"type", "target", "domain", "aspect", "temporal_scope", "answer_form", "filters"},
            {"confidence"}, "question",
        )
        filters = item["filters"]
        if not isinstance(filters, list):
            raise ValueError("question.filters doit être une liste.")
        questions.append({
            "type": _enum(item["type"], QUESTION_TYPES, "question.type"),
            "target": _text(item["target"], 120),
            "domain": _enum(item["domain"], QUESTION_DOMAINS, "question.domain"),
            "aspect": _text(item["aspect"], 160),
            "temporal_scope": _enum(item["temporal_scope"], TEMPORAL_SCOPES, "question.temporal_scope"),
            "answer_form": _enum(item["answer_form"], ANSWER_FORMS, "question.answer_form"),
            "filters": [_text(value, 160, required=True) for value in filters[:8]],
            "confidence": _number(item.get("confidence", 1.0), "question.confidence", 0, 1),
        })

    requests: list[dict[str, Any]] = []
    for item in _list(output["requests"], "requests", 8):
        item = _dict_fields(item, {"action", "target", "style", "explicit"}, {"confidence"}, "request")
        if not isinstance(item["explicit"], bool):
            raise ValueError("request.explicit doit être booléen.")
        requests.append({
            "action": _enum(item["action"], ACTIONS, "request.action"),
            "target": _text(item["target"], 300),
            "style": _enum(item["style"], STYLES, "request.style"),
            "explicit": item["explicit"],
            "confidence": _number(item.get("confidence", 1.0), "request.confidence", 0, 1),
        })

    propositions: list[dict[str, Any]] = []
    for item in _list(output["propositions"], "propositions", 16):
        item = _dict_fields(item, {"subject", "predicate", "object", "polarity", "certainty"}, set(), "proposition")
        if not isinstance(item["polarity"], bool):
            raise ValueError("proposition.polarity doit être booléen.")
        propositions.append({
            "subject": _text(item["subject"], 120, required=True),
            "predicate": _text(item["predicate"], 160, required=True),
            "object": _text(item["object"], 300),
            "polarity": item["polarity"],
            "certainty": _number(item["certainty"], "proposition.certainty", 0, 1),
        })

    entities: list[dict[str, Any]] = []
    for item in _list(output["entities"], "entities", 16):
        item = _dict_fields(item, {"surface", "canonical", "type"}, {"confidence"}, "entity")
        entities.append({
            "surface": _text(item["surface"], 120, required=True),
            "canonical": _text(item["canonical"], 120),
            "type": _enum(item["type"], ENTITY_TYPES, "entity.type"),
            "confidence": _number(item.get("confidence", 1.0), "entity.confidence", 0, 1),
        })

    references: list[dict[str, Any]] = []
    for item in _list(output["references"], "references", 12):
        item = _dict_fields(item, {"surface", "type", "resolved_to", "ambiguous", "confidence"}, set(), "reference")
        if not isinstance(item["ambiguous"], bool):
            raise ValueError("reference.ambiguous doit être booléen.")
        references.append({
            "surface": _text(item["surface"], 100, required=True),
            "type": _enum(item["type"], REFERENCE_TYPES, "reference.type"),
            "resolved_to": _text(item["resolved_to"], 160),
            "ambiguous": item["ambiguous"],
            "confidence": _number(item["confidence"], "reference.confidence", 0, 1),
        })

    dialogue = _dict_fields(output["dialogue_relation"], {"type", "target_turn"}, {"confidence"}, "dialogue_relation")
    dialogue_relation = {
        "type": _enum(dialogue["type"], DIALOGUE_RELATIONS, "dialogue_relation.type"),
        "target_turn": _enum(dialogue["target_turn"], TARGET_TURNS, "dialogue_relation.target_turn"),
        "confidence": _number(dialogue.get("confidence", 1.0), "dialogue_relation.confidence", 0, 1),
    }

    temporal_references: list[dict[str, Any]] = []
    for item in _list(output["temporal_references"], "temporal_references", 12):
        item = _dict_fields(item, {"surface", "type", "value", "precision"}, {"confidence"}, "temporal_reference")
        temporal_references.append({
            "surface": _text(item["surface"], 120, required=True),
            "type": _enum(item["type"], TEMPORAL_REFERENCE_TYPES, "temporal_reference.type"),
            "value": _text(item["value"], 160),
            "precision": _enum(item["precision"], TEMPORAL_PRECISIONS, "temporal_reference.precision"),
            "confidence": _number(item.get("confidence", 1.0), "temporal_reference.confidence", 0, 1),
        })

    pragmatics_raw = _dict_fields(output["pragmatics"], set(PRAGMATIC_AXES), set(), "pragmatics")
    pragmatics = {
        key: _number(pragmatics_raw[key], f"pragmatics.{key}", -1 if key == "expressed_valence" else 0, 1)
        for key in PRAGMATIC_AXES
    }

    expressed_states: list[dict[str, Any]] = []
    for item in _list(output["expressed_states"], "expressed_states", 12):
        item = _dict_fields(item, {"entity", "state", "polarity", "source", "confidence"}, set(), "expressed_state")
        if not isinstance(item["polarity"], bool):
            raise ValueError("expressed_state.polarity doit être booléen.")
        expressed_states.append({
            "entity": _text(item["entity"], 120, required=True),
            "state": _text(item["state"], 120, required=True),
            "polarity": item["polarity"],
            "source": _enum(item["source"], STATE_SOURCES, "expressed_state.source"),
            "confidence": _number(item["confidence"], "expressed_state.confidence", 0, 1),
        })

    ambiguities: list[dict[str, Any]] = []
    for item in _list(output["ambiguities"], "ambiguities", 12):
        item = _dict_fields(item, {"field", "description", "candidates", "confidence"}, set(), "ambiguity")
        if not isinstance(item["candidates"], list):
            raise ValueError("ambiguity.candidates doit être une liste.")
        ambiguities.append({
            "field": _text(item["field"], 100, required=True),
            "description": _text(item["description"], 240, required=True),
            "candidates": [_text(value, 120, required=True) for value in item["candidates"][:8]],
            "confidence": _number(item["confidence"], "ambiguity.confidence", 0, 1),
        })

    base = {
        "primary_act": primary_act,
        "speech_acts": speech_acts,
        "topics": topics,
        "literal_summary": _text(output["literal_summary"], 600, required=True),
        "questions": questions,
        "requests": requests,
        "propositions": propositions,
        "entities": entities,
        "references": references,
        "dialogue_relation": dialogue_relation,
        "temporal_references": temporal_references,
        "pragmatics": pragmatics,
        "expressed_states": expressed_states,
        "ambiguities": ambiguities,
        "decoder_confidence": _number(output["decoder_confidence"], "decoder_confidence", 0, 1),
    }

    intent_raw = output.get("intent_axes")
    if intent_raw is None:
        intent_axes = _derive_intent_axes(base)
    else:
        intent_raw = _dict_fields(intent_raw, set(INTENT_AXES), set(), "intent_axes")
        intent_axes = {name: _number(intent_raw[name], f"intent_axes.{name}", 0, 1) for name in INTENT_AXES}
    base["intent_axes"] = intent_axes

    built = build_parametric_vector(
        base,
        speech_acts=SPEECH_ACTS,
        question_types=QUESTION_TYPES,
        question_domains=QUESTION_DOMAINS,
        dialogue_relations=DIALOGUE_RELATIONS,
        temporal_scopes=TEMPORAL_SCOPES,
    )
    if "parametric" in output:
        supplied = _validate_parametric(output["parametric"], built["axes"])
        if any(abs(float(a) - float(b)) > 1e-6 for a, b in zip(supplied["values"], built["values"])):
            raise ValueError("parametric ne correspond pas à la projection déterministe du semantic frame.")
    base["parametric"] = built
    return base



def rebuild_parametric(frame: dict[str, Any]) -> dict[str, Any]:
    frame["parametric"] = build_parametric_vector(
        frame,
        speech_acts=SPEECH_ACTS,
        question_types=QUESTION_TYPES,
        question_domains=QUESTION_DOMAINS,
        dialogue_relations=DIALOGUE_RELATIONS,
        temporal_scopes=TEMPORAL_SCOPES,
    )
    return frame

def primary_speech_act(frame: dict[str, Any]) -> str:
    acts = frame.get("speech_acts", [])
    index = frame.get("primary_act", 0)
    if isinstance(index, int) and 0 <= index < len(acts):
        return str(acts[index].get("type", "other"))
    return "other"


def first_request(frame: dict[str, Any], action: str | None = None) -> dict[str, Any] | None:
    for request in frame.get("requests", []):
        if action is None or request.get("action") == action:
            return request
    return None


def first_question(frame: dict[str, Any], domain: str | None = None) -> dict[str, Any] | None:
    for question in frame.get("questions", []):
        if domain is None or question.get("domain") == domain:
            return question
    return None
