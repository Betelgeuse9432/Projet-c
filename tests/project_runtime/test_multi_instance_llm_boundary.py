from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from chat_ui.gateway import ChatGateway
from codec_protocol.poste import (
    CONTENT_CAUSAL_CODEC_REPLY,
    LLM_WORK_ID,
    dumps_payload,
    request_from_job,
    service_channel_id,
)
from la_poste import EventMessageRouter, PosteEventBroker, PosteEventPublisher, PosteEventSubscription
from llm_work.config import EngineConfig
from llm_work.poste_processor import PosteCodecProcessor
from llm_work.service import EventDrivenLLMService
from project_runtime import build_runtime
from project_runtime.entity_service import EntityHost
from tests.project_runtime.test_instance_agnostic_contract import (
    ARBITRARY_IDS,
    IdentityAwareLanguageClient,
    _make_project,
    _set_event_endpoint,
    _wait_for_sender,
    _wait_until,
)


def test_existing_decode_job_reaches_llm_work_for_middle_arbitrary_instance():
    """Isole la frontière job causal existant -> llm_work pour une instance non extrême."""
    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        now = datetime.now(timezone.utc)
        initialized = build_runtime(project, initialize=True, now=now)

        target = ARBITRARY_IDS[1]
        initialized.publish_principal(
            "tester",
            "Job de décodage déjà créé avant le service LLM.",
            channel_id=f"private:tester:{target}",
            now=now,
        )
        jobs = initialized.entities[target].engine.storage.jobs()
        assert len(jobs) == 1
        assert jobs[0].task == "decode_message"
        assert all(
            not initialized.entities[other].engine.storage.jobs()
            for other in ARBITRARY_IDS
            if other != target
        )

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

        llm_service.start()
        entity_host.start()
        try:
            assert _wait_until(
                lambda: ("decode_message", target) in client.tasks
                or entity_host.loops[target].last_error is not None
                or llm_service.last_error is not None
                or any(item.get("status") == "error" for item in llm_results)
            )
            assert entity_host.loops[target].last_error is None
            assert llm_service.last_error is None
            assert not [item for item in llm_results if item.get("status") == "error"]
            assert ("decode_message", target) in client.tasks
        finally:
            entity_host.stop()
            llm_service.stop()
            broker.shutdown()


def test_codec_reply_reaches_middle_arbitrary_instance_and_opens_encode_job():
    """Isole causal_codec_reply -> intégration de l'entité -> création du job encode_message."""
    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        now = datetime.now(timezone.utc)
        initialized = build_runtime(project, initialize=True, now=now)

        target = ARBITRARY_IDS[1]
        initialized.publish_principal(
            "tester",
            "Bonjour instance arbitraire.",
            channel_id=f"private:tester:{target}",
            now=now,
        )
        jobs = initialized.entities[target].engine.storage.jobs()
        assert len(jobs) == 1
        decode_job = jobs[0]
        assert decode_job.task == "decode_message"

        llm_config = EngineConfig.load(root / "config/llm_work.json")
        client = IdentityAwareLanguageClient()
        processor = PosteCodecProcessor(llm_config, client)
        request = request_from_job(decode_job.request, causal_seq=decode_job.causal_seq)
        processed = processor.process(request)
        assert client.tasks == [("decode_message", target)]

        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        event_host, event_port = broker.address
        _set_event_endpoint(root, event_host, event_port)

        publisher = PosteEventPublisher(event_host, event_port)
        entity_host = EntityHost(project)
        router = EventMessageRouter(initialized.router.path, publisher)

        entity_host.start()
        try:
            reply_envelope = router.publish(
                sender_id=LLM_WORK_ID,
                channel_id=service_channel_id(target),
                content=dumps_payload(processed.reply),
                content_type=CONTENT_CAUSAL_CODEC_REPLY,
                at=now,
            )

            def reply_integrated() -> bool:
                current_jobs = entity_host.runtime.entities[target].engine.storage.jobs()
                return (
                    any(job.task == "encode_message" for job in current_jobs)
                    or entity_host.loops[target].last_error is not None
                )

            assert _wait_until(reply_integrated)
            assert entity_host.loops[target].last_error is None
            assert target not in router.pending_recipients(reply_envelope.message_id)

            current_jobs = entity_host.runtime.entities[target].engine.storage.jobs()
            decode_jobs = [job for job in current_jobs if job.task == "decode_message"]
            encode_jobs = [job for job in current_jobs if job.task == "encode_message"]
            assert len(decode_jobs) == 1
            assert decode_jobs[0].status == "completed"
            assert len(encode_jobs) == 1
            assert encode_jobs[0].status in {"pending", "exported"}
            assert all(
                not entity_host.runtime.entities[other].engine.storage.jobs()
                for other in ARBITRARY_IDS
                if other != target
            )
        finally:
            entity_host.stop()
            broker.shutdown()


def test_existing_encode_job_reaches_chat_for_middle_arbitrary_instance():
    """Isole encode_message existant -> llm_work -> intégration -> outbound -> chat."""
    with TemporaryDirectory() as td:
        root = Path(td)
        project = _make_project(root)
        now = datetime.now(timezone.utc)
        initialized = build_runtime(project, initialize=True, now=now)

        target = ARBITRARY_IDS[1]
        channel_id = f"private:tester:{target}"
        initialized.publish_principal(
            "tester",
            "Prépare un job d'encodage avant le démarrage des services événementiels.",
            channel_id=channel_id,
            now=now,
        )
        jobs = initialized.entities[target].engine.storage.jobs()
        assert len(jobs) == 1
        decode_job = jobs[0]
        assert decode_job.task == "decode_message"

        llm_config = EngineConfig.load(root / "config/llm_work.json")
        bootstrap_client = IdentityAwareLanguageClient()
        bootstrap_processor = PosteCodecProcessor(llm_config, bootstrap_client)
        decode_request = request_from_job(decode_job.request, causal_seq=decode_job.causal_seq)
        decode_processed = bootstrap_processor.process(decode_request)
        initialized.entities[target].engine.process_codec_reply(decode_processed.reply, now)

        prepared_jobs = initialized.entities[target].engine.storage.jobs()
        decode_jobs = [job for job in prepared_jobs if job.task == "decode_message"]
        encode_jobs = [job for job in prepared_jobs if job.task == "encode_message"]
        assert len(decode_jobs) == 1
        assert decode_jobs[0].status == "completed"
        assert len(encode_jobs) == 1
        assert encode_jobs[0].status == "pending"
        assert bootstrap_client.tasks == [("decode_message", target)]

        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        event_host, event_port = broker.address
        _set_event_endpoint(root, event_host, event_port)

        publisher = PosteEventPublisher(event_host, event_port)
        entity_host = EntityHost(project)
        event_client = IdentityAwareLanguageClient()
        event_processor = PosteCodecProcessor(llm_config, event_client)
        llm_router = EventMessageRouter(initialized.router.path, publisher)
        llm_results: list[dict] = []
        llm_service = EventDrivenLLMService(
            None,
            publisher,
            PosteEventSubscription(event_host, event_port, LLM_WORK_ID),
            router=llm_router,
            processor=event_processor,
            result_handler=llm_results.append,
        )
        chat_router = EventMessageRouter(initialized.router.path, publisher)
        gateway = ChatGateway(
            chat_router,
            principal_id="tester",
            event_subscription=PosteEventSubscription(event_host, event_port, "tester"),
        )
        subscriber = gateway.subscribe()

        gateway.start()
        llm_service.start()
        entity_host.start()
        try:
            received = _wait_for_sender(gateway, subscriber, target, channel_id)

            assert received is not None, {
                "entity_last_error": repr(entity_host.loops[target].last_error),
                "llm_last_error": repr(llm_service.last_error),
                "llm_tasks": list(event_client.tasks),
                "llm_results": list(llm_results),
                "target_jobs": [
                    (job.job_id, job.task, job.status)
                    for job in entity_host.runtime.entities[target].engine.storage.jobs()
                ],
            }
            assert entity_host.loops[target].last_error is None
            assert llm_service.last_error is None
            assert not [item for item in llm_results if item.get("status") == "error"]
            assert event_client.tasks[0] == ("encode_message", target)
            assert event_client.tasks.count(("encode_message", target)) == 1
            assert all(
                task == "decode_message" and entity_id == target
                for task, entity_id in event_client.tasks[1:]
            )
            assert received["sender_id"] == target
            assert received["channel_id"] == channel_id
            assert target in received["content"]

            final_encode_jobs = [
                job
                for job in entity_host.runtime.entities[target].engine.storage.jobs()
                if job.task == "encode_message"
            ]
            assert len(final_encode_jobs) == 1
            assert final_encode_jobs[0].status == "completed"
        finally:
            gateway.unsubscribe(subscriber)
            entity_host.stop()
            llm_service.stop()
            gateway.stop()
            broker.shutdown()
