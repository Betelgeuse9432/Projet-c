from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from queue import Empty, Queue
from threading import Lock
from typing import Any

from causal_motor.models import utc_now
from project_runtime.runtime_loop import RuntimeLoop


@dataclass(frozen=True)
class Conversation:
    id: str
    name: str
    type: str
    enabled: bool = True
    subtitle: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ChatMessage:
    id: str
    channel_id: str
    sender_id: str
    sender_name: str
    content: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ChatGateway:
    """
    Frontière entre l'interface de chat et ProjectRuntime.

    L'interface HTML ne connaît ni CausalEngine,
    ni CodecBridge, ni les mailboxes.
    """

    def __init__(
        self,
        runtime,
        *,
        principal_id: str,
        poll_seconds: float = 0.25,
    ) -> None:
        if principal_id not in runtime.registry.principals:
            raise ValueError(
                f"Principal inconnu : {principal_id}"
            )

        self.runtime = runtime
        self.principal_id = principal_id

        self._subscribers: set[Queue] = set()
        self._subscriber_lock = Lock()

        self.runtime_loop = RuntimeLoop(
            runtime,
            principal_id=principal_id,
            poll_seconds=poll_seconds,
            on_visible_message=self._on_visible_message,
        )

    # ------------------------------------------------------------------
    # Cycle de vie
    # ------------------------------------------------------------------

    def start(self) -> None:
        self.runtime_loop.start()

    def stop(self) -> None:
        self.runtime_loop.stop()

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    def list_conversations(
        self,
    ) -> list[Conversation]:

        conversations: list[Conversation] = []

        for entity_id, entity in sorted(
            self.runtime.entities.items()
        ):
            display_name = (
                entity.engine.config.display_name
            )

            conversations.append(
                Conversation(
                    id=(
                        f"private:"
                        f"{self.principal_id}:"
                        f"{entity_id}"
                    ),
                    name=display_name,
                    type="private",
                    enabled=True,
                    subtitle="Conversation privée",
                )
            )

        # Prévu dès maintenant dans l'UI,
        # mais volontairement inutilisable.
        conversations.append(
            Conversation(
                id=self.runtime.community_channel_id,
                name="Communauté",
                type="community",
                enabled=False,
                subtitle="Bientôt disponible",
            )
        )

        return conversations

    def _conversation(
        self,
        channel_id: str,
    ) -> Conversation:

        for conversation in self.list_conversations():
            if conversation.id == channel_id:
                return conversation

        raise ValueError(
            f"Conversation inconnue : {channel_id}"
        )

    # ------------------------------------------------------------------
    # Historique
    # ------------------------------------------------------------------

    def get_history(
        self,
        channel_id: str,
        *,
        limit: int = 100,
    ) -> list[ChatMessage]:

        conversation = self._conversation(
            channel_id
        )

        if not conversation.enabled:
            raise ValueError(
                "Cette conversation n'est pas encore activée."
            )

        history = self.runtime.router.history(
            channel_id,
            limit=max(1, min(int(limit), 500)),
            principal_id=self.principal_id,
        )

        messages: list[ChatMessage] = []

        for item in history:
            message = self._message_from_envelope(
                item
            )

            messages.append(message)

            if (
                item.sender_id
                != self.principal_id
                and self.principal_id
                in item.recipient_ids
            ):
                self.runtime.acknowledge_principal_delivery(
                    self.principal_id,
                    item.message_id,
                    utc_now(),
                    surface="chat-ui-history",
                )

        return messages

    # ------------------------------------------------------------------
    # Envoi
    # ------------------------------------------------------------------

    def send_message(
        self,
        channel_id: str,
        content: str,
    ) -> ChatMessage:

        conversation = self._conversation(
            channel_id
        )

        if not conversation.enabled:
            raise ValueError(
                "Cette conversation n'est pas encore activée."
            )

        text = str(content).strip()

        if not text:
            raise ValueError(
                "Le message est vide."
            )

        result = self.runtime.publish_principal(
            self.principal_id,
            text,
            channel_id=channel_id,
        )

        envelope = result["envelope"]

        return self._message_from_dict(
            envelope
        )

    # ------------------------------------------------------------------
    # Événements temps réel
    # ------------------------------------------------------------------

    def _on_visible_message(
        self,
        payload: dict[str, Any],
    ) -> None:

        message = self._message_from_dict(
            payload
        )

        self.publish_event(
            "message",
            message.to_dict(),
        )

    def subscribe(self) -> Queue:
        subscriber: Queue = Queue()

        with self._subscriber_lock:
            self._subscribers.add(
                subscriber
            )

        return subscriber

    def unsubscribe(
        self,
        subscriber: Queue,
    ) -> None:

        with self._subscriber_lock:
            self._subscribers.discard(
                subscriber
            )

    def publish_event(
        self,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:

        event = {
            "type": event_type,
            "payload": payload,
        }

        with self._subscriber_lock:
            subscribers = tuple(
                self._subscribers
            )

        for subscriber in subscribers:
            subscriber.put(event)

    @staticmethod
    def wait_event(
        subscriber: Queue,
        timeout: float = 15.0,
    ) -> dict[str, Any] | None:

        try:
            return subscriber.get(
                timeout=timeout
            )

        except Empty:
            return None

    # ------------------------------------------------------------------
    # Conversion MessageEnvelope -> message UI
    # ------------------------------------------------------------------

    def _sender_name(
        self,
        sender_id: str,
    ) -> str:

        if sender_id in self.runtime.registry.principals:
            return (
                self.runtime.registry
                .principals[sender_id]
                .display_name
            )

        entity = self.runtime.entities.get(
            sender_id
        )

        if entity is not None:
            return (
                entity.engine.config.display_name
            )

        return sender_id.capitalize()

    @staticmethod
    def _created_at_text(
        value: Any,
    ) -> str:

        if isinstance(value, datetime):
            return value.isoformat()

        if value is None:
            return ""

        return str(value)

    def _message_from_envelope(
        self,
        envelope,
    ) -> ChatMessage:

        return ChatMessage(
            id=str(envelope.message_id),
            channel_id=str(envelope.channel_id),
            sender_id=str(envelope.sender_id),
            sender_name=self._sender_name(
                str(envelope.sender_id)
            ),
            content=str(envelope.content),
            created_at=self._created_at_text(
                envelope.created_at
            ),
        )

    def _message_from_dict(
        self,
        envelope: dict[str, Any],
    ) -> ChatMessage:

        sender_id = str(
            envelope.get("sender_id", "")
        )

        return ChatMessage(
            id=str(
                envelope.get(
                    "message_id",
                    ""
                )
            ),
            channel_id=str(
                envelope.get(
                    "channel_id",
                    ""
                )
            ),
            sender_id=sender_id,
            sender_name=self._sender_name(
                sender_id
            ),
            content=str(
                envelope.get(
                    "content",
                    ""
                )
            ),
            created_at=self._created_at_text(
                envelope.get("created_at")
            ),
        )