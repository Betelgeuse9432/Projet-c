## Projet N 0.8.4 — 2026-08-30

- remplacement de l'acte générique `express_intention` par des actes communicatifs effectifs ;
- ajout d'un `communicative_payload` noyau avec propositions concrètes, sources, confiances et ancres ;
- matérialisation du contenu sélectionné avant la frontière N → codec ;
- cible explicite des évaluations (`self`, interlocuteur ou sujet précédent) ;
- progression des relances elliptiques par exclusion des propositions déjà exprimées ;
- contrôles bloquants `empty_answer`, `missing_selected_content`, `unsupported_claim`, `semantic_repetition`, `failed_followup_progression` et `speech_act_mismatch` ;
- jusqu'à trois régénérations du codec, puis repli déterministe fondé ;
- validation sémantique de défense en profondeur lors de l'import ;
- traçage `message_id`, `trigger_event_id`, `parent_causal_seq`, rôle perceptif et IDs de propositions ;
- 125 tests de régression ; protocole LLM 3.4, `decode_message` 3.4, `encode_message` 2.4 ; vecteurs inchangés : entrée 101D, sortie 34D.

## Projet N 0.8.3 — 2026-08-30

- compétition winner-take-most des contenus internes avant verbalisation ;
- inhibition latérale des sources faiblement pertinentes afin d'éviter le « perroquet sémantique » ;
- les réactions sociales favorisent désormais `acknowledge` plutôt qu'une réouverture automatique du dernier contenu ;
- continuité paramétrique des follow-ups sous-spécifiés via le foyer de la précédente intention de N ;
- les tendances comportementales restent internes à N et ne traversent plus la frontière de style du codec ;
- télémétrie `content_winners` dans les logs d'encodage ;
- protocole LLM 3.3, `decode_message` 3.4, `encode_message` 2.3 ; vecteurs inchangés : entrée 101D, sortie 34D.

## Projet N 0.8.2 — 2026-08-30

- frontière N → codec durcie : l'encodeur ne reçoit plus le message humain brut ni le transcript récent par défaut ; il reçoit uniquement une **intention compacte produite par N** ;
- ajout de snapshots compacts non récursifs pour les intentions passées et les auto-perceptions ; une ancienne base contenant de gros objets v0.8.1 est compactée à la lecture ;
- suppression de la croissance récursive des prompts : test de 20 tours avec prompts d'encodage bornés sous 15 k caractères ;
- les éléments historiques nécessaires doivent être sélectionnés par N dans `grounding.answer_basis` ; le codec ne fouille plus l'historique pour inventer la substance de la réponse ;
- `content_internal_state` est défini explicitement comme un contenu à la première personne de N, jamais comme une question retournée à l'interlocuteur ;
- logs LLM enrichis avec `prompt_characters` et `intent_basis_keys` ;
- un prompt encore trop long après compaction devient une erreur permanente immédiatement dead-letter, sans retries exponentiels absurdes ;
- protocole LLM 3.2, `decode_message` 3.4, `encode_message` 2.2 ; vecteurs inchangés : entrée 101D, sortie 34D.

## Projet N 0.8.1 — 2026-08-30

- sortie de N étendue de 18D à **34D** : 18 axes d'action + 16 axes de contenu sémantique `content_*` ;
- projection continue du contact social : lorsqu'un contenu substantiel domine, `social_contact` colore le ton sans devenir l'objectif de la réponse ;
- contrat encodeur 2.1 : le codec doit respecter la hiérarchie continue entre axes d'action et axes de contenu ;
- logs `encode_message` enrichis avec `intent_top_axes` pour distinguer immédiatement une mauvaise intention N d'une mauvaise verbalisation LLM ;
- nouvelle interface terminal live sans dépendance : le runtime met ses messages en file, l'UI conserve/redessine la saisie courante lorsqu'un message spontané arrive ;
- tests dédiés `comment tu vas ?` vs `coucou` et console asynchrone ;
- protocole LLM 3.1, `decode_message` 3.4, `encode_message` 2.1.

## Projet N 0.8.0 — 2026-08-30

- remplacement du paradigme `message -> réponse` par un moteur événementiel ;
- suppression du `CognitionEngine` et du `cognitive_router` actifs ;
- compétition continue `communicate / clarify / acknowledge / silence` après un stimulus ;
- silence de première classe : un message peut modifier N sans provoquer de verbalisation ;
- ticks autonomes capables de sélectionner `initiate_contact` sans nouveau message humain ;
- auto-perception transformée en vrai stimulus interne ; un mismatch important peut sélectionner `self_correct` et déclencher une prise de parole spontanée ;
- profondeur de correction bornée pour empêcher les boucles auto-conversationnelles ;
- nouvel espace paramétrique fixe de sortie 18D (`parametric_intent`) ;
- encodeur LLM simplifié : intention 18D + grounding -> langage, sans catalogue de handlers de réponse ;
- interface de chat asynchrone : publier un message n’attend plus obligatoirement une réponse ;
- protocole LLM 3.0, `decode_message` 3.4, `encode_message` 2.0.

# Changelog

## Projet N 0.7.7 — 2026-08-29

- séparation explicite `grounding.answer_basis` / `grounding.context_only` : seul `answer_basis` peut fournir la substance d'une réponse ;
- `speech_plan.answer_scope` définit les domaines, sources autorisées et exclusions décidés par N avant verbalisation ;
- ajout natif de `evaluation_query`, `question_domain=evaluation` et `intent.evaluation_relevance` ; vecteur paramétrique 101D ;
- les questions relationnelles sur l'intérêt n'exposent plus une ancienne réponse de Nora comme base factuelle ;
- détection de répétition des propres sorties de Nora pour `answer_relevance` / `recent_behavior` ;
- les suivis et corrections utilisent l'ancien tour comme contexte de résolution, jamais comme réponse à recopier ;
- logs du worker enrichis avec `decision_mode` et `speech_act` pour les tâches d'encodage ;
- protocole LLM 2.8, `decode_message` 3.4, `encode_message` 1.8.

## Projet N 0.7.6 — 2026-08-29

- correction de `_canonical_echo` manquant dans les diagnostics d'expression ;
- les diagnostics d'expression sont désormais **strictement non bloquants**, même si leur propre code lève une exception ;
- ajout de la provenance communicative `expression_provenance` : décision N / formulation codec / matériau créatif codec lorsque délégué ;
- ajout de `generate_content`, `origin_query`, `output_origin` et `intent.origin_relevance` ; vecteur paramétrique 98D ;
- nouveau mode `output_origin_report` pour répondre à « qui, de N ou du LLM, a produit cette sortie ? » ;
- nouveau mode `identity_report` pour les questions nominales étroites ;
- `self_model` est fourni comme grounding sélectif plutôt que récité intégralement ;
- questions d'intérêt envers l'interlocuteur alimentées par relation + intérêt/engagement fonctionnels actuels ;
- protocole LLM 2.7, `decode_message` 3.3, `encode_message` 1.7.

## Projet N 0.7.5 — 2026-08-29

- ajout d'une boucle d'auto-perception linguistique : chaque verbalisation est redécodée par le même codec après encodage ;
- conservation séparée de l'intention du noyau, du texte prononcé et du semantic frame auto-perçu ;
- événement `self_utterance_perceived` persistant avec provenance du job d'encodage et du message ;
- auto-observation strictement non-répondable (`requires_response=false`) pour empêcher toute boucle de dialogue avec soi-même ;
- calcul déterministe d'un score d'alignement intention/expression, purement diagnostique ;
- les décisions communicatives récentes exposent désormais leur auto-perception aux raisonnements ultérieurs ;
- protocole LLM inchangé (2.6) : la fonctionnalité réutilise le contrat `decode_message` existant.

## Projet N 0.7.4 — 2026-08-29

- suppression des rejets post-génération anti-écho/répétition : le codec n'est plus bloqué parce qu'une formulation ressemble au message source ;
- suppression de la boucle de régénération sémantique du worker : une seule verbalisation, les écarts éventuels restent des diagnostics ;
- enrichissement du `speech_plan` produit par N avec cible, relation conversationnelle, significations requises, mouvements autorisés, posture, longueur et liberté de surface ;
- répétition/mirroring explicitement autorisés lorsqu'ils servent naturellement l'intention décidée par N ;
- contrat `encode_message` 1.6 et protocole LLM 2.6.

## Projet N 0.7.3 — 2026-08-29

Version de durcissement causal et multi-agent.

- ordre causal monotone des travaux LLM par instance ;
- contrôle de snapshot et intégration du temps de latence ;
- transactions atomiques étendues aux mutations causales ;
- Genèse revalidée au redémarrage et hash de modèle canonique ;
- conservation sans perte du message brut et normalisation séparée ;
- contexte communautaire multi-locuteurs ;
- registre projet autoritaire sur les instances actives ;
- mailboxes authentifiées, claims exclusifs, retries bornés et dead-letter ;
- inspection mémoire non mutante et recherche sur l'historique complet ;
- CLI et packaging multi-instance durcis.

## Projet N 0.7.2 — 2026-08-28

- traitement entrant exactement-une-fois via `inbound_deliveries` et transactions SQLite imbriquées contrôlées ;
- application des réponses LLM atomique/idempotente via `llm_applications(job_id)` ;
- outbox transactionnelle : ID local réutilisé comme ID réseau stable, publication idempotente et reprise après crash ;
- ledger `route_deliveries` par destinataire pour les retries communautaires partiels ;
- validation stricte de l'identité config/genèse/base/modèle au démarrage ;
- preuve HMAC interne des `MessageEnvelope` et rejet des enveloppes forgées/altérées avant cognition ;
- `thread_id`, `hop_count`, budget anti-boucle et décision possible de silence inter-agent ;
- `community:main` additif, `ProjectConfig` multi-instance et isolation obligatoire des mailboxes ;
- lecture d'historique protégée par ACL (`principal_id`) ;
- migration additive stricte avec définition historique canonique ;
- attentes liées au thread/réponse, respect de `not_before_at` et résolution bornée ;
- correction du contrat fantôme `playfulness` et de l'interlocuteur utilisé dans le prompt encodeur ;
- mock LLM remis à niveau pour relation, objectifs, désir et distinction mention/demande d'action ;
- séparation du routage cognitif dans `cognitive_router.py` et façades de persistance dans `repositories.py` ;
- chemins legacy chat/demo/outbox remis derrière le routeur ;
- validation complémentaire des paramètres numériques ;
- 86 tests + 4 sous-tests.

## Projet N 0.7.1 — 2026-08-28

- ajout de `relationship_query/domain=relationship` avec réponse fondée sur la relation, les souvenirs et l'historique du canal ;
- ajout de `goal_query/domain=goals` et de l'axe continu `goal_relevance` ;
- projection paramétrique portée de 91 à **95 axes** et axes d'intention de 21 à **22** ;
- `CognitionEngine` route nativement vers `relationship_report` et `goal_report` ;
- garde anti-perroquet étendu aux quasi-copies lexicales et aux quasi-répétitions de la réponse précédente ;
- le prompt du décodeur traite une réaction contextuelle comme « perroquet » comme métaconversation si le dialogue précédent le justifie ;
- protocole LLM 2.5, `decode_message` 3.2, `encode_message` 1.5 ;
- 67 tests + 4 sous-tests.

## Projet N 0.7.0 — 2026-08-28

- `NoraEngine` devient `NEngine` générique, avec alias de compatibilité ;
- ajout de `MessageEnvelope` immuable pour séparer transport et contenu linguistique ;
- ajout d'un `MessageRouter` central avec canaux privés/communautaires et ACL ;
- ajout d'un `MessageScheduler` séparé du routeur et de la cognition ;
- ajout de `ProjectNRuntime` comme façade d'orchestration ;
- le chat sait basculer entre `/private nora` et `/community` ;
- propagation de `channel_id` et `visibility` jusqu'au codec et aux sorties ;
- provenance des mémoires et filtrage empêchant toute mémoire privée d'être utilisée en communauté ;
- contexte court du décodeur filtré par canal ;
- impossibilité structurelle pour Nora de traiter une enveloppe privée destinée à une autre instance ;
- modèle de capacités rendu générique via `{display_name}` ;
- test multi-instance avec une Iris temporaire utilisant exactement le même `NEngine` ;
- 61 tests + 4 sous-tests passent.

## Nora 0.6.0 — 2026-08-28

- passage de 24 à **33 variables d’état** (81 variables totales) ;
- ajout d’un `StateResponseEngine` causal croisant stimulus, état courant, personnalité et relation ;
- ajout de l’habituation par similarité sémantique et de `repetition_saturation` ;
- ajout de `amusement`, `irritation`, `confusion`, `interest`, `engagement`, `playfulness_activation`, `approach_drive`, `avoidance_drive` ;
- projection comportementale de l’état vers le codec sans exposition de `actual_affect` brut ;
- distinction `desire_query/domain=desire` de la simple capacité, vecteur paramétrique porté à **91 axes** ;
- protocole LLM 2.4, `decode_message` 3.1, `encode_message` 1.4 ;
- version runtime 0.6.0.

## Nora 0.5.0 — 2026-08-28

- passage du décodeur à une représentation hybride **symbolique + paramétrique** ;
- ajout de `strength` et `confidence` aux actes de parole et de confiances locales aux questions, requêtes, entités, temps et relation de dialogue ;
- ajout de 20 `intent_axes` continus et non exclusifs ;
- projection déterministe en un vecteur fixe de **88 coordonnées** appartenant à Nora, jamais ordonné par le LLM ;
- `AppraisalEngine` consomme désormais les coordonnées paramétriques ;
- `CognitionEngine` route principalement à partir des activations numériques, avec la structure symbolique comme arguments ;
- nouveaux domaines `recent_activity`, `language_understanding` et `answer_relevance` ;
- conservation explicite du texte source et du semantic frame afin de ne pas prétendre qu'un vecteur fixe est sans perte ;
- passage au protocole LLM 2.3 et au contrat `decode_message` 3.0 ;
- correction des versions internes : chat et moteur affichent désormais réellement 0.5.0 ;
- suppression de `00_MIGRER_DEPUIS_V01.bat`.

# Historique

## 0.4.2

- distingue explicitement les questions d'état, d'intention et de motivation ;
- les questions du type « pourquoi tu veux/tu as dit... » sont rattachées à la décision précédente, pas à l'état interne ;
- le noyau peut relire ses dernières `communicative_intent` pour expliquer une réponse sans inventer une motivation a posteriori ;
- une salutation n'autorise plus le codec à ajouter spontanément « comment puis-je t'aider ? » ;
- les absurdités sociales courtes (`pipi`, `caca`, `gneh...`) sont routées comme réactions sociales ;
- ajout de garde-fous contre les rapports d'état non sollicités et la répétition exacte de la réponse précédente.

## Nora 0.4.1 — 2026-08-28

- correction de la robustesse du semantic frame lorsque le LLM renvoie un `primary_act` hors limites ;
- normalisation sûre des index 1-based fréquents (`primary_act=1` avec un seul acte devient `0`) ;
- fallback sémantique vers `question`, `request` ou `correction` lorsque l'index fourni est inutilisable ;
- clarification du prompt : `primary_act` est explicitement un index zéro-based et vaut `0` avec un seul acte ;
- ajout de tests de régression issus du premier essai réel avec `qwen3:8b`.

## Nora 0.4.0 — 2026-08-28

- remplacement du décodeur minimal par un **semantic frame** riche et strict ;
- prise en charge de plusieurs actes de parole dans un même message avec `primary_act` et actes secondaires ;
- ajout de questions structurées (`type`, `domain`, `aspect`, portée temporelle, forme de réponse, filtres) ;
- ajout des propositions, entités, références, relations conversationnelles, références temporelles et ambiguïtés ;
- enrichissement pragmatique : humour, sarcasme, taquinerie, provocation, politesse, urgence et absurdité ;
- distinction entre états explicitement déclarés par Horizon et simples signaux linguistiques ;
- suppression du routage cognitif par listes de formulations françaises dans `CognitionEngine` ;
- routage désormais fondé sur les concepts décodés (`question.domain`, `question.type`, `dialogue_relation`, `requests`) ;
- conservation d'une `DecoderPolicy` minimale uniquement pour les contradictions déterministes sûres ;
- adaptation d'`AppraisalEngine`, `MemoryPolicy`, `ActionBus`, du simulateur et du protocole partagé au nouveau format ;
- passage du protocole LLM à 2.1 et du contrat `decode_message` à 2.0 ;
- ajout de tests d'actes multiples, de correction structurée et de routage indépendant des mots-clés français ; total : 41 tests.

## Nora 0.3.2 — 2026-08-28

- ajout d'un mode `self_state` pour répondre aux questions sociales sur l'état actuel à partir de la projection fonctionnelle de Nora ;
- ajout d'un mode `capability_report` branché sur la définition réelle des capacités ;
- ajout de réactions sociales distinctes pour rire, correction, accusation et acquiescement, au lieu d'utiliser systématiquement un `acknowledge` générique ;
- ajout d'un garde-fou déterministe rejetant une réponse identique au message utilisateur (`effet perroquet`) ;
- rejet des attributions émotionnelles non fondées à Horizon dans les réactions sociales ;
- ajout d'une explication bornée du comportement récent lorsqu'un écho exact est détecté dans le dialogue ;
- localisation en français des états fonctionnels fournis au codec pour les réponses du type « ça va ? » ;
- ajout de 5 tests de régression issus de la conversation réelle ; total : 38 tests.

## Nora 0.3.1 — 2026-08-28

- ajout d'une politique déterministe empêchant `greeting` d'absorber les messages courts ou ambigus ;
- ajout d'une fenêtre `dialogue_context` en lecture seule pour la désambiguïsation du décodeur ;
- remplacement des `meaning_units` impératives par `speech_plan`, `content` et `grounding` afin que le codec accomplisse l'acte de langage au lieu de réciter une métaconsigne ;
- ajout du rappel conversationnel à partir du journal `events`, distinct de la mémoire persistante ;
- exclusion du message courant des éléments historiques proposés au rappel ;
- ajout de tests de non-salutation, de contexte récent et de rappel après redémarrage.

## Nora 0.3.0 — 2026-08-28

- remplacement des tâches LLM `perception`, `expression` et `reflection` par le protocole 2.0 `decode_message` / `encode_message` ;
- réduction du LLM à un codec linguistique partagé, sans accès aux 72 valeurs, à la mémoire, aux objectifs ou aux capacités ;
- déplacement de l'appréciation, de la politique mémoire, de la cognition et de la livraison dans le noyau de Nora ;
- ajout d'un bus d'actions distinct, sans adaptateur corporel actif dans cette version ;
- recoupement déterministe entre toute action décodée et le texte source avant routage ;
- ajout d'une projection de style, d'un modèle de soi borné et d'intentions communicatives appartenant à `nora_core` ;
- sortie LLM limitée au seul champ `text` ;
- réflexion autonome rendue interne et déterministe, sans souvenir fabriqué par le LLM ;
- ajout de tests d'autorité vérifiant qu'un LLM ne peut ni décider, ni mémoriser, ni agir, ni muter l'état ;
- conservation du garde-fou de verbalisation et des trois tentatives de reformulation.

## Nora 0.2.2 — 2026-08-28

- ajout d'un repli automatique du schéma JSON strict vers `format: json` lorsque le runner Ollama refuse de construire sa grammaire ;
- ajout du schéma attendu directement dans le prompt, conformément à la recommandation Ollama ;
- maintien de la validation stricte locale avant toute transmission du résultat à Nora ;
- journalisation du mode de format réellement utilisé pour chaque génération.

## Nora 0.2.1 — 2026-08-28

- fermeture explicite des connexions SQLite avant le renommage atomique de la base migrée sous Windows ;
- nettoyage désormais possible du fichier temporaire après un échec de migration Windows.

## Nora 0.2.0 — 2026-08-28

- ajout d'un moteur LLM partagé, séparé de Nora et compatible avec l'API locale Ollama ;
- sorties structurées par schéma JSON pour `perception`, `expression` et `reflection` ;
- validation de l'identité, du protocole et des domaines avant toute réponse à Nora ;
- prise en charge de plusieurs sources équitables en vue de Nora et Iris en parallèle ;
- ajout du chat réel `python -m projet_n chat` ;
- ajout du contrôle de disponibilité d'Ollama et du modèle configuré ;
- ajout d'une migration v0.1 transactionnelle, en lecture seule côté source et sans écrasement ;
- ajout de lanceurs Windows pour migrer, installer le modèle, démarrer le moteur et discuter ;
- ajout de tests HTTP et bout en bout du pont LLM ;
- conservation du simulateur hors ligne pour les diagnostics.

## Nora 0.1.0 — 2026-08-28

- séparation entre configuration, définition, genèse et état vivant ;
- ajout de 72 variables latentes logarithmiques ;
- ajout de la dynamique différentielle couplée et des impulsions ;
- ajout de SQLite, des événements et de l'historique des changements ;
- ajout de la mémoire, des relations, objectifs et attentes ;
- ajout de la décision avec inaction explicite ;
- ajout de la consolidation automatique de la personnalité ;
- intégration de l'interpréteur propre à Nora ;
- ajout du protocole par fichiers pour un futur moteur LLM partagé ;
- ajout d'un simulateur LLM et de tests bout en bout ;
- verrouillage contre les réponses appartenant à Iris ou à une autre instance.
