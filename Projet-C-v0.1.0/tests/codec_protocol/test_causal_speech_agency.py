from __future__ import annotations

import unittest

from codec_protocol import blocking_expression_violations, expression_violations


class CausalSpeechAgencyTests(unittest.TestCase):
    def _request(self, *, previous: str, relation: str = "expand_previous_answer") -> dict:
        return {
            "decision": {
                "communicative_intent": {
                    "communicative_payload": {
                        "speech_act": "answer",
                        "propositions": [],
                        "relation_to_previous_turn": relation,
                        "required_novelty": 0.9,
                        "previous_output_text": previous,
                        "forbidden_proposition_ids": [],
                    },
                    "validation": {
                        "require_payload_coverage": False,
                        "require_followup_progression": True,
                        "forbid_consciousness_certainty": True,
                        "forbid_real_emotion_certainty": True,
                    },
                }
            }
        }

    def test_exact_repetition_is_observable_but_not_blocking(self):
        request = self._request(previous="Non.")
        diagnostics = expression_violations(request, {"text": "Non."})

        self.assertTrue(any(item.startswith("semantic_repetition:") for item in diagnostics))
        self.assertTrue(any(item.startswith("failed_followup_progression:") for item in diagnostics))
        self.assertEqual(blocking_expression_violations(diagnostics), [])

    def test_missing_required_content_remains_blocking(self):
        request = self._request(previous="D'accord.", relation="new_turn")
        intent = request["decision"]["communicative_intent"]
        intent["communicative_payload"]["propositions"] = [{
            "id": "prop_required",
            "source": "test",
            "content": "Je refuse cette proposition.",
            "anchors": ["refuse", "proposition"],
            "required": True,
        }]
        intent["validation"]["require_payload_coverage"] = True
        intent["validation"]["require_followup_progression"] = False

        diagnostics = expression_violations(request, {"text": "D'accord."})
        blocking = blocking_expression_violations(diagnostics)

        self.assertTrue(any(item.startswith("missing_selected_content:") for item in blocking))

    def test_unsupported_claim_remains_blocking(self):
        request = self._request(previous="", relation="new_turn")
        request["decision"]["communicative_intent"]["validation"]["require_followup_progression"] = False

        diagnostics = expression_violations(
            request,
            {"text": "Je suis une entité consciente."},
        )
        blocking = blocking_expression_violations(diagnostics)

        self.assertTrue(any(item.startswith("unsupported_claim:") for item in blocking))


if __name__ == "__main__":
    unittest.main()
