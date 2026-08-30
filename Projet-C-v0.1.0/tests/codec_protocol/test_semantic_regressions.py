from __future__ import annotations

import unittest

from codec_protocol.parametric import INTENT_AXES, axis
from codec_protocol.semantic_frame import validate_decode_frame


def frame_for(domain: str, qtype: str, *, relation: str = "follow_up") -> dict:
    intent = {name: 0.0 for name in INTENT_AXES}
    intent.update({"response_expected": 0.95, "information_seeking": 0.88, "self_reference": 0.86})
    if domain == "relationship":
        intent["relationship_relevance"] = 0.95
    if domain == "goals":
        intent["goal_relevance"] = 0.96
    return {
        "primary_act": 0,
        "speech_acts": [{"type": "question", "subtype": "", "target": "assistant", "strength": 1.0, "confidence": 0.99}],
        "topics": [domain], "literal_summary": "Le sender pose une question à l'agent.",
        "questions": [{"type": qtype, "target": "assistant", "domain": domain, "aspect": "general",
                       "temporal_scope": "current", "answer_form": "open", "filters": [], "confidence": 0.96}],
        "requests": [], "propositions": [], "entities": [], "references": [],
        "dialogue_relation": {"type": relation, "target_turn": "previous_assistant", "confidence": 0.8},
        "temporal_references": [],
        "pragmatics": {"expressed_valence": 0.0, "intensity": 0.25, "warmth": 0.4, "hostility": 0.0,
                       "uncertainty": 0.1, "humor": 0.0, "sarcasm": 0.0, "teasing": 0.0,
                       "provocation": 0.0, "politeness": 0.5, "urgency": 0.0, "absurdity": 0.0},
        "intent_axes": intent, "expressed_states": [], "ambiguities": [], "decoder_confidence": 0.96,
    }


class V071SemanticRegressionTests(unittest.TestCase):
    def test_relationship_query_is_native_semantic_dimension(self):
        decoded = validate_decode_frame(frame_for("relationship", "relationship_query"))
        self.assertGreater(axis(decoded, "question_domain.relationship"), 0.9)
        self.assertGreater(axis(decoded, "intent.relationship_relevance"), 0.9)

    def test_goal_query_is_native_semantic_dimension(self):
        decoded = validate_decode_frame(frame_for("goals", "goal_query"))
        self.assertGreater(axis(decoded, "question_domain.goals"), 0.9)
        self.assertGreater(axis(decoded, "intent.goal_relevance"), 0.9)
        self.assertEqual(len(decoded["parametric"]["axes"]), 101)

    def test_semantic_frame_does_not_choose_an_answer_handler(self):
        relationship = validate_decode_frame(frame_for("relationship", "relationship_query"))
        goals = validate_decode_frame(frame_for("goals", "goal_query"))
        self.assertNotIn("mode", relationship)
        self.assertNotIn("mode", goals)
        self.assertNotEqual(relationship["parametric"]["values"], goals["parametric"]["values"])


if __name__ == "__main__":
    unittest.main()
