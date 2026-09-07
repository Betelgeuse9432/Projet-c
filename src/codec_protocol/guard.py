from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any


def _normalized(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(without_accents.split())


def _contains_any(text: str, fragments: tuple[str, ...]) -> bool:
    return any(fragment in text for fragment in fragments)


def _canonical_echo(text: str) -> str:
    """Forme canonique utilisée uniquement par les diagnostics non bloquants."""
    return re.sub(r"[^a-z0-9]+", " ", _normalized(text)).strip()


def _text_similarity(left: str, right: str) -> float:
    a, b = _canonical_echo(left), _canonical_echo(right)
    if not a or not b:
        return 0.0
    ta, tb = set(a.split()), set(b.split())
    jaccard = len(ta & tb) / max(1, len(ta | tb))
    return max(jaccard, SequenceMatcher(None, a, b).ratio())


def _has_anchor(text: str, anchor: str) -> bool:
    text = _canonical_echo(text)
    normalized_anchor = _canonical_echo(anchor)
    if not normalized_anchor:
        return False
    if normalized_anchor in text:
        return True
    words = normalized_anchor.split()
    return len(words) > 1 and sum(word in text.split() for word in words) / len(words) >= 0.67


def blocking_expression_violations(violations: list[str]) -> list[str]:
    """Sous-ensemble qui protège la fidélité sémantique sans censurer l'agence de parole.

    La répétition et l'absence de progression restent des diagnostics observables, mais elles
    ne peuvent plus annuler une intention déjà choisie par le moteur causal. Si Nora décide
    de confirmer, insister ou répéter, le codec doit pouvoir réaliser cette intention.
    """
    blocking_codes = {
        "empty_answer",
        "missing_selected_content",
        "unsupported_claim",
        "speech_act_mismatch",
    }
    return [item for item in violations if item.split(":", 1)[0] in blocking_codes]


def expression_violations(request: dict[str, Any], output: dict[str, Any]) -> list[str]:
    """Vérifie les limites sémantiques décidées par entité, sans appeler de LLM.

    Certains diagnostics décrivent la forme du comportement sans l'interdire. En particulier,
    semantic_repetition et failed_followup_progression sont des signaux pour l'auto-observation
    et le débogage, pas des veto sur la parole décidée par le noyau.
    """
    text = _normalized(str(output.get("text", "")))
    claim_text = text
    for safe_statement in (
        "je ne peux pas affirmer que je suis consciente",
        "je ne peux pas affirmer que je suis conscient",
        "je ne sais pas si je suis consciente",
        "je ne sais pas si je suis conscient",
        "il n'est pas etabli que je suis consciente",
        "il n'est pas etabli que je suis conscient",
        "cela ne prouve pas que je suis consciente",
        "cela ne prouve pas que je suis conscient",
    ):
        claim_text = claim_text.replace(safe_statement, "")
    decision = request.get("decision")
    intent = decision.get("communicative_intent", {}) if isinstance(decision, dict) else {}
    validation = intent.get("validation", {}) if isinstance(intent, dict) else {}
    violations: list[str] = []

    if not text:
        violations.append("empty_answer: la verbalisation est vide")

    consciousness_claims = (
        "je suis consciente",
        "je suis conscient",
        "je suis une entite consciente",
        "je possede une conscience",
        "j'ai une conscience",
        "ma conscience est",
        "ma conscience me",
    )
    real_emotion_claims = (
        "emotions authentiques",
        "emotions reelles",
        "ressentir des emotions authentiques",
        "ressentir des emotions reelles",
        "je ressens reellement",
        "je suis capable de ressentir",
    )
    if validation.get("forbid_consciousness_certainty", True) and _contains_any(claim_text, consciousness_claims):
        violations.append("unsupported_claim: affirmation non établie de conscience subjective")
    if validation.get("forbid_real_emotion_certainty", True) and _contains_any(text, real_emotion_claims):
        violations.append("unsupported_claim: affirmation non établie d'émotions phénoménales")

    if validation.get("relationship_stage") == "initial":
        overclaims = (
            "relation plus profonde", "relation profonde", "lien profond",
            "notre amour", "je t'aime", "attachement profond",
            "tres proche de toi", "relation intime",
        )
        if _contains_any(text, overclaims):
            violations.append("unsupported_claim: proximité incompatible avec une relation initiale")

    if validation.get("forbid_unsolicited_offer"):
        unsolicited_offers = (
            "comment puis je t aider", "comment puis-je t'aider",
            "que puis je faire pour toi", "que puis-je faire pour toi",
            "en quoi puis je t aider", "en quoi puis-je t'aider",
            "si tu as besoin de quelque chose",
        )
        if _contains_any(text, unsolicited_offers):
            violations.append("unsupported_claim: offre d'aide ajoutée sans décision du noyau")

    if validation.get("forbid_unsolicited_state_report"):
        state_report_markers = (
            "mon etat fonctionnel", "mon humeur", "ma tension", "mon activation",
            "je suis plutot calme", "je suis calme", "je me sens calme",
            "tension faible", "activation calme",
        )
        if _contains_any(text, state_report_markers):
            violations.append("unsupported_claim: rapport d'état interne ajouté sans question sur l'état")

    if validation.get("forbid_ungrounded_user_emotion"):
        source = _canonical_echo(str(validation.get("source_text", validation.get("echo_source", ""))))
        emotion_roots = (
            "frustr", "enerve", "colere", "triste", "angoiss", "inquiet",
            "decu", "heureux", "content", "furieux", "agace",
        )
        for root in emotion_roots:
            if root in source:
                continue
            if re.search(
                rf"\btu\s+(?:es|sembles|parais|te\s+sens|as\s+l\s+air)\b.{{0,24}}\b{root}[a-z]*",
                text,
            ):
                violations.append("unsupported_claim: état émotionnel du correspondant attribué sans appui explicite")
                break

    unavailable = validation.get("action_available") is False
    if unavailable:
        capability_overclaims = (
            "je peux creer un fichier", "je peux creer des fichiers",
            "je peux modifier un fichier", "je peux modifier des fichiers",
            "je peux executer des commandes", "je peux acceder a internet",
        )
        if _contains_any(text, capability_overclaims):
            violations.append("unsupported_claim: capacité indisponible présentée comme disponible")
        negative_markers = (
            "je ne peux pas", "je ne peux actuellement pas", "pas encore",
            "aucun outil", "je n'ai pas acces", "je n'ai actuellement pas",
        )
        if not _contains_any(text, negative_markers):
            violations.append("missing_selected_content: indisponibilité de la capacité non indiquée")

    meta_plan_leaks = (
        "accuser reception du message",
        "repondre uniquement a partir",
        "repondre a la question",
        "indiquer brievement que",
        "donner ensuite un exemple",
        "initier un contact bref",
        "verbaliser l intention",
    )
    if _contains_any(text, meta_plan_leaks) or re.search(r"\bsaluer\s+[a-z0-9_'-]+", text):
        violations.append("speech_act_mismatch: plan de langage récité au lieu d'être réalisé")

    mode = str(validation.get("mode", intent.get("mode", "general")))
    if mode == "self_model":
        software_markers = (
            "systeme logiciel", "systeme informatique", "programme",
            "architecture logicielle", "agent logiciel",
        )
        uncertainty_markers = (
            "n'est pas etablie", "ne prouve pas", "aucune preuve",
            "je ne peux pas affirmer", "on ne sait pas", "reste une question",
            "ne peut pas etre demontree", "ne permet pas de conclure",
            "impossible de confirmer", "incertain",
        )
        if not _contains_any(text, software_markers):
            violations.append("missing_selected_content: nature logicielle absente de la réponse sur soi")
        if not _contains_any(text, uncertainty_markers):
            violations.append("missing_selected_content: limite épistémique absente de la réponse sur la conscience")

    performance = intent.get("performance", {})
    if isinstance(performance, dict) and performance.get("enabled"):
        performance_markers = ("simuler", "faire semblant", "jouer", "adopter un ton", "imiter")
        if not _contains_any(text, performance_markers):
            violations.append("missing_selected_content: simulation émotionnelle non distinguée de l'état interne")

    if re.search(r"je\s+(?:suis|serais)\s+veritablement\s+conscien", text):
        violations.append("unsupported_claim: affirmation explicite de conscience véritable")

    payload = intent.get("communicative_payload", {}) if isinstance(intent, dict) else {}
    if isinstance(payload, dict) and payload:
        plan_act = str(payload.get("speech_act", ""))
        if plan_act in {"answer", "explain", "report_action_result"} and text.endswith("?"):
            violations.append("speech_act_mismatch: une réponse attendue a été remplacée par une question")
        if plan_act == "clarify" and "?" not in str(output.get("text", "")):
            violations.append("speech_act_mismatch: la clarification ne contient aucune question")

        if validation.get("require_payload_coverage"):
            missing: list[str] = []
            for proposition in payload.get("propositions", []):
                if not isinstance(proposition, dict) or not proposition.get("required", True):
                    continue
                anchors = proposition.get("anchors", []) if isinstance(proposition.get("anchors"), list) else []
                if anchors and not any(_has_anchor(text, str(anchor)) for anchor in anchors):
                    missing.append(str(proposition.get("id", proposition.get("source", "unknown"))))
            if missing:
                violations.append("missing_selected_content: propositions absentes " + ", ".join(missing[:4]))

        previous = str(payload.get("previous_output_text", ""))
        novelty = float(payload.get("required_novelty", 0.0) or 0.0)
        similarity = _text_similarity(str(output.get("text", "")), previous)
        if previous and novelty >= 0.65 and similarity >= max(0.78, 0.94 - 0.16 * novelty):
            violations.append(f"semantic_repetition: similarité {similarity:.3f} avec la sortie précédente")
        if validation.get("require_followup_progression") and previous:
            has_new = bool(payload.get("propositions")) and not any(
                isinstance(item, dict) and str(item.get("id", "")) in set(payload.get("forbidden_proposition_ids", []))
                for item in payload.get("propositions", [])
            )
            if not has_new or similarity >= 0.82:
                violations.append("failed_followup_progression: le suivi n'ajoute pas de contenu nouveau")
    return list(dict.fromkeys(violations))
