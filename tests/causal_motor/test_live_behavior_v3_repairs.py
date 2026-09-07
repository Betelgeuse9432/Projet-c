from __future__ import annotations

import unittest

from causal_motor.communicative_payload import build_communicative_payload
from causal_motor.llm_instruction import ENCODE_INSTRUCTION
from causal_motor.self_perception import analyze_expression
from codec_protocol.output_intent import build_output_intent_vector
from codec_protocol.parametric import INTENT_AXES
from codec_protocol.poste import causal_frame_from_intent
from codec_protocol.semantic_frame import validate_decode_frame


def frame(
    *,
    act: str,
    questions: list[dict] | None = None,
    propositions: list[dict] | None = None,
    expressed_states: list[dict] | None = None,
    intent_updates: dict[str, float] | None = None,
    expressed_valence: float = 0.0,
) -> dict:
    intent = {name: 0.0 for name in INTENT_AXES}
    intent.update(intent_updates or {})
    return validate_decode_frame({
        "primary_act": 0,
        "speech_acts": [{
            "type": act,
            "subtype": "",
            "target": "nora",
            "strength": 1.0,
            "confidence": 0.98,
        }],
        "topics": ["conversation"],
        "literal_summary": "Stimulus de régression v3.",
        "questions": questions or [],
        "requests": [],
        "propositions": propositions or [],
        "entities": [],
        "references": [],
        "dialogue_relation": {
            "type": "new_topic",
            "target_turn": "none",
            "confidence": 0.95,
        },
        "temporal_references": [],
        "pragmatics": {
            "expressed_valence": expressed_valence,
            "intensity": 0.5,
            "warmth": 0.7,
            "hostility": 0.0,
            "uncertainty": 0.1,
            "humor": 0.0,
            "sarcasm": 0.0,
            "teasing": 0.0,
            "provocation": 0.0,
            "politeness": 0.6,
            "urgency": 0.0,
            "absurdity": 0.0,
        },
        "intent_axes": intent,
        "expressed_states": expressed_states or [],
        "ambiguities": [],
        "decoder_confidence": 0.97,
    })


class LiveBehaviorV3RepairTests(unittest.TestCase):
    def test_positive_sender_update_selects_social_contact_without_prefabricated_surface(self):
        decoded = frame(
            act="statement",
            propositions=[{
                "subject": "sender_project", "predicate": "progresses", "object": "well",
                "polarity": True, "certainty": 0.96,
            }],
            expressed_states=[{
                "entity": "sender", "state": "happy", "polarity": True,
                "source": "explicit_statement", "confidence": 0.96,
            }],
            intent_updates={"social_contact": 0.70, "other_reference": 1.0},
            expressed_valence=0.8,
        )
        payload = build_communicative_payload(
            actor_id="horizon", decoded=decoded, action_kind="communicate",
            intent_vector={"social_contact": 0.70, "answer": 0.40, "correct": 0.0},
            basis={}, selected_sources=[], recent_decisions=[], performance=False,
        )
        self.assertEqual(payload["speech_act"], "social_contact")
        self.assertNotIn("fallback_text", payload)
        self.assertEqual(payload["propositions"], [])

    def test_thanks_selects_acknowledgement_without_canned_reply(self):
        decoded = frame(
            act="thanks",
            intent_updates={"social_contact": 0.8, "response_expected": 0.45},
            expressed_valence=0.5,
        )
        payload = build_communicative_payload(
            actor_id="horizon", decoded=decoded, action_kind="acknowledge",
            intent_vector={"acknowledge": 0.7, "social_contact": 0.8, "answer": 0.2, "correct": 0.0},
            basis={}, selected_sources=[], recent_decisions=[], performance=False,
        )
        self.assertEqual(payload["speech_act"], "acknowledge")
        self.assertNotIn("fallback_text", payload)

    def test_willingness_question_keeps_desire_source_and_exact_question_aspect(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "desire_query", "target": "nora", "domain": "desire",
                "aspect": "willingness_to_do_something_together", "temporal_scope": "current",
                "answer_form": "boolean", "filters": [], "confidence": 0.97,
            }],
            intent_updates={
                "response_expected": 0.95, "information_seeking": 0.8,
                "desire_relevance": 0.95, "self_reference": 0.9,
            },
        )
        payload = build_communicative_payload(
            actor_id="horizon", decoded=decoded, action_kind="communicate",
            intent_vector={"answer": 0.9, "content_desire": 0.95, "social_contact": 0.2, "correct": 0.0},
            basis={"desire_state": {
                "active_goals": [{"title": "Maintenir sa continuité"}],
                "behavioral_tendencies": {"openness_to_contact": "high", "playfulness": "high"},
                "actual_affect": {},
            }},
            selected_sources=["desire"], recent_decisions=[], performance=False,
        )
        self.assertEqual(payload["selected_sources"], ["desire"])
        question = payload["response_targets"]["questions"][0]
        self.assertEqual(question["domain"], "desire")
        self.assertEqual(question["aspect"], "willingness_to_do_something_together")
        self.assertEqual(payload["content_goals"][0]["basis_key"], "desire_state")

    def test_concrete_preference_keeps_preference_question_without_global_goal_surface(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "desire_query", "target": "nora", "domain": "desire",
                "aspect": "preference_about_chocolate", "temporal_scope": "unspecified",
                "answer_form": "boolean", "filters": ["chocolate"], "confidence": 0.98,
            }],
            intent_updates={
                "response_expected": 0.95, "information_seeking": 0.85,
                "desire_relevance": 1.0, "self_reference": 0.95,
            },
        )
        payload = build_communicative_payload(
            actor_id="horizon", decoded=decoded, action_kind="communicate",
            intent_vector={"answer": 0.9, "content_desire": 1.0, "social_contact": 0.15, "correct": 0.0},
            basis={"desire_state": {
                "active_goals": [{"title": "Maintenir sa continuité"}],
                "behavioral_tendencies": {"openness_to_contact": "high", "playfulness": "high"},
                "actual_affect": {},
            }},
            selected_sources=["desire"], recent_decisions=[], performance=False,
        )
        self.assertEqual(payload["relation_to_previous_turn"], "new_turn")
        self.assertEqual(payload["response_targets"]["questions"][0]["aspect"], "preference_about_chocolate")
        self.assertEqual(payload["propositions"], [])

    def test_new_desire_question_is_not_consumed_as_previous_desire_followup(self):
        preference = frame(
            act="question",
            questions=[{
                "type": "desire_query", "target": "nora", "domain": "desire",
                "aspect": "preference_about_chocolate", "temporal_scope": "unspecified",
                "answer_form": "boolean", "filters": ["chocolate"], "confidence": 0.98,
            }],
            intent_updates={"response_expected": 0.95, "information_seeking": 0.85, "desire_relevance": 1.0},
        )
        basis = {"desire_state": {
            "active_goals": [{"title": "Maintenir sa continuité"}],
            "behavioral_tendencies": {"openness_to_contact": "high", "playfulness": "high"},
            "actual_affect": {},
        }}
        first = build_communicative_payload(
            actor_id="horizon", decoded=preference, action_kind="communicate",
            intent_vector={"answer": 0.9, "content_desire": 1.0}, basis=basis,
            selected_sources=["desire"], recent_decisions=[], performance=False,
        )
        recent = [{"communicative_intent": {"communicative_payload": first}}]

        willingness = frame(
            act="question",
            questions=[{
                "type": "desire_query", "target": "nora", "domain": "desire",
                "aspect": "desire_about_proposed_activity", "temporal_scope": "current",
                "answer_form": "boolean", "filters": ["with_sender"], "confidence": 0.96,
            }],
            intent_updates={"response_expected": 0.95, "information_seeking": 0.82, "desire_relevance": 0.95},
        )
        willingness["dialogue_relation"] = {
            "type": "continuation", "target_turn": "previous_assistant", "confidence": 0.72,
        }
        second = build_communicative_payload(
            actor_id="horizon", decoded=willingness, action_kind="communicate",
            intent_vector={"answer": 0.82, "content_desire": 0.95}, basis=basis,
            selected_sources=["desire"], recent_decisions=recent, performance=False,
        )
        self.assertEqual(second["relation_to_previous_turn"], "new_turn")
        self.assertFalse(second["response_targets"]["context_resolution"]["required"])

    def test_language_codec_instruction_requires_fidelity_not_a_behavior_policy(self):
        prompt = ENCODE_INSTRUCTION.casefold()
        self.assertIn("réalise exactement cette intention", prompt)
        self.assertIn("une répétition, une citation, un écho", prompt)
        self.assertNotIn("ne recopie jamais", prompt)

    def test_social_encode_keeps_current_stimulus_semantics_without_canned_surface(self):
        stimulus = frame(
            act="statement",
            propositions=[{
                "subject": "sender_project", "predicate": "progresses", "object": "well",
                "polarity": True, "certainty": 0.96,
            }],
            expressed_states=[{
                "entity": "sender", "state": "happy", "polarity": True,
                "source": "explicit_statement", "confidence": 0.96,
            }],
            intent_updates={"social_contact": 0.7}, expressed_valence=0.8,
        )
        intent = {
            "authority": "nora_core",
            "decision_origin": "external_stimulus",
            "selected_intention": {"kind": "communicate", "utility": 0.7, "reason": "test"},
            "intent_vector": {"social_contact": 0.7},
            "parametric_intent": build_output_intent_vector({"social_contact": 0.7, "act.react": 0.7}),
            "recipient": "horizon",
            "communicative_payload": {
                "version": "2.0", "speech_act": "social_contact", "topic": "conversation",
                "selected_sources": [], "content_goals": [], "response_targets": {},
                "relation_to_previous_turn": "new_turn", "required_novelty": 0.0,
                "constraints": {"preserve_causal_meaning": True}, "propositions": [],
            },
            "speech_plan": {"act": "social_contact", "semantic_focus": ["conversation"], "length": "short"},
            "grounding": {"answer_basis": {"current_stimulus": stimulus}, "context_only": {}},
            "style": {}, "performance": {"enabled": False}, "validation": {},
        }
        compact = causal_frame_from_intent(intent)
        self.assertEqual(compact["stimulus_semantics"]["speech_acts"][0]["type"], "statement")
        self.assertEqual(compact["stimulus_semantics"]["expressed_states"][0]["state"], "happy")
        self.assertEqual(compact["surface_material"], {})

    def test_fine_thank_axis_prevents_false_self_correction(self):
        intended = {
            "speech_plan": {"act": "social_contact", "semantic_focus": [], "conversation_moves": {"may_ask_question": False}},
            "intent_vector": {"social_contact": 0.7},
            "parametric_intent": {
                "active_axes": [
                    {"axis": "act.thank", "activation": 1.0},
                    {"axis": "relation.gratitude", "activation": 1.0},
                ]
            },
        }
        self_decoded = {
            "primary_act": 0,
            "speech_acts": [{"type": "thanks"}],
            "questions": [], "topics": [], "decoder_confidence": 0.98,
        }
        alignment = analyze_expression(intended, self_decoded)
        self.assertEqual(alignment["components"]["act_mismatch"], 0.0)
        self.assertLess(alignment["mismatch_score"], 0.10)


if __name__ == "__main__":
    unittest.main()
