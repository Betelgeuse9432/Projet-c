from __future__ import annotations

import math
import unittest

from codec_protocol.output_intent import (
    HYPER_INTENT_AXES,
    INTENT_AXIS_GROUPS,
    OUTPUT_CONTENT_AXES,
    OUTPUT_INTENT_AXES,
    build_output_intent_vector,
    compact_output_intent_vector,
    intent_similarity,
    output_axis,
)


class OutputIntentHypersphereV3Tests(unittest.TestCase):
    def test_space_is_high_dimensional_grouped_and_content_is_separate(self):
        # La vue racine 34D reste uniquement pour la migration des consommateurs v2.
        self.assertEqual(len(OUTPUT_INTENT_AXES), 34)
        self.assertEqual(len(HYPER_INTENT_AXES), 174)
        self.assertEqual(len(set(HYPER_INTENT_AXES)), 174)
        self.assertEqual(set(INTENT_AXIS_GROUPS), {
            "act", "discourse", "epistemic", "evaluative", "relation",
            "affect", "volition", "control", "target",
        })
        self.assertTrue(OUTPUT_CONTENT_AXES)
        self.assertTrue(all(axis_name.startswith("content_") for axis_name in OUTPUT_CONTENT_AXES))
        self.assertTrue(all(axis_name not in HYPER_INTENT_AXES for axis_name in OUTPUT_CONTENT_AXES))

    def test_nonzero_intent_is_a_point_in_unit_ball(self):
        vector = build_output_intent_vector({
            "communicate": 0.8,
            "answer": 0.7,
            "social_contact": 0.45,
            "confirm": 0.3,
        })
        self.assertEqual(vector["version"], "3.0")
        hyper = vector["hyperspace"]
        self.assertEqual(hyper["geometry"], "unit_ball_l2")
        self.assertEqual(hyper["dimension"], 174)

        direction_norm = math.sqrt(sum(float(value) ** 2 for value in hyper["direction"]))
        point_norm = math.sqrt(sum(float(value) ** 2 for value in hyper["values"]))
        self.assertAlmostEqual(direction_norm, 1.0, places=5)
        self.assertAlmostEqual(point_norm, hyper["magnitude"], places=5)
        self.assertLessEqual(point_norm, 1.0 + 1e-6)

    def test_radius_carries_strength_while_direction_carries_kind(self):
        weak = build_output_intent_vector({"answer": 0.2, "confirm": 0.1})
        strong = build_output_intent_vector({"answer": 0.8, "confirm": 0.4})
        self.assertAlmostEqual(intent_similarity(weak, strong), 1.0, places=5)
        self.assertLess(weak["hyperspace"]["magnitude"], strong["hyperspace"]["magnitude"])

    def test_legacy_axes_project_to_finer_interpretable_axes(self):
        intent = {"parametric_intent": build_output_intent_vector({
            "communicate": 0.9,
            "social_contact": 0.8,
            "initiative": 0.7,
            "explain": 0.6,
        })}
        self.assertAlmostEqual(output_axis(intent, "control.communicate"), 0.9, places=6)
        self.assertAlmostEqual(output_axis(intent, "relation.affiliation"), 0.8, places=6)
        self.assertAlmostEqual(output_axis(intent, "volition.initiative"), 0.7, places=6)
        self.assertAlmostEqual(output_axis(intent, "act.explain"), 0.6, places=6)
        self.assertGreater(output_axis(intent, "discourse.elaborate"), 0.0)
        self.assertAlmostEqual(output_axis(intent, "communicate"), 0.9, places=6)
        self.assertAlmostEqual(output_axis(intent, "social_contact"), 0.8, places=6)

    def test_fine_axes_can_be_driven_directly_by_causal_motor(self):
        intent = {"parametric_intent": build_output_intent_vector({
            "act.congratulate": 0.92,
            "relation.support": 0.75,
            "affect.enthusiasm": 0.68,
            "evaluative.positive_evaluation": 0.80,
            "target.interlocutor": 1.0,
        })}
        self.assertAlmostEqual(output_axis(intent, "act.congratulate"), 0.92, places=6)
        self.assertAlmostEqual(output_axis(intent, "relation.support"), 0.75, places=6)
        self.assertAlmostEqual(output_axis(intent, "target.interlocutor"), 1.0, places=6)

    def test_sparse_codec_view_does_not_ship_174_dense_axes(self):
        vector = build_output_intent_vector({
            "act.congratulate": 0.92,
            "relation.support": 0.75,
            "affect.enthusiasm": 0.68,
            "target.interlocutor": 1.0,
        })
        compact = compact_output_intent_vector(vector)
        self.assertEqual(compact["dimension"], 174)
        self.assertNotIn("axes", compact)
        self.assertNotIn("values", compact)
        self.assertNotIn("direction", compact)
        self.assertLessEqual(len(compact["active_axes"]), 20)
        names = {item["axis"] for item in compact["active_axes"]}
        self.assertIn("act.congratulate", names)
        self.assertIn("target.interlocutor", names)


if __name__ == "__main__":
    unittest.main()
