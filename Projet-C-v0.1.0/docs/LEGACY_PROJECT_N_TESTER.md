
## Tests v0.8 — moteur événementiel

```bat
python -m pytest -q tests/test_v080_event_driven.py
```

Ils vérifient notamment : silence comme intention, vecteur de sortie 34D, absence de routeur cognitif discret, initiative autonome, auto-correction spontanée et limite anti-boucle.

# Tester Projet N v0.8.4

## Test automatique

```bat
python -m pytest -q
```

Résultat attendu : **125 tests** (avec sous-tests supplémentaires selon l'affichage du runner).

## Régression comportementale v0.8.4

Dans le chat réel, tester cette séquence :

```text
Comment tu vas ?
Qu'est-ce que tu penses de toi-même ?
Et donc ?
C'est tout ?
Eh bien dis-moi tout
Qu'est-ce que tu penses de moi ?
```

Attendus : la première réponse résume naturellement l'état fonctionnel ; les quatre tours sur le modèle de soi sont différents et ajoutent des faits ; la dernière évaluation vise explicitement Horizon. Aucune sortie ne doit être une consigne comme `Saluer Horizon...` ou `Exprimer l'intention...`.

Le test automatisé correspondant est :

```bat
python -m unittest tests.test_v084_communicative_payload -v
```

Les tests v0.7 vérifient notamment :

- Nora et une Iris temporaire utilisent exactement la même classe `NEngine` ;
- un privé Horizon→Iris n'est jamais livré à Nora ;
- un message communautaire est livré indépendamment à toutes les instances enregistrées ;
- une réponse communautaire repasse par le routeur et reste visible par Horizon ;
- une mémoire privée ne peut pas apparaître dans le grounding communautaire ;
- `reply_to` ne peut pas faire traverser un message vers un autre canal ;
- un retry du même message ne modifie l'état qu'une seule fois ;
- un crash pendant l'application d'une réponse LLM est rollbacké puis rejouable une seule fois ;
- un privé/communautaire partiellement livré ne redonne pas le stimulus aux destinataires déjà servis ;
- une enveloppe forgée ou modifiée est rejetée avant cognition ;
- une config Iris ne peut pas ouvrir la base Nora ;
- deux routeurs concurrents peuvent republier le même ID stable sans doublon ;
- le registre `project.json` peut charger Nora + une Iris temporaire avec deux bases/mailboxes distinctes ;
- le budget `hop_count` coupe un ping-pong agent↔agent ;
- le mock couvre relation, objectifs et désir jusqu'à la réponse sortante.

## Test manuel

Démarre le moteur LLM puis :

```bat
python -m projet_n chat
```

Commandes :

```text
/where
/community
/private nora
/help
/quit
```

Dans `/community`, les messages de Nora doivent être affichés avec le canal communautaire. Dans `/private nora`, seuls Horizon et Nora sont membres.

## Inspection

```bat
python -m projet_n channels
python -m projet_n channel-history community:main
python -m projet_n events
python -m projet_n memories
```

`data/router.db` est le journal de transport. `data/nora.db` reste l'état causal privé de l'instance Nora.


## Test historique v0.7.4 : liberté d'expression du codec

`salut salut` reste autorisé lorsqu'il réalise une salutation réciproque. Depuis la v0.8.4, cette liberté n'autorise toutefois plus la répétition d'une réponse antérieure lorsqu'une relance exige du contenu nouveau : les violations sémantiques définies par le paquet communicatif sont bloquantes.

## Validation v0.7.3

```bat
python -m pytest -q
```

La v0.7.3 ajoute des tests de causalité globale, multi-instance, packaging et reprise après panne.


## Test ciblé v0.7.5 : auto-perception

Après une réponse de Nora, le moteur doit créer un nouveau job `decode_message` dont `trigger.event_type` vaut `self_utterance_observation`. Ce job doit contenir le texte réellement produit dans `raw_text`, puis se terminer par un événement `self_utterance_perceived` sans créer de nouveau job d'encodage.

Le test automatisé `tests/test_v075_self_perception.py` couvre notamment `salut salut -> Salut salut.` et vérifie l'absence de boucle de réponse.


## Tests ciblés v0.7.7 : provenance et diagnostics

Tester notamment :

```text
raconte moi une blague s'il te plait
c'est toi ou le LLM qui a fait cette blague ?
comment tu t'appelle ?
est ce que je t'interesse ?
```

Attendus : la blague est une production créative autorisée par N mais son matériau précis/formulation sont attribués au codec ; la question de provenance reçoit une réponse dédiée ; le nom donne une réponse nominale courte ; la question d'intérêt utilise le registre relationnel/état d'engagement. Un défaut dans `expression_diagnostics` ne doit jamais bloquer une sortie valide.

## Tests ciblés v0.7.7 : portée de réponse

Tester notamment la séquence réelle suivante avec `qwen3:8b` :

```text
coucou
comment tu vas ?
et donc qu'est-ce que tu en penses ?
est-ce que tu es intéressée par moi ?
je sais, tu l'as déjà dit
mais qu'est-ce que tu fais ?
```

Le moteur LLM affiche désormais `decision_mode` et `speech_act` sur les jobs `encode_message`. Les réponses postérieures à `comment tu vas ?` ne doivent plus recycler le bulletin d'état comme réponse principale. `evaluation_report`, `relationship_report`, `answer_relevance_explanation`/`correction` et `recent_behavior_explanation` doivent rester distincts.
