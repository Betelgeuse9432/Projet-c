"""Orchestration multi-entités de Projet C."""
from .codec_bridge import CodecBridge
from .runtime import EntityRuntime, ProjectRuntime, build_runtime
from .scaffold import initialize_entity, initialize_project
from .version import __version__

__all__ = [
    "CodecBridge",
    "EntityRuntime",
    "ProjectRuntime",
    "build_runtime",
    "initialize_entity",
    "initialize_project",
    "__version__",
]
