from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .storage import Storage


@dataclass(frozen=True, slots=True)
class StateStore:
    storage: Storage
    def revision(self) -> int: return self.storage.state_revision()
    def latent(self) -> dict[str, float]: return self.storage.latent_state()


@dataclass(frozen=True, slots=True)
class MemoryStore:
    storage: Storage
    def recent(self, limit: int = 50) -> list[dict[str, Any]]: return self.storage.list_memories(limit)


@dataclass(frozen=True, slots=True)
class GoalStore:
    storage: Storage
    def active(self) -> list[dict[str, Any]]: return self.storage.active_goals()


@dataclass(frozen=True, slots=True)
class JobStore:
    storage: Storage
    def pending(self): return self.storage.jobs(("pending", "exported"))


@dataclass(frozen=True, slots=True)
class OutboxStore:
    storage: Storage
    def pending(self) -> list[dict[str, Any]]: return self.storage.outbound_messages(undelivered_only=True)


@dataclass(frozen=True, slots=True)
class Repositories:
    """Façades stables autour de la DB unique ; permet de découper Storage sans changer CausalEngine."""
    state: StateStore
    memory: MemoryStore
    goals: GoalStore
    jobs: JobStore
    outbox: OutboxStore

    @classmethod
    def from_storage(cls, storage: Storage) -> "Repositories":
        return cls(StateStore(storage), MemoryStore(storage), GoalStore(storage), JobStore(storage), OutboxStore(storage))
