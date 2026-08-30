from __future__ import annotations

from datetime import datetime
from pathlib import Path

from causal_motor.models import utc_now
from project_schema import CausalMotorConfig, EntityRegistry

from .codec_bridge import CodecBridge
from .runtime import EntityRuntime, _build_causal_engine, build_runtime


def initialize_project(project_path: Path, *, now: datetime | None = None):
    """Initialise uniquement les entités déjà déclarées actives dans project.json.

    Cette fonction ne crée aucune identité ni genèse par défaut.
    """
    return build_runtime(project_path, initialize=True, now=now or utc_now())


def initialize_entity(
    project_path: Path,
    entity_id: str,
    *,
    now: datetime | None = None,
) -> EntityRuntime:
    """Initialise explicitement une entité déjà déclarée dans le registre.

    L'entité peut être inactive. Son `entity.json` et sa `genesis.json` doivent déjà exister.
    """
    project_path = project_path.resolve()
    current = now or utc_now()
    registry = EntityRegistry.load(project_path)
    registered = registry.entity(entity_id)
    motor_path = registry.project.service_path(project_path, "causal_motor")
    motor_config = CausalMotorConfig.load(motor_path)
    engine = _build_causal_engine(
        entity_config_path=registered.config_path,
        motor_config=motor_config,
        motor_config_path=motor_path,
        initialize=True,
        now=current,
    )
    bridge = CodecBridge(
        engine.storage,
        project_path.parent / "runtime" / "llm_work" / entity_id,
    )
    return EntityRuntime(registered.config, engine, bridge)
