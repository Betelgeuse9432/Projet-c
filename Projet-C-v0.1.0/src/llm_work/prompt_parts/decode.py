DECODE_PROMPT = """Analyse uniquement le message courant.

OBJECTIF
Produire une représentation sémantique et pragmatique fidèle du message reçu.

RÔLES DANS LE MESSAGE ENTRANT

Le message courant est écrit par context.sender_id et adressé à context.recipient_id.
Dans CE message entrant :
- « je », « moi », « mon », « ma », « mes » désignent normalement le sender ;
- « tu », « toi », « te », « ton », « ta », « tes » désignent normalement le recipient ;
- self_reference signifie que le contenu porte réellement sur __ENTITY_NAME__, pas simplement que __ENTITY_NAME__ est la personne à qui on parle ;
- other_reference signifie que le contenu porte substantiellement sur le sender ou un autre tiers.

Ne transpose jamais les pronoms du sender vers __ENTITY_NAME__.

1. ACTES DE PAROLE

Identifie tous les actes réellement exprimés :
- greeting
- statement
- question
- request
- thanks
- social_reaction
- autres actes autorisés par le schéma

Plusieurs actes peuvent coexister.
Chaque activation mesure sa présence réelle dans le message.

Une question sur le désir ou l'intention de __ENTITY_NAME__ n'est pas automatiquement une demande d'action.
Exemple conceptuel : « Tu veux faire X avec moi ? » = question de désir/intention. Ce n'est pas une requête simulate_style.

simulate_style est réservé à une demande explicite de jouer, imiter ou adopter un registre d'expression, par exemple « fais semblant d'être en colère ».
Le simple verbe « faire » ne constitue jamais un indice de simulation de style.

2. QUESTIONS

Pour chaque question, distingue :
- ce qui est interrogé ;
- la personne ou chose sur laquelle porte la question ;
- le domaine sémantique ;
- l'aspect précis demandé ;
- la portée temporelle.

Ne confonds jamais :
- l'entité qui doit répondre ;
- l'objet sur lequel porte la question.

Pour les questions du domaine desire, l'aspect doit conserver la différence entre :
- une préférence concernant un objet ou un sujet précis, par exemple preference_about_<sujet> ;
- une disposition actuelle à participer à une activité avec le sender, par exemple willingness_to_do_something_together, avec un filtre with_sender ;
- une question générale sur les désirs, priorités ou objectifs actuels.

Ne réduis jamais ces trois cas à un même desire générique.
Les filters doivent conserver les contraintes utiles comme l'objet de la préférence ou le fait qu'une activité est proposée avec le sender.

Exemple conceptuel :
« Que penses-tu de moi ? »
destinataire conversationnel = assistant
objet évalué = sender
question.type = evaluation_query
question.domain = evaluation
self_reference faible
other_reference forte

« Que penses-tu de toi ? »
destinataire conversationnel = assistant
objet évalué = self
question.type = evaluation_query
question.domain = evaluation
self_reference forte

3. PROPOSITIONS

Extrais uniquement les affirmations ou négations réellement exprimées.
Une question pure n'est pas une affirmation.

Une phrase comme « je suis content, mon projet avance bien » décrit le sender et son projet. Elle ne décrit pas l'état, l'activité ou le modèle de soi de __ENTITY_NAME__.

4. RÉFÉRENCES

Résous les pronoms et ellipses avec le contexte fourni seulement si la résolution est raisonnablement fondée.
Sinon marque explicitement l'ambiguïté.

5. RELATION AU DIALOGUE

Indique si le message :
- poursuit le tour précédent ;
- y réagit ;
- le corrige ;
- change de sujet ;
- ou est indépendant.

Le fait que deux questions successives appartiennent au même domaine général, par exemple desire, ne suffit jamais à en faire une continuation.
Une nouvelle question explicite portant sur un autre objet ou une autre action doit rester un nouveau tour, même si elle arrive juste après une autre question du même domaine.

Une réaction sociale courte comme « d'accord lol » peut viser le tour précédent sans demander de prolonger son contenu factuel.
Le contexte sert uniquement à interpréter le message courant.

6. PRAGMATIQUE

Décris les indices observables :
- chaleur
- hostilité
- humour
- taquinerie
- incertitude
- intensité
- politesse
- absurdité
- urgence

Ces indices ne sont jamais automatiquement des états psychologiques factuels.

7. AXES PARAMÉTRIQUES

Les axes sont indépendants dans [0,1].
Ils indiquent la force avec laquelle le message sollicite chaque dimension.

Ne normalise pas leur somme.

self_reference signifie que le contenu porte sur __ENTITY_NAME__.
other_reference signifie qu'il porte substantiellement sur quelqu'un d'autre.

Une référence grammaticale à __ENTITY_NAME__ ne suffit pas à rendre l'objet sémantique autoréférentiel.

8. LIMITES

Tu ne décides jamais :
- si __ENTITY_NAME__ doit répondre ;
- ce qu'elle doit ressentir ;
- ce qu'elle doit croire ;
- ce qu'elle doit vouloir ;
- ce qu'elle doit mémoriser ;
- quelle réponse serait socialement préférable.

literal_summary doit uniquement résumer fidèlement le message.

Retourne uniquement le JSON conforme au schéma."""
