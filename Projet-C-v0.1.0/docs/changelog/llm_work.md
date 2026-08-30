# Changelog — llm_work

## 0.1.0 — Projet C

- Extrait et renomme le worker `n_llm_engine`.
- Le worker découvre uniquement les entités actives depuis `project.json`.
- Les prompts utilisent des placeholders explicites d'entité et de contrepartie.
- Le worker reste un codec linguistique : aucune décision causale n'y est déplacée.
- Le modèle par défaut reste `qwen3:8b`; aucun passage à un modèle plus gros n'est inclus dans cette migration.
