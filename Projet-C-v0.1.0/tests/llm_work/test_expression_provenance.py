from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import llm_work.worker as worker_module
from codec_protocol.guard import expression_violations
from codec_protocol.parametric import axis
from tests.fixtures.legacy_harness import Config
from tests.fixtures.legacy_harness import build_engine

UTC = timezone.utc
START = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


def nora_config(root: Path) -> Path:
    path = root / "config.json"
    Config(
        database=str(root / "data/nora.db"),
        model_definition=str(ROOT / "shared/causal_model/model.json"),
        genesis=str(ROOT / "entities/nora/genesis.json"),
        llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
        capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
        llm_outgoing=str(root / "runtime/llm/nora/outgoing"),
        llm_incoming=str(root / "runtime/llm/nora/incoming"),
        llm_processed=str(root / "runtime/llm/nora/processed"),
    ).save(path)
    return path



class V076ExpressionProvenanceTests(unittest.TestCase):
    def test_guard_diagnostic_with_emotion_check_does_not_nameerror(self):
        request = {"decision": {"communicative_intent": {"validation": {
            "forbid_ungrounded_user_emotion": True,
            "source_text": "bonjour",
        }}}}
        result = expression_violations(request, {"text": "Tu sembles frustré."})
        self.assertTrue(any("émotionnel" in item for item in result))

    def test_joke_request_is_core_decision_with_codec_creative_material(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            engine.receive_user_message("raconte moi une blague s'il te plait", now=START)
            result = engine.run_mock_llm(START)
            self.assertEqual(len(result["outbound"]), 1)
            decisions = engine.storage.recent_communicative_decisions("horizon", limit=3)
            intent = decisions[-1]["communicative_intent"]
            self.assertEqual(intent["intent_vector"]["creative"], 1.0)
            provenance = intent["expression_provenance"]
            self.assertEqual(provenance["decision_source"], "n_core")
            self.assertEqual(provenance["creative_material_source"], "language_codec")

    def test_output_origin_question_routes_to_recorded_provenance(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            engine.receive_user_message("raconte moi une blague s'il te plait", now=START)
            engine.run_mock_llm(START)
            later = START + timedelta(seconds=1)
            engine.receive_user_message("c'est toi ou le LLM qui a fait cette blague ?", now=later)
            result = engine.run_mock_llm(later)
            self.assertGreaterEqual(len(result["outbound"]), 1)
            decisions = engine.storage.recent_communicative_decisions("horizon", limit=2)
            basis = decisions[-1]["communicative_intent"]["grounding"]["answer_basis"]
            self.assertIn("output_origin", basis)

    def test_name_query_is_not_full_self_model(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            engine.receive_user_message("comment tu t'appelle ?", now=START)
            result = engine.run_mock_llm(START)
            self.assertEqual(result["outbound"][0]["text"], "[Simulation LLM] Je m'appelle Nora.")
            decisions = engine.storage.recent_communicative_decisions("horizon", limit=2)
            self.assertIn("identity", decisions[-1]["communicative_intent"]["grounding"]["answer_basis"])

    def test_interest_question_routes_relationship_and_can_verbalize(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            engine.receive_user_message("est ce que je t'interesse ?", now=START)
            result = engine.run_mock_llm(START)
            self.assertEqual(len(result["outbound"]), 1)
            decisions = engine.storage.recent_communicative_decisions("horizon", limit=2)
            intent = decisions[-1]["communicative_intent"]
            self.assertIn("relationship", intent["grounding"]["answer_basis"])
            self.assertIn("current_tendencies", intent["grounding"]["answer_basis"]["relationship"])


if __name__ == "__main__":
    unittest.main()
