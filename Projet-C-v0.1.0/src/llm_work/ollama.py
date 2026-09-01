from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .config import EngineConfig


class OllamaError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class GenerationResult:
    output: dict[str, Any]
    model: str
    total_duration: int | None
    prompt_tokens: int | None
    output_tokens: int | None
    format_mode: str = "schema"


class OllamaClient:
    """Adaptateur technique Ollama.

    Il n'ajoute aucune consigne au prompt et ne choisit aucun paramètre comportemental. Le moteur
    causal fournit le système, le prompt, le schéma et la température ; ce client les transmet au
    backend et transforme uniquement la réponse HTTP en ``GenerationResult``.
    """

    def __init__(self, config: EngineConfig):
        self.config = config
        self.base_url = config.ollama_url.rstrip("/")

    def installed_models(self) -> list[str]:
        request = urllib.request.Request(self.base_url + "/api/tags", method="GET")
        try:
            with urllib.request.urlopen(
                request, timeout=min(self.config.request_timeout_seconds, 15)
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as error:
            raise OllamaError(
                f"Ollama est inaccessible sur {self.base_url}: {error}"
            ) from error
        return [
            str(item.get("model") or item.get("name"))
            for item in payload.get("models", [])
            if item.get("model") or item.get("name")
        ]

    def _post_generate(self, body: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            self.base_url + "/api/generate",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.config.request_timeout_seconds
            ) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:1000]
            raise OllamaError(f"Ollama HTTP {error.code}: {detail}") from error
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as error:
            raise OllamaError(f"Échec de génération Ollama : {error}") from error

    @staticmethod
    def _is_grammar_error(error: OllamaError) -> bool:
        lowered = str(error).lower()
        return "grammar" in lowered and ("parse" in lowered or "sampler" in lowered)

    def generate(
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        temperature: float,
    ) -> GenerationResult:
        # ``task`` est un identifiant de corrélation/log. Il n'influence pas la génération.
        _ = task
        body: dict[str, Any] = {
            "model": self.config.model,
            "system": system,
            "prompt": prompt,
            "format": schema,
            "stream": False,
            "think": False,
            "keep_alive": self.config.keep_alive,
            "options": {
                "temperature": float(temperature),
                "num_ctx": self.config.context_tokens,
            },
        }
        format_mode = "schema"
        try:
            payload = self._post_generate(body)
        except OllamaError as error:
            # Repli purement technique si la version d'Ollama ne sait pas compiler le schéma.
            # Le prompt n'est pas modifié et aucune interprétation métier n'est ajoutée.
            if not self._is_grammar_error(error):
                raise
            body["format"] = "json"
            format_mode = "json_fallback"
            payload = self._post_generate(body)

        raw_output = payload.get("response")
        try:
            output = raw_output if isinstance(raw_output, dict) else json.loads(str(raw_output))
        except json.JSONDecodeError as error:
            raise OllamaError("Ollama n'a pas renvoyé l'objet JSON demandé.") from error
        if not isinstance(output, dict):
            raise OllamaError("La sortie structurée d'Ollama n'est pas un objet.")
        return GenerationResult(
            output=output,
            model=str(payload.get("model", self.config.model)),
            total_duration=payload.get("total_duration"),
            prompt_tokens=payload.get("prompt_eval_count"),
            output_tokens=payload.get("eval_count"),
            format_mode=format_mode,
        )
