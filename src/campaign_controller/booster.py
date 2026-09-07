from __future__ import annotations

import argparse
import getpass
import json
import os
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .local_runtime import load_local_runtime
from .notifications import (
    DEFAULT_CHAT_ID_ENV,
    DEFAULT_TOKEN_ENV,
    NotificationError,
    discover_chat_ids,
    send_test_notification,
)


DEFAULT_DEADMAN_ENV = "PROJECT_C_DEADMAN_URL"


class BoosterError(RuntimeError):
    pass


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BoosterError(f"fichier introuvable: {path}") from None
    except json.JSONDecodeError as exc:
        raise BoosterError(f"JSON invalide dans {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise BoosterError(f"objet JSON attendu dans {path}")
    return value


def _atomic_private_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    data = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def default_campaign_id() -> str:
    host = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in socket.gethostname())
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"remote-{host or 'server'}-{stamp}"


def build_campaign_config(
    template: dict[str, Any],
    *,
    campaign_id: str,
    deadman_enabled: bool,
) -> dict[str, Any]:
    # Deep copy without introducing another dependency.
    raw = json.loads(json.dumps(template))
    raw["campaign_id"] = campaign_id
    raw["fixed_workers"] = None

    calibration = raw.setdefault("calibration", {})
    if not isinstance(calibration, dict):
        raise BoosterError("calibration doit être un objet JSON")
    calibration["enabled"] = True
    calibration.setdefault("candidates", "auto")
    calibration.setdefault("rounds", 1)

    notifications = raw.setdefault("notifications", {})
    if not isinstance(notifications, dict):
        raise BoosterError("notifications doit être un objet JSON")
    telegram = notifications.setdefault("telegram", {})
    if not isinstance(telegram, dict):
        raise BoosterError("notifications.telegram doit être un objet JSON")
    telegram.update(
        {
            "enabled": True,
            "bot_token_env": DEFAULT_TOKEN_ENV,
            "chat_id_env": DEFAULT_CHAT_ID_ENV,
        }
    )
    telegram.setdefault("timeout_seconds", 10)

    deadman = raw.setdefault("deadman", {})
    if not isinstance(deadman, dict):
        raise BoosterError("deadman doit être un objet JSON")
    deadman.update(
        {
            "enabled": bool(deadman_enabled),
            "url_env": DEFAULT_DEADMAN_ENV,
        }
    )
    deadman.setdefault("timeout_seconds", 10)
    deadman.setdefault("interval_seconds", 60)
    deadman.setdefault("grace_seconds", 240)

    return raw


def _private_chats(discovery: dict[str, Any]) -> list[dict[str, Any]]:
    chats = discovery.get("chats") or []
    if not isinstance(chats, list):
        return []
    return [
        chat
        for chat in chats
        if isinstance(chat, dict)
        and str(chat.get("chat_id", "")).strip()
        and chat.get("type") == "private"
    ]


def discover_single_private_chat(
    campaign_config: Path,
    *,
    timeout_seconds: float = 180.0,
    poll_seconds: float = 2.0,
) -> str:
    deadline = time.monotonic() + max(1.0, timeout_seconds)
    last_count = 0
    while time.monotonic() < deadline:
        discovery = discover_chat_ids(campaign_config)
        chats = _private_chats(discovery)
        last_count = len(chats)
        if len(chats) == 1:
            return str(chats[0]["chat_id"])
        if len(chats) > 1:
            raise BoosterError(
                "plusieurs chats privés sont visibles par le bot; définis "
                f"{DEFAULT_CHAT_ID_ENV} explicitement avant de relancer le boosteur"
            )
        time.sleep(max(0.2, poll_seconds))
    raise BoosterError(
        "aucun chat Telegram privé détecté après attente; ouvre le bot, envoie /start, "
        f"puis relance le boosteur (chats détectés={last_count})"
    )


def _secret_from_env_or_prompt(name: str, prompt: str, *, allow_empty: bool = False) -> str:
    current = os.environ.get(name, "").strip()
    if current:
        return current
    if not sys.stdin.isatty():
        if allow_empty:
            return ""
        raise BoosterError(
            f"{name} absent et aucune entrée interactive disponible"
        )
    value = getpass.getpass(prompt).strip()
    if not value and not allow_empty:
        raise BoosterError(f"valeur obligatoire absente: {name}")
    return value


def configure(
    *,
    template_path: Path,
    campaign_config_path: Path,
    runtime_config_path: Path,
    campaign_id: str,
    allow_no_deadman: bool,
    reconfigure: bool,
    discovery_timeout_seconds: float,
) -> dict[str, Any]:
    if runtime_config_path.exists() and campaign_config_path.exists() and not reconfigure:
        runtime = load_local_runtime(campaign_config_path, runtime_config_path)
        config = _read_json(campaign_config_path)
        telegram = ((config.get("notifications") or {}).get("telegram") or {})
        if not telegram.get("enabled"):
            raise BoosterError(
                "configuration locale existante mais Telegram est désactivé; relance avec --reconfigure"
            )
        token = os.environ.get(DEFAULT_TOKEN_ENV, "").strip()
        chat_id = os.environ.get(DEFAULT_CHAT_ID_ENV, "").strip()
        if not token or not chat_id:
            raise BoosterError(
                "configuration locale existante incomplète; relance avec --reconfigure"
            )
        deadman_enabled = bool((config.get("deadman") or {}).get("enabled", False))
        if deadman_enabled and not os.environ.get(DEFAULT_DEADMAN_ENV, "").strip():
            raise BoosterError(
                f"{DEFAULT_DEADMAN_ENV} absent de la configuration locale"
            )
        return {
            "reused": True,
            "campaign_id": str(config.get("campaign_id", campaign_id)),
            "campaign_config": str(campaign_config_path),
            "runtime_config": runtime["path"],
            "deadman_enabled": deadman_enabled,
        }

    template = _read_json(template_path)

    token = _secret_from_env_or_prompt(
        DEFAULT_TOKEN_ENV,
        "Token du bot Telegram (entrée masquée) : ",
    )
    os.environ[DEFAULT_TOKEN_ENV] = token

    deadman_url = os.environ.get(DEFAULT_DEADMAN_ENV, "").strip()
    if not deadman_url and not allow_no_deadman:
        deadman_url = _secret_from_env_or_prompt(
            DEFAULT_DEADMAN_ENV,
            "URL dead-man externe (entrée masquée) : ",
        )
        os.environ[DEFAULT_DEADMAN_ENV] = deadman_url
    deadman_enabled = bool(deadman_url)

    campaign_payload = build_campaign_config(
        template,
        campaign_id=campaign_id,
        deadman_enabled=deadman_enabled,
    )
    _atomic_private_json(campaign_config_path, campaign_payload)

    chat_id = os.environ.get(DEFAULT_CHAT_ID_ENV, "").strip()
    if not chat_id:
        print(
            "Telegram: ouvre maintenant ton bot et envoie /start. "
            "Le boosteur détectera automatiquement le chat_id.",
            flush=True,
        )
        chat_id = discover_single_private_chat(
            campaign_config_path,
            timeout_seconds=discovery_timeout_seconds,
        )
        os.environ[DEFAULT_CHAT_ID_ENV] = chat_id

    environment = {
        DEFAULT_TOKEN_ENV: token,
        DEFAULT_CHAT_ID_ENV: chat_id,
    }
    if deadman_enabled:
        environment[DEFAULT_DEADMAN_ENV] = deadman_url

    _atomic_private_json(runtime_config_path, {"environment": environment})
    load_local_runtime(campaign_config_path, runtime_config_path)
    test_result = send_test_notification(campaign_config_path, campaign_id)

    return {
        "reused": False,
        "campaign_id": campaign_id,
        "campaign_config": str(campaign_config_path),
        "runtime_config": str(runtime_config_path),
        "telegram_test_sent": bool(test_result.get("sent")),
        "deadman_enabled": deadman_enabled,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="project-c-booster",
        description="Prépare automatiquement un serveur de campagne Projet C.",
    )
    parser.add_argument(
        "--template",
        default="config/campaign_controller.example.json",
        help="configuration de campagne modèle versionnée",
    )
    parser.add_argument(
        "--campaign-config",
        default="config/campaign_controller.local.json",
        help="configuration locale de campagne à créer",
    )
    parser.add_argument(
        "--runtime-config",
        default="config/runtime.local.json",
        help="configuration locale contenant les secrets",
    )
    parser.add_argument("--campaign-id", default=None)
    parser.add_argument(
        "--allow-no-deadman",
        action="store_true",
        help="autoriser un test sans surveillance externe de mort complète du serveur",
    )
    parser.add_argument("--reconfigure", action="store_true")
    parser.add_argument("--discovery-timeout", type=float, default=180.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        payload = configure(
            template_path=Path(args.template).expanduser().resolve(),
            campaign_config_path=Path(args.campaign_config).expanduser().resolve(),
            runtime_config_path=Path(args.runtime_config).expanduser().resolve(),
            campaign_id=args.campaign_id or default_campaign_id(),
            allow_no_deadman=args.allow_no_deadman,
            reconfigure=args.reconfigure,
            discovery_timeout_seconds=args.discovery_timeout,
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (BoosterError, NotificationError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Erreur boosteur Projet C: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
