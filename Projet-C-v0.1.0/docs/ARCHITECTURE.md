# Projet C v0.1 — Architecture canonique

## Règle fondamentale

Projet C est l'infrastructure. Nora, Iris et les futures entités sont des **états persistants** exécutés par le même code `causal_motor`.

```
principal/interface -> la_poste -> project_runtime -> CausalEngine(entity)
                                            |-> CodecBridge -> llm_work
```

### `causal_motor`
Lois causales, état, décision, intention, mémoire et contrat interne. Il ne dépend ni de La Poste, ni d'Ollama, ni de l'interface de chat.

### `entities/<id>`
Uniquement données/configuration de l'entité. Aucun code Python. Chaque entité possède une DB SQLite distincte.

### `la_poste`
Transport partagé : canaux, ACL, preuve HMAC, routage, livraison. Elle ne décide jamais du sens d'un message.

### `project_runtime`
Composition/orchestration : instancie les moteurs, transforme une enveloppe validée en `InboundMessage`, gère les bridges codec et le routage sortant.

### `llm_work`
Service linguistique partagé. Il lit/écrit les mailboxes des entités déclarées actives dans `project.json`; il ne pilote aucune décision causale.

### `chat_cli`
Une seule interface pour les canaux privés et communautaires. Elle agit au nom d'un `principal_id`, qui n'est pas confondu avec le `primary_contact_id` d'une entité.

## Multi-entités
Il existe une seule implémentation `CausalEngine`, instanciée une fois par entité active. Les DB, mailboxes et configurations sont obligatoirement distinctes.
