from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from codec_protocol.llm_schemas import schema_for
from codec_protocol.poste import causal_frame_from_intent


SYSTEM_PROMPT = """Tu es un codec linguistique exécuté à la demande d'une entité causale de Projet C.
Tu ne prends aucune décision. Tu exécutes uniquement l'instruction reçue.
Tu ne possèdes aucune mémoire conversationnelle ni aucun contexte caché.
Tu réponds uniquement avec l'objet JSON demandé."""


DECODE_INSTRUCTION = """Transforme uniquement l'énoncé humain courant en représentation sémantique structurée.

Tu ne vois aucun historique et tu ne dois jamais en reconstruire un.
Décris ce qui est linguistiquement présent dans l'énoncé : actes de parole, questions, propositions, références, indices temporels et pragmatiques.
Si une référence dépend d'un tour absent, marque-la comme implicite ou ambiguë au lieu de l'inventer.
Ne décide jamais ce que l'entité doit penser, ressentir, mémoriser ou faire.

Rôles du tour courant :
- sender_id est le locuteur humain ;
- recipient_id est l'entité à qui il parle ;
- les pronoms de première personne renvoient normalement au sender ;
- les pronoms de deuxième personne renvoient normalement au recipient.

Retourne uniquement le JSON conforme au schéma imposé."""


ENCODE_INSTRUCTION = """Transforme l'intention causale fournie en langage humain naturel.

L'intention a déjà été décidée par l'entité. Tu ne dois ni la modifier, ni choisir un autre sujet, ni ajouter un fait, une émotion, une préférence, un souvenir ou une relation absente.
Le causal_frame est l'unique source de sens pour cette opération.

Lis notamment :
- selected_intention et speech_plan pour savoir quel acte réaliser ;
- selected_sources et state_basis pour savoir quelles données sont autorisées ;
- stimulus_semantics uniquement comme description du stimulus courant auquel l'acte répond ;
- intent_vector, parametric_intent et style comme modulations de la forme, jamais comme contenu à réciter.

Les variables internes sont des causes de la formulation, pas un rapport technique à énumérer. Pour une question ordinaire sur l'état général, synthétise naturellement l'impression globale au lieu de citer chaque dimension interne.
Ne recopie jamais la question ou l'affirmation de l'interlocuteur comme si elle venait de l'entité.
Le locuteur est entity_id et le destinataire est recipient_id.

Si selected_intention.kind vaut self_correct, original_internal_intent indique l'intention à réaliser ; previous_spoken_text indique seulement la formulation précédente jugée inadéquate.

Retourne uniquement : {\"text\":\"...\"}"""


def _decode_payload(request: dict[str, Any]) -> dict[str, Any]:
    trigger = request.get("trigger", {}) if isinstance(request.get("trigger"), dict) else {}
    return {
        "utterance": str(trigger.get("raw_text") or trigger.get("text") or ""),
        "sender_id": str(trigger.get("actor_id") or ""),
        "recipient_id": str(request.get("subject_id") or ""),
        "perception_role": (
            "self_utterance_observation"
            if str(trigger.get("event_type", "")) == "self_utterance_observation"
            else "external_utterance"
        ),
    }


def _encode_payload(request: dict[str, Any]) -> dict[str, Any]:
    decision = request.get("decision", {}) if isinstance(request.get("decision"), dict) else {}
    intent = decision.get("communicative_intent", {}) if isinstance(decision.get("communicative_intent"), dict) else {}
    frame = causal_frame_from_intent(intent)
    return {
        "entity_id": str(request.get("subject_id") or ""),
        "recipient_id": str(frame.get("recipient") or ""),
        "causal_frame": frame,
    }


def build_llm_instruction(request: dict[str, Any]) -> dict[str, Any]:
    task = str(request.get("task", ""))
    if task == "decode_message":
        payload = _decode_payload(request)
        instruction = DECODE_INSTRUCTION
        temperature = 0.05
    elif task == "encode_message":
        payload = _encode_payload(request)
        instruction = ENCODE_INSTRUCTION
        temperature = 0.55
    else:
        raise ValueError(f"Tâche LLM non supportée par le moteur causal : {task!r}")

    prompt = instruction + "\n\nDONNÉES DU JOB COURANT :\n" + json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return {
        "system": SYSTEM_PROMPT,
        "prompt": prompt,
        "schema": deepcopy(schema_for(task)),
        "temperature": temperature,
    }
