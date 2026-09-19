# Projet C v0.1 — Architecture canonique

## Statut de ce document

Ce document fixe l'architecture de référence de Projet C v0.1.

> **Évolution en cours sur cette branche :** `architecture/agent-runtime-self-improvement-v1` prépare l'introduction d'un `agent_runtime` subordonné au moteur causal et d'une auto-amélioration bornée. Le contrat détaillé est défini dans `docs/AGENT_RUNTIME_SELF_IMPROVEMENT.md`. Cette évolution reste inactive tant que son implémentation et ses tests de frontières ne sont pas validés.

À partir de cette version, une modification interne d'un composant, un changement de langage ou une optimisation n'est **pas** un changement d'architecture tant que les responsabilités, les frontières et les protocoles décrits ici restent inchangés.

Un changement est architectural uniquement s'il déplace une responsabilité entre composants, crée une nouvelle voie de communication directe entre modules, modifie la propriété du contexte ou de la décision causale, ou contourne La Poste.

## Principe fondamental

Projet C est une infrastructure d'entités causales persistantes.

Nora, Iris et les futures entités ne sont pas des applications séparées. Elles sont des états persistants, des configurations, une genèse et une histoire propres exécutés par le même moteur causal générique.

```text
interfaces / événements externes
            |
            v
        La Poste
            |
            v
   runtime de l'entité
            |
            v
      causal_motor
            |
     décision causale
            |
            v
        La Poste
            |
            +------> llm_work
            |
            +------> interfaces
            |
            `------> extensions futures explicitement approuvées
```

**La Poste est l'unique bus inter-modules partagé.**

Un module peut accéder à ses propres ressources internes, mais toute communication entre composants indépendants passe par La Poste. `project_runtime` ne doit pas devenir un bus central parallèle.

## Invariant d'émergence causale de l'instance

Aucun contenu mental propre à une instance ne doit être codé en dur, injecté par configuration ou maintenu comme valeur spéciale parce que l'instance porte un nom donné.

Cela inclut notamment :

- états internes ;
- envies ;
- objectifs ;
- préférences ;
- relations ;
- attachements ;
- croyances ;
- attentes ;
- intentions ;
- valeurs affectives ;
- opinions ;
- traits psychologiques propres à l'instance ;
- décisions ou priorités propres à l'instance.

Le code peut définir **les lois génériques** permettant à ces phénomènes d'exister et d'évoluer. Il ne doit pas définir **leur contenu pour une instance donnée**.

Une instance doit être le résultat cumulatif de son histoire :

```text
événements passés
    -> mémoire / traces persistantes
    -> état causal courant
    -> perceptions et évaluations
    -> envies / objectifs / attentes
    -> intentions
    -> décisions
    -> actions
    -> nouveaux événements
    -> ...
```

Tout contenu futur doit pouvoir être relié, directement ou indirectement, à cette chaîne causale.

### Genèse

La genèse d'une instance ne doit pas constituer une personnalité préfabriquée.

Elle peut fournir des métadonnées non cognitives nécessaires à l'exécution, par exemple un identifiant technique, un nom d'affichage, des chemins de stockage ou des paramètres de runtime.

Si des conditions initiales propres à l'histoire de l'instance sont nécessaires, elles doivent être représentées comme des **événements de genèse** soumis aux mêmes mécanismes causaux que les événements ultérieurs, et non comme des états, relations, traits ou objectifs directement écrits dans la base.

Exemple acceptable :

```text
événement: entity_created
événement: name_assigned("Nora")
événement: introduced_to("Horizon")
```

Le moteur détermine ensuite les conséquences de ces événements selon ses lois génériques.

Exemple interdit :

```text
trust(Horizon) = 0.5
attachment(Horizon) = 0.2
goal = "construire une relation avec Horizon"
curiosity = 0.82
```

Ces valeurs décrivent déjà une instance psychologique et court-circuitent précisément la causalité que Projet C cherche à construire.

### Séparation essentielle

```text
hardcodé : lois du monde causal, contrats, limites techniques
émergent : contenu mental et trajectoire de chaque instance
```

Deux instances soumises à des histoires différentes doivent donc pouvoir diverger profondément tout en utilisant exactement le même code moteur.

## Invariants architecturaux

1. `causal_motor` possède la cognition causale : état, mémoire, contexte, relations, intentions et décisions.
2. La Poste transporte, persiste, route et réveille. Elle ne comprend pas le sens métier du contenu.
3. `llm_work` ne décide rien et n'interprète aucune intention par lui-même. Il exécute les instructions LLM fournies par le moteur causal.
4. `llm_work` ne possède aucune mémoire conversationnelle. Le contexte appartient à l'entité causale.
5. `project_runtime` héberge et supervise ; il ne doit pas devenir une voie de communication fonctionnelle entre modules.
6. Une interface parle uniquement à La Poste. Elle ne dialogue pas directement avec `causal_motor` ni `llm_work`.
7. Les futures capacités externes éventuelles devront utiliser le même modèle de messages via La Poste.
8. Aucun worker supplémentaire n'est implémenté ou autorisé dans Projet C v0.1 en dehors de `llm_work`.

## 1. `causal_motor`

### Responsabilité

`causal_motor` est le moteur causal générique commun à toutes les entités.

Il possède notamment :

- lois causales ;
- état interne ;
- personnalité ;
- mémoire ;
- relations ;
- contexte conversationnel actif ;
- perception causale ;
- intentions ;
- arbitrage et décision ;
- décision de parler ou de garder le silence ;
- auto-perception et éventuelle auto-correction ;
- construction des instructions destinées au LLM ;
- intégration des résultats retournés par les services externes.

Il ne possède pas :

- l'interface utilisateur ;
- le transport réseau ;
- le backend Ollama ;
- le code d'accès à un futur service externe ;
- une dépendance directe vers La Poste, `llm_work` ou une interface.

Le moteur produit des intentions et des jobs. Le runtime transporte ces productions sans reprendre la décision à son compte.

### Contexte conversationnel

Le contexte appartient exclusivement à l'entité.

Une conversation active peut rester continue tant que les écarts entre tours restent sous le seuil configuré. Un long silence coupe le contexte actif mais ne supprime pas l'histoire ni la mémoire.

Le LLM n'est pas chargé de reconstruire cette continuité.

## 2. `entities/<id>/`

Chaque entité possède uniquement ses données propres :

- configuration ;
- genèse ;
- base SQLite ;
- état persistant ;
- historique ;
- mémoire ;
- paramètres propres à l'entité.

Aucun code causal ne doit être copié dans un dossier d'entité.

Une entité est conceptuellement :

```text
causal_motor commun
+ configuration/genèse propres
+ base persistante propre
+ histoire propre
```

## 3. La Poste

### Responsabilité

La Poste est la colonne vertébrale de communication de Projet C.

Elle gère :

- enveloppes immuables ;
- identités réseau ;
- canaux ;
- ACL ;
- routage ;
- persistance ;
- état de livraison ;
- accusés de réception ;
- retry ;
- notification événementielle « toc toc ».

### Règle de durabilité

```text
1. persister
2. notifier
```

L'événement de réveil n'est qu'un signal. Le message persistant est la source de vérité.

Un consommateur peut donc être arrêté puis reprendre ses livraisons en attente à son redémarrage sans polling permanent.

### Neutralité sémantique

La Poste ne doit pas connaître la signification d'un `content_type`.

Elle peut transporter un contenu structuré ou du langage humain, mais elle ne décide jamais comment l'interpréter.

Le format générique de `content_type` est volontairement ouvert afin que de nouveaux protocoles puissent exister plus tard sans ajouter de logique métier dans La Poste.

Cette ouverture **n'implique pas l'existence de workers supplémentaires**.

## 4. `codec_protocol`

`codec_protocol` définit les contrats de données échangés autour du codec linguistique et des jobs LLM.

Sa responsabilité est de fournir :

- versions de protocole ;
- structures transportables ;
- validation ;
- sérialisation ;
- schémas de résultats attendus.

À terme, cette couche doit tendre vers des contrats indépendants du langage, idéalement décrits par des schémas versionnés pouvant générer des bindings Python, Rust ou TypeScript.

Elle ne doit pas contenir la cognition de Nora.

## 5. `llm_work`

### Rôle actuel

`llm_work` est le **seul worker de Projet C v0.1**.

Il est un exécuteur LLM partagé.

Il reçoit via La Poste une instruction déjà construite en amont, contenant notamment :

```text
system
prompt
schema
paramètres de génération
```

Il effectue ensuite uniquement :

```text
recevoir le job
-> appeler le backend LLM
-> récupérer le résultat
-> appliquer les contrôles techniques nécessaires à l'appel
-> retourner le résultat via La Poste
```

`llm_work` ne doit pas :

- lire directement un message humain pour décider comment le décoder ;
- construire lui-même le prompt causal ;
- choisir ce que Nora veut dire ;
- interpréter `current_state`, `desire`, `self_perception` ou toute autre notion métier ;
- lire l'historique de conversation ;
- maintenir un contexte caché ;
- décider de corriger une phrase ;
- décider d'une action ;
- accéder directement à la DB d'une entité pour en extraire du sens.

Le principe est :

> le moteur causal donne l'instruction ; `llm_work` gère le LLM.

## 6. Flux linguistique entrant

```text
Horizon / interface
      |
      | human_language
      v
   La Poste
      |
      v
     Nora
      |
      | Nora construit une instruction de décodage LLM
      v
   La Poste
      |
      v
  llm_work
      |
      v
     LLM
      |
      v
  llm_work
      |
      | résultat structuré
      v
   La Poste
      |
      v
     Nora
      |
      `-> intégration dans son propre contexte causal
```

Le LLM ne reçoit pas l'historique conversationnel pour comprendre le contexte. Il analyse l'énoncé courant selon l'instruction du moteur. Les références implicites sont ensuite résolues par Nora à partir de son propre contexte et de sa mémoire.

## 7. Flux linguistique sortant

```text
Nora
 |
 | état + mémoire + contexte + décision
 v
causal_motor
 |
 | intention résolue
 | instruction LLM complète
 v
La Poste
 |
 v
llm_work
 |
 v
LLM
 |
 v
llm_work
 |
 | résultat linguistique
 v
La Poste
 |
 v
Nora
 |
 | validation/intégration
 v
La Poste
 |
 v
interface
```

La décision et le sens appartiennent à Nora. Le LLM réalise linguistiquement l'instruction reçue.

## 8. `project_runtime`

`project_runtime` est une couche d'hébergement et de supervision.

Il doit tendre vers un rôle limité à :

- chargement des configurations ;
- instanciation des entités ;
- démarrage et arrêt ;
- raccordement technique à La Poste ;
- supervision ;
- health checks ;
- récupération au redémarrage.

Il ne doit pas :

- interpréter le sens des messages ;
- choisir des intentions ;
- constituer un bus parallèle à La Poste ;
- contenir de la logique spécifique à Nora.

## 9. Interfaces

Les interfaces sont des clients de La Poste.

### `chat_ui`

Responsabilité : présentation et interaction utilisateur.

Elle ne possède ni l'état causal, ni la mémoire de Nora, ni la logique LLM.

### `chat_cli`

Même principe que `chat_ui`, dans une interface terminal.

Une interface peut afficher l'historique que La Poste lui autorise à voir mais ne doit pas devenir la mémoire cognitive de l'entité.

## 10. Multi-entités

Il existe une seule implémentation du moteur causal, instanciée pour chaque entité active.

```text
Nora -> CausalEngine + DB Nora
Iris -> CausalEngine + DB Iris
...
```

Les bases, configurations et histoires restent séparées.

La Poste constitue l'espace de communication partagé entre entités et services.

## 11. Porte ouverte aux workers futurs

### Principe

L'architecture laisse volontairement une extension possible vers des services spécialisés.

Exemples purement conceptuels : accès à un outil système, service web, vision, audio, calendrier, capteurs ou autre ressource externe.

**Aucun de ces workers n'est implémenté dans Projet C v0.1.**

**Aucun squelette, route active, processus, configuration ou protocole métier spécifique ne doit être ajouté avant une décision explicite ultérieure.**

Le seul worker existant aujourd'hui est :

```text
llm_work
```

### Contrat qu'un futur worker devra respecter

Si un worker est un jour approuvé, il devra :

1. posséder une identité de service ;
2. recevoir ses demandes uniquement via La Poste ;
3. recevoir une opération déjà décidée par l'entité ;
4. exécuter cette opération sans prendre de décision causale à la place de l'entité ;
5. retourner son résultat via La Poste ;
6. utiliser des contrats versionnés ;
7. ne pas recevoir la totalité de l'état, de la personnalité ou de la mémoire de Nora sauf nécessité explicite et justifiée par le protocole ;
8. pouvoir être remplacé par une autre implémentation tant que le contrat reste identique.

Schéma conceptuel uniquement :

```text
Nora
  |
  | décision d'utiliser un service
  v
La Poste
  |
  v
[worker futur]
  |
  | résultat
  v
La Poste
  |
  v
Nora
```

Ce schéma décrit une **porte architecturale**, pas une fonctionnalité présente.

## 11 bis. Évolution proposée : `agent_runtime`

La branche `architecture/agent-runtime-self-improvement-v1` approuve conceptuellement l'ajout futur d'un worker `agent_runtime`, sous réserve d'implémentation et de validation.

Sa responsabilité est strictement opérationnelle : recevoir une tâche décidée par `causal_motor`, planifier son exécution, utiliser des outils autorisés, vérifier les résultats et retourner des observations via La Poste.

Il ne devient jamais propriétaire de la mémoire, de l'identité, des objectifs fondamentaux ou de la décision causale.

L'auto-amélioration associée n'a aucun statut causal privilégié : une envie de s'améliorer est un objectif ordinaire parmi les autres, soumis aux mêmes mécanismes d'apparition, de priorité, de décroissance, d'abandon et de suppression. Les trois niveaux ci-dessous ne gouvernent que ce que le système est autorisé à modifier lorsqu'un tel objectif est effectivement poursuivi :

1. adaptation interne bornée, autonome en production pour les paramètres explicitement déclarés mutables ;
2. amélioration logicielle autonome uniquement dans `Betelgeuse9432/Projet-C-lab`, sans droit de promotion ;
3. modification du coeur causal, des règles d'autorité ou des mécanismes de promotion : validation humaine obligatoire, jamais autonome.

Les contraintes détaillées, le flux de promotion, la séparation production/lab et les tests requis sont définis dans `docs/AGENT_RUNTIME_SELF_IMPROVEMENT.md`.

## 12. Stratégie de langages

Projet C n'a pas besoin d'être monolingue.

Les frontières passent par des protocoles persistants et versionnés ; un composant peut donc changer de langage sans modifier l'architecture.

| Composant | Implémentation actuelle | Langage/cible privilégiée | Motivation |
|---|---|---|---|
| `causal_motor` | Python 3.11+ | Rust à terme | invariants, ownership, robustesse, déterminisme, performance |
| `entities/<id>` | JSON + SQLite | données, pas de langage applicatif | état et configuration propres aux entités |
| `la_poste` | Python 3.11+ | Rust à terme | service persistant, réseau, concurrence, sûreté |
| `codec_protocol` | Python + contrats JSON | JSON Schema / contrats neutres | interopérabilité entre langages |
| `llm_work` | Python 3.11+ | Python | écosystème IA, Ollama, PyTorch/Transformers éventuels |
| `project_runtime` | Python 3.11+ | Rust possible à terme | supervision robuste et exécutable autonome |
| `chat_ui` | backend Python + web | TypeScript pour l'UI web | navigateur et ergonomie frontend |
| `chat_cli` | Python | Python ou Rust | composant simple, faible enjeu architectural |
| workers futurs | aucun | selon fonction, uniquement après approbation | la technologie dépendra du service concerné |

Ces cibles ne constituent **pas** un plan immédiat de réécriture.

La priorité est d'abord de stabiliser le comportement et les contrats. Une migration de langage doit pouvoir se faire composant par composant derrière les mêmes interfaces.

## 13. Règle de changement architectural

À compter de ce document :

### Changement d'implémentation

Exemples :

```text
la_poste Python -> la_poste Rust
SQLite wrapper A -> SQLite wrapper B
backend Ollama -> autre backend LLM
chat_ui backend Python -> autre serveur
```

Ce ne sont pas des changements d'architecture si les contrats et responsabilités restent identiques.

### Changement architectural

Exemples :

- `llm_work` commence à posséder le contexte de Nora ;
- une interface appelle directement `causal_motor` ;
- un worker lit directement la DB de Nora pour décider à sa place ;
- `project_runtime` devient un bus de communication parallèle ;
- un module contourne La Poste pour parler à un autre module ;
- une responsabilité de mémoire, décision ou intention quitte le moteur causal.

Un tel changement doit être explicite, documenté, justifié et testé comme une évolution architecturale à part entière.

## 14. Résumé canonique

```text
Le moteur causal comprend la situation et décide.
La Poste transporte et réveille.
llm_work exécute les instructions LLM reçues.
Les interfaces affichent et transmettent.
Le runtime héberge et supervise.
Les entités possèdent leurs données et leur histoire.

Aucun worker supplémentaire n'existe pour l'instant.
La Poste conserve seulement la possibilité d'en accueillir plus tard sans être redessinée.
```
