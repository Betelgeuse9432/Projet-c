# Dynamique causale de l'espace d'intention 174D

## État actuel

L'hypersphère v3 n'est plus seulement une projection décorative des anciens axes.

Le moteur causal calcule désormais directement des activations fines à partir de plusieurs familles de causes :

- décision d'action sélectionnée et utilité ;
- décodage sémantique du stimulus ;
- ambiguïté et confiance du décodage ;
- projection de l'état interne ;
- projection du style issu de la personnalité et de l'état ;
- état de la relation courante ;
- résultat de la compétition de contenu ;
- saturation de répétition et pression de réaffirmation ;
- motif causal d'une initiative autonome ;
- écart détecté lors de l'auto-perception d'une phrase.

Le module responsable est :

```text
src/causal_motor/intent_hyperspace.py
```

Il ne sélectionne jamais les faits à communiquer. Le contenu reste sous l'autorité de `communicative_payload`, `grounding` et `content_competition`.

## Stimulus externe

Après la compétition `communicate / clarify / acknowledge / silence`, une prise de parole sélectionnée est projetée dans les neuf sous-espaces de l'intention v3.

Exemple conceptuel :

```text
stimulus positif + relation chaleureuse + engagement élevé
                         |
                         v
act.react
act.congratulate
relation.support
relation.solidarity
affect.warmth
affect.enthusiasm
control.concise
target.interlocutor
```

Une même décision grossière `acknowledge` peut donc produire des directions différentes selon l'état et la relation.

## Interactions causales

Les axes ne sont pas des étiquettes indépendantes posées après coup. Plusieurs causes se combinent avant leur activation.

Exemples :

```text
support = valence exprimée
        x orientation chaleureuse
        x chaleur relationnelle
        x nature déclarative du stimulus
```

```text
insistence = pression de réaffirmation
           x assertivité projetée
```

```text
relation.teasing = teasing perçu
                 x playfulness projetée
                 x sécurité relationnelle
```

```text
epistemic.uncertainty = confusion interne
                      + incertitude pragmatique
                      + manque de confiance du décodage
```

La géométrie finale résulte donc de plusieurs chemins causaux convergents.

## Initiative autonome

Les motifs conservés par `DecisionEngine` alimentent désormais directement des régions distinctes de l'espace.

Une initiative dominée par la curiosité active notamment :

```text
act.ask
epistemic.seek_information
epistemic.question_openness
discourse.return_topic
```

Une initiative dominée par le besoin social favorise plutôt :

```text
relation.contact_maintenance
relation.affiliation
relation.reciprocity
affect.warmth
```

Une initiative dominée par l'attachement favorise davantage :

```text
relation.bonding
relation.care
relation.affiliation
```

La phrase d'initiative n'est donc plus censée être identique causalement selon la raison qui a déclenché la prise de contact.

## Auto-correction

Lorsqu'une phrase perçue diverge de l'intention d'origine, l'écart active une région spécifique :

```text
act.self_correct
act.correct
discourse.repair
discourse.reframe
epistemic.correction_confidence
epistemic.commitment_to_truth
volition.persistence
target.previous_utterance
```

L'intensité dépend notamment du score de mismatch.

## Frontière avec le codec LLM

Les 174 valeurs denses ne sont pas envoyées au LLM.

`compact_for_encode()` transmet une vue sparse contenant seulement les axes dominants, la magnitude et les normes de groupes. Cela évite de transformer le prompt en annuaire téléphonique tensoriel.

Le codec reçoit donc par exemple :

```text
act.react                 0.82
relation.support          0.71
affect.enthusiasm         0.66
control.concise           0.75
target.interlocutor       1.00
```

Le prompt d'encodage lui impose de réaliser la combinaison de ces axes sans les recalculer, sans choisir une autre intention et sans en tirer de nouveau contenu factuel.

## Limite actuelle

La compétition primaire d'action reste encore grossière :

```text
communicate
clarify
acknowledge
silence
```

L'espace 174D intervient immédiatement après cette sélection pour déterminer la forme fine de l'intention communicative.

La prochaine migration logique sera de réduire progressivement l'autorité de ces catégories grossières jusqu'à ce que la décision de communication elle-même émerge directement de régions et de trajectoires dans l'espace v3.
