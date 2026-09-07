from __future__ import annotations

import argparse
import json
from pathlib import Path
import threading
import webbrowser

from la_poste import (
    EventMessageRouter,
    PosteEventPublisher,
    PosteEventSubscription,
)

from .gateway import ChatGateway
from .server import ChatUIServer


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Interface web de messagerie de Projet C."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/chat_ui.json"),
        help="Configuration propre à chat_ui.",
    )
    parser.add_argument(
        "--principal",
        default=None,
        help="Principal local à utiliser.",
    )
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Ne pas ouvrir automatiquement le navigateur.",
    )
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = _load_json(config_path)

    principal_id = str(
        args.principal or config.get("principal_id") or ""
    ).strip()
    if not principal_id:
        raise RuntimeError("Aucun principal_id configuré pour chat_ui.")

    poste_config_path = (
        config_path.parent / str(config.get("la_poste_config", "la_poste.json"))
    ).resolve()
    poste_config = _load_json(poste_config_path)

    router_path = (
        poste_config_path.parent / str(poste_config["router_database"])
    ).resolve()
    event_host = str(poste_config.get("event_host") or "127.0.0.1")
    event_port = int(poste_config.get("event_port") or 8770)
    processor_routes = poste_config.get("content_processors", {})
    if not isinstance(processor_routes, dict):
        raise RuntimeError("content_processors invalide dans la configuration de La Poste.")

    host = str(args.host or config.get("host") or "127.0.0.1")
    port = int(args.port or config.get("port") or 8765)

    print("Projet C — démarrage du chat UI")
    print(f"La Poste : {router_path}")
    print(f"Événements : {event_host}:{event_port}")
    print(f"Principal : {principal_id}")

    publisher = PosteEventPublisher(event_host, event_port)
    router = EventMessageRouter(
        router_path,
        publisher,
        processor_routes=processor_routes,
    )
    subscription = PosteEventSubscription(event_host, event_port, principal_id)
    gateway = ChatGateway(
        router,
        principal_id=principal_id,
        event_subscription=subscription,
    )
    server = ChatUIServer(gateway, host=host, port=port)

    url = f"http://{host}:{port}/"
    gateway.start()

    if not args.no_browser:
        timer = threading.Timer(0.5, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()

    print(f"Interface : {url}")
    print("Nouveaux messages : abonnement événementiel La Poste (aucun polling).")
    print("Ctrl+C pour arrêter.\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt du chat UI.")
    finally:
        gateway.stop()
        server.shutdown()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
