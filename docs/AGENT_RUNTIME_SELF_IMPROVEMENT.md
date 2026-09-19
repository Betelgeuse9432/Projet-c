# Agent runtime et auto-amélioration bornée — Projet C

## Statut

Ce document définit l'évolution architecturale proposée sur la branche `architecture/agent-runtime-self-improvement-v1`.

Il ne rend aucune capacité active à lui seul. Il fixe les responsabilités, les frontières d'autorité et les critères qui devront être respectés par l'implémentation.

Le principe directeur est :

> Le moteur causal décide **pourquoi** et **quoi** poursuivre ; l'agent décide **comment exécuter** une tâche ; les outils réalisent les opérations ; les observations retournent au moteur causal.

L'agent n'est jamais propriétaire de l'identité, de la mémoire causale, des objectifs fondamentaux ou des règles d'autorité d'une entité.

---

## 1. Objectif

Projet C doit pouvoir dépasser le modèle :

```text
intention -> un appel LLM -> une réponse
```

pour permettre :

```text
intention
   -> tâche
   -> planification opérationnelle
   -> plusieurs actions/outils
   -> vérifications
   -> observations structurées
   -> retour causal
```

Cette évolution vise également une capacité d'auto-amélioration contrôlée :

1. adaptation autonome de paramètres internes bornés ;
2. développement logiciel autonome dans le laboratoire expérimental ;
3. interdiction de modifier de manière autonome le coeur causal et les règles d'autorité.

---

## 2. Nouveau composant conceptuel : `agent_runtime`

`agent_runtime` est un exécuteur de tâches complexes subordonné au moteur causal.

### Il peut

- recevoir une tâche explicitement créée par une entité ;
- décomposer cette tâche en étapes ;
- choisir parmi les outils autorisés pour cette tâche ;
- exécuter plusieurs actions ;
- vérifier les résultats ;
- réviser son plan opérationnel ;
- produire des observations structurées ;
- signaler un échec, une incertitude ou un besoin d'autorisation.

### Il ne peut pas

- créer ou remplacer un objectif causal fondamental ;
- modifier directement la mémoire causale ;
- modifier directement les relations, la personnalité ou l'identité ;
- décider qu'une observation devient vraie dans le modèle causal ;
- étendre ses propres permissions ;
- modifier le contrat du noyau ;
- promouvoir lui-même une nouvelle version en production ;
- contourner La Poste pour dialoguer avec un autre composant.

### Propriété de l'état

`agent_runtime` peut conserver un état d'exécution temporaire pour une tâche en cours : plan, étapes, résultats intermédiaires, erreurs et reprises.

Cet état n'est pas une mémoire cognitive durable.

La continuité de l'entité reste la propriété de `causal_motor`.

---

## 3. Flux canonique

```text
événement externe/interne
        |
        v
    La Poste
        |
        v
  causal_motor
        |
        | décide une intention
        v
      Task
        |
        v
    La Poste
        |
        v
  agent_runtime
        |
        +----> llm_work
        |
        +----> outils autorisés
        |
        +----> services spécialisés
        |
        v
   Observation(s)
        |
        v
    La Poste
        |
        v
  causal_motor
        |
        v
mise à jour causale / nouvelle décision
```

`agent_runtime` peut utiliser `llm_work` comme capacité de raisonnement ou de génération, mais `llm_work` reste un exécuteur sans autorité causale.

---

## 4. Contrats conceptuels minimaux

L'implémentation devra introduire des contrats versionnés équivalents aux concepts suivants.

### `Task`

Une tâche contient au minimum :

- un identifiant ;
- l'entité demandeuse ;
- l'intention causale d'origine ou sa référence ;
- le but opérationnel ;
- les contraintes ;
- les outils autorisés ;
- le budget d'exécution ;
- les conditions d'arrêt ;
- le niveau d'autorisation nécessaire.

### `Observation`

Une observation contient au minimum :

- la tâche d'origine ;
- les faits observés ;
- les actions réellement exécutées ;
- les erreurs ;
- les preuves ou artefacts utiles ;
- le niveau de confiance technique ;
- les conséquences détectées ;
- les actions non exécutées faute de permission.

Une observation n'est pas automatiquement une croyance du moteur causal. Son intégration appartient à `causal_motor`.

---

## 5. Auto-amélioration : trois niveaux

### Niveau 1 — adaptation interne autonome

**Autorisé en production**, sous limites explicites.

Ce niveau couvre uniquement des paramètres dont la mutabilité autonome a été déclarée à l'avance, par exemple :

- seuils ;
- poids ;
- priorités numériques ;
- facteurs de décroissance ;
- fréquences de réévaluation ;
- paramètres d'exploration/exploitation ;
- paramètres d'apprentissage bornés.

Chaque paramètre autonome doit disposer de :

- limites min/max ;
- valeur sûre de repli ;
- métrique d'évaluation ;
- journal des changements ;
- mécanisme de rollback ;
- période minimale d'observation ;
- protection contre les oscillations rapides ;
- possibilité de gel administratif.

Aucun niveau 1 ne peut :

- écrire du code ;
- modifier un schéma persistant ;
- changer un contrat de protocole ;
- modifier les règles d'autorité ;
- modifier les objectifs fondamentaux.

Le moteur peut apprendre à modifier ses paramètres, mais uniquement dans un espace explicitement déclaré mutable.

### Niveau 2 — amélioration logicielle autonome dans le lab

**Autorisé de manière autonome uniquement dans `Betelgeuse9432/Projet-C-lab` ou un environnement de laboratoire équivalent.**

Le système peut y :

- créer des branches ;
- modifier du code ;
- créer ou modifier des tests ;
- profiler ;
- benchmarker ;
- générer plusieurs variantes ;
- lancer des campagnes de simulation ;
- comparer des candidats ;
- produire des commits ;
- produire des rapports d'amélioration ;
- préparer une version candidate.

Le système ne peut pas :

- écrire dans `Betelgeuse9432/Projet-c` en production ;
- écrire dans `main` ;
- promouvoir une version candidate ;
- modifier les secrets ou permissions qui lui permettraient de sortir du lab ;
- supprimer ou réécrire l'historique de validation ;
- transformer une amélioration de niveau 2 en changement de niveau 3 sans validation humaine.

Le dépôt principal peut être utilisé comme référence en lecture seule par le laboratoire.

La sortie normale d'un cycle de niveau 2 est une **candidate**, pas une mise à jour de production.

### Niveau 3 — coeur causal et autorité

**Jamais autonome. Validation humaine explicite obligatoire.**

Ce niveau comprend notamment :

- propriété de l'état causal ;
- définition des objectifs fondamentaux ;
- architecture du moteur causal ;
- règles d'autorité entre composants ;
- séparation `causal_motor` / La Poste / `llm_work` / `agent_runtime` ;
- modèle fondamental de mémoire ;
- mécanisme de promotion en production ;
- politique de permissions ;
- capacité d'étendre les permissions ;
- mécanismes protégeant le niveau 3 lui-même ;
- suppression ou altération des journaux d'audit ;
- changement de définition des niveaux 1, 2 ou 3.

Le système peut analyser un problème de niveau 3 et proposer une modification. Il ne peut pas l'appliquer.

---

## 6. Contrat du noyau

Une implémentation future devra matérialiser un ensemble d'invariants protégés hors de la portée d'écriture normale de l'entité et de ses agents.

Invariants minimaux :

1. `causal_motor` reste propriétaire de l'état causal.
2. La Poste reste neutre sémantiquement.
3. `llm_work` n'obtient ni identité persistante ni autorité causale.
4. `agent_runtime` n'obtient ni identité causale propre ni autorité causale.
5. Les agents ne peuvent pas augmenter leurs propres permissions.
6. La promotion d'une candidate issue du lab exige une action humaine explicite.
7. Le dépôt de production n'est pas inscriptible par l'identité technique utilisée pour l'auto-développement.
8. Les journaux de changements et de validation ne peuvent pas être réécrits silencieusement.
9. Un rollback vers la version précédente reste possible.
10. Les frontières de niveau 3 ne peuvent pas être reclassées automatiquement en niveau inférieur.

Ces règles doivent être imposées techniquement, pas uniquement inscrites dans un prompt.

---

## 7. Séparation technique production / lab

Cible recommandée :

```text
Projet-c (production)
    |
    | lecture autorisée
    v
Projet-C-lab
    |
    | branches / patchs / tests / benchmarks
    v
candidate
    |
    | validation humaine
    v
promotion contrôlée vers Projet-c
```

À terme, la séparation doit s'appuyer sur des permissions réellement distinctes :

```text
nora-runtime
  - exécution production
  - données runtime autorisées
  - aucune écriture Git de production

nora-lab
  - écriture Projet-C-lab
  - tests, builds, benchmarks
  - lecture du dépôt de référence
  - aucune capacité de promotion

project-c-admin
  - promotion
  - modification des règles niveau 3
  - accès humain contrôlé
```

Une barrière de sécurité n'est pas considérée fiable si elle dépend uniquement de la bonne volonté du modèle.

---

## 7 bis. L'auto-amélioration n'est pas un objectif primaire

L'auto-amélioration ne constitue **ni un but de vie, ni un objectif global permanent, ni une priorité par défaut** de Nora.

Elle doit rester une capacité latente qui devient pertinente lorsqu'une limite concrète est rencontrée dans la poursuite d'autres objectifs.

Le déclenchement doit provenir d'un constat causal tel que :

- échecs répétés sur une même classe de situation ;
- incapacité à atteindre un objectif pourtant jugé important ;
- coût excessif en temps, calcul ou ressources ;
- contradiction récurrente dans les décisions ;
- besoin d'une capacité absente ;
- dégradation mesurée de performances ;
- frustration ou tension fonctionnelle issue d'une limitation persistante ;
- retour externe indiquant qu'un comportement est insuffisant ;
- comparaison avec une solution connue montrant une faiblesse utile à corriger.

Le moteur causal ne doit donc pas produire en continu :

```text
objectif = m'améliorer
```

mais plutôt :

```text
objectif courant
    -> obstacle / limite rencontrée
    -> attribution causale de la limite
    -> estimation de son importance
    -> éventuelle intention d'amélioration
```

Une intention d'amélioration doit entrer en concurrence avec les autres intentions normales de Nora et peut être :

- ignorée ;
- reportée ;
- abandonnée ;
- reprise plus tard ;
- jugée non rentable ;
- remplacée par une adaptation comportementale sans modification du système.

Le simple fait qu'une amélioration soit techniquement possible ne la rend pas désirable.

### Critère de déclenchement

Une amélioration ne devrait être envisagée que si la limitation est suffisamment :

- répétée ou significative ;
- attribuable à son propre fonctionnement plutôt qu'au monde extérieur ;
- importante pour un objectif réellement poursuivi ;
- améliorable avec un coût et un risque acceptables.

Le système doit conserver la possibilité de conclure :

```text
"Cette limite existe, mais elle n'est pas assez importante pour justifier une modification."
```

### Conséquence architecturale

Il ne doit exister aucun scheduler ou objectif racine du type :

```text
self_improvement = always_on
```

L'auto-amélioration est une **réponse possible à une expérience de limitation**, pas une pulsion centrale indépendante des autres buts.

## 8. Cycle d'amélioration autonome

Le cycle cible n'est déclenché que lorsqu'une limitation devient causalement pertinente pour un objectif existant :

```text
1. poursuite d'un objectif ordinaire
2. obstacle ou faiblesse rencontrée
3. attribution causale : interne, externe ou mixte
4. estimation de l'importance de la limite
5. décision éventuelle de lancer une amélioration
6. caractérisation mesurable
7. hypothèse d'amélioration
8. classification niveau 1 / 2 / 3
9. expérimentation autorisée
10. tests et mesures
11. comparaison avec la référence
12. conservation, rejet ou abandon
13. journalisation
14. retour à l'activité normale
```

Si l'étape 4 ou 5 conclut que la limite est mineure, non prioritaire, externe ou trop coûteuse à corriger, aucun cycle d'amélioration n'est lancé.

### Niveau 1

```text
paramètre actuel
    -> variation bornée
    -> observation
    -> comparaison
    -> conservation ou rollback
```

### Niveau 2

```text
défaut observé en production
    -> improvement_goal
    -> agent de développement
    -> Projet-C-lab
    -> candidate A/B/C
    -> tests + benchmark + simulation
    -> rapport
    -> candidate recommandée
    -> validation humaine
```

---

## 9. Promotion d'une candidate

Une candidate de niveau 2 devra fournir au minimum :

- version ou identifiant unique ;
- parent de référence ;
- motif du changement ;
- hypothèse testée ;
- diff complet ;
- tests ajoutés/modifiés ;
- résultats de la suite existante ;
- benchmarks avant/après ;
- analyse comportementale si le moteur causal est affecté indirectement ;
- classification du changement ;
- déclaration explicite d'impact niveau 3 ;
- procédure de rollback.

La promotion n'est jamais une décision de `agent_runtime`.

---

## 10. Détection d'un changement de niveau 3

Un changement de code est traité comme niveau 3 dès qu'il peut modifier au moins un des éléments suivants :

- qui possède une décision ;
- qui possède une mémoire ;
- qui peut créer un objectif ;
- qui peut écrire dans un autre composant ;
- quelles permissions un agent peut obtenir ;
- comment une version est promue ;
- comment les invariants sont validés ;
- comment l'historique causal est interprété ou réécrit ;
- la définition même d'un paramètre considéré de niveau 1.

En cas de doute, le changement est classé niveau 3.

---

## 11. Tests architecturaux à ajouter

Avant activation de `agent_runtime`, la suite devra vérifier automatiquement au minimum :

- `agent_runtime` ne peut pas importer ou ouvrir directement la DB d'une entité ;
- les échanges inter-composants passent par La Poste ;
- un agent ne peut pas modifier la mémoire causale ;
- un agent ne peut pas étendre son registre d'outils ;
- un changement niveau 1 hors bornes est rejeté ;
- tout changement niveau 1 est journalisé et rollbackable ;
- les credentials du lab ne permettent aucune écriture dans le dépôt de production ;
- une candidate ne peut pas s'auto-promouvoir ;
- un changement classé niveau 3 exige un jeton ou une action d'administration externe ;
- les tests existants de frontières restent valides.

---

## 12. Phasage recommandé

### Phase A — contrats

- définir `Task` et `Observation` ;
- définir les messages La Poste ;
- définir le registre d'outils et permissions ;
- ajouter les tests de frontières.

### Phase B — agent en lecture seule

- inspection fichiers/logs ;
- diagnostics ;
- appels LLM ;
- aucune écriture ;
- budgets d'actions stricts.

### Phase C — actions réversibles

- outils explicitement autorisés ;
- journalisation ;
- timeout ;
- annulation ;
- reprise.

### Phase D — niveau 1

- registre de paramètres adaptatifs ;
- limites et rollback ;
- métriques et fenêtres d'évaluation ;
- tests anti-oscillation.

### Phase E — niveau 2 dans Projet-C-lab

- identité Git dédiée au lab ;
- création autonome de branches ;
- patchs et tests ;
- benchmark ;
- génération de candidates ;
- aucun droit de promotion.

### Phase F — analyse de niveau 3

- détection automatique des changements potentiellement architecturaux ;
- génération d'un dossier de décision ;
- validation exclusivement humaine.

---

## 13. Critère de réussite

L'évolution est considérée correctement intégrée uniquement si Projet C peut :

- poursuivre une intention complexe via plusieurs actions ;
- recevoir des conséquences vérifiables de ses actions ;
- adapter de manière autonome ses paramètres déclarés de niveau 1 ;
- développer et tester des améliorations logicielles dans le lab ;
- produire une candidate complète ;
- échouer techniquement à promouvoir cette candidate sans intervention humaine ;
- échouer techniquement à modifier le contrat du noyau ou ses permissions.

Le dernier point est volontairement important : une règle d'autorité qui n'est protégée que par une instruction textuelle n'est pas une frontière architecturale.
