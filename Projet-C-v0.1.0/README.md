# Projet C v0.1

Projet C v0.1 est la migration architecturale de **Projet N / Nora v0.8.4**. Il conserve le socle causal fonctionnel de v0.8.4 mais sépare réellement les responsabilités afin que plusieurs entités persistantes puissent utiliser le même moteur sans copier le code.

## Architecture

La règle canonique est désormais simple :

> `causal_motor` comprend et décide ; La Poste transporte ; `llm_work` exécute les instructions LLM ; les interfaces affichent et transmettent ; `project_runtime` héberge et supervise.

- `src/causal_motor/` : moteur causal commun. Il possède état, mémoire, contexte, relations, intentions, décisions et construction des instructions destinées au LLM.
- `src/la_poste/` : bus inter-modules partagé. Enveloppes, canaux, ACL, routage, persistance, livraison et réveil événementiel. La Poste ne comprend jamais le sens métier du contenu.
- `src/codec_protocol/` : contrats versionnés et sérialisation des échanges autour du codec et des jobs LLM.
- `src/llm_work/` : **seul worker de Projet C v0.1**. Il reçoit une instruction LLM déjà complète, appelle le backend configuré et retourne le résultat. Il ne possède ni contexte conversationnel, ni décision causale, ni logique métier Nora.
- `src/project_runtime/` : hébergement et supervision des entités, démarrage/arrêt et raccordement technique à La Poste. Il ne constitue pas un bus parallèle.
- `src/project_schema/` : registre et validation des fichiers de configuration.
- `src/chat_cli/` et `src/chat_ui/` : interfaces clientes de La Poste ; elles ne possèdent ni la mémoire ni l'état causal de l'entité.
- `entities/<id>/` : configuration, genèse et données persistantes propres à chaque entité. Aucun code causal n'y est copié.
- `shared/` : modèle mathématique, capacités et contrats partagés.

Nora est la seule entité de production fournie en v0.1. Le dossier `entities/iris/` documente volontairement l'absence d'une fausse Iris clonée depuis Nora. Les tests construisent une Iris temporaire uniquement pour vérifier l'architecture multi-entités.

### Workers futurs

La Poste conserve volontairement un transport générique afin de pouvoir accueillir plus tard d'autres services spécialisés sans modifier son architecture.

Cette ouverture est uniquement architecturale : **aucun worker supplémentaire ne doit être implémenté pour l'instant**. `llm_work` est le seul worker existant et autorisé dans Projet C v0.1.

Toute création future d'un worker devra faire l'objet d'une décision explicite, d'un protocole versionné et d'une communication exclusivement via La Poste.

### Langages

L'implémentation actuelle reste principalement en Python 3.11+. L'architecture est cependant conçue pour permettre une évolution composant par composant derrière les mêmes protocoles.

La cible privilégiée à long terme est notamment Rust pour `causal_motor` et La Poste, Python pour `llm_work`, TypeScript pour l'interface web, et des contrats de protocole indépendants du langage. Il ne s'agit pas d'un plan de réécriture immédiat.

La définition complète des responsabilités, des portes d'extension et de la stratégie de langages se trouve dans `docs/ARCHITECTURE.md`.

## Installation développement

```powershell
py -3.11 -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
```

Python 3.11 ou plus récent est requis pour l'implémentation actuelle.

## Initialisation

Depuis la racine du dépôt :

```powershell
project-c --project project.json init
```

Cette commande initialise uniquement les entités **déjà déclarées et actives** dans `project.json`. Elle ne fabrique jamais une genèse. Pour initialiser explicitement une entité déclarée :

```powershell
project-c --project project.json entity-init nora
```

## Exécuteur LLM

```powershell
project-c-llm --config config/llm_work.json check
project-c-llm --config config/llm_work.json run
```

Le modèle configuré reste `qwen3:8b`, comme dans la v0.8.4 fournie.

`llm_work` ne construit pas le sens ni le contexte de Nora. Le moteur causal construit l'instruction de décodage ou d'expression ; `llm_work` gère uniquement l'appel au backend LLM et le retour du résultat via La Poste.

Changer le backend ou le modèle LLM ne doit donc exiger aucune modification du moteur causal ni des données de Nora.

## Chat

Dans une autre fenêtre :

```powershell
project-c-chat --project project.json
```

Les interfaces communiquent avec Projet C par La Poste et ne constituent pas une voie directe vers le moteur causal.

## Tests

```powershell
python -m pytest -q
```

La suite inclut les régressions de Projet N v0.8.4 et des tests supplémentaires sur les frontières Projet C, l'isolation multi-entités, La Poste et le transport LLM. Le résultat validé pour la livraison est documenté dans `docs/VALIDATION_V0.1.md`.

## Migration d'une DB Projet N v0.8.4 existante

Arrêter d'abord le runtime, le chat et le worker LLM. Vérifier qu'aucun job LLM n'est `pending` ou `exported`, puis utiliser :

```powershell
python tools/migrations/project_n_084_to_project_c.py --legacy-root <ancien-projet-n> --project-c-root <projet-c> --entity-id nora
```

Le script utilise l'API de backup SQLite et refuse d'écraser une DB de destination existante. Il ne réécrit ni l'histoire ni les identifiants persistants.

## Versioning

Projet C n'attribue pas de version logicielle à Nora ou Iris. Les composants (`causal_motor`, `la_poste`, `llm_work`, etc.), le protocole, le modèle mathématique, la genèse et le schéma de DB suivent des axes de version distincts. Voir `MANIFEST.json` et `docs/VERSIONING.md`.

## Documentation

- `docs/ARCHITECTURE.md` : architecture canonique, responsabilités, portes d'extension et stratégie de langages.
- `docs/STATE_LAYOUT.md`
- `docs/VERSIONING.md`
- `docs/PROJET_C_PLAN_MIGRATION_ARCHITECTURE.md`
- `docs/changelog/` : changelogs par composant
- `docs/LEGACY_*` : documents historiques de Projet N, non canoniques pour Projet C v0.1
