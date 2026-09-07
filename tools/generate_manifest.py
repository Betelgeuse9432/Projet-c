from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import tomllib
from typing import Any


COMPONENTS = (
    "causal_motor",
    "codec_protocol",
    "la_poste",
    "llm_work",
    "project_runtime",
    "project_schema",
    "chat_cli",
    "chat_ui",
    "campaign_controller",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _excluded(root: Path, path: Path) -> bool:
    rel = path.relative_to(root)
    parts = rel.parts
    if not parts:
        return True
    if rel.as_posix() == "MANIFEST.json":
        return True
    if rel.as_posix() == ".github/workflows/finalize-manifest.yml":
        return True
    if any(part in {".git", ".venv", ".pytest_cache", "__pycache__", "build", "dist"} for part in parts):
        return True
    if any(part.endswith(".egg-info") for part in parts):
        return True
    if path.suffix in {".pyc", ".pyo"} or path.name.endswith(".zip"):
        return True
    if len(parts) >= 2 and parts[0] == "config" and path.name.endswith(".local.json"):
        return True
    if parts[0] == "runtime" and path.name != ".gitkeep":
        return True
    if len(parts) >= 4 and parts[0] == "entities" and parts[2] == "data" and path.name != ".gitkeep":
        return True
    if path.name == ".codec_secret":
        return True
    return False


def tracked_payload_files(root: Path) -> list[Path]:
    return sorted(
        (path for path in root.rglob("*") if path.is_file() and not _excluded(root, path)),
        key=lambda path: path.relative_to(root).as_posix(),
    )


def _version_from_file(path: Path) -> str:
    if not path.exists():
        return "0.0.0"
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', path.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else "0.0.0"


def _protocol_version(root: Path) -> str:
    path = root / "src" / "codec_protocol" / "version.py"
    match = re.search(r'^PROTOCOL_VERSION\s*=\s*["\']([^"\']+)["\']', path.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else "unknown"


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"objet JSON attendu: {path}")
    return value


def build_manifest(root: Path, *, generated_utc: str) -> dict[str, Any]:
    with (root / "pyproject.toml").open("rb") as handle:
        pyproject = tomllib.load(handle)
    distribution_version = str(pyproject["project"]["version"])
    project = _read_json(root / "project.json")
    model = _read_json(root / "shared" / "causal_model" / "model.json")
    genesis = _read_json(root / "entities" / "nora" / "genesis.json")

    files: list[dict[str, Any]] = []
    total_bytes = 0
    for path in tracked_payload_files(root):
        data = path.read_bytes()
        total_bytes += len(data)
        files.append(
            {
                "path": path.relative_to(root).as_posix(),
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )

    components = {
        name: _version_from_file(root / "src" / name / "version.py")
        for name in COMPONENTS
    }

    return {
        "manifest_schema": "2.0",
        "distribution": {
            "name": str(pyproject["project"]["name"]),
            "version": distribution_version,
            "archive_name": f"Projet-C-v{distribution_version}.zip",
        },
        "legacy_source": str(project.get("legacy_source_version", "projet-n-0.8.4")),
        "generated_utc": generated_utc,
        "hash_algorithm": "sha256",
        "components": components,
        "contracts": {
            "codec_protocol_data_version": _protocol_version(root),
            "entity_sqlite_schema_version": "3",
            "causal_model_id": model.get("model_id") or model.get("id"),
            "causal_model_version": model.get("version"),
            "nora_genesis_version": genesis.get("genesis_version") or genesis.get("version"),
        },
        "entities": [
            {
                "entity_id": item.get("entity_id"),
                "active": bool(item.get("active", False)),
                "config": item.get("config"),
            }
            for item in project.get("entities", [])
            if isinstance(item, dict)
        ],
        "exclusions": [
            "MANIFEST.json (auto-référence impossible)",
            ".github/workflows/finalize-manifest.yml (workflow de bootstrap temporaire)",
            ".git/",
            ".venv/",
            ".pytest_cache/",
            "__pycache__/ et bytecode Python",
            "build/, dist/, *.egg-info/",
            "*.zip",
            "config/*.local.json",
            "runtime généré sauf .gitkeep",
            "entities/*/data généré sauf .gitkeep",
            ".codec_secret",
        ],
        "file_count": len(files),
        "total_hashed_bytes": total_bytes,
        "files": files,
    }


def write_manifest(root: Path, payload: dict[str, Any]) -> None:
    target = root / "MANIFEST.json"
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Génère le MANIFEST SHA-256 de Projet C.")
    parser.add_argument("--check", action="store_true", help="vérifie le manifeste sans le modifier")
    args = parser.parse_args(argv)
    root = project_root()
    target = root / "MANIFEST.json"

    if args.check:
        if not target.exists():
            print("MANIFEST.json absent", file=sys.stderr)
            return 2
        existing = _read_json(target)
        generated_utc = str(existing.get("generated_utc") or "")
        if not generated_utc:
            print("MANIFEST.json sans generated_utc", file=sys.stderr)
            return 2
        expected = build_manifest(root, generated_utc=generated_utc)
        if existing != expected:
            print("MANIFEST.json n'est pas synchronisé avec le dépôt", file=sys.stderr)
            return 1
        print(f"MANIFEST valide: {expected['file_count']} fichiers")
        return 0

    payload = build_manifest(root, generated_utc=utc_now())
    write_manifest(root, payload)
    print(f"MANIFEST généré: {payload['file_count']} fichiers, {payload['total_hashed_bytes']} octets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
