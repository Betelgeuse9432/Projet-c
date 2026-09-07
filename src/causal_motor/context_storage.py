from __future__ import annotations

from typing import Any

from .models import parse_time
from .storage import Storage


DEFAULT_ACTIVE_CONTEXT_GAP_SECONDS = 3600.0


class ContextStorage(Storage):
    """Vue du stockage qui distingue contexte conversationnel actif et mémoire historique.

    Le contexte actif appartient à l'entité. Il est constitué du segment de dialogue contigu au
    stimulus courant : on remonte dans les tours tant qu'aucun silence ne dépasse le seuil.
    Les éléments plus anciens restent en base et peuvent toujours être récupérés comme souvenirs,
    mais ils ne participent plus automatiquement à la continuité du dialogue.
    """

    active_context_gap_seconds = DEFAULT_ACTIVE_CONTEXT_GAP_SECONDS

    def _event_time(self, event_id: int | None):
        if event_id is None:
            return None
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT occurred_at FROM events WHERE event_id=?",
                (int(event_id),),
            ).fetchone()
        return parse_time(str(row["occurred_at"])) if row else None

    def _active_segment(
        self,
        items: list[dict[str, Any]],
        *,
        anchor_at,
        limit: int,
    ) -> list[dict[str, Any]]:
        if anchor_at is None or not items or limit <= 0:
            return items[-max(0, int(limit)):]

        eligible: list[dict[str, Any]] = []
        for item in items:
            occurred_at = str(item.get("occurred_at", "")).strip()
            if not occurred_at:
                continue
            at = parse_time(occurred_at)
            if at <= anchor_at:
                eligible.append(item)

        cursor = anchor_at
        active_reversed: list[dict[str, Any]] = []
        for item in reversed(eligible):
            at = parse_time(str(item["occurred_at"]))
            gap = (cursor - at).total_seconds()
            if gap < 0:
                continue
            if gap > self.active_context_gap_seconds:
                break
            active_reversed.append(item)
            cursor = at

        active = list(reversed(active_reversed))
        return active[-limit:]

    def recent_dialogue(
        self,
        actor_id: str,
        *,
        limit: int = 8,
        before_event_id: int | None = None,
        channel_id: str | None = None,
    ) -> list[dict[str, Any]]:
        # On récupère assez de matière pour reconstruire un segment long composé de petits écarts.
        raw = super().recent_dialogue(
            actor_id,
            limit=max(int(limit) * 16, 128),
            before_event_id=before_event_id,
            channel_id=channel_id,
        )
        return self._active_segment(
            raw,
            anchor_at=self._event_time(before_event_id),
            limit=limit,
        )

    def recent_communicative_decisions(
        self,
        actor_id: str,
        *,
        limit: int = 4,
        before_event_id: int | None = None,
        channel_id: str | None = None,
    ) -> list[dict[str, Any]]:
        decisions = super().recent_communicative_decisions(
            actor_id,
            limit=max(int(limit) * 8, 32),
            before_event_id=before_event_id,
            channel_id=channel_id,
        )
        if before_event_id is None:
            return decisions[-limit:]

        active_dialogue = self.recent_dialogue(
            actor_id,
            limit=max(int(limit) * 16, 128),
            before_event_id=before_event_id,
            channel_id=channel_id,
        )
        if not active_dialogue:
            return []

        active_since = parse_time(str(active_dialogue[0]["occurred_at"]))
        anchor_at = self._event_time(before_event_id)
        active: list[dict[str, Any]] = []
        for decision in decisions:
            stamp = str(decision.get("completed_at") or decision.get("created_at") or "").strip()
            if not stamp:
                continue
            at = parse_time(stamp)
            if at < active_since:
                continue
            if anchor_at is not None and at > anchor_at:
                continue
            active.append(decision)
        return active[-limit:]
