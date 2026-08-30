# Versioning

- Projet C (distribution actuelle) : **0.1.0**.
- `causal_motor`, `la_poste`, `llm_work`, `chat_cli`, `codec_protocol`, `project_runtime` : versions de composants indépendantes, initialisées à 0.1.0 dans cette migration.
- `codec_protocol.PROTOCOL_VERSION` reste **3.4** : le format d'échange avec le codec n'est pas modifié par le refactor.
- Le `model.version` reste celui du modèle causal hérité de v0.8.4.
- Le schéma SQLite d'entité reste celui de v0.8.4.
- Nora/Iris ne possèdent pas de version logicielle. Leur continuité est celle de leur état persistant.
