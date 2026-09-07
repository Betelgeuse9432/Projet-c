from __future__ import annotations

import json
from typing import Any

from codec_protocol.compact import compact_for_encode

from .prompt_parts.system import SYSTEM_PROMPT
from .prompt_parts.decode import DECODE_PROMPT
from .prompt_parts.encode import ENCODE_PROMPT
from .prompt_parts.encode_causal import ENCODE_CAUSAL_PROMPT
from .prompt_parts.corrections import correction_prompt


TASK_PROMPTS = {
    "decode_message": DECODE_PROMPT,
    "encode_message": ENCODE_PROMPT,
}


def build_prompt(
    request: dict[str, Any],
    correction: list[str] | None = None,
) -> tuple[str, str]:

    task = str(request["task"])

    try:
        instruction = TASK_PROMPTS[task]
    except KeyError as error:
        raise ValueError(
            f"Tâche linguistique inconnue : {task}"
        ) from error

    trigger = request.get("trigger") if isinstance(request.get("trigger"), dict) else {}
    causal_frame = request.get("causal_frame") if isinstance(request.get("causal_frame"), dict) else None
    legacy_context = request.get("context") if isinstance(request.get("context"), dict) else {}

    entity_name = str(request.get("subject_id") or "l'entité")
    if task == "encode_message" and causal_frame is not None:
        recipient_id = str(causal_frame.get("recipient") or "l'interlocuteur")
    elif task == "encode_message":
        # Uniquement pour le chemin de compatibilité historique. Le transport La Poste n'envoie
        # jamais cette structure et s'appuie exclusivement sur causal_frame.recipient.
        recipient_id = str(legacy_context.get("recipient_id") or "l'interlocuteur")
    else:
        recipient_id = str(request.get("subject_id") or "l'entité")

    system_prompt = SYSTEM_PROMPT.replace(
        "__ENTITY_NAME__",
        entity_name,
    )

    if task == "encode_message" and causal_frame is not None:
        instruction = ENCODE_CAUSAL_PROMPT

    instruction = (
        instruction
        .replace("__ENTITY_NAME__", entity_name)
        .replace("__RECIPIENT_ID__", recipient_id)
    )

    if task == "encode_message" and causal_frame is not None:
        payload = {
            "task": task,
            "causal_frame": causal_frame,
            "recipient": recipient_id,
            "entity": entity_name,
        }
    elif task == "encode_message":
        decision = request.get("decision") if isinstance(request.get("decision"), dict) else {}
        intent = decision.get("communicative_intent") if isinstance(decision.get("communicative_intent"), dict) else {}
        payload = {
            "task": task,
            "intention": compact_for_encode(intent),
            "recipient": recipient_id,
            "entity": entity_name,
        }
    else:
        payload = {
            "task": task,
            "utterance": str(trigger.get("raw_text") or trigger.get("text") or ""),
            "sender_id": str(trigger.get("actor_id") or ""),
            "recipient_id": str(request.get("subject_id") or ""),
            "perception_role": str(
                (causal_frame or {}).get("perception_role", "external_utterance")
            ),
            "constraints": request.get("constraints"),
        }

    user_prompt = (
        instruction
        + "\n\nDONNÉES :\n"
        + json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )

    if correction:
        user_prompt += correction_prompt(correction)

    return system_prompt, user_prompt
