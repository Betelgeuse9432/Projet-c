from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.fixtures.legacy_harness import Config, build_engine
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _goal_progress(engine, goal_id: str) -> float:
    for goal in engine.storage.active_goals():
        if str(goal.get("goal_id")) == goal_id:
            return float(goal.get("progress", 0.0))
    return 0.0


def _warm(output):
    output.setdefault("pragmatics", {}).update({
        "hostility": 0.0,
        "warmth": 0.95,
        "intensity": 0.40,
        "politeness": 0.95,
        "provocation": 0.0,
    })


def _hostile(output):
    output.setdefault("pragmatics", {}).update({
        "hostility": 0.95,
        "warmth": 0.02,
        "intensity": 0.92,
        "provocation": 0.90,
        "uncertainty": 0.08,
    })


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
        return tmp, config, build_engine(config, initialize=True, now=START)

    @staticmethod
    def process_decode(engine, received, now, *, mutator=None, close_expression=True):
        job = engine.storage.job(received["llm_job_id"])
        if job is None:
            raise AssertionError("job de décodage absent")
        reply = synthetic_reply(job, engine.interpreter.contracts.protocol_version)
        if mutator is not None:
            mutator(reply["output"])
        processed = engine.process_llm_reply(reply, now)
        next_job_id = processed.get("next_job_id")
        if close_expression and next_job_id:
            engine.storage.reject_job(
                str(next_job_id), "fermeture contrôlée du probe de dynamique", now
            )
        return processed

    @classmethod
    def send_probe(cls, engine, text, now, *, mutator=None, close_expression=True):
        received = engine.receive_user_message(text, now=now)
        if not received.get("llm_job_id"):
            raise AssertionError("stimulus sans job de décodage")
        return cls.process_decode(
            engine, received, now, mutator=mutator, close_expression=close_expression
        )

    def test_repeated_question_damps_interest_and_eventually_reduces_it(self):
        tmp, _, engine = self.make_engine()
        try:
            interest_after = []
            interest_responses = []
            saturation_after = []
            for index in range(8):
                now = START + timedelta(minutes=2 * (index + 1))
                before = engine.state_engine.visible_snapshot("state")
                first = self.send_probe(engine, "comment tu vas ?", now)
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
        tmp, _, engine = self.make_engine()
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

    def test_elapsed_isolation_increases_social_contact_drives(self):
        tmp_short, _, short = self.make_engine()
        tmp_long, _, long = self.make_engine()
        try:
            at = START + timedelta(minutes=1)
            self.send_probe(short, "bonjour Nora", at)
            self.send_probe(long, "bonjour Nora", at)
            short.tick(at + timedelta(hours=1), allow_action=False)
            long.tick(at + timedelta(hours=48), allow_action=False)
            low_state = short.state_engine.visible_snapshot("state")
            high_state = long.state_engine.visible_snapshot("state")
            self.assertGreater(high_state["social_need"] - low_state["social_need"], 0.015)
            self.assertGreater(high_state["loneliness"] - low_state["loneliness"], 0.008)

            low_candidates = short.decisions.autonomous_candidates(
                short.state_engine.visible_snapshot("personality"), low_state,
                has_interacted=True, contact_available=True, reflection_available=True,
            )
            high_candidates = long.decisions.autonomous_candidates(
                long.state_engine.visible_snapshot("personality"), high_state,
                has_interacted=True, contact_available=True, reflection_available=True,
            )
            low_contact = next(item for item in low_candidates if item.kind == "initiate_contact")
            high_contact = next(item for item in high_candidates if item.kind == "initiate_contact")
            low_drives = low_contact.payload["drives"]
            high_drives = high_contact.payload["drives"]

            self.assertGreater(high_drives["social"] - low_drives["social"], 0.01)
            self.assertGreater(high_drives["loneliness"] - low_drives["loneliness"], 0.005)
            self.assertGreater(
                (high_drives["social"] + high_drives["loneliness"])
                - (low_drives["social"] + low_drives["loneliness"]),
                0.015,
            )
        finally:
            tmp_short.cleanup()
            tmp_long.cleanup()

    def test_relationship_goal_progress_is_signed_by_experience(self):
        tmp_w, _, warm = self.make_engine()
        tmp_h, _, hostile = self.make_engine()
        try:
            before_w = _goal_progress(warm, "relationship_horizon")
            before_h = _goal_progress(hostile, "relationship_horizon")
            at = START + timedelta(minutes=2)
            self.send_probe(warm, "merci Nora, on construit ça ensemble", at, mutator=_warm)
            self.send_probe(hostile, "tu te moques de moi ?", at, mutator=_hostile)
            delta_w = _goal_progress(warm, "relationship_horizon") - before_w
            delta_h = _goal_progress(hostile, "relationship_horizon") - before_h
            self.assertGreater(delta_w, 0.0)
            self.assertLess(delta_h, 0.0)
            self.assertGreater(delta_w - delta_h, 0.0002)
        finally:
            tmp_w.cleanup()
            tmp_h.cleanup()

    def test_consolidation_direction_depends_on_accumulated_experience(self):
        tmp_w, _, warm = self.make_engine()
        tmp_h, _, hostile = self.make_engine()
        try:
            before_w = warm.state_engine.visible_snapshot("personality")
            before_h = hostile.state_engine.visible_snapshot("personality")
            for index in range(4):
                at = START + timedelta(minutes=5 * (index + 1))
                self.send_probe(warm, "merci Nora, on avance bien ensemble", at, mutator=_warm)
                self.send_probe(hostile, "tu te moques encore de moi ?", at, mutator=_hostile)
            tick_at = START + timedelta(days=1, hours=1)
            cw = warm.tick(tick_at, allow_action=False)["consolidation"]
            ch = hostile.tick(tick_at, allow_action=False)["consolidation"]
            after_w = warm.state_engine.visible_snapshot("personality")
            after_h = hostile.state_engine.visible_snapshot("personality")
            warm_delta = after_w["warmth"] - before_w["warmth"]
            hostile_delta = after_h["warmth"] - before_h["warmth"]
            trust_warm = after_w["trust_propensity"] - before_w["trust_propensity"]
            trust_hostile = after_h["trust_propensity"] - before_h["trust_propensity"]
            self.assertGreaterEqual(int(cw["consumed"]), 4)
            self.assertGreaterEqual(int(ch["consumed"]), 4)
            self.assertGreater(warm_delta, 0.0)
            self.assertLess(hostile_delta, 0.0)
            self.assertGreater(warm_delta - hostile_delta, 0.0005)
            self.assertGreater(trust_warm - trust_hostile, 0.00025)
        finally:
            tmp_w.cleanup()
            tmp_h.cleanup()

    def test_persistent_memory_reenters_grounding_after_restart(self):
        tmp, config, engine = self.make_engine()
        try:
            marker = "repere-orion-314159"
            self.send_probe(
                engine,
                f"Nora, retiens que le code du projet C est {marker}.",
                START + timedelta(minutes=2),
            )
            self.assertGreaterEqual(len(engine.storage.list_memories()), 1)
            rebuilt = build_engine(config, initialize=False, now=START + timedelta(hours=2))
            processed = self.send_probe(
                rebuilt,
                f"Nora, tu te souviens du code {marker} que je t'ai demandé de retenir ?",
                START + timedelta(hours=2),
                close_expression=False,
            )
            next_job_id = processed.get("next_job_id")
            self.assertTrue(next_job_id)
            encode_job = rebuilt.storage.job(str(next_job_id))
            self.assertIsNotNone(encode_job)
            intent = encode_job.request["decision"]["communicative_intent"]
            basis = intent.get("grounding", {}).get("answer_basis", {})
            serialized = json.dumps(basis, ensure_ascii=False).casefold()
            self.assertIn(marker, serialized)
            rebuilt.storage.reject_job(str(next_job_id), "fin du probe mémoire", START + timedelta(hours=2))
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
