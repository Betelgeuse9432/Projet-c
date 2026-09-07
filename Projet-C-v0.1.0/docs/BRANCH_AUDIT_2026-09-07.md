# Audit des branches Git — 2026-09-07

Cet audit photographie l'état des branches avant consolidation du dépôt Projet C. Aucune branche n'est supprimée à ce stade.

## Principe de consolidation

La branche `behavior/conversation-causality-v1` est la tête cumulative de la lignée fonctionnelle principale. Les branches historiques listées comme ancêtres sont déjà entièrement contenues dans cette lignée et ne doivent pas être refusionnées individuellement.

Deux lignées indépendantes apportaient encore du contenu unique : `fix/causal-dynamics-v0.1` et `infra/campaign-watchdog-telegram-v1`. Leur contenu retenu a été intégré dans `integration/main-consolidation-v1`.

## État et décision par branche

| Branche | Tip observé | Relation / contenu utile | Décision |
|---|---|---|---|
| `main` | `0de8b381` | Ancien état stable, base historique | Conserver jusqu'à l'étape finale de fusion |
| `integration/main-consolidation-v1` | branche créée le 2026-09-07 | Branche unique de consolidation | Branche de travail courante |
| `behavior/conversation-causality-v1` | `8ba55b26` | Tête cumulative de la lignée fonctionnelle principale, +233 commits sur l'ancien `main` | Base de l'intégration, conserver jusqu'à validation finale |
| `behavior/causal-llm` | `96908ab9` | Ancêtre direct de `behavior/conversation-causality-v1` | Historique, candidat à suppression après tag final |
| `chat-ui` | `6d5d490f` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `behavior/causal-speech-agency` | `c1c30f0f` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `architecture/intent-hyperspace-v3` | `05d5b8b4` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `architecture/event-driven-services-v1` | `aebb7cb2` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `behavior/spontaneity-repair-v1` | `545e4d5b` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `behavior/human-expression-layer-v1` | `d7838fe4` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `behavior/causal-language-instruction-v1` | `4d9474e4` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `behavior/causal-language-guidance-v2` | `290305ee` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `behavior/nora-owned-context-v1` | `c74a6b45` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `architecture/llm-work-executor-v1` | `c1ba3c92` | Ancêtre direct de la lignée cumulative | Historique, candidat à suppression après tag final |
| `fix/causal-dynamics-v0.1` | `f1d17172` | Lignée divergente avec correctif moteur unique et test dédié | Correctif intégré sélectivement ; conserver jusqu'aux tests et au tag final |
| `infra/campaign-controller-v1` | `cd781ff2` | Ancêtre direct de la branche watchdog | Redondante après intégration ; candidat à suppression après tag final |
| `infra/campaign-watchdog-telegram-v1` | `7961f4ce` | Contrôleur de campagne, Telegram, config locale et watchdog indépendant | Intégré dans la consolidation, mais **à conserver explicitement pour les tests de campagne du moteur causal** |

## Contenu retenu hors lignée cumulative

### `fix/causal-dynamics-v0.1`

Intégré sélectivement dans la consolidation :

- `src/causal_motor/engine.py` ;
- `src/causal_motor/state_response.py` ;
- `tests/causal_motor/test_causal_dynamics_v3.py`.

Les workflows temporaires `apply-causal-fix.yml` et `causal-tests.yml` ne sont pas retenus. La CI finale sera reconstruite séparément.

### `infra/campaign-watchdog-telegram-v1`

Intégré dans la consolidation :

- package `campaign_controller` ;
- contrôleur de campagne CPU ;
- notifications Telegram ;
- watchdog indépendant ;
- configuration locale non versionnée ;
- tests associés ;
- documentation et worker de smoke test.

Le `pyproject.toml` a été fusionné manuellement afin de préserver toutes les commandes et tous les packages de la lignée fonctionnelle récente.

## Anomalies de dépôt déjà identifiées

Ces points ne sont pas corrigés dans cette étape afin de respecter l'ordre de consolidation :

1. le projet est encore physiquement imbriqué sous `Projet-C-v0.1.0/` ;
2. `Projet-C-v0.1.0.zip` est suivi à la racine du dépôt ;
3. plusieurs artefacts d'exécution `runtime/llm_work/errors/...` sont suivis sur la lignée cumulative ;
4. le `MANIFEST.json` et la documentation de validation correspondent à l'ancien état v0.1 ;
5. une CI existe déjà sur certaines branches mais doit être auditée et remplacée/normalisée lors de l'étape CI prévue.

## Règle de suppression

Aucune branche historique ne sera supprimée avant que :

1. la consolidation soit testée ;
2. le packaging, le manifeste et la documentation soient corrigés ;
3. le dépôt soit réorganisé ;
4. la CI finale passe ;
5. la consolidation soit fusionnée vers `main` ;
6. une nouvelle version soit taggée.

La branche `infra/campaign-watchdog-telegram-v1` reste exclue de la suppression tant qu'elle sert de branche de test pour les campagnes du moteur causal.
