from __future__ import annotations

import json
import os
import socket
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core import CampaignConfig, CampaignPaths
from .notifications import send_message


ACTIVE_STATES = {"CALIBRATING", "RUNNING", "DRAINING"}


class WatchdogError(RuntimeError):
    pass


@dataclass(frozen=True)
class WatchdogSettings:
    poll_interval_seconds: float = 15.0
    stale_after_seconds: float = 600.0
    alert_cooldown_seconds: float = 300.0


def _read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        raise WatchdogError(f"impossible de lire {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise WatchdogError(f"{path} doit contenir un objet JSON")
    return raw


def load_watchdog_settings(
    config_path: str | os.PathLike[str],
) -> WatchdogSettings:
    raw = _read_json(Path(config_path).expanduser().resolve())
    watchdog = raw.get("watchdog") or {}
    if not isinstance(watchdog, dict):
        raise WatchdogError("watchdog doit être un objet JSON")

    poll = max(1.0, float(watchdog.get("poll_interval_seconds", 15.0)))
    stale = max(poll * 2.0, float(watchdog.get("stale_after_seconds", 600.0)))
    cooldown = max(0.0, float(watchdog.get("alert_cooldown_seconds", 300.0)))
    return WatchdogSettings(
        poll_interval_seconds=poll,
        stale_after_seconds=stale,
        alert_cooldown_seconds=cooldown,
    )


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False

    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        kernel32.SetLastError(0)
        handle = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return int(kernel32.GetLastError()) == 5

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _parse_timestamp(value: object) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def inspect_campaign(config: CampaignConfig, settings: WatchdogSettings) -> dict[str, Any]:
    paths = CampaignPaths.from_config(config)
    state = _read_json(paths.state)
    state_name = str(state.get("state", "IDLE")).upper()
    now = time.time()

    lock = _read_json(paths.lock) if paths.lock.exists() else {}
    try:
        lock_pid = int(lock.get("pid", -1))
    except (TypeError, ValueError):
        lock_pid = -1
    lock_alive = _pid_exists(lock_pid)

    updated_ts = _parse_timestamp(state.get("updated_at"))
    stale_seconds = None if updated_ts is None else max(0.0, now - updated_ts)

    issues: list[dict[str, Any]] = []
    if state_name in ACTIVE_STATES and not lock_alive:
        issues.append(
            {
                "code": "controller_missing",
                "message": (
                    f"état={state_name}, mais aucun contrôleur vivant n'est détecté "
                    f"(pid={lock_pid if lock_pid > 0 else 'absent'})"
                ),
            }
        )

    if (
        state_name in ACTIVE_STATES
        and lock_alive
        and stale_seconds is not None
        and stale_seconds > settings.stale_after_seconds
    ):
        issues.append(
            {
                "code": "state_stale",
                "message": (
                    "aucune progression d'état depuis "
                    f"{stale_seconds:.0f} s "
                    f"(seuil={settings.stale_after_seconds:.0f} s)"
                ),
            }
        )

    return {
        "campaign_id": config.campaign_id,
        "state": state_name,
        "controller_pid": lock_pid if lock_pid > 0 else None,
        "controller_alive": lock_alive,
        "updated_at": state.get("updated_at"),
        "stale_seconds": stale_seconds,
        "completed_runs": state.get("completed_runs"),
        "failed_runs": state.get("failed_runs"),
        "active_runs": state.get("active_runs"),
        "workers": state.get("workers"),
        "issues": issues,
    }


def _alert_text(report: dict[str, Any]) -> str:
    lines = [
        "🚨 Projet C — watchdog campagne",
        "",
        f"Campagne : {report['campaign_id']}",
        f"Machine : {socket.gethostname()}",
        f"État : {report['state']}",
    ]
    for issue in report.get("issues") or []:
        lines.append(f"• {issue['message']}")
    for label, key in (
        ("Runs terminés", "completed_runs"),
        ("Runs échoués", "failed_runs"),
        ("Runs actifs", "active_runs"),
        ("Workers", "workers"),
        ("Dernière mise à jour", "updated_at"),
    ):
        value = report.get(key)
        if value is not None:
            lines.append(f"{label} : {value}")
    return "\n".join(lines)


def _recovery_text(report: dict[str, Any]) -> str:
    return "\n".join(
        [
            "✅ Projet C — watchdog rétabli",
            "",
            f"Campagne : {report['campaign_id']}",
            f"Machine : {socket.gethostname()}",
            f"État : {report['state']}",
            "Le contrôleur est de nouveau dans un état cohérent.",
        ]
    )


def run_watchdog(
    config: CampaignConfig,
    *,
    once: bool = False,
) -> dict[str, Any]:
    settings = load_watchdog_settings(config.source_path)
    active_issue_codes: set[str] = set()
    last_sent_at: dict[str, float] = {}

    while True:
        report = inspect_campaign(config, settings)
        issue_codes = {str(item["code"]) for item in report["issues"]}
        now = time.monotonic()

        if issue_codes:
            newly_active = issue_codes - active_issue_codes
            resend_due = any(
                now - last_sent_at.get(code, float("-inf"))
                >= settings.alert_cooldown_seconds
                for code in issue_codes
            )
            if newly_active or resend_due:
                result = send_message(
                    config.source_path,
                    _alert_text(report),
                    require_enabled=True,
                )
                if result.get("sent"):
                    for code in issue_codes:
                        last_sent_at[code] = now
        elif active_issue_codes:
            send_message(
                config.source_path,
                _recovery_text(report),
                require_enabled=True,
            )

        active_issue_codes = issue_codes

        if once:
            return report
        time.sleep(settings.poll_interval_seconds)
