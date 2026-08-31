from __future__ import annotations

from llm_work.language_bridge import language_brief_from_causal_frame
from llm_work.poste_processor import PosteCodecProcessor


def _frame(**overrides):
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
        "surface_context": {"previous_output_text": "", "relation_to_previous_turn": "new_turn", "required_novelty": 0.3},
    }
    frame.update(overrides)
    return frame


def test_wellbeing_brief_does_not_expose_full_state_report():
    frame = _frame(
        selected_sources=["current_state"],
        state_basis={
            "current_state": {
                "mood": "positive",
                "activation": "intense",
                "tension": "moderate",
                "interest": "moderate",
                "engagement": "very_high",
            }
        },
        stimulus_semantics={
            "questions": [{"type": "state_query", "domain": "internal_state", "aspect": "general", "answer_form": "open", "target": "nora"}],
        },
    )
    brief = language_brief_from_causal_frame(frame)
    content = brief["content"]
    assert content["meaning"] == "wellbeing_summary"
    assert content["overall"] == "positive"
    assert content["energy_level"] == "very_high"
    assert content["max_details"] == 1
    assert content["do_not_enumerate_all_state_dimensions"] is True
    assert "interest" not in content
    assert "engagement" not in content


def test_social_reaction_is_a_response_act_not_a_copyable_fact():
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
    brief = language_brief_from_causal_frame(frame)
    content = brief["content"]
    assert content["meaning"] == "social_response"
    assert content["response_to"] == "social_reaction"
    assert content["greeting_allowed"] is False
    assert content["do_not_echo_stimulus_as_own_statement"] is True


def test_desire_boolean_question_becomes_situational_willingness():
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
    brief = language_brief_from_causal_frame(frame)
    content = brief["content"]
    assert content["meaning"] == "situational_willingness"
    assert content["stance"] == "open"
    assert content["social_coloring"] == "playful"
    assert content["natural_followup_question_allowed"] is True


def test_self_correction_recovers_original_intention_instead_of_empty_facts():
    original = {
        "authority": "nora_core",
        "decision_origin": "external_stimulus",
        "selected_intention": {"kind": "communicate", "utility": 0.9},
        "intent_vector": {"communicate": 0.9, "answer": 0.8},
        "parametric_intent": {},
        "recipient": "horizon",
        "semantic_focus": ["desire"],
        "communicative_payload": {
            "selected_sources": ["desire"],
            "previous_output_text": "",
            "relation_to_previous_turn": "new_turn",
            "required_novelty": 0.3,
        },
        "speech_plan": {"act": "answer", "response_relation": "response_to_external_stimulus"},
        "grounding": {
            "answer_basis": {
                "desire_state": {
                    "behavioral_tendencies": {
                        "openness_to_contact": "high",
                        "playfulness": "high",
                    },
                    "active_goals": [],
                }
            }
        },
        "stimulus_semantics": {
            "questions": [{
                "type": "desire_query",
                "domain": "desire",
                "aspect": "situational_willingness",
                "answer_form": "boolean",
                "target": "nora",
            }]
        },
    }
    frame = _frame(
        decision_origin="self_perception",
        selected_intention={"kind": "self_correct", "utility": 0.9},
        selected_sources=["self_perception"],
        state_basis={
            "original_internal_intent": original,
            "previous_spoken_text": "Salut ! C’est trop cool, tu pètes la forme !",
            "expression_alignment": {"mismatch_score": 0.8},
        },
    )
    brief = language_brief_from_causal_frame(frame)
    content = brief["content"]
    assert content["meaning"] == "self_correction"
    assert content["target_content"]["meaning"] == "situational_willingness"
    assert content["target_content"]["stance"] == "open"
    assert content["must_preserve_original_intention"] is True


def test_unchanged_self_correction_is_blocking():
    brief = {
        "content": {
            "meaning": "self_correction",
            "previous_spoken_text": "Ça dépend de ce que tu proposes.",
            "must_change_surface_if_previous_was_misaligned": True,
        }
    }
    violations = PosteCodecProcessor._bridge_blocking_violations(
        brief,
        {"text": "  Ça dépend de ce que tu proposes.  "},
    )
    assert violations
    assert "unchanged_surface" in violations[0]
