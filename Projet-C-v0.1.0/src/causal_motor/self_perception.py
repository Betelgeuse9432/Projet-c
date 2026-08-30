from __future__ import annotations

from typing import Any


def _primary_act(decoded: dict[str, Any]) -> str:
    acts = decoded.get("speech_acts", [])
    if not isinstance(acts, list) or not acts:
        return "other"
    index = decoded.get("primary_act", 0)
    if not isinstance(index, int) or not 0 <= index < len(acts):
        index = 0
    item = acts[index]
    return str(item.get("type", "other")) if isinstance(item, dict) else "other"


def _expected_primary_acts(intent: dict[str, Any], plan: dict[str, Any]) -> set[str]:
    act = str(plan.get("act", "")).strip()
    if act == "express_intention":
        vector = intent.get("intent_vector", {}) if isinstance(intent.get("intent_vector"), dict) else {}
        if float(vector.get("self_correction", 0.0)) >= 0.5 or float(vector.get("correct", 0.0)) >= 0.75:
            return {"correction", "statement", "answer"}
        if float(vector.get("creative", 0.0)) >= 0.5:
            return {"question", "statement", "answer", "social_reaction", "other"}
        if float(vector.get("clarify", 0.0)) >= 0.45 or float(vector.get("ask", 0.0)) >= 0.55:
            return {"question", "answer", "statement"}
        if float(vector.get("initiative", 0.0)) >= 0.6:
            return {"greeting", "social_reaction", "statement", "question"}
        return {"answer", "statement", "social_reaction", "correction"}
    if act == "greet":
        return {"greeting", "social_reaction"}
    if act in {"correct", "self_correct"}:
        return {"correction", "statement", "answer"}
    if act == "clarify":
        return {"question", "answer", "statement"}
    if act == "acknowledge":
        return {"correction", "social_reaction", "answer", "statement"}
    if act == "social_contact":
        return {"greeting", "social_reaction", "statement", "answer"}
    if act.startswith("answer") or act.startswith("explain") or act in {
        "report_action_result", "state_limit", "capability_limit", "memory_limit",
    }:
        return {"answer", "statement"}
    if act.startswith("react") or act in {"brief_social_response", "respond_to_accusation"}:
        return {"social_reaction", "answer", "statement"}
    if act == "acknowledge_correction":
        return {"correction", "answer", "statement"}
    if act == "initiate_contact":
        return {"greeting", "social_reaction", "statement", "question"}
    if act.startswith("perform"):
        return {"statement", "social_reaction", "answer"}
    return {"statement", "answer", "social_reaction", "other"}


def analyze_expression(intent: dict[str, Any], decoded: dict[str, Any]) -> dict[str, Any]:
    """Compare la décision communicative et l'énoncé tel qu'il est redécodé.

    Le score ne prétend pas mesurer une identité sémantique parfaite. Il expose seulement
    des écarts structurels observables et déterministes que l’entité pourra exploiter plus tard.
    """
    plan = intent.get("speech_plan", {}) if isinstance(intent, dict) else {}
    if not isinstance(plan, dict):
        plan = {}
    moves = plan.get("conversation_moves", {}) if isinstance(plan.get("conversation_moves"), dict) else {}

    actual_primary = _primary_act(decoded)
    expected_primary = _expected_primary_acts(intent, plan)
    act_mismatch = 0.0 if actual_primary in expected_primary else 1.0

    questions = decoded.get("questions", []) if isinstance(decoded.get("questions"), list) else []
    vector = intent.get("intent_vector", {}) if isinstance(intent.get("intent_vector"), dict) else {}
    creative = float(vector.get("creative", 0.0)) >= 0.5
    unauthorized_question = 1.0 if questions and not bool(moves.get("may_ask_question", False)) and not creative else 0.0

    expected_focus = {
        str(item).strip()
        for item in plan.get("semantic_focus", [])
        if str(item).strip()
    } if isinstance(plan.get("semantic_focus"), list) else set()
    actual_focus = {
        str(item.get("domain", "")).strip()
        for item in questions
        if isinstance(item, dict) and str(item.get("domain", "")).strip()
    }
    actual_focus.update(
        str(item).strip()
        for item in decoded.get("topics", [])
        if str(item).strip()
    )
    if creative:
        # Le matériau créatif est délégué au codec : ses thèmes internes ne doivent pas être
        # confondus avec une dérive de l’intention de l’entité.
        focus_mismatch = 0.0
    elif expected_focus:
        focus_overlap = len(expected_focus & actual_focus) / len(expected_focus)
        focus_mismatch = 1.0 - focus_overlap
    else:
        focus_mismatch = 0.0

    confidence = float(decoded.get("decoder_confidence", 0.0))
    confidence = max(0.0, min(1.0, confidence))
    confidence_penalty = 1.0 - confidence

    mismatch = (
        0.45 * act_mismatch
        + 0.30 * unauthorized_question
        + 0.15 * focus_mismatch
        + 0.10 * confidence_penalty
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
        "expected_primary_acts": sorted(expected_primary),
        "observed_primary_act": actual_primary,
        "components": {
            "act_mismatch": act_mismatch,
            "unauthorized_question": unauthorized_question,
            "focus_mismatch": round(focus_mismatch, 6),
            "decoder_confidence_penalty": round(confidence_penalty, 6),
        },
    }
