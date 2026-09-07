from __future__ import annotations

import unittest

from causal_motor.intent_hyperspace import initiative_intent_axes, stimulus_intent_axes
from causal_motor.models import CandidateAction
from codec_protocol.compact import compact_intent
from codec_protocol.output_intent import build_output_intent_vector, intent_similarity, output_axis
from codec_protocol.semantic_frame import validate_decode_frame
from tests.codec_protocol.test_parametric import frame_for


def projection(*, warm: bool = True, playful: bool = False) -> dict:
    return {
        "relationship": {"stage": "established" if warm else "initial"},
        "actual_affect": {
            "mood": "positive" if warm else "neutral",
            "activation": "active" if playful else "calm",
            "tension": "low",
            "amusement": "high" if playful else "low",
            "irritation": "low",
            "confusion": "low",
            "interest": "high",
            "engagement": "high",
        },
        "expression_style": {
            "warmth": "warm" if warm else "reserved",
            "directness": "direct",
            "playfulness": "playful" if playful else "serious",
            "assertiveness": "assertive",
            "verbosity": "concise",
            "formality": "casual" if warm else "polite",
        },
        "behavioral_tendencies": {
            "curiosity": "high",
            "openness_to_contact": "high" if warm else "moderate",
        },
    }


def positive_statement_frame() -> dict:
    frame = frame_for()
    frame["primary_act"] = 0
    frame["speech_acts"] = [
        {"type": "statement", "subtype": "personal_update", "target": "nora", "strength": 0.94, "confidence": 0.98},
        {"type": "social_reaction", "subtype": "positive_sharing", "target": "nora", "strength": 0.72, "confidence": 0.94},
    ]
    frame["questions"] = []
    frame["topics"] = ["project_progress"]
    frame["literal_summary"] = "L'interlocuteur partage une avancée positive de son projet."
    frame["dialogue_relation"] = {"type": "reaction", "target_turn": "previous_assistant", "confidence": 0.76}
    frame["pragmatics"].update({
        "expressed_valence": 0.82,
        "intensity": 0.72,
        "warmth": 0.78,
        "humor": 0.15,
        "teasing": 0.0,
        "hostility": 0.0,
        "uncertainty": 0.0,
    })
    for name in frame["intent_axes"]:
        frame["intent_axes"][name] = 0.0
    frame["intent_axes"].update({"response_expected": 0.35, "social_contact": 0.72, "other_reference": 0.88})
    return validate_decode_frame(frame)


class IntentHyperspaceDynamicsTests(unittest.TestCase):
    def test_positive_social_statement_activates_reaction_support_and_enthusiasm(self):
        decoded = positive_statement_frame()
        candidate = CandidateAction(
            "acknowledge", 0.73, "social reaction",
            {"origin": "external_stimulus", "repetition_saturation": 0.08, "reaffirmation_drive": 0.0},
        )
        relation = {"values": {"warmth": 0.76, "trust": 0.68, "attachment": 0.42,
                               "reciprocity": 0.61, "safety": 0.82, "conflict": 0.02}}
        axes = stimulus_intent_axes(
            candidate=candidate,
            decoded=decoded,
            projection=projection(warm=True, playful=False),
            relationship_record=relation,
            source_scores={},
            actor_id="horizon",
            subject_id="nora",
            display_name="Nora",
        )
        vector = build_output_intent_vector(axes)
        intent = {"parametric_intent": vector}
        self.assertGreater(output_axis(intent, "act.react"), 0.45)
        self.assertGreater(output_axis(intent, "act.congratulate"), 0.20)
        self.assertGreater(output_axis(intent, "relation.support"), 0.25)
        self.assertGreater(output_axis(intent, "affect.enthusiasm"), 0.20)
        self.assertGreater(output_axis(intent, "target.interlocutor"), 0.60)

    def test_same_coarse_decision_changes_direction_with_causal_projection(self):
        decoded = positive_statement_frame()
        candidate = CandidateAction("acknowledge", 0.70, "same coarse action", {"origin": "external_stimulus"})
        relation = {"values": {"warmth": 0.60, "trust": 0.55, "attachment": 0.25,
                               "reciprocity": 0.50, "safety": 0.72, "conflict": 0.02}}
        warm_axes = stimulus_intent_axes(
            candidate=candidate, decoded=decoded, projection=projection(warm=True, playful=True),
            relationship_record=relation, source_scores={}, actor_id="horizon",
            subject_id="nora", display_name="Nora",
        )
        reserved_axes = stimulus_intent_axes(
            candidate=candidate, decoded=decoded, projection=projection(warm=False, playful=False),
            relationship_record=relation, source_scores={}, actor_id="horizon",
            subject_id="nora", display_name="Nora",
        )
        warm_vector = build_output_intent_vector(warm_axes)
        reserved_vector = build_output_intent_vector(reserved_axes)
        self.assertGreater(warm_axes.get("affect.warmth", 0.0), reserved_axes.get("affect.warmth", 0.0))
        self.assertGreater(warm_axes.get("control.playful", 0.0), reserved_axes.get("control.playful", 0.0))
        self.assertLess(intent_similarity(warm_vector, reserved_vector), 0.995)

    def test_autonomous_curiosity_uses_different_region_than_social_need(self):
        curious = CandidateAction(
            "initiate_contact", 0.68, "curiosity",
            {"dominant_motive": "curiosity", "drives": {"curiosity": 0.88, "social": 0.28,
             "loneliness": 0.10, "attachment": 0.22, "interest": 0.72, "engagement": 0.66}},
        )
        social = CandidateAction(
            "initiate_contact", 0.68, "social",
            {"dominant_motive": "social", "drives": {"curiosity": 0.30, "social": 0.86,
             "loneliness": 0.18, "attachment": 0.25, "interest": 0.40, "engagement": 0.52}},
        )
        curious_axes = initiative_intent_axes(candidate=curious, projection=projection(), relationship_record=None)
        social_axes = initiative_intent_axes(candidate=social, projection=projection(), relationship_record=None)
        self.assertGreater(curious_axes.get("epistemic.seek_information", 0.0), 0.75)
        self.assertGreater(curious_axes.get("act.ask", 0.0), social_axes.get("act.ask", 0.0))
        self.assertGreater(social_axes.get("relation.contact_maintenance", 0.0), 0.70)
        self.assertLess(
            intent_similarity(build_output_intent_vector(curious_axes), build_output_intent_vector(social_axes)),
            0.98,
        )

    def test_codec_compaction_exposes_sparse_axes_not_dense_174_arrays(self):
        vector = build_output_intent_vector({
            "act.react": 0.82,
            "relation.support": 0.71,
            "affect.enthusiasm": 0.66,
            "control.concise": 0.75,
            "target.interlocutor": 1.0,
        })
        compact = compact_intent({"parametric_intent": vector}, include_basis=False)["parametric_intent"]
        self.assertEqual(compact["dimension"], 174)
        self.assertIn("active_axes", compact)
        self.assertNotIn("raw_values", compact)
        self.assertNotIn("direction", compact)
        active_names = {item["axis"] for item in compact["active_axes"]}
        self.assertIn("act.react", active_names)
        self.assertIn("relation.support", active_names)


if __name__ == "__main__":
    unittest.main()
