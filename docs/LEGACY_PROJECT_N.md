# Héritage Projet N v0.8.4

Projet C v0.1 conserve le modèle causal, le schéma de stockage, les contrats codec et les garanties comportementales de Projet N v0.8.4, mais change les frontières logicielles.

Les identifiants historiques (`model_id`, `interpreter_id`, protocole 3.4, événements stockés) ne sont volontairement pas renommés dans cette migration. Les modifier en même temps que l'architecture rendrait les migrations de données ambiguës et casserait les fingerprints.
