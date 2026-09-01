from __future__ import annotations

from typing import Any


_SOURCE_DOMAINS = {
    "current_state": {"internal_state"},
    "capabilities": {"capabilities"},
    "relationship": {"relationship"},
    "goals": {"goals"},
    "memory": {"past_event", "memory"},
    "recent_activity": {"recent_activity"},
    "understanding": {"language_understanding"},
    "recent_behavior": {"recent_behavior"},
    "motivation": {"motivation"},
    "desire": {"desire"},
    "output_origin": {"output_origin"},
    "evaluation": {"evaluation"},
    "identity": {"identity", "self_model"},
    "self_model": {"self_model"},
    "external_knowledge": {"external_knowledge"},
    "action_result": {"action"},
    "initiative": {"conversation", "relationship"},
    "self_perception": {"self_expression", "conversation"},
}

_SPEECH_ACT_EXPECTATIONS = {
    "greet": {"greeting", "social_reaction"},
    "social_contact": {"greeting", "social_reaction", "statement", "question"},
    "initiate_contact": {"greeting", "social_reaction", "statement", "question"},
    "respond_to_thanks": {"thanks", "social_reaction", "statement"},
    "social_reaction": {"social_reaction", "statement", "answer"},
    "acknowledge": {"social_reaction", "statement", "answer", "thanks"},
    "answer": {"answer", "statement"},
    "explain": {"answer", "statement"},
    "clarify": {"question"},
    "correct": {"correction", "statement", "answer"},
    "self_correct": {"correction", "statement", "answer"},
    "report_action_result": {"answer", "statement"},
    "perform_style": {"statement", "social_reaction", "answer"},
    "perform_creative_request": {"statement", "answer", "social_reaction", "other"},
    "communicate": {"statement", "answer", "social_reaction", "question", "other"},
}


def _primary_act(decoded: dict[str, Any]) -> str:
    acts = decoded.get("speech_acts", [])
    if not isinstance(acts, list) or not acts:
        return "other"
    index = decoded.get("primary_act", 0)
    if not isinstance(index, int) or not 0 <= index < len(acts):
        index = 0
    item = acts[index]
    return str(item.get("type", "other")) if isinstance(item, dict) else "other"


def _expression_spec(intent: dict[str, Any]) -> dict[str, Any]:
    payload = intent.get("communicative_payload", {}) if isinstance(intent, dict) else {}
    return payload if isinstance(payload, dict) else {}


def _expected_primary_acts(intent: dict[str, Any], spec: dict[str, Any]) -> set[str]:
    speech_act = str(spec.get("speech_act", "")).strip()
    if speech_act in _SPEECH_ACT_EXPECTATIONS:
        return set(_SPEECH_ACT_EXPECTATIONS[speech_act])

    selected = intent.get("selected_intention", {}) if isinstance(intent.get("selected_intention"), dict) else {}
    selected_kind = str(selected.get("kind", ""))
    if selected_kind == "self_correct":
        return set(_SPEECH_ACT_EXPECTATIONS["self_correct"])
    if selected_kind == "initiate_contact":
        return set(_SPEECH_ACT_EXPECTATIONS["initiate_contact"])

    plan = intent.get("speech_plan", {}) if isinstance(intent.get("speech_plan"), dict) else {}
    plan_act = str(plan.get("act", "")).strip()
    return set(_SPEECH_ACT_EXPECTATIONS.get(plan_act, _SPEECH_ACT_EXPECTATIONS["communicate"]))


def _expected_domains(spec: dict[str, Any]) -> set[str]:
    result: set[str] = set()
    targets = spec.get("response_targets", {})
    if isinstance(targets, dict):
        for item in targets.get("questions", []) if isinstance(targets.get("questions"), list) else []:
            if isinstance(item, dict) and str(item.get("domain", "")).strip():
                result.add(str(item["domain"]).strip())
    for source in spec.get("selected_sources", []) if isinstance(spec.get("selected_sources"), list) else []:
        result.update(_SOURCE_DOMAINS.get(str(source), set()))
    return result


def _observed_domains(decoded: dict[str, Any]) -> set[str]:
    result = {
        str(item.get("domain", "")).strip()
        for item in decoded.get("questions", [])
        if isinstance(item, dict) and str(item.get("domain", "")).strip()
    }
    for topic in decoded.get("topics", []) if isinstance(decoded.get("topics"), list) else []:
        value = str(topic).strip()
        if value:
            result.add(value)
    return result


def _question_authorized(spec: dict[str, Any]) -> bool:
    speech_act = str(spec.get("speech_act", ""))
    if speech_act in {"clarify", "initiate_contact", "social_contact", "communicate"}:
        return True
    targets = spec.get("response_targets", {})
    if isinstance(targets, dict):
        # Répondre à une question ne donne pas pour autant le droit d'en poser une nouvelle.
        requests = targets.get("requests", [])
        if isinstance(requests, list) and any(
            isinstance(item, dict) and str(item.get("action", "")) == "ask"
            for item in requests
        ):
            return True
    return False


def _target_coverage(spec: dict[str, Any], decoded: dict[str, Any]) -> float:
    """Mesure grossièrement si la surface redécodée reste sur la cible sémantique décidée."""
    expected = _expected_domains(spec)
    if not expected:
        return 1.0
    observed = _observed_domains(decoded)
    if not observed:
        # Une phrase déclarative brève peut réaliser un domaine sans créer une question/tag de topic.
        # On ne la condamne pas automatiquement : ce signal reste seulement partiel.
        return 0.65
    return min(1.0, len(expected & observed) / max(1, len(expected)))


def _grounding_drift(spec: dict[str, Any], decoded: dict[str, Any]) -> float:
    """Détecte uniquement des dérives observables depuis le frame redécodé.

    On ne prétend pas prouver la vérité sémantique. On pénalise surtout une réponse qui se met à
    parler d'un domaine clairement non autorisé alors que l'intention était ciblée.
    """
    selected = {
        str(value)
        for value in spec.get("selected_sources", [])
        if str(value).strip()
    } if isinstance(spec.get("selected_sources"), list) else set()
    if not selected:
        return 0.0
    allowed_domains: set[str] = set()
    for source in selected:
        allowed_domains.update(_SOURCE_DOMAINS.get(source, set()))
    if not allowed_domains:
        return 0.0
    observed = _observed_domains(decoded)
    if not observed:
        return 0.0
    foreign = {domain for domain in observed if domain not in allowed_domains}
    if not foreign:
        return 0.0
    return min(1.0, len(foreign) / max(1, len(observed)))


def analyze_expression(intent: dict[str, Any], decoded: dict[str, Any]) -> dict[str, Any]:
    """Compare l'énoncé redécodé à la spécification d'expression de l'entité.

    Cette analyse reste causale et structurelle. Elle ne relit pas le français, ne compare pas des
    mots-clés et ne demande pas au worker LLM de décider si Nora a « bien parlé ».
    """
    spec = _expression_spec(intent)
    actual_primary = _primary_act(decoded)
    expected_primary = _expected_primary_acts(intent, spec)
    act_mismatch = 0.0 if actual_primary in expected_primary else 1.0

    questions = decoded.get("questions", []) if isinstance(decoded.get("questions"), list) else []
    unauthorized_question = 1.0 if questions and not _question_authorized(spec) else 0.0

    target_coverage = _target_coverage(spec, decoded)
    target_mismatch = 1.0 - target_coverage
    grounding_drift = _grounding_drift(spec, decoded)

    confidence = max(0.0, min(1.0, float(decoded.get("decoder_confidence", 0.0) or 0.0)))
    confidence_penalty = 1.0 - confidence

    mismatch = (
        0.38 * act_mismatch
        + 0.22 * unauthorized_question
        + 0.22 * target_mismatch
        + 0.10 * grounding_drift
        + 0.08 * confidence_penalty
    )
    mismatch = max(0.0, min(1.0, mismatch))
    alignment = 1.0 - mismatch

    if mismatch >= 0.55:
        level = "high_mismatch"
    elif mismatch >= 0.25:
        level = "noticeable_mismatch"
    else:
        level = "aligned"

    return {
        "alignment_score": round(alignment, 6),
        "mismatch_score": round(mismatch, 6),
        "level": level,
        "expression_spec_version": str(spec.get("version", "")),
        "expected_speech_act": str(spec.get("speech_act", "")),
        "expected_primary_acts": sorted(expected_primary),
        "observed_primary_act": actual_primary,
        "expected_domains": sorted(_expected_domains(spec)),
        "observed_domains": sorted(_observed_domains(decoded)),
        "components": {
            "act_mismatch": round(act_mismatch, 6),
            "unauthorized_question": round(unauthorized_question, 6),
            "target_mismatch": round(target_mismatch, 6),
            "grounding_drift": round(grounding_drift, 6),
            "decoder_confidence_penalty": round(confidence_penalty, 6),
        },
    }
