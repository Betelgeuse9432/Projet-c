from __future__ import annotations

import json
import socket
import socketserver
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable


MAX_EVENT_BYTES = 64 * 1024


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _encode_line(payload: dict[str, Any]) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_EVENT_BYTES:
        raise ValueError(f"Notification La Poste trop volumineuse (>{MAX_EVENT_BYTES} octets).")
    return raw + b"\n"


def _read_line(stream) -> dict[str, Any]:
    raw = stream.readline(MAX_EVENT_BYTES + 2)
    if not raw:
        raise ConnectionError("Connexion La Poste fermée.")
    if len(raw) > MAX_EVENT_BYTES + 1:
        raise ValueError("Notification La Poste trop volumineuse.")
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Une notification La Poste doit être un objet JSON.")
    return payload


@dataclass(frozen=True, slots=True)
class PosteEvent:
    """Signal éphémère indiquant qu'un état persistant mérite l'attention d'un destinataire.

    Le signal n'est jamais la source de vérité. Un consommateur réveillé doit relire La Poste
    (ou sa mailbox persistante) avant d'agir. Perdre un signal peut donc retarder un traitement,
    mais ne peut pas perdre le message ou le job persistant qui l'a provoqué.
    """

    event_id: str
    event_type: str
    recipient_id: str
    created_at: str
    payload: dict[str, Any]

    @classmethod
    def create(
        cls,
        event_type: str,
        recipient_id: str,
        payload: dict[str, Any] | None = None,
    ) -> "PosteEvent":
        event_type = str(event_type).strip()
        recipient_id = str(recipient_id).strip()
        if not event_type:
            raise ValueError("event_type ne peut pas être vide.")
        if not recipient_id:
            raise ValueError("recipient_id ne peut pas être vide.")
        return cls(
            event_id=f"evt_{uuid.uuid4().hex}",
            event_type=event_type,
            recipient_id=recipient_id,
            created_at=_iso_now(),
            payload=dict(payload or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "recipient_id": self.recipient_id,
            "created_at": self.created_at,
            "payload": dict(self.payload),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PosteEvent":
        required = {"event_id", "event_type", "recipient_id", "created_at", "payload"}
        if set(raw) != required:
            raise ValueError("Événement La Poste invalide.")
        payload = raw["payload"]
        if not isinstance(payload, dict):
            raise ValueError("payload d'un événement La Poste doit être un objet.")
        return cls(
            event_id=str(raw["event_id"]),
            event_type=str(raw["event_type"]),
            recipient_id=str(raw["recipient_id"]),
            created_at=str(raw["created_at"]),
            payload=dict(payload),
        )


class _EventBrokerState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.subscribers: dict[str, set[socket.socket]] = {}

    def subscribe(self, recipient_id: str, connection: socket.socket) -> None:
        with self.lock:
            self.subscribers.setdefault(recipient_id, set()).add(connection)

    def unsubscribe(self, recipient_id: str, connection: socket.socket) -> None:
        with self.lock:
            sockets = self.subscribers.get(recipient_id)
            if not sockets:
                return
            sockets.discard(connection)
            if not sockets:
                self.subscribers.pop(recipient_id, None)

    def notify(self, event: PosteEvent) -> int:
        data = _encode_line({"op": "event", "event": event.to_dict()})
        delivered = 0
        stale: list[socket.socket] = []
        with self.lock:
            targets = tuple(self.subscribers.get(event.recipient_id, ()))
        for connection in targets:
            try:
                connection.sendall(data)
                delivered += 1
            except OSError:
                stale.append(connection)
        for connection in stale:
            self.unsubscribe(event.recipient_id, connection)
        return delivered


class _ThreadingBrokerServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler, state: _EventBrokerState):
        self.state = state
        super().__init__(address, handler)


class _BrokerHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        request = _read_line(self.rfile)
        operation = str(request.get("op", "")).strip()

        if operation == "notify":
            raw_event = request.get("event")
            if not isinstance(raw_event, dict):
                raise ValueError("event manquant pour notify.")
            event = PosteEvent.from_dict(raw_event)
            delivered = self.server.state.notify(event)
            self.wfile.write(_encode_line({"ok": True, "delivered_subscribers": delivered}))
            self.wfile.flush()
            return

        if operation != "subscribe":
            raise ValueError(f"Opération La Poste inconnue : {operation!r}")

        recipient_id = str(request.get("recipient_id", "")).strip()
        if not recipient_id:
            raise ValueError("recipient_id manquant pour subscribe.")

        self.server.state.subscribe(recipient_id, self.connection)
        self.wfile.write(_encode_line({"ok": True, "subscribed": recipient_id}))
        self.wfile.flush()
        try:
            # Lecture bloquante uniquement pour détecter la fermeture du client.
            # Aucun polling applicatif n'est effectué.
            while self.rfile.read(1):
                pass
        finally:
            self.server.state.unsubscribe(recipient_id, self.connection)


class PosteEventBroker:
    """Broker local de réveil événementiel de La Poste.

    La boucle réseau est bloquée dans le système d'exploitation entre deux connexions ; elle ne
    scrute ni SQLite, ni les mailboxes, ni les autres composants de Projet C.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = str(host)
        self.port = int(port)
        self._state = _EventBrokerState()
        self._server = _ThreadingBrokerServer((self.host, self.port), _BrokerHandler, self._state)
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def serve_forever(self) -> None:
        self._server.serve_forever()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self.serve_forever,
            name="project-c-la-poste-events",
            daemon=True,
        )
        self._thread.start()

    def shutdown(self) -> None:
        # socketserver.shutdown() doit être appelé depuis un thread différent de
        # serve_forever(). Quand le CLI exécute serve_forever() dans son thread
        # principal, un KeyboardInterrupt en sort déjà : server_close() suffit.
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._server.shutdown()
            thread.join(timeout=2.0)
        self._thread = None
        self._server.server_close()


class PosteEventPublisher:
    def __init__(self, host: str, port: int, *, timeout: float = 2.0) -> None:
        self.address = (str(host), int(port))
        self.timeout = float(timeout)

    def notify(
        self,
        recipient_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
    ) -> int:
        event = PosteEvent.create(event_type, recipient_id, payload)
        with socket.create_connection(self.address, timeout=self.timeout) as connection:
            stream = connection.makefile("rwb")
            stream.write(_encode_line({"op": "notify", "event": event.to_dict()}))
            stream.flush()
            response = _read_line(stream)
            stream.close()
        if response.get("ok") is not True:
            raise RuntimeError("La Poste a refusé la notification.")
        return int(response.get("delivered_subscribers", 0))

    def notify_many(
        self,
        recipient_ids: Iterable[str],
        event_type: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, int]:
        return {
            recipient_id: self.notify(recipient_id, event_type, payload)
            for recipient_id in dict.fromkeys(str(item).strip() for item in recipient_ids)
            if recipient_id
        }


class PosteEventSubscription:
    """Abonnement bloquant à un destinataire, sans polling."""

    def __init__(self, host: str, port: int, recipient_id: str, *, timeout: float = 2.0) -> None:
        recipient_id = str(recipient_id).strip()
        if not recipient_id:
            raise ValueError("recipient_id ne peut pas être vide.")
        self.address = (str(host), int(port))
        self.recipient_id = recipient_id
        self.timeout = float(timeout)
        self._socket: socket.socket | None = None
        self._stream = None

    def connect(self) -> "PosteEventSubscription":
        if self._socket is not None:
            return self
        connection = socket.create_connection(self.address, timeout=self.timeout)
        stream = connection.makefile("rwb")
        stream.write(_encode_line({"op": "subscribe", "recipient_id": self.recipient_id}))
        stream.flush()
        response = _read_line(stream)
        if response.get("ok") is not True:
            stream.close()
            connection.close()
            raise RuntimeError("Abonnement La Poste refusé.")
        connection.settimeout(None)
        self._socket = connection
        self._stream = stream
        return self

    def receive(self) -> PosteEvent:
        if self._stream is None:
            self.connect()
        stream = self._stream
        if stream is None:
            raise ConnectionError("Connexion La Poste fermée.")
        try:
            raw = _read_line(stream)
        except ValueError as error:
            # Fermer le makefile depuis le thread de contrôle réveille readline() avec
            # ValueError("read of closed file") sur CPython. Pour le consommateur, c'est
            # simplement une fermeture de connexion, pas une erreur de protocole.
            if self._stream is None or getattr(stream, "closed", False):
                raise ConnectionError("Connexion La Poste fermée.") from error
            raise
        if raw.get("op") != "event" or not isinstance(raw.get("event"), dict):
            raise ValueError("Notification La Poste inattendue.")
        event = PosteEvent.from_dict(raw["event"])
        if event.recipient_id != self.recipient_id:
            raise PermissionError("Notification reçue pour un autre destinataire.")
        return event

    def close(self) -> None:
        stream, connection = self._stream, self._socket
        self._stream = None
        self._socket = None

        # shutdown() interrompt immédiatement un receive()/readline() bloqué dans un autre
        # thread. Fermer seulement le makefile peut sinon attendre que ce thread rende la main.
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass

    def __enter__(self) -> "PosteEventSubscription":
        return self.connect()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
