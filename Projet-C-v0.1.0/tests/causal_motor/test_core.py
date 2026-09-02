from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from causal_motor.definitions import ModelDefinition
from causal_motor.transforms import latent_from_visible, visible_from_latent
from tests.fixtures.legacy_harness import Config, build_engine
from tests.fixtures.synthetic_codec import synthetic_reply


ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class EngineFixture:
    def __init__(self):
        self.temporary = TemporaryDirectory()
        root = Path(self.temporary.name)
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

    def close(self):
        self.temporary.cleanup()


class ProjectNTests(unittest.TestCase):
    def setUp(self):
        self.fixture = EngineFixture()
        self.engine = self.fixture.engine

    def tearDown(self):
        self.fixture.close()

    def test_model_contains_81_logarithmic_variables(self):
        model = ModelDefinition.load(ROOT / "shared/causal_model/model.json")
        self.assertEqual(len(model.variables), 81)
        self.assertEqual(sum(item.component == "personality" for item in model.variables.values()), 48)
        self.assertEqual(sum(item.component == "state" for item in model.variables.values()), 33)

    def test_transforms_round_trip(self):
        for transform, values in {
            "unit_logit": [0.01, 0.2, 0.5, 0.9],
            "bipolar_tanh": [-0.9, -0.2, 0.0, 0.8],
            "positive_log": [0.01, 0.5, 3.0],
        }.items():
            for value in values:
                latent = latent_from_visible(value, transform)
                self.assertAlmostEqual(visible_from_latent(latent, transform), value, places=8)

    def test_genesis_is_not_reapplied(self):
        before = self.engine.state_engine.visible_snapshot("state")["tension"]
        self.engine.state_engine.apply_impulses({"tension": 0.2}, START, reason="test")
        changed = self.engine.state_engine.visible_snapshot("state")["tension"]
        self.assertGreater(changed, before)
        rebuilt = build_engine(self.fixture.config_path, initialize=True, now=START)
        self.assertAlmostEqual(rebuilt.state_engine.visible_snapshot("state")["tension"], changed)

    def test_continuous_dynamics_persist_across_restart(self):
        self.engine.state_engine.apply_impulses({"arousal": 0.4}, START, reason="test")
        high = self.engine.state_engine.visible_snapshot("state")["arousal"]
        self.engine.advance_time(START + timedelta(hours=4))
        relaxed = self.engine.state_engine.visible_snapshot("state")["arousal"]
        self.assertLess(relaxed, high)
        rebuilt = build_engine(self.fixture.config_path)
        self.assertAlmostEqual(rebuilt.state_engine.visible_snapshot("state")["arousal"], relaxed)

    def test_message_creates_nora_bound_stateless_decode_job(self):
        result = self.engine.receive_user_message("Bonjour Nora, testons ce système.", now=START)
        job = self.engine.storage.job(result["llm_job_id"])
        self.assertIsNotNone(job)
        assert job is not None
        self.assertEqual(job.request["subject_id"], "nora")
        self.assertEqual(job.request["interpreter_id"], "projet-n.nora.interpreter")
        self.assertEqual(job.task, "decode_message")
        self.assertNotIn("context", job.request)
        self.assertEqual(job.request["trigger"]["channel_id"], "private:horizon:nora")
        self.assertEqual(job.request["trigger"]["visibility"], "private")
        self.assertIn("Bonjour Nora, testons ce système.", job.request["llm_instruction"]["prompt"])

    def test_short_non_greeting_is_repaired_by_core_policy(self):
        result = self.engine.receive_user_message("caca ?", now=START)
        job = self.engine.storage.job(result["llm_job_id"])
        assert job is not None
        reply = synthetic_reply(job, self.engine.interpreter.contracts.protocol_version)
        reply["output"]["speech_acts"] = [
            {"type": "greeting", "subtype": "", "target": "nora"},
            {"type": "question", "subtype": "", "target": "nora"},
        ]
        reply["output"]["primary_act"] = 0
        processed = self.engine.process_llm_reply(reply, START)
        self.assertEqual(processed["task"], "decode_message")
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertNotIn("mode", intent)
        self.assertIn(intent["selected_intention"]["kind"], {"communicate", "clarify", "acknowledge"})

    def test_mixed_greeting_and_state_question_preserves_secondary_act(self):
        result = self.engine.receive_user_message("Bonjour Nora, comment vas-tu ?", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn("current_state", intent["grounding"]["answer_basis"])
        self.assertTrue(any(act["type"] == "greeting" for act in intent["grounding"]["answer_basis"]["current_stimulus"]["speech_acts"]))
        self.assertNotIn("mode", intent)

    def test_core_routes_semantics_without_french_keyword_matching(self):
        result = self.engine.receive_user_message("blorb ?", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        reply = synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version)
        reply["output"]["speech_acts"] = [{"type": "question", "subtype": "", "target": "nora"}]
        reply["output"]["primary_act"] = 0
        reply["output"]["questions"] = [{
            "type": "state_query", "target": "nora", "domain": "internal_state",
            "aspect": "general", "temporal_scope": "current",
            "answer_form": "open", "filters": [],
        }]
        reply["output"]["topics"] = ["internal_state"]
        processed = self.engine.process_llm_reply(reply, START)
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn("current_state", intent["grounding"]["answer_basis"])
        self.assertNotIn("mode", intent)

    def test_explicit_user_state_correction_is_structured_not_invented(self):
        result = self.engine.receive_user_message("lol je suis pas frustré", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        reply = synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version)
        frame = reply["output"]
        self.assertEqual(frame["dialogue_relation"]["type"], "correction")
        self.assertTrue(any(
            p["predicate"] == "is_frustrated" and p["polarity"] is False
            for p in frame["propositions"]
        ))
        self.assertTrue(any(
            state["state"] == "frustration" and state["polarity"] is False
            and state["source"] == "explicit_statement"
            for state in frame["expressed_states"]
        ))

    def test_casual_state_question_reads_projected_internal_state(self):
        result = self.engine.receive_user_message("ça va ?", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn("current_state", intent["grounding"]["answer_basis"])
        self.assertNotIn("mode", intent)
        self.assertIn("mood", intent["grounding"]["answer_basis"]["current_state"])
        self.assertEqual(intent["speech_plan"]["act"], "answer")

    def test_general_capability_question_reads_capability_definition(self):
        result = self.engine.receive_user_message("qu'est ce que tu sais faire ?", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        capabilities = intent["grounding"]["answer_basis"]["capabilities"]
        self.assertTrue(capabilities["conversation"]["available"])
        self.assertFalse(capabilities["create_files"]["available"])
        self.assertGreater(intent["parametric_intent"]["values"][intent["parametric_intent"]["axes"].index("answer")], 0.5)

    def test_reciprocal_greeting_may_naturally_mirror_source_words(self):
        result = self.engine.receive_user_message("salut salut", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn(intent["selected_intention"]["kind"], {"communicate", "acknowledge"})
        self.assertGreater(intent["intent_vector"]["social_contact"], 0.8)
        plan = intent["speech_plan"]
        self.assertEqual(plan["target"], "horizon")
        self.assertEqual(plan["response_relation"], "response_to_external_stimulus")
        self.assertEqual(plan["surface_realization"]["mirroring"], "allowed_if_natural")
        self.assertFalse(plan["conversation_moves"]["may_offer_help"])
        self.assertFalse(plan["conversation_moves"]["may_ask_question"])

        reply = synthetic_reply(encode_job, self.engine.interpreter.contracts.protocol_version)
        reply["output"]["text"] = "Salut salut"
        accepted = self.engine.process_llm_reply(reply, START)
        self.assertEqual(accepted["task"], "encode_message")

    def test_laughter_routes_to_precise_social_plan_without_echo_block(self):
        result = self.engine.receive_user_message("bahaha", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertGreater(intent["intent_vector"]["social_contact"], 0.7)
        self.assertNotIn("current_state", intent["grounding"]["answer_basis"])
        plan = intent["speech_plan"]
        self.assertEqual(plan["response_relation"], "response_to_external_stimulus")
        self.assertEqual(plan["surface_realization"]["mirroring"], "allowed_if_natural")
        self.assertFalse(plan["conversation_moves"]["may_offer_help"])

        echo_reply = synthetic_reply(encode_job, self.engine.interpreter.contracts.protocol_version)
        echo_reply["output"]["text"] = "bahaha"
        accepted = self.engine.process_llm_reply(echo_reply, START)
        self.assertEqual(accepted["task"], "encode_message")

    def test_social_reply_mismatch_is_owned_by_nora_self_perception_not_codec_gate(self):
        result = self.engine.receive_user_message("tu te fous de ma gueule", now=START)
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version), START
        )
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn("recent_behavior", intent["grounding"]["answer_basis"])
        self.assertFalse(intent["speech_plan"]["conversation_moves"]["may_disclose_internal_state"])

        reply = synthetic_reply(encode_job, self.engine.interpreter.contracts.protocol_version)
        reply["output"]["text"] = "Je comprends que tu sois frustré, mais je reste calme."
        completed = self.engine.process_llm_reply(reply, START)
        self.assertEqual(completed["task"], "encode_message")
        self.assertTrue(completed["self_perception_job_id"])

    def test_recent_perroquet_question_explains_observed_exact_echo(self):
        self.engine.storage.add_event(
            "user_message", "horizon", {"text": "lol, je suis pas frustré"}, START
        )
        message_id = self.engine.storage.queue_outbound(
            "lol, je suis pas frustré", "social_response", START + timedelta(seconds=1),
            actor_id="horizon", expect_reply=False, expectation_importance=0.0,
        )
        self.engine.storage.deliver_outbound(message_id, START + timedelta(seconds=2))

        result = self.engine.receive_user_message(
            "pq tu joue les perroquet ?", now=START + timedelta(seconds=3)
        )
        decode_job = self.engine.storage.job(result["llm_job_id"])
        assert decode_job is not None
        processed = self.engine.process_llm_reply(
            synthetic_reply(decode_job, self.engine.interpreter.contracts.protocol_version),
            START + timedelta(seconds=3),
        )
        encode_job = self.engine.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn("recent_behavior", intent["grounding"]["answer_basis"])
        self.assertGreater(intent["grounding"]["source_relevance"]["recent_behavior"], 0.3)

    def test_decode_job_keeps_prior_dialogue_inside_nora_not_llm_instruction(self):
        self.engine.receive_user_message("Bonjour Nora.", now=START)
        self.engine.run_mock_llm(START)
        message = self.engine.storage.outbound_messages(undelivered_only=True)[0]
        previous_surface = message["text"]
        self.engine.deliver_message(message["message_id"], START + timedelta(seconds=1))
        result = self.engine.receive_user_message("Et maintenant ?", now=START + timedelta(seconds=2))
        job = self.engine.storage.job(result["llm_job_id"])
        assert job is not None
        self.assertNotIn("context", job.request)
        prompt = job.request["llm_instruction"]["prompt"]
        self.assertIn("Et maintenant ?", prompt)
        self.assertNotIn("Bonjour Nora.", prompt)
        self.assertNotIn(previous_surface, prompt)
        history = self.engine.storage.recent_dialogue(
            "horizon", limit=8, before_event_id=int(job.request["trigger"]["event_id"]),
            channel_id="private:horizon:nora",
        )
        self.assertTrue(any(item["text"] == "Bonjour Nora." for item in history))

    def test_history_recall_survives_restart_without_becoming_persistent_memory(self):
        self.engine.receive_user_message("pipi caca prout boudin gnahgnahgnah", now=START)
        self.engine.run_mock_llm(START)
        message = self.engine.storage.outbound_messages(undelivered_only=True)[0]
        self.engine.deliver_message(message["message_id"], START + timedelta(seconds=1))
        self.assertFalse(any("pipi caca" in item["content"] for item in self.engine.storage.list_memories()))

        rebuilt = build_engine(self.fixture.config_path)
        result = rebuilt.receive_user_message(
            "Quelle chose absurde t'ai-je dite récemment ?",
            now=START + timedelta(minutes=1),
        )
        decode_job = rebuilt.storage.job(result["llm_job_id"])
        assert decode_job is not None
        decode_reply = synthetic_reply(decode_job, rebuilt.interpreter.contracts.protocol_version)
        decode_reply["output"]["speech_acts"] = [{"type": "question", "subtype": "", "target": "nora"}]
        decode_reply["output"]["primary_act"] = 0
        decode_reply["output"]["questions"] = [{
            "type": "memory_query", "target": "nora", "domain": "past_event",
            "aspect": "conversation_event", "temporal_scope": "recent",
            "answer_form": "single_example", "filters": ["speaker=horizon", "property=absurd"],
        }]
        decoded_result = rebuilt.process_llm_reply(decode_reply, START + timedelta(minutes=1))
        encode_job = rebuilt.storage.job(decoded_result["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        self.assertIn("memory", intent["grounding"]["answer_basis"])
        history = intent["grounding"]["answer_basis"]["memory"]["channel_history"]
        self.assertTrue(any("pipi caca prout" in item["text"] for item in history))
        self.assertFalse(any("Quelle chose absurde" in item["text"] for item in history))

    def test_forged_iris_reply_is_rejected_without_closing_job(self):
        result = self.engine.receive_user_message("Test d'identité.", now=START)
        job = self.engine.storage.job(result["llm_job_id"])
        assert job is not None
        reply = synthetic_reply(job, self.engine.interpreter.contracts.protocol_version)
        reply["subject_id"] = "iris"
        with self.assertRaisesRegex(ValueError, "ne correspond pas au job attendu"):
            self.engine.process_llm_reply(reply, START)
        self.assertEqual(self.engine.storage.job(job.job_id).status, "pending")

    def test_complete_mock_cycle_produces_outbound_message_and_memory(self):
        self.engine.receive_user_message(
            "Bonjour Nora, retiens que nous testons le Projet N ensemble.", now=START
        )
        result = self.engine.run_mock_llm(START)
        self.assertGreaterEqual(len(result["rounds"]), 2)
        self.assertEqual(len(result["outbound"]), 1)
        self.assertTrue(self.engine.storage.list_memories())
        self.assertTrue(all(job.status == "completed" for job in self.engine.storage.jobs()))

    def test_silence_is_a_missed_expectation_not_a_bare_timer(self):
        message_id = self.engine.storage.queue_outbound(
            "Tu peux préciser ?", "clarification", START, actor_id="horizon",
            expect_reply=True, expectation_importance=0.7,
        )
        delivery = self.engine.deliver_message(message_id, START)
        self.assertIsNotNone(delivery["expectation_id"])
        before = self.engine.state_engine.visible_snapshot("state")["disappointment"]
        self.engine.tick(START + timedelta(hours=7), allow_action=False)
        after = self.engine.state_engine.visible_snapshot("state")["disappointment"]
        missed = [event for event in self.engine.storage.recent_events(100) if event["kind"] == "expectation_missed"]
        self.assertTrue(missed)
        self.assertGreater(after, before)
        self.assertFalse(self.engine.storage.pending_expectations())

    def test_reply_fulfills_expectation(self):
        message_id = self.engine.storage.queue_outbound(
            "Tu peux préciser ?", "clarification", START, actor_id="horizon",
            expect_reply=True, expectation_importance=0.7,
        )
        self.engine.deliver_message(message_id, START)
        result = self.engine.receive_user_message("Je réponds.", now=START + timedelta(hours=1))
        self.assertTrue(result["fulfilled_expectations"])
        self.assertFalse(self.engine.storage.pending_expectations())

    def test_consolidation_slowly_changes_personality(self):
        before = self.engine.state_engine.visible_snapshot("personality")["warmth"]
        self.engine.receive_user_message("Merci Nora, faisons ce projet ensemble.", now=START)
        self.engine.run_mock_llm(START)
        result = self.engine.consolidate(START)
        after = self.engine.state_engine.visible_snapshot("personality")["warmth"]
        self.assertEqual(result["consumed"], 1)
        self.assertNotEqual(before, after)
        self.assertLess(abs(after - before), 0.01)

    def test_tick_automatically_consolidates_due_evidence(self):
        self.engine.receive_user_message("Merci Nora, voici une expérience nouvelle.", now=START)
        self.engine.run_mock_llm(START)
        result = self.engine.tick(START + timedelta(days=1, seconds=1), allow_action=False)
        self.assertIsNotNone(result["consolidation"])
        self.assertEqual(result["consolidation"]["consumed"], 1)

    def test_core_appraisal_updates_goals_without_llm_write_access(self):
        before = {goal["goal_id"]: goal["progress"] for goal in self.engine.storage.active_goals()}
        self.engine.receive_user_message("Explorons ensemble une idée nouvelle du projet.", now=START)
        self.engine.run_mock_llm(START)
        after = {goal["goal_id"]: goal["progress"] for goal in self.engine.storage.active_goals()}
        self.assertGreater(after["understanding"], before["understanding"])
        self.assertGreater(after["relationship_horizon"], before["relationship_horizon"])

    def test_file_mailbox_exports_versioned_json(self):
        result = self.engine.receive_user_message("Test du transport.", now=START)
        paths = self.engine.mailbox.export_pending(START)
        self.assertEqual(len(paths), 1)
        payload = json.loads(paths[0].read_text(encoding="utf-8"))
        self.assertEqual(payload["job_id"], result["llm_job_id"])
        self.assertEqual(payload["protocol_version"], "3.4")

    def test_inaction_is_always_a_candidate(self):
        result = self.engine.tick(START, allow_action=False)
        self.assertIn("silence", {candidate["kind"] for candidate in result["candidates"]})


if __name__ == "__main__":
    unittest.main()
