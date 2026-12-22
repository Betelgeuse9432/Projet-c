from __future__ import annotations

import ast
import json
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from chat_ui.gateway import ChatGateway
from la_poste import EventMessageRouter, PosteEventBroker, PosteEventPublisher, PosteEventSubscription
from llm_work.config import EngineConfig
from llm_work.ollama import GenerationResult
from llm_work.poste_processor import PosteCodecProcessor
from llm_work.service import EventDrivenLLMService
from project_runtime import build_runtime
from project_runtime.entity_service import EntityHost
from tests.llm_work.test_llm_engine import decoded


ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
ARBITRARY_IDS = ("alpha_7", "beta_42", "gamma_x")


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _make_project(root: Path, entity_ids=ARBITRARY_IDS) -> Path:
    entity_template = json.loads((ROOT / "entities/nora/entity.json").read_text(encoding="utf-8"))
    genesis_template = json.loads((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"))

    entries = []
    for entity_id in entity_ids:
        entity = deepcopy(entity_template)
        entity["entity_id"] = entity_id
        entity["display_name"] = entity_id.upper()
        entity["primary_contact_id"] = "tester"
        entity["interpreter_id"] = f"project-c.{entity_id}.interpreter"
        entity["genesis"] = "genesis.json"
        entity["database"] = "data/entity.db"

        genesis = deepcopy(genesis_template)
        genesis["subject_id"] = entity_id
        genesis["display_name"] = entity_id.upper()
        genesis["relationships"] = []
        genesis["goals"] = [g for g in genesis["goals"] if g["goal_id"] != "relationship_horizon"]

        _write(root / f"entities/{entity_id}/entity.json", entity)
        _write(root / f"entities/{entity_id}/genesis.json", genesis)
        entries.append({
            "entity_id": entity_id,
            "config": f"entities/{entity_id}/entity.json",
            "active": True,
        })

    _write(root / "config/causal_motor.json", {
        "model_definition": str((ROOT / "shared/causal_model/model.json").resolve()),
        "model_history_directory": str((ROOT / "shared/causal_model/history").resolve()),
        "capabilities_definition": str((ROOT / "shared/capabilities/capabilities.json").resolve()),
        "llm_contracts": str((ROOT / "shared/contracts/llm_tasks.json").resolve()),
    })
    _write(root / "config/la_poste.json", {
        "router_database": "../runtime/la_poste/router.db",
        "community_channel_id": "community:main",
        "event_host": "127.0.0.1",
        "event_port": 8770,
        "content_processors": {},
    })
    _write(root / "config/llm_work.json", {
        "engine_id": "project-c.contract-test-llm",
        "ollama_url": "http://127.0.0.1:11434",
        "model": "qwen3:8b",
        "poll_seconds": 0.5,
        "request_timeout_seconds": 180.0,
        "keep_alive": "10m",
        "context_tokens": 16384,
        "max_prompt_characters": 80000,
        "errors_directory": "../runtime/llm_work/errors",
        "project_registry": "../project.json",
        "max_jobs_per_cycle": 8,
        "max_attempts_per_job": 5,
        "claim_stale_seconds": 900,
    })
    _write(root / "config/chat_cli.json", {
        "principal_id": "tester",
        "default_entity_id": entity_ids[0],
        "default_mode": "private",
        "timeout_seconds": 30.0,
        "poll_seconds": 0.05,
    })
    _write(root / "project.json", {
        "schema_version": "1.0",
        "project_id": "instance-agnostic-contract",
        "version": "0.2.0",
        "legacy_source_version": "contract-test",
        "principals": [{"id": "tester", "display_name": "Tester", "kind": "human"}],
        "entities": entries,
        "services": {
            "causal_motor": "config/causal_motor.json",
            "la_poste": "config/la_poste.json",
            "llm_work": "config/llm_work.json",
        },
        "interfaces": {"chat_cli": "config/chat_cli.json"},
    })
    return root / "project.json"


def _set_event_endpoint(root: Path, host: str, port: int) -> None:
    path = root / "config/la_poste.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["event_host"] = host
    raw["event_port"] = port
    _write(path, raw)


class IdentityAwareLanguageClient:
    """Fake LLM qui tire l'identité uniquement des données du job courant."""

    def __init__(self) -> None:
        self.tasks: list[tuple[str, str]] = []

    @staticmethod
    def _payload(prompt: str) -> dict:
        return json.loads(prompt.rsplit("\n", 1)[-1])

    def generate(self, *, task, system, prompt, schema, temperature):
        payload = self._payload(prompt)
        if task == "decode_message":
            recipient = str(payload["recipient_id"])
            output = decoded(str(payload["utterance"]))
            for speech_act in output.get("speech_acts", []):
                speech_act["target"] = recipient
            self.tasks.append((task, recipient))
        elif task == "encode_message":
            entity_id = str(payload["entity_id"])
            output = {"text": f"Réponse générique de {entity_id}."}
            self.tasks.append((task, entity_id))
        else:
            raise AssertionError(f"Tâche LLM inattendue : {task}")
        return GenerationResult(output, "fake:identity-agnostic", 1, 1, 1)


def _wait_until(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def _wait_for_sender(gateway: ChatGateway, subscriber, sender_id: str, channel_id: str, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        event = gateway.wait_event(subscriber, timeout=min(0.25, max(0.01, deadline - time.monotonic())))
        if event is None:
            continue
        if event.get("type") == "error":
            raise AssertionError(event.get("payload"))
        if event.get("type") != "message":
            continue
        payload = event["payload"]
        if payload.get("sender_id") == sender_id and payload.get("channel_id") == channel_id:
            return payload
    return None


def _pending_snapshot(router, recipient_id: str) -> list[dict]:
    """État persistant minimal pour localiser un réveil/traitement perdu sans modifier le flux."""
    return [
        {
            "message_id": envelope.message_id,
            "sender_id": envelope.sender_id,
            "content_type": envelope.content_type,
            "pending_recipients": router.pending_recipients(envelope.message_id),
        }
        for envelope in router.pending_messages({recipient_id})
    ]


def test_runtime_registry_and_llm_sources_accept_three_arbitrary_instance_names():
    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        runtime = build_runtime(project, initialize=True, now=START)

        assert set(runtime.entities) == set(ARBITRARY_IDS)
        assert len({item.engine.storage.path.resolve() for item in runtime.entities.values()}) == 3
        assert len({item.codec_bridge.root.resolve() for item in runtime.entities.values()}) == 3
        assert len({type(item.engine) for item in runtime.entities.values()}) == 1

        llm_config = EngineConfig.load(root / "config/llm_work.json")
        assert {source.subject_id for source in llm_config.sources} == set(ARBITRARY_IDS)
        assert {source.interpreter_id for source in llm_config.sources} == {
            f"project-c.{entity_id}.interpreter" for entity_id in ARBITRARY_IDS
        }
        assert len({Path(source.outgoing).resolve() for source in llm_config.sources}) == 3
        assert len({Path(source.incoming).resolve() for source in llm_config.sources}) == 3


def test_private_and_community_routing_depend_on_registry_not_instance_names():
    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        runtime = build_runtime(project, initialize=True, now=START)

        target = ARBITRARY_IDS[1]
        private = runtime.publish_principal(
            "tester",
            "message privé arbitraire",
            channel_id=f"private:tester:{target}",
            now=START,
        )
        assert private["envelope"]["recipient_ids"] == [target]
        assert len(runtime.entities[target].engine.storage.jobs()) == 1
        assert all(
            len(runtime.entities[other].engine.storage.jobs()) == 0
            for other in ARBITRARY_IDS if other != target
        )

    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        runtime = build_runtime(project, initialize=True, now=START)
        community = runtime.publish_principal(
            "tester",
            "message communautaire arbitraire",
            channel_id="community:main",
            now=START,
        )
        assert set(community["envelope"]["recipient_ids"]) == set(ARBITRARY_IDS)
        assert all(len(runtime.entities[entity_id].engine.storage.jobs()) == 1 for entity_id in ARBITRARY_IDS)


def test_event_wake_targets_middle_arbitrary_instance_before_llm_work():
    """Isole la frontière chat/La Poste -> entité avant d'impliquer llm_work."""
    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        now = datetime.now(UTC)
        initialized = build_runtime(project, initialize=True, now=now)

        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        event_host, event_port = broker.address
        _set_event_endpoint(root, event_host, event_port)

        publisher = PosteEventPublisher(event_host, event_port)
        entity_host = EntityHost(project)
        router = EventMessageRouter(initialized.router.path, publisher)

        entity_host.start()
        try:
            target = ARBITRARY_IDS[1]
            channel_id = f"private:tester:{target}"
            envelope = router.publish(
                sender_id="tester",
                channel_id=channel_id,
                content="Frontière événementielle arbitraire.",
                at=now,
            )

            assert _wait_until(
                lambda: bool(entity_host.runtime.entities[target].engine.storage.jobs())
                or entity_host.loops[target].last_error is not None
            )
            assert entity_host.loops[target].last_error is None

            jobs = entity_host.runtime.entities[target].engine.storage.jobs()
            assert len(jobs) == 1
            assert jobs[0].task == "decode_message"
            assert _wait_until(lambda: target not in router.pending_recipients(envelope.message_id))
            assert all(
                not entity_host.runtime.entities[other].engine.storage.jobs()
                for other in ARBITRARY_IDS
                if other != target
            )
        finally:
            entity_host.stop()
            broker.shutdown()


def test_event_driven_full_path_targets_arbitrary_instance_among_multiple_active_instances():
    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        now = datetime.now(UTC)
        initialized = build_runtime(project, initialize=True, now=now)

        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        event_host, event_port = broker.address
        _set_event_endpoint(root, event_host, event_port)

        publisher = PosteEventPublisher(event_host, event_port)
        entity_host = EntityHost(project)
        llm_config = EngineConfig.load(root / "config/llm_work.json")
        client = IdentityAwareLanguageClient()
        processor = PosteCodecProcessor(llm_config, client)
        llm_router = EventMessageRouter(initialized.router.path, publisher)
        llm_results: list[dict] = []
        llm_service = EventDrivenLLMService(
            None,
            publisher,
            PosteEventSubscription(event_host, event_port, "llm_work"),
            router=llm_router,
            processor=processor,
            result_handler=llm_results.append,
        )
        chat_router = EventMessageRouter(initialized.router.path, publisher)
        gateway = ChatGateway(
            chat_router,
            principal_id="tester",
            event_subscription=PosteEventSubscription(event_host, event_port, "tester"),
        )
        subscriber = gateway.subscribe()

        entity_host.start()
        llm_service.start()
        gateway.start()
        try:
            target = ARBITRARY_IDS[1]
            channel_id = f"private:tester:{target}"
            gateway.send_message(channel_id, "Bonjour instance arbitraire.")
            received = _wait_for_sender(gateway, subscriber, target, channel_id)

            diagnostic = {
                "entity_last_error": repr(entity_host.loops[target].last_error),
                "llm_last_error": repr(llm_service.last_error),
                "llm_tasks": list(client.tasks),
                "llm_results": list(llm_results),
                "target_jobs": [
                    (job.job_id, job.task, job.status)
                    for job in entity_host.runtime.entities[target].engine.storage.jobs()
                ],
                "pending_target": _pending_snapshot(llm_router, target),
                "pending_llm_work": _pending_snapshot(llm_router, "llm_work"),
                "pending_tester": _pending_snapshot(llm_router, "tester"),
            }
            if received is None:
                raise AssertionError(
                    "Timeout du trajet événementiel multi-instance. État complet :\n"
                    + json.dumps(diagnostic, ensure_ascii=False, indent=2, sort_keys=True)
                )
            assert received["sender_id"] == target
            assert received["channel_id"] == channel_id
            assert target in received["content"]
            assert entity_host.loops[target].last_error is None
            assert llm_service.last_error is None
            assert {source.subject_id for source in llm_config.sources} == set(ARBITRARY_IDS)
            assert ("decode_message", target) in client.tasks
            assert ("encode_message", target) in client.tasks
        finally:
            gateway.unsubscribe(subscriber)
            gateway.stop()
            llm_service.stop()
            entity_host.stop()
            broker.shutdown()


def test_production_python_has_no_exact_nora_or_iris_identity_literal():
    """Les noms d'instances ne doivent pas constituer des constantes comportementales du code."""
    forbidden = {"nora", "iris"}
    offenders: list[tuple[str, int, str]] = []
    for path in (ROOT / "src").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            value = node.value.strip().casefold()
            if value in forbidden:
                offenders.append((str(path.relative_to(ROOT)), getattr(node, "lineno", 0), value))
    assert offenders == []
