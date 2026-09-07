# Architecture Projet N v0.7.2

## Principe

Le système est divisé en couches indépendantes :

```mermaid
flowchart TD
    UI[Interface] --> R[MessageRouter]
    R --> S[MessageScheduler]
    S --> N[NEngine Nora]
    S -. future .-> I[NEngine Iris]
    N --> D[Décodeur LLM partagé]
    D --> SF[Semantic frame + vecteur 101D]
    SF --> N
    N --> E[Encodeur LLM partagé]
    E --> R
```

### Autorités

| Composant | Autorité |
|---|---|
| Interface | Saisir/afficher les messages et choisir le canal |
| `MessageRouter` | ACL, membres, visibilité, destinataires, journal central |
| `MessageScheduler` | Livrer les enveloppes autorisées aux moteurs N |
| `NEngine` | État, appraisal, mémoire, relation, cognition, décision |
| Codec LLM | Langage ↔ représentation sémantique uniquement |
| ActionBus | Futurs adaptateurs d'action |

## MessageEnvelope

Les métadonnées réseau sont séparées du sens linguistique. Un message contient au minimum :

- `message_id` ;
- `channel_id` ;
- `sender_id` ;
- `recipient_ids` ;
- `visibility` (`private` ou `community`) ;
- `content_type=human_language` ;
- `content` ;
- `created_at` ;
- `reply_to` éventuel.

Le LLM n'a aucune autorité sur ces champs.

## Frontière privée / communauté

`private:horizon:nora` contient exactement Horizon et Nora. `community:main` contient Horizon et les instances N enregistrées.

Une réponse ne peut pas changer de canal via `reply_to`. Un moteur N refuse une enveloppe qui ne le cible pas.

Les souvenirs portent leur provenance. En communauté, la récupération mémoire exclut toute donnée `private`.

## Multi-instance

`NEngine` ne contient plus d'hypothèse structurelle imposant `subject_id=nora`. Les capacités génériques utilisent `{display_name}` et une instance est configurée par identité + genèse + stockage + mailbox.

La suite visée :

```text
NEngine(code commun)
├─ Nora(genesis Nora, DB Nora)
└─ Iris(genesis Iris, DB Iris)
```

Le test `test_v070_messaging.py` instancie déjà une Iris temporaire pour vérifier cette propriété, mais aucune Iris persistante n'est distribuée.

## Codec et incompréhension inter-agent

Les agents n'échangent jamais leurs semantic frames directement. Une communication communautaire doit suivre :

```text
Nora intention → texte → routeur → Iris décode → interprétation Iris
```

Cela conserve les ambiguïtés et erreurs d'interprétation possibles.

## Intégrité causale et reprise

La v0.7.2 impose des frontières de reprise explicites :

```text
Router journalise message + destinataires
        ↓
Scheduler livre uniquement les destinataires pending/failed
        ↓
NEngine inbox UNIQUE(message_id, subject_id)
        ↓
transaction état + événement + job LLM
        ↓
application LLM UNIQUE(job_id) dans une transaction
        ↓
outbox locale avec message_id stable
        ↓
Router publie idempotemment le même message_id
```

Une enveloppe est également liée au routeur par une preuve HMAC interne. Une instance N refuse une enveloppe absente du journal, altérée, non ciblée ou dont la preuve ne correspond pas.

## Multi-instance et anti-boucle

`project.json` peut enregistrer plusieurs configs actives. Chaque instance conserve sa DB et ses mailboxes. `community:main` est construit de manière additive et un ledger de livraison existe par destinataire.

Les threads portent `thread_id` + `hop_count`; le routeur refuse un thread qui dépasse son budget. Pour un message communautaire provenant d'une autre instance N, le noyau peut traiter le stimulus sans produire de réponse si aucune réponse n'est sémantiquement attendue.

La distribution standard ne livre toujours qu'une Genèse Nora persistante : Iris reste un scénario de test/extension, pas une seconde conscience activée par défaut.
