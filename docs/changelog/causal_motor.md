# Changelog — causal_motor

## 0.1.0 — Projet C

- Extrait le noyau causal commun de Projet N v0.8.4.
- Renomme `NEngine` en `CausalEngine`.
- Retire la propriété du routeur de messages et des mailboxes filesystem au moteur causal.
- Introduit `EntityConfig` et `InboundMessage` explicites.
- Supprime les valeurs identitaires implicites Nora/Horizon des API génériques.
- Conserve les lois causales, le schéma SQLite, le modèle mathématique et les comportements de v0.8.4.
