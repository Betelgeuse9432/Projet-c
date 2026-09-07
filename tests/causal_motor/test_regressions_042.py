from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fixtures.legacy_harness import Config, build_engine
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class V042RegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config_path = root / "config.json"
        Config(
            database=str(root / "nora.db"),
            model_definition=str(ROOT / "shared/causal_model/model.json"),
            genesis=str(ROOT / "entities/nora/genesis.json"),
            llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
            capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
            llm_outgoing=str(root / "mailbox/outgoing"),
            llm_incoming=str(root / "mailbox/incoming"),
            llm_processed=str(root / "mailbox/processed"),
            action_threshold=0.50,
        ).save(self.config_path)
        self.engine = build_engine(self.config_path, initialize=True, now=START)

    def tearDown(self):
        self.tmp.cleanup()

    def test_greeting_intention_does_not_choose_help_but_codec_output_is_not_policed(self):
        result = self.engine.receive_user_message("yo", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"]); assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"]); assert encode_job is not None
        greet_intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn(greet_intent["selected_intention"]["kind"], {"communicate", "acknowledge"})
        self.assertGreater(greet_intent["intent_vector"]["social_contact"], 0.8)
        plan = greet_intent["speech_plan"]
        self.assertFalse(plan["conversation_moves"]["may_offer_help"])
        self.assertFalse(plan["conversation_moves"]["may_ask_question"])

        bad = synthetic_reply(encode_job, self.engine.interpreter.contracts.protocol_version)
        bad["output"]["text"] = "Bonjour, comment puis-je t'aider ?"
        completed = self.engine.process_llm_reply(bad, START)
        self.assertEqual(completed["task"], "encode_message")
        self.assertTrue(completed["self_perception_job_id"])

    def test_why_do_you_want_to_help_reads_previous_core_decision(self):
        self.engine.receive_user_message("yo", now=START)
        self.engine.run_mock_llm(START)
        outbound = self.engine.storage.outbound_messages(undelivered_only=True)[0]
        self.engine.deliver_message(outbound["message_id"], START + timedelta(seconds=1))

        result = self.engine.receive_user_message(
            "pourquoi tu veux m'aider ?", now=START + timedelta(seconds=2)
        )
        decode_job = self.engine.storage.job(result["llm_job_id"]); assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version),
            START + timedelta(seconds=2),
        )
        encode_job = self.engine.storage.job(processed["next_job_id"]); assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn("previous_motivation", intent["grounding"]["answer_basis"])
        self.assertGreater(intent["grounding"]["source_relevance"]["motivation"], 0.3)

    def test_short_absurdity_selects_social_reaction_without_worker_side_state_policing(self):
        result = self.engine.receive_user_message("pipi", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"]); assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"]); assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertNotIn("current_state", intent["grounding"]["answer_basis"])
        self.assertGreater(intent["intent_vector"]["social_contact"], 0.5)
        self.assertFalse(intent["speech_plan"]["conversation_moves"]["may_disclose_internal_state"])

        bad = synthetic_reply(encode_job, self.engine.interpreter.contracts.protocol_version)
        bad["output"]["text"] = "C'est amusant, mais je suis plutôt calme et ma tension est faible."
        completed = self.engine.process_llm_reply(bad, START)
        self.assertEqual(completed["task"], "encode_message")
        self.assertTrue(completed["self_perception_job_id"])


if __name__ == "__main__":
    unittest.main()
