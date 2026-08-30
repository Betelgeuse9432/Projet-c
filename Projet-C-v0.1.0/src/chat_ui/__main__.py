from __future__ import annotations

import argparse
from pathlib import Path
import threading
import webbrowser

from project_runtime.runtime import build_runtime

from .gateway import ChatGateway
from .server import ChatUIServer


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Interface de chat de Projet C."
    )

    parser.add_argument(
        "--project",
        type=Path,
        default=Path("project.json"),
        help="Chemin vers project.json",
    )

    parser.add_argument(
        "--principal",
        default=None,
        help="Principal à utiliser.",
    )

    parser.add_argument(
        "--host",
        default="127.0.0.1",
    )

    parser.add_argument(
        "--port",
        type=int,
        default=8765,
    )

    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Ne pas ouvrir automatiquement le navigateur.",
    )

    args = parser.parse_args()

    project_path = args.project.resolve()

    print("Projet C — démarrage du chat UI")
    print(f"Projet : {project_path}")

    runtime = build_runtime(
        project_path,
        initialize=False,
    )

    if args.principal:
        principal_id = args.principal
    else:
        principals = list(
            runtime.registry.principals
        )

        if not principals:
            raise RuntimeError(
                "Aucun principal déclaré dans le projet."
            )

        principal_id = principals[0]

    principal = (
        runtime.registry.principals[
            principal_id
        ]
    )

    print(
        f"Principal : "
        f"{principal.display_name} "
        f"({principal_id})"
    )

    gateway = ChatGateway(
        runtime,
        principal_id=principal_id,
    )

    server = ChatUIServer(
        gateway,
        host=args.host,
        port=args.port,
    )

    url = (
        f"http://{args.host}:"
        f"{args.port}/"
    )

    gateway.start()

    if not args.no_browser:
        timer = threading.Timer(
            0.5,
            lambda: webbrowser.open(url),
        )

        timer.daemon = True
        timer.start()

    print(f"Interface : {url}")
    print("Ctrl+C pour arrêter.\n")

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        print("\nArrêt du chat UI.")

    finally:
        gateway.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())