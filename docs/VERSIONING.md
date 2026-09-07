# Versioning

## Distribution actuelle

Projet C : **0.2.0**.

La v0.2.0 correspond à la consolidation des branches fonctionnelles développées après la migration v0.1.0, avec intégration du correctif de dynamique causale et de l'infrastructure de campagnes de calcul / watchdog Telegram.

## Composants logiciels

Pour la livraison v0.2.0, les composants distribués ensemble sont alignés sur **0.2.0** :

- `causal_motor` ;
- `codec_protocol` ;
- `la_poste` ;
- `llm_work` ;
- `project_runtime` ;
- `project_schema` ;
- `chat_cli` ;
- `chat_ui` ;
- `campaign_controller`.

Cet alignement décrit la livraison logicielle. Il ne signifie pas que tous les contrats persistants ont changé.

## Axes indépendants

- `codec_protocol.PROTOCOL_VERSION` reste **3.4** tant que le format d'échange LLM n'est pas modifié de façon incompatible.
- Le schéma SQLite d'entité reste **3**.
- Le modèle causal conserve son identifiant et sa version propres définis dans `shared/causal_model/model.json`.
- La genèse Nora conserve sa version propre définie dans `entities/nora/genesis.json`.
- Nora et Iris ne possèdent pas de version logicielle : la continuité d'une entité est portée par son état persistant, pas par une étiquette de release.

## MANIFEST

`MANIFEST.json` est généré à partir de l'arbre de distribution par `tools/generate_manifest.py`. Il contient les versions, contrats et SHA-256 des fichiers distribués, hors fichiers locaux, secrets, caches et données runtime générées.
