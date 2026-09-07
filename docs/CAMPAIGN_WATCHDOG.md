# Watchdog de campagne

Le watchdog est volontairement séparé de `CampaignController`.
Son rôle est d'observer, jamais de piloter.

## États considérés actifs

- `CALIBRATING`
- `RUNNING`
- `DRAINING`

Pour un état actif, deux anomalies sont actuellement détectées :

1. le fichier `.controller.lock` ne correspond plus à un processus vivant ;
2. `state.json` n'a pas été mis à jour depuis plus de `stale_after_seconds`.

Le délai de stagnation doit rester supérieur à la durée normale maximale d'un run.
Le profil d'exemple utilise 600 secondes afin d'éviter les alertes sur un run simplement long.

## Commandes

Inspection unique :

```powershell
project-c-campaign watchdog --config config/campaign_controller.local.json --once
```

Boucle de surveillance :

```powershell
project-c-campaign watchdog --config config/campaign_controller.local.json
```

Le watchdog utilise le même `runtime.local.json` que le contrôleur et le même canal Telegram.

## Déploiement cloud

Sur Linux, le watchdog et la campagne doivent être lancés comme deux processus distincts.
Pour une exploitation 24/7, la prochaine étape logique consiste à créer deux unités `systemd` :

- une unité persistante pour le watchdog ;
- une unité ou session contrôlée manuellement pour la campagne.

Le watchdog ne doit pas avoir de commande d'arrêt de campagne.
