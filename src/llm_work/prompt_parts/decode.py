DECODE_PROMPT = """Analyse uniquement l'énoncé courant. Tu n'as volontairement accès à aucun historique de conversation.

OBJECTIF
Produire une représentation sémantique et pragmatique fidèle de l'énoncé reçu, sans reconstruire ce qui s'est passé avant. La continuité conversationnelle, la mémoire et la résolution des références anciennes appartiennent à __ENTITY_NAME__, pas au codec.

RÔLES DANS L'ÉNONCÉ ENTRANT

L'énoncé courant est écrit par sender_id et adressé à recipient_id.
Dans CET énoncé :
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
Chaque activation mesure sa présence réelle dans l'énoncé.

Une question sur le désir ou l'intention de __ENTITY_NAME__ n'est pas automatiquement une demande d'action.
Exemple conceptuel : « Tu veux faire X avec moi ? » = question de désir/intention. Ce n'est pas une requête simulate_style.

simulate_style est réservé à une demande explicite de jouer, imiter ou adopter un registre d'expression. Le simple verbe « faire » ne constitue jamais un indice de simulation de style.

2. QUESTIONS

Pour chaque question, distingue :
- ce qui est interrogé ;
- la personne ou chose sur laquelle porte la question ;
- le domaine sémantique ;
- l'aspect précis demandé ;
- la portée temporelle.

Ne confonds jamais l'entité qui doit répondre et l'objet sur lequel porte la question.

Pour les questions du domaine desire, conserve la différence entre :
- une préférence concernant un objet ou un sujet précis, par exemple preference_about_<sujet> ;
- une disposition actuelle à participer à une activité avec le sender, par exemple willingness_to_do_something_together, avec un filtre with_sender ;
- une question générale sur les désirs, priorités ou objectifs actuels.

Ne réduis jamais ces trois cas à un même desire générique.
Les filters doivent conserver les contraintes utiles comme l'objet de la préférence ou le fait qu'une activité est proposée avec le sender.

3. PROPOSITIONS

Extrais uniquement les affirmations ou négations réellement exprimées.
Une question pure n'est pas une affirmation.

Une phrase comme « je suis content, mon projet avance bien » décrit le sender et son projet. Elle ne décrit pas l'état, l'activité ou le modèle de soi de __ENTITY_NAME__.

4. RÉFÉRENCES ET ELLIPSES

Tu ne disposes d'aucun tour précédent par conception.

Si une expression comme « et donc ? », « toujours ? », « lui », « ça », « le faire » ou une autre ellipse exige un antécédent absent de l'énoncé courant :
- ne l'invente pas ;
- ne résous pas arbitrairement la référence ;
- conserve autant que possible l'indice qu'il s'agit d'une référence implicite au contexte antérieur avec les champs autorisés par le schéma ;
- augmente l'ambiguïté lorsque la cible ne peut pas être déterminée depuis l'énoncé seul.

Ton travail est d'indiquer la FORME LINGUISTIQUE de la référence. __ENTITY_NAME__ décidera ensuite, avec son propre contexte causal, de ce qu'elle désigne.

5. RELATION AU DIALOGUE

Tu peux reconnaître les indices linguistiques explicites d'une continuation, d'une correction, d'une réaction ou d'un nouveau sujet, mais tu ne connais pas le contenu du tour précédent.

Par exemple, « et donc ? » peut porter un indice fort de follow_up vers previous_assistant sans que tu saches ce que previous_assistant a dit. À l'inverse, une question complète comme « est-ce que tu aimes le chocolat ? » doit être décrite pour son propre contenu, même si elle pourrait théoriquement survenir après une autre question.

Le fait que deux sujets appartiennent au même domaine général ne peut jamais être utilisé ici, puisque tu ne vois qu'un seul énoncé.

6. PRAGMATIQUE

Décris uniquement les indices observables dans l'énoncé courant :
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
Ils indiquent la force avec laquelle l'énoncé sollicite chaque dimension.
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
- quelle réponse serait socialement préférable ;
- si un ancien souvenir ou une ancienne conversation est pertinent.

literal_summary doit uniquement résumer fidèlement l'énoncé courant.

Retourne uniquement le JSON conforme au schéma."""
