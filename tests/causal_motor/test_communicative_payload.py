from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.fixtures.legacy_harness import build_engine
from tests.fixtures.synthetic_codec import synthetic_reply
from tests.llm_work.test_llm_engine import START, nora_config


class CommunicativePayloadTests(unittest.TestCase):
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

    def test_state_question_builds_structural_expression_spec(self):
        with TemporaryDirectory() as temporary:
            text, intent = self._exchange(self._engine(Path(temporary)), "Comment tu vas ?", 0)
            payload = intent["communicative_payload"]
            self.assertEqual(payload["version"], "2.0")
            self.assertEqual(payload["speech_act"], "answer")
            self.assertEqual(payload["selected_sources"], ["current_state"])
            self.assertEqual(payload["topic"], "current_state")
            self.assertEqual(payload["propositions"], [])
            self.assertNotIn("fallback_text", payload)
            self.assertTrue(text.strip())

    def test_elliptical_followups_resolve_previous_causal_intent_without_forced_novelty(self):
        with TemporaryDirectory() as temporary:
            engine = self._engine(Path(temporary))
            self._exchange(engine, "Qu'est-ce que tu penses de toi-même ?", 0)
            _, intent = self._exchange(engine, "Et donc ?", 1)
            payload = intent["communicative_payload"]
            self.assertEqual(payload["relation_to_previous_turn"], "continue_previous_intent")
            self.assertEqual(payload["required_novelty"], 0.0)
            resolution = payload["response_targets"]["context_resolution"]
            self.assertEqual(resolution["status"], "resolved")
            self.assertEqual(resolution["target"]["kind"], "previous_entity_intent")
            self.assertNotIn("text", resolution["target"])

    def test_evaluation_has_an_explicit_horizon_target_and_grounded_content(self):
        with TemporaryDirectory() as temporary:
            _, intent = self._exchange(
                self._engine(Path(temporary)), "Qu'est-ce que tu penses de moi ?", 0
            )
            payload = intent["communicative_payload"]
            self.assertEqual(payload["evaluation"]["target"], "horizon")
            self.assertEqual(intent["grounding"]["answer_basis"]["evaluation_state"]["target"], "horizon")
            self.assertIn("evaluation", payload["selected_sources"])

    def test_exact_repetition_is_not_blocked_by_encode_pipeline(self):
        with TemporaryDirectory() as temporary:
            engine = self._engine(Path(temporary))
            previous_text, _ = self._exchange(engine, "Qu'est-ce que tu penses de toi-même ?", 0)
            received = engine.receive_user_message("Et donc ?", now=START + timedelta(seconds=1))
            decode = engine.storage.job(received["llm_job_id"]); assert decode is not None
            result = engine.process_llm_reply(
                synthetic_reply(decode, engine.interpreter.contracts.protocol_version),
                START + timedelta(seconds=1),
            )
            encode = engine.storage.job(result["next_job_id"]); assert encode is not None
            reply = synthetic_reply(encode, engine.interpreter.contracts.protocol_version)
            reply["output"]["text"] = previous_text
            completed = engine.process_llm_reply(reply, START + timedelta(seconds=1))
            self.assertEqual(completed["task"], "encode_message")
            self.assertTrue(completed["self_perception_job_id"])

    def test_behavior_critique_grounds_recent_behavior_without_canned_answer(self):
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
            _, intent = self._exchange(engine, "T'es un peu à la ramasse, non ?", 1)
            payload = intent["communicative_payload"]
            self.assertEqual(payload["topic"], "recent_behavior")
            self.assertIn("recent_behavior", payload["selected_sources"])
            self.assertIn("recent_behavior", intent["grounding"]["answer_basis"])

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
