# Validation de livraison — Projet C v0.1.0

## 1. Objet

Ce document fige la validation de **Projet C v0.1.0**, migration architecturale de **Projet N / Nora v0.8.4**.

La livraison a pour objectif de conserver le socle fonctionnel de v0.8.4 tout en séparant réellement :

- le moteur causal commun (`causal_motor`) ;
- le transport (`la_poste`) ;
- le protocole de codec (`codec_protocol`) ;
- le worker LLM (`llm_work`) ;
- l'orchestration multi-entités (`project_runtime`) ;
- le registre/configuration (`project_schema`) ;
- l'interface terminal (`chat_cli`) ;
- les données propres aux entités (`entities/<id>/`).

Cette validation ne prétend pas valider un nouveau comportement cognitif. Elle vérifie au contraire que le refactor architectural préserve les garanties de v0.8.4 et ajoute les frontières multi-entités prévues.

## 2. Référence source

Archive source utilisée :

- fichier : `Projet-N-Nora-v0.8.4(1).zip` ;
- SHA-256 : `2ae5ae50cb8373e98f032fce4306a5c55d0c526844b49656f844fc5590c40d11`.

La copie extraite de référence utilisée pour les tests se trouve hors de la distribution Projet C. Aucun fichier de Projet N n'est requis au runtime de Projet C.

## 3. Environnement de validation

Validation effectuée le 30 août 2026 dans l'environnement de construction fourni :

- Python : `3.13.5` ;
- pytest : `9.0.2` ;
- plateforme de validation : Linux x86_64 ;
- version minimale déclarée par Projet C : Python `>= 3.11`.

La validation fonctionnelle n'exige pas de connexion réseau ni d'instance Ollama active : les tests d'intégration du codec utilisent un codec déterministe de test lorsque l'objectif est de vérifier les frontières du runtime. Le backend réel reste configuré sur `qwen3:8b` dans `config/llm_work.json`.

## 4. Versions figées

### Distribution et composants

| Élément | Version |
|---|---:|
| distribution `project-c` | `0.1.0` |
| `causal_motor` | `0.1.0` |
| `codec_protocol` | `0.1.0` |
| `la_poste` | `0.1.0` |
| `llm_work` | `0.1.0` |
| `project_runtime` | `0.1.0` |
| `project_schema` | `0.1.0` |
| `chat_cli` | `0.1.0` |

### Contrats et données persistantes

| Élément | Valeur |
|---|---:|
| protocole de données codec | `3.4` |
| schéma SQLite d'entité | `3` |
| modèle causal | `projet-n.nora.core` |
| version du modèle causal | `0.2.0` |
| genèse Nora | `0.2.0` |

Les identifiants historiques tels que `projet-n.nora.core` sont volontairement conservés. Leur renommage aurait constitué une migration sémantique/persistante distincte et n'appartient pas au refactor v0.1.0.

Nora et Iris ne possèdent aucune version logicielle propre. Les versions portent sur les composants qui exécutent les entités, pas sur les entités persistantes elles-mêmes.

## 5. Vérification préalable de reprise

Avant toute modification de conditionnement final, le dossier de travail existant `/mnt/data/Projet-C-v0.1` a été inspecté.

Les éléments attendus étaient présents :

- `src/causal_motor/` ;
- `src/codec_protocol/` ;
- `src/la_poste/` ;
- `src/llm_work/` ;
- `src/project_runtime/` ;
- `src/project_schema/` ;
- `src/chat_cli/` ;
- `entities/nora/entity.json` ;
- `entities/nora/genesis.json` ;
- `entities/iris/README.md` sans fausse genèse Iris de production ;
- `shared/` ;
- `config/` ;
- `tests/` ;
- `tools/migrations/project_n_084_to_project_c.py` ;
- `project.json` ;
- `pyproject.toml`.

La suite Projet C a ensuite été relancée **avant toute modification du dépôt**, avec le cache pytest désactivé et la génération de bytecode désactivée :

```text
149 passed, 4 subtests passed in 4.46s
```

Cette vérification confirme que l'état annoncé à la fin de la migration architecturale existait réellement sur disque et n'a pas été reconstruit pour cette phase de packaging.

## 6. Régression Projet N v0.8.4

La suite originale de l'extraction Projet N v0.8.4 a été relancée séparément :

```text
125 passed, 4 subtests passed in 3.98s
```

Ces tests constituent la référence historique du socle v0.8.4.

Les tests ont été reclassés dans Projet C par domaine afin d'éviter de conserver une arborescence `legacy_test_*` comme architecture de test permanente. Les assertions comportementales historiques sont conservées ; les assertions qui imposaient une version globale unique ont été remplacées par les exigences de versioning indépendant définies pour Projet C.

## 7. Équivalence comportementale v0.8.4 / Projet C

Le fichier `tests/fixtures/v084_reference_conversation.json` contient **5 tours de conversation** issus de la référence v0.8.4.

Le test :

```text
tests/integration/test_v084_behavioral_equivalence.py
```

rejoue ces cinq tours à travers les frontières réelles de Projet C :

```text
principal
  -> La Poste
  -> ProjectRuntime
  -> EntityRuntime(Nora)
  -> CausalEngine
  -> CodecBridge
  -> codec déterministe de test
  -> CodecBridge
  -> CausalEngine
  -> La Poste
```

Le codec déterministe remplace uniquement l'appel externe à Ollama. Il ne court-circuite ni La Poste, ni `ProjectRuntime`, ni `EntityRuntime`, ni `CodecBridge`, ni le stockage du moteur causal.

Pour chacun des cinq tours, les champs normalisés suivants doivent être exactement égaux à la référence v0.8.4 :

- texte produit ;
- type d'intention ;
- acte de parole ;
- sujet ;
- sources sélectionnées ;
- relation au tour précédent ;
- identifiants de propositions ;
- clés de `answer_basis`.

L'assertion finale est une égalité stricte de la liste observée avec la référence enregistrée.

## 8. Garanties architecturales supplémentaires

La suite Projet C ajoute des tests qui n'existaient pas dans la v0.8.4 monolithique.

### 8.1 Moteur causal commun

Le runtime de test crée Nora et Iris comme deux entités distinctes et vérifie que :

- les deux utilisent la même classe `CausalEngine` ;
- leurs bases SQLite sont différentes ;
- leurs `CodecBridge` sont différents ;
- leur fingerprint de modèle causal est identique lorsque le même modèle partagé est utilisé.

Il n'existe donc pas une copie du moteur par entité.

### 8.2 Isolation du transport

Les tests vérifient que :

- un message privé destiné à Iris ne crée aucun job cognitif pour Nora ;
- un message communauté est livré indépendamment à chaque entité membre ;
- la sélection des destinataires est effectuée avant la cognition.

### 8.3 Frontières d'import

Analyse AST automatique dans les tests :

- `causal_motor` ne peut pas importer `la_poste`, `llm_work`, `project_runtime` ou `chat_cli` ;
- `la_poste` ne peut pas importer `causal_motor`, `llm_work`, `project_runtime` ou `chat_cli` ;
- `llm_work` ne peut pas importer `causal_motor`.

Ces tests empêchent une réintroduction silencieuse du couplage que la migration devait supprimer.

### 8.4 Entités comme données

Les tests imposent :

- aucun fichier Python sous `entities/` ;
- refus de deux entités partageant la même DB ;
- refus d'une incohérence entre l'identifiant déclaré dans `project.json` et celui de `entity.json` ;
- aucune `entities/iris/entity.json` ou `entities/iris/genesis.json` de production construite en copiant Nora.

Iris n'existe donc pas artificiellement dans la livraison v0.1.0. Seule une entité de test synthétique est créée lorsque les tests multi-entités en ont besoin.

### 8.5 Activation/désactivation déclarative

Une entité marquée inactive dans `project.json` doit disparaître simultanément :

- du runtime actif ;
- des sources du worker LLM ;
- du canal communauté actif ;

sans modification de code.

### 8.6 Identités génériques

Les valeurs `nora` et `horizon` ne peuvent pas être des valeurs par défaut publiques du moteur causal générique. Le runtime distingue explicitement notamment :

- `entity_id` ;
- `principal_id` ;
- `primary_contact_id` ;
- `actor_id` ;
- appartenance aux canaux.

## 9. CodecBridge et atomicité

La DB d'entité reste monolithique en v0.1.0 afin de conserver les transactions historiques de v0.8.4 autour de l'état, des événements, de l'outbox et des jobs codec.

En revanche, la responsabilité de transporter les jobs entre la DB et les mailboxes filesystem appartient à `project_runtime.CodecBridge`, et non à `CausalEngine`.

Les tests couvrent un cycle complet à deux étapes :

1. stimulus entrant ;
2. export du job de décodage ;
3. import de la réponse de décodage ;
4. création/export du job d'encodage ;
5. import de la réponse d'encodage ;
6. création de l'outbox ;
7. routage par La Poste.

La signature de mailbox est également isolée par entité ; une réponse signée avec le secret d'une autre entité est refusée.

## 10. Migration SQLite v0.8.4 -> v0.1.0

Le script :

```text
tools/migrations/project_n_084_to_project_c.py
```

utilise l'API SQLite de backup au lieu d'une copie brute du fichier DB.

Le test `tests/integration/test_path_migration.py` construit une DB v0.8.4 synthétique contenant un événement, une mémoire et une modification d'état, puis vérifie l'égalité exacte avant/après de :

- toutes les métadonnées ;
- toutes les valeurs latentes ordonnées ;
- nombre d'événements ;
- nombre de mémoires ;
- nombre d'objectifs.

Le test vérifie en plus que :

```text
subject_id = nora
model_id = projet-n.nora.core
```

sont préservés.

## 11. Contenu persistant distribué

La distribution ne fournit aucune DB Nora préinitialisée et aucun secret runtime.

Elle fournit uniquement les placeholders `.gitkeep` nécessaires à l'arborescence :

- `entities/nora/data/.gitkeep` ;
- `runtime/la_poste/.gitkeep` ;
- `runtime/llm_work/nora/{incoming,outgoing,processed}/.gitkeep`.

Les DB, WAL, secrets de mailbox et messages runtime sont générés localement et sont exclus du manifeste de distribution.

## 12. Manifeste d'intégrité

`MANIFEST.json` contient :

- la version de distribution ;
- les versions des sept composants ;
- les versions du protocole, du schéma SQLite, du modèle causal et de la genèse ;
- la liste des entités déclarées ;
- l'inventaire des fichiers distribuables ;
- la taille de chaque fichier ;
- le SHA-256 de chaque fichier.

`MANIFEST.json` ne peut pas contenir son propre hash sans créer une auto-référence circulaire ; il s'exclut donc explicitement de la liste hachée.

Les caches, bytecodes et données runtime générées sont également exclus.

## 13. Limites de cette validation

Cette livraison valide le **refactor architectural** et la préservation du socle v0.8.4. Elle ne constitue pas :

- une validation scientifique d'une conscience subjective ;
- une nouvelle version du modèle mathématique causal ;
- une validation de performance sur GPU ;
- un benchmark de Qwen ;
- une validation réseau ou multi-machine ;
- une genèse de production pour Iris ;
- une migration des identifiants historiques `projet-n.*` ;
- une garantie de fonctionnement d'Ollama lorsqu'Ollama ou le modèle configuré ne sont pas installés.

Ces sujets sont volontairement hors périmètre de Projet C v0.1.0.

## 14. Critère de livraison

Projet C v0.1.0 est considéré livrable uniquement si, après nettoyage des artefacts reproductibles :

1. la suite Projet C complète repasse sans échec ;
2. le test d'équivalence comportementale repasse ;
3. les tests de frontières architecturales repassent ;
4. le test de migration SQLite repasse ;
5. les commandes CLI de base peuvent être importées/exécutées sans modifier le dépôt source ;
6. `MANIFEST.json` est régénéré sur l'arborescence finale ;
7. chaque hash du manifeste est vérifié ;
8. l'archive `Projet-C-v0.1.0.zip` est construite à partir de cette arborescence ;
9. le contenu de l'archive est contrôlé après création.

Les résultats de ces contrôles finaux sont ceux utilisés pour remettre l'archive à l'utilisateur.

## 15. Résultats de validation finale

Après le nettoyage des caches et avant la création de l'archive, les contrôles suivants ont été exécutés sur l'arborescence finale.

### 15.1 Suite complète Projet C

Commande exécutée avec génération de bytecode désactivée et cache pytest désactivé :

```text
python -m pytest -q -p no:cacheprovider
```

Résultat :

```text
149 passed, 4 subtests passed in 4.69s
```

### 15.2 Équivalence comportementale dédiée

```text
python -m pytest -q -p no:cacheprovider tests/integration/test_v084_behavioral_equivalence.py
```

Résultat :

```text
1 passed in 0.28s
```

### 15.3 Frontières architecturales et transport multi-entités

```text
python -m pytest -q -p no:cacheprovider \
  tests/project_runtime/test_architecture.py \
  tests/la_poste/test_router.py \
  tests/integration/test_messaging_multi_entity.py
```

Résultat :

```text
28 passed in 0.62s
```

### 15.4 Migration SQLite

```text
python -m pytest -q -p no:cacheprovider tests/integration/test_path_migration.py
```

Résultat :

```text
1 passed in 0.12s
```

### 15.5 Smoke test de packaging et des CLI

Le dépôt a été copié vers un répertoire temporaire séparé de la livraison. Le package a été construit/installé dans un préfixe temporaire avec le backend `setuptools` du Python principal.

La construction a produit une wheel `project_c-0.1.0-py3-none-any.whl` et les trois scripts attendus :

```text
project-c
project-c-chat
project-c-llm
```

Les commandes suivantes ont ensuite réussi sur cette copie :

```text
project-c --project project.json init
project-c --project project.json status
project-c-llm --config config/llm_work.json show-config
project-c-chat --help
```

`project-c init` a initialisé uniquement `nora`.

`project-c status` a confirmé notamment :

```text
subject_id = nora
model.id = projet-n.nora.core
model.version = 0.2.0
model.variables = 81
state_revision = 0
primary_contact_id = horizon
```

`project-c-llm show-config` a confirmé :

```text
model = qwen3:8b
sources = 1
source_ids = [nora]
```

Le premier essai dans une venv totalement isolée de l'environnement de validation n'a pas pu importer `setuptools.build_meta`, car cette image système fournit à ses venv un paquet `setuptools` système incomplet. Ce défaut appartient à l'environnement de validation : le Python principal dispose bien de `setuptools 82.0.1`, et la construction depuis la copie temporaire avec ce backend a réussi. Aucun changement du code Projet C n'a été nécessaire pour obtenir la wheel ou les entry points.

### 15.6 Propreté de la distribution après validation

Après les tests finaux :

```text
cache/build directories = 0
*.pyc / *.pyo = 0
generated runtime/entity data files = 0
```

Les tests finaux ont été lancés avec `PYTHONDONTWRITEBYTECODE=1` et sans cache provider pytest ; ils n'ont donc pas réintroduit les artefacts nettoyés.

## 16. Conclusion de validation

Au moment de la création du manifeste final et de l'archive :

- la référence Projet N v0.8.4 passe `125 tests + 4 sous-tests` ;
- Projet C v0.1.0 passe `149 tests + 4 sous-tests` ;
- la conversation de référence v0.8.4 est équivalente sur 5 tours via les frontières Projet C ;
- les frontières multi-entités et d'import sont testées ;
- la migration SQLite préserve l'état contrôlé ;
- le package Python se construit ;
- les trois entry points sont produits ;
- l'arborescence de livraison est exempte de caches, bytecodes, DB et secrets générés.

Sous ces critères, **Projet C v0.1.0 est validé pour conditionnement en archive de livraison**.
