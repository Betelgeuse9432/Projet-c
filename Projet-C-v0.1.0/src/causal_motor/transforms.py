from __future__ import annotations

import math


EPSILON = 1e-9
LATENT_LIMIT = 12.0


def sigmoid(value: float) -> float:
    if value >= 0:
        inverse = math.exp(-value)
        return 1.0 / (1.0 + inverse)
    direct = math.exp(value)
    return direct / (1.0 + direct)


def logit(value: float) -> float:
    bounded = min(1.0 - EPSILON, max(EPSILON, value))
    return math.log(bounded / (1.0 - bounded))


def softplus(value: float) -> float:
    if value > 30:
        return value
    if value < -30:
        return math.exp(value)
    return math.log1p(math.exp(value))


def inverse_softplus(value: float) -> float:
    bounded = max(EPSILON, value)
    if bounded > 30:
        return bounded
    return math.log(math.expm1(bounded))


def visible_from_latent(latent: float, transform: str) -> float:
    if transform == "unit_logit":
        return sigmoid(latent)
    if transform == "bipolar_tanh":
        return math.tanh(latent)
    if transform == "positive_log":
        return softplus(latent)
    raise ValueError(f"Transformation inconnue : {transform}")


def latent_from_visible(visible: float, transform: str) -> float:
    if transform == "unit_logit":
        latent = logit(visible)
    elif transform == "bipolar_tanh":
        bounded = min(1.0 - EPSILON, max(-1.0 + EPSILON, visible))
        latent = math.atanh(bounded)
    elif transform == "positive_log":
        latent = inverse_softplus(visible)
    else:
        raise ValueError(f"Transformation inconnue : {transform}")
    return clamp_latent(latent)


def clamp_latent(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("Une valeur latente doit être finie.")
    return min(LATENT_LIMIT, max(-LATENT_LIMIT, value))


def apply_visible_delta(latent: float, delta: float, transform: str) -> float:
    visible = visible_from_latent(latent, transform)
    if transform == "unit_logit":
        target = min(1.0 - EPSILON, max(EPSILON, visible + delta))
    elif transform == "bipolar_tanh":
        target = min(1.0 - EPSILON, max(-1.0 + EPSILON, visible + delta))
    else:
        target = max(EPSILON, visible + delta)
    return latent_from_visible(target, transform)

