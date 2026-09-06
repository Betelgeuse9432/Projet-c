from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.fixtures.legacy_harness import Config, build_engine
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class CausalDynamicsV3Tests(unittest.TestCase):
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
            llm_outgoing=str(root / "out"),
            llm_incoming=str(root / "in"),
            llm_processed=str(root / "done"),
        ).save(config)
        return tmp, build_engine(config, initialize=True, now=START)

    @staticmethod
    def process_decode_and_close_expression(engine, received, now):
        job = engine.storage.job(received["llm_job_id"])
        if job is None:
            raise AssertionError("job de décodage absent")
        processed = engine.process_llm_reply(
            synthetic_reply(job, engine.interpreter.contracts.protocol_version), now
        )
        # Ce test vise exclusivement la transition état/appraisal. L'encodage synthétique
        # répété serait correctement rejeté par les gardes anti-perroquet, ce qui brouillerait
        # la mesure d'habituation avec une responsabilité de la couche d'expression.
        next_job_id = processed.get("next_job_id")
        if next_job_id:
            engine.storage.reject_job(str(next_job_id), "fermeture contrôlée du probe de dynamique", now)
        return processed

    def test_repeated_question_damps_interest_and_eventually_reduces_it(self):
        tmp, engine = self.make_engine()
        try:
            interest_after = []
            interest_responses = []
            saturation_after = []
            for index in range(8):
                now = START + timedelta(minutes=2 * (index + 1))
                before = engine.state_engine.visible_snapshot("state")
                received = engine.receive_user_message("comment tu vas ?", now=now)
                self.assertTrue(received["llm_job_id"])
                first = self.process_decode_and_close_expression(engine, received, now)
                after = engine.state_engine.visible_snapshot("state")
                interest_after.append(float(after["interest"]))
                interest_responses.append(float(after["interest"]) - float(before["interest"]))
                saturation_after.append(float(after["repetition_saturation"]))
                self.assertIn("state_impulses", first)

            self.assertGreater(saturation_after[-1] - saturation_after[0], 0.10)
            self.assertGreater(interest_responses[0] - interest_responses[-1], 0.01)
            self.assertLess(interest_after[-1], interest_after[0] - 0.002)
        finally:
            tmp.cleanup()

    def test_social_deprivation_state_increases_autonomous_contact_utility(self):
        tmp, engine = self.make_engine()
        try:
            personality = engine.state_engine.visible_snapshot("personality")
            low = engine.state_engine.visible_snapshot("state")
            high = dict(low)
            high.update({
                "social_need": min(1.0, low["social_need"] + 0.20),
                "loneliness": min(1.0, low["loneliness"] + 0.16),
                "attachment_activation": min(1.0, low["attachment_activation"] + 0.08),
            })
            low_candidates = engine.decisions.autonomous_candidates(
                personality, low, has_interacted=True,
                contact_available=True, reflection_available=True,
            )
            high_candidates = engine.decisions.autonomous_candidates(
                personality, high, has_interacted=True,
                contact_available=True, reflection_available=True,
            )
            low_map = {item.kind: item.utility for item in low_candidates}
            high_map = {item.kind: item.utility for item in high_candidates}
            self.assertGreater(
                high_map["initiate_contact"] - low_map["initiate_contact"], 0.05
            )
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
