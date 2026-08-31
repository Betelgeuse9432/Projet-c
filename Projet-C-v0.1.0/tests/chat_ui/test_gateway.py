from __future__ import annotations

from datetime import datetime, timezone, timedelta

from chat_ui.gateway import ChatGateway
from la_poste import Channel, MessageRouter


def make_gateway(tmp_path):
    router = MessageRouter(tmp_path / "router.db")
    now = datetime.now(timezone.utc)
    router.register_channel(
        Channel(
            channel_id="private:horizon:nora",
            kind="private",
            visibility="private",
            members=("horizon", "nora"),
        ),
        now,
    )
    return router, ChatGateway(router, principal_id="horizon")


def test_gateway_lists_channels_from_la_poste(tmp_path):
    _, gateway = make_gateway(tmp_path)

    conversations = gateway.list_conversations()

    assert len(conversations) == 1
    assert conversations[0].id == "private:horizon:nora"
    assert conversations[0].name == "Nora"
    assert conversations[0].type == "private"


def test_history_is_loaded_in_chunks_without_runtime(tmp_path):
    router, gateway = make_gateway(tmp_path)
    now = datetime.now(timezone.utc)

    for index in range(60):
        router.publish(
            sender_id="nora",
            channel_id="private:horizon:nora",
            content=f"message-{index:02d}",
            at=now + timedelta(microseconds=index),
        )

    first_page = gateway.get_history("private:horizon:nora", limit=50)
    expanded_page = gateway.get_history("private:horizon:nora", limit=100)

    assert len(first_page.messages) == 50
    assert first_page.has_more is True
    assert first_page.messages[0].content == "message-10"
    assert first_page.messages[-1].content == "message-59"

    assert len(expanded_page.messages) == 60
    assert expanded_page.has_more is False
    assert expanded_page.messages[0].content == "message-00"


def test_send_message_publishes_directly_to_la_poste(tmp_path):
    router, gateway = make_gateway(tmp_path)

    sent = gateway.send_message(
        "private:horizon:nora",
        "bonjour",
    )

    stored = router.message(sent.id)
    assert stored is not None
    assert stored.sender_id == "horizon"
    assert stored.content == "bonjour"
    assert stored.channel_id == "private:horizon:nora"


def test_poll_receives_new_poste_message_without_runtime(tmp_path):
    router, gateway = make_gateway(tmp_path)
    gateway._prime_seen()
    subscriber = gateway.subscribe()

    envelope = router.publish(
        sender_id="nora",
        channel_id="private:horizon:nora",
        content="message spontané",
        at=datetime.now(timezone.utc),
    )

    gateway._poll_once()
    event = gateway.wait_event(subscriber, timeout=0.1)

    assert event is not None
    assert event["type"] == "message"
    assert event["payload"]["id"] == envelope.message_id
    assert event["payload"]["content"] == "message spontané"
    assert "horizon" not in router.pending_recipients(envelope.message_id)
