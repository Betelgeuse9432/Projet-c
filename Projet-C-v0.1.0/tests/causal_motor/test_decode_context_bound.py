from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from codec_protocol.poste import request_from_job
from tests.fixtures.legacy_harness import Config
from tests.fixtures.legacy_harness import build_engine

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 8, 30, 16, 0, tzinfo=timezone.utc)


def config(root: Path) -> Path:
    path = root / "config.json"
    Config(
        database=str(root / "data/nora.db"), model_definition=str(ROOT / "shared/causal_model/model.json"),
        genesis=str(ROOT / "entities/nora/genesis.json"), llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
        capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
        llm_outgoing=str(root / "runtime/llm/nora/outgoing"), llm_incoming=str(root / "runtime/llm/nora/incoming"),
        llm_processed=str(root / "runtime/llm/nora/processed"), dialogue_context_limit=8,
    ).save(path)
    return path


class StatelessDecodeBoundaryTests(unittest.TestCase):
    def test_nora_may_snapshot_context_locally_but_llm_instruction_contains_only_current_utterance(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(config(Path(temporary)), initialize=True, now=NOW)
            channel = "private:horizon:nora"
            for index in range(12):
                engine.storage.add_event(
                    "message_received", "router",
                    {"envelope": {"sender_id": "horizon", "channel_id": channel,
                                  "content": f"ancien-{index}", "normalized_content": f"ancien-{index}",
                                  "created_at": NOW.isoformat(), "message_id": f"m{index}"}},
                    NOW,
                )
            request = engine.interpreter.prepare(
                "decode_message",
                {"event_type": "message_received", "actor_id": "horizon", "channel_id": channel,
                 "visibility": "private", "event_id": 10**9, "text": "et donc ?", "raw_text": "et donc ?"},
                NOW,
            )
            self.assertTrue(request["context"]["dialogue_context"])

            transported = request_from_job(request, causal_seq=1)

            self.assertNotIn("context", transported)
            self.assertNotIn("raw_text", transported["trigger"])
            self.assertIn("llm_instruction", transported)
            prompt = transported["llm_instruction"]["prompt"]
            self.assertIn("et donc ?", prompt)
            self.assertNotIn("ancien-", prompt)
            self.assertNotIn("ancien-", str(transported))


if __name__ == "__main__":
    unittest.main()
