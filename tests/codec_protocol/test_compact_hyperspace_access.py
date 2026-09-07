from __future__ import annotations

import unittest

from codec_protocol.compact import compact_intent
from codec_protocol.output_intent import build_output_intent_vector


class CompactHyperspaceAccessTests(unittest.TestCase):
    def test_sparse_geometry_keeps_magnitude_and_group_information(self):
        vector = build_output_intent_vector({
            "act.confirm": 0.84,
            "discourse.reaffirm": 0.72,
            "volition.persistence": 0.64,
            "target.interlocutor": 0.95,
        })
        compact = compact_intent({"parametric_intent": vector}, include_basis=False)["parametric_intent"]
        self.assertEqual(compact["geometry"], "unit_ball_l2")
        self.assertEqual(compact["dimension"], 174)
        self.assertGreater(compact["magnitude"], 0.8)
        self.assertGreater(compact["group_norms"].get("act", 0.0), 0.0)
        self.assertLessEqual(len(compact["active_axes"]), 20)


if __name__ == "__main__":
    unittest.main()
