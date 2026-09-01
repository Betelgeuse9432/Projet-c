from __future__ import annotations

from codec_protocol.poste import request_from_job
from codec_protocol.version import PROTOCOL_VERSION


def _request(intent: dict) -> dict:
    return {
        "protocol_version": PROTOCOL_VERSION,
        "job_id": "job_test",
        "interpreter_id": "project-c.nora.interpreter",
        "subject_id": "nora",
        "task": "encode_message",
        "contract_version": "1.0",
        "created_at": "2026-09-01T08:00:00Z",
        "snapshot_revision": 1,
        "context": {
            "sender_id": "nora",
            "recipient_id": "horizon",
            "agent_display_name": "Nora",
            "dialogue_context": [{"speaker": "horizon", "text": "ne doit jamais sortir"}],
        },
        "trigger": {"source_message_id": "msg_current"},
        "constraints": {"llm_role": "language_codec_only"},
        "decision": {"communicative_intent": intent},
    }


def _base_intent() -> dict:
    return {
        "authority": "causal_core",
        "decision_origin": "external_stimulus",
        "recipient": "horizon",
        "selected_intention": {"kind": "communicate", "utility": 0.9},
        "intent_vector": {"communicate": 0.9, "answer": 0.8},
        "parametric_intent": {},
        "semantic_focus": ["desire"],
        "speech_plan": {
            "act": "answer",
            "response_relation": "response_to_external_stimulus",
            "length": "short",
        },
        "communicative_payload": {
            "selected_sources": ["desire"],
            "relation_to_previous_turn": "expand_previous_answer",
            "required_novelty": 0.8,
            "previous_output_text": "Ancienne phrase qui ne doit jamais franchir La Poste.",
            "propositions": [{"content": "Phrase française historique."}],
            "fallback_text": "Autre phrase française historique.",
        },
        "grounding": {
            "answer_basis": {
                "desire_state": {
                    "behavioral_tendencies": {"openness_to_contact": "high"},
                },
                "current_stimulus": {
                    "questions": [{
                        "type": "desire_query",
                        "domain": "desire",
                        "aspect": "situational_willingness",
                        "answer_form": "boolean",
                        "target": "nora",
                    }],
                },
            }
        },
        "validation": {},
        "style": {},
    }


def test_encode_transport_contains_only_current_causal_intent_not_conversation_context():
    transported = request_from_job(_request(_base_intent()), causal_seq=1)
    frame = transported["causal_frame"]

    assert "context" not in transported
    assert "surface_context" not in frame
    assert "previous_output_text" not in str(frame)
    assert "Phrase française historique" not in str(frame)
    assert frame["stimulus_semantics"]["questions"][0]["aspect"] == "situational_willingness"


def test_self_correction_original_intent_contains_causal_structure_not_old_french_payload():
    original = _base_intent()
    correction = {
        "authority": "causal_core",
        "decision_origin": "self_perception",
        "recipient": "horizon",
        "selected_intention": {"kind": "self_correct", "utility": 0.9},
        "intent_vector": {"communicate": 0.9, "self_correction": 0.9},
        "parametric_intent": {},
        "semantic_focus": ["self_expression", "previous_utterance"],
        "speech_plan": {"act": "self_correct", "length": "short"},
        "communicative_payload": {
            "selected_sources": ["self_perception"],
            "relation_to_previous_turn": "new_turn",
            "required_novelty": 0.8,
        },
        "grounding": {
            "answer_basis": {
                "original_internal_intent": original,
                "previous_spoken_text": "Mauvaise formulation réellement prononcée.",
                "expression_alignment": {"mismatch_score": 0.8},
            }
        },
        "validation": {},
        "style": {},
    }

    transported = request_from_job(_request(correction), causal_seq=2)
    basis = transported["causal_frame"]["state_basis"]
    snapshot = basis["original_internal_intent"]
    payload = snapshot["communicative_payload"]

    assert payload["selected_sources"] == ["desire"]
    assert "propositions" not in payload
    assert "fallback_text" not in payload
    assert "previous_output_text" not in payload
    assert basis["previous_spoken_text"] == "Mauvaise formulation réellement prononcée."
    assert snapshot["stimulus_semantics"]["questions"][0]["aspect"] == "situational_willingness"


def test_decode_transport_drops_local_context_and_keeps_only_current_utterance():
    request = {
        "protocol_version": PROTOCOL_VERSION,
        "job_id": "job_decode",
        "interpreter_id": "project-c.nora.interpreter",
        "subject_id": "nora",
        "task": "decode_message",
        "contract_version": "1.0",
        "created_at": "2026-09-01T08:00:00Z",
        "snapshot_revision": 1,
        "context": {
            "sender_id": "horizon",
            "recipient_id": "nora",
            "dialogue_context": [{"speaker": "nora", "text": "ancien texte"}],
        },
        "trigger": {
            "event_type": "message_received",
            "actor_id": "horizon",
            "text": "et donc ?",
            "raw_text": "et donc ?",
            "message_id": "msg_now",
        },
        "constraints": {"llm_role": "language_codec_only"},
    }

    transported = request_from_job(request, causal_seq=3)

    assert "context" not in transported
    assert transported["trigger"]["raw_text"] == "et donc ?"
    assert transported["causal_frame"] == {
        "kind": "language_perception_request",
        "perception_role": "external_utterance",
    }
    assert "ancien texte" not in str(transported)
