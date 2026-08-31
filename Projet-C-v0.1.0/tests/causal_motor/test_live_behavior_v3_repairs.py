from __future__ import annotations

import unittest

from causal_motor.communicative_payload import build_communicative_payload
from causal_motor.self_perception import analyze_expression
from codec_protocol.compact import compact_for_encode
from codec_protocol.output_intent import build_output_intent_vector
from codec_protocol.parametric import INTENT_AXES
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
    def test_positive_sender_update_social_fallback_is_not_a_greeting(self):
        decoded = frame(
            act="statement",
            propositions=[{
                "subject": "sender_project",
                "predicate": "progresses",
                "object": "well",
                "polarity": True,
                "certainty": 0.96,
            }],
            expressed_states=[{
                "entity": "sender",
                "state": "happy",
                "polarity": True,
                "source": "explicit_statement",
                "confidence": 0.96,
            }],
            intent_updates={"social_contact": 0.70, "other_reference": 1.0},
            expressed_valence=0.8,
        )
        payload = build_communicative_payload(
            actor_id="horizon",
            decoded=decoded,
            action_kind="communicate",
            intent_vector={"social_contact": 0.70, "answer": 0.40, "correct": 0.0},
            basis={},
            selected_sources=[],
            recent_decisions=[],
            performance=False,
        )
        self.assertEqual(payload["speech_act"], "social_contact")
        self.assertNotIn("Bonjour", payload["fallback_text"])
        self.assertIn("bonne nouvelle", payload["fallback_text"])

    def test_thanks_social_fallback_reciprocates_instead_of_greeting(self):
        decoded = frame(
            act="thanks",
            intent_updates={"social_contact": 0.8, "response_expected": 0.45},
            expressed_valence=0.5,
        )
        payload = build_communicative_payload(
            actor_id="horizon",
            decoded=decoded,
            action_kind="acknowledge",
            intent_vector={"acknowledge": 0.7, "social_contact": 0.8, "answer": 0.2, "correct": 0.0},
            basis={},
            selected_sources=[],
            recent_decisions=[],
            performance=False,
        )
        self.assertEqual(payload["fallback_text"], "Avec plaisir.")

    def test_willingness_question_uses_current_disposition_not_global_goal_inventory(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "desire_query",
                "target": "nora",
                "domain": "desire",
                "aspect": "willingness_to_do_something_together",
                "temporal_scope": "current",
                "answer_form": "boolean",
                "filters": [],
                "confidence": 0.97,
            }],
            intent_updates={
                "response_expected": 0.95,
                "information_seeking": 0.8,
                "desire_relevance": 0.95,
                "self_reference": 0.9,
            },
        )
        payload = build_communicative_payload(
            actor_id="horizon",
            decoded=decoded,
            action_kind="communicate",
            intent_vector={"answer": 0.9, "social_contact": 0.2, "correct": 0.0},
            basis={
                "desire_state": {
                    "active_goals": [{"title": "Maintenir sa continuité"}],
                    "behavioral_tendencies": {
                        "openness_to_contact": "high",
                        "playfulness": "high",
                    },
                    "actual_affect": {},
                }
            },
            selected_sources=["desire"],
            recent_decisions=[],
            performance=False,
        )
        text = payload["propositions"][0]["content"]
        self.assertNotIn("objectif", text.casefold())
        self.assertIn("dépend", text.casefold())
        self.assertIn("proposes", text.casefold())

    def test_concrete_preference_without_grounded_preference_does_not_report_global_goal(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "desire_query",
                "target": "nora",
                "domain": "desire",
                "aspect": "preference_about_chocolate",
                "temporal_scope": "unspecified",
                "answer_form": "boolean",
                "filters": ["chocolate"],
                "confidence": 0.98,
            }],
            intent_updates={
                "response_expected": 0.95,
                "information_seeking": 0.85,
                "desire_relevance": 1.0,
                "self_reference": 0.95,
            },
        )
        payload = build_communicative_payload(
            actor_id="horizon",
            decoded=decoded,
            action_kind="communicate",
            intent_vector={"answer": 0.9, "social_contact": 0.15, "correct": 0.0},
            basis={
                "desire_state": {
                    "active_goals": [{"title": "Maintenir sa continuité"}],
                    "behavioral_tendencies": {
                        "openness_to_contact": "high",
                        "playfulness": "high",
                    },
                    "actual_affect": {},
                }
            },
            selected_sources=["desire"],
            recent_decisions=[],
            performance=False,
        )
        self.assertEqual(payload["relation_to_previous_turn"], "new_turn")
        self.assertTrue(payload["propositions"])
        text = payload["propositions"][0]["content"].casefold()
        self.assertIn("préférence", text)
        self.assertNotIn("objectif", text)

    def test_new_desire_question_is_not_consumed_as_followup_of_previous_desire_answer(self):
        preference = frame(
            act="question",
            questions=[{
                "type": "desire_query",
                "target": "nora",
                "domain": "desire",
                "aspect": "preference_about_chocolate",
                "temporal_scope": "unspecified",
                "answer_form": "boolean",
                "filters": ["chocolate"],
                "confidence": 0.98,
            }],
            intent_updates={"response_expected": 0.95, "information_seeking": 0.85, "desire_relevance": 1.0},
        )
        basis = {
            "desire_state": {
                "active_goals": [{"title": "Maintenir sa continuité"}],
                "behavioral_tendencies": {
                    "openness_to_contact": "high",
                    "playfulness": "high",
                },
                "actual_affect": {},
            }
        }
        first = build_communicative_payload(
            actor_id="horizon",
            decoded=preference,
            action_kind="communicate",
            intent_vector={"answer": 0.9, "social_contact": 0.15, "correct": 0.0},
            basis=basis,
            selected_sources=["desire"],
            recent_decisions=[],
            performance=False,
        )
        recent = [{
            "spoken_text": "Je n'ai pas de préférence établie pour le chocolat.",
            "communicative_intent": {"communicative_payload": first},
        }]

        willingness = frame(
            act="question",
            questions=[{
                "type": "desire_query",
                "target": "nora",
                "domain": "desire",
                "aspect": "desire_about_proposed_activity",
                "temporal_scope": "current",
                "answer_form": "boolean",
                "filters": ["with_sender", "shared_activity", "unspecified_details"],
                "confidence": 0.96,
            }],
            intent_updates={"response_expected": 0.95, "information_seeking": 0.82, "desire_relevance": 0.95},
        )
        willingness["dialogue_relation"] = {
            "type": "continuation",
            "target_turn": "previous_assistant",
            "confidence": 0.72,
        }
        second = build_communicative_payload(
            actor_id="horizon",
            decoded=willingness,
            action_kind="communicate",
            intent_vector={"answer": 0.82, "social_contact": 0.28, "correct": 0.0},
            basis=basis,
            selected_sources=["desire"],
            recent_decisions=recent,
            performance=False,
        )
        self.assertEqual(second["relation_to_previous_turn"], "new_turn")
        self.assertTrue(second["propositions"])
        text = second["propositions"][0]["content"].casefold()
        self.assertNotIn("objectif", text)
        self.assertIn("proposes", text)

    def test_state_payload_exposes_facts_without_precomposing_the_final_sentence(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "state_query",
                "target": "nora",
                "domain": "internal_state",
                "aspect": "general",
                "temporal_scope": "current",
                "answer_form": "open",
                "filters": [],
                "confidence": 0.98,
            }],
            intent_updates={"response_expected": 0.95, "information_seeking": 0.8, "self_state_relevance": 1.0},
        )
        payload = build_communicative_payload(
            actor_id="horizon",
            decoded=decoded,
            action_kind="communicate",
            intent_vector={"answer": 0.85, "social_contact": 0.2, "correct": 0.0},
            basis={
                "current_state": {
                    "mood": "positive",
                    "activation": "intense",
                    "tension": "moderate",
                    "interest": "moderate",
                    "engagement": "very_high",
                }
            },
            selected_sources=["current_state"],
            recent_decisions=[],
            performance=False,
        )
        self.assertEqual(len(payload["propositions"]), 2)
        combined = " ".join(item["content"] for item in payload["propositions"])
        self.assertNotIn("Mon état fonctionnel actuel est", combined)
        self.assertNotIn("Ma tension est", combined)
        self.assertIn("plutôt positif", combined)
        self.assertIn("très élevé", combined)

    def test_social_encode_keeps_current_stimulus_and_explicit_sender_state(self):
        stimulus = frame(
            act="statement",
            propositions=[{
                "subject": "sender_project",
                "predicate": "progresses",
                "object": "well",
                "polarity": True,
                "certainty": 0.96,
            }],
            expressed_states=[{
                "entity": "sender",
                "state": "happy",
                "polarity": True,
                "source": "explicit_statement",
                "confidence": 0.96,
            }],
            intent_updates={"social_contact": 0.7},
            expressed_valence=0.8,
        )
        intent = {
            "selected_intention": {"kind": "communicate", "utility": 0.7, "reason": "test"},
            "intent_vector": {"social_contact": 0.7},
            "parametric_intent": build_output_intent_vector({"social_contact": 0.7, "act.react": 0.7}),
            "recipient": "horizon",
            "communicative_payload": {
                "version": "1.0",
                "speech_act": "social_contact",
                "topic": "social_contact",
                "selected_sources": [],
                "propositions": [],
                "relation_to_previous_turn": "new_turn",
                "required_novelty": 0.3,
                "fallback_text": "C'est une bonne nouvelle.",
            },
            "speech_plan": {
                "act": "social_contact",
                "semantic_focus": ["conversation"],
                "required_meanings": [],
                "conversation_moves": {"may_ask_question": False},
                "answer_scope": {},
                "length": "short",
            },
            "grounding": {"answer_basis": {"current_stimulus": stimulus}, "context_only": {}},
            "style": {},
            "performance": {"enabled": False},
        }
        compact = compact_for_encode(intent)
        self.assertIn("stimulus_semantics", compact)
        self.assertEqual(compact["stimulus_semantics"]["speech_acts"][0]["type"], "statement")
        self.assertEqual(compact["stimulus_semantics"]["expressed_states"][0]["state"], "happy")

    def test_fine_thank_axis_prevents_false_self_correction(self):
        intended = {
            "speech_plan": {
                "act": "social_contact",
                "semantic_focus": [],
                "conversation_moves": {"may_ask_question": False},
            },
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
            "questions": [],
            "topics": [],
            "decoder_confidence": 0.98,
        }
        alignment = analyze_expression(intended, self_decoded)
        self.assertEqual(alignment["components"]["act_mismatch"], 0.0)
        self.assertLess(alignment["mismatch_score"], 0.10)


if __name__ == "__main__":
    unittest.main()