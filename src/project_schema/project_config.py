from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class PrincipalEntry:
    id: str
    display_name: str
    kind: str


@dataclass(frozen=True, slots=True)
class EntityEntry:
    entity_id: str
    config: str
    active: bool


@dataclass(frozen=True, slots=True)
class ProjectConfig:
    schema_version: str
    project_id: str
    legacy_source_version: str
    principals: tuple[PrincipalEntry, ...]
    entities: tuple[EntityEntry, ...]
    services: dict[str, str]
    interfaces: dict[str, str]
    version: str | None = None
    operations: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "ProjectConfig":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("project.json doit contenir un objet JSON.")
        required = {
            "schema_version", "project_id", "legacy_source_version",
            "principals", "entities", "services", "interfaces",
        }
        allowed = required | {"version", "operations"}
        missing = required - set(raw)
        extra = set(raw) - allowed
        if missing or extra:
            raise ValueError(
                f"project.json invalide ; manquants={sorted(missing)}, inconnus={sorted(extra)}"
            )
        if str(raw["schema_version"]) != "1.0":
            raise ValueError("schema_version de project.json incompatible.")
        principals_raw = raw["principals"]
        entities_raw = raw["entities"]
        if not isinstance(principals_raw, list) or not principals_raw:
            raise ValueError("principals doit être une liste non vide.")
        if not isinstance(entities_raw, list) or not entities_raw:
            raise ValueError("entities doit être une liste non vide.")
        principals: list[PrincipalEntry] = []
        principal_ids: set[str] = set()
        for item in principals_raw:
            if not isinstance(item, dict) or set(item) != {"id", "display_name", "kind"}:
                raise ValueError("Entrée principal invalide.")
            entry = PrincipalEntry(str(item["id"]), str(item["display_name"]), str(item["kind"]))
            if not all((entry.id.strip(), entry.display_name.strip(), entry.kind.strip())):
                raise ValueError("Une entrée principal contient un champ vide.")
            if entry.id in principal_ids:
                raise ValueError(f"principal_id dupliqué : {entry.id}")
            principal_ids.add(entry.id)
            principals.append(entry)
        entities: list[EntityEntry] = []
        entity_ids: set[str] = set()
        config_paths: set[str] = set()
        for item in entities_raw:
            if not isinstance(item, dict) or set(item) != {"entity_id", "config", "active"}:
                raise ValueError("Entrée entité invalide.")
            entry = EntityEntry(str(item["entity_id"]), str(item["config"]), bool(item["active"]))
            if not entry.entity_id.strip() or not entry.config.strip():
                raise ValueError("entity_id et config sont requis.")
            if entry.entity_id in entity_ids:
                raise ValueError(f"entity_id dupliqué : {entry.entity_id}")
            normalized = str(Path(entry.config))
            if normalized in config_paths:
                raise ValueError(f"Config d'entité dupliquée : {normalized}")
            entity_ids.add(entry.entity_id)
            config_paths.add(normalized)
            entities.append(entry)
        if not any(item.active for item in entities):
            raise ValueError("Le projet ne contient aucune entité active.")
        services = raw["services"]
        interfaces = raw["interfaces"]
        if not isinstance(services, dict) or set(services) != {"causal_motor", "la_poste", "llm_work"}:
            raise ValueError("services doit définir exactement causal_motor, la_poste et llm_work.")
        allowed_interfaces = {"chat_cli", "chat_ui"}
        if (
            not isinstance(interfaces, dict)
            or not interfaces
            or not set(interfaces).issubset(allowed_interfaces)
        ):
            raise ValueError(
                "interfaces doit définir uniquement des interfaces supportées : "
                "chat_cli et/ou chat_ui."
            )
        version_raw = raw.get("version")
        version = str(version_raw).strip() if version_raw is not None else None
        if version == "":
            raise ValueError("version de project.json ne peut pas être vide.")
        operations_raw = raw.get("operations", {})
        if not isinstance(operations_raw, dict):
            raise ValueError("operations doit être un objet JSON.")
        operations = {str(k): str(v) for k, v in operations_raw.items()}
        if any(not key.strip() or not value.strip() for key, value in operations.items()):
            raise ValueError("operations contient une clé ou un chemin vide.")
        return cls(
            schema_version="1.0",
            project_id=str(raw["project_id"]),
            legacy_source_version=str(raw["legacy_source_version"]),
            principals=tuple(principals), entities=tuple(entities),
            services={str(k): str(v) for k, v in services.items()},
            interfaces={str(k): str(v) for k, v in interfaces.items()},
            version=version,
            operations=operations,
        )

    def resolve(self, project_path: Path, value: str) -> Path:
        candidate = Path(value)
        return candidate if candidate.is_absolute() else (project_path.parent / candidate).resolve()

    def active_entities(self) -> tuple[EntityEntry, ...]:
        return tuple(item for item in self.entities if item.active)

    def principal(self, principal_id: str) -> PrincipalEntry:
        for item in self.principals:
            if item.id == principal_id:
                return item
        raise KeyError(principal_id)

    def service_path(self, project_path: Path, name: str) -> Path:
        return self.resolve(project_path, self.services[name])

    def interface_path(self, project_path: Path, name: str) -> Path:
        return self.resolve(project_path, self.interfaces[name])

    def operation_path(self, project_path: Path, name: str) -> Path:
        return self.resolve(project_path, self.operations[name])
