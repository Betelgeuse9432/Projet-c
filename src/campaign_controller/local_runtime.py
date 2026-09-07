from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class LocalRuntimeError(RuntimeError):
    pass


def default_runtime_path(config_path: str | os.PathLike[str]) -> Path:
    source = Path(config_path).expanduser().resolve()
    return source.parent / "runtime.local.json"


def load_local_runtime(
    config_path: str | os.PathLike[str],
    runtime_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    path = (
        Path(runtime_path).expanduser().resolve()
        if runtime_path is not None
        else default_runtime_path(config_path)
    )

    if not path.is_file():
        raise LocalRuntimeError(
            "configuration locale absente: "
            f"{path}. Crée ce fichier manuellement à partir de "
            f"{path.with_name('runtime.local.example.json').name}."
        )

    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except json.JSONDecodeError as exc:
        raise LocalRuntimeError(
            f"configuration locale JSON invalide: {path}: {exc}"
        ) from exc
    except OSError as exc:
        raise LocalRuntimeError(
            f"impossible de lire la configuration locale {path}: {exc}"
        ) from exc

    if not isinstance(raw, dict):
        raise LocalRuntimeError("runtime.local.json doit contenir un objet JSON")

    environment = raw.get("environment")
    if not isinstance(environment, dict):
        raise LocalRuntimeError(
            "runtime.local.json doit contenir un objet 'environment'"
        )

    loaded_keys: list[str] = []
    for key, value in environment.items():
        if not isinstance(key, str) or not key.strip():
            raise LocalRuntimeError(
                "les noms de variables dans environment doivent être des chaînes non vides"
            )
        if not isinstance(value, str):
            raise LocalRuntimeError(
                f"la variable locale {key!r} doit être une chaîne JSON"
            )
        os.environ[key] = value
        loaded_keys.append(key)

    return {
        "path": str(path),
        "loaded_keys": sorted(loaded_keys),
    }
