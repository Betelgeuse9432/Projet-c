# Projet C v0.2

Projet C est un runtime causal multi-entités issu de **Projet N / Nora v0.8.4**. La v0.2 consolide la lignée fonctionnelle développée depuis la migration v0.1, le correctif de dynamique causale, l'interface événementielle, l'espace d'intention, les couches d'expression et l'infrastructure de campagnes de calcul.

## Architecture canonique

La règle reste volontairement stricte :

> `causal_motor` comprend et décide ; La Poste transporte ; `llm_work` exécute les instructions LLM ; les interfaces affichent et transmettent ; `project_runtime` héberge et supervise.

- `src/causal_motor/` : moteur causal commun, état, mémoire, contexte, relations, intentions, décisions, dynamique et espace d'intention.
- `src/la_poste/` : bus inter-modules partagé. La Poste transporte et réveille ; elle ne décide pas du sens métier.
- `src/codec_protocol/` : contrats et sérialisation autour du codec et des jobs LLM.
- `src/llm_work/` : exécuteur LLM. Il reçoit une instruction déjà construite et ne possède pas la décision causale.
- `src/project_runtime/` : hébergement, supervision et boucle de vie événementielle des entités.
- `src/project_schema/` : registre et validation de configuration.
- `src/chat_cli/` et `src/chat_ui/` : interfaces clientes de La Poste, sans moteur décisionnel propre.
- `src/campaign_controller/` : orchestration de campagnes CPU, état de campagne, reprise, vérification, notifications Telegram et watchdog indépendant.
- `entities/<id>/` : configuration, genèse et données persistantes propres à chaque entité.
- `shared/` : modèle mathématique, capacités et contrats partagés.

Nora est l'entité de production fournie. Le dossier `entities/iris/` ne contient volontairement pas de clone de Nora ; les tests créent les entités temporaires nécessaires à la validation multi-entités.

## Installation développement

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Python **3.11+** est requis.

## Initialisation

```powershell
project-c --project project.json init
```

Pour une entité déclarée :

```powershell
project-c --project project.json entity-init nora
```

## Exécuteur LLM

```powershell
project-c-llm --config config/llm_work.json check
project-c-llm --config config/llm_work.json run
```

Le backend LLM reste interchangeable derrière le protocole. Modifier le modèle ne doit pas déplacer la décision causale dans `llm_work`.

## Interfaces

Terminal :

```powershell
project-c-chat --project project.json
```

Interface web :

```powershell
project-c-chat-ui --project project.json
```

Les deux passent par La Poste.

## Campagnes de calcul

Le contrôleur de campagne est séparé du moteur causal et peut saturer une machine de calcul sans modifier le runtime :

```powershell
project-c-campaign doctor --config config/campaign_controller.local.json
project-c-campaign start --config config/campaign_controller.local.json
project-c-campaign status --config config/campaign_controller.local.json
project-c-campaign stop --config config/campaign_controller.local.json
```

Les secrets et chemins propres à une machine sont placés dans `config/*.local.json`, ignorés par Git. Un exemple est fourni dans `config/runtime.local.example.json`.

Le watchdog est un processus distinct :

```powershell
project-c-campaign watchdog --config config/campaign_controller.local.json
```

Cette séparation permet de détecter un contrôleur mort ou un état figé au lieu de demander au processus défaillant d'annoncer lui-même sa propre disparition, idée étonnamment répandue dans les logiciels de supervision.

Voir `docs/CAMPAIGN_CONTROLLER.md`, `docs/CAMPAIGN_WATCHDOG.md` et `docs/TELEGRAM_NOTIFICATIONS.md`.

## Tests

```powershell
python -m pytest -q
```

La consolidation v0.2 a été validée avant réorganisation du dépôt avec :

```text
242 passed, 4 subtests passed
```

La validation finale après réorganisation et CI est consignée dans `docs/VALIDATION_V0.2.md`.

## MANIFEST

Le manifeste n'est plus maintenu manuellement. Il est généré par :

```powershell
python tools/generate_manifest.py
```

et vérifié sans modification par :

```powershell
python tools/generate_manifest.py --check
```

Les fichiers locaux, secrets, caches et données runtime générées sont exclus explicitement.

## Migration depuis Projet N v0.8.4

La migration historique reste disponible :

```powershell
python tools/migrations/project_n_084_to_project_c.py --legacy-root <ancien-projet-n> --project-c-root <projet-c> --entity-id nora
```

La validation de cette migration initiale reste documentée dans `docs/VALIDATION_V0.1.md`.

## Versioning

La distribution Projet C est en **0.2.0**. Les versions de protocole, de modèle causal, de genèse et de schéma persistant restent indépendantes. Voir `docs/VERSIONING.md` et `MANIFEST.json`.

## Documentation principale

- `docs/ARCHITECTURE.md` : architecture canonique ;
- `docs/AGENT_RUNTIME_SELF_IMPROVEMENT.md` : évolution proposée vers `agent_runtime`, auto-amélioration niveau 1 autonome, développement niveau 2 limité au lab et niveau 3 sous validation humaine ;
- `docs/BRANCH_AUDIT_2026-09-07.md` : photographie et consolidation des branches ;
- `docs/VALIDATION_V0.1.md` : validation historique de la migration initiale ;
- `docs/VALIDATION_V0.2.md` : validation de la consolidation actuelle ;
- `docs/STATE_LAYOUT.md` ;
- `docs/VERSIONING.md` ;
- `docs/INTENT_HYPERSPACE_V3.md` et documents associés ;
- `docs/changelog/` ;
- `docs/LEGACY_*` : archives documentaires de Projet N.
