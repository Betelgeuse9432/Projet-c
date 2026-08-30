# Espace géométrique des intentions communicatives v3

## But

Projet C représente désormais l'intention communicative comme une géométrie continue plutôt que comme une petite liste de catégories concurrentes.

L'objectif est de pouvoir distinguer des intentions qui peuvent produire exactement les mêmes mots tout en ayant des causes différentes. Par exemple, « non » peut être un refus, une confirmation, une réaffirmation, une résistance, une limite relationnelle ou une réaction agacée.

Le LLM ne choisit pas cette position. Elle est produite par le noyau causal puis transmise au codec linguistique.

## Géométrie

Pour une intention non nulle :

```text
p = r * u
```

avec :

```text
||u||2 = 1
0 <= r <= 1
```

- `u` est la direction de l'intention dans l'hypersphère ;
- `r` est l'intensité globale ;
- `p` est le point dans la boule unité effectivement stocké dans `parametric_intent.hyperspace.values`.

Une intention nulle possède une direction nulle et un rayon nul.

Cette séparation permet à deux intentions de même nature mais d'intensité différente de garder une similarité directionnelle élevée tout en ayant des rayons différents.

## Dimensions

La première version v3 possède 174 axes interprétables dans `HYPER_INTENT_AXES`, répartis en neuf sous-espaces :

| Groupe | Dimensions | Rôle |
| --- | ---: | --- |
| `act` | 44 | acte communicatif précis |
| `discourse` | 20 | relation au déroulement du dialogue |
| `epistemic` | 16 | position vis-à-vis de la connaissance et de la certitude |
| `evaluative` | 14 | appréciation et jugement |
| `relation` | 24 | dynamique interpersonnelle |
| `affect` | 18 | expression affective voulue |
| `volition` | 16 | volonté, engagement et impulsion d'agir |
| `control` | 12 | contrôle de la réalisation communicative |
| `target` | 10 | cible sémantique principale de l'intention |

Le nombre 174 n'est pas considéré comme définitif. La structure est conçue pour permettre l'ajout, le retrait ou le regroupement d'axes à partir d'observations comportementales et de tests de redondance.

## Séparation intention / contenu

Le contenu sémantique n'est plus considéré comme une dimension de l'hypersphère d'intention.

Les anciennes activations telles que :

```text
content_memory
content_relationship
content_self_model
content_evaluation
```

restent disponibles pour la compétition de contenu, mais ne font pas partie de `HYPER_INTENT_AXES`.

La chaîne cible est :

```text
état + personnalité + relation + mémoire + stimulus
                    |
                    v
              moteur causal
                    |
          +---------+---------+
          |                   |
          v                   v
  direction d'intention    contenu choisi
   (hypersphère v3)       (payload / grounding)
          |                   |
          +---------+---------+
                    v
             codec linguistique
                    |
                    v
                  texte
```

Le codec reçoit donc la nature de ce que Nora cherche à faire communicativement et le contenu qu'elle est autorisée à exprimer, sans avoir à inventer l'un ou l'autre.

## Compatibilité transitoire

Le moteur historique produit encore un paquet de 34 axes avec 18 dimensions de contrôle/action et 16 dimensions de contenu. Cette vue reste exposée temporairement dans :

```text
parametric_intent.axes
parametric_intent.values
OUTPUT_INTENT_AXES
```

Elle existe uniquement pour ne pas casser en une fois les consommateurs historiques et les tests de compatibilité.

Le véritable espace v3 est stocké dans :

```text
parametric_intent.hyperspace
HYPER_INTENT_AXES
```

`build_output_intent_vector()` projette actuellement les axes grossiers historiques vers la géométrie v3 afin que la migration puisse être progressive.

Exemples :

```text
answer
 -> act.answer
 -> discourse.answer_previous

confirm
 -> act.confirm
 -> discourse.reaffirm
 -> epistemic.certainty

social_contact
 -> relation.affiliation
 -> relation.contact_maintenance
 -> relation.reciprocity
 -> affect.warmth
```

Le noyau peut déjà fournir directement des axes fins :

```text
act.congratulate = 0.92
relation.support = 0.75
affect.enthusiasm = 0.68
evaluative.positive_evaluation = 0.80
target.interlocutor = 1.00
```

La projection des axes historiques est donc un pont de migration, pas la représentation finale souhaitée.

## Représentation stockée

`parametric_intent.hyperspace` contient :

- `raw_values` : activations causales avant normalisation ;
- `direction` : vecteur unitaire ;
- `magnitude` : rayon/intensité ;
- `values` : point final dans la boule unité ;
- `group_norms` : activation agrégée de chaque sous-espace ;
- `dominant_axes` : axes les plus actifs pour diagnostic et compaction.

`output_axis()` sait lire les axes fins v3 et conserve des alias temporaires vers les anciens noms afin que la migration reste progressive.

## Similarité

`intent_similarity(a, b)` calcule la similarité cosinus des directions v3. Elle compare la nature des intentions indépendamment de leur intensité.

Cela rend possible l'étude de trajectoires causales :

```text
I(t-2) -> I(t-1) -> I(t)
```

et permet à terme de détecter des phénomènes tels que :

- réaffirmation ;
- changement d'attitude ;
- rapprochement ou prise de distance ;
- montée de l'irritation ;
- passage d'une réponse informative à une limite relationnelle ;
- continuité d'une intention avec changement d'intensité.

## Principe architectural

La géométrie d'intention appartient au noyau causal.

Le LLM peut verbaliser une direction déjà produite, mais il ne peut pas choisir la direction, modifier le rayon, sélectionner le contenu ou créer une intention manquante.
