from __future__ import annotations

import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from causal_motor.self_perception import analyze_expression
from tests.fixtures.legacy_harness import Config, build_engine
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class V075SelfPerceptionTests(unittest.TestCase):
    def make_engine(self):
        tmp = TemporaryDirectory()
        root = Path(tmp.name)
        config = root / "config.json"
        Config(
            database=str(root / "nora.db"),
            model_definition=str(ROOT / "shared/causal_model/model.json"),
            genesis=str(ROOT / "entities/nora/genesis.json"),
            llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
            capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
            llm_outgoing=str(root / "mailbox/outgoing"),
            llm_incoming=str(root / "mailbox/incoming"),
            llm_processed=str(root / "mailbox/processed"),
        ).save(config)
        return tmp, build_engine(config, initialize=True, now=START)

    def verbalize_greeting(self, engine, text: str = "salut salut"):
        received = engine.receive_user_message(text, now=START)
        decode = engine.storage.job(received["llm_job_id"]); assert decode
        decoded = engine.process_llm_reply(
            synthetic_reply(decode, engine.interpreter.contracts.protocol_version), START
        )
        encode = engine.storage.job(decoded["next_job_id"]); assert encode
        encoded_reply = synthetic_reply(encode, engine.interpreter.contracts.protocol_version)
        encoded_reply["output"] = {"text": "Salut salut."}
        encoded = engine.process_llm_reply(encoded_reply, START)
        return received, encode, encoded

    def test_encoded_utterance_is_sent_back_as_stateless_self_observation(self):
        tmp, engine = self.make_engine()
        try:
            _, encode, encoded = self.verbalize_greeting(engine)
            self_job = engine.storage.job(encoded["self_perception_job_id"]); assert self_job
            self.assertEqual(self_job.task, "decode_message")
            self.assertEqual(self_job.request["trigger"]["event_type"], "self_utterance_observation")
            self.assertEqual(self_job.request["trigger"]["raw_text"], "Salut salut.")
            self.assertEqual(self_job.request["trigger"]["source_encode_job_id"], encode.job_id)
            self.assertFalse(self_job.request["trigger"]["requires_response"])
            self.assertNotIn("context", self_job.request)
            prompt = self_job.request["llm_instruction"]["prompt"]
            self.assertIn("Salut salut.", prompt)
            self.assertIn("self_utterance_observation", prompt)
        finally:
            tmp.cleanup()

    def test_self_observation_records_intent_text_and_decoded_meaning_without_reply_loop(self):
        tmp, engine = self.make_engine()
        try:
            _, encode, encoded = self.verbalize_greeting(engine)
            before_relationship = engine.storage.relationship("horizon")
            self_job = engine.storage.job(encoded["self_perception_job_id"]); assert self_job
            self_reply = synthetic_reply(self_job, engine.interpreter.contracts.protocol_version)
            self_reply["output"]["speech_acts"] = [
                {"type": "greeting", "subtype": "", "target": "recipient", "strength": 1.0, "confidence": 0.98}
            ]
            self_reply["output"]["primary_act"] = 0
            self_reply["output"]["questions"] = []
            self_reply["output"]["topics"] = ["conversation"]
            result = engine.process_llm_reply(self_reply, START)
            self.assertTrue(result["silence"])
            self.assertIsNone(result["next_job_id"])
            self.assertFalse(engine.storage.has_open_llm_jobs())
            after_relationship = engine.storage.relationship("horizon")
            self.assertEqual(before_relationship, after_relationship)
            events = engine.storage.recent_events_by_kind("self_utterance_perceived", limit=2)
            self.assertEqual(len(events), 1)
            payload = events[0]["payload"]
            self.assertEqual(payload["spoken_text"], "Salut salut.")
            self.assertEqual(payload["source_encode_job"], encode.job_id)
            self.assertGreater(payload["intended"]["intent_vector"]["social_contact"], 0.8)
            self.assertEqual(payload["self_decoded"]["speech_acts"][0]["type"], "greeting")
        finally:
            tmp.cleanup()

    def test_self_perception_is_exposed_with_previous_communicative_decision(self):
        tmp, engine = self.make_engine()
        try:
            _, encode, encoded = self.verbalize_greeting(engine)
            self_job = engine.storage.job(encoded["self_perception_job_id"]); assert self_job
            self_reply = synthetic_reply(self_job, engine.interpreter.contracts.protocol_version)
            self_reply["output"]["speech_acts"] = [
                {"type": "greeting", "subtype": "", "target": "recipient", "strength": 1.0, "confidence": 0.98}
            ]
            self_reply["output"]["primary_act"] = 0
            engine.process_llm_reply(self_reply, START)
            decisions = engine.storage.recent_communicative_decisions(
                "horizon", limit=2, channel_id="private:horizon:nora"
            )
            self.assertTrue(decisions)
            previous = decisions[-1]
            self.assertEqual(previous["job_id"], encode.job_id)
            self.assertEqual(previous["self_perception"]["spoken_text"], "Salut salut.")
            self.assertIn("expression_alignment", previous["self_perception"])
        finally:
            tmp.cleanup()

    def test_alignment_detects_unplanned_question_without_blocking_codec_execution(self):
        intent = {
            "speech_plan": {
                "act": "greet",
                "semantic_focus": [],
                "conversation_moves": {"may_ask_question": False},
            }
        }
        decoded = {
            "primary_act": 0,
            "speech_acts": [{"type": "greeting"}, {"type": "question"}],
            "questions": [{"domain": "action"}],
            "topics": ["conversation"],
            "decoder_confidence": 0.95,
        }
        alignment = analyze_expression(intent, decoded)
        self.assertGreater(alignment["mismatch_score"], 0.25)
        self.assertEqual(alignment["components"]["unauthorized_question"], 1.0)


if __name__ == "__main__":
    unittest.main()
