from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fixtures.legacy_harness import Config
from tests.fixtures.legacy_harness import NEngine, build_engine
from tests.fixtures.synthetic_codec import synthetic_reply
from la_poste import Channel, MessageRouter
from tests.fixtures.legacy_harness import ProjectNRuntime


ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class MultiAgentFixture:
    def __init__(self):
        self.temporary = TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.router = MessageRouter(self.root / "data/router.db")
        self.runtime = ProjectNRuntime(self.router, human_id="horizon")
        self.nora = self._build("nora", "Nora", ROOT / "entities/nora/genesis.json")

        iris_genesis = json.loads((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"))
        iris_genesis["subject_id"] = "iris"
        iris_genesis["display_name"] = "Iris"
        iris_genesis_path = self.root / "agents/iris/genesis.json"
        iris_genesis_path.parent.mkdir(parents=True, exist_ok=True)
        iris_genesis_path.write_text(
            json.dumps(iris_genesis, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self.iris = self._build("iris", "Iris", iris_genesis_path)
        self.runtime.register_agent(self.nora)
        self.runtime.register_agent(self.iris)
        self.runtime.ensure_default_channels(START)

    def _build(self, subject_id: str, display_name: str, genesis: Path) -> NEngine:
        base = self.root / "agents" / subject_id
        config_path = base / "config.json"
        Config(
            subject_id=subject_id,
            display_name=display_name,
            interpreter_id=f"projet-n.{subject_id}.interpreter",
            human_id="horizon",
            router_database=str(self.root / "data/router.db"),
            database=str(base / f"{subject_id}.db"),
            model_definition=str(ROOT / "shared/causal_model/model.json"),
            genesis=str(genesis),
            llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
            capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
            llm_outgoing=str(base / "runtime/llm/outgoing"),
            llm_incoming=str(base / "runtime/llm/incoming"),
            llm_processed=str(base / "runtime/llm/processed"),
        ).save(config_path)
        return build_engine(config_path, initialize=True, now=START)

    def close(self):
        self.temporary.cleanup()


class MessagingArchitectureTests(unittest.TestCase):
    def setUp(self):
        self.fixture = MultiAgentFixture()
        self.runtime = self.fixture.runtime
        self.nora = self.fixture.nora
        self.iris = self.fixture.iris

    def tearDown(self):
        self.fixture.close()

    def test_nora_and_iris_are_two_instances_of_same_engine(self):
        self.assertIsInstance(self.nora, NEngine)
        self.assertIsInstance(self.iris, NEngine)
        self.assertIs(type(self.nora), type(self.iris))
        self.assertEqual(self.nora.config.subject_id, "nora")
        self.assertEqual(self.iris.config.subject_id, "iris")
        self.assertNotEqual(self.nora.storage.path, self.iris.storage.path)
        self.assertEqual(self.nora.model.fingerprint, self.iris.model.fingerprint)

    def test_private_iris_message_never_reaches_nora(self):
        result = self.runtime.publish_human(
            "Ceci est privé pour Iris.", channel_id="private:horizon:iris", now=START
        )
        envelope = result["envelope"]
        self.assertEqual(envelope["recipient_ids"], ["iris"])
        self.assertEqual(len(self.iris.storage.jobs()), 1)
        self.assertEqual(len(self.nora.storage.jobs()), 0)

        from la_poste import MessageEnvelope
        with self.assertRaises(PermissionError):
            self.nora.receive_message(MessageEnvelope.from_dict(envelope), now=START)

    def test_community_message_is_delivered_independently_to_all_agents(self):
        result = self.runtime.publish_human(
            "Bonjour tout le monde.", channel_id="community:main", now=START
        )
        envelope = result["envelope"]
        self.assertEqual(set(envelope["recipient_ids"]), {"nora", "iris"})
        self.assertEqual(len(self.nora.storage.jobs()), 1)
        self.assertEqual(len(self.iris.storage.jobs()), 1)
        nora_job = self.nora.storage.jobs()[0]
        iris_job = self.iris.storage.jobs()[0]
        self.assertEqual(nora_job.request["context"]["channel"], "community:main")
        self.assertEqual(iris_job.request["context"]["channel"], "community:main")
        self.assertEqual(nora_job.request["context"]["visibility"], "community")
        self.assertEqual(iris_job.request["context"]["visibility"], "community")

    def test_community_reply_is_routed_through_visible_channel(self):
        # Runtime avec Nora seule pour éviter volontairement toute boucle inter-agent en v0.7.
        router = MessageRouter(self.fixture.root / "data/router-nora-only.db")
        runtime = ProjectNRuntime(router, human_id="horizon")
        runtime.register_agent(self.nora)
        runtime.ensure_default_channels(START)
        runtime.publish_human("yo", channel_id="community:main", now=START)
        self.nora.run_mock_llm(START)
        routed = runtime.route_all_pending(START + timedelta(seconds=1))
        self.assertEqual(len(routed), 1)
        envelope = routed[0]["envelope"]
        self.assertEqual(envelope["sender_id"], "nora")
        self.assertEqual(envelope["channel_id"], "community:main")
        self.assertEqual(envelope["visibility"], "community")
        self.assertEqual(envelope["recipient_ids"], ["horizon"])
        history = router.history("community:main", principal_id="horizon")
        self.assertEqual([item.sender_id for item in history], ["horizon", "nora"])

    def test_private_memory_is_never_grounded_in_community(self):
        self.nora.storage.add_memory(
            "semantic", "secret banane privé", salience=1.0, valence=0.0,
            confidence=1.0, tags=["secret", "banane"], source_event_id=None, at=START,
            visibility="private", channel_id="private:horizon:nora", source_sender_id="horizon",
        )
        self.nora.storage.add_memory(
            "semantic", "banane publique communauté", salience=0.9, valence=0.0,
            confidence=1.0, tags=["banane"], source_event_id=None, at=START,
            visibility="community", channel_id="community:main", source_sender_id="horizon",
        )
        result = self.runtime.publish_human(
            "Quel souvenir as-tu au sujet de la banane ?", channel_id="community:main", now=START
        )
        job = self.nora.storage.jobs()[0]
        assert job is not None
        reply = synthetic_reply(job, self.nora.interpreter.contracts.protocol_version)
        # Force une requête mémoire claire, indépendamment de l'heuristique du faux codec.
        reply["output"]["speech_acts"] = [{"type": "question", "subtype": "", "target": "assistant"}]
        reply["output"]["primary_act"] = 0
        reply["output"]["questions"] = [{
            "type": "memory_query", "target": "assistant", "domain": "past_event",
            "aspect": "banane", "temporal_scope": "unspecified", "answer_form": "open",
            "filters": ["banane"],
        }]
        reply["output"]["topics"] = ["banane"]
        processed = self.nora.process_llm_reply(reply, START)
        encode_job = self.nora.storage.job(processed["next_job_id"])
        assert encode_job is not None
        intent = encode_job.request["decision"]["communicative_intent"]
        grounded = intent["grounding"]["answer_basis"]["memory"]["persistent_memories"]
        contents = [item["content"] for item in grounded]
        self.assertTrue(any("publique" in item for item in contents))
        self.assertFalse(any("privé" in item for item in contents))

    def test_reply_to_cannot_cross_channels(self):
        private = self.runtime.router.publish(
            sender_id="horizon", channel_id="private:horizon:nora",
            content="privé", at=START,
        )
        with self.assertRaises(PermissionError):
            self.runtime.router.publish(
                sender_id="horizon", channel_id="community:main",
                content="réponse déplacée", at=START, reply_to=private.message_id,
            )


if __name__ == "__main__":
    unittest.main()
