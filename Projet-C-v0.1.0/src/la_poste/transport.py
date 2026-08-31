from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .events import PosteEventPublisher
from .router import MessageRouter


class EventMessageRouter(MessageRouter):
    """MessageRouter qui ajoute le « toc toc » après une publication persistée.

    SQLite reste la source de vérité. La notification est volontairement best-effort :
    l'indisponibilité momentanée du broker ne doit jamais annuler un message déjà persisté.
    Un consommateur qui démarre/revient doit donc réconcilier son travail pending une fois,
    puis fonctionner uniquement par notifications.
    """

    def __init__(
        self,
        path: Path,
        event_publisher: PosteEventPublisher,
    ) -> None:
        super().__init__(path)
        self.event_publisher = event_publisher
        self.last_notification_error: Exception | None = None

    def publish(
        self,
        *,
        sender_id: str,
        channel_id: str,
        content: str,
        at: datetime,
        reply_to: str | None = None,
        content_type: str = "human_language",
        message_id: str | None = None,
        reset_hops: bool = False,
        max_hops: int = 8,
    ):
        envelope = super().publish(
            sender_id=sender_id,
            channel_id=channel_id,
            content=content,
            at=at,
            reply_to=reply_to,
            content_type=content_type,
            message_id=message_id,
            reset_hops=reset_hops,
            max_hops=max_hops,
        )
        try:
            self.event_publisher.notify_many(
                envelope.recipient_ids,
                "message_available",
                {
                    "message_id": envelope.message_id,
                    "channel_id": envelope.channel_id,
                    "sender_id": envelope.sender_id,
                },
            )
            self.last_notification_error = None
        except (OSError, ConnectionError, TimeoutError) as error:
            # Le message est déjà durablement enregistré. Le signal n'est qu'un réveil.
            self.last_notification_error = error
        return envelope
