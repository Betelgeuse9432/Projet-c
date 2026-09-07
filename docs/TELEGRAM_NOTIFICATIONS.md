# Notifications Telegram et watchdog de campagne

Le contrôleur peut envoyer une alerte Telegram lorsqu'une campagne passe en `FAILED`.
Un second processus, le watchdog, surveille indépendamment le contrôleur afin de détecter
un processus disparu ou un état qui ne progresse plus.

## Principe

Telegram est un canal d'alerte uniquement. Il ne peut jamais demander l'arrêt de la campagne.
Une panne Telegram ne modifie jamais l'état de la campagne et ne masque jamais l'erreur originale.

Les secrets ne sont jamais stockés dans un fichier suivi par Git.

Le dépôt contient uniquement :

- `config/runtime.local.example.json` : modèle ;
- `config/campaign_controller.example.json` : configuration de comportement.

Chaque machine doit posséder manuellement :

- `config/runtime.local.json` : secrets et variables locales ;
- éventuellement `config/campaign_controller.local.json` : copie locale du profil de campagne.

Les fichiers `config/*.local.json` sont ignorés par Git.

## 1. Créer la configuration locale

Depuis la racine `Projet-C-v0.1.0` :

```powershell
Copy-Item config\runtime.local.example.json config\runtime.local.json
Copy-Item config\campaign_controller.example.json config\campaign_controller.local.json
```

Le contrôleur refuse de démarrer si `runtime.local.json` n'existe pas.

## 2. Créer le bot Telegram

Dans Telegram, ouvrir `@BotFather`, lancer `/newbot`, choisir un nom et un nom
d'utilisateur, puis conserver le token fourni comme un secret.

Dans `config/runtime.local.json`, renseigner d'abord le token :

```json
{
  "environment": {
    "PROJECT_C_TELEGRAM_BOT_TOKEN": "TOKEN_DU_BOT",
    "PROJECT_C_TELEGRAM_CHAT_ID": ""
  }
}
```

Envoyer ensuite `/start` au bot.

## 3. Trouver le chat_id

```powershell
project-c-campaign telegram-discover --config config/campaign_controller.local.json
```

Copier le `chat_id` affiché dans `config/runtime.local.json`.

## 4. Activer Telegram

Dans `config/campaign_controller.local.json` :

```json
{
  "notifications": {
    "telegram": {
      "enabled": true,
      "bot_token_env": "PROJECT_C_TELEGRAM_BOT_TOKEN",
      "chat_id_env": "PROJECT_C_TELEGRAM_CHAT_ID",
      "timeout_seconds": 10
    }
  }
}
```

Ne supprimer pas les autres champs du fichier de campagne.

## 5. Tester Telegram

```powershell
project-c-campaign notify-test --config config/campaign_controller.local.json
```

Le téléphone doit recevoir `Projet C — test Telegram`.

## 6. Tester le watchdog

Une inspection unique :

```powershell
project-c-campaign watchdog --config config/campaign_controller.local.json --once
```

Surveillance continue :

```powershell
project-c-campaign watchdog --config config/campaign_controller.local.json
```

Le watchdog vérifie :

- qu'un contrôleur vivant existe lorsque l'état est `CALIBRATING`, `RUNNING` ou `DRAINING` ;
- que `state.json` n'est pas resté inchangé au-delà du seuil configuré.

Il envoie aussi un message de rétablissement lorsque l'incident disparaît.

Configuration :

```json
{
  "watchdog": {
    "poll_interval_seconds": 15,
    "stale_after_seconds": 600,
    "alert_cooldown_seconds": 300
  }
}
```

## 7. Lancer une campagne surveillée

Utiliser deux terminaux ou deux services séparés.

Terminal watchdog :

```powershell
project-c-campaign watchdog --config config/campaign_controller.local.json
```

Terminal campagne :

```powershell
project-c-campaign start --config config/campaign_controller.local.json
```

Arrêt volontaire :

```powershell
project-c-campaign stop --config config/campaign_controller.local.json
```

Le watchdog n'arrête jamais la campagne lui-même.

## Limite physique

Si toute la machine cloud perd simultanément le courant ou le réseau, aucun processus
présent sur cette machine ne peut envoyer l'alerte au même instant. Détecter ce cas exige
un heartbeat observé depuis une seconde machine ou un service externe.
