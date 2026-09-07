# Boosteur serveur distant Projet C

## Objectif

Le boosteur transforme une machine Linux fraîche en nœud autonome de campagne Projet C.

Après le clone de la branche `infra/campaign-watchdog-telegram-v1`, une seule commande prépare l'environnement Python, crée les configurations locales non versionnées, teste Telegram, lance la calibration automatique, démarre la campagne et installe les surveillances persistantes.

La campagne ne dépend ensuite plus de la session SSH ni du PC qui a déclenché le bootstrap.

## Architecture d'exécution

```text
SSH
 |
 v
ops/booster/bootstrap.sh
 |
 +-- .venv + installation editable
 +-- config/campaign_controller.local.json   (0600, ignoré par Git)
 +-- config/runtime.local.json               (0600, ignoré par Git)
 |
 +-- project-c-campaign start
 |      |
 |      +-- profil machine
 |      +-- CALIBRATING
 |      +-- sélection automatique du nombre de workers
 |      +-- RUNNING
 |
 +-- project-c-watchdog.service
 +-- project-c-campaign.service
 +-- project-c-heartbeat.timer
```

## Test bout-en-bout

Le mode test utilise le worker CPU déterministe versionné dans `tools/campaign_smoke_worker.py`.

```bash
bash ops/booster/bootstrap.sh --test
```

Le boosteur demande le token du bot Telegram avec une saisie masquée. Si `PROJECT_C_TELEGRAM_CHAT_ID` n'est pas déjà défini, il demande d'envoyer `/start` au bot puis récupère automatiquement le chat privé via `getUpdates`.

Le mode test autorise l'absence de dead-man externe afin de valider localement toute la chaîne campagne + calibration + watchdog + Telegram.

Quand le boosteur a atteint `RUNNING`, le test d'acceptation automatisé peut être lancé :

```bash
bash ops/booster/acceptance_test.sh
```

Ce test est volontairement destructif et refuse de s'exécuter si le JSON de campagne n'utilise pas explicitement `tools/campaign_smoke_worker.py`. Il :

1. vérifie que les services campagne et watchdog sont actifs ;
2. vérifie qu'au moins un nouveau run se termine ;
3. tue brutalement le PID du contrôleur avec `SIGKILL` ;
4. vérifie que systemd relance le contrôleur avec un nouveau PID ;
5. vérifie que la campagne recommence à terminer des runs ;
6. demande un arrêt normal et attend `READY` ;
7. vérifie les hashes des résultats.

À la fin, la campagne smoke est arrêtée proprement. Telegram reçoit également un message de succès. L'alerte watchdog produite pendant le `SIGKILL` doit être visible sur Telegram ; ce dernier point est une validation externe, car le serveur ne peut pas prouver lui-même ce qui est affiché sur le téléphone.

## Déploiement serveur

Le mode production est le mode par défaut :

```bash
bash ops/booster/bootstrap.sh --production --template config/MA_CAMPAGNE.json
```

Le template doit décrire la vraie commande de run. Le contrôleur remplace automatiquement `{python}`, `{seed}`, `{run_dir}`, `{campaign_dir}`, `{campaign_id}` et `{calibration}`.

Les variables suivantes peuvent être fournies avant le lancement pour rendre le bootstrap non interactif :

```bash
export PROJECT_C_TELEGRAM_BOT_TOKEN='...'
export PROJECT_C_TELEGRAM_CHAT_ID='...'
export PROJECT_C_DEADMAN_URL='https://...'
```

Il est préférable de ne pas placer les secrets directement dans la ligne de commande ou l'historique du shell. Le boosteur les écrit dans `config/runtime.local.json`, ignoré par Git, avec des permissions `0600` sur Linux.

Le mode production refuse de démarrer si aucun dead-man externe n'est réellement activé et renseigné. Une ancienne configuration créée avec `--test` doit donc être recréée avec `--reconfigure` avant de servir en production.

## Calibration

`project-c-campaign start` effectue automatiquement la calibration si `fixed_workers` vaut `null` et qu'aucun rapport de calibration n'existe encore pour la campagne.

Le contrôleur mesure plusieurs niveaux de concurrence et retient le plus petit nombre de workers situé à moins de 2 % du meilleur débit mesuré. Le résultat est écrit dans :

```text
runtime/campaigns/<campaign_id>/calibration.json
```

Après la calibration, le même processus passe automatiquement en `RUNNING`. Le boosteur attend cette transition et envoie un message Telegram avec le régime retenu.

La calibration actuelle est adaptée au smoke CPU déterministe. Avant d'utiliser ce choix comme mesure définitive du vrai moteur causal, le worker de calibration devra représenter correctement les variations de coût des runs réels ; des graines de difficultés différentes ne doivent pas être confondues avec un effet du nombre de workers.

## Surveillance locale

`project-c-watchdog.service` est indépendant du contrôleur. Il détecte notamment :

- un état actif avec contrôleur disparu ;
- un état qui ne progresse plus au-delà du seuil configuré ;
- la reprise après incident.

Le profil serveur par défaut interroge l'état toutes les 2 secondes, tandis que systemd attend 10 secondes avant de redémarrer un contrôleur tombé. Le watchdog dispose ainsi d'une fenêtre réelle pour observer un crash brutal.

Les erreurs fatales comprises par le contrôleur produisent également une notification Telegram avant la sortie du processus.

`project-c-campaign.service` utilise `Restart=on-failure`. Après un crash brutal ou un redémarrage de la machine, le contrôleur relit le disque, classe les runs interrompus et reprend les seeds qui doivent l'être.

Un arrêt volontaire doit se faire par :

```bash
.venv/bin/project-c-campaign stop --config config/campaign_controller.local.json
```

Le contrôleur passe alors en `DRAINING`, ne distribue plus de nouveau run et laisse les runs actifs se terminer proprement.

## Mort complète du serveur

Un processus installé sur une machine morte ne peut pas envoyer un message Telegram. La détection de la disparition complète du serveur exige donc un observateur externe.

Le boosteur gère ce contrat via `PROJECT_C_DEADMAN_URL`. `project-c-heartbeat.timer` appelle périodiquement cette URL. L'observateur externe doit être configuré pour considérer l'absence de heartbeat comme une panne et déclencher l'alerte Telegram.

Le mécanisme est volontairement générique : l'URL peut appartenir à un service de dead-man switch, un serveur personnel, un Uptime Kuma configuré en push, ou tout autre observateur HTTP indépendant du serveur de calcul.

En production, la présence d'un dead-man externe est une exigence d'architecture. Le mode `--test` est le seul mode prévu pour fonctionner sans lui.

## Services systemd

Le boosteur installe :

```text
project-c-campaign.service
project-c-watchdog.service
project-c-heartbeat.service
project-c-heartbeat.timer
```

Inspection :

```bash
systemctl status project-c-campaign.service
systemctl status project-c-watchdog.service
systemctl status project-c-heartbeat.timer
```

Logs :

```bash
journalctl -u project-c-campaign.service -f
journalctl -u project-c-watchdog.service -f
```

Les services sont activés au boot. Une fermeture de SSH n'arrête donc pas la campagne.

## Préparation sans systemd

Pour tester uniquement la génération des configurations et les diagnostics :

```bash
bash ops/booster/bootstrap.sh --test --no-systemd
```

Le script affiche ensuite les deux commandes à lancer manuellement dans deux terminaux.
