from __future__ import annotations

from la_poste import PosteEventBroker, PosteEventPublisher, PosteEventSubscription


def test_event_broker_wakes_only_the_target_recipient():
    broker = PosteEventBroker("127.0.0.1", 0)
    broker.start()
    host, port = broker.address

    try:
        with PosteEventSubscription(host, port, "nora") as subscription:
            publisher = PosteEventPublisher(host, port)

            assert publisher.notify(
                "iris",
                "message_available",
                {"message_id": "msg_iris"},
            ) == 0

            assert publisher.notify(
                "nora",
                "message_available",
                {"message_id": "msg_nora"},
            ) == 1

            event = subscription.receive()
            assert event.recipient_id == "nora"
            assert event.event_type == "message_available"
            assert event.payload == {"message_id": "msg_nora"}
            assert event.event_id.startswith("evt_")
    finally:
        broker.shutdown()


def test_event_notification_is_only_a_wakeup_hint():
    broker = PosteEventBroker("127.0.0.1", 0)
    broker.start()
    host, port = broker.address

    try:
        publisher = PosteEventPublisher(host, port)
        # Aucun consommateur n'écoute actuellement. Le signal peut donc n'être livré à
        # personne ; la donnée persistante qui a motivé ce signal doit rester ailleurs.
        assert publisher.notify(
            "nora",
            "message_available",
            {"message_id": "msg_persisted_elsewhere"},
        ) == 0
    finally:
        broker.shutdown()
