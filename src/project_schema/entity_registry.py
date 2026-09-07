from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from causal_motor.entity_config import EntityConfig
from .project_config import EntityEntry, PrincipalEntry, ProjectConfig


@dataclass(frozen=True, slots=True)
class RegisteredEntity:
    entry: EntityEntry
    config_path: Path
    config: EntityConfig


@dataclass(frozen=True, slots=True)
class EntityRegistry:
    project_path: Path
    project: ProjectConfig
    entities: dict[str, RegisteredEntity]
    principals: dict[str, PrincipalEntry]

    @classmethod
    def load(cls, project_path: Path) -> "EntityRegistry":
        project_path = project_path.resolve()
        project = ProjectConfig.load(project_path)
        principals = {item.id: item for item in project.principals}
        entities: dict[str, RegisteredEntity] = {}
        database_paths: dict[Path, str] = {}
        for entry in project.entities:
            config_path = project.resolve(project_path, entry.config)
            config = EntityConfig.load(config_path)
            if config.entity_id != entry.entity_id:
                raise ValueError(
                    f"Incohérence entity_id : registre={entry.entity_id}, fichier={config.entity_id}."
                )
            if config.primary_contact_id not in principals:
                raise ValueError(
                    f"primary_contact_id inconnu pour {config.entity_id} : {config.primary_contact_id}"
                )
            db = config.database_path(config_path)
            if db in database_paths:
                raise ValueError(
                    f"Deux entités partagent la même DB : {database_paths[db]} et {config.entity_id}."
                )
            database_paths[db] = config.entity_id
            entities[entry.entity_id] = RegisteredEntity(entry, config_path, config)
        return cls(project_path, project, entities, principals)

    def active(self) -> tuple[RegisteredEntity, ...]:
        return tuple(self.entities[item.entity_id] for item in self.project.active_entities())

    def entity(self, entity_id: str) -> RegisteredEntity:
        try:
            return self.entities[entity_id]
        except KeyError as error:
            raise KeyError(f"Entité inconnue : {entity_id}") from error
