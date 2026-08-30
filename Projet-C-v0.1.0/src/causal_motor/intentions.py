from __future__ import annotations

from typing import Any

from codec_protocol.parametric import axis
from codec_protocol.semantic_frame import first_request
from codec_protocol.output_intent import build_output_intent_vector

from .models import CandidateAction
from .semantics import expression_projection
from .content_competition import compete_content, raw_content_scores
from .communicative_payload import build_communicative_payload, evaluation_target


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _relevance(decoded: dict[str, Any], *axes: str) -> float:
    values = [axis(decoded, name) for name in axes]
    return max(values, default=0.0)


def _question_domains(decoded: dict[str, Any]) -> list[str]:
    result: list[str] = []
    for item in decoded.get("questions", []):
        if not isinstance(item, dict):
            continue
        value = str(item.get("domain", "")).strip()
        if value and value not in result:
            result.append(value)
    return result


def _semantic_focus(decoded: dict[str, Any]) -> list[str]:
    focus: list[str] = []
    for domain in _question_domains(decoded):
        if domain not in focus:
            focus.append(domain)
    for topic in decoded.get("topics", []):
        value = str(topic).strip()
        if value and value not in focus:
            focus.append(value)
    relevance_axes = {
        "memory": "intent.memory_relevance",
        "internal_state": "intent.self_state_relevance",
        "capabilities": "intent.capability_relevance",
        "recent_activity": "intent.activity_relevance",
        "language_understanding": "intent.understanding_relevance",
        "recent_behavior": "intent.behavior_relevance",
        "motivation": "intent.motivation_relevance",
        "external_knowledge": "intent.knowledge_relevance",
        "relationship": "intent.relationship_relevance",
        "answer_relevance": "intent.answer_relevance",
        "desire": "intent.desire_relevance",
        "goals": "intent.goal_relevance",
        "output_origin": "intent.origin_relevance",
        "evaluation": "intent.evaluation_relevance",
    }
    ranked = sorted(
        ((name, axis(decoded, axis_name)) for name, axis_name in relevance_axes.items()),
        key=lambda item: item[1], reverse=True,
    )
    for name, score in ranked:
        if score >= 0.42 and name not in focus:
            focus.append(name)
    return focus[:8]


def _previous_decision(recent_decisions: list[dict[str, Any]]) -> dict[str, Any]:
    if not recent_decisions:
        return {}
    item = recent_decisions[-1]
    return {
        "communicative_intent": item.get("communicative_intent", {}),
        "spoken_text": item.get("text", ""),
        "self_perception": item.get("self_perception", {}),
        "completed_at": item.get("completed_at"),
    }


class IntentionEngine:
    """Transforme une décision de l’entité en intention communicative, jamais en texte.

    Cette couche n'effectue aucun routage question→réponse. Elle expose au codec la décision
    choisie par l’entité, les domaines sémantiques saillants et les sources internes pertinentes.
    Le codec reste uniquement chargé de la réalisation linguistique.
    """

    def __init__(self, capabilities: dict[str, Any], *, subject_id: str, display_name: str):
        def render(value: Any) -> Any:
            if isinstance(value, str):
                return value.replace("{display_name}", display_name)
            if isinstance(value, list):
                return [render(item) for item in value]
            if isinstance(value, dict):
                return {key: render(item) for key, item in value.items()}
            return value

        self.capabilities = render(capabilities)
        self.subject_id = subject_id
        self.display_name = display_name

    def _answer_basis(
        self,
        *,
        actor_id: str,
        decoded: dict[str, Any],
        projection: dict[str, Any],
        relationship_record: dict[str, Any] | None,
        active_goals: list[dict[str, Any]],
        relevant_memories: list[dict[str, Any]],
        context_memories: list[dict[str, Any]],
        recent_dialogue: list[dict[str, Any]],
        recent_decisions: list[dict[str, Any]],
        action_result: dict[str, Any],
        action_kind: str,
    ) -> tuple[dict[str, Any], dict[str, float], dict[str, Any]]:
        raw_scores = raw_content_scores(decoded, recent_decisions)
        competition = compete_content(
            raw_scores,
            action_kind=action_kind,
            forced_action_result=bool(action_result.get("requested")),
        )
        scores = {name: float(value) for name, value in competition["selected"].items()}
        basis: dict[str, Any] = {}

        if scores.get("current_state", 0.0) > 0.0:
            basis["current_state"] = projection.get("actual_affect", {})
        if scores.get("capabilities", 0.0) > 0.0:
            basis["capabilities"] = self.capabilities.get("capabilities", {})
        if scores.get("relationship", 0.0) > 0.0:
            basis["relationship"] = {
                "record": relationship_record or {},
                "relationship_projection": projection.get("relationship", {}),
                "current_tendencies": projection.get("behavioral_tendencies", {}),
                "known_memories": context_memories[:8],
            }
        if scores.get("goals", 0.0) > 0.0:
            basis["active_goals"] = active_goals
        if scores.get("memory", 0.0) > 0.0:
            basis["memory"] = {
                "persistent_memories": relevant_memories[:10],
                "channel_history": recent_dialogue[-16:],
            }
        if scores.get("recent_activity", 0.0) > 0.0:
            basis["recent_activity"] = {
                "dialogue": recent_dialogue[-10:],
                "own_recent_decisions": recent_decisions[-6:],
            }
        if scores.get("understanding", 0.0) > 0.0:
            basis["understanding"] = {
                "decoder_confidence": decoded.get("decoder_confidence", 0.0),
                "ambiguities": decoded.get("ambiguities", []),
                "references": decoded.get("references", []),
            }
        if scores.get("recent_behavior", 0.0) > 0.0:
            basis["recent_behavior"] = {
                "own_recent_decisions": recent_decisions[-6:],
                "dialogue": recent_dialogue[-8:],
            }
        if scores.get("motivation", 0.0) > 0.0:
            basis["previous_motivation"] = _previous_decision(recent_decisions)
        if scores.get("desire", 0.0) > 0.0:
            basis["desire_state"] = {
                "active_goals": active_goals,
                "behavioral_tendencies": projection.get("behavioral_tendencies", {}),
                "actual_affect": projection.get("actual_affect", {}),
            }
        if scores.get("output_origin", 0.0) > 0.0:
            basis["output_origin"] = _previous_decision(recent_decisions)
        if scores.get("evaluation", 0.0) > 0.0:
            basis["evaluation_state"] = {
                "target": evaluation_target(
                    decoded, actor_id, entity_id=self.subject_id, display_name=self.display_name
                ),
                "target_label": str((relationship_record or {}).get("label", actor_id)),
                "actual_affect": projection.get("actual_affect", {}),
                "behavioral_tendencies": projection.get("behavioral_tendencies", {}),
                "relationship": projection.get("relationship", {}),
            }
        identity_selected = scores.get("identity", 0.0) > 0.0
        self_model_selected = scores.get("self_model", 0.0) > 0.0
        if identity_selected or self_model_selected:
            basis["identity"] = {"subject_id": self.subject_id, "display_name": self.display_name}
            if self_model_selected:
                basis["self_model"] = self.capabilities.get("self_model", {})
        if scores.get("external_knowledge", 0.0) > 0.0:
            basis["external_knowledge"] = {
                "reliable_source_available": bool(relevant_memories),
                "memories": relevant_memories[:8],
                "note": "Aucun module de connaissance externe n'est connecté." if not relevant_memories else "Répondre seulement depuis les souvenirs fournis.",
            }
        if action_result.get("requested"):
            basis["action_result"] = action_result

        # Le stimulus n'est jamais une source factuelle. Il ne traverse la frontière vers
        # le codec que pour des actes qui doivent citer/comprendre explicitement l'énoncé
        # (clarification, correction, création, acquiescement).
        basis["current_stimulus"] = {
            "speech_acts": decoded.get("speech_acts", []),
            "questions": decoded.get("questions", []),
            "requests": decoded.get("requests", []),
            "propositions": decoded.get("propositions", []),
            "dialogue_relation": decoded.get("dialogue_relation", {}),
            "pragmatics": decoded.get("pragmatics", {}),
        }
        return basis, scores, competition

    def from_stimulus(
        self,
        *,
        candidate: CandidateAction,
        actor_id: str,
        decoded: dict[str, Any],
        message: str,
        projection: dict[str, Any],
        relationship_record: dict[str, Any] | None,
        active_goals: list[dict[str, Any]],
        relevant_memories: list[dict[str, Any]],
        context_memories: list[dict[str, Any]],
        recent_dialogue: list[dict[str, Any]],
        recent_decisions: list[dict[str, Any]],
        action_result: dict[str, Any],
        channel_context: dict[str, Any],
    ) -> dict[str, Any]:
        answer_basis, source_scores, content_competition = self._answer_basis(
            actor_id=actor_id, decoded=decoded, projection=projection,
            relationship_record=relationship_record, active_goals=active_goals,
            relevant_memories=relevant_memories, context_memories=context_memories,
            recent_dialogue=recent_dialogue, recent_decisions=recent_decisions,
            action_result=action_result, action_kind=candidate.kind,
        )
        focus_map = {
            "current_state": "internal_state", "capabilities": "capabilities",
            "relationship": "relationship", "goals": "goals", "memory": "past_event",
            "recent_activity": "recent_activity", "understanding": "language_understanding",
            "recent_behavior": "recent_behavior", "motivation": "motivation", "desire": "desire",
            "output_origin": "output_origin", "evaluation": "evaluation", "identity": "identity",
            "self_model": "self_model", "external_knowledge": "external_knowledge",
            "action_result": "action",
        }
        focus = [focus_map[name] for name in source_scores if name in focus_map]
        if not focus:
            focus = _semantic_focus(decoded)[:2]
        creative_request = first_request(decoded, "generate_content")
        creative = creative_request is not None
        performance_request = first_request(decoded, "simulate_style")
        kind = candidate.kind
        content_strength = max(
            [
                source_scores["current_state"] if "current_state" in answer_basis else 0.0,
                source_scores["capabilities"] if "capabilities" in answer_basis else 0.0,
                source_scores["relationship"] if "relationship" in answer_basis else 0.0,
                source_scores["goals"] if "active_goals" in answer_basis else 0.0,
                source_scores["memory"] if "memory" in answer_basis else 0.0,
                source_scores["recent_activity"] if "recent_activity" in answer_basis else 0.0,
                source_scores["understanding"] if "understanding" in answer_basis else 0.0,
                source_scores["recent_behavior"] if "recent_behavior" in answer_basis else 0.0,
                source_scores["motivation"] if "previous_motivation" in answer_basis else 0.0,
                source_scores["desire"] if "desire_state" in answer_basis else 0.0,
                source_scores["output_origin"] if "output_origin" in answer_basis else 0.0,
                source_scores["evaluation"] if "evaluation_state" in answer_basis else 0.0,
                max(source_scores.get("identity", 0.0), source_scores.get("self_model", 0.0)) if "identity" in answer_basis or "self_model" in answer_basis else 0.0,
                source_scores["external_knowledge"] if "external_knowledge" in answer_basis else 0.0,
                1.0 if "action_result" in answer_basis or creative else 0.0,
            ]
        )
        # Le contact social du stimulus colore l'expression, mais plus l’entité a un contenu
        # substantiel à transmettre, moins ce signal doit devenir l'objectif principal
        # de SA propre intention. Projection continue, pas classification discrète.
        output_social_contact = axis(decoded, "intent.social_contact") * (1.0 - 0.75 * _clamp(content_strength))

        # L'intention de sortie n'encode pas seulement la forme de l'acte (répondre,
        # clarifier, etc.) : elle encode aussi, numériquement, le contenu que l’entité a choisi
        # de mettre au centre de sa prise de parole. Cela empêche un fort signal social
        # secondaire de transformer par exemple une réponse sur l'état en simple salutation.
        intent_vector = {
            "communicate": candidate.utility if kind in {"communicate", "clarify", "acknowledge"} else 0.0,
            "silence": 0.0,
            "clarify": candidate.utility if kind == "clarify" else 0.0,
            "acknowledge": candidate.utility if kind == "acknowledge" else 0.0,
            "answer": _clamp(0.55 * axis(decoded, "intent.response_expected") + 0.45 * axis(decoded, "intent.information_seeking")),
            "explain": axis(decoded, "intent.explanation_seeking"),
            "confirm": axis(decoded, "intent.confirmation_seeking"),
            "ask": _clamp(max(axis(decoded, "meta.ambiguity_load"), axis(decoded, "meta.reference_ambiguity"))) if kind == "clarify" else 0.0,
            "correct": axis(decoded, "intent.correction_force"),
            "social_contact": _clamp(output_social_contact),
            "creative": 1.0 if creative else 0.0,
            "initiative": 0.0,
            "self_correction": 0.0,
            "reflect": 0.0,
            "disclose_state": 1.0 if "current_state" in answer_basis else 0.0,
            "disclose_relationship": 1.0 if "relationship" in answer_basis else 0.0,
            "disclose_self_model": 1.0 if "self_model" in answer_basis else 0.0,
            "report_action": 1.0 if "action_result" in answer_basis else 0.0,

            "content_internal_state": source_scores["current_state"] if "current_state" in answer_basis else 0.0,
            "content_capabilities": source_scores["capabilities"] if "capabilities" in answer_basis else 0.0,
            "content_relationship": source_scores["relationship"] if "relationship" in answer_basis else 0.0,
            "content_goals": source_scores["goals"] if "active_goals" in answer_basis else 0.0,
            "content_memory": source_scores["memory"] if "memory" in answer_basis else 0.0,
            "content_recent_activity": source_scores["recent_activity"] if "recent_activity" in answer_basis else 0.0,
            "content_understanding": source_scores["understanding"] if "understanding" in answer_basis else 0.0,
            "content_recent_behavior": source_scores["recent_behavior"] if "recent_behavior" in answer_basis else 0.0,
            "content_motivation": source_scores["motivation"] if "previous_motivation" in answer_basis else 0.0,
            "content_desire": source_scores["desire"] if "desire_state" in answer_basis else 0.0,
            "content_output_origin": source_scores["output_origin"] if "output_origin" in answer_basis else 0.0,
            "content_evaluation": source_scores["evaluation"] if "evaluation_state" in answer_basis else 0.0,
            "content_identity": source_scores.get("identity", 0.0) if "identity" in answer_basis else 0.0,
            "content_self_model": source_scores.get("self_model", 0.0) if "self_model" in answer_basis else 0.0,
            "content_external_knowledge": source_scores["external_knowledge"] if "external_knowledge" in answer_basis else 0.0,
            "content_action_result": 1.0 if "action_result" in answer_basis else 0.0,
        }
        may_ask = kind == "clarify" or creative
        if kind == "acknowledge" and axis(decoded, "intent.confirmation_seeking") > 0.5:
            may_ask = False
        required = ["express_the_selected_internal_intention_about_the_current_stimulus"]
        if kind == "clarify":
            required.append(
                "ask_only_for_the_missing_or_ambiguous_information"
            )

        elif kind == "acknowledge":
            greeting_strength = axis(
                decoded,
                "act.greeting",
            )

            reaction_strength = max(
                axis(decoded, "act.social_reaction"),
                axis(decoded, "dialogue.reaction"),
            )

            thanks_strength = axis(
                decoded,
                "act.thanks",
            )

            if greeting_strength >= max(
                reaction_strength,
                thanks_strength,
                0.35,
            ):
                required.append(
                    "respond_to_the_greeting_with_a_short_natural_greeting"
                )

            elif thanks_strength >= max(
                reaction_strength,
                0.35,
            ):
                required.append(
                    "respond_to_the_thanks_naturally_without_adding_unrelated_information"
                )

            elif reaction_strength >= 0.35:
                required.append(
                    "respond_naturally_to_the_social_reaction_without_turning_it_into_an_information_report"
                )

            else:
                required.append(
                    "acknowledge_the_current_stimulus_without_forcing_a_new_topic"
                )

        else:
            required.append(
                "address_the_current_stimulus_using_only_authorized_internal_sources"
            )

        if creative:
            required.append("produce_the_requested_creative_material")
        if performance_request is not None:
            required.append("perform_the_requested_expression_style_without_claiming_it_is_the_internal_state")

        selected_sources = [str(name) for name in source_scores]
        communicative_payload = build_communicative_payload(
            actor_id=actor_id,
            decoded=decoded,
            action_kind=kind,
            intent_vector={key: _clamp(value) for key, value in intent_vector.items()},
            basis=answer_basis,
            selected_sources=selected_sources,
            recent_decisions=recent_decisions,
            performance=performance_request is not None,
        )
        speech_act = str(communicative_payload["speech_act"])
        if communicative_payload["propositions"]:
            required.append("express_each_required_communicative_payload_proposition")
        if communicative_payload["relation_to_previous_turn"] == "expand_previous_answer":
            required.append("add_new_information_instead_of_repeating_the_previous_answer")

        return {
            "authority": f"{self.subject_id}_core",
            "kind": "communicate",
            "decision_origin": "external_stimulus",
            "selected_intention": {
                "kind": kind,
                "utility": round(candidate.utility, 6),
                "reason": candidate.reason,
            },
            "intent_vector": {key: round(_clamp(value), 6) for key, value in intent_vector.items()},
            "parametric_intent": build_output_intent_vector(intent_vector),
            "recipient": actor_id,
            "semantic_focus": focus,
            "communicative_payload": communicative_payload,
            "speech_plan": {
                "act": speech_act,
                "target": actor_id,
                "response_relation": "response_to_external_stimulus",
                "semantic_focus": focus,
                "required_meanings": required,
                "answer_scope": {
                    "authoritative_sources": ["grounding.answer_basis"],
                    "context_only_sources": ["grounding.context_only"],
                    "must_answer_current_message": kind != "clarify",
                    "must_not_reuse_previous_answer_as_current_answer": True,
                },
                "conversation_moves": {
                    "may_ask_question": may_ask,
                    "may_offer_help": False,
                    "may_disclose_internal_state": "current_state" in answer_basis,
                    "may_reference_architecture": "self_model" in answer_basis or "output_origin" in answer_basis,
                },
                "surface_realization": {
                    "lexical_freedom": "high",
                    "paraphrase": "allowed",
                    "mirroring": "allowed_if_natural",
                    "repetition": "forbidden_from_previous_output" if communicative_payload["required_novelty"] >= 0.7 else "avoid_unless_needed",
                    "meta_plan": "do_not_recite",
                },
                "length": "short_to_moderate",
            },
            "content": [],
            "grounding": {
                "answer_basis": answer_basis,
                "context_only": {"recent_dialogue": recent_dialogue[-6:]},
                "source_relevance": {key: round(value, 6) for key, value in source_scores.items()},
                "content_competition": content_competition,
            },
            "performance": {
                "enabled": performance_request is not None,
                "style": str((performance_request or {}).get("style", "none")),
                "actual_state_unchanged": True,
            },
            "style": expression_projection(projection),
            "transport_context": dict(channel_context),
            "expression_provenance": {
                "decision_source": "n_core",
                "semantic_basis_source": "n_core",
                "creative_material_source": "language_codec" if creative else "n_core_or_grounding",
                "exact_wording_source": "language_codec",
            },
            "delivery": {
                "expect_reply": bool(kind == "clarify" or axis(decoded, "intent.social_contact") >= 0.55),
                "expectation_importance": 0.32 if kind == "clarify" else 0.18 if axis(decoded, "intent.social_contact") >= 0.55 else 0.0,
            },
            "validation": {
                "diagnostic_only": False,
                "source_text": message,
                "require_payload_coverage": bool(communicative_payload["propositions"]),
                "require_followup_progression": communicative_payload["relation_to_previous_turn"] in {
                    "expand_previous_answer", "repair_previous_answer", "evaluate_previous_topic",
                },
                "mode": "payload",
                "relationship_stage": str((projection.get("relationship") or {}).get("stage", "initial")),
                "forbid_unsolicited_offer": True,
                "forbid_unsolicited_state_report": "current_state" not in answer_basis,
                "forbid_ungrounded_user_emotion": True,
                "action_available": action_result.get("available") if action_result.get("requested") else None,
            },
        }

    def from_self_correction(
        self,
        *,
        actor_id: str,
        candidate: CandidateAction,
        original_intent: dict[str, Any],
        spoken_text: str,
        self_decoded: dict[str, Any],
        alignment: dict[str, Any],
        projection: dict[str, Any],
        channel_context: dict[str, Any],
        correction_depth: int,
    ) -> dict[str, Any]:
        return {
            "authority": f"{self.subject_id}_core",
            "kind": "communicate",
            "decision_origin": "self_perception",
            "selected_intention": {
                "kind": "self_correct",
                "utility": round(candidate.utility, 6),
                "reason": candidate.reason,
            },
            "intent_vector": {
                "communicate": round(candidate.utility, 6),
                "silence": 0.0,
                "clarify": 0.0,
                "acknowledge": 0.25,
                "answer": 0.0,
                "explain": 0.72,
                "confirm": 0.0,
                "ask": 0.0,
                "correct": 1.0,
                "social_contact": 0.25,
                "creative": 0.0,
                "initiative": 1.0,
                "self_correction": 1.0,
                "reflect": 0.0,
                "disclose_state": 0.0,
                "disclose_relationship": 0.0,
                "disclose_self_model": 0.0,
                "report_action": 0.0,
            },
            "parametric_intent": build_output_intent_vector({
                "communicate": candidate.utility, "acknowledge": 0.25, "explain": 0.72,
                "correct": 1.0, "social_contact": 0.25, "initiative": 1.0, "self_correction": 1.0,
            }),
            "recipient": actor_id,
            "semantic_focus": ["self_expression", "previous_utterance"],
            "communicative_payload": {
                "version": "1.0",
                "speech_act": "self_correct",
                "topic": "previous_utterance",
                "selected_sources": ["self_perception"],
                "propositions": [],
                "evaluation": None,
                "relation_to_previous_turn": "repair_previous_answer",
                "required_novelty": 0.82,
                "previous_output_text": spoken_text[:1200],
                "forbidden_proposition_ids": [],
                "fallback_text": "Attends, ma formulation précédente ne correspondait pas assez bien à mon intention. Je la corrige.",
            },
            "speech_plan": {
                "act": "self_correct",
                "target": actor_id,
                "response_relation": "spontaneous_self_correction",
                "semantic_focus": ["self_expression", "previous_utterance"],
                "required_meanings": [
                    "correct_or_clarify_the_previous_utterance_so_it_better_matches_the_original_internal_intention",
                    "do_not_pretend_the_previous_wording_was_the_original_intention",
                ],
                "answer_scope": {
                    "authoritative_sources": ["grounding.answer_basis"],
                    "context_only_sources": [],
                    "must_answer_current_message": False,
                    "must_not_reuse_previous_answer_as_current_answer": True,
                },
                "conversation_moves": {
                    "may_ask_question": False,
                    "may_offer_help": False,
                    "may_disclose_internal_state": False,
                    "may_reference_architecture": False,
                },
                "surface_realization": {
                    "lexical_freedom": "high", "paraphrase": "allowed",
                    "mirroring": "allowed_if_natural", "repetition": "avoid_unless_needed_for_correction",
                    "meta_plan": "do_not_recite",
                },
                "length": "short",
            },
            "content": [],
            "grounding": {
                "answer_basis": {
                    "original_internal_intent": original_intent,
                    "previous_spoken_text": spoken_text,
                    "self_decoded_previous_utterance": self_decoded,
                    "expression_alignment": alignment,
                },
                "context_only": {},
            },
            "performance": {"enabled": False, "style": "none", "actual_state_unchanged": True},
            "style": expression_projection(projection),
            "transport_context": dict(channel_context),
            "expression_provenance": {
                "decision_source": "n_core",
                "semantic_basis_source": "self_perception",
                "creative_material_source": "none",
                "exact_wording_source": "language_codec",
            },
            "delivery": {"expect_reply": False, "expectation_importance": 0.0},
            "validation": {"diagnostic_only": False, "self_correction_depth": correction_depth + 1,
                           "require_followup_progression": True},
        }

    def from_initiative(
        self,
        *,
        actor_id: str,
        candidate: CandidateAction,
        projection: dict[str, Any],
        channel_context: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "authority": f"{self.subject_id}_core",
            "kind": "communicate",
            "decision_origin": "autonomous_tick",
            "selected_intention": {
                "kind": "initiate_contact", "utility": round(candidate.utility, 6), "reason": candidate.reason,
            },
            "intent_vector": {
                "communicate": round(candidate.utility, 6), "silence": 0.0,
                "clarify": 0.0, "acknowledge": 0.0,
                "answer": 0.0, "explain": 0.0, "confirm": 0.0, "ask": 0.45,
                "correct": 0.0, "social_contact": 0.85, "creative": 0.0,
                "initiative": 1.0, "self_correction": 0.0, "reflect": 0.0,
                "disclose_state": 0.0, "disclose_relationship": 0.0,
                "disclose_self_model": 0.0, "report_action": 0.0,
            },
            "parametric_intent": build_output_intent_vector({
                "communicate": candidate.utility, "ask": 0.45, "social_contact": 0.85, "initiative": 1.0,
            }),
            "recipient": actor_id,
            "semantic_focus": ["social_contact"],
            "communicative_payload": {
                "version": "1.0",
                "speech_act": "initiate_contact",
                "topic": "social_contact",
                "selected_sources": ["initiative"],
                "propositions": [],
                "evaluation": None,
                "relation_to_previous_turn": "autonomous_initiative",
                "required_novelty": 0.3,
                "previous_output_text": "",
                "forbidden_proposition_ids": [],
                "fallback_text": f"Bonjour {actor_id}, j'avais envie de reprendre contact.",
            },
            "speech_plan": {
                "act": "initiate_contact",
                "target": actor_id,
                "response_relation": "autonomous_initiative",
                "semantic_focus": ["social_contact"],
                "required_meanings": ["initiate_contact_because_the_internal_decision_to_speak_was_selected"],
                "answer_scope": {"authoritative_sources": ["grounding.answer_basis"], "context_only_sources": []},
                "conversation_moves": {
                    "may_ask_question": True, "may_offer_help": False,
                    "may_disclose_internal_state": False, "may_reference_architecture": False,
                },
                "surface_realization": {
                    "lexical_freedom": "high", "paraphrase": "allowed",
                    "mirroring": "allowed_if_natural", "repetition": "allowed_if_it_serves_the_current_intent",
                    "meta_plan": "do_not_recite",
                },
                "length": "short",
            },
            "content": [],
            "grounding": {"answer_basis": {"internal_reason": candidate.reason}, "context_only": {}},
            "performance": {"enabled": False, "style": "none", "actual_state_unchanged": True},
            "style": expression_projection(projection),
            "transport_context": dict(channel_context),
            "expression_provenance": {
                "decision_source": "n_core", "semantic_basis_source": "n_core",
                "creative_material_source": "none", "exact_wording_source": "language_codec",
            },
            "delivery": {"expect_reply": True, "expectation_importance": 0.40},
            "validation": {"diagnostic_only": False},
        }
