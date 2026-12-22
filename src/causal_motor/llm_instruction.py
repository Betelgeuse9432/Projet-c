from __future__ import annotations

import json
from typing import Any

from codec_protocol.poste import causal_frame_from_intent


SYSTEM_PROMPT = """Tu es un codec linguistique exécuté à la demande d'une entité causale de Projet C.
Tu n'es ni l'entité, ni son cerveau, ni son contexte conversationnel.
Tu ne prends aucune décision et tu n'inventes aucune mémoire cachée.
Tu exécutes uniquement l'instruction du job courant et tu réponds uniquement avec l'objet JSON demandé."""


DECODE_INSTRUCTION = """Analyse uniquement l'énoncé courant et transforme-le en représentation sémantique structurée conforme au schéma.

PRINCIPE
Tu n'as aucun historique conversationnel. Tu ne dois jamais en reconstruire un, ni supposer ce qui a été dit avant. Ton rôle s'arrête à la compréhension linguistique du message présent. L'entité résoudra ensuite elle-même les références et la continuité avec son propre contexte causal.

CE QUE TU DOIS EXTRAIRE
1. speech_acts : les actes réellement accomplis par l'énoncé, avec leur cible et leur force. Ne transforme pas automatiquement une phrase sociale en question, ni une question en requête d'action.
2. questions : pour chaque question, indique précisément son type, sa cible, son domaine, son aspect sémantique, sa portée temporelle et la forme de réponse demandée.
3. requests : uniquement les actions effectivement demandées. Une question sur ce que l'entité veut faire n'est pas une demande de simuler un style.
4. propositions : le contenu affirmé par le locuteur, avec sujet, prédicat, objet, polarité et certitude. Ne présente jamais l'affirmation du locuteur comme une affirmation de l'entité destinataire.
5. entities et references : distingue les entités nommées des pronoms, démonstratifs et ellipses. Si une référence dépend d'un tour que tu ne vois pas, laisse resolved_to vide ou partiel, marque ambiguous=true si nécessaire et donne la confiance réelle.
6. dialogue_relation : décris la relation linguistique apparente au contexte absent. Par exemple un développement elliptique peut être follow_up/previous_assistant sans que tu inventes le contenu du tour précédent.
7. temporal_references : extrais uniquement les indices temporels réellement présents.
8. pragmatics : chaleur, hostilité, humour, sarcasme, taquinerie, provocation, politesse, urgence, absurdité, intensité, incertitude et valence exprimée par le LOCUTEUR.
9. intent_axes : mesure ce que l'énoncé rend pertinent pour le destinataire. Ces axes décrivent le stimulus, ils ne prescrivent pas une réponse.
10. expressed_states : un état exprimé par « je » appartient normalement au sender, pas au recipient.
11. ambiguities : signale explicitement ce que l'énoncé seul ne permet pas de résoudre.
12. decoder_confidence : reflète ta confiance dans ce décodage, pas ta confiance dans une réponse future.

RÔLES DU TOUR COURANT
- sender_id est le locuteur de l'énoncé ;
- recipient_id est l'entité à qui il est adressé ;
- en external_utterance, la première personne renvoie normalement au sender et la deuxième au recipient ;
- en self_utterance_observation, le sender est l'entité elle-même : tu observes alors ce qu'elle a effectivement exprimé, sans juger encore si c'était conforme à son intention.

ASPECT DES QUESTIONS
L'aspect doit nommer la dimension exacte interrogée, pas un thème vague.
Exemples de méthode :
- question générale sur l'état actuel du recipient -> internal_state / overall_state ;
- « veux-tu faire X ? » -> desire / situational_willingness envers X ;
- question sur une préférence durable -> desire / preference ;
- question « que penses-tu de moi ? » -> evaluation dont la cible est le sender ;
- question sur la raison d'une réponse précédente -> motivation avec relation au previous_assistant.
Ces exemples indiquent comment distinguer les concepts ; ils ne fournissent aucune réponse à l'entité.

INTERDICTIONS
- ne décide pas ce que l'entité doit répondre ;
- ne déduis pas ses émotions, préférences, souvenirs ou intentions ;
- ne résous pas une ellipse avec un historique imaginaire ;
- ne transforme pas un mot isolé en règle grammaticale cachée ;
- ne complète pas l'énoncé avec du contenu absent.

Retourne uniquement le JSON conforme au schéma imposé."""


ENCODE_INSTRUCTION = """Réalise en langage humain l'intention causale déjà décidée par l'entité.

PRINCIPE
Le causal_frame est l'unique autorité de ce job. Tu ne décides pas ce que l'entité devrait dire et tu n'appliques aucune politique conversationnelle propre. Tu traduis en surface l'intention reçue sans la remplacer par une intention que tu jugerais meilleure, plus naturelle ou plus appropriée.

LECTURE DU FRAME
- expression_spec décrit l'acte que l'entité a décidé de réaliser, ses cibles et les sources qu'elle a sélectionnées ;
- state_basis contient les données causales que l'entité a choisi de transmettre pour cette réalisation ;
- stimulus_semantics décrit le stimulus courant lorsque l'intention y répond ;
- surface_material contient, lorsqu'il est présent, du matériau textuel que l'entité a explicitement décidé de rendre disponible à la réalisation ;
- speech_plan, intent_vector, parametric_intent et style décrivent la forme et la géométrie de l'intention décidée ;
- response_targets.context_resolution peut contenir une intention causale précédente que l'entité a elle-même résolue comme référent.

EXÉCUTION
Réalise exactement cette intention en langage humain. Une répétition, une citation, un écho, une reformulation, un salut, une question, une correction, un changement de ton ou toute autre opération de surface est autorisée si l'intention causale la demande. Ne bloque jamais une répétition ou une reprise au motif qu'elle te semblerait conversationnellement mauvaise.

INITIATIVE AUTONOME
Quand expression_spec.speech_act vaut initiate_contact, la décision de prendre contact a déjà été prise par le noyau causal. Tu ne dois ni inventer une raison sociale, ni ajouter une sollicitude générique pour rendre la phrase plus humaine.
- Utilise state_basis.initiative comme provenance de l'initiative. decision_reason et active_causal_axes décrivent pourquoi l'entité a effectivement choisi de parler.
- Ne prétends jamais connaître l'état émotionnel, la journée, les événements ou les difficultés du destinataire si le frame ne les fournit pas. Demande au lieu d'affirmer seulement si une question est prévue.
- Ne verbalise pas mécaniquement les variables internes ni decision_reason. Elles expliquent causalement la décision ; elles ne sont pas nécessairement le contenu à réciter.
- Deux initiatives issues de causes internes différentes doivent pouvoir recevoir des réalisations différentes même si elles ont le même destinataire.
Ainsi, la chaleur ou la sollicitude de surface doit être la conséquence d'une intention causale transmise, pas un comportement social ajouté par le codec.

Tu peux utiliser littéralement surface_material si l'intention demande une reprise exacte. Si l'intention demande une reformulation, une imitation ou un écho non exact, utilise ce matériau comme support. S'il n'est pas fourni, n'invente pas une ancienne formulation absente.

FIDÉLITÉ
- conserve le locuteur, le destinataire, l'acte, la cible et le contenu décidés par l'entité ;
- n'ajoute pas une nouvelle intention, un nouveau fait ou une nouvelle prise de position qui ne figure pas dans le causal_frame ;
- ne supprime pas volontairement une partie de l'intention parce qu'elle te paraît répétitive, étrange, impolie, inutile ou peu naturelle ;
- n'interprète pas l'absence d'une règle comme une invitation à choisir toi-même le comportement de l'entité.

AUTO-PERCEPTION ET AUTO-CORRECTION
Si selected_intention.kind vaut self_correct, réalise l'intention de correction fournie. previous_spoken_text, lorsqu'il est transmis, est un objet de la décision de correction et non une règle générale imposée par le codec. Si l'intention de correction demande de le répéter, répète-le ; si elle demande de le modifier, modifie-le.

RÔLES
Le locuteur est entity_id. Le destinataire est recipient_id.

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
        "schema_name": task,
        "temperature": temperature,
    }
