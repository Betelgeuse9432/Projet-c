from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


TELEGRAM_API_BASE = "https://api.telegram.org"
DEFAULT_TOKEN_ENV = "PROJECT_C_TELEGRAM_BOT_TOKEN"
DEFAULT_CHAT_ID_ENV = "PROJECT_C_TELEGRAM_CHAT_ID"


class NotificationError(RuntimeError):
    pass


@dataclass(frozen=True)
class TelegramNotificationConfig:
    enabled: bool = False
    bot_token_env: str = DEFAULT_TOKEN_ENV
    chat_id_env: str = DEFAULT_CHAT_ID_ENV
    timeout_seconds: float = 10.0


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise NotificationError("la configuration de campagne doit être un objet JSON")
    return raw


def load_telegram_config(config_path: str | os.PathLike[str]) -> TelegramNotificationConfig:
    raw = _read_json(Path(config_path).expanduser().resolve())
    notifications = raw.get("notifications") or {}
    telegram = notifications.get("telegram") or {}
    if not isinstance(telegram, dict):
        raise NotificationError("notifications.telegram doit être un objet JSON")

    token_env = str(telegram.get("bot_token_env", DEFAULT_TOKEN_ENV)).strip()
    chat_id_env = str(telegram.get("chat_id_env", DEFAULT_CHAT_ID_ENV)).strip()
    if not token_env or not chat_id_env:
        raise NotificationError("les noms de variables d'environnement Telegram ne peuvent pas être vides")

    return TelegramNotificationConfig(
        enabled=bool(telegram.get("enabled", False)),
        bot_token_env=token_env,
        chat_id_env=chat_id_env,
        timeout_seconds=max(1.0, float(telegram.get("timeout_seconds", 10.0))),
    )


def _token(settings: TelegramNotificationConfig) -> str:
    token = os.environ.get(settings.bot_token_env, "").strip()
    if not token:
        raise NotificationError(
            f"variable d'environnement {settings.bot_token_env} absente ou vide"
        )
    return token


def _chat_id(settings: TelegramNotificationConfig) -> str:
    chat_id = os.environ.get(settings.chat_id_env, "").strip()
    if not chat_id:
        raise NotificationError(
            f"variable d'environnement {settings.chat_id_env} absente ou vide"
        )
    return chat_id


def _api_request(
    token: str,
    method: str,
    payload: dict[str, Any] | None,
    timeout_seconds: float,
) -> dict[str, Any]:
    url = f"{TELEGRAM_API_BASE}/bot{token}/{method}"
    body = None
    headers: dict[str, str] = {}
    if payload is not None:
        body = urllib.parse.urlencode(payload).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            decoded = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise NotificationError(f"Telegram Bot API a répondu HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        raise NotificationError(f"Telegram Bot API inaccessible: {reason or 'erreur réseau'}") from None
    except OSError as exc:
        raise NotificationError(f"échec réseau Telegram: {type(exc).__name__}: {exc}") from None

    try:
        data = json.loads(decoded)
    except json.JSONDecodeError:
        raise NotificationError("réponse Telegram non JSON") from None

    if not isinstance(data, dict) or not data.get("ok"):
        description = data.get("description") if isinstance(data, dict) else None
        raise NotificationError(f"Telegram a refusé la requête: {description or 'raison inconnue'}")
    return data


def send_message(
    config_path: str | os.PathLike[str],
    text: str,
    *,
    require_enabled: bool = True,
) -> dict[str, Any]:
    settings = load_telegram_config(config_path)
    if require_enabled and not settings.enabled:
        return {"sent": False, "reason": "telegram_disabled"}

    token = _token(settings)
    chat_id = _chat_id(settings)
    clean_text = str(text).strip()
    if not clean_text:
        raise NotificationError("message Telegram vide")
    if len(clean_text) > 4096:
        clean_text = clean_text[:4080] + "\n… [tronqué]"

    data = _api_request(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": clean_text,
            "disable_web_page_preview": "true",
        },
        settings.timeout_seconds,
    )
    result = data.get("result") or {}
    return {
        "sent": True,
        "message_id": result.get("message_id") if isinstance(result, dict) else None,
    }


def discover_chat_ids(config_path: str | os.PathLike[str]) -> dict[str, Any]:
    settings = load_telegram_config(config_path)
    token = _token(settings)
    data = _api_request(token, "getUpdates", None, settings.timeout_seconds)

    chats: dict[str, dict[str, Any]] = {}
    for update in data.get("result") or []:
        if not isinstance(update, dict):
            continue
        message = update.get("message") or update.get("edited_message") or {}
        if not isinstance(message, dict):
            continue
        chat = message.get("chat") or {}
        if not isinstance(chat, dict) or "id" not in chat:
            continue
        chat_id = str(chat["id"])
        chats[chat_id] = {
            "chat_id": chat_id,
            "type": chat.get("type"),
            "username": chat.get("username"),
            "first_name": chat.get("first_name"),
            "last_name": chat.get("last_name"),
            "title": chat.get("title"),
        }

    return {"chats": list(chats.values()), "count": len(chats)}


def build_failed_message(
    campaign_id: str,
    state: dict[str, Any] | None,
    error: BaseException | str,
) -> str:
    state = state or {}
    error_text = str(error)
    lines = [
        "🚨 Projet C — campagne FAILED",
        "",
        f"Campagne : {campaign_id}",
        f"Machine : {socket.gethostname()}",
        f"Erreur : {error_text}",
    ]
    for label, key in (
        ("Runs terminés", "completed_runs"),
        ("Runs échoués", "failed_runs"),
        ("Runs actifs", "active_runs"),
        ("Workers", "workers"),
        ("Mise à jour", "updated_at"),
    ):
        value = state.get(key)
        if value is not None:
            lines.append(f"{label} : {value}")
    return "\n".join(lines)


def try_notify_failed(
    config_path: str | os.PathLike[str],
    campaign_id: str,
    state: dict[str, Any] | None,
    error: BaseException | str,
) -> dict[str, Any]:
    try:
        return send_message(
            config_path,
            build_failed_message(campaign_id, state, error),
            require_enabled=True,
        )
    except Exception as exc:
        # Une panne du canal de notification ne doit jamais masquer ni modifier
        # la panne originale de la campagne.
        return {
            "sent": False,
            "reason": "notification_error",
            "error": f"{type(exc).__name__}: {exc}",
        }


def send_test_notification(
    config_path: str | os.PathLike[str], campaign_id: str
) -> dict[str, Any]:
    return send_message(
        config_path,
        "\n".join(
            [
                "✅ Projet C — test Telegram",
                "",
                f"Campagne : {campaign_id}",
                f"Machine : {socket.gethostname()}",
                "Le canal d'alerte Telegram fonctionne.",
            ]
        ),
        require_enabled=False,
    )
