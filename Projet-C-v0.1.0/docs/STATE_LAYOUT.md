# Disposition des états persistants

Pour chaque entité active :

```
entities/<entity_id>/
  entity.json       configuration propre à l'entité
  genesis.json      conditions initiales, consommées au bootstrap
  data/entity.db    état vivant et historique SQLite
```

Le runtime partagé ne doit jamais faire partager `entity.db` entre deux entités. La DB d'une entité reste monolithique en v0.1 afin de préserver les transactions atomiques de v0.8.4 (état, événements, jobs codec, outbox, preuves d'application).
