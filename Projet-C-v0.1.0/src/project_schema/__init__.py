"""Schémas neutres de configuration de Projet C."""
from .configs import CausalMotorConfig, LaPosteConfig, ChatConfig
from .project_config import PrincipalEntry, EntityEntry, ProjectConfig
from .entity_registry import RegisteredEntity, EntityRegistry
from .validation import validate_chat_config
from .version import __version__

__all__ = [
    "CausalMotorConfig", "LaPosteConfig", "ChatConfig",
    "PrincipalEntry", "EntityEntry", "ProjectConfig",
    "RegisteredEntity", "EntityRegistry", "validate_chat_config",
    "__version__",
]
