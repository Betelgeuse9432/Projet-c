from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from threading import Timer
from typing import Any

from la_poste import PosteEventPublisher, PosteEventSubscription
from project_schema import LaPosteConfig

from .config import EngineConfig
from .ollama import OllamaClient, OllamaError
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


def _subject_by_source_name(worker: SharedLLMWorker) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for source in worker.sources:
        name = str(source.config.name)
        subject_id = str(source.config.subject_id)
        if name in mapping and mapping[name] != subject_id:
            raise ValueError(f"Nom de source llm_work ambigu : {name}")
        mapping[name] = subject_id
    return mapping


def _safe_notify(
    publisher: PosteEventPublisher,
    recipient_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    try:
        publisher.notify(recipient_id, event_type, payload)
    except (OSError, ConnectionError, TimeoutError):
        # La réponse/job reste durable dans sa mailbox filesystem. Le destinataire fera une
        # réconciliation unique à son prochain démarrage si le signal est perdu.
        pass


def _schedule_retry(
    publisher: PosteEventPublisher,
    subject_id: str,
    job_id: str,
    delay: float,
) -> None:
    def wake() -> None:
        _safe_notify(
            publisher,
            "llm_work",
            "codec_job_available",
            {"entity_id": subject_id, "job_id": job_id, "retry": True},
        )

    timer = Timer(max(0.05, float(delay)), wake)
    timer.daemon = True
    timer.start()


def _publish_cycle_results(
    worker: SharedLLMWorker,
    publisher: PosteEventPublisher,
    results: list[dict[str, Any]],
) -> None:
    subject_by_name = _subject_by_source_name(worker)
    for item in results:
        dump(item)
        source_name = str(item.get("source", ""))
        subject_id = subject_by_name.get(source_name)
        job_id = str(item.get("job_id", "")).strip()
        status = str(item.get("status", "")).strip()
        if not subject_id or not job_id:
            continue

        if status in {"answered", "already_answered", "dead_letter"}:
            _safe_notify(
                publisher,
                subject_id,
                "codec_reply_available",
                {"entity_id": subject_id, "job_id": job_id, "status": status},
            )
            continue

        if status == "error" and item.get("retry_in_seconds") is not None:
            _schedule_retry(
                publisher,
                subject_id,
                job_id,
                float(item["retry_in_seconds"]),
            )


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
        publisher = PosteEventPublisher(event_host, event_port)
        subscription = PosteEventSubscription(event_host, event_port, "llm_work")
        subscription.connect()

        print(
            f"Codec LLM actif — modèle={config.model}, sources={len(config.sources)}. "
            "Attente événementielle La Poste ; Ctrl+C pour arrêter.",
            flush=True,
        )

        wakeups = 0
        try:
            # Une seule réconciliation au démarrage récupère les jobs persistés pendant l'arrêt.
            startup_results = worker.process_cycle()
            _publish_cycle_results(worker, publisher, startup_results)
            wakeups += 1
            if args.cycles and wakeups >= args.cycles:
                return 0

            while True:
                event = subscription.receive()
                if event.event_type != "codec_job_available":
                    continue
                results = worker.process_cycle()
                _publish_cycle_results(worker, publisher, results)
                wakeups += 1
                if args.cycles and wakeups >= args.cycles:
                    break
        except KeyboardInterrupt:
            print("Service LLM arrêté proprement.")
        finally:
            subscription.close()
        return 0
    return 1
