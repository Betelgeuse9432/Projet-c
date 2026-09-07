from __future__ import annotations

import math
from datetime import datetime

from .definitions import ModelDefinition
from .models import parse_time
from .transforms import clamp_latent, latent_from_visible, visible_from_latent


class DifferentialSystem:
    """Système différentiel couplé dans l'espace latent de l’entité."""

    def __init__(self, model: ModelDefinition):
        self.model = model
        self.baselines_latent = {
            key: latent_from_visible(definition.baseline, definition.transform)
            for key, definition in model.variables.items()
        }

    def derivative(
        self,
        latent: dict[str, float],
        drivers: dict[str, float] | None = None,
    ) -> dict[str, float]:
        rates: dict[str, float] = {}
        for variable_id, definition in self.model.variables.items():
            if definition.half_life_hours is None:
                rates[variable_id] = 0.0
            else:
                decay = math.log(2.0) / definition.half_life_hours
                rates[variable_id] = decay * (
                    self.baselines_latent[variable_id] - latent[variable_id]
                )

        for coupling in self.model.couplings:
            source_definition = self.model.variables[coupling.source]
            source_visible = visible_from_latent(
                latent[coupling.source], source_definition.transform
            )
            centered_source = source_visible - source_definition.baseline
            rates[coupling.target] += coupling.weight_per_hour * centered_source

        for variable_id, rate in (drivers or {}).items():
            if variable_id not in rates:
                raise ValueError(f"Pilote dynamique inconnu : {variable_id}")
            rates[variable_id] += float(rate)
        return rates

    @staticmethod
    def _shift(
        state: dict[str, float], derivative: dict[str, float], scale: float
    ) -> dict[str, float]:
        return {
            key: clamp_latent(value + scale * derivative[key])
            for key, value in state.items()
        }

    def _rk4_step(
        self,
        state: dict[str, float],
        hours: float,
        drivers: dict[str, float],
    ) -> dict[str, float]:
        k1 = self.derivative(state, drivers)
        k2 = self.derivative(self._shift(state, k1, hours / 2.0), drivers)
        k3 = self.derivative(self._shift(state, k2, hours / 2.0), drivers)
        k4 = self.derivative(self._shift(state, k3, hours), drivers)
        return {
            key: clamp_latent(
                value + hours * (k1[key] + 2 * k2[key] + 2 * k3[key] + k4[key]) / 6.0
            )
            for key, value in state.items()
        }

    def integrate(
        self,
        state: dict[str, float],
        elapsed_hours: float,
        *,
        maximum_step_hours: float,
        maximum_elapsed_hours: float,
        drivers: dict[str, float] | None = None,
    ) -> tuple[dict[str, float], bool]:
        if elapsed_hours <= 0:
            return dict(state), False
        truncated = elapsed_hours > maximum_elapsed_hours
        working = dict(state)
        if truncated:
            # Au-delà de la fenêtre simulable, les états rapides sont supposés
            # relaxés. Les traits de personnalité, sans demi-vie, sont préservés.
            for key, definition in self.model.variables.items():
                if definition.half_life_hours is not None:
                    working[key] = self.baselines_latent[key]
            elapsed_hours = maximum_elapsed_hours

        steps = max(1, math.ceil(elapsed_hours / maximum_step_hours))
        step = elapsed_hours / steps
        active_drivers = drivers or {}
        for _ in range(steps):
            working = self._rk4_step(working, step, active_drivers)
        return working, truncated


class StateEngine:
    def __init__(
        self,
        storage,
        model: ModelDefinition,
        *,
        integration_step_minutes: float,
        maximum_elapsed_hours: float,
    ):
        self.storage = storage
        self.model = model
        self.system = DifferentialSystem(model)
        self.maximum_step_hours = integration_step_minutes / 60.0
        self.maximum_elapsed_hours = maximum_elapsed_hours

    def visible_snapshot(self, component: str | None = None) -> dict[str, float]:
        latent = self.storage.latent_state()
        return {
            key: round(visible_from_latent(latent[key], definition.transform), 8)
            for key, definition in self.model.variables.items()
            if component is None or definition.component == component
        }

    def advance(
        self,
        now: datetime,
        drivers: dict[str, float] | None = None,
    ) -> dict[str, object]:
        # Une avance temporelle est une seule transition causale : événement + état atomiques.
        with self.storage.transaction():
            previous = parse_time(self.storage.state_updated_at())
            elapsed_hours = (now - previous).total_seconds() / 3600.0
            if elapsed_hours < -1e-9:
                raise ValueError("Impossible de faire reculer l’état de l’entité dans le temps.")
            if elapsed_hours <= 1e-12:
                return {"elapsed_hours": 0.0, "changed": 0, "truncated": False}
            before = self.storage.latent_state()
            after, truncated = self.system.integrate(
                before, elapsed_hours, maximum_step_hours=self.maximum_step_hours,
                maximum_elapsed_hours=self.maximum_elapsed_hours, drivers=drivers,
            )
            event_id = self.storage.add_event(
                "time_advanced", "state_engine",
                {"from": previous.isoformat(), "to": now.isoformat(), "elapsed_hours": elapsed_hours,
                 "truncated": truncated, "drivers": drivers or {}}, now,
            )
            changed = self.storage.commit_latent_state(after, now, reason="continuous_dynamics", event_id=event_id)
            return {"elapsed_hours": elapsed_hours, "changed": changed, "truncated": truncated}

    def apply_impulses(
        self,
        visible_deltas: dict[str, float],
        now: datetime,
        *,
        reason: str,
        event_id: int | None = None,
    ) -> int:
        with self.storage.transaction():
            latent = self.storage.latent_state()
            unknown = set(visible_deltas) - set(self.model.variables)
            if unknown:
                raise ValueError(f"Impulsions vers des variables inconnues : {sorted(unknown)}")
            for variable_id, delta in visible_deltas.items():
                definition = self.model.variables[variable_id]
                current_visible = visible_from_latent(latent[variable_id], definition.transform)
                if definition.transform == "bipolar_tanh":
                    target = min(0.999999, max(-0.999999, current_visible + float(delta)))
                elif definition.transform == "unit_logit":
                    target = min(0.999999, max(0.000001, current_visible + float(delta)))
                else:
                    target = max(0.000001, current_visible + float(delta))
                latent[variable_id] = latent_from_visible(target, definition.transform)
            return self.storage.commit_latent_state(latent, now, reason=reason, event_id=event_id)

    def apply_personality_learning(
        self,
        latent_directions: dict[str, float],
        now: datetime,
        *,
        event_id: int,
    ) -> int:
        with self.storage.transaction():
            latent = self.storage.latent_state()
            for variable_id, direction in latent_directions.items():
                definition = self.model.variables.get(variable_id)
                if definition is None or definition.component != "personality":
                    raise ValueError(f"Trait de personnalité inconnu : {variable_id}")
                bounded_direction = min(1.0, max(-1.0, float(direction)))
                latent[variable_id] = clamp_latent(latent[variable_id] + bounded_direction * definition.plasticity)
            return self.storage.commit_latent_state(latent, now, reason="experience_consolidation", event_id=event_id)
