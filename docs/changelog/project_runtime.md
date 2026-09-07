# Changelog — project_runtime

## 0.1.0 — Projet C

- Introduit l'orchestrateur multi-entités commun.
- Introduit `EntityRuntime` : une configuration, une instance `CausalEngine`, un `CodecBridge`.
- Introduit `CodecBridge` hors du moteur causal pour relier jobs persistés et mailboxes filesystem.
- Sépare `principal_id`, `primary_contact_id` et membership de canal.
- Ajoute initialisation, statut, tick et pump via CLI.
