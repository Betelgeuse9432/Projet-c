from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


UTC = timezone.utc


def utc_now() -> datetime:
    return datetime.now(UTC)


def parse_time(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def iso(value: datetime | None = None) -> str:
    return (value or utc_now()).astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class VariableDefinition:
    id: str
    component: str
    description: str
    transform: str
    baseline: float
    half_life_hours: float | None
    plasticity: float
    visibility: str = "llm"


@dataclass(frozen=True, slots=True)
class Coupling:
    source: str
    target: str
    weight_per_hour: float


@dataclass(frozen=True, slots=True)
class CandidateAction:
    kind: str
    utility: float
    reason: str
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Job:
    job_id: str
    task: str
    status: str
    request: dict[str, Any]
    created_at: str
    snapshot_revision: int = 0
    causal_seq: int = 0


@dataclass(frozen=True, slots=True)
class InboundMessage:
    """Stimulus de langage déjà validé par La Poste.

    Cet objet appartient au domaine causal. Il ne contient aucune méthode de transport,
    aucune clé de signature et aucune dépendance vers le routeur.
    """
    message_id: str
    channel_id: str
    sender_id: str
    recipient_ids: tuple[str, ...]
    visibility: str
    content: str
    normalized_content: str
    created_at: str
    reply_to: str | None = None
    thread_id: str = ""
    hop_count: int = 0
    envelope_record: dict[str, Any] | None = None

    def validate_for(self, entity_id: str) -> None:
        if entity_id not in self.recipient_ids:
            raise PermissionError(
                f"Le message {self.message_id} n'est pas destiné à {entity_id}."
            )
        if not self.normalized_content.strip():
            raise ValueError("Le message est vide.")
        if not self.sender_id.strip():
            raise ValueError("sender_id est vide.")
