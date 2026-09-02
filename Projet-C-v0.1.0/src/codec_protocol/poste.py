from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from .compact import compact_answer_basis, compact_semantic_frame
from .llm_schemas import schema_for
from .output_intent import compact_output_intent_vector

LLM_WORK_ID = "llm_work"
CONTENT_CAUSAL_CODEC_REQUEST = "causal_codec_request"
CONTENT_CAUSAL_CODEC_REPLY = "causal_codec_reply"
CONTENT_CAUSAL_STIMULUS = "causal_stimulus"
CONTENT_HUMAN_LANGUAGE = "human_language"

_SOURCE_TO_BASIS = {
    "current_state": "current_state",
    "capabilities": "capabilities",
    "relationship": "relationship",
    "goals": "active_goals",
    "memory": "memory",
    "recent_activity": "recent_activity",
    "understanding": "understanding",
    "recent_behavior": "recent_behavior",
    "motivation": "previous_motivation",
    "desire": "desire_state",
    "output_origin": "output_origin",
    "evaluation": "evaluation_state",
    "identity": "identity",
    "self_model": "self_model",
    "external_knowledge": "external_knowledge",
    "action_result": "action_result",
    "initiative": "initiative",
    "self_perception": "self_perception",
}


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


def _compact_trigger(trigger: dict[str, Any], *, include_text: bool) -> dict[str, Any]:
    result = {
        key: trigger[key]
        for key in (
            "event_id", "event_type", "actor_id", "message_id", "source_message_id",
            "channel_id", "visibility", "reply_to", "thread_id", "hop_count",
            "parent_causal_seq", "original_recipient_id",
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
    """Nettoie une intention imbriquée et borne sa profondeur contextuelle à un niveau."""
    if not isinstance(value, dict):
        return value
    result = deepcopy(value)
    payload = result.get("communicative_payload")
    if isinstance(payload, dict):
        for key in ("propositions", "fallback_text", "previous_output_text"):
            payload.pop(key, None)
        targets = payload.get("response_targets")
        if isinstance(targets, dict):
            resolution = targets.get("context_resolution")
            if isinstance(resolution, dict) and isinstance(resolution.get("target"), dict):
                nested_target = dict(resolution["target"])
                nested_target.pop("text", None)
                nested_target.pop("intent", None)
                resolution["target"] = nested_target or None
                if resolution.get("status") == "resolved":
                    resolution["status"] = "resolved_ancestor_omitted"
    grounding = result.get("grounding")
    if isinstance(grounding, dict):
        grounding["context_only"] = {}
    self_perception = result.get("self_perception")
    if isinstance(self_perception, dict):
        self_perception.pop("spoken_text", None)
    return result


def _base_expression_constraints() -> dict[str, bool]:
    """Contraintes de fidélité du codec, sans politique comportementale."""
    return {"preserve_causal_meaning": True}


def _expression_spec(payload: dict[str, Any]) -> dict[str, Any]:
    """Vue transportable de ce que l'entité veut exprimer, jamais d'une phrase à produire."""
    clean = deepcopy(payload)
    for key in ("propositions", "fallback_text", "previous_output_text", "forbidden_proposition_ids"):
        clean.pop(key, None)

    speech_act = str(clean.get("speech_act", ""))
    if speech_act == "initiate_contact":
        clean["version"] = "2.0"
        clean.setdefault("selected_sources", ["initiative"])
        clean.setdefault("content_goals", [
            {"source": "initiative", "basis_key": "initiative", "priority": 1.0}
        ])
        clean.setdefault("response_targets", {
            "questions": [], "requests": [], "speech_acts": [],
            "dialogue_relation": {"type": "new_topic", "target_turn": "none"},
            "context_resolution": {"required": False, "status": "not_required", "target": None},
        })
        clean.setdefault("constraints", _base_expression_constraints())
    elif speech_act == "self_correct":
        clean["version"] = "2.0"
        clean.setdefault("selected_sources", ["self_perception"])
        clean.setdefault("content_goals", [
            {"source": "self_perception", "basis_key": "original_internal_intent", "priority": 1.0}
        ])
        clean.setdefault("response_targets", {
            "correction_target": "original_internal_intent",
            "previous_surface_role": "decision_material",
            "context_resolution": {"required": False, "status": "not_required", "target": None},
        })
        clean.setdefault("constraints", _base_expression_constraints())

    targets = clean.get("response_targets")
    if isinstance(targets, dict):
        resolution = targets.get("context_resolution")
        if isinstance(resolution, dict):
            target = resolution.get("target")
            if isinstance(target, dict) and isinstance(target.get("intent"), dict):
                target["intent"] = _strip_surface_from_compact_intent(target["intent"])
            if isinstance(target, dict):
                target.pop("text", None)
    return clean


def _initiative_basis(selected: dict[str, Any], compact_parametric: dict[str, Any]) -> dict[str, Any]:
    active = compact_parametric.get("active_axes", [])
    causal_axes = []
    if isinstance(active, list):
        for item in active:
            if not isinstance(item, dict):
                continue
            axis_name = str(item.get("axis", ""))
            if axis_name.startswith(("act.", "relation.", "epistemic.", "volition.", "discourse.", "affect.")):
                causal_axes.append({
                    "axis": axis_name,
                    "activation": float(item.get("activation", 0.0) or 0.0),
                })
    return {
        "utility": float(selected.get("utility", 0.0) or 0.0),
        "decision_reason": str(selected.get("reason", "")),
        "active_causal_axes": causal_axes[:16],
    }


def _surface_reuse_requested(plan: dict[str, Any], compact_parametric: dict[str, Any]) -> bool:
    """Vrai uniquement si l'intention de Nora demande elle-même une reprise de surface."""
    realization = plan.get("surface_realization", {})
    if isinstance(realization, dict):
        mirroring = str(realization.get("mirroring", "")).strip().casefold()
        if mirroring in {"required", "exact", "repeat", "quote", "mirror", "copy"}:
            return True

    active = compact_parametric.get("active_axes", [])
    if not isinstance(active, list):
        return False
    for item in active:
        if not isinstance(item, dict):
            continue
        if str(item.get("axis", "")) != "discourse.echo":
            continue
        try:
            if float(item.get("activation", 0.0) or 0.0) > 0.0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def causal_frame_from_intent(intent: dict[str, Any]) -> dict[str, Any]:
    grounding = intent.get("grounding", {}) if isinstance(intent.get("grounding"), dict) else {}
    answer_basis = grounding.get("answer_basis", {}) if isinstance(grounding.get("answer_basis"), dict) else {}
    payload = intent.get("communicative_payload", {}) if isinstance(intent.get("communicative_payload"), dict) else {}
    plan = intent.get("speech_plan", {}) if isinstance(intent.get("speech_plan"), dict) else {}
    selected = intent.get("selected_intention", {}) if isinstance(intent.get("selected_intention"), dict) else {}
    vector = intent.get("intent_vector", {}) if isinstance(intent.get("intent_vector"), dict) else {}
    validation = intent.get("validation", {}) if isinstance(intent.get("validation"), dict) else {}
    style = intent.get("style", {}) if isinstance(intent.get("style"), dict) else {}
    compact_parametric = compact_output_intent_vector(intent.get("parametric_intent", {}), limit=24)

    selected_sources = [str(value) for value in payload.get("selected_sources", []) if str(value).strip()] \
        if isinstance(payload.get("selected_sources"), list) else []
    selected_basis_keys = {_SOURCE_TO_BASIS[source] for source in selected_sources if source in _SOURCE_TO_BASIS}

    always_allowed = {
        "identity", "original_internal_intent", "self_decoded_previous_utterance",
        "previous_spoken_text", "expression_alignment",
    }
    filtered_basis: dict[str, Any] = {}
    for key, value in answer_basis.items():
        if key in {"current_stimulus", "internal_reason"}:
            continue
        if selected_basis_keys and key not in selected_basis_keys and key not in always_allowed:
            continue
        filtered_basis[key] = value

    if "initiative" in selected_sources or str(intent.get("decision_origin", "")) == "autonomous_tick":
        filtered_basis["initiative"] = _initiative_basis(selected, compact_parametric)
    if "self_perception" in selected_sources:
        filtered_basis["self_perception"] = {
            "alignment": deepcopy(answer_basis.get("expression_alignment", {})),
            "self_decoded_previous_utterance": compact_semantic_frame(
                answer_basis.get("self_decoded_previous_utterance", {})
                if isinstance(answer_basis.get("self_decoded_previous_utterance"), dict) else {}
            ),
        }

    compacted_basis = compact_answer_basis(filtered_basis)
    if "original_internal_intent" in compacted_basis:
        compacted_basis["original_internal_intent"] = _strip_surface_from_compact_intent(
            compacted_basis["original_internal_intent"]
        )

    stimulus = answer_basis.get("current_stimulus")
    surface_material: dict[str, Any] = {}
    if _surface_reuse_requested(plan, compact_parametric):
        source_text = str(validation.get("source_text", "")).strip()
        if source_text:
            surface_material["current_stimulus_text"] = source_text[:4000]

    transported_validation = {
        key: deepcopy(value)
        for key, value in validation.items()
        if key != "source_text"
    }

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
            str(key): float(value) for key, value in vector.items() if isinstance(value, (int, float))
        },
        "parametric_intent": compact_parametric,
        "semantic_focus": [str(value) for value in intent.get("semantic_focus", [])[:8]]
        if isinstance(intent.get("semantic_focus"), list) else [],
        "speech_plan": {
            "act": str(plan.get("act", "")),
            "response_relation": str(plan.get("response_relation", "")),
            "semantic_focus": [str(value) for value in plan.get("semantic_focus", [])[:8]]
            if isinstance(plan.get("semantic_focus"), list) else [],
            "conversation_moves": deepcopy(plan.get("conversation_moves", {})),
            "answer_scope": deepcopy(plan.get("answer_scope", {})),
            "surface_realization": deepcopy(plan.get("surface_realization", {})),
            "length": str(plan.get("length", "")),
        },
        "expression_spec": _expression_spec(payload),
        "selected_sources": selected_sources,
        "state_basis": compacted_basis,
        "stimulus_semantics": compact_semantic_frame(stimulus) if isinstance(stimulus, dict) else {},
        "surface_material": surface_material,
        "validation": transported_validation,
        "style": deepcopy(style),
    }


def _transport_llm_instruction(instruction: dict[str, Any]) -> dict[str, Any]:
    expected = {"system", "prompt", "schema_name", "temperature"}
    if set(instruction) != expected:
        raise ValueError(
            "llm_instruction locale doit définir exactement system, prompt, schema_name et temperature."
        )
    schema_name = str(instruction.get("schema_name", "")).strip()
    if not schema_name:
        raise ValueError("llm_instruction.schema_name est requis.")
    temperature = instruction.get("temperature")
    if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
        raise ValueError("llm_instruction.temperature doit être numérique.")
    return {
        "system": str(instruction.get("system", "")),
        "prompt": str(instruction.get("prompt", "")),
        "schema": deepcopy(schema_for(schema_name)),
        "temperature": float(temperature),
    }


def request_from_job(request: dict[str, Any], *, causal_seq: int) -> dict[str, Any]:
    task = str(request.get("task", ""))
    if task not in {"decode_message", "encode_message"}:
        raise ValueError(f"Tâche codec non transportable : {task!r}")
    instruction = request.get("llm_instruction")
    if not isinstance(instruction, dict):
        raise ValueError("Le moteur causal doit fournir llm_instruction avant transport.")
    trigger = request.get("trigger", {}) if isinstance(request.get("trigger"), dict) else {}
    return {
        "protocol_version": request.get("protocol_version"),
        "job_id": str(request.get("job_id", "")),
        "interpreter_id": str(request.get("interpreter_id", "")),
        "subject_id": str(request.get("subject_id", "")),
        "task": task,
        "contract_version": str(request.get("contract_version", "")),
        "created_at": request.get("created_at"),
        "snapshot_revision": int(request.get("snapshot_revision", 0) or 0),
        "causal_seq": int(causal_seq),
        "trigger": _compact_trigger(trigger, include_text=False),
        "llm_instruction": _transport_llm_instruction(instruction),
    }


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
