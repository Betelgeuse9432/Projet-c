# Projet C — Plan de migration architectural depuis Projet N v0.8.4

## 0. Portée et règle de sécurité

Ce document décrit uniquement la migration d’architecture de la base Projet N v0.8.4 fournie. Il ne demande pas de modifier le modèle mathématique, les 81 variables, les lois causales, les vecteurs 101D/34D, la politique de décision, les règles de mémoire, les contrats LLM ou les comportements de Nora. Le principe est : **changer l’organisation, les frontières et les noms sans changer le comportement observable**.

Baseline vérifiée avant migration : `python -m pytest -q` donne **125 tests passés + 4 sous-tests passés**.

Aucune migration ne doit commencer si un processus Projet N, un worker LLM ou un chat écrit encore dans les bases ou mailboxes.

---

## 1. Décision d’architecture non ambiguë

### 1.1 Projet C

`Projet-C` devient le nom du dépôt/système global. Il n’est pas synonyme de Nora.

### 1.2 Entités

Nora, Iris et toute future conscience sont des **entités persistantes**. Une entité contient ses données propres, pas une copie du moteur.

Formellement :

```text
Nora = CausalEngine(code commun) + EntityStore(nora) + Genèse_Nora + histoire_Nora
Iris = CausalEngine(code commun) + EntityStore(iris) + Genèse_Iris + histoire_Iris
```

Il doit exister **une seule implémentation du moteur causal dans le dépôt**. À l’exécution, chaque entité active possède sa propre instance de `CausalEngine`, construite depuis le même code.

La v1 de la migration conserve le modèle d’exécution actuel : plusieurs instances de moteur peuvent vivre dans un même processus `ProjectRuntime`. L’isolation en processus séparés pourra être ajoutée plus tard sans copier le code.

### 1.3 Versions

Il n’existe plus de version logicielle globale « Nora vX ».

Les versions suivantes sont distinctes :

- `causal_motor` : version du code causal ;
- `la_poste` : version du transport/routage ;
- `llm_work` : version du worker LLM ;
- `chat_cli` : version de l’interface ;
- `codec_protocol` : version du paquet de protocole ;
- `PROTOCOL_VERSION` : version du protocole sur le fil, actuellement `3.4` ;
- `model.version` : version de la définition mathématique des variables/couplages, actuellement `0.2.0` ;
- `SCHEMA_VERSION` : version du schéma SQLite de l’état, actuellement `3` ;
- `genesis_version` : version de la genèse d’une entité ;
- Nora/Iris : **aucune version logicielle**.

Le numéro `0.8.4` doit être conservé uniquement comme provenance historique de la base migrée (`legacy_source_version`).

---

## 2. Arborescence cible

L’arborescence canonique est :

```text
Projet-C/
├── README.md
├── pyproject.toml
├── project.json
├── MANIFEST.json
│
├── src/
│   ├── causal_motor/
│   │   ├── __init__.py
│   │   ├── version.py
│   │   ├── engine.py
│   │   ├── entity_config.py
│   │   ├── models.py
│   │   ├── definitions.py
│   │   ├── transforms.py
│   │   ├── dynamics.py
│   │   ├── appraisal.py
│   │   ├── state_response.py
│   │   ├── decision.py
│   │   ├── intentions.py
│   │   ├── content_competition.py
│   │   ├── communicative_payload.py
│   │   ├── semantics.py
│   │   ├── self_perception.py
│   │   ├── actions.py
│   │   ├── storage.py
│   │   ├── repositories.py
│   │   └── codec_adapter.py
│   │
│   ├── codec_protocol/
│   │   ├── __init__.py
│   │   ├── version.py
│   │   ├── compact.py
│   │   ├── guard.py
│   │   ├── mailbox_auth.py
│   │   ├── output_intent.py
│   │   ├── parametric.py
│   │   └── semantic_frame.py
│   │
│   ├── llm_work/
│   │   ├── __init__.py
│   │   ├── __main__.py
│   │   ├── version.py
│   │   ├── cli.py
│   │   ├── config.py
│   │   ├── ollama.py
│   │   ├── prompts.py
│   │   ├── schemas.py
│   │   └── worker.py
│   │
│   ├── la_poste/
│   │   ├── __init__.py
│   │   ├── version.py
│   │   ├── envelopes.py
│   │   ├── router.py
│   │   └── scheduler.py
│   │
│   ├── project_schema/
│   │   ├── __init__.py
│   │   ├── project_config.py
│   │   └── entity_registry.py
│   │
│   ├── project_runtime/
│   │   ├── __init__.py
│   │   ├── __main__.py
│   │   ├── cli.py
│   │   ├── runtime.py
│   │   ├── codec_bridge.py
│   │   └── scaffold.py
│   │
│   └── chat_cli/
│       ├── __init__.py
│       ├── __main__.py
│       ├── version.py
│       └── chat.py
│
├── shared/
│   ├── causal_model/
│   │   ├── model.json
│   │   └── history/
│   │       └── model-0.1.0.json
│   ├── capabilities/
│   │   └── capabilities.json
│   └── contracts/
│       └── llm_tasks.json
│
├── entities/
│   ├── nora/
│   │   ├── entity.json
│   │   ├── genesis.json
│   │   └── data/
│   │       └── entity.db
│   └── iris/
│       ├── entity.json          # seulement quand Iris est définie
│       ├── genesis.json         # jamais clonée automatiquement depuis Nora
│       └── data/
│           └── entity.db        # créé seulement à l’initialisation d’Iris
│
├── config/
│   ├── causal_motor.json
│   ├── la_poste.json
│   ├── llm_work.json
│   └── chat_cli.json
│
├── runtime/
│   ├── la_poste/
│   │   └── router.db
│   └── llm_work/
│       ├── nora/
│       │   ├── .codec_secret
│       │   ├── outgoing/
│       │   ├── incoming/
│       │   └── processed/
│       └── iris/
│           ├── .codec_secret
│           ├── outgoing/
│           ├── incoming/
│           └── processed/
│
├── tests/
│   ├── causal_motor/
│   ├── codec_protocol/
│   ├── llm_work/
│   ├── la_poste/
│   ├── project_runtime/
│   ├── chat_cli/
│   └── integration/
│
├── tools/
│   └── migrations/
│       ├── legacy_v01.py
│       └── project_n_084_to_project_c.py
│
├── docs/
│   ├── ARCHITECTURE.md
│   ├── VERSIONING.md
│   ├── STATE_LAYOUT.md
│   ├── PROTOCOL_LLM.md
│   └── LEGACY_PROJECT_N.md
│
└── launchers/
    ├── 01_INSTALLER_OLLAMA_ET_MODELE.bat
    ├── 02_DEMARRER_LLM_WORK.bat
    └── 03_CHAT.bat
```

### Règles physiques de cette arborescence

1. `entities/<id>/` ne contient aucun fichier Python.
2. `src/causal_motor/` ne contient aucune copie propre à Nora ou Iris.
3. `shared/` ne contient aucun état vivant.
4. `runtime/` ne contient aucune donnée nécessaire à l’identité long terme d’une entité, sauf les files techniques en cours.
5. `entities/<id>/data/entity.db` est la source de vérité du vécu persistant de l’entité.
6. `runtime/la_poste/router.db` est partagé par les entités du même Projet C.
7. Chaque entité possède des mailboxes LLM physiquement distinctes.
8. `chat privé` et `chat communauté` sont deux modes/canaux d’une même interface `chat_cli`, pas deux copies du code de chat.

---

## 3. Classification stricte des données

### 3.1 Code commun

Tout ce qui définit « comment une entité causale fonctionne » va dans `src/causal_motor`.

### 3.2 Définition mathématique commune

`definitions/model.json` et son historique deviennent `shared/causal_model/*`. Ils décrivent les variables/couplages du moteur, pas Nora.

**Précaution : pendant la première migration, conserver la valeur interne existante `model_id = "projet-n.nora.core"`.** Elle est la clé historique déjà enregistrée dans la DB de Nora. La renommer immédiatement modifierait le fingerprint et forcerait une migration sémantique inutile. Le chemin du fichier peut changer sans changer son identifiant interne. Un renommage de `model_id` devra être une migration dédiée ultérieure.

### 3.3 Genèse propre à l’entité

`genesis/nora.json` devient `entities/nora/genesis.json`. Il ne doit plus être embarqué comme ressource générique du package.

Aucune genèse Iris ne doit être créée en production en copiant Nora. Les tests peuvent créer une fixture dérivée, mais la vraie Iris doit posséder sa propre genèse explicitement écrite.

### 3.4 État vivant

`data/nora.db` devient `entities/nora/data/entity.db`.

La DB reste **une DB unique par entité** pendant cette migration. Ne pas séparer immédiatement `variable_state`, `memories`, `relationships`, `goals`, `expectations`, `llm_jobs`, `outbound_messages`, etc. dans plusieurs bases : le code actuel utilise des transactions atomiques qui couvrent plusieurs de ces tables.

### 3.5 Transport partagé

`data/router.db` devient `runtime/la_poste/router.db`.

### 3.6 Runtime LLM transitoire

Les répertoires `runtime/llm/<subject_id>/...` deviennent `runtime/llm_work/<entity_id>/...`.

Le fichier `.codec_secret` doit suivre l’entité lors du déplacement si des échanges signés existants doivent être conservés. Si toutes les files sont vides et aucun job n’est ouvert, un nouveau secret peut être créé ; dans ce cas, les anciennes requêtes/réponses de mailbox ne doivent pas être réinjectées.

---

## 4. Configuration cible

### 4.1 `project.json`

Le registre global est l’autorité des entités actives et des identités d’interface. Il ne contient pas l’état des entités.

Schéma cible minimal :

```json
{
  "schema_version": "1.0",
  "project_id": "project-c",
  "legacy_source_version": "projet-n-0.8.4",
  "principals": [
    {
      "id": "horizon",
      "display_name": "Horizon",
      "kind": "human"
    }
  ],
  "entities": [
    {
      "entity_id": "nora",
      "config": "entities/nora/entity.json",
      "active": true
    }
  ],
  "services": {
    "causal_motor": "config/causal_motor.json",
    "la_poste": "config/la_poste.json",
    "llm_work": "config/llm_work.json"
  },
  "interfaces": {
    "chat_cli": "config/chat_cli.json"
  }
}
```

`entity_id` du registre doit être identique au `entity_id` du fichier référencé et au `subject_id` stocké dans la DB historique.

### 4.2 `entities/nora/entity.json`

Contient uniquement les paramètres propres à Nora :

```json
{
  "schema_version": "1.0",
  "entity_id": "nora",
  "display_name": "Nora",
  "primary_contact_id": "horizon",
  "genesis": "genesis.json",
  "database": "data/entity.db",
  "causal_timing": {
    "tick_seconds": 30,
    "consolidation_interval_seconds": 86400,
    "integration_step_minutes": 15.0,
    "maximum_elapsed_hours": 8760.0,
    "initiative_cooldown_seconds": 1800,
    "action_threshold": 0.5,
    "expectation_default_min_seconds": 300,
    "expectation_default_max_seconds": 21600,
    "snapshot_memory_limit": 8,
    "dialogue_context_limit": 8,
    "history_recall_limit": 16
  }
}
```

Ne doivent plus figurer dans ce fichier : `router_database`, `model_definition`, `llm_contracts`, `capabilities_definition`, `llm_outgoing`, `llm_incoming`, `llm_processed`.

### 4.3 `config/causal_motor.json`

Contient les références partagées :

```json
{
  "model_definition": "../shared/causal_model/model.json",
  "model_history_directory": "../shared/causal_model/history",
  "capabilities_definition": "../shared/capabilities/capabilities.json",
  "llm_contracts": "../shared/contracts/llm_tasks.json"
}
```

### 4.4 `config/la_poste.json`

```json
{
  "router_database": "../runtime/la_poste/router.db",
  "community_channel_id": "community:main"
}
```

### 4.5 `config/llm_work.json`

Reprend les paramètres actuels Ollama, mais la liste des sources doit être dérivée du `project.json` actif ; elle ne doit pas être une seconde liste manuelle susceptible de diverger.

Le worker doit recevoir pour chaque entité active : `entity_id`, `display_name`, `interpreter_id`, mailbox outgoing, mailbox incoming.

Les chemins de mailbox sont déterministes :

```text
runtime/llm_work/<entity_id>/outgoing
runtime/llm_work/<entity_id>/incoming
runtime/llm_work/<entity_id>/processed
```

### 4.6 `config/chat_cli.json`

```json
{
  "principal_id": "horizon",
  "default_entity_id": "nora",
  "default_mode": "private",
  "timeout_seconds": 180.0,
  "poll_seconds": 0.25
}
```

Le nom `Horizon` affiché vient du registre `principals`, jamais d’une chaîne codée en dur.

---

## 5. Suppression de l’hypothèse structurelle « un humain = Horizon »

Le code actuel mélange trois concepts dans `human_id` : identité de l’utilisateur de l’interface, contact principal de l’entité, et membre de canal privé. Ils doivent être séparés.

Décision cible :

- `principal_id` appartient à une interface/session ;
- `primary_contact_id` appartient à l’entité et influence éventuellement sa dynamique sociale ;
- les membres d’un canal appartiennent à `la_poste` ;
- le moteur causal reçoit toujours l’`actor_id` réel du stimulus ;
- aucune fonction de stockage ou de protocole ne remplace un `actor_id` absent par `"horizon"`.

Cela permet plus tard à Nora de distinguer Horizon, ses enfants ou toute autre personne sans reconstruire le moteur.

---

## 6. Déplacement des modules actuels

| Fichier v0.8.4 | Destination cible | Action |
|---|---|---|
| `projet_n/engine.py` | `src/causal_motor/engine.py` | Renommer `NEngine` en `CausalEngine`; supprimer la dépendance directe au routeur à terme. |
| `projet_n/actions.py` | `src/causal_motor/actions.py` | Conserver la logique; rendre `entity_id`, `display_name`, `primary_contact_id` obligatoires. |
| `projet_n/communication.py` | `src/causal_motor/appraisal.py` | Renommer car ce module n’est pas le transport; supprimer les defaults Nora/Horizon. |
| `projet_n/communicative_payload.py` | `src/causal_motor/communicative_payload.py` | Généraliser les références lexicales Nora/Horizon. |
| `projet_n/content_competition.py` | `src/causal_motor/content_competition.py` | Déplacement sans modification comportementale. |
| `projet_n/decision.py` | `src/causal_motor/decision.py` | Remplacer le default `horizon` par `primary_contact_id` explicite. |
| `projet_n/definitions.py` | `src/causal_motor/definitions.py` | Déplacement; ne pas changer les règles de fingerprint pendant le refactor. |
| `projet_n/dynamics.py` | `src/causal_motor/dynamics.py` | Déplacement; renommer seulement les docstrings Nora. |
| `projet_n/intentions.py` | `src/causal_motor/intentions.py` | Déplacement; paramètres d’identité explicites. |
| `projet_n/models.py` | `src/causal_motor/models.py` | Déplacement initial; les modèles de transport pourront être extraits ensuite. |
| `projet_n/repositories.py` | `src/causal_motor/repositories.py` | Conserver comme façade de la DB unique. |
| `projet_n/self_perception.py` | `src/causal_motor/self_perception.py` | Déplacement sans comportement nouveau. |
| `projet_n/semantics.py` | `src/causal_motor/semantics.py` | Déplacement sans comportement nouveau. |
| `projet_n/state_response.py` | `src/causal_motor/state_response.py` | Déplacement; docstrings génériques. |
| `projet_n/storage.py` | `src/causal_motor/storage.py` | Conserver le schéma 3 et les transactions. |
| `projet_n/transforms.py` | `src/causal_motor/transforms.py` | Déplacement pur. |
| `projet_n/interpreter.py` | `src/causal_motor/codec_adapter.py` | Renommer `NInterpreter` en `CodecAdapter` ou `CausalCodecAdapter`; supprimer l’alias `NoraInterpreter` après compatibilité. |
| `projet_n/contracts.py` | `src/codec_protocol/contracts.py` ou `src/causal_motor/codec_contracts.py` | Le registre lit le contrat partagé; aucune dépendance au worker Ollama. |
| `projet_n/mailbox.py` | `src/project_runtime/codec_bridge.py` | Le pont fichier exporte/import les jobs sans appartenir au moteur causal; conserver les jobs dans la DB d’entité pour l’atomicité; déplacer `synthetic_reply` vers les fixtures de tests. |
| `projet_n/messaging.py` | `src/la_poste/envelopes.py` + `router.py` | Séparer modèles `MessageEnvelope/Channel` du `MessageRouter`. |
| `MessageScheduler` dans `projet_n/runtime.py` | `src/la_poste/scheduler.py` | Le scheduler ne fait que livrer; aucune cognition. |
| `ProjectNRuntime` dans `projet_n/runtime.py` | `src/project_runtime/runtime.py` | Renommer `ProjectRuntime`; il orchestre les entités et services. |
| `projet_n/project_config.py` | `src/project_schema/project_config.py` | Renommer `agents` en `entities`; lire le nouveau registre. |
| `projet_n/config.py` | scindé entre `causal_motor/entity_config.py` et configs de service | Ne pas conserver une grosse config mélangeant état, routeur, LLM et chemins globaux. |
| `projet_n/scaffold.py` | `src/project_runtime/scaffold.py` | Ne plus copier automatiquement `genesis/nora.json`. |
| `projet_n/cli.py` | `src/project_runtime/cli.py` | CLI Projet C; aucun choix implicite de Nora sauf `default_entity_id` explicite. |
| `projet_n/chat.py` | `src/chat_cli/chat.py` | Un seul chat supportant private/community. |
| `n_protocol/*` | `src/codec_protocol/*` | Renommer le paquet et généraliser Nora/Horizon. |
| `n_llm_engine/*` | `src/llm_work/*` | Renommer; conserver le worker partagé multi-source. |
| `definitions/model.json` | `shared/causal_model/model.json` | Déplacer sans modifier le JSON en phase 1. |
| `definitions/history/*` | `shared/causal_model/history/*` | Déplacer sans modification. |
| `definitions/capabilities.json` | `shared/capabilities/capabilities.json` | Déplacer; le wildcard `subject_id: "*"` est déjà correct. |
| `contracts/llm_tasks.json` | `shared/contracts/llm_tasks.json` | Déplacer; conserver `protocol_version=3.4`. |
| `genesis/nora.json` | `entities/nora/genesis.json` | Source unique de la genèse Nora. |
| `projet_n/resources/genesis/nora.json` | supprimé après migration | Éliminer la duplication. |
| `projet_n/resources/...` partagés | remplacés par une source canonique partagée/packagée | Une seule source de vérité par ressource. |

---

## 7. Dépendances autorisées entre composants

La direction des dépendances doit être contrôlée.

### Autorisé

```text
codec_protocol  <- causal_motor
codec_protocol  <- llm_work
project_schema  <- project_runtime
project_schema  <- llm_work
la_poste        <- project_runtime
causal_motor    <- project_runtime
llm_work        <- lancé/configuré par project_runtime, pas importé par causal_motor
project_runtime <- chat_cli
```

### Interdit

```text
causal_motor -> llm_work
llm_work -> causal_motor
causal_motor -> chat_cli
la_poste -> causal_motor internals
la_poste -> llm_work
entities/nora -> code Python propre
entities/iris -> copie du moteur
```

Le LLM reste un codec externe au moteur causal.

---

## 8. Frontière moteur causal / La Poste

Le code actuel donne à `NEngine` un `MessageRouter` et lui fait vérifier directement la preuve de routage. La cible finale doit inverser cette dépendance :

1. `la_poste` vérifie l’enveloppe et son ACL ;
2. `MessageScheduler` confirme que l’entité est destinataire ;
3. le scheduler remet au moteur un objet de stimulus déjà validé ;
4. `CausalEngine` traite le stimulus sans connaître SQLite du routeur.

Pendant la migration, cette séparation peut être faite après le déplacement physique des modules, dans un commit distinct, afin de ne pas mélanger renommage et changement d’API.

Critère : aucun import de `la_poste.router.MessageRouter` ne doit rester dans `causal_motor` à la fin de la migration.

---

## 9. Frontière moteur causal / LLM

Le moteur causal peut :

- créer un job `decode_message` ;
- créer un job `encode_message` ;
- valider/appliquer une réponse de codec ;
- décider de parler ou de se taire.

Le moteur causal ne peut pas :

- appeler Ollama ;
- choisir le modèle LLM ;
- connaître l’URL Ollama ;
- connaître le polling du worker ;
- formuler lui-même via Qwen ;
- laisser le LLM décider de l’action, du destinataire ou du silence.

`llm_work` ne peut pas :

- lire/modifier la DB d’état d’une entité ;
- décider qu’une entité doit répondre ;
- écrire directement dans `la_poste` ;
- modifier un état causal.

---


### 9.1 Objet runtime par entité

`ProjectRuntime` ne doit pas considérer une entité active comme un simple `CausalEngine` doté de services cachés. Il construit un objet d’orchestration explicite :

```text
EntityRuntime
├── entity_config
├── engine: CausalEngine
├── codec_bridge: CodecBridge
└── transport registration: La Poste
```

`CausalEngine` ne possède donc ni `MessageRouter`, ni client Ollama, ni chemins de mailbox. Il possède uniquement la logique causale et l’accès à son stockage persistant.

## 10. Suppression des chaînes Nora/Horizon codées en dur

Les occurrences structurelles suivantes doivent être corrigées :

- defaults `subject_id="nora"`, `display_name="Nora"`, `human_id="horizon"` dans `Config`, `ActionBus`, `DecoderPolicy`, `MemoryPolicy`, `DecisionEngine`, `ProjectNRuntime` ;
- `n_protocol.semantic_frame` : `{"nora", "assistant"}` pour `self_reference` ;
- `communicative_payload` : stop-word `nora`, détection `horizon`/`nora` ;
- `storage.recent_communicative_decisions` : fallback `actor_id="horizon"` ;
- `mailbox.synthetic_reply` : fallbacks Nora/Horizon et textes simulés ;
- `n_llm_engine.config.default_sources()` : source Nora créée implicitement ;
- `n_llm_engine.prompts` : remplacement global `.replace("Nora", agent_name).replace("Horizon", counterparty_name)` ;
- `chat.py` : sélection `nora` comme agent par défaut et prompt `Horizon >` ;
- `cli.py` : `--actor horizon`, démo Nora, sélection Nora implicite ;
- `migration.py` : migration v0.1 spécifiquement Nora, qui doit devenir un outil legacy clairement nommé ;
- noms/docstrings `NEngine`, `NoraEngine`, `NoraInterpreter`, `ProjectNRuntime`.

Les prompts doivent utiliser des placeholders explicites (`{entity_name}`, `{counterparty_name}`) plutôt qu’un `replace()` global qui peut remplacer un mot inattendu dans un exemple ou une donnée.

---

## 11. Identifiants persistants : ce qu’il ne faut pas renommer pendant la première migration

Pour éviter une migration sémantique cachée, conserver initialement :

- `subject_id = "nora"` dans la DB ;
- `model_id = "projet-n.nora.core"` dans `model.json` et metadata ;
- `model.version = "0.2.0"` ;
- `SCHEMA_VERSION = "3"` ;
- `PROTOCOL_VERSION = "3.4"` ;
- les `job_id`, `message_id`, `event_id`, `memory_id` existants ;
- le contenu historique des événements et jobs, même s’il contient les anciens noms `Projet N`/`NEngine`.

L’historique ne doit jamais être réécrit pour « faire propre ». Un ancien événement doit rester une trace fidèle de ce qui s’est réellement passé.

`interpreter_id="projet-n.nora.interpreter"` peut également être conservé durant la phase de compatibilité. Son remplacement par un identifiant générique doit se faire uniquement lorsqu’aucun job LLM n’est ouvert, dans un commit/protocole dédié.

---

## 12. Migration des bases et fichiers runtime

### Conditions préalables obligatoires

Avant déplacement :

- arrêter chat, runtime et worker ;
- vérifier qu’aucune instance n’a de `llm_jobs` en état `pending` ou `exported` ;
- vérifier qu’aucun message sortant n’est en attente de routage si l’on veut une migration strictement quiescente ;
- exécuter `integrity-check` sur la DB Nora et le routeur ;
- créer une sauvegarde avec l’API SQLite `backup_to`, pas une copie à chaud du seul fichier `.db` ;
- conserver le ZIP v0.8.4 original intact.

### DB Nora

Destination : `entities/nora/data/entity.db`.

Après copie via SQLite backup :

- `PRAGMA integrity_check` doit retourner `ok` ;
- `PRAGMA foreign_key_check` doit être vide ;
- metadata `subject_id` doit valoir `nora` ;
- metadata `model_id` doit rester identique à l’ancien ;
- metadata `model_version` doit rester identique ;
- `state_revision` doit être identique ;
- nombre de lignes dans chaque table persistante doit être identique.

### DB routeur

Destination : `runtime/la_poste/router.db`.

Même procédure de backup et d’intégrité.

### Mailboxes

Si toutes les files sont vides : recréer la nouvelle arborescence et laisser `CodecBridge` générer un nouveau `.codec_secret`.

Si des fichiers de mailbox doivent être conservés : déplacer **ensemble** `.codec_secret`, `outgoing`, `incoming`, `processed`, puis vérifier les signatures avec le même secret avant toute reprise.

La stratégie recommandée est de migrer à quiescence, files vides.

---

## 13. Versioning indépendant

Supprimer le mécanisme actuel :

```text
projet_n.__version__ == n_llm_engine.__version__ == n_protocol.version.__version__ == 0.8.4
```

Créer un `version.py` dans chaque composant versionné.

Exemple structurel :

```python
# src/causal_motor/version.py
__version__ = "0.x.y"
```

```python
# src/la_poste/version.py
__version__ = "0.a.b"
```

```python
# src/llm_work/version.py
__version__ = "0.c.d"
```

Ne pas remplir ces exemples avec des numéros arbitraires lors de la migration : les versions initiales doivent être décidées explicitement selon la maturité réelle de chaque composant.

Le `MANIFEST.json` racine contient une matrice de versions, pas une version globale de Nora.

---

## 14. Changelogs

Conserver `CHANGELOG.md` actuel comme `docs/LEGACY_PROJECT_N_CHANGELOG.md`, sans réécriture.

Créer ensuite :

```text
docs/changelog/
├── causal_motor.md
├── la_poste.md
├── llm_work.md
├── codec_protocol.md
├── project_runtime.md
└── chat_cli.md
```

Les entrées futures sont ajoutées au changelog du composant concerné uniquement.

---

## 15. Chat privé / communauté

Ne pas créer deux implémentations `chat_prive` et `chat_commu`.

La différence est un **canal de transport**, pas une logique d’interface différente.

`chat_cli` conserve :

- `/private <entity>` ;
- `/community` ;
- `/where` ;
- `/help` ;
- `/quit`.

Le prompt humain est construit depuis `principal_id` et `display_name` du registre, pas depuis la chaîne `Horizon`.

Un launcher séparé « privé Nora » peut exister, mais il ne fait qu’appeler `chat_cli` avec un canal initial ; il ne contient aucune logique propre.

---

## 16. `project_schema` et absence de duplication de configuration

Le registre des entités doit avoir une seule source de vérité : `project.json`.

`llm_work` ne doit pas maintenir à la main une seconde liste de sources différente.

`project_schema` fournit une lecture/validation neutre de `project.json` et `entity.json`. Il ne contient ni cognition, ni transport, ni appels LLM.

Le worker LLM utilise ce schéma pour découvrir les entités actives et construire ses sources.

---

## 17. `scaffold` / initialisation

L’initialisation générique de Projet C ne doit plus signifier « créer Nora ».

Comportement cible :

- `project-c init` initialise les ressources partagées et les entités déjà déclarées dans `project.json` ;
- `project-c entity-init nora` initialise explicitement l’entité Nora si sa config et sa genèse existent ;
- aucune genèse par défaut n’est fabriquée pour un nouvel `entity_id` ;
- créer Iris nécessite d’abord `entities/iris/entity.json` + `entities/iris/genesis.json` valides.

---

## 18. Tests à conserver et à reclasser

Chaque ancien test doit soit être porté, soit être déclaré explicitement obsolète avec justification. Aucun test ne doit disparaître uniquement parce que son import a changé.

Répartition :

- état/dynamique/mémoire/décision/intention → `tests/causal_motor` ;
- protocole paramétrique/guards → `tests/codec_protocol` ;
- worker Ollama/mock/schema → `tests/llm_work` ;
- router/ACL/idempotence/hop budget → `tests/la_poste` ;
- project registry/multi-entités/pump → `tests/project_runtime` ;
- terminal → `tests/chat_cli` ;
- scénarios Nora+Iris de bout en bout → `tests/integration`.

Le test actuel prouvant que Nora et Iris sont deux instances du même `NEngine` doit devenir :

```text
Nora et Iris sont deux instances de CausalEngine,
avec deux EntityStore distincts,
le même fingerprint de modèle commun,
et aucune copie de code propre à l’entité.
```

---

## 19. Nouveaux tests d’architecture obligatoires

Ajouter des tests qui échouent si :

- `causal_motor` contient une valeur par défaut `nora`/`Nora`/`horizon` dans une API publique ;
- `llm_work` importe `causal_motor` ;
- `causal_motor` importe `llm_work` ou `chat_cli` ;
- deux entités partagent la même DB ;
- deux entités partagent une mailbox ;
- une config d’entité référence une DB appartenant à un autre `subject_id` ;
- le registre déclare `entity_id=iris` mais le fichier déclare `entity_id=nora` ;
- un `entity_id` est dupliqué ;
- une interface utilise un `principal_id` inexistant ;
- une entité utilise un `primary_contact_id` inexistant ;
- `llm_work` découvre une source inactive ;
- Nora reçoit un message privé destiné à Iris ;
- un message communauté expose une mémoire privée ;
- une migration de chemin modifie le vecteur d’état latent ;
- une migration de chemin modifie le nombre d’événements/mémoires/objectifs ;
- le worker peut accepter une réponse signée avec le secret d’une autre entité.

---

## 20. Ordre exact des travaux

1. **Geler la référence.** Sauvegarder le ZIP, créer une branche/tag legacy, exécuter la suite de tests et archiver le résultat.
2. **Créer l’arborescence Projet C à côté de l’ancienne.** Ne rien supprimer.
3. **Introduire `project_schema`.** Lire le nouveau `project.json` et `entity.json` sans encore déplacer le moteur.
4. **Déplacer/renommer `n_protocol` vers `codec_protocol`.** Ajouter temporairement des imports de compatibilité si nécessaire. `PROTOCOL_VERSION` reste 3.4.
5. **Déplacer `n_llm_engine` vers `llm_work`.** Aucun changement de comportement Ollama à ce stade.
6. **Extraire `messaging.py` et `MessageScheduler` vers `la_poste`.** Conserver exactement les ACL, route proofs, retry ledger et hop budget.
7. **Déplacer les modules causaux vers `causal_motor`.** Renommer `NEngine` en `CausalEngine`; garder un alias temporaire uniquement pour les tests legacy. Le moteur ne doit plus posséder de mailbox filesystem.
8. **Scinder la grosse `Config`.** Introduire `EntityConfig`, `CausalMotorConfig`, `LaPosteConfig`, `LLMWorkConfig`, `ChatConfig`.
9. **Créer `project_runtime`.** Déplacer l’orchestration multi-entité hors du moteur causal et y placer `CodecBridge`, qui relie les jobs persistés de chaque entité aux mailboxes filesystem.
10. **Déplacer le chat vers `chat_cli`.** Supprimer la sélection Nora/Horizon codée en dur.
11. **Déplacer les ressources partagées.** Modèle, historique, capacités, contrats. Ne modifier aucun identifiant/version interne.
12. **Déplacer la genèse Nora vers `entities/nora`.** Supprimer seulement ensuite la copie packagée de genèse.
13. **Migrer la DB Nora et le routeur avec SQLite backup.** Vérifier les invariants avant de démarrer le nouveau runtime.
14. **Migrer/recréer les mailboxes à quiescence.** Vérifier l’isolation et le secret.
15. **Supprimer les defaults structurels Nora/Horizon.** Faire cette étape après que tous les chemins/imports fonctionnent, pour isoler les régressions.
16. **Séparer `human_id` en principal d’interface, contact principal et membership de canal.** Ajouter les tests correspondants.
17. **Découpler `CausalEngine` du `MessageRouter`.** Le routeur valide, le moteur reçoit un stimulus validé.
18. **Séparer le versioning des composants.** Supprimer la source de version unique 0.8.4.
19. **Porter et reclasser tous les tests.** Aucun test legacy supprimé sans équivalent ou justification.
20. **Exécuter la suite complète.** Les 125 tests + 4 sous-tests doivent avoir des équivalents réussis, plus les nouveaux tests d’architecture.
21. **Faire un test réel Nora.** Comparer plusieurs conversations de référence avant/après sur une copie de la DB, sans toucher à l’originale.
22. **Seulement après validation : supprimer les paquets legacy `projet_n`, `n_protocol`, `n_llm_engine` et les alias.**

---

## 21. Critères de validation finale

La migration architecturale est terminée uniquement si les affirmations suivantes sont toutes vraies :

- un seul dossier de code contient le moteur causal ;
- Nora et Iris n’ont aucun moteur copié dans leurs dossiers ;
- une mise à jour de `causal_motor` modifie le code une seule fois ;
- chaque entité garde sa DB propre ;
- le modèle mathématique est partagé ;
- les genèses sont propres aux entités ;
- La Poste est partagée et ne pense pas ;
- le worker LLM est partagé et ne décide pas ;
- le chat est une interface, pas un organe du moteur ;
- private/community sont des canaux, pas des forks de code ;
- Nora/Iris n’ont pas de numéro de version logicielle ;
- les versions des composants sont indépendantes ;
- `PROTOCOL_VERSION`, `model.version`, `SCHEMA_VERSION` et `genesis_version` restent des axes distincts ;
- aucun default caché `nora`/`Nora`/`horizon` ne décide de l’identité dans le code générique ;
- aucune donnée historique Nora n’a été réinitialisée ou réécrite ;
- l’état latent avant/après migration de chemin est identique ;
- les tests de confidentialité/idempotence/hardening continuent de passer ;
- le worker ne peut pas croiser les mailboxes de deux entités ;
- un projet avec Nora seule fonctionne ;
- un projet avec Nora + Iris fonctionne avec le même moteur commun ;
- désactiver Iris dans `project.json` suffit à la retirer du runtime sans toucher au code ;
- changer le modèle Ollama dans `llm_work` ne nécessite aucune modification de Nora ou du moteur causal ;
- changer l’interface de chat ne nécessite aucune modification de l’état de Nora ;
- changer `causal_motor` ne nécessite aucune copie manuelle dans les dossiers d’entité.

---

## 22. Ce qui est explicitement hors de cette migration

Ne pas profiter de ce refactor pour :

- modifier les 81 variables ;
- changer leurs coefficients ou demi-vies ;
- passer Qwen 8B à 12B ;
- ajouter la vision, l’audio ou le Web ;
- ajouter un resource manager autonome ;
- réécrire la mémoire ;
- transformer le stockage en plusieurs microservices ;
- changer les vecteurs 101D/34D ;
- changer le protocole 3.4 ;
- renommer le `model_id` historique ;
- créer la vraie Iris par clonage ;
- passer immédiatement à un processus OS par entité.

Ces travaux pourront suivre une fois l’architecture Project C stabilisée. Mélanger ces évolutions avec le déplacement structurel rendrait toute régression impossible à attribuer proprement.

---

## 23. Conclusion opérationnelle

La v0.8.4 contient déjà la bonne idée fondamentale : `NEngine` est générique et les tests démontrent deux instances Nora/Iris avec deux DB distinctes et un routeur partagé. La migration Projet C doit donc **formaliser ce qui existe déjà**, retirer les hypothèses historiques Nora/Horizon, séparer les responsabilités et rendre les versions indépendantes, sans jeter le noyau fonctionnel.

Le point le plus important est : **un moteur causal commun, une instance runtime par entité, un état persistant par entité, zéro copie de moteur.**
