# Auto-perception linguistique — v0.7.5

## Principe

Une verbalisation n'est pas supposée être identique à l'intention qui l'a produite. Projet N conserve donc :

```text
I0 = intention communicative décidée par N
U  = texte produit par l'encodeur
I1 = semantic frame obtenu en redécodant U
```

La chaîne devient :

```text
N -> intention I0 -> encodeur -> texte U -> monde
                               \-> décodeur -> auto-perception I1 -> N
```

Le second décodage utilise **le même décodeur LLM** que les messages externes.

## Événement

L'auto-perception est déclenchée avec :

```json
{
  "event_type": "self_utterance_observation",
  "actor_id": "nora",
  "original_recipient_id": "horizon",
  "requires_response": false
}
```

Le résultat est persisté dans un événement `self_utterance_perceived` avec :

- `intended` : intention complète du noyau ;
- `spoken_text` : texte exact produit ;
- `self_decoded` : semantic frame de la phrase ;
- `expression_alignment` : comparaison structurelle déterministe.

## Absence de boucle

`self_utterance_observation` est traité par un chemin spécialisé avant l'appraisal social normal. Il ne :

- met pas à jour la relation avec Horizon ;
- ne crée pas de souvenir social automatique ;
- ne déclenche aucune action ;
- ne construit aucune nouvelle intention de réponse.

Il retourne toujours `silence=true` et `next_job_id=null`.

## Alignement

Le score actuel est volontairement limité à des propriétés structurelles observables :

- compatibilité de l'acte principal ;
- apparition d'une question non autorisée par le speech plan ;
- conservation du focus sémantique attendu ;
- confiance du redécodage.

Ce score ne censure jamais la phrase et ne déclenche aucune régénération. Il donne simplement à N une information sur l'écart entre son intention et son expression.
