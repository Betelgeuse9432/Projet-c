from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from codec_protocol.output_intent import OUTPUT_INTENT_AXES, output_axis
from chat_cli.chat import LiveTerminal
from tests.fixtures.legacy_harness import Config
from tests.fixtures.legacy_harness import build_engine
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def build_test_engine(root: Path):
    cfg = root / "config.json"
    Config(
        database=str(root / "nora.db"),
        model_definition=str(ROOT / "shared/causal_model/model.json"),
        genesis=str(ROOT / "entities/nora/genesis.json"),
        llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
        capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
        llm_outgoing=str(root / "runtime/llm/nora/outgoing"),
        llm_incoming=str(root / "runtime/llm/nora/incoming"),
        llm_processed=str(root / "runtime/llm/nora/processed"),
    ).save(cfg)
    return build_engine(cfg, initialize=True, now=START)


def intention_for(engine, text: str):
    received = engine.receive_user_message(text, now=START)
    decode = engine.storage.job(received["llm_job_id"]); assert decode
    result = engine.process_llm_reply(
        synthetic_reply(decode, engine.interpreter.contracts.protocol_version), START
    )
    encode = engine.storage.job(result["next_job_id"]); assert encode
    return encode.request["decision"]["communicative_intent"]


class V081IntentAndTerminalTests(unittest.TestCase):
    def test_output_intention_carries_action_and_semantic_content(self):
        with TemporaryDirectory() as td:
            intent = intention_for(build_test_engine(Path(td)), "comment tu vas ?")
            self.assertEqual(len(OUTPUT_INTENT_AXES), 34)
            self.assertEqual(intent["parametric_intent"]["axes"], list(OUTPUT_INTENT_AXES))
            self.assertGreater(output_axis(intent, "answer"), 0.7)
            self.assertGreater(output_axis(intent, "content_internal_state"), 0.7)
            self.assertEqual(output_axis(intent, "disclose_state"), 1.0)
            self.assertGreater(output_axis(intent, "content_internal_state"), output_axis(intent, "social_contact"))

    def test_pure_greeting_remains_social_without_inventing_state_content(self):
        with TemporaryDirectory() as td:
            intent = intention_for(build_test_engine(Path(td)), "coucou")
            self.assertGreater(output_axis(intent, "social_contact"), 0.5)
            self.assertEqual(output_axis(intent, "content_internal_state"), 0.0)
            self.assertEqual(output_axis(intent, "disclose_state"), 0.0)

    def test_live_terminal_formats_multiline_messages_without_touching_input_semantics(self):
        terminal = LiveTerminal()
        message = {
            "sender_id": "nora",
            "channel_id": "private:horizon:nora",
            "content": "première ligne\ndeuxième ligne",
        }
        text = terminal._message_text(message, "private:horizon:nora")
        self.assertTrue(text.startswith("Nora > première ligne"))
        self.assertIn("deuxième ligne", text)

    def test_live_terminal_queue_is_non_printing_until_ui_drains_it(self):
        terminal = LiveTerminal()
        stream = io.StringIO()
        with redirect_stdout(stream):
            terminal.enqueue_message({"sender_id": "nora", "channel_id": "private:horizon:nora", "content": "salut"})
        self.assertEqual(stream.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
