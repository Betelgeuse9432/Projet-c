from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from .envelopes import Channel, MessageEnvelope, MAX_MESSAGE_CHARACTERS

ROUTER_SCHEMA_VERSION = "2"
DEFAULT_MAX_AGENT_HOPS = 8


def iso(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Un horodatage de La Poste doit être timezone-aware.")
    return value.isoformat().replace("+00:00", "Z")

ROUTER_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS router_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channels (
    channel_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    visibility TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_members (
    channel_id TEXT NOT NULL REFERENCES channels(channel_id) ON DELETE CASCADE,
    participant_id TEXT NOT NULL,
    PRIMARY KEY(channel_id, participant_id)
);

CREATE TABLE IF NOT EXISTS routed_messages (
    message_id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES channels(channel_id),
    sender_id TEXT NOT NULL,
    recipient_ids_json TEXT NOT NULL,
    visibility TEXT NOT NULL,
    content_type TEXT NOT NULL,
    content TEXT NOT NULL,
    normalized_content TEXT NOT NULL DEFAULT '',
    reply_to TEXT,
    created_at TEXT NOT NULL,
    thread_id TEXT,
    hop_count INTEGER NOT NULL DEFAULT 0,
    route_proof TEXT
);
CREATE INDEX IF NOT EXISTS idx_routed_messages_channel_time
ON routed_messages(channel_id, created_at, message_id);

CREATE TABLE IF NOT EXISTS route_deliveries (
    message_id TEXT NOT NULL REFERENCES routed_messages(message_id) ON DELETE CASCADE,
    recipient_id TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    delivered_at TEXT,
    result_json TEXT,
    PRIMARY KEY(message_id, recipient_id)
);
"""


class MessageRouter:
    """Transport central : ACL, journal, preuve de routage et livraison par destinataire."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as connection:
            connection.executescript(ROUTER_SCHEMA)
            self._ensure_schema(connection)
            row = connection.execute("SELECT value FROM router_metadata WHERE key='hmac_secret'").fetchone()
            if row is None:
                connection.execute(
                    "INSERT OR IGNORE INTO router_metadata(key,value) VALUES('hmac_secret',?)",
                    (secrets.token_hex(32),),
                )
            connection.execute(
                "INSERT INTO router_metadata(key,value) VALUES('schema_version',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (ROUTER_SCHEMA_VERSION,),
            )

    @staticmethod
    def _ensure_schema(connection: sqlite3.Connection) -> None:
        cols = {row[1] for row in connection.execute("PRAGMA table_info(routed_messages)").fetchall()}
        if "thread_id" not in cols:
            connection.execute("ALTER TABLE routed_messages ADD COLUMN thread_id TEXT")
        if "hop_count" not in cols:
            connection.execute("ALTER TABLE routed_messages ADD COLUMN hop_count INTEGER NOT NULL DEFAULT 0")
        if "route_proof" not in cols:
            connection.execute("ALTER TABLE routed_messages ADD COLUMN route_proof TEXT")
        if "normalized_content" not in cols:
            connection.execute("ALTER TABLE routed_messages ADD COLUMN normalized_content TEXT NOT NULL DEFAULT ''")
            rows = connection.execute("SELECT message_id, content FROM routed_messages").fetchall()
            for row in rows:
                normalized = " ".join(str(row["content"]).strip().split())
                connection.execute("UPDATE routed_messages SET normalized_content=? WHERE message_id=?", (normalized, row["message_id"]))

    @contextmanager
    def _connect(self):
        """Connexion courte : commit/rollback ET fermeture explicite.

        Le context manager natif de sqlite3 ne ferme pas la connexion, ce qui laissait
        des descripteurs ouverts jusqu'au GC lors des tests intensifs.
        """
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    def _secret(self, connection: sqlite3.Connection | None = None) -> bytes:
        if connection is None:
            with self._lock, self._connect() as owned:
                row = owned.execute("SELECT value FROM router_metadata WHERE key='hmac_secret'").fetchone()
        else:
            row = connection.execute("SELECT value FROM router_metadata WHERE key='hmac_secret'").fetchone()
        if row is None:
            raise RuntimeError("Secret du routeur absent.")
        return str(row["value"]).encode("ascii")

    @classmethod
    def _proof_payload(cls, envelope: MessageEnvelope) -> bytes:
        raw = {
            "message_id": envelope.message_id,
            "channel_id": envelope.channel_id,
            "sender_id": envelope.sender_id,
            "recipient_ids": list(envelope.recipient_ids),
            "visibility": envelope.visibility,
            "content_type": envelope.content_type,
            "content": envelope.content,
            "normalized_content": envelope.normalized_content,
            "created_at": envelope.created_at,
            "reply_to": envelope.reply_to,
            "thread_id": envelope.thread_id,
            "hop_count": envelope.hop_count,
        }
        return cls._json(raw).encode("utf-8")

    def _sign(self, envelope: MessageEnvelope, connection: sqlite3.Connection | None = None) -> str:
        return hmac.new(self._secret(connection), self._proof_payload(envelope), hashlib.sha256).hexdigest()

    def register_channel(self, channel: Channel, at: datetime, *, replace_members: bool = False) -> None:
        """Enregistre un canal. Les communautés sont additives par défaut, les privés stricts."""
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT kind, visibility FROM channels WHERE channel_id=?", (channel.channel_id,)
            ).fetchone()
            if row is None:
                connection.execute(
                    "INSERT INTO channels(channel_id, kind, visibility, created_at) VALUES(?, ?, ?, ?)",
                    (channel.channel_id, channel.kind, channel.visibility, iso(at)),
                )
            elif str(row["kind"]) != channel.kind or str(row["visibility"]) != channel.visibility:
                raise ValueError(f"Le canal {channel.channel_id} existe avec un type incompatible.")

            existing = {
                str(item["participant_id"])
                for item in connection.execute(
                    "SELECT participant_id FROM channel_members WHERE channel_id=?", (channel.channel_id,)
                ).fetchall()
            }
            requested = set(channel.members)
            if channel.kind == "private" and existing and existing != requested:
                raise ValueError("Un canal privé existant ne peut pas changer de membres.")
            if replace_members:
                removed = existing - requested
                if removed:
                    marks = ",".join("?" for _ in removed)
                    connection.execute(
                        f"UPDATE route_deliveries SET status='canceled', last_error='recipient_removed_from_channel' "
                        f"WHERE recipient_id IN ({marks}) AND status!='delivered' AND message_id IN "
                        f"(SELECT message_id FROM routed_messages WHERE channel_id=?)",
                        [*sorted(removed), channel.channel_id],
                    )
                connection.execute("DELETE FROM channel_members WHERE channel_id=?", (channel.channel_id,))
                existing = set()
            for member in sorted(requested - existing):
                connection.execute(
                    "INSERT OR IGNORE INTO channel_members(channel_id, participant_id) VALUES(?, ?)",
                    (channel.channel_id, member),
                )

    def channel(self, channel_id: str) -> Channel:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT channel_id, kind, visibility FROM channels WHERE channel_id=?", (channel_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"Canal inconnu : {channel_id}")
            members = connection.execute(
                "SELECT participant_id FROM channel_members WHERE channel_id=? ORDER BY participant_id",
                (channel_id,),
            ).fetchall()
        return Channel(
            channel_id=str(row["channel_id"]),
            kind=str(row["kind"]),
            visibility=str(row["visibility"]),
            members=tuple(str(item["participant_id"]) for item in members),
        )

    def channels_for(self, participant_id: str) -> list[Channel]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT channel_id FROM channel_members WHERE participant_id=? ORDER BY channel_id",
                (participant_id,),
            ).fetchall()
        return [self.channel(str(row["channel_id"])) for row in rows]

    def _row_to_envelope(self, row: sqlite3.Row) -> MessageEnvelope:
        return MessageEnvelope(
            message_id=str(row["message_id"]),
            channel_id=str(row["channel_id"]),
            sender_id=str(row["sender_id"]),
            recipient_ids=tuple(json.loads(row["recipient_ids_json"])),
            visibility=str(row["visibility"]),
            content_type=str(row["content_type"]),
            content=str(row["content"]),
            normalized_content=str(row["normalized_content"] or " ".join(str(row["content"]).strip().split())),
            created_at=str(row["created_at"]),
            reply_to=str(row["reply_to"]) if row["reply_to"] else None,
            thread_id=str(row["thread_id"] or row["message_id"]),
            hop_count=int(row["hop_count"] or 0),
            route_proof=str(row["route_proof"]) if row["route_proof"] else None,
        )

    def message(self, message_id: str) -> MessageEnvelope | None:
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT * FROM routed_messages WHERE message_id=?", (message_id,)).fetchone()
        return self._row_to_envelope(row) if row is not None else None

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
        max_hops: int = DEFAULT_MAX_AGENT_HOPS,
    ) -> MessageEnvelope:
        raw_content = str(content)
        normalized = " ".join(raw_content.strip().split())
        if not normalized:
            raise ValueError("Le message est vide.")
        if len(raw_content) > MAX_MESSAGE_CHARACTERS:
            raise ValueError(f"Message trop long (>{MAX_MESSAGE_CHARACTERS} caractères) ; aucun tronquage silencieux n'est autorisé.")
        channel = self.channel(channel_id)
        if sender_id not in channel.members:
            raise PermissionError(f"{sender_id!r} n'est pas membre de {channel_id!r}.")
        recipients = tuple(member for member in channel.members if member != sender_id)
        if not recipients:
            raise ValueError("Aucun destinataire dans ce canal.")
        stable_id = message_id or f"msg_{uuid.uuid4().hex}"

        with self._lock, self._connect() as connection:
            existing = connection.execute("SELECT * FROM routed_messages WHERE message_id=?", (stable_id,)).fetchone()
            if existing is not None:
                envelope = self._row_to_envelope(existing)
                expected = (channel_id, sender_id, raw_content, reply_to, content_type)
                actual = (envelope.channel_id, envelope.sender_id, envelope.content, envelope.reply_to, envelope.content_type)
                if actual != expected:
                    raise ValueError("message_id déjà routé avec un contenu ou un contexte différent.")
                return envelope

            parent = None
            if reply_to is not None:
                parent = connection.execute("SELECT * FROM routed_messages WHERE message_id=?", (reply_to,)).fetchone()
                if parent is None:
                    raise ValueError("reply_to pointe vers un message inconnu du routeur.")
                if str(parent["channel_id"]) != channel.channel_id:
                    raise PermissionError("Une réponse ne peut pas changer de canal.")
            thread_id = stable_id if parent is None else str(parent["thread_id"] or parent["message_id"])
            hop_count = 0 if reset_hops else (int(parent["hop_count"] or 0) + 1 if parent is not None else 1)
            if hop_count > max_hops:
                raise RuntimeError(
                    f"Budget anti-boucle dépassé pour le thread {thread_id}: hop_count={hop_count}>{max_hops}."
                )
            unsigned = MessageEnvelope(
                message_id=stable_id,
                channel_id=channel.channel_id,
                sender_id=sender_id,
                recipient_ids=recipients,
                visibility=channel.visibility,
                content_type=content_type,
                content=raw_content,
                normalized_content=normalized,
                created_at=iso(at),
                reply_to=reply_to,
                thread_id=thread_id,
                hop_count=hop_count,
            )
            proof = self._sign(unsigned, connection)
            envelope = MessageEnvelope(**{**unsigned.to_dict(), "recipient_ids": unsigned.recipient_ids, "route_proof": proof})
            cursor = connection.execute(
                "INSERT OR IGNORE INTO routed_messages(message_id, channel_id, sender_id, recipient_ids_json, "
                "visibility, content_type, content, normalized_content, reply_to, created_at, thread_id, hop_count, route_proof) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    envelope.message_id, envelope.channel_id, envelope.sender_id,
                    self._json(list(envelope.recipient_ids)), envelope.visibility, envelope.content_type,
                    envelope.content, envelope.normalized_content, envelope.reply_to, envelope.created_at, envelope.thread_id,
                    envelope.hop_count, envelope.route_proof,
                ),
            )
            if cursor.rowcount == 1:
                connection.executemany(
                    "INSERT OR IGNORE INTO route_deliveries(message_id, recipient_id, status) VALUES(?, ?, 'pending')",
                    [(envelope.message_id, recipient) for recipient in envelope.recipient_ids],
                )
                return envelope

            # Un autre processus a gagné la course sur le même ID stable entre le SELECT et
            # l'INSERT. On relit l'enveloppe canonique et on applique la même vérification
            # d'idempotence que dans le chemin normal.
            winner_row = connection.execute(
                "SELECT * FROM routed_messages WHERE message_id=?", (stable_id,)
            ).fetchone()
            if winner_row is None:
                raise RuntimeError("Publication concurrente incohérente : message stable introuvable.")
            winner = self._row_to_envelope(winner_row)
            expected = (channel_id, sender_id, raw_content, reply_to, content_type)
            actual = (winner.channel_id, winner.sender_id, winner.content, winner.reply_to, winner.content_type)
            if actual != expected:
                raise ValueError("message_id déjà routé avec un contenu ou un contexte différent.")
            return winner

    def integrity_check(self) -> dict[str, Any]:
        with self._lock, self._connect() as connection:
            rows = [str(row[0]) for row in connection.execute("PRAGMA integrity_check").fetchall()]
            foreign = [tuple(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()]
        return {"ok": rows == ["ok"] and not foreign, "integrity": rows, "foreign_key_violations": foreign}

    def backup_to(self, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            source = sqlite3.connect(self.path, timeout=15)
            target = sqlite3.connect(destination)
            try:
                source.backup(target)
                target.commit()
            finally:
                target.close()
                source.close()
        return destination

    def history(
        self, channel_id: str, limit: int = 100, *, principal_id: str
    ) -> list[MessageEnvelope]:
        channel = self.channel(channel_id)
        if principal_id not in channel.members:
            raise PermissionError(f"{principal_id!r} n'a pas accès à l'historique de {channel_id!r}.")
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM routed_messages WHERE channel_id=? ORDER BY created_at DESC, message_id DESC LIMIT ?",
                (channel_id, max(1, int(limit))),
            ).fetchall()
        return [self._row_to_envelope(row) for row in reversed(rows)]

    def can_receive(self, envelope: MessageEnvelope, recipient_id: str) -> bool:
        try:
            channel = self.channel(envelope.channel_id)
        except ValueError:
            return False
        return (
            recipient_id in envelope.recipient_ids
            and recipient_id in channel.members
            and envelope.sender_id in channel.members
            and envelope.visibility == channel.visibility
        )

    def verify_delivery(self, envelope: MessageEnvelope, recipient_id: str) -> bool:
        if not self.can_receive(envelope, recipient_id) or not envelope.route_proof:
            return False
        stored = self.message(envelope.message_id)
        if stored is None or stored.to_dict() != envelope.to_dict():
            return False
        expected = self._sign(MessageEnvelope(**{**envelope.to_dict(), "recipient_ids": envelope.recipient_ids, "route_proof": None}))
        return hmac.compare_digest(expected, envelope.route_proof)

    def pending_messages(self, recipient_ids: set[str] | None = None) -> list[MessageEnvelope]:
        with self._lock, self._connect() as connection:
            if recipient_ids:
                marks = ",".join("?" for _ in recipient_ids)
                rows = connection.execute(
                    f"SELECT DISTINCT rm.* FROM routed_messages rm JOIN route_deliveries rd ON rd.message_id=rm.message_id "
                    f"WHERE rd.status IN ('pending','failed') AND rd.recipient_id IN ({marks}) ORDER BY rm.created_at, rm.message_id",
                    list(sorted(recipient_ids)),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT DISTINCT rm.* FROM routed_messages rm JOIN route_deliveries rd ON rd.message_id=rm.message_id "
                    "WHERE rd.status IN ('pending','failed') ORDER BY rm.created_at, rm.message_id"
                ).fetchall()
        return [self._row_to_envelope(row) for row in rows]

    def pending_recipients(self, message_id: str) -> list[str]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT recipient_id FROM route_deliveries WHERE message_id=? AND status IN ('pending','failed') ORDER BY recipient_id",
                (message_id,),
            ).fetchall()
        return [str(row["recipient_id"]) for row in rows]

    def mark_delivery(
        self, message_id: str, recipient_id: str, *, status: str, at: datetime,
        result: dict[str, Any] | None = None, error: str | None = None,
    ) -> None:
        if status not in {"delivered", "failed"}:
            raise ValueError("Statut de livraison routeur invalide.")
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE route_deliveries SET status=?, attempts=attempts+1, last_error=?, delivered_at=?, result_json=? "
                "WHERE message_id=? AND recipient_id=?",
                (
                    status, error[:1000] if error else None, iso(at) if status == "delivered" else None,
                    self._json(result) if result is not None else None, message_id, recipient_id,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("Livraison routeur inconnue.")
