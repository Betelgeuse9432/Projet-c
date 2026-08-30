# Durcissement v0.7.2 — résolution de l'audit v0.7.1

Cette version corrige les défauts reproduits pendant l'audit structurel de la v0.7.1.

| Défaut v0.7.1 | Correction v0.7.2 |
|---|---|
| inbound rejouable | ledger `inbound_deliveries` + transaction exactement-une-fois |
| réponse LLM non atomique | `llm_applications` UNIQUE(job_id) + transaction complète |
| config Iris sur DB Nora | validation stricte config/genèse/metadata/model |
| outbox publiable deux fois | `message_id` local = ID réseau stable, publish idempotent |
| retry communautaire redélivrant Nora | `route_deliveries` par destinataire |
| `playfulness` fantôme | suppression du contrat d'intention non déclaré |
| interlocuteur encodeur inversé | recipient sur encode, sender sur decode |
| communauté écrasable | membership additive + registre projet |
| mailboxes partagées | chemins par `subject_id` + détection de collision |
| runtime mono-instance | `ProjectConfig` + chargement multi-agent |
| storage/cognition trop centraux | façades `Repositories` + `cognitive_router` séparé |
| migration pseudo-additive | comparaison stricte des définitions/couplages historiques |
| mock en retard | relation/objectifs/désir couverts E2E |
| attentes trop larges | `not_before`, thread/reply, maximum de résolution |
| boucle Nora↔Iris | `thread_id`, `hop_count`, budget + silence inter-agent |
| collecte communautaire | `drain_cycle` borné jusqu'à quiescence |
| APIs legacy hors routeur | chemins chat/demo/outbox reroutés; legacy signé + ledger complété |
| enveloppe forgeable | preuve HMAC + journal canonique vérifiés par `NEngine` |
| config numérique partielle | bornes complémentaires validées |
| garde spécifique Nora/Horizon | motif de métalangage généralisé |
| historique sans ACL | `principal_id` obligatoire |

## Validation

La suite v0.7.2 inclut des tests de crash/retry, livraison partielle, falsification d'enveloppe, concurrence de deux objets routeur sur un ID stable et bootstrap multi-instance réel avec une Iris temporaire.
