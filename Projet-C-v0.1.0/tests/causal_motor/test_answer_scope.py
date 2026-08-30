from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from codec_protocol.parametric import axis
from tests.fixtures.legacy_harness import Config
from tests.fixtures.legacy_harness import build_engine

UTC = timezone.utc
START = datetime(2026, 8, 29, 18, 0, tzinfo=UTC)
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


class V077AnswerScopeTests(unittest.TestCase):
    def _exchange(self, engine, text: str, when: datetime):
        engine.receive_user_message(text, now=when)
        result = engine.run_mock_llm(when)
        self.assertTrue(result["outbound"], text)
        decisions = engine.storage.recent_communicative_decisions("horizon", limit=3)
        return result["outbound"][-1]["text"], decisions[-1]["communicative_intent"]

    def test_evaluation_is_native_and_not_internal_state(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            _, first = self._exchange(engine, "comment tu vas ?", START)
            self.assertIn("current_state", first["grounding"]["answer_basis"])
            text, second = self._exchange(engine, "et donc qu'est ce que tu en pense ?", START + timedelta(seconds=1))
            self.assertIn("evaluation_state", second["grounding"]["answer_basis"])
            self.assertEqual(second["speech_plan"]["act"], "answer")
            self.assertIn("grounding.answer_basis", second["speech_plan"]["answer_scope"]["authoritative_sources"])
            self.assertNotIn("current_state", second["grounding"]["answer_basis"])
            self.assertNotIn("Je suis plutôt calme", text)

    def test_interest_answer_basis_excludes_previous_assistant_state(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            self._exchange(engine, "comment tu vas ?", START)
            text, intent = self._exchange(engine, "est ce que tu est interessé par moi ?", START + timedelta(seconds=1))
            self.assertIn("relationship", intent["grounding"]["answer_basis"])
            self.assertEqual(intent["speech_plan"]["act"], "answer")
            basis = intent["grounding"]["answer_basis"]
            context = intent["grounding"]["context_only"]
            self.assertIn("current_tendencies", basis["relationship"])
            self.assertIn("recent_dialogue", context)
            self.assertNotIn("Je suis plutôt calme", text)

    def test_repetition_critique_advances_conversation(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            self._exchange(engine, "comment tu vas ?", START)
            self._exchange(engine, "est ce que tu est interessé par moi ?", START + timedelta(seconds=1))
            text, intent = self._exchange(engine, "je sais tu l'a deja dit", START + timedelta(seconds=2))
            self.assertGreater(intent["intent_vector"]["correct"], 0.2)
            self.assertTrue(intent["speech_plan"]["answer_scope"]["must_not_reuse_previous_answer_as_current_answer"])
            self.assertNotIn("Je suis plutôt calme", text)
            self.assertGreater(intent["intent_vector"]["acknowledge"], 0.0)

    def test_behavior_query_detects_self_repetition_if_present(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            # Injecte deux sorties identiques comme historique observable, puis pose la question.
            engine.storage.add_event("message_sent", "nora", {"actor_id": "horizon", "text": "Même réponse.", "channel_id": "private:horizon:nora", "visibility": "private"}, START)
            engine.storage.add_event("message_sent", "nora", {"actor_id": "horizon", "text": "Même réponse.", "channel_id": "private:horizon:nora", "visibility": "private"}, START + timedelta(milliseconds=10))
            text, intent = self._exchange(engine, "mais qu'est ce que tu fais ?", START + timedelta(seconds=1))
            self.assertIn("recent_behavior", intent["grounding"]["answer_basis"])
            self.assertNotIn("Je suis plutôt calme", text)

    def test_decoder_vector_contains_evaluation_axes(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            engine.receive_user_message("qu'est ce que tu en penses ?", now=START)
            job = engine.storage.jobs(("pending",))[0]
            reply = engine.run_mock_llm(START)
            decoded_events = [e for e in engine.storage.recent_events(limit=20) if e["kind"] == "message_decoded"]
            self.assertTrue(decoded_events)
            frame = decoded_events[-1]["payload"]["decoded"]
            self.assertGreater(axis(frame, "question_domain.evaluation"), 0.8)
            self.assertGreater(axis(frame, "intent.evaluation_relevance"), 0.8)
            self.assertEqual(len(frame["parametric"]["axes"]), 101)


if __name__ == "__main__":
    unittest.main()
