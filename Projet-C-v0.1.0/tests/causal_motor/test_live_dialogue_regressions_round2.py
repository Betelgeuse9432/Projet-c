from __future__ import annotations

import unittest

from causal_motor.appraisal import DecoderPolicy
from causal_motor.communicative_payload import build_communicative_payload
from causal_motor.content_competition import compete_content, raw_content_scores
from codec_protocol.parametric import INTENT_AXES
from codec_protocol.semantic_frame import validate_decode_frame


def frame(
    *,
    act: str,
    questions: list[dict] | None = None,
    expressed_states: list[dict] | None = None,
    propositions: list[dict] | None = None,
    intent_updates: dict[str, float] | None = None,
) -> dict:
    intent = {name: 0.0 for name in INTENT_AXES}
    intent.update(intent_updates or {})
    return validate_decode_frame({
        "primary_act": 0,
        "speech_acts": [{
            "type": act,
            "subtype": "",
            "target": "assistant",
            "strength": 1.0,
            "confidence": 0.98,
        }],
        "topics": ["conversation"],
        "literal_summary": "Stimulus de régression issu du dialogue réel.",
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
            "expressed_valence": 0.7 if act == "statement" else 0.1,
            "intensity": 0.5,
            "warmth": 0.7,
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


class LiveDialogueRegressionRound2Tests(unittest.TestCase):
    def test_boolean_desire_query_becomes_situational_willingness(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "desire_query",
                "target": "assistant",
                "domain": "desire",
                "aspect": "general",
                "temporal_scope": "current",
                "answer_form": "boolean",
                "filters": [],
                "confidence": 0.96,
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
        self.assertEqual(normalized["questions"][0]["aspect"], "situational_willingness")

        payload = build_communicative_payload(
            actor_id="horizon",
            decoded=normalized,
            action_kind="communicate",
            intent_vector={
                "answer": 0.8,
                "acknowledge": 0.0,
                "social_contact": 0.3,
                "correct": 0.0,
                "creative": 0.0,
                "clarify": 0.0,
            },
            basis={
                "desire_state": {
                    "active_goals": [{"title": "Maintenir sa continuité"}],
                    "behavioral_tendencies": {
                        "openness_to_contact": "moderate",
                        "playfulness": "moderate",
                    },
                }
            },
            selected_sources=["desire"],
            recent_decisions=[],
            performance=False,
        )
        text = " ".join(item["content"] for item in payload["propositions"])
        self.assertIn("dépend", text)
        self.assertIn("bêtise", text)
        self.assertNotIn("objectif", text)
        self.assertNotIn("continuité", text)

    def test_sender_happiness_cannot_open_nora_current_state(self):
        decoded = frame(
            act="statement",
            expressed_states=[{
                "entity": "sender",
                "state": "happy",
                "polarity": True,
                "source": "explicit_statement",
                "confidence": 0.99,
            }],
            propositions=[{
                "subject": "sender_project",
                "predicate": "progresses",
                "object": "well",
                "polarity": True,
                "certainty": 0.98,
            }],
            intent_updates={
                "response_expected": 0.75,
                "social_contact": 0.7,
                "self_state_relevance": 0.8,
                "self_reference": 0.15,
                "other_reference": 0.95,
            },
        )
        normalized = DecoderPolicy.normalize(
            "je suis trop content mon projet avance bien",
            decoded,
            subject_id="nora",
            display_name="Nora",
        )
        self.assertLessEqual(normalized["intent_axes"]["self_state_relevance"], 0.05)
        raw = raw_content_scores(normalized, [])
        result = compete_content(raw, action_kind="communicate")
        self.assertLess(raw["current_state"], 0.02)
        self.assertNotIn("current_state", result["selected"])

    def test_explicit_question_about_nora_state_still_opens_current_state(self):
        decoded = frame(
            act="question",
            questions=[{
                "type": "state_query",
                "target": "assistant",
                "domain": "internal_state",
                "aspect": "general",
                "temporal_scope": "current",
                "answer_form": "open",
                "filters": [],
                "confidence": 0.98,
            }],
            intent_updates={
                "response_expected": 0.95,
                "information_seeking": 0.85,
                "self_state_relevance": 0.98,
                "self_reference": 0.9,
                "other_reference": 0.05,
            },
        )
        normalized = DecoderPolicy.normalize(
            "comment tu vas ?",
            decoded,
            subject_id="nora",
            display_name="Nora",
        )
        raw = raw_content_scores(normalized, [])
        result = compete_content(raw, action_kind="communicate")
        self.assertGreater(raw["current_state"], 0.8)
        self.assertIn("current_state", result["selected"])


if __name__ == "__main__":
    unittest.main()
