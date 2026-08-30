from __future__ import annotations
import argparse
from pathlib import Path
from project_runtime import build_runtime
from project_schema import ChatConfig, EntityRegistry, validate_chat_config
from .chat import interactive


def main() -> int:
    p=argparse.ArgumentParser(prog="project-c-chat", description="Terminal de discussion Projet C")
    p.add_argument("--project", type=Path, default=Path("project.json"))
    args=p.parse_args()
    registry=EntityRegistry.load(args.project.resolve())
    chat_path=registry.project.interface_path(args.project.resolve(), "chat_cli")
    cfg=ChatConfig.load(chat_path)
    validate_chat_config(registry, cfg)
    runtime=build_runtime(args.project, initialize=False)
    interactive(
        runtime,
        principal_id=cfg.principal_id,
        default_entity_id=cfg.default_entity_id,
        default_mode=cfg.default_mode,
        timeout_seconds=cfg.timeout_seconds,
        poll_seconds=cfg.poll_seconds,
    )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
