# Projet C v0.1

Projet C v0.1 est la migration architecturale de **Projet N / Nora v0.8.4**. Il conserve le socle causal fonctionnel de v0.8.4 mais sépare réellement les responsabilités afin que plusieurs entités persistantes puissent utiliser le même moteur sans copier le code.

## Architecture

- `src/causal_motor/` : moteur causal commun, sans transport, interface ou backend LLM.
- `src/la_poste/` : enveloppes, canaux, ACL, routage, preuves et retry.
- `src/codec_protocol/` : contrat de codec; le protocole de données reste **3.4**.
- `src/llm_work/` : worker Ollama/Qwen partagé; il encode/décode le langage et ne prend pas les décisions causales.
- `src/project_runtime/` : orchestration multi-entités et ponts de codec.
- `src/project_schema/` : registre et validation des fichiers de configuration.
- `src/chat_cli/` : interface terminal; privé/communauté sont des canaux, pas deux codebases.
- `entities/<id>/` : configuration, genèse et données persistantes propres à chaque entité. Aucun code causal n'y est copié.
- `shared/` : modèle mathématique, capacités et contrats partagés.

Nora est la seule entité de production fournie en v0.1. Le dossier `entities/iris/` documente volontairement l'absence d'une fausse Iris clonée depuis Nora. Les tests construisent une Iris temporaire uniquement pour vérifier l'architecture multi-entités.

## Installation développement

```powershell
py -3.11 -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
```

Python 3.11 ou plus récent est requis.

## Initialisation

Depuis la racine du dépôt :

```powershell
project-c --project project.json init
```

Cette commande initialise uniquement les entités **déjà déclarées et actives** dans `project.json`. Elle ne fabrique jamais une genèse. Pour initialiser explicitement une entité déclarée :

```powershell
project-c --project project.json entity-init nora
```

## Codec LLM

```powershell
project-c-llm --config config/llm_work.json check
project-c-llm --config config/llm_work.json run
```

Le modèle configuré reste `qwen3:8b`, comme dans la v0.8.4 fournie. Changer le backend/modèle du codec n'exige aucune modification du moteur causal ni des données de Nora.

## Chat

Dans une autre fenêtre :

```powershell
project-c-chat --project project.json
```

Le terminal conserve les commandes privé/communauté dans une seule implémentation.

## Tests

```powershell
python -m pytest -q
```

La suite inclut les régressions de Projet N v0.8.4 et des tests supplémentaires sur les frontières Projet C, l'isolation multi-entités et la migration de données. Le résultat validé pour la livraison est documenté dans `docs/VALIDATION_V0.1.md`.

## Migration d'une DB Projet N v0.8.4 existante

Arrêter d'abord le runtime, le chat et le worker LLM. Vérifier qu'aucun job LLM n'est `pending` ou `exported`, puis utiliser :

```powershell
python tools/migrations/project_n_084_to_project_c.py --legacy-root <ancien-projet-n> --project-c-root <projet-c> --entity-id nora
```

Le script utilise l'API de backup SQLite et refuse d'écraser une DB de destination existante. Il ne réécrit ni l'histoire ni les identifiants persistants.

## Versioning

Projet C n'attribue pas de version logicielle à Nora ou Iris. Les composants (`causal_motor`, `la_poste`, `llm_work`, etc.), le protocole, le modèle mathématique, la genèse et le schéma de DB suivent des axes de version distincts. Voir `MANIFEST.json` et `docs/VERSIONING.md`.

## Documentation

- `docs/ARCHITECTURE.md`
- `docs/STATE_LAYOUT.md`
- `docs/VERSIONING.md`
- `docs/PROJET_C_PLAN_MIGRATION_ARCHITECTURE.md`
- `docs/changelog/` : changelogs par composant
- `docs/LEGACY_*` : documents historiques de Projet N, non canoniques pour Projet C v0.1
