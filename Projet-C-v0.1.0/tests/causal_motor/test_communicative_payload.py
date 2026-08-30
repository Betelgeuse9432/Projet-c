from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from codec_protocol import expression_violations
from tests.fixtures.legacy_harness import build_engine
from tests.fixtures.synthetic_codec import synthetic_reply
from tests.llm_work.test_llm_engine import START, nora_config


class V084CommunicativePayloadTests(unittest.TestCase):
    def _engine(self, root: Path):
        return build_engine(nora_config(root), initialize=True, now=START)

    def _exchange(self, engine, text: str, offset: int):
        when = START + timedelta(seconds=offset)
        engine.receive_user_message(text, now=when)
        result = engine.run_mock_llm(when)
        self.assertFalse([
            job for job in engine.storage.jobs(None)
            if job.status not in {"completed", "failed"}
        ])
        decision = engine.storage.recent_communicative_decisions("horizon", limit=1)[0]
        return decision["text"], decision["communicative_intent"]

    def test_state_question_materializes_natural_propositions(self):
        with TemporaryDirectory() as temporary:
            text, intent = self._exchange(self._engine(Path(temporary)), "Comment tu vas ?", 0)
            payload = intent["communicative_payload"]
            self.assertEqual(payload["speech_act"], "answer")
            self.assertEqual(payload["selected_sources"], ["current_state"])
            self.assertEqual(payload["topic"], "current_state")
            self.assertGreaterEqual(len(payload["propositions"]), 1)
            self.assertIn("état fonctionnel", text)
            self.assertNotIn("current_state", text)

    def test_elliptical_followups_consume_new_self_model_propositions(self):
        with TemporaryDirectory() as temporary:
            engine = self._engine(Path(temporary))
            turns = [
                "Qu'est-ce que tu penses de toi-même ?",
                "Et donc ?",
                "C'est tout ?",
                "Eh bien dis-moi tout",
            ]
            texts: list[str] = []
            proposition_sets: list[set[str]] = []
            for offset, turn in enumerate(turns):
                text, intent = self._exchange(engine, turn, offset)
                payload = intent["communicative_payload"]
                texts.append(text)
                proposition_sets.append({str(item["id"]) for item in payload["propositions"]})
                if offset:
                    self.assertEqual(payload["relation_to_previous_turn"], "expand_previous_answer")
                    self.assertGreater(payload["required_novelty"], 0.7)
            self.assertEqual(len(set(texts)), len(texts))
            for index, current in enumerate(proposition_sets):
                self.assertFalse(current & set().union(*proposition_sets[:index]))

    def test_evaluation_has_an_explicit_horizon_target_and_grounded_content(self):
        with TemporaryDirectory() as temporary:
            text, intent = self._exchange(
                self._engine(Path(temporary)), "Qu'est-ce que tu penses de moi ?", 0
            )
            payload = intent["communicative_payload"]
            self.assertEqual(payload["evaluation"]["target"], "horizon")
            self.assertEqual(intent["grounding"]["answer_basis"]["evaluation_state"]["target"], "horizon")
            self.assertIn("Horizon", text)
            self.assertIn("prudente", text)

    def test_exact_followup_repetition_is_a_blocking_diagnostic(self):
        with TemporaryDirectory() as temporary:
            engine = self._engine(Path(temporary))
            previous_text, _ = self._exchange(engine, "Qu'est-ce que tu penses de toi-même ?", 0)
            received = engine.receive_user_message("Et donc ?", now=START + timedelta(seconds=1))
            decode = engine.storage.job(received["llm_job_id"])
            assert decode is not None
            result = engine.process_llm_reply(
                synthetic_reply(decode, engine.interpreter.contracts.protocol_version),
                START + timedelta(seconds=1),
            )
            encode = engine.storage.job(result["next_job_id"])
            assert encode is not None
            violations = expression_violations(encode.request, {"text": previous_text})
            self.assertTrue(any(item.startswith("semantic_repetition:") for item in violations))
            self.assertTrue(any(item.startswith("failed_followup_progression:") for item in violations))

    def test_repetition_critique_materializes_the_observed_failure(self):
        with TemporaryDirectory() as temporary:
            engine = self._engine(Path(temporary))
            for delay in (0, 10):
                when = START + timedelta(milliseconds=delay)
                message_id = engine.storage.queue_outbound(
                    "Même réponse.", "test_repetition", when,
                    actor_id="horizon", expect_reply=False, expectation_importance=0.0,
                    channel_id="private:horizon:nora", visibility="private",
                )
                engine.storage.deliver_outbound(message_id, when)
            text, intent = self._exchange(engine, "T'es un peu à la ramasse, non ?", 1)
            self.assertEqual(intent["communicative_payload"]["topic"], "recent_behavior")
            self.assertIn("effectivement", text)
            self.assertIn("réponses", text)
            self.assertNotEqual(text.strip(), "Même réponse.")

    def test_encode_job_keeps_the_causal_parent_and_source_message(self):
        with TemporaryDirectory() as temporary:
            engine = self._engine(Path(temporary))
            received = engine.receive_user_message("Comment tu vas ?", now=START)
            decode = engine.storage.job(received["llm_job_id"])
            assert decode is not None
            applied = engine.process_llm_reply(
                synthetic_reply(decode, engine.interpreter.contracts.protocol_version), START
            )
            encode = engine.storage.job(applied["next_job_id"])
            assert encode is not None
            self.assertEqual(encode.request["trigger"]["parent_causal_seq"], decode.causal_seq)
            self.assertEqual(encode.request["trigger"]["source_message_id"], received["message_id"])
            self.assertEqual(encode.request["trigger"]["source_event_id"], received["event_id"])


if __name__ == "__main__":
    unittest.main()
