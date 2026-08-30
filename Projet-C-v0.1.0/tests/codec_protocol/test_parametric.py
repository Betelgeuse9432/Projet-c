from __future__ import annotations

import copy
import unittest
from pathlib import Path

import llm_work as n_llm_engine
import causal_motor as projet_n
from codec_protocol.parametric import INTENT_AXES, axis
from codec_protocol.semantic_frame import validate_decode_frame


ROOT = Path(__file__).resolve().parents[2]


def frame_for(*, domain: str = "language_understanding", qtype: str = "understanding_query") -> dict:
    intent = {name: 0.0 for name in INTENT_AXES}
    intent.update({
        "response_expected": 0.95,
        "information_seeking": 0.85,
        "self_reference": 0.90,
        "meta_conversation": 0.80,
    })
    if domain == "language_understanding":
        intent["understanding_relevance"] = 0.92
    elif domain == "recent_activity":
        intent["activity_relevance"] = 0.91
    elif domain == "internal_state":
        intent["self_state_relevance"] = 0.93
    return {
        "primary_act": 1,
        "speech_acts": [
            {"type": "greeting", "subtype": "", "target": "nora", "strength": 0.35, "confidence": 0.99},
            {"type": "question", "subtype": "", "target": "nora", "strength": 0.95, "confidence": 0.96},
        ],
        "topics": [domain],
        "literal_summary": "Horizon salue Nora puis lui pose une question.",
        "questions": [{
            "type": qtype,
            "target": "nora",
            "domain": domain,
            "aspect": "general",
            "temporal_scope": "current" if domain != "recent_activity" else "recent",
            "answer_form": "open",
            "filters": [],
            "confidence": 0.94,
        }],
        "requests": [],
        "propositions": [],
        "entities": [{"surface": "Nora", "canonical": "nora", "type": "agent", "confidence": 1.0}],
        "references": [],
        "dialogue_relation": {"type": "follow_up", "target_turn": "previous_assistant", "confidence": 0.82},
        "temporal_references": [],
        "pragmatics": {
            "expressed_valence": 0.0,
            "intensity": 0.30,
            "warmth": 0.55,
            "hostility": 0.0,
            "uncertainty": 0.30,
            "humor": 0.0,
            "sarcasm": 0.0,
            "teasing": 0.0,
            "provocation": 0.0,
            "politeness": 0.55,
            "urgency": 0.0,
            "absurdity": 0.0,
        },
        "intent_axes": intent,
        "expressed_states": [],
        "ambiguities": [],
        "decoder_confidence": 0.93,
    }


class V050ParametricDecoderTests(unittest.TestCase):
    def test_components_start_project_c_lineage_at_v010(self):
        self.assertEqual(projet_n.__version__, "0.1.0")
        self.assertEqual(n_llm_engine.__version__, "0.1.0")
        # Les composants sont désormais versionnés indépendamment ; une égalité actuelle
        # n'est plus une contrainte architecturale.

    def test_parametric_projection_has_fixed_101_axes(self):
        decoded = validate_decode_frame(frame_for())
        vector = decoded["parametric"]
        self.assertEqual(vector["version"], "1.0")
        self.assertEqual(len(vector["axes"]), 101)
        self.assertEqual(len(vector["values"]), 101)
        self.assertEqual(len(set(vector["axes"])), 101)
        self.assertAlmostEqual(axis(decoded, "act.greeting"), 0.35 * 0.99, places=6)
        self.assertAlmostEqual(axis(decoded, "act.question"), 0.95 * 0.96, places=6)
        self.assertAlmostEqual(axis(decoded, "question_domain.language_understanding"), 0.94, places=6)
        self.assertAlmostEqual(axis(decoded, "intent.meta_conversation"), 0.80, places=6)

    def test_categories_are_not_forced_to_be_exclusive(self):
        decoded = validate_decode_frame(frame_for())
        self.assertGreater(axis(decoded, "act.greeting"), 0.3)
        self.assertGreater(axis(decoded, "act.question"), 0.9)
        self.assertGreater(axis(decoded, "intent.meta_conversation"), 0.7)
        self.assertGreater(axis(decoded, "intent.understanding_relevance"), 0.9)

    def test_parametric_payload_is_deterministic_not_llm_authoritative(self):
        decoded = validate_decode_frame(frame_for())
        tampered = copy.deepcopy(decoded)
        tampered["parametric"]["values"][0] = 1.0 - tampered["parametric"]["values"][0]
        with self.assertRaisesRegex(ValueError, "projection déterministe"):
            validate_decode_frame(tampered)

    def test_semantic_relevance_survives_without_discrete_cognitive_router(self):
        understanding = validate_decode_frame(frame_for())
        self.assertGreater(axis(understanding, "intent.understanding_relevance"), 0.9)

        activity = validate_decode_frame(frame_for(domain="recent_activity", qtype="activity_query"))
        self.assertGreater(axis(activity, "intent.activity_relevance"), 0.9)

    def test_old_migration_launcher_is_removed(self):
        self.assertFalse((ROOT / "00_MIGRER_DEPUIS_V01.bat").exists())


if __name__ == "__main__":
    unittest.main()
