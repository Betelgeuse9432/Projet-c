from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from la_poste import (
    Channel,
    EventMessageRouter,
    MessageEnvelope,
    PosteEventBroker,
    PosteEventPublisher,
    PosteEventSubscription,
)


NOW = datetime(2026, 8, 31, 18, 0, tzinfo=timezone.utc)


def test_envelope_accepts_future_tool_protocol_without_la_poste_business_logic():
    envelope = MessageEnvelope(
        message_id="msg_tool",
        channel_id="private:nora:tool_worker",
        sender_id="nora",
        recipient_ids=("tool_worker",),
        visibility="private",
        content_type="tool_command",
        content='{"action":"light.set","value":true}',
        normalized_content='{"action":"light.set","value":true}',
        created_at="2026-08-31T18:00:00Z",
    )
    assert envelope.content_type == "tool_command"


def test_content_processor_gets_toc_toc_without_becoming_logical_recipient():
    with TemporaryDirectory() as td:
        broker = PosteEventBroker("127.0.0.1", 0)
        broker.start()
        host, port = broker.address
        processor = PosteEventSubscription(host, port, "llm_work")
        recipient = PosteEventSubscription(host, port, "nora")
        processor.connect()
        recipient.connect()
        try:
            router = EventMessageRouter(
                Path(td) / "router.db",
                PosteEventPublisher(host, port),
                processor_routes={"human_language": ["llm_work"]},
            )
            router.register_channel(
                Channel(
                    channel_id="private:horizon:nora",
                    kind="private",
                    visibility="private",
                    members=("horizon", "nora"),
                ),
                NOW,
            )
            envelope = router.publish(
                sender_id="horizon",
                channel_id="private:horizon:nora",
                content="bonjour",
                at=NOW,
            )

            processor_event = processor.receive(timeout=1.0)
            recipient_event = recipient.receive(timeout=1.0)
            assert processor_event.payload["message_id"] == envelope.message_id
            assert recipient_event.payload["message_id"] == envelope.message_id
            assert processor_event.payload["content_type"] == "human_language"
            assert envelope.recipient_ids == ("nora",)
            assert router.pending_recipients(envelope.message_id) == ("nora",)
        finally:
            processor.close()
            recipient.close()
            broker.shutdown()
