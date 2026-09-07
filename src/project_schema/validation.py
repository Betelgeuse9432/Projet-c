from __future__ import annotations

from .configs import ChatConfig
from .entity_registry import EntityRegistry


def validate_chat_config(registry: EntityRegistry, config: ChatConfig) -> None:
    if config.principal_id not in registry.principals:
        raise ValueError(f"principal_id du chat inconnu : {config.principal_id}")
    registered = registry.entities.get(config.default_entity_id)
    if registered is None:
        raise ValueError(f"default_entity_id du chat inconnu : {config.default_entity_id}")
    if not registered.entry.active:
        raise ValueError(f"default_entity_id du chat inactif : {config.default_entity_id}")
