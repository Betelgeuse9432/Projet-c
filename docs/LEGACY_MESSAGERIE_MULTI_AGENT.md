# Messagerie multi-agent v0.7.2

## Invariants

1. Le routeur décide des destinataires à partir du canal, jamais à partir du texte.
2. Le codec LLM n'a pas accès à l'API du routeur.
3. Un `NEngine` ne reçoit que les enveloppes dont il est destinataire.
4. Aucun canal privé agent↔agent n'est créé par défaut.
5. Le communautaire inclut Horizon : les échanges inter-agent futurs y seront visibles.
6. Les données privées ne peuvent pas servir de grounding à une réponse communautaire.

## Ajouter une future instance

Le code du moteur n'est pas copié. Il faut créer une nouvelle configuration/Genèse et une base séparée, puis enregistrer son `NEngine` auprès du runtime et sa mailbox auprès du moteur LLM partagé.

Exemple conceptuel :

```python
iris = build_engine(Path("agents/iris/config.json"), initialize=True)
runtime.register_agent(iris)
runtime.ensure_default_channels()
```

Le moteur LLM partagé possède déjà une liste `sources` et un round-robin. Une source Iris devra pointer vers sa propre paire `outgoing/incoming`.


## Reprise et idempotence

- le routeur garde un ledger `(message_id, recipient_id)` ;
- un destinataire déjà livré n'est pas rejoué lors d'un retry partiel ;
- l'inbox d'un `NEngine` est idempotente par `(message_id, subject_id)` ;
- l'outbox utilise son `message_id` local comme ID réseau stable ;
- `thread_id` et `hop_count` bornent les chaînes automatiques inter-agent ;
- la lecture de l'historique exige que le principal soit membre du canal.

## Registre projet

`project.example.json` montre la forme du registre. `build_runtime(project.json)` charge toutes les configs actives, exige un routeur et un `human_id` communs, puis vérifie que leurs mailboxes ne se chevauchent pas.
