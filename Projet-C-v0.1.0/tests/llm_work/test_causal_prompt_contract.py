from __future__ import annotations

import json

from llm_work.poste_processor import PosteCodecProcessor
from llm_work.prompts import build_prompt


def _request(frame: dict) -> dict:
    return {
        "protocol_version": "3.0",
        "job_id": "job_test",
        "interpreter_id": "project-c.nora.interpreter",
        "subject_id": "nora",
        "task": "encode_message",
        "contract_version": "transport-v1",
        "causal_seq": 12,
        "context": {
            "agent_display_name": "Nora",
            "recipient_id": "horizon",
        },
        "trigger": {
            "source_message_id": "msg_source",
        },
        "constraints": {
            "llm_role": "language_codec_only",
        },
        "causal_frame": frame,
    }


def _frame(**overrides) -> dict:
    frame = {
        "kind": "communicative_intent",
        "authority": "nora_core",
        "decision_origin": "external_stimulus",
        "recipient": "horizon",
        "selected_intention": {"kind": "communicate", "utility": 0.8},
        "intent_vector": {"communicate": 0.8, "answer": 0.7, "social_contact": 0.2},
        "parametric_intent": {},
        "semantic_focus": [],
        "speech_plan": {"act": "answer", "response_relation": "response_to_external_stimulus"},
        "selected_sources": [],
        "state_basis": {},
        "stimulus_semantics": {},
        "validation": {},
        "style": {},
        "surface_context": {
            "previous_output_text": "",
            "relation_to_previous_turn": "new_turn",
            "required_novelty": 0.3,
        },
    }
    frame.update(overrides)
    return frame


def _payload_from_prompt(frame: dict) -> dict:
    _, prompt = build_prompt(_request(frame))
    return json.loads(prompt.split("DONNÉES :\n", 1)[1])


def test_social_stimulus_reaches_llm_as_causal_semantics_not_python_response_label():
    frame = _frame(
        selected_intention={"kind": "acknowledge", "utility": 0.8},
        intent_vector={"communicate": 0.8, "acknowledge": 0.8, "social_contact": 0.7},
        speech_plan={"act": "acknowledge", "response_relation": "response_to_external_stimulus"},
        stimulus_semantics={
            "primary_act": 0,
            "speech_acts": [{"type": "social_reaction", "subtype": "positive", "target": "assistant"}],
            "propositions": [{"subject": "nora", "predicate": "is", "object": "very energetic"}],
            "pragmatics": {"warmth": 0.8, "humor": 0.2},
        },
    )
    payload = _payload_from_prompt(frame)
    causal = payload["causal_frame"]

    assert causal["selected_intention"]["kind"] == "acknowledge"
    assert causal["stimulus_semantics"]["speech_acts"][0]["type"] == "social_reaction"
    assert causal["stimulus_semantics"]["propositions"][0]["object"] == "very energetic"
    serialized = json.dumps(causal, ensure_ascii=False)
    assert "social_response" not in serialized
    assert "greeting_allowed" not in serialized
    assert "do_not_echo_stimulus_as_own_statement" not in serialized


def test_desire_state_reaches_llm_without_situational_willingness_precomputation():
    frame = _frame(
        selected_sources=["desire"],
        state_basis={
            "desire_state": {
                "behavioral_tendencies": {
                    "openness_to_contact": "high",
                    "playfulness": "high",
                },
                "active_goals": [],
            }
        },
        stimulus_semantics={
            "questions": [{
                "type": "desire_query",
                "domain": "desire",
                "aspect": "situational_willingness",
                "answer_form": "boolean",
                "target": "nora",
            }],
        },
    )
    payload = _payload_from_prompt(frame)
    causal = payload["causal_frame"]

    assert causal["state_basis"]["desire_state"]["behavioral_tendencies"]["openness_to_contact"] == "high"
    assert causal["stimulus_semantics"]["questions"][0]["aspect"] == "situational_willingness"
    assert "stance" not in causal
    assert "social_coloring" not in causal


def test_self_correction_prompt_contains_original_intention_and_bad_surface():
    original = {
        "authority": "nora_core",
        "decision_origin": "external_stimulus",
        "selected_intention": {"kind": "communicate", "utility": 0.9},
        "intent_vector": {"communicate": 0.9, "answer": 0.8},
        "semantic_focus": ["desire"],
        "grounding": {
            "answer_basis": {
                "desire_state": {
                    "behavioral_tendencies": {
                        "openness_to_contact": "high",
                        "playfulness": "high",
                    }
                }
            }
        },
    }
    frame = _frame(
        decision_origin="self_perception",
        selected_intention={"kind": "self_correct", "utility": 0.9},
        selected_sources=["self_perception"],
        state_basis={
            "original_internal_intent": original,
            "previous_spoken_text": "Salut ! C'est trop cool, tu pètes la forme !",
            "expression_alignment": {"mismatch_score": 0.8},
        },
    )
    payload = _payload_from_prompt(frame)
    basis = payload["causal_frame"]["state_basis"]

    assert basis["original_internal_intent"]["semantic_focus"] == ["desire"]
    assert basis["previous_spoken_text"] == "Salut ! C'est trop cool, tu pètes la forme !"
    assert basis["expression_alignment"]["mismatch_score"] == 0.8


def test_unchanged_self_correction_is_structurally_blocked():
    frame = _frame(
        decision_origin="self_perception",
        selected_intention={"kind": "self_correct", "utility": 0.9},
        state_basis={
            "previous_spoken_text": "Ça dépend de ce que tu proposes.",
        },
    )
    violations = PosteCodecProcessor._causal_blocking_violations(
        frame,
        {"text": "  Ça dépend de ce que tu proposes.  "},
    )

    assert violations
    assert "unchanged_surface" in violations[0]


def test_answer_that_only_echoes_current_stimulus_is_blocked_before_publication():
    frame = _frame(
        speech_plan={"act": "answer", "response_relation": "response_to_external_stimulus"},
        stimulus_semantics={"literal_summary": "Bonjour Nora, comment vas-tu ?"},
    )

    violations = PosteCodecProcessor._causal_blocking_violations(
        frame,
        {"text": "Bonjour Nora, comment vas tu ?"},
        subject_id="nora",
    )

    assert any("answer_echoes_stimulus" in value for value in violations)


def test_nora_cannot_address_herself_as_the_current_recipient():
    frame = _frame(recipient="horizon")

    violations = PosteCodecProcessor._causal_blocking_violations(
        frame,
        {"text": "Bonjour Nora, je vais plutôt bien."},
        subject_id="nora",
    )

    assert any("speaker_addressed_as_recipient" in value for value in violations)


def test_general_state_prompt_requires_human_scale_synthesis():
    frame = _frame(
        selected_sources=["current_state"],
        state_basis={"current_state": {"valence": 0.1, "tension": 0.4, "engagement": 0.8}},
        stimulus_semantics={
            "literal_summary": "Comment vas-tu ?",
            "questions": [{
                "type": "state_query",
                "target": "nora",
                "domain": "state",
                "aspect": "overall_state",
                "answer_form": "description",
            }],
        },
    )

    _, prompt = build_prompt(_request(frame))
    lowered = prompt.casefold()

    assert "état général" in lowered
    assert "appréciation humaine globale" in lowered
    assert "ne déroule pas successivement" in lowered
    assert "le locuteur est nora" in lowered
    assert "l'interlocuteur est horizon" in lowered
