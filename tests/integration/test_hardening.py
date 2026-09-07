from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from llm_work.config import EngineConfig, SourceConfig
from llm_work.prompts import build_prompt
from tests.fixtures.legacy_harness import Config
from causal_motor.definitions import ModelDefinition
from tests.fixtures.legacy_harness import build_engine
from tests.fixtures.synthetic_codec import synthetic_reply
from la_poste import Channel, MessageRouter
from tests.fixtures.legacy_harness import ProjectNRuntime, build_runtime
from causal_motor.storage import Storage

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def config_for(root: Path, subject: str = "nora", genesis: Path | None = None, db: Path | None = None) -> Path:
    cfg = root / f"{subject}.json"
    genesis = genesis or ROOT / "entities/nora/genesis.json"
    Config(
        subject_id=subject,
        display_name=subject.capitalize(),
        interpreter_id=f"projet-n.{subject}.interpreter",
        human_id="horizon",
        router_database=str(root / "router.db"),
        database=str(db or (root / f"{subject}.db")),
        model_definition=str(ROOT / "shared/causal_model/model.json"),
        genesis=str(genesis),
        llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
        capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
        llm_outgoing=str(root / "llm" / subject / "out"),
        llm_incoming=str(root / "llm" / subject / "in"),
        llm_processed=str(root / "llm" / subject / "processed"),
    ).save(cfg)
    return cfg


class HardeningTests(unittest.TestCase):
    def test_inbound_delivery_is_exactly_once(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            engine = build_engine(config_for(root), initialize=True, now=START)
            runtime = ProjectNRuntime(engine.router)
            runtime.register_agent(engine)
            runtime.ensure_default_channels(START)
            envelope = runtime.router.publish(
                sender_id="horizon", channel_id="private:horizon:nora", content="yo", at=START, reset_hops=True
            )
            first = engine.receive_message(envelope, now=START)
            revision = engine.storage.state_revision()
            second = engine.receive_message(envelope, now=START)
            self.assertTrue(second["idempotent_replay"])
            self.assertEqual(first["llm_job_id"], second["llm_job_id"])
            self.assertEqual(engine.storage.state_revision(), revision)
            self.assertEqual(len(engine.storage.jobs()), 1)
            self.assertEqual(len(engine.storage.recent_events_by_kind("message_received", limit=10)), 1)

    def test_llm_application_rolls_back_on_crash_and_replays_once(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            engine = build_engine(config_for(root), initialize=True, now=START)
            job_id = engine.receive_user_message("yo", now=START)["llm_job_id"]
            job = engine.storage.job(job_id)
            reply = synthetic_reply(job, engine.interpreter.contracts.protocol_version)
            before_revision = engine.storage.state_revision()
            original = engine.storage.complete_job
            engine.storage.complete_job = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash"))
            try:
                with self.assertRaises(RuntimeError):
                    engine.process_llm_reply(reply, START)
            finally:
                engine.storage.complete_job = original
            self.assertEqual(engine.storage.state_revision(), before_revision)
            self.assertEqual(len(engine.storage.recent_events_by_kind("message_decoded", limit=10)), 0)
            self.assertEqual(engine.storage.job(job_id).status, "pending")
            result = engine.process_llm_reply(reply, START)
            revision = engine.storage.state_revision()
            replay = engine.process_llm_reply(reply, START)
            self.assertTrue(replay["idempotent_replay"])
            self.assertEqual(result["next_job_id"], replay["next_job_id"])
            self.assertEqual(engine.storage.state_revision(), revision)
            self.assertEqual(len(engine.storage.recent_events_by_kind("message_decoded", limit=10)), 1)

    def test_wrong_database_identity_is_fatal(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            shared = root / "shared.db"
            build_engine(config_for(root, db=shared), initialize=True, now=START)
            genesis = json.loads((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"))
            genesis["subject_id"] = "iris"
            genesis["display_name"] = "Iris"
            gp = root / "iris-genesis.json"
            gp.write_text(json.dumps(genesis), encoding="utf-8")
            iris = config_for(root, "iris", gp, shared)
            with self.assertRaisesRegex(ValueError, "Identité incohérente"):
                build_engine(iris, initialize=False, now=START)

    def test_outbox_network_publish_is_idempotent_after_crash(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            engine = build_engine(config_for(root), initialize=True, now=START)
            runtime = ProjectNRuntime(engine.router)
            runtime.register_agent(engine)
            runtime.ensure_default_channels(START)
            runtime.publish_human("yo", channel_id="private:horizon:nora", now=START)
            engine.run_mock_llm(START)
            local = engine.storage.outbound_messages(undelivered_only=True)[0]
            # Simule crash juste après publication routeur, avant marquage local delivered.
            runtime.router.publish(
                sender_id="nora", channel_id="private:horizon:nora", content=local["text"], at=START,
                reply_to=local["reply_to_message_id"], message_id=local["message_id"],
            )
            runtime.route_all_pending(START + timedelta(seconds=1))
            history = runtime.router.history("private:horizon:nora", principal_id="horizon")
            ids = [item.message_id for item in history]
            self.assertEqual(ids.count(local["message_id"]), 1)
            self.assertIsNotNone(engine.storage.outbound_message(local["message_id"])["delivered_at"])

    def test_community_membership_is_additive_across_runtimes(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            router1 = MessageRouter(root / "router.db")
            router2 = MessageRouter(root / "router.db")
            router1.register_channel(Channel("community:main", "community", "community", ("horizon", "nora")), START)
            router2.register_channel(Channel("community:main", "community", "community", ("horizon", "iris")), START)
            self.assertEqual(set(router1.channel("community:main").members), {"horizon", "nora", "iris"})

    def test_mailbox_collision_is_rejected(self):
        cfg = EngineConfig(sources=[
            SourceConfig("Nora", "nora", "a", "runtime/shared/out", "runtime/shared/in-nora"),
            SourceConfig("Iris", "iris", "b", "runtime/shared/out", "runtime/shared/in-iris"),
        ])
        with self.assertRaisesRegex(ValueError, "mailbox partagé"):
            cfg.validate()

    def test_prompt_contract_has_no_ghost_playfulness_and_uses_encode_recipient(self):
        request = {
            "task": "encode_message", "subject_id": "nora",
            "context": {"agent_display_name": "Nora", "sender_id": "nora", "recipient_id": "horizon"},
            "trigger": {}, "decision": {}, "constraints": {},
        }
        system, prompt = build_prompt(request)
        self.assertNotIn("playfulness :", prompt)
        self.assertIn("horizon", prompt.casefold())
        self.assertNotIn("N'attribue pas à Nora une émotion", prompt)
        self.assertIn("N'attribue pas à horizon une émotion", prompt)

    def test_expectation_respects_not_before_and_resolves_only_one(self):
        with TemporaryDirectory() as td:
            storage = Storage(Path(td) / "db.sqlite")
            model = ModelDefinition.load(ROOT / "shared/causal_model/model.json")
            genesis = json.loads((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"))
            storage.bootstrap(model, genesis, START)
            for i in range(2):
                storage.create_expectation(
                    "message_received", "horizon", f"e{i}", 0.5, START,
                    START + timedelta(minutes=5), START + timedelta(hours=1),
                    source_message_id=f"m{i}", thread_id="t",
                )
            self.assertEqual(storage.resolve_expectations("message_received", "horizon", START), [])
            resolved = storage.resolve_expectations(
                "message_received", "horizon", START + timedelta(minutes=6), thread_id="t"
            )
            self.assertEqual(len(resolved), 1)
            self.assertEqual(len(storage.pending_expectations()), 1)

    def test_strict_additive_migration_rejects_changed_existing_definition(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            old_model = ModelDefinition.load(ROOT / "shared/causal_model/history/model-0.1.0.json")
            current_raw = json.loads((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"))
            old_genesis = dict(current_raw)
            old_genesis["initial_values"] = {
                key: value for key, value in current_raw["initial_values"].items() if key in old_model.variables
            }
            storage = Storage(root / "db.sqlite")
            storage.bootstrap(old_model, old_genesis, START)
            raw = json.loads((ROOT / "shared/causal_model/model.json").read_text(encoding="utf-8"))
            # Modifie une variable existante : ce n'est plus additif.
            old_id = next(iter(old_model.variables))
            for variable in raw["variables"]:
                if variable["id"] == old_id:
                    variable["plasticity"] = min(1.0, float(variable["plasticity"]) + 0.01)
                    break
            altered_path = root / "altered.json"
            altered_path.write_text(json.dumps(raw), encoding="utf-8")
            altered = ModelDefinition.load(altered_path)
            with self.assertRaisesRegex(ValueError, "définition modifiée"):
                storage.migrate_additive_model(
                    altered, old_genesis | {"initial_values": current_raw["initial_values"]}, START,
                    allowed_from={"0.1.0"}, previous_model=old_model,
                )

    def test_router_history_requires_membership(self):
        with TemporaryDirectory() as td:
            router = MessageRouter(Path(td) / "router.db")
            router.register_channel(Channel("private:horizon:nora", "private", "private", ("horizon", "nora")), START)
            router.publish(sender_id="horizon", channel_id="private:horizon:nora", content="secret", at=START, reset_hops=True)
            with self.assertRaises(PermissionError):
                router.history("private:horizon:nora", principal_id="iris")

    def test_project_registry_loads_multiple_agents(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            nora_cfg = config_for(root / "nora")
            # Une seule instance suffit ici à vérifier le chemin ProjectConfig ; la seconde serait un doublon d'identité.
            project = root / "project.json"
            project.write_text(json.dumps({"agents": [{"config": str(nora_cfg), "active": True}]}), encoding="utf-8")
            runtime = build_runtime(project, initialize=True, now=START)
            self.assertIn("nora", runtime.agents)

    def test_router_hop_budget_stops_agent_ping_pong(self):
        with TemporaryDirectory() as td:
            router = MessageRouter(Path(td) / "router.db")
            router.register_channel(Channel("community:main", "community", "community", ("horizon", "nora", "iris")), START)
            parent = router.publish(sender_id="horizon", channel_id="community:main", content="start", at=START, reset_hops=True)
            current = parent
            for index in range(8):
                sender = "nora" if index % 2 == 0 else "iris"
                current = router.publish(
                    sender_id=sender, channel_id="community:main", content=f"m{index}", at=START,
                    reply_to=current.message_id,
                )
            with self.assertRaisesRegex(RuntimeError, "anti-boucle"):
                router.publish(
                    sender_id="nora", channel_id="community:main", content="too much", at=START,
                    reply_to=current.message_id,
                )

    def test_partial_community_retry_only_redelivers_failed_recipient(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            nora = build_engine(config_for(root / "nora", "nora"), initialize=True, now=START)
            genesis = json.loads((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"))
            genesis["subject_id"] = "iris"
            genesis["display_name"] = "Iris"
            gp = root / "iris-genesis.json"
            gp.write_text(json.dumps(genesis), encoding="utf-8")
            iris = build_engine(config_for(root / "iris", "iris", gp), initialize=True, now=START)
            runtime = ProjectNRuntime(nora.router)
            runtime.register_agent(nora)
            runtime.register_agent(iris)
            runtime.ensure_default_channels(START)
            original = iris.receive_message
            iris.receive_message = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("temporary"))
            first = runtime.publish_human("salut tout le monde", channel_id="community:main", now=START)
            iris.receive_message = original
            self.assertEqual({d["recipient_id"]: d["status"] for d in first["agent_deliveries"]}, {"iris": "failed", "nora": "delivered"})
            nora_revision = nora.storage.state_revision()
            retried = runtime.route_all_pending(START + timedelta(seconds=1))
            self.assertTrue(any(any(d.get("recipient_id") == "iris" and d.get("status") == "delivered" for d in item.get("agent_deliveries", [])) for item in retried))
            self.assertEqual(nora.storage.state_revision(), nora_revision)
            envelope = runtime.router.history("community:main", principal_id="horizon")[-1]
            self.assertEqual(runtime.router.pending_recipients(envelope.message_id), [])

    def test_forged_or_mutated_envelope_is_rejected_before_cognition(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            engine = build_engine(config_for(root), initialize=True, now=START)
            runtime = ProjectNRuntime(engine.router)
            runtime.register_agent(engine)
            runtime.ensure_default_channels(START)
            valid = runtime.router.publish(sender_id="horizon", channel_id="private:horizon:nora", content="yo", at=START, reset_hops=True)
            from la_poste import MessageEnvelope
            forged = MessageEnvelope(**{**valid.to_dict(), "recipient_ids": valid.recipient_ids, "content": "message modifié"})
            before = engine.storage.state_revision()
            with self.assertRaises(PermissionError):
                engine.receive_message(forged, now=START)
            self.assertEqual(engine.storage.state_revision(), before)

    def test_mock_llm_covers_desire_relationship_and_goals_end_to_end(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            engine = build_engine(config_for(root), initialize=True, now=START)
            cases = {
                "tu me connais ?": "relationship",
                "tu as des objectifs ?": "active_goals",
                "tu as envie de pouvoir créer des fichiers ?": "desire_state",
            }
            for index, (text, expected_source) in enumerate(cases.items()):
                when = START + timedelta(seconds=index)
                engine.receive_user_message(text, now=when)
                engine.run_mock_llm(when)
                decisions = engine.storage.recent_communicative_decisions("horizon", limit=2)
                self.assertTrue(decisions, text)
                basis = decisions[-1]["communicative_intent"]["grounding"]["answer_basis"]
                self.assertIn(expected_source, basis, text)
                for item in engine.storage.outbound_messages(undelivered_only=True):
                    engine.storage.deliver_outbound(str(item["message_id"]), when)

    def test_config_rejects_invalid_numeric_bounds(self):
        invalid = [
            Config(maximum_elapsed_hours=0),
            Config(initiative_cooldown_seconds=-1),
            Config(expectation_default_min_seconds=-1),
            Config(expectation_default_min_seconds=10, expectation_default_max_seconds=10),
            Config(snapshot_memory_limit=-1),
        ]
        for cfg in invalid:
            with self.assertRaises(ValueError):
                cfg.validate()

    def test_legacy_receive_user_message_leaves_router_delivery_completed(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            engine = build_engine(config_for(root), initialize=True, now=START)
            result = engine.receive_user_message("yo", now=START)
            self.assertEqual(engine.router.pending_recipients(result["message_id"]), [])


    def test_project_registry_builds_two_real_instances_with_shared_router(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            shared_router = root / "router.db"
            nora_cfg = config_for(root / "nora", "nora")
            nora_raw = json.loads(nora_cfg.read_text(encoding="utf-8"))
            nora_raw["router_database"] = str(shared_router)
            nora_cfg.write_text(json.dumps(nora_raw), encoding="utf-8")

            genesis = json.loads((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"))
            genesis["subject_id"] = "iris"
            genesis["display_name"] = "Iris"
            gp = root / "iris-genesis.json"
            gp.write_text(json.dumps(genesis), encoding="utf-8")
            iris_cfg = config_for(root / "iris", "iris", gp)
            iris_raw = json.loads(iris_cfg.read_text(encoding="utf-8"))
            iris_raw["router_database"] = str(shared_router)
            iris_cfg.write_text(json.dumps(iris_raw), encoding="utf-8")

            project = root / "project.json"
            project.write_text(json.dumps({"agents": [
                {"config": str(nora_cfg), "active": True},
                {"config": str(iris_cfg), "active": True},
            ]}), encoding="utf-8")
            runtime = build_runtime(project, initialize=True, now=START)
            self.assertEqual(set(runtime.agents), {"nora", "iris"})
            self.assertEqual(set(runtime.router.channel("community:main").members), {"horizon", "nora", "iris"})
            self.assertNotEqual(
                runtime.agents["nora"].mailbox.outgoing.resolve(),
                runtime.agents["iris"].mailbox.outgoing.resolve(),
            )

    def test_two_router_objects_publish_same_stable_id_idempotently(self):
        import threading
        with TemporaryDirectory() as td:
            path = Path(td) / "router.db"
            r1 = MessageRouter(path)
            r2 = MessageRouter(path)
            r1.register_channel(Channel("private:horizon:nora", "private", "private", ("horizon", "nora")), START)
            barrier = threading.Barrier(2)
            results = []
            errors = []
            def worker(router):
                try:
                    barrier.wait()
                    results.append(router.publish(
                        sender_id="horizon", channel_id="private:horizon:nora",
                        content="yo", at=START, message_id="msg_stable", reset_hops=True,
                    ))
                except Exception as exc:
                    errors.append(exc)
            threads = [threading.Thread(target=worker, args=(r,)) for r in (r1, r2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
            self.assertEqual({item.message_id for item in results}, {"msg_stable"})
            self.assertEqual(len(r1.history("private:horizon:nora", principal_id="horizon")), 1)



if __name__ == "__main__":
    unittest.main()
