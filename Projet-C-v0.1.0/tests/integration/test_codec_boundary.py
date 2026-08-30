from __future__ import annotations

import json
import unittest

from llm_work.prompts import build_prompt
from codec_protocol.compact import compact_for_encode, compact_intent
from codec_protocol.output_intent import build_output_intent_vector


class V082CodecBoundaryTests(unittest.TestCase):
    def _base_intent(self) -> dict:
        vector = {
            "communicate": 0.82,
            "answer": 0.75,
            "disclose_state": 1.0,
            "content_internal_state": 0.95,
            "social_contact": 0.2,
        }
        return {
            "authority": "nora_core",
            "decision_origin": "external_stimulus",
            "selected_intention": {"kind": "communicate", "utility": 0.82, "reason": "répondre"},
            "intent_vector": vector,
            "parametric_intent": build_output_intent_vector(vector),
            "recipient": "horizon",
            "semantic_focus": ["internal_state"],
            "speech_plan": {
                "act": "express_intention",
                "response_relation": "response_to_external_stimulus",
                "semantic_focus": ["internal_state"],
                "required_meanings": ["express_current_internal_state"],
                "answer_scope": {"authoritative_sources": ["grounding.answer_basis"]},
                "conversation_moves": {"may_ask_question": False},
                "length": "short",
            },
            "grounding": {
                "answer_basis": {
                    "current_state": {"mood": "neutre", "activation": "calme", "tension": "faible"},
                },
                "context_only": {
                    "recent_dialogue": [
                        {"speaker": "horizon", "text": "salut", "occurred_at": "2026-08-30T12:00:00Z"},
                        {"speaker": "nora", "text": "Salut !", "occurred_at": "2026-08-30T12:00:01Z"},
                    ]
                },
            },
            "style": {"warmth": 0.5, "directness": 0.6},
            "performance": {"enabled": False},
            "expression_provenance": {"decision_source": "n_core", "exact_wording_source": "language_codec"},
        }

    def test_encode_prompt_does_not_receive_current_human_wording(self):
        sentinel = "COMMENT_TU_VAS_SENTINEL_NE_DOIT_PAS_ETRE_VISIBLE"
        intent = self._base_intent()
        request = {
            "task": "encode_message",
            "subject_id": "nora",
            "trigger": {"text": sentinel, "raw_text": sentinel, "actor_id": "horizon"},
            "decision": {"communicative_intent": intent},
            "context": {"recipient_id": "horizon", "agent_display_name": "Nora"},
            "constraints": {},
        }
        _, prompt = build_prompt(request)
        self.assertNotIn(sentinel, prompt)
        self.assertIn("content_internal_state", prompt)
        self.assertIn("neutre", prompt)

    def test_recursive_old_intentions_are_compacted_without_growth(self):
        leaf = self._base_intent()
        current = leaf
        for index in range(12):
            current = {
                **self._base_intent(),
                "grounding": {
                    "answer_basis": {
                        "previous_motivation": {
                            "communicative_intent": current,
                            "text": "ancienne réponse " + ("x" * 4000),
                            "self_perception": {
                                "spoken_text": "ancienne réponse",
                                "self_decoded": {"literal_summary": "y" * 10000},
                            },
                        }
                    },
                    "context_only": {"recent_dialogue": []},
                },
            }
        compact = compact_for_encode(current)
        encoded = json.dumps(compact, ensure_ascii=False)
        self.assertLess(len(encoded), 30000)
        # La décision historique imbriquée ne doit plus transporter son propre grounding.
        previous = compact["grounding"]["answer_basis"]["previous_motivation"]
        self.assertNotIn("grounding", previous["communicative_intent"])

    def test_compact_snapshot_keeps_intent_and_authoritative_basis(self):
        compact = compact_intent(self._base_intent(), include_basis=True)
        self.assertEqual(compact["intent_vector"]["content_internal_state"], 0.95)
        self.assertIn("current_state", compact["grounding"]["answer_basis"])
        self.assertIn("answer_scope", compact["speech_plan"])

    def test_many_turns_do_not_grow_encode_prompt_recursively(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from datetime import timedelta
        from tests.chat_cli.test_intent_and_terminal import build_test_engine, START

        with TemporaryDirectory() as td:
            engine = build_test_engine(Path(td))
            max_size = 0
            messages = ["salut", "comment tu vas ?", "moi ça va", "tu me connais ?", "quoi de neuf ?"]
            for index in range(20):
                when = START + timedelta(seconds=index)
                engine.receive_user_message(messages[index % len(messages)], now=when)
                engine.run_mock_llm(when)
            for job in engine.storage.jobs(None):
                if job.task != "encode_message":
                    continue
                _, prompt = build_prompt(job.request)
                max_size = max(max_size, len(prompt))
            self.assertGreater(max_size, 0)
            self.assertLess(max_size, 15000)


if __name__ == "__main__":
    unittest.main()
