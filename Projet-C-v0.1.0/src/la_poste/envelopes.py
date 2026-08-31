from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

VALID_VISIBILITIES = {"private", "community"}
VALID_CHANNEL_KINDS = {"private", "community"}
MAX_MESSAGE_CHARACTERS = 100_000
CONTENT_TYPE_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


@dataclass(frozen=True, slots=True)
class MessageEnvelope:
    """Enveloppe de transport immuable et agnostique au sens transporté.

    ``content_type`` décrit uniquement le protocole du contenu. La Poste ne maintient pas de
    liste métier fermée : langage humain, représentation causale, commande d'outil ou résultat
    d'outil doivent pouvoir emprunter le même transport sans ajouter de logique sémantique ici.
    """

    message_id: str
    channel_id: str
    sender_id: str
    recipient_ids: tuple[str, ...]
    visibility: str
    content_type: str
    content: str  # source brute immuable ; JSON canonique pour les contenus structurés
    normalized_content: str
    created_at: str
    reply_to: str | None = None
    thread_id: str = ""
    hop_count: int = 0
    route_proof: str | None = None

    def __post_init__(self) -> None:
        if not self.message_id.strip():
            raise ValueError("message_id est vide.")
        if not self.channel_id.strip():
            raise ValueError("channel_id est vide.")
        if not self.sender_id.strip():
            raise ValueError("sender_id est vide.")
        if self.visibility not in VALID_VISIBILITIES:
            raise ValueError(f"Visibilité invalide : {self.visibility}")
        if not CONTENT_TYPE_PATTERN.fullmatch(str(self.content_type)):
            raise ValueError(
                "content_type invalide : utiliser un identifiant protocolaire en minuscules "
                "([a-z][a-z0-9_.-]{0,63})."
            )
        if not self.content.strip():
            raise ValueError("Le contenu du message est vide.")
        if len(self.content) > MAX_MESSAGE_CHARACTERS:
            raise ValueError(f"Message trop long (>{MAX_MESSAGE_CHARACTERS} caractères).")
        if not self.normalized_content.strip():
            raise ValueError("Le contenu normalisé du message est vide.")
        if self.sender_id in self.recipient_ids:
            raise ValueError("L'expéditeur ne doit pas être son propre destinataire réseau.")
        if len(set(self.recipient_ids)) != len(self.recipient_ids):
            raise ValueError("recipient_ids contient des doublons.")
        if self.hop_count < 0:
            raise ValueError("hop_count ne peut pas être négatif.")

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["recipient_ids"] = list(self.recipient_ids)
        return result

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "MessageEnvelope":
        return cls(
            message_id=str(raw["message_id"]),
            channel_id=str(raw["channel_id"]),
            sender_id=str(raw["sender_id"]),
            recipient_ids=tuple(str(item) for item in raw.get("recipient_ids", [])),
            visibility=str(raw["visibility"]),
            content_type=str(raw.get("content_type", "human_language")),
            content=str(raw["content"]),
            normalized_content=str(raw.get("normalized_content") or " ".join(str(raw["content"]).strip().split())),
            created_at=str(raw["created_at"]),
            reply_to=str(raw["reply_to"]) if raw.get("reply_to") else None,
            thread_id=str(raw.get("thread_id") or raw["message_id"]),
            hop_count=int(raw.get("hop_count", 0)),
            route_proof=str(raw["route_proof"]) if raw.get("route_proof") else None,
        )


@dataclass(frozen=True, slots=True)
class Channel:
    channel_id: str
    kind: str
    visibility: str
    members: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.kind not in VALID_CHANNEL_KINDS:
            raise ValueError(f"Type de canal invalide : {self.kind}")
        if self.visibility != self.kind:
            raise ValueError("En v0.7, kind et visibility doivent correspondre.")
        if self.kind == "private" and len(self.members) != 2:
            raise ValueError("Un canal privé doit contenir exactement deux membres.")
        if self.kind == "community" and len(self.members) < 2:
            raise ValueError("Un canal communautaire doit contenir au moins deux membres.")
        if len(set(self.members)) != len(self.members):
            raise ValueError("Un canal ne peut pas contenir deux fois le même membre.")
