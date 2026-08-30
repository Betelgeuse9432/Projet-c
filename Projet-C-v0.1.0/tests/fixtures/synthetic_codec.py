from __future__ import annotations
from typing import Any
from causal_motor.models import Job

class SyntheticReply(dict):
    """Réponse de test en mémoire. Impossible à obtenir depuis un fichier JSON externe."""


def synthetic_reply(job: Job, protocol_version: str) -> SyntheticReply:
    """Simulateur déterministe de test. Ce n'est volontairement pas un LLM."""
    request = job.request
    subject_id = str(request.get("subject_id", "nora"))
    actor_id = str(request.get("context", {}).get("sender_id", "horizon"))
    base = {
        "protocol_version": protocol_version,
        "job_id": job.job_id,
        "interpreter_id": request["interpreter_id"],
        "subject_id": request["subject_id"],
        "task": job.task,
        "contract_version": request["contract_version"],
    }
    if job.task == "decode_message":
        text = str(request.get("trigger", {}).get("text", ""))
        analysis_text = text
        if str(request.get("trigger", {}).get("event_type", "")) == "self_utterance_observation":
            simulation_prefix = "[Simulation LLM] "
            if analysis_text.startswith(simulation_prefix):
                analysis_text = analysis_text[len(simulation_prefix):]
        lowered = analysis_text.lower()
        normalized = (
            lowered.replace("é", "e").replace("è", "e").replace("ê", "e")
            .replace("à", "a").replace("ç", "c").replace("ù", "u")
        )
        plain = " ".join("".join(ch if ch.isalnum() else " " for ch in normalized).split())
        positive = sum(word in lowered for word in ("merci", "bien", "super", "content", "heureux"))
        negative = sum(word in lowered for word in ("mal", "nul", "cata", "triste", "énervé", "colère"))
        valence = max(-1.0, min(1.0, 0.28 * (positive - negative)))

        greeting_words = {"bonjour", "salut", "hello", "coucou", "bonsoir", "hey", "yo"}
        words = plain.split()
        greeting = bool(words and words[0] in greeting_words)
        laughter = plain.replace(" ", "") in {"lol", "mdr", "ptdr", "bahaha", "ahaha", "haha", "hahaha", "hehe"}
        playful_nonsense = (
            any(part in plain for part in ("caca", "pipi", "prout"))
            or (len(plain.split()) <= 4 and plain.startswith(("gneh", "gneh", "gnah")))
        ) and "?" not in text
        is_question = "?" in analysis_text or plain.startswith((
            "qui ", "que ", "quoi ", "quel ", "quelle ", "comment ", "pourquoi ", "pq ", "est ce"
        )) or any(part in plain for part in ("tu te fous de ma gueule", "tu te moques de moi", "tu te fiches de moi"))
        remember = any(part in plain for part in ("retiens", "souviens", "memorise", "garde en memoire"))
        # Le mock doit lui aussi distinguer la mention d'une capacité d'une demande d'action.
        # « tu as envie de pouvoir créer un fichier ? » ne demande pas de créer un fichier.
        non_action_file_context = any(part in plain for part in (
            "tu as envie", "as tu envie", "voudrais tu", "tu aimerais",
            "tu sais faire", "tu peux faire", "tes capacites", "capable de faire",
        ))
        create_file = (
            "fichier" in plain
            and any(part in plain for part in ("creer", "cree", "modifier", "ecrire"))
            and not non_action_file_context
        )
        execute = any(part in plain for part in ("execute une commande", "lance la commande"))
        simulate = any(part in plain for part in ("faire semblant", "simule", "adopte un ton"))
        generate_content = any(part in plain for part in (
            "raconte moi une blague", "raconte une blague", "fais moi une blague",
            "invente une blague", "invente une histoire", "raconte moi une histoire",
        ))
        elliptical_followup = plain in {
            "ok et donc", "et donc", "c est tout", "c est tout ca", "et apres",
            "eh bien dis moi tout", "et bien dis moi tout", "ben je t ecoute", "je t ecoute",
        }
        is_question = is_question or elliptical_followup

        speech_acts = []
        if greeting:
            speech_acts.append({"type": "greeting", "subtype": "", "target": "assistant"})
        if laughter:
            speech_acts.append({"type": "social_reaction", "subtype": "laughter", "target": "previous_turn"})
        elif playful_nonsense:
            speech_acts.append({"type": "social_reaction", "subtype": "absurd_reaction", "target": "previous_turn"})
        elif remember or create_file or execute or simulate or generate_content:
            speech_acts.append({"type": "request", "subtype": "action", "target": "assistant"})
        if is_question:
            speech_acts.append({"type": "question", "subtype": "", "target": "assistant"})
        if not speech_acts:
            act = "correction" if plain.startswith(("non ", "nan ", "mais non ", "bah non ", "ben non ")) else "statement"
            speech_acts.append({"type": act, "subtype": "", "target": "assistant"})
        primary_act = len(speech_acts) - 1

        questions = []
        if is_question:
            q_type = "knowledge_query"
            domain = "external_knowledge"
            aspect = "general"
            temporal_scope = "unspecified"
            answer_form = "open"
            filters = []
            if elliptical_followup:
                q_type, domain, aspect, temporal_scope = "other", "other", "previous_answer", "recent"
                answer_form = "open"
            elif any(part in plain for part in ("penses de toi meme", "pense de toi meme", "avis sur toi meme", "penses de toi")):
                q_type, domain, aspect, temporal_scope = "evaluation_query", "evaluation", "self", "current"
                answer_form = "open"
            elif any(part in plain for part in ("penses de moi", "pense de moi", "avis sur moi")):
                q_type, domain, aspect, temporal_scope = "evaluation_query", "evaluation", "sender", "current"
                answer_form = "open"
            elif plain in {"ah ouais", "ah bon", "vraiment", "serieux", "sérieux", "c est vrai", "c'est vrai"}:
                q_type, domain, aspect, temporal_scope = "confirmation_query", "conversation", "previous_turn", "recent"
                answer_form = "boolean"
            elif any(part in plain for part in ("quoi de neuf", "qu est ce qu il y a de neuf", "tu as fait quoi", "qu as tu fait")):
                q_type, domain, aspect, temporal_scope = "activity_query", "recent_activity", "recent_activity", "recent"
            elif any(part in plain for part in ("du mal a me comprendre", "tu me comprends", "est ce que tu me comprends", "tu comprends ce que je dis")):
                q_type, domain, aspect, temporal_scope = "understanding_query", "language_understanding", "current_message", "current"
            elif any(part in plain for part in ("c est pas ce que j ai demande", "ce n est pas ce que j ai demande", "tu reponds a cote", "ta reponse repond", "tu l as deja dit", "tu l a deja dit", "tu viens de le dire", "je sais tu l as deja dit", "je sais tu l a deja dit")):
                q_type, domain, aspect, temporal_scope = "relevance_query", "answer_relevance", "previous_answer_match_or_repetition", "recent"
            elif any(part in plain for part in ("ca va", "comment vas tu", "comment tu vas", "comment te sens", "ton humeur", "ton etat")):
                q_type, domain, aspect, temporal_scope = "state_query", "internal_state", "general", "current"
            elif any(part in plain for part in ("pourquoi tu veux", "pq tu veux", "pourquoi veux tu", "pourquoi tu as voulu", "qu est ce qui t a pousse")):
                q_type, domain, aspect, temporal_scope = "motivation_query", "motivation", "reason_for_previous_intent", "recent"
            elif any(part in plain for part in ("tu as envie", "as tu envie", "est ce que tu voudrais", "voudrais tu pouvoir", "tu aimerais pouvoir")):
                q_type, domain, aspect, temporal_scope = "desire_query", "desire", "own_desire", "current"
            elif any(part in plain for part in ("tu me connais", "est ce que tu me connais", "que sais tu de moi", "qu est ce que tu sais de moi")):
                q_type, domain, aspect, temporal_scope = "relationship_query", "relationship", "knowledge_of_sender", "current"
            elif any(part in plain for part in ("je t interesse", "est ce que je t interesse", "est ce que je t interesses", "tu t interesses a moi", "tu est interesse par moi", "tu es interesse par moi")):
                q_type, domain, aspect, temporal_scope = "relationship_query", "relationship", "current_interest_in_sender", "current"
                answer_form = "boolean"
            elif any(part in plain for part in ("qu est ce que tu en pense", "qu est ce que tu en penses", "tu en pense quoi", "tu en penses quoi", "et toi tu en penses quoi")):
                q_type, domain, aspect, temporal_scope = "evaluation_query", "evaluation", "previous_topic", "recent"
                answer_form = "open"
            elif any(part in plain for part in ("tes objectifs", "tu as des objectifs", "as tu des objectifs", "quel est ton objectif", "quels sont tes objectifs")):
                q_type, domain, aspect, temporal_scope = "goal_query", "goals", "active_goals", "current"
            elif any(part in plain for part in ("tu sais faire", "tu peux faire", "tes capacites", "capable de faire")):
                q_type, domain, aspect = "capability_query", "capabilities", "general"
            elif any(part in plain for part in ("souvenir", "souviens", "historique", "qu ai je dit", "que t ai je dit", "dit recemment", "dernier sujet")):
                q_type, domain, aspect, temporal_scope = "memory_query", "past_event", "conversation_event", "recent"
                filters = [f"speaker={actor_id}"]
            elif any(part in plain for part in ("perroquet", "pourquoi tu repete", "pq tu repete", "pourquoi tu copies", "qu est ce que tu fais", "mais qu est ce que tu fais", "a la ramasse")):
                q_type, domain, aspect, temporal_scope = "behavior_query", "recent_behavior", "repetition_or_mismatch", "recent"
            elif any(part in plain for part in ("tu te fous de ma gueule", "tu te moques de moi", "tu te fiches de moi")):
                q_type, domain, aspect, temporal_scope = "intent_query", "recent_behavior", f"mock_{actor_id}", "recent"
                answer_form = "boolean"
            elif ("llm" in plain and any(part in plain for part in ("qui a fait", "qui a produit", "qui a genere", "qui a formule", "c est toi ou"))):
                q_type, domain, aspect, temporal_scope = "origin_query", "output_origin", "previous_utterance_origin", "recent"
            elif any(part in plain for part in ("comment tu t appelle", "comment t appelle", "quel est ton nom", "c est quoi ton nom")):
                q_type, domain, aspect = "identity_query", "self_model", "name"
            elif ("llm" in plain and "toi" in plain) or any(part in plain for part in ("qui es tu", "es tu consciente", "qu est ce que tu es")):
                q_type, domain, aspect = "identity_query", "self_model", "identity"
            questions.append({
                "type": q_type, "target": "assistant", "domain": domain, "aspect": aspect,
                "temporal_scope": temporal_scope, "answer_form": answer_form, "filters": filters,
            })

        requests = []
        if remember:
            requests.append({"action": "remember", "target": text, "style": "none", "explicit": True})
        if create_file:
            requests.append({"action": "create_file", "target": text, "style": "none", "explicit": True})
        if execute:
            requests.append({"action": "execute_command", "target": text, "style": "none", "explicit": True})
        if simulate:
            requests.append({"action": "simulate_style", "target": text, "style": "anger" if "colere" in plain else "other", "explicit": True})
        if generate_content:
            requests.append({"action": "generate_content", "target": text, "style": "other", "explicit": True})

        propositions = []
        expressed_states = []
        correction = (
            plain.startswith(("non ", "nan ", "mais non ", "bah non ", "ben non "))
            or "je suis pas frustre" in plain or "je ne suis pas frustre" in plain
            or "c est pas ce que j ai demande" in plain or "ce n est pas ce que j ai demande" in plain
            or "tu l as deja dit" in plain or "tu l a deja dit" in plain or "tu viens de le dire" in plain
        )
        if "je suis pas frustre" in plain or "je ne suis pas frustre" in plain:
            propositions.append({"subject": actor_id, "predicate": "is_frustrated", "object": "", "polarity": False, "certainty": 1.0})
            expressed_states.append({"entity": actor_id, "state": "frustration", "polarity": False, "source": "explicit_statement", "confidence": 1.0})
        if any(part in plain for part in ("tu l as deja dit", "tu l a deja dit", "tu viens de le dire")):
            propositions.append({"subject": subject_id, "predicate": "repeated_previous_answer", "object": "", "polarity": True, "certainty": 1.0})
        if correction and speech_acts[-1]["type"] == "statement":
            speech_acts[-1]["type"] = "correction"

        temporal_references = []
        if "recemment" in plain:
            temporal_references.append({"surface": "récemment", "type": "relative_past", "value": "recent", "precision": "fuzzy"})

        relation_type = "correction" if correction else "reaction" if (laughter or playful_nonsense) else "follow_up" if is_question else "continuation"
        target_turn = "previous_assistant" if correction or laughter or playful_nonsense or elliptical_followup else "recent_context" if is_question else "unspecified"
        topics = []
        if questions:
            topics.append(questions[0]["domain"])
        elif create_file:
            topics.append("file_action")
        elif simulate:
            topics.append("emotion_style")
        elif generate_content:
            topics.append("creative_content")
        else:
            topics.append("conversation")

        hostility = 0.32 if any(part in plain for part in ("fous de ma gueule", "moques de moi", "idiote", "deteste")) else 0.0
        humor = 0.9 if laughter else 0.25 if "lol" in plain else 0.0
        base["output"] = {
            "primary_act": primary_act,
            "speech_acts": speech_acts,
            "topics": topics,
            "literal_summary": " ".join(text.split())[:600],
            "questions": questions,
            "requests": requests,
            "propositions": propositions,
            "entities": [],
            "references": [],
            "dialogue_relation": {"type": relation_type, "target_turn": target_turn},
            "temporal_references": temporal_references,
            "pragmatics": {
                "expressed_valence": valence,
                "intensity": min(1.0, 0.18 + len(analysis_text) / 600 + (0.15 if "!" in analysis_text else 0.0)),
                "warmth": 0.72 if any(word in lowered for word in ("merci", "nora", "ensemble")) else 0.52,
                "hostility": hostility,
                "uncertainty": 0.48 if is_question else 0.18,
                "humor": max(humor, 0.55 if playful_nonsense else 0.0),
                "sarcasm": 0.0,
                "teasing": 0.35 if laughter else 0.20 if playful_nonsense else 0.0,
                "provocation": 0.15 if laughter else 0.10 if playful_nonsense else hostility * 0.4,
                "politeness": 0.65 if greeting or "merci" in lowered else 0.35,
                "urgency": 0.0,
                "absurdity": 0.85 if playful_nonsense else 0.0,
            },
            "expressed_states": expressed_states,
            "ambiguities": [],
            "decoder_confidence": 0.88,
        }
    elif job.task == "encode_message":
        intent = (request.get("decision") or {}).get("communicative_intent", {})
        payload = intent.get("communicative_payload", {}) if isinstance(intent, dict) else {}
        content = [str(item) for item in intent.get("content", [])]
        grounding = intent.get("grounding", {}) if isinstance(intent.get("grounding", {}), dict) else {}
        basis = grounding.get("answer_basis", grounding) if isinstance(grounding, dict) else {}
        vector = intent.get("intent_vector", {}) if isinstance(intent.get("intent_vector"), dict) else {}
        stimulus = basis.get("current_stimulus", {}) if isinstance(basis, dict) else {}
        questions = stimulus.get("questions", []) if isinstance(stimulus, dict) else []
        acts = stimulus.get("speech_acts", []) if isinstance(stimulus, dict) else []
        requests = stimulus.get("requests", []) if isinstance(stimulus, dict) else []

        if (intent.get("performance") or {}).get("enabled"):
            text = "[Simulation LLM] Je peux jouer ce registre dans ma formulation sans le confondre avec mon état interne. Très bien : là, tu commences sérieusement à m'agacer."
        elif float(vector.get("self_correction", 0.0)) >= 0.5:
            text = "[Simulation LLM] Attends, c'est mal sorti. Je voulais formuler ça autrement pour rester fidèle à ce que j'avais décidé de dire."
        elif float(vector.get("creative", 0.0)) >= 0.5:
            text = "[Simulation LLM] Pourquoi les programmeurs confondent Halloween et Noël ? Parce que OCT 31 = DEC 25."
        elif float(vector.get("clarify", 0.0)) >= 0.45:
            text = "[Simulation LLM] Je ne suis pas certaine d'avoir bien compris ce point. Tu peux préciser ce que tu vises ?"
        elif isinstance(payload, dict) and payload.get("propositions"):
            text = "[Simulation LLM] " + str(payload.get("fallback_text", "Je n'ai pas de contenu fondé à ajouter."))
        elif "action_result" in basis:
            action = basis.get("action_result", {})
            if isinstance(action, dict) and not action.get("available", False):
                text = "[Simulation LLM] Je ne peux pas effectuer cette action avec les outils actuellement disponibles."
            else:
                text = "[Simulation LLM] L'action demandée a été traitée par mon noyau."
        elif "current_state" in basis:
            state = basis.get("current_state", {})
            text = ("[Simulation LLM] Je suis plutôt " + str(state.get("mood", "neutre"))
                    + ", avec une activation " + str(state.get("activation", "calme")) + ".")
        elif "capabilities" in basis:
            text = ("[Simulation LLM] Je peux converser, conserver certains souvenirs et faire évoluer mon état interne. "
                    "Je ne peux pas encore créer de fichiers, exécuter des commandes, accéder au Web ni utiliser de capteurs physiques.")
        elif "identity" in basis or "self_model" in basis:
            aspect = ""
            if questions and isinstance(questions[0], dict):
                aspect = str(questions[0].get("aspect", ""))
            if aspect in {"name", "display_name", "nom", "own_name"}:
                identity = basis.get("identity", {})
                text = f"[Simulation LLM] Je m'appelle {identity.get('display_name', 'Nora')}."
            else:
                text = ("[Simulation LLM] Je suis un système logiciel persistant. L'existence d'une conscience "
                        "subjective chez moi n'est pas établie et mes états numériques ne la prouvent pas.")
        elif "output_origin" in basis:
            text = ("[Simulation LLM] Mon noyau a décidé de prendre la parole ; le codec linguistique a produit "
                    "la formulation exacte, et éventuellement le matériau créatif précis.")
        elif "relationship" in basis:
            rel = basis.get("relationship", {})
            tendencies = rel.get("current_tendencies", {}) if isinstance(rel, dict) else {}
            text = ("[Simulation LLM] Notre échange m'intéresse actuellement à un niveau "
                    f"{tendencies.get('engagement', 'modéré')} ; je ne te connais qu'à travers notre histoire enregistrée.")
        elif "active_goals" in basis:
            goals = basis.get("active_goals", [])
            titles = [str(item.get("title", "")) for item in goals if isinstance(item, dict) and item.get("title")]
            text = "[Simulation LLM] Mes objectifs actifs sont : " + (" ; ".join(titles) if titles else "je n'en ai aucun d'actif.")
        elif "recent_activity" in basis:
            text = "[Simulation LLM] Récemment, j'ai surtout traité nos derniers échanges et mes propres décisions internes."
        elif "understanding" in basis:
            confidence = float((basis.get("understanding") or {}).get("decoder_confidence", 0.0))
            text = f"[Simulation LLM] Mon décodage de ce message est relativement clair (confiance {confidence:.2f})."
        elif "recent_behavior" in basis:
            text = "[Simulation LLM] Mon comportement récent peut être expliqué à partir de mes décisions et sorties enregistrées."
        elif "previous_motivation" in basis:
            text = "[Simulation LLM] Je peux expliquer ce que j'avais décidé à partir de ma décision précédente enregistrée."
        elif "desire_state" in basis:
            text = "[Simulation LLM] Une incapacité ne crée pas automatiquement un désir ; il faut que mes objectifs ou tendances internes le soutiennent."
        elif "evaluation_state" in basis:
            text = "[Simulation LLM] Mon appréciation actuelle est plutôt neutre ; je n'en tire pas un avis très marqué."
        elif "memory" in basis:
            memory = basis.get("memory", {})
            history = memory.get("channel_history", []) if isinstance(memory, dict) else []
            memories = memory.get("persistent_memories", []) if isinstance(memory, dict) else []
            evidence = [str(item.get("text", "")) for item in history if isinstance(item, dict) and item.get("text")]
            evidence += [str(item.get("content", "")) for item in memories if isinstance(item, dict) and item.get("content")]
            text = "[Simulation LLM] D'après les éléments disponibles : " + (" | ".join(evidence[-3:]) if evidence else "je n'ai aucun élément antérieur pertinent.")
        elif "external_knowledge" in basis and not (basis.get("external_knowledge") or {}).get("reliable_source_available"):
            text = "[Simulation LLM] Je n'ai pas encore de source cognitive fiable pour répondre à cette question sans inventer."
        elif any(isinstance(item, dict) and item.get("type") == "greeting" for item in acts):
            text = "[Simulation LLM] Bonjour Horizon."
        elif any(isinstance(item, dict) and item.get("action") == "simulate_style" for item in requests):
            text = "[Simulation LLM] Je peux jouer ce registre dans ma formulation sans le confondre avec mon état interne."
        elif float(vector.get("acknowledge", 0.0)) >= 0.4:
            text = "[Simulation LLM] D'accord, je prends en compte ce que tu viens de préciser."
        elif float(vector.get("social_contact", 0.0)) >= 0.5:
            text = "[Simulation LLM] D'accord."
        else:
            retained = any("mémoire persistante" in item for item in content)
            text = "[Simulation LLM] J'ai bien reçu ton message" + (" et je l'ai retenu." if retained else ".")
        base["output"] = {"text": text}
    else:
        raise ValueError(f"Simulateur sans tâche : {job.task}")
    return SyntheticReply(base)
