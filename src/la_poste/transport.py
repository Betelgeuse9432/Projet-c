from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterable

from .events import PosteEventPublisher
from .router import MessageRouter


class EventMessageRouter(MessageRouter):
    """MessageRouter qui ajoute le « toc toc » après une publication persistée.

    SQLite reste la source de vérité. Les destinataires logiques sont réveillés normalement.
    Des processeurs de protocole peuvent aussi être réveillés selon ``content_type`` sans devenir
    destinataires du message ni modifier son état de livraison. La Poste reste ainsi un transport
    générique : elle ne sait pas ce qu'est un LLM, un outil ou une entité causale.
    """

    def __init__(
        self,
        path: Path,
        event_publisher: PosteEventPublisher,
        *,
        processor_routes: dict[str, Iterable[str]] | None = None,
    ) -> None:
        super().__init__(path)
        self.event_publisher = event_publisher
        self.processor_routes = {
            str(content_type): tuple(
                dict.fromkeys(
                    str(recipient).strip()
                    for recipient in recipients
                    if str(recipient).strip()
                )
            )
            for content_type, recipients in (processor_routes or {}).items()
            if str(content_type).strip()
        }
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
        wake_targets = tuple(dict.fromkeys((
            *envelope.recipient_ids,
            *self.processor_routes.get(envelope.content_type, ()),
        )))
        try:
            self.event_publisher.notify_many(
                wake_targets,
                "message_available",
                {
                    "message_id": envelope.message_id,
                    "channel_id": envelope.channel_id,
                    "sender_id": envelope.sender_id,
                    "content_type": envelope.content_type,
                },
            )
            self.last_notification_error = None
        except (OSError, ConnectionError, TimeoutError) as error:
            # Le message est déjà durablement enregistré. Le signal n'est qu'un réveil.
            self.last_notification_error = error
        return envelope
