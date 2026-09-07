from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from codec_protocol.output_intent import OUTPUT_INTENT_AXES, output_axis
from tests.fixtures.legacy_harness import Config
from causal_motor.decision import DecisionEngine
from tests.fixtures.legacy_harness import build_engine
from tests.fixtures.synthetic_codec import synthetic_reply
from causal_motor.models import CandidateAction

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def config_for(root: Path) -> Path:
    path = root / "config.json"
    Config(
        database=str(root / "nora.db"),
        model_definition=str(ROOT / "shared/causal_model/model.json"),
        genesis=str(ROOT / "entities/nora/genesis.json"),
        llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
        capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
        llm_outgoing=str(root / "runtime/llm/nora/outgoing"),
        llm_incoming=str(root / "runtime/llm/nora/incoming"),
        llm_processed=str(root / "runtime/llm/nora/processed"),
        action_threshold=0.5,
    ).save(path)
    return path


class V080EventDrivenTests(unittest.TestCase):
    def test_runtime_no_longer_owns_discrete_cognition_router(self):
        with TemporaryDirectory() as td:
            engine = build_engine(config_for(Path(td)), initialize=True, now=START)
            self.assertFalse(hasattr(engine, "cognition"))
            self.assertTrue(hasattr(engine, "decisions"))
            self.assertTrue(hasattr(engine, "intentions"))
            self.assertFalse((ROOT / "projet_n/cognition.py").exists())
            self.assertFalse((ROOT / "projet_n/cognitive_router.py").exists())

    def test_input_semantics_become_output_intention_not_response_mode(self):
        with TemporaryDirectory() as td:
            engine = build_engine(config_for(Path(td)), initialize=True, now=START)
            received = engine.receive_user_message("comment tu vas ?", now=START)
            decode = engine.storage.job(received["llm_job_id"]); assert decode
            result = engine.process_llm_reply(
                synthetic_reply(decode, engine.interpreter.contracts.protocol_version), START
            )
            encode = engine.storage.job(result["next_job_id"]); assert encode
            intent = encode.request["decision"]["communicative_intent"]
            self.assertNotIn("mode", intent)
            self.assertEqual(intent["speech_plan"]["act"], "answer")
            self.assertIn("current_state", intent["grounding"]["answer_basis"])
            self.assertEqual(intent["parametric_intent"]["axes"], list(OUTPUT_INTENT_AXES))
            self.assertEqual(len(intent["parametric_intent"]["values"]), len(OUTPUT_INTENT_AXES))
            self.assertGreater(output_axis(intent, "communicate"), 0.5)
            self.assertGreater(output_axis(intent, "answer"), 0.5)
            self.assertEqual(output_axis(intent, "disclose_state"), 1.0)

    def test_silence_is_a_real_competing_intention(self):
        decoded = {
            "parametric": {
                "axes": [
                    "intent.response_expected", "intent.information_seeking", "intent.explanation_seeking",
                    "intent.confirmation_seeking", "intent.correction_force", "intent.social_contact",
                    "intent.meta_conversation", "meta.ambiguity_load", "meta.reference_ambiguity",
                    "meta.decoder_confidence", "meta.explicit_request", "pragmatic.hostility", "pragmatic.warmth",
                ],
                "values": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.95, 0.0, 0.0, 0.2],
            }
        }
        state = {
            "fatigue": 1.0, "inhibition": 1.0, "avoidance_drive": 1.0, "engagement": 0.0,
            "interest": 0.0, "irritation": 0.2, "motivation": 0.0, "uncertainty": 0.0,
            "approach_drive": 0.0,
        }
        personality = {"initiative": 0.1, "directness": 0.3, "need_for_coherence": 0.4}
        candidates = DecisionEngine("horizon").stimulus_candidates(
            decoded, personality, state, None, addressed_to_self=1.0, has_reliable_basis=True
        )
        self.assertEqual(candidates[0].kind, "silence")
        self.assertGreater(candidates[0].utility, next(item.utility for item in candidates if item.kind == "communicate"))

    def test_engine_accepts_silence_as_normal_result_after_message(self):
        with TemporaryDirectory() as td:
            engine = build_engine(config_for(Path(td)), initialize=True, now=START)
            original = engine.decisions.stimulus_candidates
            engine.decisions.stimulus_candidates = lambda *a, **k: [
                CandidateAction("silence", 0.9, "Je choisis de ne rien exprimer.", {}),
                CandidateAction("communicate", 0.1, "Faible activation.", {}),
            ]
            try:
                received = engine.receive_user_message("tu veux répondre ?", now=START)
                decode = engine.storage.job(received["llm_job_id"]); assert decode
                result = engine.process_llm_reply(
                    synthetic_reply(decode, engine.interpreter.contracts.protocol_version), START
                )
            finally:
                engine.decisions.stimulus_candidates = original
            self.assertTrue(result["silence"])
            self.assertIsNone(result["next_job_id"])
            self.assertEqual(result["selected_intention"]["kind"], "silence")
            events = engine.storage.recent_events_by_kind("silence_decision", limit=3)
            self.assertTrue(events)

    def test_bad_self_expression_can_trigger_spontaneous_self_correction(self):
        with TemporaryDirectory() as td:
            engine = build_engine(config_for(Path(td)), initialize=True, now=START)
            received = engine.receive_user_message("bonjour", now=START)
            decode = engine.storage.job(received["llm_job_id"]); assert decode
            decoded = engine.process_llm_reply(
                synthetic_reply(decode, engine.interpreter.contracts.protocol_version), START
            )
            encode = engine.storage.job(decoded["next_job_id"]); assert encode

            # Le codec transforme une simple intention sociale en question motivée : mauvais alignement.
            encoded_reply = synthetic_reply(encode, engine.interpreter.contracts.protocol_version)
            encoded_reply["output"]["text"] = "Pourquoi est-ce que je devrais t'aider ?"
            encoded = engine.process_llm_reply(encoded_reply, START)
            self_job = engine.storage.job(encoded["self_perception_job_id"]); assert self_job

            perceived = synthetic_reply(self_job, engine.interpreter.contracts.protocol_version)
            perceived["output"]["speech_acts"] = [
                {"type": "question", "subtype": "motivation", "target": "recipient", "strength": 1.0, "confidence": 1.0}
            ]
            perceived["output"]["primary_act"] = 0
            perceived["output"]["questions"] = [{
                "type": "motivation_query", "target": "recipient", "domain": "motivation",
                "aspect": "reason_to_help", "temporal_scope": "current", "answer_form": "open", "filters": [],
                "confidence": 1.0,
            }]
            perceived["output"]["topics"] = ["motivation"]
            result = engine.process_llm_reply(perceived, START)

            self.assertFalse(result["silence"])
            self.assertEqual(result["selected_intention"]["kind"], "self_correct")
            correction_job = engine.storage.job(result["next_job_id"]); assert correction_job
            correction = correction_job.request["decision"]["communicative_intent"]
            self.assertEqual(correction["decision_origin"], "self_perception")
            self.assertEqual(output_axis(correction, "self_correction"), 1.0)
            self.assertEqual(output_axis(correction, "initiative"), 1.0)
            self.assertEqual(correction["grounding"]["answer_basis"]["previous_spoken_text"], "Pourquoi est-ce que je devrais t'aider ?")

    def test_self_correction_depth_prevents_infinite_self_dialogue(self):
        candidates = DecisionEngine("horizon").self_perception_candidates(
            {"mismatch_score": 1.0},
            {"need_for_coherence": 1.0, "self_reflection": 1.0, "directness": 1.0},
            {"confusion": 1.0, "uncertainty": 1.0, "fatigue": 0.0, "inhibition": 0.0},
            correction_depth=1,
        )
        correction = next(item for item in candidates if item.kind == "self_correct")
        self.assertEqual(correction.utility, 0.0)

    def test_autonomous_state_can_make_contact_more_useful_than_silence(self):
        candidates = DecisionEngine("horizon").autonomous_candidates(
            {"initiative": 1.0, "self_reflection": 0.3},
            {"fatigue": 0.0, "inhibition": 0.0, "need_for_rest": 0.0, "motivation": 1.0,
             "social_need": 1.0, "loneliness": 1.0, "curiosity_activation": 0.6, "uncertainty": 0.1},
            has_interacted=True, contact_available=True, reflection_available=True,
        )
        self.assertEqual(candidates[0].kind, "initiate_contact")
        self.assertGreater(candidates[0].utility, next(item.utility for item in candidates if item.kind == "silence"))


if __name__ == "__main__":
    unittest.main()
