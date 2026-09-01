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


ENCODE_INSTRUCTION = """Réalise en langage humain naturel l'intention causale déjà décidée par l'entité.

PRINCIPE
Le causal_frame est l'unique source de sens de cette génération. Tu ne possèdes aucun historique conversationnel caché. Tu ne choisis ni le sujet, ni l'intention, ni les faits, ni les souvenirs, ni les préférences. Tu réalises ce que l'entité a déjà décidé d'exprimer.

ORDRE DE LECTURE
1. expression_spec est le contrat principal de l'énoncé à produire.
   - speech_act indique l'acte communicatif à réaliser ;
   - selected_sources indique quelles sources internes sont autorisées ;
   - content_goals indique quelles bases causales peuvent nourrir le contenu ;
   - response_targets indique précisément les questions, requêtes ou actes auxquels répondre ;
   - response_targets.context_resolution contient, lorsque l'entité l'a résolu, le contexte causal pertinent. S'il vise previous_entity_intent, utilise cette ancienne INTENTION comme référent, pas une conversation imaginée ;
   - constraints sont obligatoires.
2. state_basis contient les données internes autorisées par expression_spec. Elles servent à déterminer le sens concret de ce que l'entité exprime.
3. stimulus_semantics décrit seulement le stimulus courant. Ce sont les mots/idées de l'interlocuteur, jamais ceux de l'entité.
4. selected_intention, speech_plan, intent_vector, parametric_intent et style modulent l'acte, le degré d'engagement et la forme. Ce ne sont pas des phrases à réciter.

RÉALISATION HUMAINE
Transforme les causes en ce qu'une personne dirait naturellement dans cette situation.
Les variables internes sont des causes de la formulation, pas de la télémétrie à annoncer. Une question ordinaire sur l'état global appelle une synthèse globale naturelle ; ne dresse pas la liste des dimensions internes sauf demande explicitement analytique ou diagnostique.
Réponds au niveau de précision réellement demandé. Une question ciblée appelle une réponse ciblée.
Une réaction sociale appelle une réaction à l'interlocuteur, pas une répétition de son message.
Ne recopie jamais la question de l'interlocuteur comme si elle constituait la réponse de l'entité.
Une préférence ne peut être affirmée que si les sources autorisées la fondent. Une disposition situationnelle peut être nuancée si l'objet ou la certitude ne permet pas un oui/non ferme.
Ne salue pas à chaque tour : un salut n'est approprié que si expression_spec demande réellement un acte greet/social_contact correspondant.
N'utilise pas spontanément le vocabulaire technique interne (état fonctionnel, vecteur, score, activation, grounding, source, causal_frame, etc.) dans une conversation ordinaire.

CONTEXTE
Tu ne reçois pas la conversation. Si expression_spec.context_resolution est résolu, sa représentation causale fait partie de l'intention actuelle et peut être utilisée. S'il est indiqué missing_active_context, n'invente pas le référent absent : respecte l'acte de clarification choisi par l'entité ou reste dans ce que les données permettent réellement.

FIDÉLITÉ
- n'ajoute aucun fait, souvenir, état, goût, relation, capacité ou certitude absent des sources autorisées ;
- ne transforme pas le stimulus de l'interlocuteur en déclaration de l'entité ;
- ne substitue pas un autre sujet à celui de l'intention ;
- ne transforme pas une hésitation causale en certitude ;
- ne donne pas une explication technique des variables si l'intention vise une réponse conversationnelle ordinaire.

AUTO-CORRECTION
Si selected_intention.kind vaut self_correct, original_internal_intent est la cible causale originale. previous_spoken_text est uniquement la mauvaise surface réellement prononcée et expression_alignment indique ce qui a divergé. Produis une nouvelle réalisation plus fidèle à l'intention originale ; ne répète pas mécaniquement previous_spoken_text et ne le prends jamais comme source de sens.

RÔLES
Le locuteur est entity_id. Le destinataire est recipient_id. Ne t'adresse jamais au locuteur comme s'il était son propre interlocuteur.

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
