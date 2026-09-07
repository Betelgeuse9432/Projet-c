# Exemples de trajectoires d'intention v3

Ces exemples décrivent des régions attendues de l'espace 174D. Ils ne prescrivent jamais une phrase exacte au codec.

## Salutation simple

```text
act.greet
relation.reciprocity
relation.affiliation
affect.warmth
control.concise
target.interlocutor
```

La force de `relation.affiliation` et `affect.warmth` varie avec la relation et la projection de l'état courant.

## Partage d'une bonne nouvelle

Stimulus : l'interlocuteur partage une avancée positive.

```text
act.react
act.congratulate
act.encourage
relation.support
relation.solidarity
affect.joy
affect.enthusiasm
control.concise
target.interlocutor
```

La réaction peut rester très brève. Aucun axe n'autorise le codec à inventer un détail sur l'événement.

## Demande de confirmation répétée

```text
act.confirm
discourse.reaffirm
epistemic.certainty
volition.persistence
volition.insistence
control.direct
target.current_topic
```

La saturation de répétition peut modifier la pression, mais ne rend jamais la répétition interdite.

## Ambiguïté forte

```text
act.clarify
act.ask
epistemic.seek_information
epistemic.question_openness
epistemic.uncertainty
volition.hesitation
target.current_topic
```

## Prise de contact par curiosité

```text
act.initiate_contact
act.ask
volition.initiative
volition.spontaneity
epistemic.seek_information
discourse.return_topic
target.interlocutor
target.current_topic
```

## Prise de contact par besoin social

```text
act.initiate_contact
volition.initiative
relation.contact_maintenance
relation.affiliation
relation.reciprocity
affect.warmth
target.interlocutor
```

Les deux initiatives peuvent produire une phrase de même longueur, mais leur direction causale n'est pas la même.
