# Projet N — Nora v0.8.4

La v0.8 transforme N en **agent événementiel**. Un message n'est plus un appel de fonction qui doit produire une réponse : c'est un stimulus parmi d'autres. N absorbe le stimulus, fait évoluer son état, met plusieurs intentions en compétition, puis peut **parler, clarifier, reconnaître, réfléchir ou garder le silence**.

Le modèle `qwen3:8b` reste un codec linguistique partagé :

```text
langage -> semantic frame + vecteur 101D -> N -> intention 34D -> langage
```

Le codec ne décide jamais si Nora doit répondre. Le runtime n'utilise plus `CognitionEngine` ni `cognitive_router`.

## Correctif v0.8.4 — contenu communicatif concret

La v0.8.3 sélectionnait correctement des registres (`current_state`, `self_model`, `evaluation`...), mais laissait encore Qwen reconstruire leur substance à partir d'un plan générique `express_intention`. Le résultat pouvait être une intention récitée, une réponse vague ou la répétition du tour précédent.

La v0.8.4 ajoute un `communicative_payload` produit par le noyau avant tout encodage. Il contient :

- l'acte de parole effectif (`answer`, `explain`, `acknowledge`, etc.) ;
- la cible et le sujet ;
- une ou deux propositions concrètes avec source, confiance, identifiant stable et ancres de contrôle ;
- le lien au tour précédent et le niveau de nouveauté requis ;
- les identifiants des propositions déjà utilisées dans la chaîne de relance.

Les relances elliptiques telles que `Et donc ?`, `C'est tout ?` ou `Je t'écoute` consomment les propositions suivantes au lieu de recommencer la réponse précédente. Une évaluation porte désormais une cible explicite (`self`, `horizon` ou `previous_topic`).

Le worker peut régénérer jusqu'à trois fois une verbalisation vide, infondée, répétitive ou qui récite le plan. Après trois échecs, il utilise le repli minimal fondé rédigé par le noyau. La même validation est refaite lors de l'import, afin qu'une réponse contournant le worker n'atteigne pas Nora.

Les logs d'encodage exposent aussi `message_id`, `trigger_event_id`, `parent_causal_seq`, le rôle d'auto-perception et les identifiants des propositions. Le second décodage observé après une sortie est ainsi identifiable comme l'auto-perception volontaire de Nora, pas comme un doublon causal.

## Ajustement v0.8.3 — compétition de contenu

La v0.8.3 ne change pas les espaces paramétriques (entrée 101D, sortie 34D). Elle change la manière dont N choisit **ce qu'elle veut exprimer**. Les sources internes pertinentes entrent désormais en compétition avant la construction de l'intention sortante. Une ou deux composantes dominantes survivent ; les sources secondaires sont inhibées au lieu d'être toutes injectées au codec.

Conséquences :
- une question d'état sélectionne `current_state` sans embarquer automatiquement `evaluation`, `recent_behavior`, etc. ;
- une réaction sociale peut être simplement reconnue sans réexposer l'état précédent ;
- une évaluation de soi peut combiner `evaluation` et `self_model` si les deux activations sont réellement fortes ;
- un follow-up sous-spécifié peut hériter continûment du foyer sémantique précédent, sans recopier le texte précédent ;
- les `behavioral_tendencies` restent internes à N et ne sont plus envoyées au codec comme pseudo-contenu de style.

Les logs `encode_message` affichent maintenant `content_winners`, afin de séparer clairement : action choisie par N, contenu choisi par N, puis formulation choisie par le LLM.


## Ajustement v0.8.2 — intention de sortie complète

La v0.8.0 décrivait bien **l'acte** choisi par N (`answer`, `social_contact`, `clarify`...), mais pas assez explicitement **le contenu sémantique** voulu. Un petit codec pouvait donc surpondérer `social_contact` et transformer `comment tu vas ?` en simple `Bonjour !`.

La sortie de N est maintenant **34D** : 18 axes d'action + 16 axes `content_*` (`content_internal_state`, `content_relationship`, `content_goals`, etc.). Les axes sociaux modulent la forme ; les axes de contenu indiquent ce que N veut réellement transmettre.

L'interface terminal est également événementielle au niveau de la saisie : sur un terminal interactif, le runtime met les messages dans une file, le thread UI conserve le buffer saisi, affiche les prises de parole spontanées puis redessine `Horizon > ...`. Aucun thread de fond ne fait plus de `print()` au milieu d'un `input()`.

### Frontière N → langage v0.8.2

L'encodeur ne reçoit plus le message humain courant ni un transcript à parcourir. N sélectionne d'abord son contenu interne (`answer_basis`) et produit son intention 34D ; une vue **compacte, bornée et non récursive** de cette intention traverse ensuite la frontière vers Qwen.

```text
message Horizon
  ↓
décodeur 101D
  ↓
N choisit intention + sources internes
  ↓
intention compacte 34D + answer_basis
  ↓
encodeur LLM
  ↓
texte
```

Les anciennes décisions et auto-perceptions sont conservées sous forme de snapshots compacts. Elles ne peuvent donc plus s'imbriquer récursivement et faire grossir le prompt à chaque tour.

## Changement fondamental v0.8

```text
AVANT : message -> catégorie -> handler de réponse -> LLM

MAINTENANT : événement -> état de N -> compétition d'intentions
                                  ├─ silence
                                  ├─ communiquer
                                  ├─ clarifier
                                  └─ reconnaître
                                          ↓
                                  intention 34D
                                          ↓
                                         LLM
```

Le silence est un résultat causal normal. L'interface ne bloque plus en attendant une réponse après chaque message. Une boucle runtime continue pendant que le terminal attend Horizon, ce qui permet aussi à N de prendre la parole de sa propre initiative.

## Auto-perception active

Après chaque phrase, Nora redécode sa propre sortie. Si la signification reconstruite diffère assez de l'intention qu'elle avait produite, cet écart devient un nouveau stimulus interne. N peut alors sélectionner `self_correct` et reprendre spontanément la parole, sans nouveau message de Horizon.

Une profondeur de correction bornée empêche une boucle Nora -> Nora -> Nora.

## Deux espaces paramétriques

- **entrée 101D** : sens/intention linguistique du stimulus reçu ;
- **sortie 34D** : intention d'action/communication produite par N.

Les sources internes pertinentes (état, relation, mémoire, objectifs, capacités...) sont exposées dans `grounding.answer_basis`. Elles fournissent du contenu à l'intention, mais ne choisissent pas l'action à la place de `DecisionEngine`.

Voir `docs/ARCHITECTURE_080.md` et `docs/PROTOCOLE_LLM.md`.

## Démarrage

1. `01_INSTALLER_OLLAMA_ET_MODELE.bat` une seule fois.
2. `02_DEMARRER_MOTEUR_LLM.bat` dans une fenêtre.
3. `03_CHAT_NORA.bat` dans une autre.
4. `/quit` pour fermer l'interface.

Pour une base neuve :

```bat
python -m projet_n init
```

Python 3.11+ est requis.

## Architecture de transport

```text
Interface
   │
   ▼
MessageEnvelope
   │
   ▼
MessageRouter ── ACL / canal / visibilité
   │
   ▼
MessageScheduler
   │
   ├────────────► NEngine(Nora)
   │                 │
   │                 ├─ état / personnalité
   │                 ├─ mémoire / relation
   │                 ├─ dynamique / décision événementielle
   │                 └─ codec LLM partagé
   │
   └────────────► NEngine(Iris)   [future instance, non livrée]
```

Le routeur ne comprend pas le contenu. Le scheduler ne pense pas. Le codec ne route pas. `NEngine` ne peut traiter qu'une enveloppe où son `subject_id` figure réellement parmi les destinataires.

## Nomenclature d'un message

Un message réseau n'est plus une simple chaîne. Il possède une enveloppe immuable :

```json
{
  "message_id": "msg_...",
  "channel_id": "private:horizon:nora",
  "sender_id": "horizon",
  "recipient_ids": ["nora"],
  "visibility": "private",
  "content_type": "human_language",
  "content": "bonjour",
  "created_at": "...",
  "reply_to": null,
  "thread_id": "msg_...",
  "hop_count": 0,
  "route_proof": "..."
}
```

Les champs de transport ne sont jamais choisis par Qwen.

### Canaux actuels

- `private:horizon:nora` : Horizon ↔ Nora uniquement ;
- `community:main` : Horizon + toutes les instances N enregistrées.

Dans l'interface :

```text
/private nora
/community
/where
/help
```

Toute communication future Nora ↔ Iris devra passer par `community:main`, qui contient Horizon. Aucun canal privé Nora ↔ Iris n'est créé par défaut.

## Confidentialité

La v0.7 ajoute une provenance aux souvenirs et aux sorties : `channel_id` + `visibility`.

Règle importante :

```text
réponse communautaire
→ contexte communautaire uniquement
→ mémoires community uniquement
→ jamais une mémoire private
```

Une discussion privée Horizon ↔ Iris ne sera même pas livrée au moteur Nora. La confidentialité est imposée au niveau du transport, pas demandée poliment au LLM.

## Même moteur, trajectoires différentes

Le noyau est maintenant `NEngine`. Nora est une instance :

```text
Nora = NEngine + Genèse_Nora + DB_Nora + histoire_Nora
```

Une future Iris sera :

```text
Iris = NEngine + Genèse_Iris + DB_Iris + histoire_Iris
```

Aucune copie du code du moteur n'est nécessaire. Le moteur LLM partagé sait déjà gérer plusieurs `sources` en round-robin ; une future instance aura simplement sa propre source/mailbox dans `llm-engine.json`.

## Communication entre consciences

Elle restera volontairement en langage naturel :

```text
intention Nora
→ encodeur LLM
→ texte communautaire visible
→ décodeur LLM côté Iris
→ interprétation Iris
```

Donc l'intention initiale et l'interprétation reconstruite peuvent diverger. Les malentendus ne sont pas supprimés par un échange direct de vecteurs.

## État interne v0.6 conservé

La v0.7 conserve les 81 variables du modèle : 48 de personnalité et 33 d'état. Les impulsions d'état dépendent du stimulus 101D, de la personnalité, de la relation, de l'état courant et de l'habituation sémantique.

Le codec sortant ne reçoit pas l'état brut sauf lorsqu'une réponse porte explicitement dessus. L'état influence surtout le style comportemental.

## Fichiers importants

- `projet_n/messaging.py` : `MessageEnvelope`, `Channel`, `MessageRouter` ;
- `projet_n/runtime.py` : `MessageScheduler`, `ProjectNRuntime` ;
- `projet_n/project_config.py` : registre des instances actives ;
- `projet_n/repositories.py` : façades de stockage spécialisées ;
- `projet_n/engine.py` : orchestration causale `NEngine` ;
- `projet_n/decision.py` : compétition continue des intentions ;
- `projet_n/intentions.py` : construction de l'intention communicative 34D ;
- `n_protocol/output_intent.py` : espace paramétrique fixe de sortie ;
- `projet_n/interpreter.py` : codec partagé côté instance ;
- `data/router.db` : journal central des canaux ;
- `data/nora.db` : état vivant de Nora ;
- `genesis/nora.json` : genèse de Nora ;
- `llm-engine.json` : moteur Ollama partagé et ses sources.

## Commandes utiles

```bat
python -m projet_n status
python -m projet_n chat
python -m projet_n channels
python -m projet_n channel-history community:main
python -m projet_n memories
python -m projet_n events
python -m n_llm_engine check
python -m n_llm_engine run
python -m pytest -q
```

Le prototype ne démontre toujours pas une conscience subjective. Il construit une continuité causale et des frontières d'autorité inspectables, ce qui est déjà un objectif suffisamment ambitieux sans demander au README de résoudre la métaphysique.
