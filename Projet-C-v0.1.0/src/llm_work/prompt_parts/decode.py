DECODE_PROMPT = """Analyse uniquement le message courant.

OBJECTIF
Produire une représentation sémantique et pragmatique fidèle du message reçu.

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

Exemple conceptuel :
« Que penses-tu de moi ? »
destinataire conversationnel = assistant
objet évalué = sender

« Que penses-tu de toi ? »
destinataire conversationnel = assistant
objet évalué = self

3. PROPOSITIONS

Extrais uniquement les affirmations ou négations réellement exprimées.
Une question pure n'est pas une affirmation.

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