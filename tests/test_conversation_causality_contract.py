from __future__ import annotations

import json

from causal_motor.appraisal import DecoderPolicy, MemoryPolicy
from causal_motor.communicative_payload import build_communicative_payload
from causal_motor.llm_instruction import DECODE_INSTRUCTION, ENCODE_INSTRUCTION
from causal_motor.self_perception import analyze_expression
from codec_protocol.output_intent import build_output_intent_vector
from codec_protocol.poste import causal_frame_from_intent


def _decoded(*, domain: str = "desire", aspect: str = "situational_willingness") -> dict:
    return {
        "primary_act": 0,
        "speech_acts": [
            {"type": "question", "subtype": "", "target": "assistant", "strength": 0.8, "confidence": 0.95}
        ],
        "topics": ["activity"],
        "literal_summary": "question courante",
        "questions": [
            {
                "type": "desire_query",
                "target": "assistant",
                "domain": domain,
                "aspect": aspect,
                "temporal_scope": "current",
                "answer_form": "boolean",
                "filters": [],
                "confidence": 0.95,
            }
        ],
        "requests": [],
        "propositions": [],
        "entities": [],
        "references": [],
        "dialogue_relation": {"type": "new_topic", "target_turn": "none", "confidence": 0.9},
        "temporal_references": [],
        "pragmatics": {
            "expressed_valence": 0.0,
            "intensity": 0.4,
            "warmth": 0.4,
            "hostility": 0.0,
            "uncertainty": 0.0,
            "humor": 0.0,
            "sarcasm": 0.0,
            "teasing": 0.0,
            "provocation": 0.0,
            "politeness": 0.5,
            "urgency": 0.0,
            "absurdity": 0.0,
        },
        "intent_axes": {
            "response_expected": 0.8,
            "information_seeking": 0.4,
            "explanation_seeking": 0.0,
            "confirmation_seeking": 0.3,
            "action_seeking": 0.0,
            "memory_relevance": 0.0,
            "self_state_relevance": 0.0,
            "capability_relevance": 0.0,
            "activity_relevance": 0.2,
            "understanding_relevance": 0.0,
            "behavior_relevance": 0.0,
            "motivation_relevance": 0.0,
            "knowledge_relevance": 0.0,
            "relationship_relevance": 0.0,
            "answer_relevance": 0.6,
            "desire_relevance": 0.9,
            "goal_relevance": 0.0,
            "origin_relevance": 0.0,
            "evaluation_relevance": 0.0,
            "meta_conversation": 0.0,
            "social_contact": 0.2,
            "correction_force": 0.0,
            "self_reference": 0.6,
            "other_reference": 0.0,
        },
        "expressed_states": [],
        "ambiguities": [],
        "decoder_confidence": 0.95,
    }


def test_b_decode_contract_is_current_utterance_only_and_semantically_precise():
    prompt = DECODE_INSTRUCTION.casefold()
    assert "aucun historique conversationnel" in prompt
    assert "situational_willingness" in DECODE_INSTRUCTION
    assert "préférence durable" in DECODE_INSTRUCTION
    assert "previous_assistant" in DECODE_INSTRUCTION
    assert "ne décide pas ce que l'entité doit répondre" in DECODE_INSTRUCTION


def test_c_decoder_policy_does_not_reinterpret_raw_french():
    frame = _decoded()
    left = DecoderPolicy.normalize(
        "bonjour totalement différent ?", frame, subject_id="nora", display_name="Nora"
    )
    right = DecoderPolicy.normalize(
        "aucun des mêmes mots", frame, subject_id="nora", display_name="Nora"
    )
    assert left == right
    assert left["questions"][0]["aspect"] == "situational_willingness"


def test_c_memory_policy_uses_semantic_remember_request_not_trigger_words():
    frame = _decoded(domain="other", aspect="other")
    frame["speech_acts"] = [
        {"type": "request", "subtype": "", "target": "assistant", "strength": 0.9, "confidence": 0.95}
    ]
    frame["requests"] = [
        {"action": "remember", "target": "fact", "style": "none", "explicit": True, "confidence": 0.95}
    ]
    result = MemoryPolicy.decide(
        "phrase arbitraire sans mot déclencheur historique",
        frame,
        {"salience": 0.2, "valence": 0.0},
        actor_id="horizon",
    )
    assert result["store"] is True
    assert result["reason"] == "explicit_request"


def test_d_expression_spec_contains_causes_but_no_prefabricated_surface():
    frame = _decoded()
    basis = {
        "desire_state": {
            "behavioral_tendencies": {"openness": 0.7},
            "actual_affect": {"valence": 0.3},
        }
    }
    payload = build_communicative_payload(
        actor_id="horizon",
        decoded=frame,
        action_kind="communicate",
        intent_vector={"answer": 0.9, "content_desire": 0.95},
        basis=basis,
        selected_sources=["desire"],
        recent_decisions=[],
        performance=False,
    )
    serialized = json.dumps(payload, ensure_ascii=False)
    assert payload["version"] == "2.0"
    assert payload["selected_sources"] == ["desire"]
    assert payload["content_goals"][0]["basis_key"] == "desire_state"
    assert "fallback_text" not in payload
    assert "previous_output_text" not in payload
    assert "Mon état" not in serialized
    assert "Je veux" not in serialized
    assert "expression_spec" in ENCODE_INSTRUCTION


def test_d_followup_resolves_to_previous_causal_intent_not_previous_surface():
    frame = _decoded(domain="conversation", aspect="continuation")
    frame["dialogue_relation"] = {
        "type": "follow_up",
        "target_turn": "previous_assistant",
        "confidence": 0.95,
    }
    previous_intent = {
        "authority": "nora_core",
        "decision_origin": "external_stimulus",
        "recipient": "horizon",
        "selected_intention": {"kind": "communicate", "utility": 0.8, "reason": "cause"},
        "intent_vector": {"answer": 0.8},
        "parametric_intent": build_output_intent_vector({"answer": 0.8}),
        "semantic_focus": ["desire"],
        "communicative_payload": {
            "version": "2.0",
            "speech_act": "answer",
            "selected_sources": ["desire"],
            "content_goals": [],
            "response_targets": {},
            "relation_to_previous_turn": "current_turn",
            "required_novelty": 0.0,
            "constraints": {},
            "propositions": [],
            "fallback_text": "SURFACE INTERDITE",
            "previous_output_text": "ANCIENNE SURFACE",
        },
        "speech_plan": {"act": "answer", "length": "short"},
        "grounding": {"answer_basis": {"desire_state": {"willingness": 0.7}}, "context_only": {"recent_dialogue": [{"text": "TRANSCRIPT INTERDIT"}]}},
    }
    payload = build_communicative_payload(
        actor_id="horizon",
        decoded=frame,
        action_kind="communicate",
        intent_vector={"answer": 0.8},
        basis={"desire_state": {"willingness": 0.7}},
        selected_sources=["desire"],
        recent_decisions=[
            {"communicative_intent": previous_intent, "text": "SURFACE PARLÉE", "completed_at": "2026-09-01T20:00:00Z"}
        ],
        performance=False,
    )
    resolution = payload["response_targets"]["context_resolution"]
    serialized = json.dumps(resolution, ensure_ascii=False)
    assert resolution["status"] == "resolved"
    assert resolution["target"]["kind"] == "previous_entity_intent"
    assert "SURFACE INTERDITE" not in serialized
    assert "ANCIENNE SURFACE" not in serialized
    assert "TRANSCRIPT INTERDIT" not in serialized
    assert "SURFACE PARLÉE" not in serialized


def test_e_self_perception_compares_against_expression_spec():
    intent = {
        "selected_intention": {"kind": "communicate", "utility": 0.9},
        "communicative_payload": {
            "version": "2.0",
            "speech_act": "answer",
            "selected_sources": ["desire"],
            "response_targets": {"questions": [{"domain": "desire"}]},
        },
        "speech_plan": {"act": "answer"},
    }
    observed = _decoded(domain="desire", aspect="situational_willingness")
    observed["speech_acts"] = [
        {"type": "answer", "subtype": "", "target": "sender", "strength": 0.8, "confidence": 0.95}
    ]
    observed["questions"] = []
    alignment = analyze_expression(intent, observed)
    assert alignment["expression_spec_version"] == "2.0"
    assert alignment["expected_speech_act"] == "answer"
    assert alignment["observed_primary_act"] == "answer"
    assert alignment["mismatch_score"] < 0.25


def test_f_autonomous_initiative_frame_exposes_causal_motive_without_canned_text():
    intent = {
        "authority": "nora_core",
        "decision_origin": "autonomous_tick",
        "recipient": "horizon",
        "selected_intention": {
            "kind": "initiate_contact",
            "utility": 0.81,
            "reason": "La curiosité actuellement activée est la pression dominante.",
        },
        "intent_vector": {"communicate": 0.81, "social_contact": 0.85, "initiative": 1.0},
        "parametric_intent": build_output_intent_vector({
            "communicate": 0.81,
            "initiative": 1.0,
            "social_contact": 0.85,
            "act.initiate_contact": 0.81,
            "epistemic.seek_information": 0.76,
            "relation.contact_maintenance": 0.62,
        }),
        "semantic_focus": ["social_contact"],
        "communicative_payload": {
            "version": "1.0",
            "speech_act": "initiate_contact",
            "selected_sources": ["initiative"],
            "propositions": [],
            "relation_to_previous_turn": "autonomous_initiative",
            "required_novelty": 0.0,
            "fallback_text": "Bonjour Horizon, phrase préfabriquée interdite.",
        },
        "speech_plan": {"act": "initiate_contact", "length": "short"},
        "grounding": {"answer_basis": {"internal_reason": "ancienne compatibilité"}},
        "validation": {},
        "style": {},
    }
    frame = causal_frame_from_intent(intent)
    serialized = json.dumps(frame, ensure_ascii=False)
    assert frame["expression_spec"]["version"] == "2.0"
    assert frame["state_basis"]["initiative"]["utility"] == 0.81
    assert frame["state_basis"]["initiative"]["active_causal_axes"]
    assert "phrase préfabriquée interdite" not in serialized.casefold()
    assert "fallback_text" not in serialized
