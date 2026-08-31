from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _load_object(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} doit contenir un objet JSON.")
    return raw


def _check_keys(raw: dict[str, Any], expected: set[str], label: str) -> None:
    missing = expected - set(raw)
    extra = set(raw) - expected
    if missing or extra:
        raise ValueError(f"{label} invalide ; manquants={sorted(missing)}, inconnus={sorted(extra)}")


def _resolve(path: Path, value: str) -> Path:
    candidate = Path(value)
    return candidate if candidate.is_absolute() else (path.parent / candidate).resolve()


@dataclass(frozen=True, slots=True)
class CausalMotorConfig:
    model_definition: str
    model_history_directory: str
    capabilities_definition: str
    llm_contracts: str

    @classmethod
    def load(cls, path: Path) -> "CausalMotorConfig":
        raw = _load_object(path)
        expected = set(cls.__dataclass_fields__)
        _check_keys(raw, expected, "Configuration causal_motor")
        result = cls(**{k: str(raw[k]) for k in expected})
        for key in expected:
            if not getattr(result, key).strip():
                raise ValueError(f"{key} ne peut pas être vide.")
        return result

    def model_path(self, path: Path) -> Path:
        return _resolve(path, self.model_definition)

    def model_history_path(self, path: Path) -> Path:
        return _resolve(path, self.model_history_directory)

    def capabilities_path(self, path: Path) -> Path:
        return _resolve(path, self.capabilities_definition)

    def contracts_path(self, path: Path) -> Path:
        return _resolve(path, self.llm_contracts)


@dataclass(frozen=True, slots=True)
class LaPosteConfig:
    router_database: str
    community_channel_id: str
    event_host: str = "127.0.0.1"
    event_port: int = 8770

    @classmethod
    def load(cls, path: Path) -> "LaPosteConfig":
        raw = _load_object(path)
        required = {"router_database", "community_channel_id"}
        allowed = {*required, "event_host", "event_port"}
        missing = required - set(raw)
        extra = set(raw) - allowed
        if missing or extra:
            raise ValueError(
                f"Configuration la_poste invalide ; manquants={sorted(missing)}, "
                f"inconnus={sorted(extra)}"
            )
        result = cls(
            router_database=str(raw["router_database"]),
            community_channel_id=str(raw["community_channel_id"]),
            event_host=str(raw.get("event_host", "127.0.0.1")),
            event_port=int(raw.get("event_port", 8770)),
        )
        if not result.router_database.strip() or not result.community_channel_id.strip():
            raise ValueError("router_database et community_channel_id sont requis.")
        if not result.event_host.strip():
            raise ValueError("event_host ne peut pas être vide.")
        if not 0 <= result.event_port <= 65535:
            raise ValueError("event_port doit être compris entre 0 et 65535.")
        return result

    def router_path(self, path: Path) -> Path:
        return _resolve(path, self.router_database)

    def event_address(self) -> tuple[str, int]:
        return self.event_host, self.event_port


@dataclass(frozen=True, slots=True)
class ChatConfig:
    principal_id: str
    default_entity_id: str
    default_mode: str
    timeout_seconds: float
    poll_seconds: float

    @classmethod
    def load(cls, path: Path) -> "ChatConfig":
        raw = _load_object(path)
        expected = set(cls.__dataclass_fields__)
        _check_keys(raw, expected, "Configuration chat_cli")
        result = cls(
            principal_id=str(raw["principal_id"]),
            default_entity_id=str(raw["default_entity_id"]),
            default_mode=str(raw["default_mode"]),
            timeout_seconds=float(raw["timeout_seconds"]),
            poll_seconds=float(raw["poll_seconds"]),
        )
        if result.default_mode not in {"private", "community"}:
            raise ValueError("default_mode doit être private ou community.")
        if result.timeout_seconds <= 0 or result.poll_seconds <= 0:
            raise ValueError("Les délais du chat doivent être positifs.")
        return result
