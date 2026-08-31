from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from queue import Empty, Queue
from threading import Event, Lock, Thread
from typing import Any

from la_poste import MessageRouter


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

    chat_ui ne connaît ni project_runtime, ni causal_motor, ni llm_work.
    Toute donnée affichée ou envoyée passe par les primitives de La Poste.
    Les noms et avatars riches seront ajoutés lorsque La Poste exposera les
    métadonnées de profil. En attendant, l'UI utilise des libellés de repli.
    """

    def __init__(
        self,
        router: MessageRouter,
        *,
        principal_id: str,
        poll_seconds: float = 0.25,
    ) -> None:
        self.router = router
        self.principal_id = str(principal_id).strip()
        if not self.principal_id:
            raise ValueError("principal_id est vide.")

        self.poll_seconds = max(0.05, float(poll_seconds))
        self._subscribers: set[Queue] = set()
        self._subscriber_lock = Lock()
        self._seen_visible: set[str] = set()
        self._stop = Event()
        self._thread: Thread | None = None

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Cycle de vie : uniquement écoute de La Poste
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._prime_seen()
        self._thread = Thread(
            target=self._poll_loop,
            name="project-c-chat-ui-poste-poll",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=max(1.0, self.poll_seconds * 4))
            self._thread = None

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
    # Envoi : publication directe dans La Poste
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
        self._seen_visible.add(envelope.message_id)
        return self._message_from_envelope(envelope)

    # ------------------------------------------------------------------
    # Événements temps réel : polling de La Poste, sans runtime
    # ------------------------------------------------------------------

    def _prime_seen(self) -> None:
        self._seen_visible.clear()
        for conversation in self.list_conversations():
            try:
                history = self.router.history(
                    conversation.id,
                    limit=100,
                    principal_id=self.principal_id,
                )
            except Exception:
                continue
            self._seen_visible.update(item.message_id for item in history)

    def _poll_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._poll_once()
            except Exception as error:
                self.publish_event("error", {"message": str(error)})
            self._stop.wait(self.poll_seconds)

    def _poll_once(self) -> None:
        for conversation in self.list_conversations():
            history = self.router.history(
                conversation.id,
                limit=100,
                principal_id=self.principal_id,
            )
            for item in history:
                if item.message_id in self._seen_visible:
                    continue
                self._seen_visible.add(item.message_id)
                if item.sender_id == self.principal_id:
                    continue
                if self.principal_id not in item.recipient_ids:
                    continue

                self._acknowledge_if_pending(item.message_id, item.sender_id)
                self.publish_event(
                    "message",
                    self._message_from_envelope(item).to_dict(),
                )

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
