from __future__ import annotations

import json
from typing import Any

from .compact import compact_answer_basis, compact_semantic_frame
from .output_intent import compact_output_intent_vector

LLM_WORK_ID = "llm_work"
CONTENT_CAUSAL_CODEC_REQUEST = "causal_codec_request"
CONTENT_CAUSAL_CODEC_REPLY = "causal_codec_reply"
CONTENT_CAUSAL_STIMULUS = "causal_stimulus"
CONTENT_HUMAN_LANGUAGE = "human_language"


def service_channel_id(subject_id: str) -> str:
    subject_id = str(subject_id).strip()
    if not subject_id:
        raise ValueError("subject_id ne peut pas être vide.")
    return f"service:{subject_id}:{LLM_WORK_ID}"


def dumps_payload(payload: dict[str, Any]) -> str:
    if not isinstance(payload, dict):
        raise TypeError("Un payload La Poste structuré doit être un objet.")
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def loads_payload(content: str) -> dict[str, Any]:
    payload = json.loads(str(content))
    if not isinstance(payload, dict):
        raise ValueError("Le contenu structuré de La Poste doit être un objet JSON.")
    return payload


def _compact_context(context: dict[str, Any]) -> dict[str, Any]:
    return {
        key: context[key]
        for key in (
            "channel",
            "visibility",
            "language",
            "sender_id",
            "recipient_id",
            "agent_display_name",
            "perception_role",
            "original_recipient_id",
            "requires_response",
        )
        if key in context
    }


def _compact_trigger(trigger: dict[str, Any], *, include_text: bool) -> dict[str, Any]:
    result = {
        key: trigger[key]
        for key in (
            "event_id",
            "event_type",
            "actor_id",
            "message_id",
            "source_message_id",
            "channel_id",
            "visibility",
            "reply_to",
            "thread_id",
            "hop_count",
            "parent_causal_seq",
            "original_recipient_id",
        )
        if key in trigger
    }
    if include_text:
        if trigger.get("text") is not None:
            result["text"] = str(trigger.get("text", ""))
        if trigger.get("raw_text") is not None:
            result["raw_text"] = str(trigger.get("raw_text", ""))
    return result


def _strip_surface_from_compact_intent(value: Any) -> Any:
    """Retire des snapshots d'intention les anciennes réalisations linguistiques.

    Une auto-correction doit recevoir l'intention causale originale, pas les propositions ou
    fallback_text qui servaient à l'ancien encodeur. Sinon le français préfabriqué redevient
    artificiellement une source causale.
    """
    if not isinstance(value, dict):
        return value
    result = dict(value)
    payload = result.get("communicative_payload")
    if isinstance(payload, dict):
        result["communicative_payload"] = {
            key: item
            for key, item in payload.items()
            if key not in {"propositions", "fallback_text", "previous_output_text"}
        }
    return result


def _causal_frame_from_intent(intent: dict[str, Any]) -> dict[str, Any]:
    grounding = intent.get("grounding", {}) if isinstance(intent.get("grounding"), dict) else {}
    answer_basis = grounding.get("answer_basis", {}) if isinstance(grounding.get("answer_basis"), dict) else {}
    payload = intent.get("communicative_payload", {}) if isinstance(intent.get("communicative_payload"), dict) else {}
    plan = intent.get("speech_plan", {}) if isinstance(intent.get("speech_plan"), dict) else {}
    selected = intent.get("selected_intention", {}) if isinstance(intent.get("selected_intention"), dict) else {}
    vector = intent.get("intent_vector", {}) if isinstance(intent.get("intent_vector"), dict) else {}
    validation = intent.get("validation", {}) if isinstance(intent.get("validation"), dict) else {}
    style = intent.get("style", {}) if isinstance(intent.get("style"), dict) else {}

    selected_sources = [
        str(value)
        for value in payload.get("selected_sources", [])
        if str(value).strip()
    ] if isinstance(payload.get("selected_sources"), list) else []

    filtered_basis: dict[str, Any] = {}
    for key, value in answer_basis.items():
        if key == "current_stimulus":
            continue
        if selected_sources and key not in selected_sources and key not in {
            "identity",
            "relationship",
            "desire_state",
            "evaluation_state",
            "current_state",
            "original_internal_intent",
            "self_decoded_previous_utterance",
            "previous_spoken_text",
            "expression_alignment",
        }:
            continue
        filtered_basis[key] = value

    compacted_basis = compact_answer_basis(filtered_basis)
    if "original_internal_intent" in compacted_basis:
        compacted_basis["original_internal_intent"] = _strip_surface_from_compact_intent(
            compacted_basis["original_internal_intent"]
        )

    stimulus = answer_basis.get("current_stimulus")
    relation = str(payload.get("relation_to_previous_turn", "new_turn"))
    # Une ancienne phrase complète n'est pas une cause du nouveau tour. On ne la transmet que
    # lorsqu'il s'agit réellement d'une continuation ; l'auto-correction possède sa propre
    # previous_spoken_text dans state_basis.
    previous_output = ""
    if relation != "new_turn" and str(intent.get("decision_origin", "")) != "self_perception":
        previous_output = str(payload.get("previous_output_text", ""))[:1200]

    return {
        "kind": "communicative_intent",
        "authority": str(intent.get("authority", "causal_core")),
        "decision_origin": str(intent.get("decision_origin", "")),
        "recipient": str(intent.get("recipient", "")),
        "selected_intention": {
            "kind": str(selected.get("kind", "")),
            "utility": float(selected.get("utility", 0.0) or 0.0),
        },
        "intent_vector": {
            str(key): float(value)
            for key, value in vector.items()
            if isinstance(value, (int, float))
        },
        "parametric_intent": compact_output_intent_vector(intent.get("parametric_intent", {}), limit=24),
        "semantic_focus": [str(value) for value in intent.get("semantic_focus", [])[:8]]
        if isinstance(intent.get("semantic_focus"), list)
        else [],
        "speech_plan": {
            "act": str(plan.get("act", "")),
            "response_relation": str(plan.get("response_relation", "")),
            "semantic_focus": [str(value) for value in plan.get("semantic_focus", [])[:8]]
            if isinstance(plan.get("semantic_focus"), list)
            else [],
            "conversation_moves": plan.get("conversation_moves", {}),
            "answer_scope": plan.get("answer_scope", {}),
            "length": str(plan.get("length", "")),
        },
        "selected_sources": selected_sources,
        "state_basis": compacted_basis,
        "stimulus_semantics": compact_semantic_frame(stimulus) if isinstance(stimulus, dict) else {},
        "validation": validation,
        "style": style,
        "surface_context": {
            "previous_output_text": previous_output,
            "relation_to_previous_turn": relation,
            "required_novelty": float(payload.get("required_novelty", 0.0) or 0.0),
        },
    }


def request_from_job(request: dict[str, Any], *, causal_seq: int) -> dict[str, Any]:
    task = str(request.get("task", ""))
    if task not in {"decode_message", "encode_message"}:
        raise ValueError(f"Tâche codec non transportable : {task!r}")

    context = request.get("context", {}) if isinstance(request.get("context"), dict) else {}
    trigger = request.get("trigger", {}) if isinstance(request.get("trigger"), dict) else {}
    result: dict[str, Any] = {
        "protocol_version": request.get("protocol_version"),
        "job_id": str(request.get("job_id", "")),
        "interpreter_id": str(request.get("interpreter_id", "")),
        "subject_id": str(request.get("subject_id", "")),
        "task": task,
        "contract_version": str(request.get("contract_version", "")),
        "created_at": request.get("created_at"),
        "snapshot_revision": int(request.get("snapshot_revision", 0) or 0),
        "causal_seq": int(causal_seq),
        "context": _compact_context(context),
        "trigger": _compact_trigger(trigger, include_text=task == "decode_message"),
        "constraints": dict(request.get("constraints", {})) if isinstance(request.get("constraints"), dict) else {},
    }

    if task == "encode_message":
        decision = request.get("decision", {}) if isinstance(request.get("decision"), dict) else {}
        intent = decision.get("communicative_intent", {}) if isinstance(decision.get("communicative_intent"), dict) else {}
        result["causal_frame"] = _causal_frame_from_intent(intent)
    else:
        result["causal_frame"] = {
            "kind": "language_perception_request",
            "perception_role": str(context.get("perception_role", "external_utterance")),
        }
    return result


def codec_reply_from_decoded_job(job_request: dict[str, Any], output: dict[str, Any]) -> dict[str, Any]:
    return {
        "protocol_version": job_request["protocol_version"],
        "job_id": job_request["job_id"],
        "interpreter_id": job_request["interpreter_id"],
        "subject_id": job_request["subject_id"],
        "task": "decode_message",
        "contract_version": job_request["contract_version"],
        "causal_seq": int(job_request.get("causal_seq", 0) or 0),
        "output": output,
        "engine_metadata": {
            "engine_id": "project-c.llm-work.via-la-poste",
            "transport": "la_poste",
        },
    }
