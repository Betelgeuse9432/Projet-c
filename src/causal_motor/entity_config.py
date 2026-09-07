from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class CausalTiming:
    tick_seconds: int
    consolidation_interval_seconds: int
    integration_step_minutes: float
    maximum_elapsed_hours: float
    initiative_cooldown_seconds: int
    action_threshold: float
    expectation_default_min_seconds: int
    expectation_default_max_seconds: int
    snapshot_memory_limit: int
    dialogue_context_limit: int
    history_recall_limit: int

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CausalTiming":
        if not isinstance(raw, dict):
            raise ValueError("causal_timing doit être un objet JSON.")
        expected = set(cls.__dataclass_fields__)
        missing = expected - set(raw)
        extra = set(raw) - expected
        if missing or extra:
            raise ValueError(
                f"causal_timing invalide ; manquants={sorted(missing)}, inconnus={sorted(extra)}"
            )
        result = cls(**raw)
        result.validate()
        return result

    def validate(self) -> None:
        if self.tick_seconds < 1:
            raise ValueError("tick_seconds doit être positif.")
        if self.consolidation_interval_seconds < 60:
            raise ValueError("consolidation_interval_seconds doit valoir au moins 60.")
        if not 0 < self.integration_step_minutes <= 60:
            raise ValueError("integration_step_minutes doit être dans ]0, 60].")
        if self.maximum_elapsed_hours <= 0:
            raise ValueError("maximum_elapsed_hours doit être strictement positif.")
        if self.initiative_cooldown_seconds < 0:
            raise ValueError("initiative_cooldown_seconds doit être positif ou nul.")
        if not 0 <= self.action_threshold <= 1:
            raise ValueError("action_threshold doit être dans [0, 1].")
        if self.expectation_default_min_seconds < 0:
            raise ValueError("expectation_default_min_seconds doit être positif ou nul.")
        if self.expectation_default_max_seconds <= self.expectation_default_min_seconds:
            raise ValueError("La durée maximale d'attente doit dépasser la durée minimale.")
        if self.snapshot_memory_limit < 0:
            raise ValueError("snapshot_memory_limit doit être positif ou nul.")
        if self.dialogue_context_limit < 0:
            raise ValueError("dialogue_context_limit doit être positif ou nul.")
        if self.history_recall_limit < 1:
            raise ValueError("history_recall_limit doit être strictement positif.")


@dataclass(frozen=True, slots=True)
class EntityConfig:
    """Configuration propre à une entité persistante.

    Aucun chemin de service partagé (routeur, modèle, contrats ou mailbox) n'est autorisé ici.
    """

    schema_version: str
    entity_id: str
    display_name: str
    primary_contact_id: str
    interpreter_id: str
    genesis: str
    database: str
    causal_timing: CausalTiming

    @classmethod
    def load(cls, path: Path) -> "EntityConfig":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("La configuration d'entité doit être un objet JSON.")
        expected = {
            "schema_version", "entity_id", "display_name", "primary_contact_id",
            "interpreter_id", "genesis", "database", "causal_timing",
        }
        missing = expected - set(raw)
        extra = set(raw) - expected
        if missing or extra:
            raise ValueError(
                f"Configuration d'entité invalide ; manquants={sorted(missing)}, inconnus={sorted(extra)}"
            )
        result = cls(
            schema_version=str(raw["schema_version"]),
            entity_id=str(raw["entity_id"]),
            display_name=str(raw["display_name"]),
            primary_contact_id=str(raw["primary_contact_id"]),
            interpreter_id=str(raw["interpreter_id"]),
            genesis=str(raw["genesis"]),
            database=str(raw["database"]),
            causal_timing=CausalTiming.from_dict(raw["causal_timing"]),
        )
        result.validate()
        return result

    def validate(self) -> None:
        if self.schema_version != "1.0":
            raise ValueError(f"schema_version d'entité incompatible : {self.schema_version}")
        for field_name in (
            "entity_id", "display_name", "primary_contact_id", "interpreter_id", "genesis", "database"
        ):
            if not str(getattr(self, field_name)).strip():
                raise ValueError(f"{field_name} ne peut pas être vide.")
        if self.entity_id == self.primary_contact_id:
            raise ValueError("entity_id et primary_contact_id doivent être distincts.")
        self.causal_timing.validate()

    @staticmethod
    def _resolve(config_path: Path, value: str) -> Path:
        candidate = Path(value)
        return candidate if candidate.is_absolute() else (config_path.parent / candidate).resolve()

    def genesis_path(self, config_path: Path) -> Path:
        return self._resolve(config_path, self.genesis)

    def database_path(self, config_path: Path) -> Path:
        return self._resolve(config_path, self.database)

    # Propriétés de vocabulaire interne transitoires. Elles n'introduisent aucune valeur par défaut.
    # Elles permettent aux lois v0.8.4 de rester mathématiquement identiques pendant le refactor.
    @property
    def subject_id(self) -> str:
        return self.entity_id

    @property
    def human_id(self) -> str:
        return self.primary_contact_id

    @property
    def tick_seconds(self) -> int:
        return self.causal_timing.tick_seconds

    @property
    def consolidation_interval_seconds(self) -> int:
        return self.causal_timing.consolidation_interval_seconds

    @property
    def integration_step_minutes(self) -> float:
        return self.causal_timing.integration_step_minutes

    @property
    def maximum_elapsed_hours(self) -> float:
        return self.causal_timing.maximum_elapsed_hours

    @property
    def initiative_cooldown_seconds(self) -> int:
        return self.causal_timing.initiative_cooldown_seconds

    @property
    def action_threshold(self) -> float:
        return self.causal_timing.action_threshold

    @property
    def expectation_default_min_seconds(self) -> int:
        return self.causal_timing.expectation_default_min_seconds

    @property
    def expectation_default_max_seconds(self) -> int:
        return self.causal_timing.expectation_default_max_seconds

    @property
    def snapshot_memory_limit(self) -> int:
        return self.causal_timing.snapshot_memory_limit

    @property
    def dialogue_context_limit(self) -> int:
        return self.causal_timing.dialogue_context_limit

    @property
    def history_recall_limit(self) -> int:
        return self.causal_timing.history_recall_limit
