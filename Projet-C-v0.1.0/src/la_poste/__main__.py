from __future__ import annotations

import argparse
from pathlib import Path

from project_schema import LaPosteConfig

from .events import PosteEventBroker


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
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = LaPosteConfig.load(config_path)
    host, port = config.event_address()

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
