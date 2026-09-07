from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from queue import Empty, Queue
from threading import Event, Lock, Thread
from typing import Any

from la_poste import MessageRouter, PosteEvent, PosteEventSubscription


@dataclass(frozen=True)
class Conversation:
    id: str
    name: str
    type: str
    enabled: bool = True
    subtitle: str | None = None
    participant_ids: tuple[str, ...] = ()
    avatar_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["participant_ids"] = list(self.participant_ids)
        return result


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


@dataclass(frozen=True)
class HistoryPage:
    messages: tuple[ChatMessage, ...]
    has_more: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "messages": [message.to_dict() for message in self.messages],
            "has_more": self.has_more,
        }


class ChatGateway:
    """Adaptateur strict entre chat_ui et La Poste.

    Les lectures d'historique sont explicites. Les nouveaux messages arrivent uniquement par
    l'abonnement événementiel de La Poste : aucun thread ne scrute périodiquement SQLite.
    """

    def __init__(
        self,
        router: MessageRouter,
        *,
        principal_id: str,
        event_subscription: PosteEventSubscription | None = None,
    ) -> None:
        self.router = router
        self.principal_id = str(principal_id).strip()
        if not self.principal_id:
            raise ValueError("principal_id est vide.")

        self.event_subscription = event_subscription
        self._subscribers: set[Queue] = set()
        self._subscriber_lock = Lock()
        self._stop = Event()
        self._thread: Thread | None = None

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Cycle de vie : attente bloquante des événements de La Poste
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self.event_subscription is None:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.event_subscription.connect()
        self._thread = Thread(
            target=self._listen_poste,
            name="project-c-chat-ui-poste-events",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self.event_subscription is not None:
            self.event_subscription.close()
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _listen_poste(self) -> None:
        assert self.event_subscription is not None
        try:
            while not self._stop.is_set():
                event = self.event_subscription.receive()
                if self._stop.is_set():
                    return
                self._handle_poste_event(event)
        except (ConnectionError, OSError) as error:
            if not self._stop.is_set():
                self.publish_event("error", {"message": str(error)})

    def _handle_poste_event(self, event: PosteEvent) -> None:
        if event.event_type != "message_available":
            return
        message_id = str(event.payload.get("message_id", "")).strip()
        if not message_id:
            return
        envelope = self.router.message(message_id)
        if envelope is None:
            return
        if envelope.sender_id == self.principal_id:
            return
        if self.principal_id not in envelope.recipient_ids:
            return

        # Le signal n'est qu'un réveil. On relit et accuse réception de l'enveloppe
        # persistante avant de la pousser vers le navigateur.
        self._acknowledge_if_pending(envelope.message_id, envelope.sender_id)
        self.publish_event(
            "message",
            self._message_from_envelope(envelope).to_dict(),
        )

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    def list_conversations(self) -> list[Conversation]:
        conversations: list[Conversation] = []

        for channel in self.router.channels_for(self.principal_id):
            if channel.kind == "private":
                others = [
                    participant
                    for participant in channel.members
                    if participant != self.principal_id
                ]
                peer_id = others[0] if others else channel.channel_id
                name = peer_id.capitalize()
                subtitle = "Conversation privée"
            else:
                name = (
                    "Communauté"
                    if channel.channel_id == "community:main"
                    else channel.channel_id
                )
                subtitle = "Conversation communautaire"

            conversations.append(
                Conversation(
                    id=channel.channel_id,
                    name=name,
                    type=channel.kind,
                    enabled=True,
                    subtitle=subtitle,
                    participant_ids=tuple(channel.members),
                    avatar_url=None,
                )
            )

        return conversations

    def _conversation(self, channel_id: str) -> Conversation:
        for conversation in self.list_conversations():
            if conversation.id == channel_id:
                return conversation
        raise ValueError(f"Conversation inconnue : {channel_id}")

    # ------------------------------------------------------------------
    # Historique
    # ------------------------------------------------------------------

    def get_history(self, channel_id: str, *, limit: int = 50) -> HistoryPage:
        self._conversation(channel_id)
        requested = max(1, min(int(limit), 1000))

        # La Poste v0.1 ne possède pas encore de pagination par curseur.
        # On demande donc N+1 messages pour savoir s'il existe un lot antérieur.
        history = self.router.history(
            channel_id,
            limit=requested + 1,
            principal_id=self.principal_id,
        )
        has_more = len(history) > requested
        visible = history[-requested:]

        messages = tuple(self._message_from_envelope(item) for item in visible)
        for item in visible:
            self._acknowledge_if_pending(item.message_id, item.sender_id)

        return HistoryPage(messages=messages, has_more=has_more)

    # ------------------------------------------------------------------
    # Envoi : publication uniquement dans La Poste
    # ------------------------------------------------------------------

    def send_message(self, channel_id: str, content: str) -> ChatMessage:
        self._conversation(channel_id)
        text = str(content)
        if not text.strip():
            raise ValueError("Le message est vide.")

        envelope = self.router.publish(
            sender_id=self.principal_id,
            channel_id=channel_id,
            content=text,
            at=self._now(),
        )
        return self._message_from_envelope(envelope)

    # ------------------------------------------------------------------
    # Flux vers le navigateur (SSE)
    # ------------------------------------------------------------------

    def _acknowledge_if_pending(self, message_id: str, sender_id: str) -> None:
        if sender_id == self.principal_id:
            return
        try:
            if self.principal_id not in self.router.pending_recipients(message_id):
                return
            self.router.mark_delivery(
                message_id,
                self.principal_id,
                status="delivered",
                at=self._now(),
                result={"surface": "chat_ui"},
            )
        except ValueError:
            return

    def subscribe(self) -> Queue:
        subscriber: Queue = Queue()
        with self._subscriber_lock:
            self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Queue) -> None:
        with self._subscriber_lock:
            self._subscribers.discard(subscriber)

    def publish_event(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {"type": event_type, "payload": payload}
        with self._subscriber_lock:
            subscribers = tuple(self._subscribers)
        for subscriber in subscribers:
            subscriber.put(event)

    @staticmethod
    def wait_event(subscriber: Queue, timeout: float = 15.0) -> dict[str, Any] | None:
        try:
            return subscriber.get(timeout=timeout)
        except Empty:
            return None

    # ------------------------------------------------------------------
    # MessageEnvelope -> modèle UI
    # ------------------------------------------------------------------

    @staticmethod
    def _fallback_name(sender_id: str) -> str:
        return sender_id.capitalize() if sender_id else "?"

    def _message_from_envelope(self, envelope) -> ChatMessage:
        return ChatMessage(
            id=str(envelope.message_id),
            channel_id=str(envelope.channel_id),
            sender_id=str(envelope.sender_id),
            sender_name=self._fallback_name(str(envelope.sender_id)),
            content=str(envelope.content),
            created_at=str(envelope.created_at),
        )
