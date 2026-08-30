# Architecture Projet N v0.8 — agent événementiel

La v0.8 rompt avec le modèle `message -> handler -> réponse`.

## Cycle causal

```text
événement externe / interne / temps
             ↓
        Event / stimulus
             ↓
   décodage linguistique 101D
             ↓
        dynamique de N
   état + mémoire + relation
             ↓
   compétition d'intentions
       ↙      ↓       ↘
   silence   parler   réfléchir/agir
              ↓
     intention de sortie 34D
              ↓
        codec linguistique
              ↓
            texte
          ↙      ↘
       monde    auto-perception
                   ↓
                événement
```

Un message humain n'implique jamais structurellement une réponse. `response_expected` est un signal social du stimulus, pas une instruction impérative.

## Entrée : intention perçue

Le décodeur partagé traduit le langage en semantic frame + vecteur paramétrique 101D. Il décrit le stimulus et ne décide pas ce que N doit faire.

## Décision de N

`DecisionEngine` calcule des utilités concurrentes. Après un stimulus externe les candidats principaux sont :

- `communicate` ;
- `clarify` ;
- `acknowledge` ;
- `silence`.

Après auto-perception :

- `self_correct` ;
- `reflect` ;
- `silence`.

Sans nouveau stimulus humain, un tick peut sélectionner :

- `initiate_contact` ;
- `reflect` ;
- `silence`.

Le choix dépend de l'état, de la personnalité, de la relation et des activations du stimulus. Il n'existe plus de routeur `question.domain -> réponse prédéfinie` dans le runtime.

## Sortie : intention produite par N

Une intention verbale contient un espace fixe 34D (`parametric_intent`) :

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

Ces axes sont des activations indépendantes et non des phrases.

`grounding.answer_basis` contient les données internes que N juge pertinentes pour donner un contenu à son intention. La sélection d'une source n'est pas une décision de réponse : elle borne seulement ce que le codec est autorisé à verbaliser.

## Le LLM reste un codec

Le décodeur :

```text
langage humain -> représentation sémantique
```

L'encodeur :

```text
intention 34D + grounding -> langage humain
```

Il ne choisit ni le destinataire, ni l'action, ni le fait de répondre, ni l'objectif conversationnel.

## Silence

Le silence est une intention valide. N peut recevoir un message, modifier son état, mémoriser l'événement puis décider de ne rien publier.

L'interface v0.8 n'attend donc plus une réponse après `input()`. Elle publie un événement et la boucle runtime continue indépendamment.

## Initiative

Les ticks de N tournent même sans nouveau message humain. Si une impulsion interne devient dominante, N peut choisir `initiate_contact`; le codec verbalise alors cette intention sans prétendre répondre à un message inexistant.

## Auto-perception et correction spontanée

Après une verbalisation, le texte est redécodé par le même décodeur. N compare :

- l'intention qu'elle avait produite ;
- le texte réellement émis ;
- ce qu'elle comprend de ce texte après redécodage.

Un écart important crée un nouveau stimulus interne. `DecisionEngine` peut alors sélectionner `self_correct`, ce qui produit une nouvelle intention et donc une seconde prise de parole **sans message humain supplémentaire**.

Une profondeur de correction bornée empêche les boucles de dialogue avec soi-même.


## v0.8.1 — séparation acte / contenu

Le vecteur de sortie 34D contient 18 axes de dynamique communicative et 16 axes de contenu `content_*`. Cette séparation est fondamentale : `social_contact` décrit la fonction sociale de l'acte, tandis que `content_internal_state`, `content_relationship`, etc. décrivent la substance que N veut exprimer. Les activations restent continues et non exclusives.


## v0.8.2 — frontière linguistique compacte

L'intention 34D reste inchangée, mais sa sérialisation vers le codec est désormais bornée et non récursive. `encode_message` ne reçoit plus le texte humain courant. Les décisions historiques sont projetées en snapshots compacts ; tout fait historique utile à la phrase doit avoir été sélectionné par N dans `answer_basis`. Cette règle empêche à la fois la récursion des prompts et le réflexe du codec consistant à recopier la question source.

## v0.8.3 — compétition de contenu

Après la compétition d'actions, N applique désormais une seconde compétition continue aux contenus internes candidats. Les activations de domaine et les axes d'intention produisent des scores bruts ; une inhibition latérale winner-take-most conserve au plus quelques foyers dominants. Le codec ne reçoit donc plus toutes les sources ayant franchi un seuil absolu.

Le follow-up conversationnel peut transmettre une partie du foyer paramétrique de la précédente intention de N lorsque le stimulus courant est sous-spécifié. Le texte précédent n'est pas utilisé comme foyer. Les tendances comportementales restent dans N : seule la projection de style dérivée traverse la frontière vers l'encodeur.

## v0.8.4 — matérialisation communicative

La compétition de contenu désigne des registres, pas encore des phrases à dire. Le noyau lit donc les registres gagnants et construit un `communicative_payload` borné : acte de parole, cible, sujet, propositions concrètes, sources, confiances, relation au tour précédent et nouveauté requise.

Les identifiants stables des propositions déjà exprimées sont réinjectés dans la compétition des relances. Une relance sous-spécifiée consomme les propositions encore inédites ; quand il n'en reste plus, N l'indique explicitement. Le texte antérieur n'est transmis au codec que comme référence négative anti-répétition.

Le worker vérifie la couverture du payload, les affirmations infondées, l'acte de parole et la progression. Il régénère au plus trois fois, puis utilise le repli fondé fourni par le noyau. La validation est répétée à l'import.
