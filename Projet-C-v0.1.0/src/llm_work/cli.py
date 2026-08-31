from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from la_poste import PosteEventPublisher, PosteEventSubscription
from project_schema import LaPosteConfig

from .config import EngineConfig
from .ollama import OllamaClient, OllamaError
from .service import EventDrivenLLMService
from .worker import SharedLLMWorker


def dump(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str), flush=True)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        prog="project-c-llm",
        description="Codec LLM partagé de Projet C — adaptateur Ollama",
    )
    result.add_argument("--config", type=Path, default=Path("config/llm_work.json"))
    result.add_argument(
        "--la-poste-config",
        type=Path,
        default=Path("config/la_poste.json"),
        help="Configuration du broker événementiel de La Poste.",
    )
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Créer la configuration du moteur")
    commands.add_parser("check", help="Vérifier Ollama et le modèle configuré")
    commands.add_parser("once", help="Traiter une seule passe de réconciliation")
    run = commands.add_parser("run", help="Attendre les travaux signalés par La Poste")
    run.add_argument(
        "--cycles",
        type=int,
        default=0,
        help="0 = jusqu'à Ctrl+C ; sinon nombre maximal de réveils traités (tests).",
    )
    commands.add_parser("show-config", help="Afficher la configuration effective")
    return result


def build(config_path: Path) -> tuple[EngineConfig, OllamaClient, SharedLLMWorker]:
    config = EngineConfig.load(config_path)
    client = OllamaClient(config)
    return config, client, SharedLLMWorker(config, config_path, client)


def main() -> int:
    args = parser().parse_args()
    if args.command == "init":
        if args.config.exists():
            print(f"Configuration déjà présente : {args.config}")
        else:
            EngineConfig().save(args.config)
            print(f"Configuration créée : {args.config}")
        return 0

    config_path = args.config.resolve()
    config, client, worker = build(config_path)
    if args.command == "show-config":
        dump(asdict(config))
        return 0
    if args.command == "check":
        try:
            models = client.installed_models()
        except OllamaError as error:
            dump({"ollama": "unreachable", "url": config.ollama_url, "error": str(error)})
            return 2
        installed = config.model in models or config.model.split(":", 1)[0] in models
        dump({
            "ollama": "reachable", "url": config.ollama_url,
            "configured_model": config.model, "model_installed": installed,
            "installed_models": models,
        })
        return 0 if installed else 3
    if args.command == "once":
        dump(worker.process_cycle())
        return 0
    if args.command == "run":
        poste_config = LaPosteConfig.load(args.la_poste_config.resolve())
        event_host, event_port = poste_config.event_address()
        service = EventDrivenLLMService(
            worker,
            PosteEventPublisher(event_host, event_port),
            PosteEventSubscription(event_host, event_port, "llm_work"),
            result_handler=dump,
        )

        print(
            f"Codec LLM actif — modèle={config.model}, sources={len(config.sources)}. "
            "Attente événementielle La Poste ; Ctrl+C pour arrêter.",
            flush=True,
        )

        try:
            service.run_forever(max_wakeups=args.cycles)
        except KeyboardInterrupt:
            print("Service LLM arrêté proprement.")
        finally:
            service.stop()
        return 0
    return 1
