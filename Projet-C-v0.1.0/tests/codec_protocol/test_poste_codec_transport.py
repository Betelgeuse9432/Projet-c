from __future__ import annotations

import json

from causal_motor.llm_instruction import build_llm_instruction
from codec_protocol.poste import request_from_job
from codec_protocol.version import PROTOCOL_VERSION


def _encode_request() -> dict:
    request = {
        "protocol_version": PROTOCOL_VERSION,
        "job_id": "job_test",
        "interpreter_id": "project-c.nora.interpreter",
        "subject_id": "nora",
        "task": "encode_message",
        "contract_version": "1.0",
        "created_at": "2026-08-31T18:00:00Z",
        "snapshot_revision": 42,
        "context": {
            "channel": "private:horizon:nora",
            "visibility": "private",
            "sender_id": "nora",
            "recipient_id": "horizon",
            "agent_display_name": "Nora",
        },
        "trigger": {
            "event_type": "message_received",
            "actor_id": "horizon",
            "message_id": "msg_source",
        },
        "constraints": {"llm_role": "execution_only"},
        "decision": {
            "communicative_intent": {
                "authority": "causal_core",
                "decision_origin": "causal_motor",
                "recipient": "horizon",
                "selected_intention": {"kind": "communicate", "utility": 0.9},
                "intent_vector": {"answer": 0.9, "disclose_state": 0.8},
                "parametric_intent": {},
                "semantic_focus": ["current_state"],
                "speech_plan": {"act": "answer", "length": "short"},
                "communicative_payload": {
                    "selected_sources": ["current_state"],
                    "propositions": [
                        {"content": "Mon état fonctionnel actuel est plutôt positif."}
                    ],
                    "fallback_text": "Mon état fonctionnel actuel est plutôt positif.",
                    "relation_to_previous_turn": "new_turn",
                    "required_novelty": 0.3,
                },
                "grounding": {
                    "answer_basis": {
                        "current_state": {
                            "mood": "positive",
                            "activation": "intense",
                            "tension": "moderate",
                            "interest": "moderate",
                            "engagement": "very_high",
                        }
                    }
                },
                "validation": {},
                "style": {},
            }
        },
    }
    request["llm_instruction"] = build_llm_instruction(request)
    return request


def _instruction_payload(transported: dict) -> dict:
    prompt = transported["llm_instruction"]["prompt"]
    return json.loads(prompt.split("DONNÉES DU JOB COURANT :\n", 1)[1])


def test_la_poste_transports_complete_motor_authored_llm_instruction_not_internal_context():
    transported = request_from_job(_encode_request(), causal_seq=7)
    serialized = json.dumps(transported, ensure_ascii=False)
    payload = _instruction_payload(transported)
    frame = payload["causal_frame"]

    assert transported["task"] == "encode_message"
    assert transported["causal_seq"] == 7
    assert "context" not in transported
    assert "decision" not in transported
    assert "causal_frame" not in transported
    assert transported["llm_instruction"]["schema_name"] == "encode_message"
    assert frame["state_basis"]["current_state"]["mood"] == "positive"
    assert "communicative_payload" not in frame
    assert "propositions" not in serialized
    assert "fallback_text" not in serialized
    assert "Mon état fonctionnel" not in serialized


def test_instruction_preserves_causal_state_without_llm_work_semantic_rewrite():
    transported = request_from_job(_encode_request(), causal_seq=7)
    frame = _instruction_payload(transported)["causal_frame"]

    assert frame["state_basis"]["current_state"] == {
        "mood": "positive",
        "activation": "intense",
        "tension": "moderate",
        "interest": "moderate",
        "engagement": "very_high",
    }
    assert frame["selected_sources"] == ["current_state"]
    assert frame["semantic_focus"] == ["current_state"]
    serialized_frame = json.dumps(frame, ensure_ascii=False)
    assert "wellbeing_summary" not in serialized_frame
    assert "energy_level" not in serialized_frame
    assert "preference_answer" not in serialized_frame
    assert "social_response" not in serialized_frame
