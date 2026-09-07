# Validation de livraison — Projet C v0.2.0

## 1. Objet

Ce document valide la consolidation de **Projet C v0.2.0**.

La v0.2.0 ne remplace pas l'historique de validation v0.1.0. Elle part de cette base et consolide les développements ultérieurs dans une seule lignée destinée à devenir le nouveau `main`.

## 2. Périmètre intégré

La branche d'intégration `integration/main-consolidation-v1` est construite à partir de `behavior/conversation-causality-v1`, identifiée comme tête cumulative de la lignée fonctionnelle principale.

Elle intègre en plus deux lignées indépendantes :

1. `fix/causal-dynamics-v0.1`, repris sélectivement pour le moteur, la réponse d'état et son test dédié ;
2. `infra/campaign-watchdog-telegram-v1`, comprenant le contrôleur de campagnes CPU, la notification Telegram, la configuration locale et le watchdog indépendant.

La photographie détaillée des branches et les décisions de conservation/suppression se trouvent dans `docs/BRANCH_AUDIT_2026-09-07.md`.

## 3. Principales capacités présentes en v0.2.0

- moteur causal commun et persistant ;
- fonctionnement événementiel ;
- espace d'intention v3 ;
- motifs causaux d'initiative autonome ;
- couches de contenu et d'expression ;
- interface terminal et interface web via La Poste ;
- exécuteur LLM séparé ;
- mémoire, contexte et relations persistants ;
- contrôleur générique de campagnes CPU ;
- reprise et vérification de campagnes ;
- notifications Telegram ;
- watchdog indépendant du processus de campagne ;
- configuration locale obligatoire et non versionnée pour les secrets / chemins machine.

## 4. Versions

| Élément | Version |
|---|---:|
| distribution `project-c` | `0.2.0` |
| `causal_motor` | `0.2.0` |
| `codec_protocol` | `0.2.0` |
| `la_poste` | `0.2.0` |
| `llm_work` | `0.2.0` |
| `project_runtime` | `0.2.0` |
| `project_schema` | `0.2.0` |
| `chat_cli` | `0.2.0` |
| `chat_ui` | `0.2.0` |
| `campaign_controller` | `0.2.0` |

Les contrats persistants restent versionnés séparément. Le protocole codec reste `3.4` et le schéma SQLite reste `3`.

## 5. Validation avant réorganisation physique

Une première validation complète a été exécutée sur GitHub Actions le **7 septembre 2026** sur Ubuntu 24.04, CPython 3.11.16 et pytest 9.1.1.

Premier passage après intégration :

```text
1 failed, 241 passed, 4 subtests passed
```

L'unique échec provenait d'un test importé depuis l'ancienne branche de dynamique causale. Ce test supposait que 48 heures d'isolement devaient nécessairement augmenter l'utilité nette de `initiate_contact`.

Cette hypothèse n'est plus l'invariant du modèle actuel : l'initiative autonome décompose désormais plusieurs motifs concurrents (`social`, `loneliness`, `curiosity`, `attachment`, `interest`, `engagement`) et la décision finale peut rester freinée par d'autres pressions.

Le test a donc été réaligné sur l'invariant causal actuel : l'isolement doit augmenter les composantes `social` et `loneliness`, sans imposer artificiellement le vainqueur final de la compétition.

Deuxième passage, run GitHub Actions `34105918837` :

```text
242 passed, 4 subtests passed in 16.90s
```

Ce passage valide l'intégration fonctionnelle avant modification du layout du dépôt.

## 6. MANIFEST

À partir de v0.2.0, `MANIFEST.json` est généré par :

```text
python tools/generate_manifest.py
```

Le générateur :

- calcule les SHA-256 ;
- extrait la version de distribution et les versions de composants ;
- conserve les versions de contrats indépendantes ;
- exclut secrets, fichiers locaux, caches, archives et données runtime générées ;
- permet une vérification déterministe avec `--check`.

Le manifeste final est régénéré **après** la réorganisation physique du dépôt, car le calculer avant le déplacement rendrait ses chemins et hashes immédiatement faux. Une activité merveilleusement inutile que cette procédure évite volontairement.

## 7. Réorganisation et CI finale

La validation finale de v0.2.0 doit encore couvrir, dans cet ordre :

1. déplacement du projet à la racine du dépôt ;
2. suppression des artefacts runtime suivis par erreur ;
3. CI GitHub normalisée ;
4. génération du MANIFEST final ;
5. revalidation complète des tests et du manifeste ;
6. fusion vers `main` ;
7. tag `v0.2.0` ;
8. suppression des branches historiques devenues sans utilité.

La branche `infra/campaign-watchdog-telegram-v1` reste volontairement conservée pour les essais de campagnes du moteur causal.

## 8. Critère de livraison

La v0.2.0 n'est considérée livrée que lorsque la CI finale est verte sur le layout définitif, que le MANIFEST est synchronisé et que le tag `v0.2.0` pointe sur le commit fusionné dans `main`.
