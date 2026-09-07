from __future__ import annotations
import argparse, json
from pathlib import Path
from typing import Any
from causal_motor.models import utc_now
from .runtime import build_runtime
from .scaffold import initialize_entity, initialize_project


def dump(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def parser() -> argparse.ArgumentParser:
    p=argparse.ArgumentParser(prog="project-c", description="Runtime multi-entités de Projet C")
    p.add_argument("--project", type=Path, default=Path("project.json"))
    sub=p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Initialiser les DB des entités actives et La Poste")
    entity_init=sub.add_parser("entity-init", help="Initialiser explicitement une entité déjà déclarée")
    entity_init.add_argument("entity_id")
    sub.add_parser("status", help="Afficher l'état synthétique des entités actives")
    tick=sub.add_parser("tick", help="Exécuter un tick causal pour toutes les entités actives")
    tick.add_argument("--pump", action="store_true", help="Importer/exporter/routage après le tick")
    sub.add_parser("pump", help="Traiter une passe codec + routage sans tick forcé")
    return p


def main() -> int:
    args=parser().parse_args()
    now=utc_now()
    if args.command == "entity-init":
        entity = initialize_entity(args.project, args.entity_id, now=now)
        dump({"project":"project-c","initialized_entity":entity.entity_id,"database":str(entity.engine.storage.path),"time":now})
        return 0
    runtime = initialize_project(args.project, now=now) if args.command == "init" else build_runtime(args.project, initialize=False, now=now)
    if args.command=="init":
        dump({"project":"project-c","initialized":sorted(runtime.entities),"time":now})
        return 0
    if args.command=="status":
        dump({eid:item.engine.status(now) for eid,item in sorted(runtime.entities.items())})
        return 0
    if args.command=="tick":
        result={eid:item.engine.tick(now) for eid,item in sorted(runtime.entities.items())}
        if args.pump:
            result["runtime_pump"]=runtime.pump_once(now)
        dump(result); return 0
    if args.command=="pump":
        dump(runtime.pump_once(now)); return 0
    return 1
