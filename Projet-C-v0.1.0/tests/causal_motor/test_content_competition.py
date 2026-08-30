from __future__ import annotations

import unittest

from codec_protocol.parametric import INTENT_AXES
from codec_protocol.semantic_frame import validate_decode_frame
from causal_motor.content_competition import compete_content, raw_content_scores
from causal_motor.decision import DecisionEngine


def frame(*, domain: str = "other", qtype: str = "other", relation: str = "new_topic", act: str = "question",
          intent_updates: dict[str, float] | None = None, self_ref: float = 0.9, confidence: float = 0.96) -> dict:
    intent = {name: 0.0 for name in INTENT_AXES}
    intent.update({"response_expected": 0.85 if act == "question" else 0.15, "self_reference": self_ref})
    intent.update(intent_updates or {})
    questions = []
    if domain != "other" or qtype != "other":
        questions = [{"type": qtype, "target": "assistant", "domain": domain, "aspect": "general",
                      "temporal_scope": "current", "answer_form": "open", "filters": [], "confidence": confidence}]
    return validate_decode_frame({
        "primary_act": 0,
        "speech_acts": [{"type": act, "subtype": "", "target": "assistant", "strength": 1.0, "confidence": 0.98}],
        "topics": [], "literal_summary": "Stimulus de test.", "questions": questions,
        "requests": [], "propositions": [], "entities": [], "references": [],
        "dialogue_relation": {"type": relation, "target_turn": "previous_assistant", "confidence": 0.95},
        "temporal_references": [],
        "pragmatics": {"expressed_valence": 0.0, "intensity": 0.3, "warmth": 0.5, "hostility": 0.0,
                       "uncertainty": 0.1, "humor": 0.0, "sarcasm": 0.0, "teasing": 0.0,
                       "provocation": 0.0, "politeness": 0.5, "urgency": 0.0, "absurdity": 0.0},
        "intent_axes": intent, "expressed_states": [], "ambiguities": [], "decoder_confidence": 0.95,
    })


class V083ContentCompetitionTests(unittest.TestCase):
    def test_internal_state_wins_over_noisy_secondary_relevances(self):
        decoded = frame(
            domain="internal_state", qtype="state_query",
            intent_updates={"self_state_relevance": 0.98, "evaluation_relevance": 0.55, "behavior_relevance": 0.50,
                            "information_seeking": 0.9},
        )
        raw = raw_content_scores(decoded, [])
        result = compete_content(raw, action_kind="communicate")
        self.assertIn("current_state", result["selected"])
        self.assertNotIn("recent_behavior", result["selected"])
        self.assertNotIn("evaluation", result["selected"])

    def test_social_reaction_does_not_reopen_previous_state_report(self):
        decoded = frame(
            relation="reaction", act="social_reaction",
            intent_updates={"social_contact": 0.85, "self_state_relevance": 0.65}, self_ref=0.2,
        )
        raw = raw_content_scores(decoded, [])
        result = compete_content(raw, action_kind="acknowledge")
        self.assertNotIn("current_state", result["selected"])
        decision = DecisionEngine("horizon").stimulus_candidates(
            decoded, {"initiative": 0.5, "directness": 0.5, "need_for_coherence": 0.5},
            {"fatigue": 0.2, "inhibition": 0.15, "avoidance_drive": 0.14, "engagement": 0.4,
             "interest": 0.4, "irritation": 0.05, "motivation": 0.45, "uncertainty": 0.2,
             "approach_drive": 0.46},
            {"values": {"reciprocity": 0.5, "safety": 0.5}},
        )[0]
        self.assertEqual(decision.kind, "acknowledge")

    def test_self_evaluation_can_combine_evaluation_and_self_model(self):
        decoded = frame(
            domain="evaluation", qtype="evaluation_query",
            intent_updates={"evaluation_relevance": 0.98, "self_state_relevance": 0.55,
                            "behavior_relevance": 0.40, "information_seeking": 0.9}, self_ref=0.98,
        )
        result = compete_content(raw_content_scores(decoded, []), action_kind="communicate")
        self.assertIn("evaluation", result["selected"])
        self.assertIn("self_model", result["selected"])
        self.assertNotIn("current_state", result["selected"])

    def test_underspecified_followup_can_inherit_previous_content_focus(self):
        decoded = frame(
            relation="follow_up", act="question",
            intent_updates={"response_expected": 0.8, "information_seeking": 0.25}, self_ref=0.6,
        )
        previous = [{"communicative_intent": {"intent_vector": {"content_evaluation": 0.92}}}]
        raw = raw_content_scores(decoded, previous)
        result = compete_content(raw, action_kind="communicate")
        self.assertIn("evaluation", result["selected"])
        self.assertGreater(result["selected"]["evaluation"], 0.5)


if __name__ == "__main__":
    unittest.main()
