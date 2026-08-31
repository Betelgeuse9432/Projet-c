from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from chat_ui.gateway import ChatGateway
from la_poste import (
    EventMessageRouter,
    PosteEventBroker,
    PosteEventPublisher,
    PosteEventSubscription,
)
from llm_work.config import EngineConfig
from llm_work.service import EventDrivenLLMService
from llm_work.worker import SharedLLMWorker
from project_runtime import build_runtime
from project_runtime.entity_service import EntityHost
from tests.llm_work.test_llm_engine import FakeLanguageClient
from tests.project_runtime.test_architecture import make_project


def _write_event_endpoint(root: Path, host: str, port: int) -> None:
    path = root / "config/la_poste.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["event_host"] = host
    raw["event_port"] = port
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def _wait_for_gateway_message(gateway: ChatGateway, subscriber, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remaining = max(0.01, deadline - time.monotonic())
        event = gateway.wait_event(subscriber, timeout=min(0.25, remaining))
        if event is None:
            continue
        if event.get("type") == "error":
            raise AssertionError(f"Erreur du flux chat : {event.get('payload')}")
        if event.get("type") == "message":
            return event["payload"]
    return None


def test_message_notification_enters_nora_life_without_manual_runtime_pump():
    with TemporaryDirectory() as td:
        root = Path(td)
        project = make_project(root, with_iris=False)
        now = datetime.now(timezone.utc)

        initialized = build_runtime(project, initialize=True, now=now)

        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        event_host, event_port = broker.address
        _write_event_endpoint(root, event_host, event_port)

        host = EntityHost(project)
        host.start()
        try:
            router = EventMessageRouter(
                initialized.router.path,
                PosteEventPublisher(event_host, event_port),
            )
            envelope = router.publish(
                sender_id="horizon",
                channel_id="private:horizon:nora",
                content="toc toc",
                at=now,
            )

            nora = host.runtime.entities["nora"]
            assert _wait_until(
                lambda: bool(list(nora.codec_bridge.outgoing.glob("job_*.json")))
                or host.loops["nora"].last_error is not None
            )
            assert host.loops["nora"].last_error is None
            jobs = nora.engine.storage.jobs(("exported",))
            assert jobs
            assert jobs[0].request["task"] == "decode_message"
            assert "nora" not in router.pending_recipients(envelope.message_id)
        finally:
            host.stop()
            broker.shutdown()


def test_event_driven_entity_route_does_not_directly_execute_other_entities():
    with TemporaryDirectory() as td:
        root = Path(td)
        project = make_project(root, with_iris=True)
        now = datetime.now(timezone.utc)
        runtime = build_runtime(project, initialize=True, now=now)

        nora = runtime.entities["nora"]
        message_id = nora.engine.storage.queue_outbound(
            "bonjour communauté",
            "test_event_boundary",
            now,
            actor_id="horizon",
            expect_reply=False,
            expectation_importance=0.0,
            channel_id="community:main",
            visibility="community",
        )

        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        event_host, event_port = broker.address
        publisher = PosteEventPublisher(event_host, event_port)
        runtime.router = EventMessageRouter(runtime.router.path, publisher)
        runtime.scheduler.router = runtime.router

        try:
            before = len(runtime.entities["iris"].engine.storage.jobs())
            runtime.route_entity_outbound(
                nora,
                message_id,
                now,
                dispatch_entities=False,
            )
            after = len(runtime.entities["iris"].engine.storage.jobs())

            assert after == before
            assert "iris" in runtime.router.pending_recipients(message_id)
        finally:
            broker.shutdown()


def test_full_chat_nora_llm_chat_path_runs_only_from_events():
    """Trajet complet : chat -> La Poste -> Nora -> LLM -> Nora -> La Poste -> chat."""
    with TemporaryDirectory() as td:
        root = Path(td)
        project = make_project(root, with_iris=False)
        now = datetime.now(timezone.utc)

        initialized = build_runtime(project, initialize=True, now=now)

        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        event_host, event_port = broker.address
        _write_event_endpoint(root, event_host, event_port)

        publisher = PosteEventPublisher(event_host, event_port)
        entity_host = EntityHost(project)

        llm_config_path = root / "config/llm_work.json"
        llm_config = EngineConfig.load(llm_config_path)
        fake_llm = FakeLanguageClient()
        llm_worker = SharedLLMWorker(llm_config, llm_config_path, fake_llm)
        llm_service = EventDrivenLLMService(
            llm_worker,
            publisher,
            PosteEventSubscription(event_host, event_port, "llm_work"),
        )

        chat_router = EventMessageRouter(initialized.router.path, publisher)
        gateway = ChatGateway(
            chat_router,
            principal_id="horizon",
            event_subscription=PosteEventSubscription(event_host, event_port, "horizon"),
        )
        subscriber = gateway.subscribe()

        entity_host.start()
        llm_service.start()
        gateway.start()
        try:
            sent = gateway.send_message("private:horizon:nora", "Bonjour Nora.")
            assert sent.sender_id == "horizon"

            received = _wait_for_gateway_message(gateway, subscriber)
            assert received is not None
            assert received["sender_id"] == "nora"
            assert received["channel_id"] == "private:horizon:nora"
            assert "pont linguistique" in received["content"]

            # Après avoir parlé, Nora redécode volontairement sa propre formulation afin de
            # comparer l'expression produite à son intention et décider d'une éventuelle correction.
            assert _wait_until(
                lambda: len(fake_llm.tasks) >= 3
                or entity_host.loops["nora"].last_error is not None
                or llm_service.last_error is not None
            )
            assert fake_llm.tasks[:3] == [
                "decode_message",
                "encode_message",
                "decode_message",
            ]
            assert entity_host.loops["nora"].last_error is None
            assert llm_service.last_error is None

            history = gateway.get_history("private:horizon:nora", limit=10)
            assert [item.sender_id for item in history.messages[-2:]] == ["horizon", "nora"]
            assert history.messages[-1].content == received["content"]
        finally:
            gateway.unsubscribe(subscriber)
            gateway.stop()
            llm_service.stop()
            entity_host.stop()
            broker.shutdown()
