# Modèle mathématique

## Espace latent logarithmique

Une variable visible bornée \(x\in(0,1)\) est stockée sous forme latente :

\[
z=\log\left(\frac{x}{1-x}\right),
\qquad x=\sigma(z)=\frac{1}{1+e^{-z}}.
\]

Une variable bipolaire \(x\in(-1,1)\), comme la valence, utilise :

\[
z=\operatorname{atanh}(x),
\qquad x=\tanh(z).
\]

Les futures grandeurs strictement positives peuvent utiliser :

\[
x=\log(1+e^z).
\]

Le calcul évolutif se déroule sur \(z\). Le noyau peut produire une projection sémantique de style pour le codec sortant, mais le LLM ne reçoit jamais les 81 valeurs visibles ou latentes. Cela évite les dépassements brutaux et rend une modification près des extrêmes plus difficile qu'au centre.

## Dynamique continue

Pour chaque état dynamique \(i\) :

\[
\frac{dz_i}{dt}
=
\frac{\ln 2}{\tau_i}(z_{i,0}-z_i)
+\sum_j w_{ji}(x_j-x_{j,0})
+u_i(t).
\]

où :

- \(z_{i,0}\) est l'équilibre latent ;
- \(\tau_i\) est la demi-vie en heures ;
- \(w_{ji}\) est un couplage causal déclaré ;
- \(u_i(t)\) représente les objectifs et attentes actifs.

Le système est intégré par Runge–Kutta d'ordre 4 avec un pas maximal configurable, actuellement 15 minutes. La taille du pas ne change donc pas arbitrairement le comportement autant qu'un Euler naïf.

Les traits de personnalité ont `half_life_hours = null`. Ils ne retournent pas mécaniquement vers leur genèse et ne sont pas modifiés par le simple passage du temps.

## Événements discrets

Un événement applique une impulsion dans l'espace visible, ensuite reconvertie dans l'espace latent :

\[
x_i(t^+)=\operatorname{borne}\left(x_i(t^-)+\Delta x_i(e)\right).
\]

Les impulsions proviennent de règles internes. Le codec fournit des indices communicatifs observables ; `AppraisalEngine` calcule ensuite `threat`, `novelty` ou `salience`, puis les lois du noyau augmentent par exemple la tension ou réduisent la sécurité. Le LLM ne choisit ni les variables touchées ni les coefficients.

## Attentes et silence

Une attente est le tuple :

\[
E=(type, acteur, t_{min}, t_{max}, importance).
\]

Si un événement correspondant arrive avant \(t_{max}\), l'attente devient satisfaite. Sinon, le franchissement de \(t_{max}\) produit un événement `expectation_missed` et une impulsion pondérée par l'importance.

Sans attente active, le silence peut laisser les variables relaxer, mais il ne constitue pas en lui-même une déception. C'est l'absence d'un événement prédit qui possède une signification causale.

## Apprentissage lent

Les appréciations calculées par le noyau deviennent des preuves pondérées. Lors de la consolidation :

\[
z_k' = z_k + p_k d_k,
\]

où \(p_k\) est la plasticité très faible du trait et \(d_k\in[-1,1]\) une direction issue de l'agrégation des preuves. Les preuves sont ensuite marquées comme consommées.

Cette règle n'est qu'une première hypothèse. Elle est inspectable et réversible par historique, ce qui vaut mieux qu'un vague « la personnalité apprend » dissimulant une multiplication choisie au hasard.


## Réponse causale au stimulus — v0.6

Le message décodé ne modifie pas directement une « émotion ». Le noyau calcule d’abord une appréciation puis un vecteur d’impulsions :

\[
\Delta \mathbf{x}=R(\mathbf{s},\mathbf{x},\mathbf{p},\mathbf{r},h)
\]

où `s` est le stimulus paramétrique, `x` l’état courant, `p` la personnalité, `r` la relation et `h` l’habituation récente. Ainsi une même taquinerie peut augmenter l’amusement dans une relation familière mais davantage l’irritation lorsque la tension ou la fatigue sont élevées.

La répétition récente est estimée par similarité cosinus sur un sous-espace sémantique du vecteur décodé. Elle alimente `repetition_saturation`, réduit progressivement nouveauté/amusement et peut augmenter irritation ou ennui. Cette saturation possède sa propre demi-vie : l’habituation n’est donc pas permanente.
