# Protocole LLM 3.4

Projet N utilise le LLM uniquement comme codec linguistique partagé.

## `decode_message` — contrat 3.4

Entrée : texte reçu + contexte de désambiguïsation en lecture seule.

Sortie : semantic frame symbolique + vecteur paramétrique 101D.

Le décodeur peut identifier actes de parole, questions, requêtes, propositions, références, temps, pragmatique, ambiguïtés et axes d'intention. Il ne peut ni modifier l'état, ni choisir une mémoire, ni décider de répondre.

## `encode_message` — contrat 2.4

Entrée principale : une vue compacte et non récursive de `decision.communicative_intent` déjà produite par N. Le message humain brut n'est volontairement pas transmis à l'encodeur.

La représentation canonique est `parametric_intent`, vecteur fixe 34D :

```text
communicate, silence, clarify, acknowledge,
answer, ask, explain, confirm, correct,
social_contact, creative, initiative,
self_correction, reflect,
disclose_state, disclose_relationship,
disclose_self_model, report_action,
content_internal_state, content_capabilities,
content_relationship, content_goals, content_memory,
content_recent_activity, content_understanding,
content_recent_behavior, content_motivation, content_desire,
content_output_origin, content_evaluation, content_identity,
content_self_model, content_external_knowledge, content_action_result
```

Le codec transforme cette intention en français naturel. Il ne peut pas choisir une autre intention.

`intention_n.communicative_payload` est le contrat sémantique immédiatement exécutable. Il contient l'acte à réaliser, la cible éventuelle d'une évaluation, une liste bornée de propositions concrètes et la progression requise par rapport au tour précédent. Une proposition `required=true` doit être couverte par la sortie.

`intention_n.grounding.answer_basis` reste la base interne ayant servi à construire le payload. Lorsque les propositions ont été matérialisées, seule leur vue compacte traverse la frontière afin d'éviter la duplication et de retirer au codec le choix du contenu. Le transcript récent n'est pas transmis par défaut.

La sortie valide reste :

```json
{"text": "Texte final."}
```

## Auto-perception

Une phrase émise par N est renvoyée au même `decode_message` avec `perception_role=self_utterance_observation` et `requires_response=false`.

Le résultat n'entraîne pas automatiquement une réponse. Il devient un stimulus interne de N. Une éventuelle correction spontanée est décidée par le noyau, pas par le codec.

## Invariants

- le LLM ne route jamais les messages ;
- le LLM ne décide jamais si N parle ou se tait ;
- le LLM ne reçoit pas un accès direct à SQLite ;
- le décodeur n'apprécie pas le stimulus à la place de N ;
- l'encodeur ne transforme pas une ancienne réponse en objectif courant ;
- une répétition reste autorisée pour un acte qui l'exige, mais une relance marquée comme progressive ne peut pas recopier la sortie précédente ;
- les sorties vides, infondées, sans contenu sélectionné ou récitant le plan sont rejetées avant intégration ;
- la formulation exacte appartient au codec, l'intention appartient à N.


### Sortie paramétrique 34D (v2.0)

Les 18 premiers axes décrivent l'acte choisi par N. Les 16 axes `content_*` décrivent le contenu sémantique que N veut effectivement exprimer. Le codec doit respecter les magnitudes relatives : un axe `social_contact` secondaire ne remplace pas une activation dominante `answer + content_internal_state` par une salutation.
