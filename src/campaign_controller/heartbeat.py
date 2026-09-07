from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .local_runtime import LocalRuntimeError, load_local_runtime


DEFAULT_DEADMAN_ENV = "PROJECT_C_DEADMAN_URL"


class HeartbeatError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeadmanSettings:
    enabled: bool = False
    url_env: str = DEFAULT_DEADMAN_ENV
    timeout_seconds: float = 10.0
    interval_seconds: float = 60.0
    grace_seconds: float = 240.0


def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HeartbeatError(f"configuration introuvable: {path}") from None
    except json.JSONDecodeError as exc:
        raise HeartbeatError(f"JSON invalide dans {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise HeartbeatError("la configuration de campagne doit être un objet JSON")
    return raw


def load_deadman_settings(config_path: str | os.PathLike[str]) -> DeadmanSettings:
    raw = _read_json(Path(config_path).expanduser().resolve())
    deadman = raw.get("deadman") or {}
    if not isinstance(deadman, dict):
        raise HeartbeatError("deadman doit être un objet JSON")
    url_env = str(deadman.get("url_env", DEFAULT_DEADMAN_ENV)).strip()
    if not url_env:
        raise HeartbeatError("deadman.url_env ne peut pas être vide")
    return DeadmanSettings(
        enabled=bool(deadman.get("enabled", False)),
        url_env=url_env,
        timeout_seconds=max(1.0, float(deadman.get("timeout_seconds", 10.0))),
        interval_seconds=max(10.0, float(deadman.get("interval_seconds", 60.0))),
        grace_seconds=max(30.0, float(deadman.get("grace_seconds", 240.0))),
    )


def ping_deadman(config_path: str | os.PathLike[str]) -> dict[str, Any]:
    settings = load_deadman_settings(config_path)
    if not settings.enabled:
        return {"sent": False, "reason": "deadman_disabled"}

    url = os.environ.get(settings.url_env, "").strip()
    if not url:
        raise HeartbeatError(
            f"variable d'environnement dead-man absente ou vide: {settings.url_env}"
        )

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"Projet-C-deadman/{socket.gethostname()}",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=settings.timeout_seconds) as response:
            status = int(getattr(response, "status", 200))
            response.read(1024)
    except urllib.error.HTTPError as exc:
        raise HeartbeatError(f"dead-man HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        raise HeartbeatError(f"dead-man inaccessible: {reason or 'erreur réseau'}") from None
    except OSError as exc:
        raise HeartbeatError(f"échec heartbeat: {type(exc).__name__}: {exc}") from None

    if status < 200 or status >= 300:
        raise HeartbeatError(f"dead-man a répondu HTTP {status}")
    return {
        "sent": True,
        "status": status,
        "machine": socket.gethostname(),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="project-c-heartbeat",
        description=(
            "Envoie un heartbeat à un observateur externe. L'observateur doit déclencher "
            "l'alerte Telegram si les heartbeats cessent."
        ),
    )
    parser.add_argument("--config", required=True)
    parser.add_argument("--runtime-config")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        load_local_runtime(args.config, args.runtime_config)
        result = ping_deadman(args.config)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (HeartbeatError, LocalRuntimeError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Erreur heartbeat Projet C: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
