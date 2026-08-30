from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from project_schema import EntityRegistry


@dataclass(slots=True)
class SourceConfig:
    name: str
    subject_id: str
    interpreter_id: str
    outgoing: str
    incoming: str


@dataclass(slots=True)
class EngineConfig:
    engine_id: str = "project-c.llm-work"
    ollama_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3:8b"
    poll_seconds: float = 0.5
    request_timeout_seconds: float = 180.0
    keep_alive: str = "10m"
    context_tokens: int = 16384
    max_prompt_characters: int = 80000
    max_jobs_per_cycle: int = 8
    max_attempts_per_job: int = 5
    claim_stale_seconds: int = 900
    errors_directory: str = "../runtime/llm_work/errors"
    project_registry: str = "../project.json"
    sources: list[SourceConfig] = field(default_factory=list, repr=False)

    @classmethod
    def load(cls, path: Path) -> "EngineConfig":
        if not path.exists():
            raise FileNotFoundError(f"Configuration llm_work introuvable : {path}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("La configuration llm_work doit être un objet JSON.")
        allowed = set(cls.__dataclass_fields__) - {"sources"}
        extra = set(raw) - allowed
        if extra:
            raise ValueError(f"Clés inconnues dans la configuration llm_work : {sorted(extra)}")
        result = cls(**raw)
        result.sources = result._sources_from_project(path)
        result.validate(path)
        return result

    def _sources_from_project(self, config_path: Path) -> list[SourceConfig]:
        project_path = self.resolve(config_path, self.project_registry).resolve()
        registry = EntityRegistry.load(project_path)
        project_root = project_path.parent
        sources: list[SourceConfig] = []
        for registered in registry.active():
            entity = registered.config
            mailbox_root = project_root / "runtime" / "llm_work" / entity.entity_id
            sources.append(
                SourceConfig(
                    name=entity.display_name,
                    subject_id=entity.entity_id,
                    interpreter_id=entity.interpreter_id,
                    outgoing=str((mailbox_root / "outgoing").resolve()),
                    incoming=str((mailbox_root / "incoming").resolve()),
                )
            )
        return sources

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(self)
        payload.pop("sources", None)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def validate(self, config_path: Path | None = None) -> None:
        parsed = urlparse(self.ollama_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("ollama_url doit être une URL HTTP valide.")
        if not self.model.strip():
            raise ValueError("Le nom du modèle Ollama est vide.")
        if not 0.05 <= self.poll_seconds <= 60:
            raise ValueError("poll_seconds doit être dans [0.05, 60].")
        if self.request_timeout_seconds < 1:
            raise ValueError("request_timeout_seconds doit être positif.")
        if self.context_tokens < 2048:
            raise ValueError("context_tokens est trop faible.")
        if self.max_jobs_per_cycle < 1:
            raise ValueError("max_jobs_per_cycle doit être positif.")
        if self.max_attempts_per_job < 1:
            raise ValueError("max_attempts_per_job doit être positif.")
        if self.claim_stale_seconds < 30:
            raise ValueError("claim_stale_seconds doit valoir au moins 30.")
        if not self.sources:
            raise ValueError("Aucune entité active n'est disponible pour llm_work.")
        identities: set[tuple[str, str]] = set()
        mailbox_paths: set[Path] = set()
        base = config_path or Path.cwd() / "config" / "llm_work.json"
        for source in self.sources:
            identity = (source.subject_id, source.interpreter_id)
            if identity in identities:
                raise ValueError(f"Source dupliquée : {identity}")
            identities.add(identity)
            if not all((source.name, source.subject_id, source.interpreter_id, source.outgoing, source.incoming)):
                raise ValueError("Une source llm_work contient un champ vide.")
            outgoing = self.resolve(base, source.outgoing).resolve()
            incoming = self.resolve(base, source.incoming).resolve()
            if outgoing == incoming:
                raise ValueError(f"Mailbox sortante et entrante identiques pour {source.subject_id}.")
            for value in (outgoing, incoming):
                if value in mailbox_paths:
                    raise ValueError(f"Chemin de mailbox partagé entre plusieurs entités : {value}")
                mailbox_paths.add(value)

    @staticmethod
    def resolve(config_path: Path, value: str) -> Path:
        candidate = Path(value)
        return candidate if candidate.is_absolute() else config_path.parent / candidate
