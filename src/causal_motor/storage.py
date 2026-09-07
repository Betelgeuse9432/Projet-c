from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .definitions import ModelDefinition
from codec_protocol.compact import compact_decision_record, compact_intent, compact_semantic_frame
from .models import Job, iso


SCHEMA_VERSION = "3"

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS variable_state (
    variable_id TEXT PRIMARY KEY,
    latent_value REAL NOT NULL,
    confidence REAL NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(occurred_at);

CREATE TABLE IF NOT EXISTS variable_changes (
    change_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER REFERENCES events(event_id),
    occurred_at TEXT NOT NULL,
    variable_id TEXT NOT NULL,
    before_latent REAL NOT NULL,
    after_latent REAL NOT NULL,
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_changes_variable ON variable_changes(variable_id, change_id);

CREATE TABLE IF NOT EXISTS memories (
    memory_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    salience REAL NOT NULL,
    valence REAL NOT NULL,
    confidence REAL NOT NULL,
    tags_json TEXT NOT NULL,
    source_event_id INTEGER REFERENCES events(event_id),
    created_at TEXT NOT NULL,
    last_accessed_at TEXT,
    access_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS relationships (
    actor_id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    values_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS goals (
    goal_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    priority REAL NOT NULL,
    progress REAL NOT NULL,
    urgency REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expectations (
    expectation_id TEXT PRIMARY KEY,
    expected_event_type TEXT NOT NULL,
    actor_id TEXT,
    description TEXT NOT NULL,
    importance REAL NOT NULL,
    created_at TEXT NOT NULL,
    not_before_at TEXT NOT NULL,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL,
    resolved_at TEXT,
    source_event_id INTEGER REFERENCES events(event_id)
);
CREATE INDEX IF NOT EXISTS idx_expectations_status_due ON expectations(status, due_at);

CREATE TABLE IF NOT EXISTS llm_jobs (
    job_id TEXT PRIMARY KEY,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    snapshot_revision INTEGER NOT NULL,
    causal_seq INTEGER NOT NULL DEFAULT 0,
    request_json TEXT NOT NULL,
    response_json TEXT,
    created_at TEXT NOT NULL,
    exported_at TEXT,
    completed_at TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON llm_jobs(status, causal_seq, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_causal_seq ON llm_jobs(causal_seq);

CREATE TABLE IF NOT EXISTS outbound_messages (
    message_id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    text TEXT NOT NULL,
    reason TEXT NOT NULL,
    expect_reply INTEGER NOT NULL,
    expectation_importance REAL NOT NULL,
    created_at TEXT NOT NULL,
    delivered_at TEXT
);

CREATE TABLE IF NOT EXISTS inbound_deliveries (
    message_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    envelope_hash TEXT NOT NULL,
    received_at TEXT NOT NULL,
    processed_at TEXT,
    result_json TEXT,
    PRIMARY KEY(message_id, recipient_id)
);

CREATE TABLE IF NOT EXISTS llm_applications (
    job_id TEXT PRIMARY KEY REFERENCES llm_jobs(job_id) ON DELETE CASCADE,
    response_hash TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    result_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_evidence (
    evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER REFERENCES events(event_id),
    signals_json TEXT NOT NULL,
    weight REAL NOT NULL,
    created_at TEXT NOT NULL,
    consumed_at TEXT
);
"""


class _ConnectionLease:
    """Context manager that reuses the current Storage transaction when present."""

    def __init__(self, storage: "Storage"):
        self.storage = storage
        self.connection = getattr(storage._local, "connection", None)
        self.owner = self.connection is None
        if self.owner:
            self.connection = storage._open_connection()

    def __enter__(self) -> sqlite3.Connection:
        return self.connection

    def __exit__(self, exc_type, exc, tb) -> bool:
        if not self.owner:
            return False
        try:
            if exc_type is None:
                self.connection.commit()
            else:
                self.connection.rollback()
        finally:
            self.connection.close()
        return False


class Storage:
    def __init__(self, path: Path, *, default_private_channel: str = "legacy:private"):
        self.path = path
        self.default_private_channel = default_private_channel
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._local = threading.local()
        with self._connect() as connection:
            connection.executescript(SCHEMA)
            self._ensure_v07_schema(connection)

    def _ensure_v07_schema(self, connection: sqlite3.Connection) -> None:
        """Migration additive de provenance des messages/mémoires pour le routeur v0.7."""
        memory_columns = {row[1] for row in connection.execute("PRAGMA table_info(memories)").fetchall()}
        if "visibility" not in memory_columns:
            connection.execute("ALTER TABLE memories ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'")
        if "channel_id" not in memory_columns:
            legacy = self.default_private_channel.replace("'", "''")
            connection.execute(f"ALTER TABLE memories ADD COLUMN channel_id TEXT NOT NULL DEFAULT '{legacy}'")
        if "source_sender_id" not in memory_columns:
            connection.execute("ALTER TABLE memories ADD COLUMN source_sender_id TEXT")

        outbound_columns = {row[1] for row in connection.execute("PRAGMA table_info(outbound_messages)").fetchall()}
        if "channel_id" not in outbound_columns:
            legacy = self.default_private_channel.replace("'", "''")
            connection.execute(f"ALTER TABLE outbound_messages ADD COLUMN channel_id TEXT NOT NULL DEFAULT '{legacy}'")
        if "visibility" not in outbound_columns:
            connection.execute("ALTER TABLE outbound_messages ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'")
        if "reply_to_message_id" not in outbound_columns:
            connection.execute("ALTER TABLE outbound_messages ADD COLUMN reply_to_message_id TEXT")
        if "routed_message_id" not in outbound_columns:
            connection.execute("ALTER TABLE outbound_messages ADD COLUMN routed_message_id TEXT")

        expectation_columns = {row[1] for row in connection.execute("PRAGMA table_info(expectations)").fetchall()}
        if "source_message_id" not in expectation_columns:
            connection.execute("ALTER TABLE expectations ADD COLUMN source_message_id TEXT")
        if "thread_id" not in expectation_columns:
            connection.execute("ALTER TABLE expectations ADD COLUMN thread_id TEXT")

        job_columns = {row[1] for row in connection.execute("PRAGMA table_info(llm_jobs)").fetchall()}
        if "causal_seq" not in job_columns:
            connection.execute("ALTER TABLE llm_jobs ADD COLUMN causal_seq INTEGER NOT NULL DEFAULT 0")
            rows = connection.execute("SELECT job_id FROM llm_jobs ORDER BY created_at, rowid").fetchall()
            for seq, row in enumerate(rows, 1):
                connection.execute("UPDATE llm_jobs SET causal_seq=? WHERE job_id=?", (seq, row["job_id"]))
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_causal_seq ON llm_jobs(causal_seq)")
        connection.execute(
            "INSERT INTO metadata(key,value) VALUES('schema_version',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (SCHEMA_VERSION,),
        )

    def _open_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _connect(self) -> _ConnectionLease:
        return _ConnectionLease(self)

    @contextmanager
    def transaction(self):
        """Atomic unit-of-work reused transparently by all Storage methods on this thread."""
        existing = getattr(self._local, "connection", None)
        if existing is not None:
            yield existing
            return
        connection = self._open_connection()
        self._local.connection = connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            self._local.connection = None
            connection.close()

    def integrity_check(self) -> dict[str, Any]:
        with self._lock, self._connect() as connection:
            rows = [str(row[0]) for row in connection.execute("PRAGMA integrity_check").fetchall()]
            foreign = [tuple(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()]
        return {"ok": rows == ["ok"] and not foreign, "integrity": rows, "foreign_key_violations": foreign}

    def backup_to(self, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            source = self._open_connection()
            target = sqlite3.connect(destination)
            try:
                source.backup(target)
                target.commit()
            finally:
                target.close()
                source.close()
        return destination

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    def bootstrap(
        self,
        model: ModelDefinition,
        genesis: dict[str, Any],
        at: datetime,
    ) -> bool:
        """Crée une instance d’entité une seule fois. Retourne False si elle existait déjà."""
        model.validate_genesis(genesis, str(genesis["subject_id"]))
        at_iso = iso(at)
        genesis_hash = hashlib.sha256(self._json(genesis).encode("utf-8")).hexdigest()
        latent_values = model.latent_genesis(genesis)
        with self._lock, self._connect() as connection:
            existing = connection.execute(
                "SELECT value FROM metadata WHERE key='subject_id'"
            ).fetchone()
            if existing:
                if existing["value"] != genesis["subject_id"]:
                    raise ValueError("La base existe mais appartient à un autre sujet.")
                fingerprint = connection.execute(
                    "SELECT value FROM metadata WHERE key='model_fingerprint'"
                ).fetchone()
                if fingerprint and fingerprint["value"] != model.fingerprint:
                    if fingerprint["value"] == model.legacy_fingerprint:
                        connection.execute(
                            "UPDATE metadata SET value=? WHERE key='model_fingerprint'", (model.fingerprint,)
                        )
                        connection.execute(
                            "INSERT INTO events(occurred_at, kind, source, payload_json) VALUES(?, 'model_fingerprint_canonicalized', 'migration', ?)",
                            (at_iso, self._json({"old": fingerprint["value"], "new": model.fingerprint})),
                        )
                    else:
                        raise ValueError(
                            "Le modèle a changé après la genèse. Une migration explicite est requise."
                        )
                return False

            metadata = {
                "subject_id": str(genesis["subject_id"]),
                "display_name": str(genesis.get("display_name", genesis.get("subject_id", "agent"))),
                "model_id": model.model_id,
                "model_version": model.version,
                "model_fingerprint": model.fingerprint,
                "genesis_hash": genesis_hash,
                "created_at": at_iso,
                "last_consolidation_at": at_iso,
                "state_updated_at": at_iso,
                "state_revision": "0",
            }
            connection.executemany(
                "INSERT INTO metadata(key, value) VALUES(?, ?)", metadata.items()
            )
            connection.executemany(
                "INSERT INTO variable_state(variable_id, latent_value, confidence, updated_at) "
                "VALUES(?, ?, 1.0, ?)",
                [(key, value, at_iso) for key, value in latent_values.items()],
            )
            for relation in genesis.get("relationships", []):
                connection.execute(
                    "INSERT INTO relationships(actor_id, label, values_json, updated_at) "
                    "VALUES(?, ?, ?, ?)",
                    (
                        relation["actor_id"],
                        relation["label"],
                        self._json(relation["values"]),
                        at_iso,
                    ),
                )
            for goal in genesis.get("goals", []):
                connection.execute(
                    "INSERT INTO goals(goal_id, title, status, priority, progress, urgency, created_at, updated_at) "
                    "VALUES(?, ?, 'active', ?, ?, ?, ?, ?)",
                    (
                        goal["goal_id"], goal["title"], goal["priority"],
                        goal["progress"], goal["urgency"], at_iso, at_iso,
                    ),
                )
            connection.execute(
                "INSERT INTO events(occurred_at, kind, source, payload_json) VALUES(?, 'genesis', 'system', ?)",
                (at_iso, self._json({"model_version": model.version, "genesis_hash": genesis_hash})),
            )
        return True

    def migrate_additive_model(
        self,
        model: ModelDefinition,
        genesis: dict[str, Any],
        at: datetime,
        *,
        allowed_from: set[str] | None = None,
        previous_model: ModelDefinition | None = None,
    ) -> dict[str, Any]:
        """Migration sûre réservée aux évolutions additives explicitement autorisées.

        Les valeurs existantes ne sont jamais recalculées. Seules les nouvelles variables
        sont initialisées depuis la genèse du nouveau modèle. Les changements destructifs
        restent refusés et exigent une migration dédiée.
        """
        model.validate_genesis(genesis, str(genesis["subject_id"]))
        at_iso = iso(at)
        with self._lock, self._connect() as connection:
            subject = connection.execute(
                "SELECT value FROM metadata WHERE key='subject_id'"
            ).fetchone()
            if subject is None:
                raise RuntimeError("La base n'est pas initialisée.")
            if str(subject["value"]) != str(genesis["subject_id"]):
                raise ValueError("La base appartient à un autre sujet.")
            old_version_row = connection.execute(
                "SELECT value FROM metadata WHERE key='model_version'"
            ).fetchone()
            old_version = str(old_version_row["value"]) if old_version_row else ""
            if allowed_from is not None and old_version not in allowed_from:
                raise ValueError(
                    f"Migration additive non autorisée depuis le modèle {old_version!r}."
                )
            rows = connection.execute(
                "SELECT variable_id FROM variable_state ORDER BY variable_id"
            ).fetchall()
            existing = {str(row["variable_id"]) for row in rows}
            target = set(model.variables)
            removed = existing - target
            if removed:
                raise ValueError(
                    f"Migration destructive refusée ; variables absentes du nouveau modèle : {sorted(removed)}"
                )
            missing = sorted(target - existing)
            if previous_model is None:
                raise ValueError(
                    "Migration additive refusée sans définition canonique du modèle précédent."
                )
            if previous_model.version != old_version:
                raise ValueError(
                    f"Définition historique incohérente : attendue {old_version!r}, reçue {previous_model.version!r}."
                )
            if set(previous_model.variables) != existing:
                raise ValueError(
                    "La définition historique ne correspond pas exactement aux variables stockées."
                )
            changed_definitions = [
                variable_id for variable_id in sorted(existing)
                if previous_model.variables[variable_id] != model.variables.get(variable_id)
            ]
            if changed_definitions:
                raise ValueError(
                    "Migration additive refusée : définition modifiée pour " + ", ".join(changed_definitions)
                )
            old_couplings = set(previous_model.couplings)
            new_couplings = set(model.couplings)
            if not old_couplings.issubset(new_couplings):
                raise ValueError("Migration additive refusée : un couplage existant a été supprimé ou modifié.")
            added_set = set(missing)
            unsafe_new_couplings = [
                coupling for coupling in (new_couplings - old_couplings)
                if coupling.source not in added_set and coupling.target not in added_set
            ]
            if unsafe_new_couplings:
                raise ValueError(
                    "Migration additive refusée : nouveau couplage entre variables préexistantes."
                )
            latent = model.latent_genesis(genesis)
            for variable_id in missing:
                connection.execute(
                    "INSERT INTO variable_state(variable_id, latent_value, confidence, updated_at) "
                    "VALUES(?, ?, 1.0, ?)",
                    (variable_id, float(latent[variable_id]), at_iso),
                )
            connection.execute(
                "INSERT INTO metadata(key,value) VALUES('model_version',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (model.version,),
            )
            connection.execute(
                "INSERT INTO metadata(key,value) VALUES('model_fingerprint',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (model.fingerprint,),
            )
            connection.execute(
                "UPDATE metadata SET value=? WHERE key='state_updated_at'", (at_iso,)
            )
            if missing:
                connection.execute(
                    "UPDATE metadata SET value=CAST(CAST(value AS INTEGER)+1 AS TEXT) "
                    "WHERE key='state_revision'"
                )
            payload = {
                "from_model_version": old_version,
                "to_model_version": model.version,
                "added_variables": missing,
                "preserved_variables": len(existing),
            }
            connection.execute(
                "INSERT INTO events(occurred_at, kind, source, payload_json) "
                "VALUES(?, 'model_migrated', 'system', ?)",
                (at_iso, self._json(payload)),
            )
        return payload

    def validate_instance_identity(
        self, *, subject_id: str, model_id: str, genesis_subject_id: str,
        genesis_hash: str | None = None,
    ) -> None:
        stored_subject = self.metadata("subject_id")
        if stored_subject != subject_id:
            raise ValueError(
                f"Identité incohérente : config subject_id={subject_id!r}, base={stored_subject!r}."
            )
        if genesis_subject_id != subject_id:
            raise ValueError(
                f"Identité incohérente : la genèse appartient à {genesis_subject_id!r}, pas à {subject_id!r}."
            )
        stored_model = self.metadata("model_id")
        if stored_model != model_id:
            raise ValueError(
                f"Modèle incohérent : config modèle={model_id!r}, base={stored_model!r}."
            )
        if genesis_hash is not None:
            stored_genesis_hash = self.metadata("genesis_hash")
            if stored_genesis_hash != genesis_hash:
                raise ValueError(
                    "Intégrité de Genèse violée : le fichier de Genèse a changé après T0. "
                    "Une migration de Genèse explicite et journalisée est requise."
                )

    def metadata(self, key: str) -> str:
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        if row is None:
            raise RuntimeError("La base n'est pas initialisée. Lance `init`.")
        return str(row["value"])

    def state_revision(self) -> int:
        return int(self.metadata("state_revision"))

    def state_updated_at(self) -> str:
        return self.metadata("state_updated_at")

    def set_metadata(self, key: str, value: str) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO metadata(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def latent_state(self) -> dict[str, float]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT variable_id, latent_value FROM variable_state ORDER BY variable_id"
            ).fetchall()
        if not rows:
            raise RuntimeError("La base n'est pas initialisée. Lance `init`.")
        return {row["variable_id"]: float(row["latent_value"]) for row in rows}

    def commit_latent_state(
        self,
        values: dict[str, float],
        at: datetime,
        *,
        reason: str,
        event_id: int | None = None,
    ) -> int:
        at_iso = iso(at)
        changed = 0
        with self._lock, self._connect() as connection:
            current_rows = connection.execute(
                "SELECT variable_id, latent_value FROM variable_state"
            ).fetchall()
            current = {row["variable_id"]: float(row["latent_value"]) for row in current_rows}
            if set(current) != set(values):
                raise ValueError("L'état proposé ne correspond pas au modèle initialisé.")
            for variable_id, after in values.items():
                before = current[variable_id]
                if abs(after - before) <= 1e-12:
                    continue
                connection.execute(
                    "UPDATE variable_state SET latent_value=?, updated_at=?, version=version+1 "
                    "WHERE variable_id=?",
                    (float(after), at_iso, variable_id),
                )
                connection.execute(
                    "INSERT INTO variable_changes(event_id, occurred_at, variable_id, before_latent, after_latent, reason) "
                    "VALUES(?, ?, ?, ?, ?, ?)",
                    (event_id, at_iso, variable_id, before, float(after), reason),
                )
                changed += 1
            connection.execute(
                "UPDATE metadata SET value=? WHERE key='state_updated_at'", (at_iso,)
            )
            if changed:
                connection.execute(
                    "UPDATE metadata SET value=CAST(CAST(value AS INTEGER)+1 AS TEXT) "
                    "WHERE key='state_revision'"
                )
        return changed

    def add_event(
        self,
        kind: str,
        source: str,
        payload: dict[str, Any],
        at: datetime,
    ) -> int:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO events(occurred_at, kind, source, payload_json) VALUES(?, ?, ?, ?)",
                (iso(at), kind, source, self._json(payload)),
            )
            return int(cursor.lastrowid)

    def recent_events(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT event_id, occurred_at, kind, source, payload_json "
                "FROM events ORDER BY event_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "event_id": row["event_id"], "occurred_at": row["occurred_at"],
                "kind": row["kind"], "source": row["source"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in reversed(rows)
        ]


    def recent_events_by_kind(
        self, kind: str, *, limit: int = 20, before_event_id: int | None = None
    ) -> list[dict[str, Any]]:
        query = (
            "SELECT event_id, occurred_at, kind, source, payload_json FROM events "
            "WHERE kind=?"
        )
        params: list[Any] = [kind]
        if before_event_id is not None:
            query += " AND event_id<?"
            params.append(int(before_event_id))
        query += " ORDER BY event_id DESC LIMIT ?"
        params.append(int(limit))
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [
            {
                "event_id": row["event_id"],
                "occurred_at": row["occurred_at"],
                "kind": row["kind"],
                "source": row["source"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in reversed(rows)
        ]

    def recent_dialogue(
        self,
        actor_id: str,
        *,
        limit: int = 8,
        before_event_id: int | None = None,
        channel_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Contexte conversationnel autorisé par canal.

        Privé : dialogue dyadique avec actor_id.
        Communauté : transcript récent du canal entier, avec speaker réel pour chaque tour.
        """
        if limit <= 0:
            return []
        community = bool(channel_id and channel_id.startswith("community:"))
        with self._lock, self._connect() as connection:
            params: list[Any] = []
            query = (
                "SELECT event_id, occurred_at, kind, source, payload_json FROM events "
                "WHERE kind IN ('message_received','user_message')"
            )
            if not community:
                query += " AND (source=? OR kind='message_received')"
                params.append(actor_id)
            if before_event_id is not None:
                query += " AND event_id<?"
                params.append(int(before_event_id))
            query += " ORDER BY event_id DESC LIMIT ?"
            params.append(max(limit * 8, 64))
            rows = connection.execute(query, params).fetchall()

            if community:
                outbound_query = (
                    "SELECT message_id, delivered_at, text, channel_id FROM outbound_messages "
                    "WHERE delivered_at IS NOT NULL AND channel_id=? ORDER BY delivered_at DESC LIMIT ?"
                )
                agent_rows = connection.execute(outbound_query, (channel_id, max(limit * 8, 64))).fetchall()
            else:
                outbound_query = (
                    "SELECT message_id, delivered_at, text, channel_id FROM outbound_messages "
                    "WHERE actor_id=? AND delivered_at IS NOT NULL"
                )
                outbound_params: list[Any] = [actor_id]
                if channel_id is not None:
                    outbound_query += " AND channel_id=?"
                    outbound_params.append(channel_id)
                outbound_query += " ORDER BY delivered_at DESC LIMIT ?"
                outbound_params.append(max(limit * 4, 32))
                agent_rows = connection.execute(outbound_query, outbound_params).fetchall()

        items: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            if row["kind"] == "message_received":
                envelope = payload.get("envelope", {}) if isinstance(payload, dict) else {}
                if channel_id is not None and str(envelope.get("channel_id", "")) != channel_id:
                    continue
                speaker = str(envelope.get("sender_id", ""))
                if not community and speaker != actor_id:
                    continue
                text = str(envelope.get("normalized_content") or " ".join(str(envelope.get("content", "")).split()))[:4000]
                occurred_at = str(envelope.get("created_at") or row["occurred_at"])
                message_id = envelope.get("message_id")
            else:
                legacy_channel = self.default_private_channel
                if community or (channel_id is not None and channel_id != legacy_channel):
                    continue
                speaker = actor_id
                text = " ".join(str(payload.get("text", "")).split())[:4000]
                occurred_at = str(row["occurred_at"])
                message_id = None
            if text:
                item = {"speaker": speaker, "text": text, "occurred_at": occurred_at, "event_id": int(row["event_id"])}
                if message_id:
                    item["message_id"] = str(message_id)
                items.append(item)

        subject_id = self.metadata("subject_id")
        for row in agent_rows:
            text = str(row["text"])[:4000]
            if text:
                items.append({"speaker": subject_id, "text": text, "occurred_at": row["delivered_at"], "message_id": str(row["message_id"])})
        # occurred_at est ISO UTC ; event_id/message_id servent de tie-break déterministe.
        items.sort(key=lambda item: (str(item["occurred_at"]), int(item.get("event_id", 10**18)), str(item.get("message_id", ""))))
        return items[-limit:]

    def recent_communicative_decisions(
        self,
        actor_id: str,
        *,
        limit: int = 4,
        before_event_id: int | None = None,
        channel_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retourne les dernières décisions de communication déjà verbalisées pour cet acteur.

        Contrairement à recent_dialogue(), ceci expose au noyau sa propre décision antérieure
        afin qu'il puisse expliquer pourquoi une phrase a été produite sans inventer une
        motivation a posteriori.
        """
        if limit <= 0:
            return []
        cutoff = None
        with self._lock, self._connect() as connection:
            if before_event_id is not None:
                row = connection.execute(
                    "SELECT occurred_at FROM events WHERE event_id=?", (int(before_event_id),)
                ).fetchone()
                cutoff = str(row["occurred_at"]) if row else None
            if cutoff is None:
                rows = connection.execute(
                    "SELECT job_id, request_json, response_json, created_at, completed_at FROM llm_jobs "
                    "WHERE task='encode_message' AND completed_at IS NOT NULL "
                    "ORDER BY completed_at DESC LIMIT ?", (max(limit * 6, 24),)
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT job_id, request_json, response_json, created_at, completed_at FROM llm_jobs "
                    "WHERE task='encode_message' AND completed_at IS NOT NULL AND completed_at<? "
                    "ORDER BY completed_at DESC LIMIT ?", (cutoff, max(limit * 6, 24))
                ).fetchall()
            perception_query = (
                "SELECT event_id, payload_json FROM events WHERE kind='self_utterance_perceived'"
            )
            perception_params: list[Any] = []
            if before_event_id is not None:
                perception_query += " AND event_id<?"
                perception_params.append(int(before_event_id))
            perception_query += " ORDER BY event_id DESC LIMIT ?"
            perception_params.append(max(limit * 12, 48))
            perception_rows = connection.execute(perception_query, perception_params).fetchall()

        perceptions_by_job: dict[str, dict[str, Any]] = {}
        for perception_row in perception_rows:
            try:
                payload = json.loads(perception_row["payload_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            source_job = str(payload.get("source_encode_job", "")) if isinstance(payload, dict) else ""
            if source_job and source_job not in perceptions_by_job:
                perceptions_by_job[source_job] = payload

        result: list[dict[str, Any]] = []
        for row in rows:
            try:
                request = json.loads(row["request_json"])
                response = json.loads(row["response_json"]) if row["response_json"] else {}
            except (TypeError, json.JSONDecodeError):
                continue
            trigger = request.get("trigger", {}) if isinstance(request, dict) else {}
            if str(trigger.get("actor_id", "")) != actor_id:
                continue
            if channel_id is not None and str(trigger.get("channel_id", self.default_private_channel)) != channel_id:
                continue
            decision = request.get("decision", {}) if isinstance(request, dict) else {}
            intent = decision.get("communicative_intent", {}) if isinstance(decision, dict) else {}
            output = response.get("output", {}) if isinstance(response, dict) else {}
            text = str(output.get("text", "")) if isinstance(output, dict) else ""
            self_perception = perceptions_by_job.get(str(row["job_id"]), {})
            compact_record = compact_decision_record({
                "communicative_intent": intent if isinstance(intent, dict) else {},
                "text": " ".join(text.split())[:4000],
                "self_perception": {
                    "spoken_text": str(self_perception.get("spoken_text", "")),
                    "self_decoded": self_perception.get("self_decoded", {}),
                    "expression_alignment": self_perception.get("expression_alignment", {}),
                } if self_perception else {},
                "completed_at": str(row["completed_at"]),
            })
            compact_record.update({
                "job_id": str(row["job_id"]),
                "text": compact_record.get("spoken_text", ""),
                "created_at": str(row["created_at"]),
            })
            result.append(compact_record)
            if len(result) >= limit:
                break
        return list(reversed(result))

    def last_event(self, kind: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT event_id, occurred_at, kind, source, payload_json FROM events "
                "WHERE kind=? ORDER BY event_id DESC LIMIT 1", (kind,)
            ).fetchone()
        if row is None:
            return None
        return {
            "event_id": row["event_id"], "occurred_at": row["occurred_at"],
            "kind": row["kind"], "source": row["source"],
            "payload": json.loads(row["payload_json"]),
        }

    def add_memory(
        self,
        kind: str,
        content: str,
        *,
        salience: float,
        valence: float,
        confidence: float,
        tags: Iterable[str],
        source_event_id: int | None,
        at: datetime,
        visibility: str = "private",
        channel_id: str | None = None,
        source_sender_id: str | None = None,
    ) -> int:
        cleaned = " ".join(content.strip().split())
        if not cleaned:
            raise ValueError("Un souvenir ne peut pas être vide.")
        channel_id = channel_id or self.default_private_channel
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO memories(kind, content, salience, valence, confidence, tags_json, "
                "source_event_id, created_at, visibility, channel_id, source_sender_id) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    kind, cleaned[:2000], min(1.0, max(0.0, salience)),
                    min(1.0, max(-1.0, valence)), min(1.0, max(0.0, confidence)),
                    self._json(sorted(set(tags))), source_event_id, iso(at), visibility, channel_id, source_sender_id,
                ),
            )
            return int(cursor.lastrowid)

    def relevant_memories(
        self, query: str, limit: int = 8, *, visibility: str | None = None,
        channel_id: str | None = None, at: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Récupération cognitive. Contrairement à peek_memories(), cet accès est causal.

        Aucun plafond arbitraire sur les 250 dernières mémoires : une mémoire ancienne reste
        récupérable. L'horodatage d'accès vient exclusivement de l'horloge causale fournie.
        """
        words = {
            word.strip(".,!?;:'\"()[]{}-").lower()
            for word in query.split() if len(word.strip()) >= 4
        }
        with self._lock, self._connect() as connection:
            rows = connection.execute("SELECT * FROM memories ORDER BY memory_id DESC").fetchall()
            ranked: list[tuple[float, sqlite3.Row]] = []
            for row in rows:
                if visibility == "community" and str(row["visibility"]) != "community":
                    continue
                if visibility == "private" and channel_id and str(row["visibility"]) == "private" and str(row["channel_id"]) != channel_id:
                    continue
                memory_words = set(str(row["content"]).lower().split())
                overlap = len(words & memory_words)
                score = (
                    float(row["salience"]) + 0.18 * overlap
                    + 0.05 * float(row["confidence"]) - 0.005 * int(row["access_count"])
                )
                ranked.append((score, row))
            selected = sorted(ranked, key=lambda pair: (pair[0], int(pair[1]["memory_id"])), reverse=True)[:max(0, int(limit))]
            if selected and at is not None:
                ids = [int(row["memory_id"]) for _, row in selected]
                marks = ",".join("?" for _ in ids)
                connection.execute(
                    f"UPDATE memories SET access_count=access_count+1, last_accessed_at=? "
                    f"WHERE memory_id IN ({marks})", [iso(at), *ids],
                )
        return [self._memory_row(row) for _, row in selected]

    @staticmethod
    def _memory_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "memory_id": row["memory_id"], "kind": row["kind"],
            "content": row["content"], "salience": row["salience"],
            "valence": row["valence"], "confidence": row["confidence"],
            "tags": json.loads(row["tags_json"]), "created_at": row["created_at"],
            "last_accessed_at": row["last_accessed_at"], "access_count": row["access_count"],
            "visibility": row["visibility"], "channel_id": row["channel_id"],
            "source_sender_id": row["source_sender_id"],
        }

    def peek_memories(self, limit: int = 50) -> list[dict[str, Any]]:
        """Lecture administrative pure : aucune mutation de access_count/last_accessed_at."""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM memories ORDER BY memory_id DESC LIMIT ?", (max(0, int(limit)),)
            ).fetchall()
        return [self._memory_row(row) for row in rows]

    def list_memories(self, limit: int = 50) -> list[dict[str, Any]]:
        # Compatibilité CLI/API : une liste administrative ne doit jamais modifier l’état cognitif.
        return self.peek_memories(limit)

    def ensure_relationship(self, actor_id: str, at: datetime, *, label: str | None = None) -> dict[str, Any]:
        existing = self.relationship(actor_id)
        if existing is not None:
            return existing
        values = {
            "familiarity": 0.02, "trust": 0.50, "attachment": 0.02, "warmth": 0.50,
            "respect": 0.50, "safety": 0.55, "reciprocity": 0.20, "uncertainty": 0.70,
            "conflict": 0.02, "dependency": 0.01,
        }
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO relationships(actor_id, label, values_json, updated_at) VALUES(?, ?, ?, ?)",
                (actor_id, label or actor_id, self._json(values), iso(at)),
            )
        return self.relationship(actor_id) or {}

    def goal_exists(self, goal_id: str) -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT 1 FROM goals WHERE goal_id=?", (goal_id,)).fetchone()
        return row is not None

    def relationship(self, actor_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM relationships WHERE actor_id=?", (actor_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "actor_id": row["actor_id"], "label": row["label"],
            "values": json.loads(row["values_json"]),
            "updated_at": row["updated_at"], "version": row["version"],
        }

    def update_relationship(
        self, actor_id: str, deltas: dict[str, float], at: datetime
    ) -> dict[str, Any]:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM relationships WHERE actor_id=?", (actor_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"Relation inconnue : {actor_id}")
            values = json.loads(row["values_json"])
            unknown = set(deltas) - set(values)
            if unknown:
                raise ValueError(f"Dimensions relationnelles inconnues : {sorted(unknown)}")
            for key, delta in deltas.items():
                values[key] = min(1.0, max(0.0, float(values[key]) + float(delta)))
            connection.execute(
                "UPDATE relationships SET values_json=?, updated_at=?, version=version+1 WHERE actor_id=?",
                (self._json(values), iso(at), actor_id),
            )
        return self.relationship(actor_id) or {}

    def active_goals(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM goals WHERE status='active' ORDER BY priority DESC, urgency DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def update_goal(
        self,
        goal_id: str,
        *,
        progress_delta: float = 0.0,
        urgency_delta: float = 0.0,
        at: datetime,
    ) -> dict[str, Any]:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM goals WHERE goal_id=?", (goal_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"Objectif inconnu : {goal_id}")
            progress = min(1.0, max(0.0, float(row["progress"]) + progress_delta))
            urgency = min(1.0, max(0.0, float(row["urgency"]) + urgency_delta))
            status = "completed" if progress >= 1.0 else row["status"]
            connection.execute(
                "UPDATE goals SET progress=?, urgency=?, status=?, updated_at=? WHERE goal_id=?",
                (progress, urgency, status, iso(at), goal_id),
            )
            updated = connection.execute(
                "SELECT * FROM goals WHERE goal_id=?", (goal_id,)
            ).fetchone()
        return dict(updated)

    def inbound_delivery_result(self, message_id: str, recipient_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT result_json FROM inbound_deliveries WHERE message_id=? AND recipient_id=? AND processed_at IS NOT NULL",
                (message_id, recipient_id),
            ).fetchone()
        return json.loads(row["result_json"]) if row and row["result_json"] else None

    def begin_inbound_delivery(
        self, message_id: str, recipient_id: str, envelope: dict[str, Any], at: datetime
    ) -> None:
        digest = hashlib.sha256(self._json(envelope).encode("utf-8")).hexdigest()
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT envelope_hash, processed_at FROM inbound_deliveries WHERE message_id=? AND recipient_id=?",
                (message_id, recipient_id),
            ).fetchone()
            if row is not None:
                if str(row["envelope_hash"]) != digest:
                    raise ValueError("Même message_id reçu avec une enveloppe différente.")
                if row["processed_at"] is not None:
                    return
                # Une ligne non terminée n'est possible que dans une transaction active ;
                # un vrai crash SQLite la rollback. Refuse un double traitement concurrent.
                raise RuntimeError("Livraison déjà en cours pour ce message.")
            connection.execute(
                "INSERT INTO inbound_deliveries(message_id, recipient_id, envelope_hash, received_at) VALUES(?, ?, ?, ?)",
                (message_id, recipient_id, digest, iso(at)),
            )

    def complete_inbound_delivery(
        self, message_id: str, recipient_id: str, result: dict[str, Any], at: datetime
    ) -> None:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE inbound_deliveries SET processed_at=?, result_json=? "
                "WHERE message_id=? AND recipient_id=? AND processed_at IS NULL",
                (iso(at), self._json(result), message_id, recipient_id),
            )
            if cursor.rowcount != 1:
                row = connection.execute(
                    "SELECT result_json FROM inbound_deliveries WHERE message_id=? AND recipient_id=?",
                    (message_id, recipient_id),
                ).fetchone()
                if row is None:
                    raise RuntimeError("Livraison entrante inconnue.")

    def llm_application_result(self, job_id: str, response: dict[str, Any] | None = None) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT response_hash, result_json FROM llm_applications WHERE job_id=?", (job_id,)
            ).fetchone()
        if row is None:
            return None
        if response is not None:
            digest = hashlib.sha256(self._json(response).encode("utf-8")).hexdigest()
            if digest != str(row["response_hash"]):
                raise ValueError("Le même job_id a reçu une réponse LLM différente après application.")
        return json.loads(row["result_json"])

    def record_llm_application(
        self, job_id: str, response: dict[str, Any], result: dict[str, Any], at: datetime
    ) -> None:
        digest = hashlib.sha256(self._json(response).encode("utf-8")).hexdigest()
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO llm_applications(job_id, response_hash, applied_at, result_json) VALUES(?, ?, ?, ?)",
                (job_id, digest, iso(at), self._json(result)),
            )

    def create_expectation(
        self,
        expected_event_type: str,
        actor_id: str | None,
        description: str,
        importance: float,
        created_at: datetime,
        not_before_at: datetime,
        due_at: datetime,
        source_event_id: int | None = None,
        source_message_id: str | None = None,
        thread_id: str | None = None,
    ) -> str:
        if due_at <= not_before_at or not_before_at < created_at:
            raise ValueError("Fenêtre temporelle d'attente invalide.")
        expectation_id = f"exp_{uuid.uuid4().hex}"
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO expectations(expectation_id, expected_event_type, actor_id, description, "
                "importance, created_at, not_before_at, due_at, status, source_event_id, source_message_id, thread_id) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
                (
                    expectation_id, expected_event_type, actor_id, description,
                    min(1.0, max(0.0, importance)), iso(created_at),
                    iso(not_before_at), iso(due_at), source_event_id, source_message_id, thread_id,
                ),
            )
        return expectation_id

    def pending_expectations(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM expectations WHERE status='pending' ORDER BY due_at"
            ).fetchall()
        return [dict(row) for row in rows]

    def resolve_expectations(
        self, event_type: str, actor_id: str | None, at: datetime,
        *, reply_to_message_id: str | None = None, thread_id: str | None = None, maximum: int = 1,
    ) -> list[str]:
        """Résout uniquement les attentes éligibles et les plus pertinentes.

        Une réponse explicite à un message source est prioritaire. À défaut, une seule attente
        compatible (la plus proche de son échéance) peut être satisfaite par un événement.
        """
        at_iso = iso(at)
        with self._lock, self._connect() as connection:
            query = (
                "SELECT expectation_id, source_message_id, thread_id FROM expectations "
                "WHERE status='pending' AND expected_event_type=? "
                "AND (actor_id IS NULL OR actor_id=?) AND not_before_at<=? AND due_at>=?"
            )
            args: list[Any] = [event_type, actor_id, at_iso, at_iso]
            if reply_to_message_id is not None:
                query += " AND source_message_id=?"
                args.append(reply_to_message_id)
            elif thread_id is not None:
                query += " AND (thread_id IS NULL OR thread_id=?)"
                args.append(thread_id)
            query += " ORDER BY CASE WHEN source_message_id IS NULL THEN 1 ELSE 0 END, due_at, created_at LIMIT ?"
            args.append(max(1, int(maximum)))
            rows = connection.execute(query, args).fetchall()
            ids = [str(row["expectation_id"]) for row in rows]
            for expectation_id in ids:
                connection.execute(
                    "UPDATE expectations SET status='fulfilled', resolved_at=? WHERE expectation_id=? AND status='pending'",
                    (at_iso, expectation_id),
                )
        return ids

    def mark_expectation_missed(self, expectation_id: str, at: datetime) -> None:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE expectations SET status='missed', resolved_at=? "
                "WHERE expectation_id=? AND status='pending'",
                (iso(at), expectation_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("Attente absente ou déjà résolue.")

    def queue_job(
        self,
        job_id: str,
        task: str,
        snapshot_revision: int,
        request: dict[str, Any],
        at: datetime,
    ) -> int:
        """Ajoute un travail avec une séquence causale monotone propre à l'instance."""
        with self._lock, self.transaction() as connection:
            row = connection.execute("SELECT COALESCE(MAX(causal_seq), 0) AS n FROM llm_jobs").fetchone()
            causal_seq = int(row["n"]) + 1
            stored_request = dict(request)
            stored_request["causal_seq"] = causal_seq
            request["causal_seq"] = causal_seq
            connection.execute(
                "INSERT INTO llm_jobs(job_id, task, status, snapshot_revision, causal_seq, request_json, created_at) "
                "VALUES(?, ?, 'pending', ?, ?, ?, ?)",
                (job_id, task, snapshot_revision, causal_seq, self._json(stored_request), iso(at)),
            )
        return causal_seq

    def jobs(self, statuses: tuple[str, ...] | None = None) -> list[Job]:
        query = "SELECT * FROM llm_jobs"
        args: list[Any] = []
        if statuses:
            marks = ",".join("?" for _ in statuses)
            query += f" WHERE status IN ({marks})"
            args.extend(statuses)
        query += " ORDER BY causal_seq, created_at, job_id"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, args).fetchall()
        return [
            Job(row["job_id"], row["task"], row["status"], json.loads(row["request_json"]),
                row["created_at"], int(row["snapshot_revision"]), int(row["causal_seq"]))
            for row in rows
        ]

    def job(self, job_id: str) -> Job | None:
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT * FROM llm_jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            return None
        return Job(row["job_id"], row["task"], row["status"], json.loads(row["request_json"]),
                   row["created_at"], int(row["snapshot_revision"]), int(row["causal_seq"]))

    def pending_job_exists(self, task: str) -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM llm_jobs WHERE task=? AND status IN ('pending','exported') LIMIT 1",
                (task,),
            ).fetchone()
        return row is not None

    def has_open_llm_jobs(self) -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM llm_jobs WHERE status IN ('pending','exported') LIMIT 1"
            ).fetchone()
        return row is not None

    def causal_head_job_id(self) -> str | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT job_id FROM llm_jobs WHERE status IN ('pending','exported') "
                "ORDER BY causal_seq LIMIT 1"
            ).fetchone()
        return str(row["job_id"]) if row else None

    def assert_causal_head(self, job_id: str) -> None:
        head = self.causal_head_job_id()
        if head != job_id:
            raise RuntimeError(
                f"Ordre causal LLM refusé : {job_id} ne peut pas être appliqué avant {head}."
            )

    def mark_job_exported(self, job_id: str, at: datetime) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE llm_jobs SET status='exported', exported_at=? "
                "WHERE job_id=? AND status='pending'", (iso(at), job_id),
            )

    def complete_job(self, job_id: str, response: dict[str, Any], at: datetime) -> None:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE llm_jobs SET status='completed', response_json=?, completed_at=? "
                "WHERE job_id=? AND status IN ('pending','exported')",
                (self._json(response), iso(at), job_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("Le travail LLM est absent ou déjà terminé.")

    def reject_job(self, job_id: str, error: str, at: datetime) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE llm_jobs SET status='rejected', error=?, completed_at=? "
                "WHERE job_id=? AND status IN ('pending','exported')",
                (error[:1000], iso(at), job_id),
            )

    def queue_outbound(
        self,
        text: str,
        reason: str,
        at: datetime,
        *,
        actor_id: str,
        expect_reply: bool,
        expectation_importance: float,
        channel_id: str | None = None,
        visibility: str = "private",
        reply_to_message_id: str | None = None,
    ) -> str:
        message_id = f"msg_{uuid.uuid4().hex}"
        channel_id = channel_id or self.default_private_channel
        if not text.strip():
            raise ValueError("Un message sortant ne peut pas être vide.")
        if len(text) > 100_000:
            raise ValueError("Message sortant trop long (>100000 caractères).")
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO outbound_messages(message_id, actor_id, text, reason, expect_reply, "
                "expectation_importance, created_at, channel_id, visibility, reply_to_message_id) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    message_id, actor_id, text, reason,
                    int(expect_reply), min(1.0, max(0.0, expectation_importance)), iso(at),
                    channel_id, visibility, reply_to_message_id,
                ),
            )
        return message_id

    def mark_outbound_routed(self, message_id: str, routed_message_id: str) -> None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT routed_message_id FROM outbound_messages WHERE message_id=?", (message_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Message sortant local inconnu.")
            existing = row["routed_message_id"]
            if existing is not None and str(existing) != routed_message_id:
                raise ValueError("Le message sortant est déjà lié à une autre enveloppe routée.")
            connection.execute(
                "UPDATE outbound_messages SET routed_message_id=? WHERE message_id=?",
                (routed_message_id, message_id),
            )

    def outbound_message(self, message_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT * FROM outbound_messages WHERE message_id=?", (message_id,)).fetchone()
        return dict(row) if row is not None else None

    def outbound_messages(self, undelivered_only: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM outbound_messages"
        if undelivered_only:
            query += " WHERE delivered_at IS NULL"
        query += " ORDER BY created_at, message_id"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query).fetchall()
        return [dict(row) for row in rows]

    def deliver_outbound(self, message_id: str, at: datetime) -> dict[str, Any]:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE outbound_messages SET delivered_at=? WHERE message_id=? AND delivered_at IS NULL",
                (iso(at), message_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("Message absent ou déjà livré.")
            row = connection.execute(
                "SELECT * FROM outbound_messages WHERE message_id=?", (message_id,)
            ).fetchone()
        return dict(row)

    def add_learning_evidence(
        self, event_id: int | None, signals: dict[str, float], weight: float, at: datetime
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO learning_evidence(event_id, signals_json, weight, created_at) "
                "VALUES(?, ?, ?, ?)",
                (event_id, self._json(signals), min(1.0, max(0.0, weight)), iso(at)),
            )

    def unconsumed_evidence(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM learning_evidence WHERE consumed_at IS NULL ORDER BY evidence_id"
            ).fetchall()
        return [
            {
                "evidence_id": row["evidence_id"], "event_id": row["event_id"],
                "signals": json.loads(row["signals_json"]), "weight": row["weight"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def consume_evidence(self, evidence_ids: list[int], at: datetime) -> None:
        if not evidence_ids:
            return
        marks = ",".join("?" for _ in evidence_ids)
        with self._lock, self._connect() as connection:
            connection.execute(
                f"UPDATE learning_evidence SET consumed_at=? WHERE evidence_id IN ({marks})",
                [iso(at), *evidence_ids],
            )
