# Durcissement v0.7.3

La v0.7.3 consolide la causalité globale et le runtime multi-agent.

Principaux invariants :

- chaque instance N consomme ses tours linguistiques dans un ordre causal monotone ;
- une réponse LLM périmée ne peut pas être appliquée silencieusement à un état incompatible ;
- le temps écoulé pendant le traitement externe est intégré avant la transition suivante ;
- les mutations causales importantes sont transactionnelles ;
- `content` conserve le stimulus brut, `normalized_content` sert au codec ;
- le transcript communautaire inclut tous les locuteurs autorisés du canal ;
- `project.json` définit les instances actives et le routage communautaire ;
- les mailboxes LLM sont isolées, authentifiées et revendiquées par un seul worker ;
- les retries sont bornés et les échecs permanents passent en dead-letter ;
- la Genèse est vérifiée au redémarrage ;
- l'inspection administrative de la mémoire est non mutante.
