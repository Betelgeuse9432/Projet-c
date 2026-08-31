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

    context = (
        request.get("context")
        if isinstance(request.get("context"), dict)
        else {}
    )

    entity_name = str(
        context.get("agent_display_name")
        or request.get("subject_id")
        or "l'entité"
    )
    recipient_id = str(
        context.get("recipient_id")
        or context.get("sender_id")
        or "l'interlocuteur"
    )

    system_prompt = SYSTEM_PROMPT.replace(
        "__ENTITY_NAME__",
        entity_name,
    )

    causal_frame = (
        request.get("causal_frame")
        if isinstance(request.get("causal_frame"), dict)
        else None
    )
    if task == "encode_message" and causal_frame is not None:
        instruction = ENCODE_CAUSAL_PROMPT

    instruction = (
        instruction
        .replace("__ENTITY_NAME__", entity_name)
        .replace("__RECIPIENT_ID__", recipient_id)
    )

    if task == "encode_message" and causal_frame is not None:
        # Le frame a déjà été compacté à la frontière causal_motor -> La Poste.
        # llm_work ne produit pas un second sens intermédiaire : il documente ce frame au LLM.
        payload = {
            "task": task,
            "causal_frame": causal_frame,
            "recipient": recipient_id,
            "entity": entity_name,
        }
    elif task == "encode_message":
        # Compatibilité historique : les anciens tests et outils synchrones peuvent encore
        # fournir la décision interne complète. Le chemin événementiel actif utilise causal_frame.
        decision = (
            request.get("decision")
            if isinstance(request.get("decision"), dict)
            else {}
        )
        intent = (
            decision.get("communicative_intent")
            if isinstance(decision.get("communicative_intent"), dict)
            else {}
        )
        payload = {
            "task": task,
            "intention": compact_for_encode(intent),
            "recipient": recipient_id,
            "entity": entity_name,
        }
    else:
        payload = {
            "task": task,
            "trigger": request.get("trigger"),
            "context": context,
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
