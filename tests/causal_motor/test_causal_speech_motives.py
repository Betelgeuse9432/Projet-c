from __future__ import annotations

import unittest

from causal_motor.decision import DecisionEngine
from codec_protocol.parametric import INTENT_AXES
from codec_protocol.semantic_frame import validate_decode_frame


def decoded_frame(*, response: float = 0.0, confirmation: float = 0.0) -> dict:
    intent = {name: 0.0 for name in INTENT_AXES}
    intent.update({
        "response_expected": response,
        "confirmation_seeking": confirmation,
    })
    return validate_decode_frame({
        "primary_act": 0,
        "speech_acts": [{
            "type": "question" if response > 0.4 else "statement",
            "subtype": "",
            "target": "nora",
            "strength": 1.0,
            "confidence": 0.99,
        }],
        "topics": ["conversation"],
        "literal_summary": "Le sender poursuit l'échange.",
        "questions": ([{
            "type": "confirmation_query",
            "target": "nora",
            "domain": "other",
            "aspect": "general",
            "temporal_scope": "current",
            "answer_form": "boolean",
            "filters": [],
            "confidence": 0.96,
        }] if response > 0.4 else []),
        "requests": [],
        "propositions": [],
        "entities": [],
        "references": [],
        "dialogue_relation": {
            "type": "follow_up",
            "target_turn": "previous_assistant",
            "confidence": 0.95,
        },
        "temporal_references": [],
        "pragmatics": {
            "expressed_valence": 0.0,
            "intensity": 0.25,
            "warmth": 0.45,
            "hostility": 0.0,
            "uncertainty": 0.1,
            "humor": 0.0,
            "sarcasm": 0.0,
            "teasing": 0.0,
            "provocation": 0.0,
            "politeness": 0.5,
            "urgency": 0.0,
            "absurdity": 0.0,
        },
        "intent_axes": intent,
        "expressed_states": [],
        "ambiguities": [],
        "decoder_confidence": 0.96,
    })


class CausalSpeechMotiveTests(unittest.TestCase):
    def setUp(self):
        self.engine = DecisionEngine("horizon")

    def test_repetition_saturation_does_not_veto_reaffirmation(self):
        decoded = decoded_frame(response=0.95, confirmation=0.92)
        personality = {
            "initiative": 0.55,
            "directness": 0.75,
            "need_for_coherence": 0.80,
            "patience": 0.72,
            "assertiveness": 0.82,
            "persistence": 0.84,
        }
        state = {
            "fatigue": 0.08,
            "inhibition": 0.08,
            "avoidance_drive": 0.06,
            "engagement": 0.65,
            "interest": 0.55,
            "irritation": 0.03,
            "motivation": 0.60,
            "uncertainty": 0.10,
            "approach_drive": 0.68,
            "repetition_saturation": 0.98,
        }
        relationship = {"values": {"reciprocity": 0.6, "safety": 0.75}}

        candidates = self.engine.stimulus_candidates(
            decoded,
            personality,
            state,
            relationship,
            addressed_to_self=1.0,
            has_reliable_basis=True,
        )

        selected = candidates[0]
        self.assertNotEqual(selected.kind, "silence")
        self.assertGreater(float(selected.payload["reaffirmation_drive"]), 0.08)
        self.assertAlmostEqual(float(selected.payload["repetition_saturation"]), 0.98, places=3)

    def test_autonomous_contact_exposes_curiosity_as_causal_motive(self):
        personality = {
            "initiative": 0.72,
            "sociability": 0.30,
            "trait_curiosity": 0.94,
            "attachment_tendency": 0.35,
            "spontaneity": 0.62,
            "self_reflection": 0.65,
            "need_for_coherence": 0.70,
        }
        state = {
            "social_need": 0.10,
            "loneliness": 0.05,
            "curiosity_activation": 0.96,
            "attachment_activation": 0.08,
            "interest": 0.42,
            "engagement": 0.35,
            "fatigue": 0.04,
            "inhibition": 0.05,
            "avoidance_drive": 0.04,
            "need_for_rest": 0.05,
            "motivation": 0.62,
            "uncertainty": 0.12,
            "surprise": 0.03,
            "boredom": 0.08,
            "cognitive_load": 0.10,
        }

        candidates = self.engine.autonomous_candidates(
            personality,
            state,
            has_interacted=True,
            contact_available=True,
            reflection_available=True,
        )
        contact = next(item for item in candidates if item.kind == "initiate_contact")
        silence = next(item for item in candidates if item.kind == "silence")

        self.assertEqual(contact.payload["dominant_motive"], "curiosity")
        self.assertGreater(contact.payload["drives"]["curiosity"], contact.payload["drives"]["social"])
        self.assertGreater(contact.utility, silence.utility)

    def test_rest_pressure_can_still_make_silence_win(self):
        personality = {
            "initiative": 0.55,
            "sociability": 0.55,
            "trait_curiosity": 0.70,
            "attachment_tendency": 0.60,
            "spontaneity": 0.45,
            "self_reflection": 0.40,
            "need_for_coherence": 0.50,
        }
        state = {
            "social_need": 0.10,
            "loneliness": 0.05,
            "curiosity_activation": 0.10,
            "attachment_activation": 0.08,
            "interest": 0.10,
            "engagement": 0.08,
            "fatigue": 0.95,
            "inhibition": 0.90,
            "avoidance_drive": 0.75,
            "need_for_rest": 0.92,
            "motivation": 0.08,
            "uncertainty": 0.05,
            "surprise": 0.02,
            "boredom": 0.05,
            "cognitive_load": 0.82,
        }

        candidates = self.engine.autonomous_candidates(
            personality,
            state,
            has_interacted=True,
            contact_available=True,
            reflection_available=True,
        )

        self.assertEqual(candidates[0].kind, "silence")
        self.assertGreater(candidates[0].payload["rest_pressure"], 0.8)


if __name__ == "__main__":
    unittest.main()
