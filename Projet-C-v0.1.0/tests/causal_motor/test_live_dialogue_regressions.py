from __future__ import annotations

import unittest

from causal_motor.appraisal import DecoderPolicy
from causal_motor.communicative_payload import build_communicative_payload, choose_speech_act
from causal_motor.content_competition import raw_content_scores
from codec_protocol.parametric import INTENT_AXES
from codec_protocol.semantic_frame import validate_decode_frame


def frame(
    *,
    act: str,
    relation: str = "new_topic",
    target_turn: str = "none",
    questions: list[dict] | None = None,
    requests: list[dict] | None = None,
    propositions: list[dict] | None = None,
    expressed_states: list[dict] | None = None,
    intent_updates: dict[str, float] | None = None,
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
        "literal_summary": "Stimulus conversationnel de régression.",
        "questions": questions or [],
        "requests": requests or [],
        "propositions": propositions or [],
        "entities": [],
        "references": [],
        "dialogue_relation": {
            "type": relation,
            "target_turn": target_turn,
            "confidence": 0.95,
        },
        "temporal_references": [],
        "pragmatics": {
            "expressed_valence": 0.2,
            "intensity": 0.3,
            "warmth": 0.6,
            "hostility": 0.0,
            "uncertainty": 0.1,
            "humor": 0.1,
            "sarcasm": 0.0,
            "teasing": 0.0,
            "provocation": 0.0,
            "politeness": 0.5,
            "urgency": 0.0,
            "absurdity": 0.0,
        },
        "intent_axes": intent,
        "expressed_states": expressed_states or [],
        "ambiguities": [],
        "decoder_confidence": 0.96,
    })


class LiveDialogueRegressionTests(unittest.TestCase):
    def test_acknowledged_greeting_stays_social_contact(self):
        decoded = frame(
            act="greeting",
            intent_updates={"response_expected": 0.55, "social_contact": 1.0, "self_reference": 0.35},
        )
        speech_act = choose_speech_act(
            decoded,
            {"acknowledge": 0.62, "answer": 0.30, "social_contact": 1.0, "clarify": 0.0, "correct": 0.0, "creative": 0.0},
            "acknowledge",
            {},
            False,
        )
        self.assertEqual(speech_act, "social_contact")

    def test_other_target_self_model_domain_cannot_open_nora_self_model(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "evaluation_query",
                "target": "sender",
                "domain": "self_model",
                "aspect": "general",
                "temporal_scope": "current",
                "answer_form": "open",
                "filters": [],
                "confidence": 0.95,
            }],
            intent_updates={
                "response_expected": 0.95,
                "information_seeking": 0.9,
                "self_reference": 0.05,
                "other_reference": 0.95,
                "evaluation_relevance": 0.9,
            },
        )
        scores = raw_content_scores(decoded, [])
        self.assertLess(scores["self_model"], 0.05)

    def test_new_sender_statement_does_not_inherit_previous_self_model(self):
        decoded = frame(
            act="statement",
            relation="continuation",
            target_turn="previous_assistant",
            propositions=[{
                "subject": "sender_project",
                "predicate": "progresses",
                "object": "well",
                "polarity": True,
                "certainty": 0.95,
            }],
            expressed_states=[{
                "entity": "sender",
                "state": "happy",
                "polarity": True,
                "source": "explicit_statement",
                "confidence": 0.98,
            }],
            intent_updates={"social_contact": 0.65, "self_reference": 0.0, "other_reference": 1.0},
        )
        previous = [{"communicative_intent": {"intent_vector": {"content_self_model": 0.92}}}]
        scores = raw_content_scores(decoded, previous)
        self.assertEqual(scores["self_model"], 0.0)

    def test_social_reaction_does_not_create_fake_continuity_content(self):
        decoded = frame(
            act="social_reaction",
            relation="follow_up",
            target_turn="previous_assistant",
            intent_updates={"response_expected": 0.75, "social_contact": 0.8},
        )
        previous = [{
            "spoken_text": "Une réponse précédente.",
            "communicative_intent": {
                "communicative_payload": {
                    "selected_sources": ["self_model"],
                    "propositions": [{"id": "prop_old"}],
                }
            },
        }]
        payload = build_communicative_payload(
            actor_id="horizon",
            decoded=decoded,
            action_kind="acknowledge",
            intent_vector={"acknowledge": 0.7, "answer": 0.48, "social_contact": 0.8, "correct": 0.0},
            basis={},
            selected_sources=[],
            recent_decisions=previous,
            performance=False,
        )
        self.assertEqual(payload["speech_act"], "acknowledge")
        self.assertEqual(payload["relation_to_previous_turn"], "new_turn")
        self.assertEqual(payload["propositions"], [])
        self.assertEqual(payload["required_novelty"], 0.0)
        self.assertNotIn("fallback_text", payload)
        self.assertFalse(payload["response_targets"]["context_resolution"]["required"])

    def test_desire_question_cannot_be_style_performance(self):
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
                "confidence": 0.95,
            }],
            requests=[{
                "action": "simulate_style",
                "target": "do something together",
                "style": "other",
                "explicit": True,
                "confidence": 0.55,
            }],
            intent_updates={
                "response_expected": 0.95,
                "information_seeking": 0.75,
                "desire_relevance": 0.95,
                "self_reference": 0.9,
            },
        )
        normalized = DecoderPolicy.normalize(
            "tu veux faire une bêtise avec moi ?",
            decoded,
            subject_id="nora",
            display_name="Nora",
        )
        self.assertFalse(any(item.get("action") == "simulate_style" for item in normalized["requests"]))
        self.assertEqual(normalized["speech_acts"][normalized["primary_act"]]["type"], "question")


if __name__ == "__main__":
    unittest.main()
