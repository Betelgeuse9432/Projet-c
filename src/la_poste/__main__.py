from __future__ import annotations

import argparse
from pathlib import Path

from project_schema import LaPosteConfig

from .events import PosteEventBroker, PosteEventPublisher


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="project-c-poste",
        description="Service événementiel local de La Poste.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/la_poste.json"),
        help="Configuration de La Poste.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("run", help="Démarrer le broker événementiel de La Poste.")
    subparsers.add_parser("check", help="Vérifier que le broker accepte une notification locale.")
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = LaPosteConfig.load(config_path)
    host, port = config.event_address()

    if args.command == "check":
        try:
            delivered = PosteEventPublisher(host, port).notify(
                "__la_poste_health__",
                "health_check",
                {"source": "project-c-poste-check"},
            )
        except (OSError, ConnectionError, TimeoutError) as error:
            print(f"La Poste indisponible sur {host}:{port} : {error}")
            return 2
        print(
            f"La Poste répond sur {host}:{port} "
            f"(abonnés health={delivered})."
        )
        return 0

    broker = PosteEventBroker(host, port)
    bound_host, bound_port = broker.address
    print("La Poste — service événementiel actif")
    print(f"Écoute : {bound_host}:{bound_port}")
    print("Aucun polling de DB ou de mailbox ; attente bloquante des événements.")
    print("Ctrl+C pour arrêter.\n")

    try:
        broker.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt de La Poste.")
    finally:
        broker.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
