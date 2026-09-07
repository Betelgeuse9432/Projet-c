from __future__ import annotations

import argparse
import json
import os
import sys

from .core import (
    CampaignConfig,
    CampaignController,
    ControllerError,
    load_status,
    request_stop,
    verify_campaign,
)
from .local_runtime import LocalRuntimeError, load_local_runtime
from .machine import collect_machine_profile
from .notifications import (
    NotificationError,
    discover_chat_ids,
    load_telegram_config,
    send_test_notification,
    try_notify_failed,
)
from .watchdog import WatchdogError, run_watchdog


def _load_config(args: argparse.Namespace) -> CampaignConfig:
    return CampaignConfig.from_file(
        args.config,
        campaign_id=getattr(args, "campaign_id", None),
    )


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def _add_runtime_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--runtime-config",
        help=(
            "configuration locale non versionnée; par défaut "
            "runtime.local.json à côté du JSON de campagne"
        ),
    )


def _require_environment_variable(name: str) -> None:
    if not os.environ.get(name, "").strip():
        raise LocalRuntimeError(
            f"variable locale obligatoire absente ou vide: {name}"
        )


def _validate_notification_runtime(args: argparse.Namespace) -> None:
    settings = load_telegram_config(args.config)

    if args.command == "telegram-discover":
        _require_environment_variable(settings.bot_token_env)
        return

    if args.command == "notify-test":
        _require_environment_variable(settings.bot_token_env)
        _require_environment_variable(settings.chat_id_env)
        return

    if args.command == "watchdog":
        if not settings.enabled:
            raise LocalRuntimeError(
                "notifications.telegram.enabled doit être true pour lancer le watchdog"
            )
        _require_environment_variable(settings.bot_token_env)
        _require_environment_variable(settings.chat_id_env)
        return

    if args.command == "start" and settings.enabled:
        _require_environment_variable(settings.bot_token_env)
        _require_environment_variable(settings.chat_id_env)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="project-c-campaign",
        description="Contrôleur générique de campagnes CPU Projet C.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    start = sub.add_parser("start", help="démarrer ou reprendre une campagne")
    start.add_argument("--config", required=True)
    start.add_argument("--campaign-id", help="remplace campaign_id du JSON")
    _add_runtime_argument(start)

    stop = sub.add_parser("stop", help="demander manuellement l'arrêt propre")
    stop.add_argument("--config", required=True)
    stop.add_argument("--campaign-id", help="remplace campaign_id du JSON")
    _add_runtime_argument(stop)

    status = sub.add_parser("status", help="afficher l'état de la campagne")
    status.add_argument("--config", required=True)
    status.add_argument("--campaign-id", help="remplace campaign_id du JSON")
    _add_runtime_argument(status)

    verify = sub.add_parser("verify", help="vérifier les hashes des runs terminés")
    verify.add_argument("--config", required=True)
    verify.add_argument("--campaign-id", help="remplace campaign_id du JSON")
    _add_runtime_argument(verify)

    doctor = sub.add_parser("doctor", help="inspecter la machine sans lancer de campagne")
    doctor.add_argument("--config", required=True)
    _add_runtime_argument(doctor)

    notify_test = sub.add_parser(
        "notify-test", help="envoyer un message Telegram de test"
    )
    notify_test.add_argument("--config", required=True)
    notify_test.add_argument("--campaign-id", help="remplace campaign_id du JSON")
    _add_runtime_argument(notify_test)

    discover = sub.add_parser(
        "telegram-discover",
        help="lister les chat_id vus par le bot après lui avoir envoyé un message",
    )
    discover.add_argument("--config", required=True)
    _add_runtime_argument(discover)

    watchdog = sub.add_parser(
        "watchdog",
        help="surveiller le contrôleur depuis un processus indépendant",
    )
    watchdog.add_argument("--config", required=True)
    watchdog.add_argument("--campaign-id", help="remplace campaign_id du JSON")
    watchdog.add_argument(
        "--once",
        action="store_true",
        help="faire une seule inspection puis quitter, utile pour les tests",
    )
    _add_runtime_argument(watchdog)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        runtime_info = load_local_runtime(
            args.config,
            getattr(args, "runtime_config", None),
        )
        _validate_notification_runtime(args)

        if args.command == "doctor":
            config = CampaignConfig.from_file(args.config)
            _print(
                {
                    "config": str(config.source_path),
                    "runtime_config": runtime_info["path"],
                    "campaign_dir": str(config.campaign_dir),
                    "working_directory": str(config.working_directory),
                    "machine": collect_machine_profile(config.root_dir),
                }
            )
            return 0

        if args.command == "telegram-discover":
            _print(discover_chat_ids(args.config))
            return 0

        config = _load_config(args)

        if args.command == "start":
            try:
                state = CampaignController(config).run()
            except BaseException as exc:
                try:
                    state = load_status(config)
                except Exception:
                    state = {
                        "campaign_id": config.campaign_id,
                        "state": "FAILED",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                notification = try_notify_failed(
                    config.source_path,
                    config.campaign_id,
                    state,
                    exc,
                )
                if (
                    not notification.get("sent")
                    and notification.get("reason") != "telegram_disabled"
                ):
                    print(
                        "Avertissement notification Telegram: "
                        f"{notification.get('error') or notification.get('reason')}",
                        file=sys.stderr,
                    )
                raise
            _print(state)
            return 0

        if args.command == "stop":
            path = request_stop(config)
            _print(
                {
                    "campaign_id": config.campaign_id,
                    "stop_requested": True,
                    "marker": str(path),
                }
            )
            return 0

        if args.command == "status":
            _print(load_status(config))
            return 0

        if args.command == "verify":
            report = verify_campaign(config)
            _print(report)
            return 0 if report["ok"] else 2

        if args.command == "notify-test":
            _print(send_test_notification(config.source_path, config.campaign_id))
            return 0

        if args.command == "watchdog":
            _print(run_watchdog(config, once=args.once))
            return 0

        parser.error("commande inconnue")
        return 2
    except (
        ControllerError,
        LocalRuntimeError,
        NotificationError,
        WatchdogError,
        OSError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        print(f"Erreur contrôleur campagne: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
