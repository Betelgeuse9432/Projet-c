from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from la_poste import EventMessageRouter, PosteEventBroker, PosteEventPublisher
from project_runtime import build_runtime
from project_runtime.entity_service import EntityHost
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


def test_message_notification_enters_nora_life_without_manual_runtime_pump():
    with TemporaryDirectory() as td:
        root = Path(td)
        project = make_project(root, with_iris=False)
        now = datetime.now(timezone.utc)

        # Initialise la DB et les canaux au même horizon temporel que le service de vie.
        # Le but du test est le transport événementiel, pas un rattrapage de huit mois d'état.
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

        # Crée un message communautaire de Nora sans passer par le codec. Le but de ce test est
        # la frontière de routage : publier n'a pas le droit d'appeler directement Iris.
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
