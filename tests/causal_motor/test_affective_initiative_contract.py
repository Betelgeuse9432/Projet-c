from __future__ import annotations

import json
import unittest

from causal_motor.llm_instruction import build_llm_instruction
from codec_protocol.output_intent import build_output_intent_vector


class AffectiveInitiativeContractTests(unittest.TestCase):
    def _initiative_intent(self) -> dict:
        reason = (
            "L'activation du lien relationnel est la pression dominante vers une reprise de contact."
        )
        vector = build_output_intent_vector(
            {
                "control.communicate": 0.74,
                "act.initiate_contact": 0.74,
                "act.ask": 0.66,
                "relation.care": 0.71,
                "relation.contact_maintenance": 0.76,
                "relation.bonding": 0.63,
                "affect.warmth": 0.69,
                "volition.initiative": 0.74,
                "target.interlocutor": 0.88,
            }
        )
        return {
            "authority": "subject_core",
            "kind": "communicate",
            "decision_origin": "autonomous_tick",
            "selected_intention": {
                "kind": "initiate_contact",
                "utility": 0.74,
                "reason": reason,
            },
            "intent_vector": {
                "communicate": 0.74,
                "ask": 0.66,
                "social_contact": 0.85,
                "initiative": 1.0,
            },
            "parametric_intent": vector,
            "recipient": "contact",
            "semantic_focus": ["social_contact"],
            "communicative_payload": {
                "version": "1.0",
                "speech_act": "initiate_contact",
                "topic": "social_contact",
                "selected_sources": ["initiative"],
                "propositions": [],
                "evaluation": None,
                "relation_to_previous_turn": "autonomous_initiative",
                "required_novelty": 0.3,
                "previous_output_text": "",
                "forbidden_proposition_ids": [],
                "fallback_text": "Bonjour contact, j'avais envie de reprendre contact.",
            },
            "speech_plan": {
                "act": "initiate_contact",
                "target": "contact",
                "response_relation": "autonomous_initiative",
                "semantic_focus": ["social_contact"],
                "required_meanings": [
                    "initiate_contact_because_the_internal_decision_to_speak_was_selected"
                ],
                "length": "short",
            },
            "grounding": {
                "answer_basis": {"internal_reason": reason},
                "context_only": {},
            },
            "style": {},
            "validation": {"diagnostic_only": False},
        }

    def test_codec_receives_causal_motive_before_surface_realization(self):
        intent = self._initiative_intent()
        request = {
            "task": "encode_message",
            "subject_id": "subject",
            "decision": {"communicative_intent": intent},
        }

        instruction = build_llm_instruction(request)
        payload = json.loads(
            instruction["prompt"].split("DONNÉES DU JOB COURANT :\n", 1)[1]
        )
        frame = payload["causal_frame"]

        self.assertEqual(frame["decision_origin"], "autonomous_tick")
        self.assertEqual(frame["selected_intention"]["kind"], "initiate_contact")
        self.assertEqual(
            frame["state_basis"]["initiative"]["decision_reason"],
            intent["selected_intention"]["reason"],
        )
        axes = {
            item["axis"]: float(item["activation"])
            for item in frame["state_basis"]["initiative"]["active_causal_axes"]
        }
        self.assertGreater(axes["relation.care"], 0.6)
        self.assertGreater(axes["act.ask"], 0.6)
        self.assertNotIn("internal_reason", frame["state_basis"])

    def test_encode_contract_forbids_codec_from_inventing_care(self):
        request = {
            "task": "encode_message",
            "subject_id": "subject",
            "decision": {"communicative_intent": self._initiative_intent()},
        }
        instruction = build_llm_instruction(request)

        self.assertIn("INITIATIVE AUTONOME", instruction["prompt"])
        self.assertIn("state_basis.initiative", instruction["prompt"])
        self.assertIn("Demande au lieu d'affirmer", instruction["prompt"])
        self.assertIn("pas un comportement social ajouté par le codec", instruction["prompt"])


if __name__ == "__main__":
    unittest.main()
