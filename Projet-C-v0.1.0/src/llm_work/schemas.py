from __future__ import annotations

from typing import Any

from codec_protocol.semantic_frame import (
    ACTIONS, ANSWER_FORMS, DIALOGUE_RELATIONS, ENTITY_TYPES, QUESTION_DOMAINS,
    QUESTION_TYPES, REFERENCE_TYPES, SPEECH_ACTS, STATE_SOURCES, STYLES,
    TARGET_TURNS, TEMPORAL_PRECISIONS, TEMPORAL_REFERENCE_TYPES, TEMPORAL_SCOPES,
    validate_decode_frame,
)
from codec_protocol.parametric import INTENT_AXES, PRAGMATIC_AXES


def _array(item: dict[str, Any], maximum: int) -> dict[str, Any]:
    return {"type": "array", "maxItems": maximum, "items": item}


ACT_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["type", "subtype", "target", "strength", "confidence"],
    "properties": {
        "type": {"type": "string", "enum": SPEECH_ACTS},
        "subtype": {"type": "string", "maxLength": 80},
        "target": {"type": "string", "maxLength": 120},
        "strength": {"type": "number", "minimum": 0, "maximum": 1},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
QUESTION_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["type", "target", "domain", "aspect", "temporal_scope", "answer_form", "filters", "confidence"],
    "properties": {
        "type": {"type": "string", "enum": QUESTION_TYPES},
        "target": {"type": "string", "maxLength": 120},
        "domain": {"type": "string", "enum": QUESTION_DOMAINS},
        "aspect": {"type": "string", "maxLength": 160},
        "temporal_scope": {"type": "string", "enum": TEMPORAL_SCOPES},
        "answer_form": {"type": "string", "enum": ANSWER_FORMS},
        "filters": _array({"type": "string", "maxLength": 160}, 8),
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
REQUEST_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["action", "target", "style", "explicit", "confidence"],
    "properties": {
        "action": {"type": "string", "enum": ACTIONS},
        "target": {"type": "string", "maxLength": 300},
        "style": {"type": "string", "enum": STYLES},
        "explicit": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
PROPOSITION_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["subject", "predicate", "object", "polarity", "certainty"],
    "properties": {
        "subject": {"type": "string", "minLength": 1, "maxLength": 120},
        "predicate": {"type": "string", "minLength": 1, "maxLength": 160},
        "object": {"type": "string", "maxLength": 300},
        "polarity": {"type": "boolean"},
        "certainty": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
ENTITY_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["surface", "canonical", "type", "confidence"],
    "properties": {
        "surface": {"type": "string", "minLength": 1, "maxLength": 120},
        "canonical": {"type": "string", "maxLength": 120},
        "type": {"type": "string", "enum": ENTITY_TYPES},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
REFERENCE_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["surface", "type", "resolved_to", "ambiguous", "confidence"],
    "properties": {
        "surface": {"type": "string", "minLength": 1, "maxLength": 100},
        "type": {"type": "string", "enum": REFERENCE_TYPES},
        "resolved_to": {"type": "string", "maxLength": 160},
        "ambiguous": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
TEMPORAL_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["surface", "type", "value", "precision", "confidence"],
    "properties": {
        "surface": {"type": "string", "minLength": 1, "maxLength": 120},
        "type": {"type": "string", "enum": TEMPORAL_REFERENCE_TYPES},
        "value": {"type": "string", "maxLength": 160},
        "precision": {"type": "string", "enum": TEMPORAL_PRECISIONS},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
STATE_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["entity", "state", "polarity", "source", "confidence"],
    "properties": {
        "entity": {"type": "string", "minLength": 1, "maxLength": 120},
        "state": {"type": "string", "minLength": 1, "maxLength": 120},
        "polarity": {"type": "boolean"},
        "source": {"type": "string", "enum": STATE_SOURCES},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
AMBIGUITY_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["field", "description", "candidates", "confidence"],
    "properties": {
        "field": {"type": "string", "minLength": 1, "maxLength": 100},
        "description": {"type": "string", "minLength": 1, "maxLength": 240},
        "candidates": _array({"type": "string", "maxLength": 120}, 8),
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}

PRAGMATIC_FIELDS = list(PRAGMATIC_AXES)

DECODE_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": [
        "primary_act", "speech_acts", "topics", "literal_summary", "questions", "requests",
        "propositions", "entities", "references", "dialogue_relation", "temporal_references",
        "pragmatics", "intent_axes", "expressed_states", "ambiguities", "decoder_confidence",
    ],
    "properties": {
        "primary_act": {"type": "integer", "minimum": 0, "maximum": 7},
        "speech_acts": {"type": "array", "minItems": 1, "maxItems": 8, "items": ACT_ITEM},
        "topics": _array({"type": "string", "maxLength": 120}, 8),
        "literal_summary": {"type": "string", "minLength": 1, "maxLength": 600},
        "questions": _array(QUESTION_ITEM, 8),
        "requests": _array(REQUEST_ITEM, 8),
        "propositions": _array(PROPOSITION_ITEM, 16),
        "entities": _array(ENTITY_ITEM, 16),
        "references": _array(REFERENCE_ITEM, 12),
        "dialogue_relation": {
            "type": "object", "additionalProperties": False,
            "required": ["type", "target_turn", "confidence"],
            "properties": {
                "type": {"type": "string", "enum": DIALOGUE_RELATIONS},
                "target_turn": {"type": "string", "enum": TARGET_TURNS},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
        },
        "temporal_references": _array(TEMPORAL_ITEM, 12),
        "pragmatics": {
            "type": "object", "additionalProperties": False, "required": PRAGMATIC_FIELDS,
            "properties": {
                key: {"type": "number", "minimum": -1 if key == "expressed_valence" else 0, "maximum": 1}
                for key in PRAGMATIC_FIELDS
            },
        },
        "intent_axes": {
            "type": "object", "additionalProperties": False, "required": INTENT_AXES,
            "properties": {
                key: {"type": "number", "minimum": 0, "maximum": 1}
                for key in INTENT_AXES
            },
        },
        "expressed_states": _array(STATE_ITEM, 12),
        "ambiguities": _array(AMBIGUITY_ITEM, 12),
        "decoder_confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}

ENCODE_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["text"],
    "properties": {"text": {"type": "string", "minLength": 1, "maxLength": 4000}},
}

SCHEMAS = {"decode_message": DECODE_SCHEMA, "encode_message": ENCODE_SCHEMA}


def schema_for(task: str) -> dict[str, Any]:
    try:
        return SCHEMAS[task]
    except KeyError as error:
        raise ValueError(f"Tâche de communication inconnue : {task}") from error


def validate_output(task: str, output: Any) -> dict[str, Any]:
    if task == "decode_message":
        return validate_decode_frame(output)
    if task == "encode_message":
        if not isinstance(output, dict) or set(output) != {"text"}:
            raise ValueError("L'encodeur doit fournir uniquement text.")
        text = " ".join(str(output["text"]).strip().split())
        if not text:
            raise ValueError("Texte encodeur manquant.")
        return {"text": text[:4000]}
    raise ValueError(f"Tâche de communication non supportée : {task}")
