from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codec_protocol.poste import LLM_WORK_ID, service_channel_id
from la_poste import (
    Channel,
    EventMessageRouter,
    PosteEventPublisher,
    PosteEventSubscription,
)
from project_schema import LaPosteConfig

from .config import EngineConfig
from .ollama import OllamaClient, OllamaError
from .poste_processor import PosteCodecProcessor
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
    commands.add_parser("once", help="Traiter une seule passe de réconciliation legacy")
    run = commands.add_parser("run", help="Attendre les enveloppes linguistiques de La Poste")
    run.add_argument(
        "--cycles",
        type=int,
        default=0,
        help="0 = jusqu'à Ctrl+C ; sinon nombre maximal de réveils traités (tests).",
    )
    commands.add_parser("show-config", help="Afficher la configuration effective")
    return result


def build(config_path: Path) -> tuple[EngineConfig, OllamaClient]:
    config = EngineConfig.load(config_path)
    return config, OllamaClient(config)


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
    config, client = build(config_path)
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
        # Compatibilité explicite : la commande de maintenance historique lit encore les anciennes
        # mailboxes. Le service ``run`` ci-dessous n'en dépend plus du tout.
        worker = SharedLLMWorker(config, config_path, client)
        dump(worker.process_cycle())
        return 0
    if args.command == "run":
        poste_path = args.la_poste_config.resolve()
        poste_config = LaPosteConfig.load(poste_path)
        event_host, event_port = poste_config.event_address()
        publisher = PosteEventPublisher(event_host, event_port)
        router = EventMessageRouter(
            poste_config.router_path(poste_path),
            publisher,
            processor_routes=poste_config.processor_routes(),
        )
        now = datetime.now(timezone.utc)
        for source in config.sources:
            router.register_channel(
                Channel(
                    channel_id=service_channel_id(source.subject_id),
                    kind="private",
                    visibility="private",
                    members=(str(source.subject_id), LLM_WORK_ID),
                ),
                now,
            )

        processor = PosteCodecProcessor(config, client)
        service = EventDrivenLLMService(
            None,
            publisher,
            PosteEventSubscription(event_host, event_port, LLM_WORK_ID),
            router=router,
            processor=processor,
            result_handler=dump,
        )

        print(
            f"Codec LLM actif — modèle={config.model}, sources={len(config.sources)}. "
            "Transport causal via La Poste ; attente événementielle, Ctrl+C pour arrêter.",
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
