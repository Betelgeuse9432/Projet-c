from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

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


class StatelessDecodeContextTests(unittest.TestCase):
    def test_codec_adapter_never_injects_dialogue_history(self):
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
                 "visibility": "private", "event_id": 10**9, "text": "et donc ?"},
                NOW,
            )
            context = request["context"]
            self.assertNotIn("dialogue_context", context)
            self.assertNotIn("dialogue_context_role", context)
            self.assertNotIn("communication_style", context)
            self.assertEqual(context["sender_id"], "horizon")
            self.assertEqual(context["recipient_id"], "nora")


if __name__ == "__main__":
    unittest.main()
