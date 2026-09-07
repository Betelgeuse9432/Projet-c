from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import Coupling, VariableDefinition
from .transforms import latent_from_visible


KNOWN_TRANSFORMS = {"unit_logit", "bipolar_tanh", "positive_log"}


@dataclass(frozen=True, slots=True)
class ModelDefinition:
    model_id: str
    version: str
    variables: dict[str, VariableDefinition]
    couplings: tuple[Coupling, ...]
    fingerprint: str
    legacy_fingerprint: str

    @classmethod
    def load(cls, path: Path) -> "ModelDefinition":
        raw_bytes = path.read_bytes()
        raw = json.loads(raw_bytes)
        canonical_bytes = json.dumps(
            raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        variables: dict[str, VariableDefinition] = {}
        for item in raw.get("variables", []):
            definition = VariableDefinition(**item)
            if definition.id in variables:
                raise ValueError(f"Variable dupliquée : {definition.id}")
            if definition.transform not in KNOWN_TRANSFORMS:
                raise ValueError(f"Transformation invalide pour {definition.id}")
            latent_from_visible(definition.baseline, definition.transform)
            if definition.half_life_hours is not None and definition.half_life_hours <= 0:
                raise ValueError(f"Demi-vie invalide pour {definition.id}")
            if not 0 <= definition.plasticity <= 1:
                raise ValueError(f"Plasticité invalide pour {definition.id}")
            variables[definition.id] = definition

        if not 50 <= len(variables) <= 100:
            raise ValueError(
                f"Le modèle doit contenir 50 à 100 variables ; trouvé : {len(variables)}"
            )

        couplings = tuple(Coupling(**item) for item in raw.get("couplings", []))
        for coupling in couplings:
            if coupling.source not in variables or coupling.target not in variables:
                raise ValueError(f"Couplage vers une variable inconnue : {coupling}")
            if coupling.source == coupling.target:
                raise ValueError(f"Auto-couplage interdit : {coupling.source}")
        return cls(
            model_id=str(raw["model_id"]),
            version=str(raw["version"]),
            variables=variables,
            couplings=couplings,
            fingerprint=hashlib.sha256(canonical_bytes).hexdigest(),
            legacy_fingerprint=hashlib.sha256(raw_bytes).hexdigest(),
        )

    def validate_genesis(self, genesis: dict[str, Any], subject_id: str) -> None:
        if genesis.get("subject_id") != subject_id:
            raise ValueError(f"La genèse n'appartient pas au sujet {subject_id!r}.")
        values = genesis.get("initial_values", {})
        missing = sorted(set(self.variables) - set(values))
        extra = sorted(set(values) - set(self.variables))
        if missing or extra:
            raise ValueError(f"Genèse incohérente ; manquantes={missing}, inconnues={extra}")
        for variable_id, visible in values.items():
            latent_from_visible(float(visible), self.variables[variable_id].transform)

    def latent_genesis(self, genesis: dict[str, Any]) -> dict[str, float]:
        self.validate_genesis(genesis, str(genesis["subject_id"]))
        return {
            variable_id: latent_from_visible(
                float(genesis["initial_values"][variable_id]), definition.transform
            )
            for variable_id, definition in self.variables.items()
        }


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))

