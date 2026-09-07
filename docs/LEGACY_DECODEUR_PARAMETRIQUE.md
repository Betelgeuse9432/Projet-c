# Décodeur paramétrique — Projet N v0.7.2

## But

Le texte humain est une représentation compacte, contextuelle et ambiguë. Le noyau de Nora fonctionne au contraire sur des variables explicites et des lois numériques. Le décodeur v0.5 réalise donc une transformation en deux sorties complémentaires :

1. un **semantic frame symbolique** qui conserve les arguments discrets et relationnels ;
2. un **vecteur paramétrique fixe de 101 dimensions** utilisé directement par le noyau.

Le texte source brut reste conservé. Le vecteur n'est donc jamais présenté comme une compression sans perte du langage entier.

## Pourquoi deux représentations ?

Un vecteur fixe peut représenter proprement des intensités telles que :

- force interrogative ;
- pertinence d'un domaine ;
- hostilité ;
- humour ;
- ambiguïté ;
- attente d'une réponse ;
- fonction métaconversationnelle.

Il ne peut pas, à taille fixe, conserver sans perte une quantité arbitraire d'information propositionnelle comme « Arthur a dit X à Kaël avant Y sauf si Z ». Ces éléments restent donc dans `propositions`, `entities`, `references`, `questions.filters`, etc.

La représentation complète d'un message est :

```text
source brute
   +
semantic frame symbolique
   +
parametric.values[91]
```

## Construction

Qwen produit le semantic frame et les intensités locales. Il **ne produit pas le vecteur final**. Après validation, `n_protocol.parametric.build_parametric_vector()` construit le vecteur dans un ordre fixe et versionné.

Chaque catégorie est une activation indépendante. Il n'y a aucun `argmax` obligatoire et aucune contrainte de somme à 1.

Exemple :

```text
"Bonjour Nora, pourquoi tu répètes ça ?"
```

peut simultanément activer :

```text
act.greeting                 ≈ 0.4
act.question                 ≈ 0.9
question_domain.recent_behavior ≈ 0.9
intent.explanation_seeking   ≈ 0.9
intent.behavior_relevance    ≈ 0.9
intent.meta_conversation     ≈ 0.8
intent.self_reference        ≈ 0.9
pragmatic.teasing            ≈ 0.2
```

## Familles d'axes

Le vecteur 1.0 contient 95 coordonnées :

- 10 actes de parole ;
- 13 types de questions ;
- 14 domaines de questions ;
- 9 relations conversationnelles ;
- 5 portées temporelles ;
- 12 dimensions pragmatiques ;
- 22 axes continus d'intention ;
- 5 métriques de méta-confiance.

`pragmatic.expressed_valence` est dans `[-1, 1]`. Toutes les autres coordonnées sont dans `[0, 1]`.

## Axes d'intention

Les 22 axes sont :

```text
response_expected
information_seeking
explanation_seeking
confirmation_seeking
action_seeking
memory_relevance
self_state_relevance
capability_relevance
activity_relevance
understanding_relevance
behavior_relevance
motivation_relevance
knowledge_relevance
relationship_relevance
answer_relevance
meta_conversation
social_contact
correction_force
self_reference
other_reference
```

Ils décrivent le **message**, jamais ce que Nora doit ressentir.

## Utilisation par N

`AppraisalEngine` lit désormais les coordonnées paramétriques pour produire les signaux causaux appliqués à l'état de Nora.

Depuis v0.8, le vecteur entrant ne sélectionne plus un handler de réponse. `DecisionEngine` combine ses activations avec l’état, la personnalité et la relation pour mettre plusieurs intentions d’action en compétition. La structure symbolique sert ensuite à sélectionner les sources internes pertinentes, pas à imposer une réponse.

```text
question_domain.language_understanding = 0.94
intent.understanding_relevance = 0.92
```

peut router vers `understanding_assessment`, puis `questions[0]` fournit la cible, l'aspect et la portée temporelle exacts.

Cette séparation évite deux échecs opposés :

- un moteur rempli de règles lexicales françaises ;
- un vecteur numérique qui aurait perdu les objets et relations nécessaires au raisonnement.

## Intégrité

Le vecteur reçu depuis le moteur LLM est recalculé par le code partagé. S'il ne correspond pas exactement au semantic frame validé, Nora rejette le paquet. Qwen ne peut donc pas modifier arbitrairement les coordonnées finales.

`DecoderPolicy` peut encore corriger quelques contradictions déterministes très sûres, puis reconstruit le vecteur après correction.
