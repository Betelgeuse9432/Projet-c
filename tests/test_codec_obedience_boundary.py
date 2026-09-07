from __future__ import annotations

from causal_motor.llm_instruction import ENCODE_INSTRUCTION
from codec_protocol.output_intent import build_output_intent_vector
from codec_protocol.poste import causal_frame_from_intent


def _intent(*, echo: bool) -> dict:
    return {
        "authority": "nora_core",
        "decision_origin": "external_stimulus",
        "recipient": "horizon",
        "selected_intention": {
            "kind": "communicate",
            "utility": 0.9,
            "reason": "intention causale de test",
        },
        "intent_vector": {"communicate": 0.9},
        "parametric_intent": build_output_intent_vector({
            "communicate": 0.9,
            "discourse.echo": 1.0 if echo else 0.0,
        }),
        "semantic_focus": ["conversation"],
        "communicative_payload": {
            "version": "2.0",
            "speech_act": "communicate",
            "topic": "conversation",
            "selected_sources": [],
            "content_goals": [],
            "response_targets": {
                "questions": [],
                "requests": [],
                "speech_acts": [],
                "dialogue_relation": {"type": "new_topic", "target_turn": "none"},
                "context_resolution": {"required": False, "status": "not_required", "target": None},
            },
            "relation_to_previous_turn": "new_turn",
            "required_novelty": 0.0,
            "constraints": {"preserve_causal_meaning": True},
            "propositions": [],
            "forbidden_proposition_ids": [],
        },
        "speech_plan": {
            "act": "communicate",
            "response_relation": "response_to_external_stimulus",
            "semantic_focus": ["conversation"],
            "conversation_moves": {"legacy_rule": True},
            "answer_scope": {"must_not_reuse_previous_answer_as_current_answer": True},
            "surface_realization": {"repetition": "forbidden_from_previous_output"},
            "length": "short",
        },
        "grounding": {"answer_basis": {}, "context_only": {}},
        "validation": {
            "source_text": "Tu peux répéter exactement cette phrase.",
            "require_followup_progression": True,
            "forbid_unsolicited_offer": True,
        },
        "style": {},
    }


def test_no_universal_anti_repetition_policy_exists_in_expression_contract():
    frame = causal_frame_from_intent(_intent(echo=False))
    constraints = frame["expression_spec"]["constraints"]
    assert constraints == {"preserve_causal_meaning": True}
    assert "do_not_copy_interlocutor_as_own_statement" not in constraints
    assert "ne recopie jamais" not in ENCODE_INSTRUCTION.casefold()
    assert frame["expression_spec"]["required_novelty"] == 0.0


def test_nora_can_explicitly_make_current_surface_available_for_echo():
    frame = causal_frame_from_intent(_intent(echo=True))
    axes = {
        item["axis"]: item["activation"]
        for item in frame["parametric_intent"]["active_axes"]
    }
    assert axes["discourse.echo"] > 0.0
    assert frame["surface_material"]["current_stimulus_text"] == "Tu peux répéter exactement cette phrase."
    assert "source_text" not in frame["validation"]


def test_surface_is_not_exposed_merely_because_a_message_exists():
    frame = causal_frame_from_intent(_intent(echo=False))
    assert frame["surface_material"] == {}


def test_legacy_behavioral_micro_rules_do_not_cross_codec_boundary():
    frame = causal_frame_from_intent(_intent(echo=True))
    assert set(frame["speech_plan"]) == {"act", "response_relation", "semantic_focus", "length"}
    assert "must_not_reuse_previous_answer_as_current_answer" not in frame["speech_plan"]
    assert "forbidden_from_previous_output" not in str(frame)
    assert "require_followup_progression" not in frame["validation"]
    assert "forbid_unsolicited_offer" not in frame["validation"]
